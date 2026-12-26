use serde_json::Value;
use std::process::Command;

fn invoke(args: &[&str]) -> std::process::Output {
    Command::new(env!("CARGO_BIN_EXE_quantforge"))
        .args(args)
        .output()
        .unwrap()
}

#[test]
fn offline_demo_is_deterministic_and_accounts_for_stranded_units() {
    let out = invoke(&["demo", "--offline", "--json"]);
    assert!(out.status.success(), "{:?}", out.stderr);
    assert_eq!(out.stdout, invoke(&["demo", "--json"]).stdout);
    let doc: Value = serde_json::from_slice(&out.stdout).unwrap();
    assert_eq!(doc["synthetic"], true);
    let portfolios = doc["strategies"].as_array().unwrap();
    assert!(portfolios.len() >= 3);
    assert_eq!(portfolios[0]["net_minor"], "0");
    assert_eq!(portfolios[1]["blocked"], 1);
    assert_ne!(portfolios[1]["ledger"]["fees_minor"], "0");
    assert_ne!(
        portfolios[1]["ledger"]["positions"]["REEF"]["units_atoms"],
        "0"
    );
    assert_eq!(
        portfolios[1]["ledger"]["positions"]["REEF"]["realized_minor"],
        "0"
    );
    let text = String::from_utf8(invoke(&["demo"]).stdout).unwrap();
    for keyword in [
        "SIMULATION",
        "NoTrade",
        "BuyAndHold",
        "RandomSeeded",
        "illiquid",
        "volume",
    ] {
        assert!(text.contains(keyword), "{text}");
    }
}

#[test]
fn replay_verify_and_bad_inputs_have_meaningful_status() {
    assert!(
        invoke(&[
            "verify-case",
            "--case",
            "FX-01",
            "--actual",
            "fixtures/fx01.report.json"
        ])
        .status
        .success()
    );
    for (file, format, amount) in [
        ("fixtures/fx01.json", "json", "10018"),
        ("fixtures/fx02.jsonl", "jsonl", "9899"),
        ("fixtures/fx03.jsonl", "market", "9899"),
    ] {
        let out = invoke(&["replay", file, "--format", format]);
        assert!(out.status.success());
        let doc: Value = serde_json::from_slice(&out.stdout).unwrap();
        assert_eq!(doc["cash_minor"], amount);
    }
    assert!(
        invoke(&[
            "verify",
            "fixtures/fx01.report.json",
            "fixtures/fx01.report.json"
        ])
        .status
        .success()
    );
    assert_eq!(
        invoke(&[
            "verify",
            "fixtures/fx01.report.json",
            "fixtures/fx02.report.json"
        ])
        .status
        .code(),
        Some(1)
    );
    assert_eq!(invoke(&["replay", "Cargo.toml"]).status.code(), Some(2));
    assert!(!invoke(&["demo", "--config", "Cargo.toml"]).status.success());
}

#[test]
fn study_counts_unavailable_markets_and_avoids_empty_ratios() {
    let out = invoke(&["research", "--offline", "--json"]);
    assert!(out.status.success());
    let report: Value = serde_json::from_slice(&out.stdout).unwrap();
    assert_eq!(report["population"], 4);
    assert_eq!(report["closed_at_horizon"], 1);
    assert_eq!(report["thresholds"][0]["hits"], 1);
    assert_eq!(report["thresholds"][1]["hits"], 0);
    assert!(report["thresholds"][1]["recall"].is_null());
    assert_eq!(report["exits"].as_array().unwrap().len(), 4);
}

#[test]
fn fx08_paper_checkpoints_survive_restarts_and_concurrent_retries() {
    // Drop the child process while SQLite has uncommitted changes in flight.
    if std::env::var_os("QF_TEST_INTERRUPTION").is_some() {
        assert!(
            std::env::current_dir()
                .unwrap()
                .file_name()
                .unwrap()
                .to_string_lossy()
                .starts_with("paper-test-")
        );
        let db = rusqlite::Connection::open(".quantforge/research.sqlite3").unwrap();
        db.execute_batch("BEGIN IMMEDIATE; UPDATE paper SET cursor=3;")
            .unwrap();
        std::process::exit(42);
    }
    let path = test_directory("paper-test");
    let run = |args: &[&str]| {
        let out = Command::new(env!("CARGO_BIN_EXE_quantforge"))
            .current_dir(&path)
            .args(["paper", "--json"])
            .args(args)
            .output()
            .unwrap();
        let data = if out.status.success() {
            out.stdout
        } else {
            out.stderr
        };
        serde_json::from_slice::<Value>(&data).unwrap()
    };
    let first = run(&["start", "--to", "20"]);
    assert_eq!(first["cursor"], 20);
    let interrupted = Command::new(std::env::current_exe().unwrap())
        .args([
            "--exact",
            "fx08_paper_checkpoints_survive_restarts_and_concurrent_retries",
        ])
        .env("QF_TEST_INTERRUPTION", "1")
        .current_dir(&path)
        .status()
        .unwrap();
    assert_eq!(interrupted.code(), Some(42));
    assert_eq!(first, run(&["status"]));
    assert_ne!(
        first["report"]["strategies"][1]["ledger"]["positions"]["REEF"]["units_atoms"],
        "0"
    );
    assert!(run(&["start"])["error"].is_string());
    assert_eq!(run(&["pause"])["state"], "paused");
    assert!(run(&["advance"])["error"].is_string());
    assert_eq!(run(&["resume"])["cursor"], 20);
    std::thread::scope(|s| {
        let a = s.spawn(|| run(&["advance", "--to", "60"]));
        let b = run(&["advance", "--to", "60"]);
        assert_eq!(b["cursor"], 60);
        assert_eq!(a.join().unwrap(), b);
    });
    let r = run(&["advance"]);
    assert_eq!(r["state"], "finished");
    let expected: Value = serde_json::from_slice(&invoke(&["demo", "--json"]).stdout).unwrap();
    assert_eq!(r["report"], expected);
    assert_eq!(r, run(&["status"]));
    let db = rusqlite::Connection::open(path.join(".quantforge/research.sqlite3")).unwrap();
    db.execute("UPDATE paper SET cursor=3", []).unwrap();
    assert!(run(&["status"])["error"].is_string());
}

#[test]
fn dashboard_offline_snapshot_is_isolated_and_never_replaces_files() {
    let path = test_directory("dashboard").join("local.html");
    let args = ["dashboard", "--offline", "--output", path.to_str().unwrap()];
    assert!(invoke(&args).status.success());
    let html = std::fs::read_to_string(&path).unwrap();
    assert!(html.contains("Content-Security-Policy") && html.contains("qf-comparison/1"));
    assert!(!html.contains("qf-scan/1") && !html.contains("DATA_HERE"));
    assert!(!invoke(&args).status.success());
    assert_eq!(std::fs::read_to_string(&path).unwrap(), html);
}

fn test_directory(label: &str) -> std::path::PathBuf {
    let root = std::env::current_dir().unwrap().join("target");
    std::fs::create_dir_all(&root).unwrap();
    let path = root.join(format!(
        "{label}-{}-{}",
        std::process::id(),
        std::time::SystemTime::now()
            .duration_since(std::time::UNIX_EPOCH)
            .unwrap()
            .as_nanos()
    ));
    std::fs::create_dir(&path).unwrap();
    path
}

#[test]
fn rejects_bad_inputs_before_creating_a_report() {
    let dir = test_directory("invalid");
    let command = |args: &[&str]| {
        let out = Command::new(env!("CARGO_BIN_EXE_quantforge"))
            .current_dir(&dir)
            .args(["--offline", "--json", "--output", "result.json"])
            .args(args)
            .output()
            .unwrap();
        assert_eq!(out.status.code(), Some(2));
        assert!(serde_json::from_slice::<Value>(&out.stderr).unwrap()["error"].is_string());
        assert!(!dir.join("result.json").exists());
    };
    let input = dir.join("input");
    let mut tape: Value = serde_json::from_slice(&invoke(&["tape"]).stdout).unwrap();
    for field in ["price_micros", "received_ms"] {
        let mut bad = tape.clone();
        bad["ticks"][4][field] = Value::from(0);
        std::fs::write(&input, bad.to_string()).unwrap();
        command(&["backtest", "input"]);
    }
    tape["synthetic"] = false.into();
    std::fs::write(&input, tape.to_string()).unwrap();
    command(&["backtest", "input"]);
    std::fs::write(&input, vec![b' '; 1_048_577]).unwrap();
    command(&["backtest", "input"]);
    let bad = include_str!("../fixtures/fx01.json")
        .replace("\"price_ticks\":\"10\"", "\"price_ticks\":\"10.1\"");
    std::fs::write(&input, bad).unwrap();
    command(&["replay", "input"]);
    std::fs::write(&input, "bad/address").unwrap();
    command(&["scan", "--watchlist", "input"]);
}
