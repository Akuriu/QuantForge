#![forbid(unsafe_code)]
mod dashboard;
mod lab;
mod paper;
mod research;
mod scanner;
mod store;

use clap::{Parser, Subcommand, ValueEnum};
use quantforge_core::{market, verify, wire};
use serde_json::{Value, json};
use std::{
    fs::{File, OpenOptions},
    io::{Read, Write},
    path::{Path, PathBuf},
    process::ExitCode,
};

type Result<T> = std::result::Result<T, Box<dyn std::error::Error>>;

#[derive(Parser)]
#[command(version,about="QuantForge • SIMULATION ONLY • Solana market research",color=clap::ColorChoice::Never)]
struct Cli {
    #[command(subcommand)]
    command: Command,
    /// Forbid all provider requests.
    #[arg(long, global = true)]
    offline: bool,
    /// Emit the complete machine-readable report.
    #[arg(long, global = true)]
    json: bool,
    /// Write to a new file. Existing files are never replaced.
    #[arg(short, long, global = true)]
    output: Option<PathBuf>,
    /// Read a complete research policy from TOML.
    #[arg(long, global = true)]
    config: Option<PathBuf>,
}

#[derive(Subcommand)]
enum Command {
    /// Compare five isolated virtual portfolios over four synthetic markets.
    Demo,
    /// Sample public Solana pools. Use --offline to read the last local batch.
    Scan {
        /// Explicit Solana base mint (repeat up to ten times).
        #[arg(long)]
        mint: Vec<String>,
        /// Read one public base mint per line from a bounded local file.
        #[arg(long, conflicts_with = "mint")]
        watchlist: Option<PathBuf>,
    },
    /// Check real snapshot coverage and gaps before designing an experiment.
    Coverage,
    /// List local pool observations and risk evidence for a mint.
    #[command(alias = "risk")]
    Inspect { mint: String },
    /// Run the paired experiment on a qf-tape/1 JSON file or the demo.
    #[command(alias = "compare")]
    Backtest { input: Option<PathBuf> },
    /// Measure fixed-horizon movements, false positives and simulated exits.
    Research { input: Option<PathBuf> },
    /// Control a persistent, finite paper simulation. No background worker.
    Paper {
        #[arg(long, default_value = "demo", global = true)]
        name: String,
        #[command(subcommand)]
        action: paper::Action,
    },
    /// Save a self-contained HTML report with no server or network calls.
    Dashboard {
        #[arg(conflicts_with = "paper")]
        input: Option<PathBuf>,
        /// Include the latest local DEX Screener snapshot.
        #[arg(long)]
        with_scan: bool,
        /// Inspect the current prefix of a named paper simulation.
        #[arg(long, conflicts_with = "config")]
        paper: Option<String>,
        /// Embed trusted local wasm-bindgen output from target/wasm.
        #[arg(long)]
        wasm: bool,
    },
    /// Export the complete synthetic tape for inspection or replay.
    Tape,
    /// Replay one qf-scenario/1 or qf-market/1 stream.
    Replay {
        input: PathBuf,
        #[arg(long, value_enum, default_value = "json")]
        format: Format,
    },
    /// Check fixed-fill JSON against a trusted reference. Exit 1 on divergence.
    Verify { reference: PathBuf, actual: PathBuf },
    /// Compare to a packaged fixed-fill reference (FX-01 or FX-02).
    VerifyCase {
        #[arg(long,value_parser=["FX-01","FX-02"])]
        case: String,
        #[arg(long)]
        actual: PathBuf,
    },
    /// List simulation strategy identifiers.
    Strategies,
    /// Check the packaged fixture and print runtime limits.
    Doctor,
}

#[derive(Clone, Copy, ValueEnum)]
enum Format {
    Json,
    Jsonl,
    Market,
}

fn read(path: &Path, limit: usize) -> Result<Vec<u8>> {
    if !path.symlink_metadata()?.is_file() {
        return Err("expected a regular file".into());
    }
    let mut buf = Vec::new();
    File::open(path)?
        .take(limit as u64 + 1)
        .read_to_end(&mut buf)?;
    if buf.len() > limit {
        return Err("file exceeds size limit".into());
    }
    Ok(buf)
}

fn policy(path: Option<&Path>) -> Result<lab::Policy> {
    let source = match path {
        Some(path) => String::from_utf8(read(path, 16384)?).map_err(|_| "expected UTF-8 TOML")?,
        None => lab::POLICY.into(),
    };
    let p: lab::Policy =
        toml::from_str(&source).map_err(|_| "invalid policy, see config/demo.toml")?;
    p.validate()?;
    Ok(p)
}

fn load(input: Option<&Path>) -> Result<lab::Tape> {
    if let Some(path) = input {
        let tape: lab::Tape = serde_json::from_slice(&read(path, wire::MAX_BYTES)?)
            .map_err(|_| "invalid qf-tape/1 document")?;
        tape.validate()?;
        Ok(tape)
    } else {
        Ok(lab::demo())
    }
}

fn usd(v: &Value) -> Result<String> {
    let n: i128 = v.as_str().ok_or("missing minor amount")?.parse()?;
    Ok(format!(
        "{}{}.{:02}",
        if n < 0 { "-" } else { "" },
        n.unsigned_abs() / 100,
        n.unsigned_abs() % 100
    ))
}

fn table(doc: &Value) -> Result<String> {
    use std::fmt::Write;
    let mut out = String::from("QuantForge  /  SIMULATION  /  SYNTHETIC  /  USD\n");
    if doc["input_sha256"] == lab::digest(&lab::demo())? {
        out.push_str("KITE rising   DUST falling   REEF illiquid   ECHO abnormal volume\n");
    }
    writeln!(
        out,
        "Capital {} cents   Fee {} bps + {} cents   Slippage {} bps   Latency {} ms",
        doc["policy"]["capital_minor"],
        doc["policy"]["fee_bps"],
        doc["policy"]["fixed_minor"],
        doc["policy"]["slippage_bps"],
        doc["policy"]["latency_ms"]
    )?;
    writeln!(
        out,
        "{:<18} {:>10} {:>10} {:>10} {:>9} {:>9} {:>8}",
        "Strategy", "Cash", "Liquid.", "Net P&L", "Fees", "DD (bp)", "Blocked"
    )?;
    for r in doc["strategies"].as_array().ok_or("missing results")? {
        writeln!(
            out,
            "{:<18} {:>10} {:>10} {:>10} {:>9} {:>9} {:>8}",
            r["strategy"].as_str().ok_or("name")?,
            usd(&r["ledger"]["cash_minor"])?,
            usd(&r["liquidation_minor"])?,
            usd(&r["net_minor"])?,
            usd(&r["ledger"]["fees_minor"])?,
            r["max_drawdown_bps"].to_string(),
            r["blocked"].to_string()
        )?;
    }
    out.push_str("Blocked units stay held and contribute zero to estimated liquidation.\nUse --json for positions, decisions, fills and provenance.");
    Ok(out)
}

fn execute(cli: &Cli) -> Result<String> {
    let p = policy(cli.config.as_deref())?;
    let result = match &cli.command {
        Command::Scan { mint, watchlist } => {
            let list = if let Some(path) = watchlist {
                let text = String::from_utf8(read(path, 1024)?)
                    .map_err(|_| "invalid watchlist encoding")?;
                if text.is_empty() {
                    return Err("empty watchlist".into());
                }
                text.lines().map(str::to_owned).collect()
            } else {
                mint.clone()
            };
            scanner::scan(&mut store::open()?, &list, cli.offline)?
        }
        Command::Coverage => scanner::coverage(&store::open()?, p.horizon_steps)?,

        Command::Inspect { mint } => scanner::history(&store::open()?, Some(mint))?,
        Command::Demo | Command::Backtest { .. } => {
            let input = match &cli.command {
                Command::Backtest { input } => input.as_deref(),
                _ => None,
            };
            let doc = lab::compare(&load(input)?, &p)?;
            if !cli.json {
                return table(&doc);
            }
            doc
        }
        Command::Research { input } => research::study(&load(input.as_deref())?, &p)?,
        Command::Paper { name, action } => {
            if cli.config.is_some() && !matches!(action, paper::Action::Start { .. }) {
                return Err("config is fixed at paper start".into());
            }
            let status = paper::execute(&mut store::open()?, name, action, &p)?;
            if !cli.json {
                return Ok(format!(
                    "Paper {}  {}  {}/{} observations\n{}",
                    name,
                    status["state"],
                    status["cursor"],
                    status["total"],
                    table(&status["report"])?
                ));
            }
            status
        }
        Command::Dashboard {
            input,
            paper,
            with_scan,
            wasm,
        } => {
            let html =
                dashboard::render(input.as_deref(), paper.as_deref(), &p, *with_scan, *wasm)?;
            let path = dashboard::save(cli.output.as_deref(), &html)?;
            if !cli.json {
                return Ok(format!(
                    "SIMULATION • Open {} in your browser",
                    path.display()
                ));
            }
            json!({"simulation":true,"html":path})
        }
        Command::Tape => serde_json::to_value(lab::demo())?,
        Command::Strategies => json!({"simulation":true,"strategies":lab::NAMES}),
        Command::Doctor => {
            let report = wire::run(include_bytes!("../fixtures/fx01.json"), wire::Format::Json)?;
            verify::compare(
                include_bytes!("../fixtures/fx01.report.json"),
                wire::export(&report, wire::Format::Json)?.as_bytes(),
            )?;
            json!({"version":env!("CARGO_PKG_VERSION"),"simulation":true,"fx01":"ok","input_limit":wire::MAX_BYTES,"network_requested":false})
        }
        Command::Replay { input, format } => {
            let bytes = read(input, wire::MAX_BYTES)?;
            if matches!(format, Format::Market) {
                return Ok(market::replay_jsonl(&bytes)?);
            }
            let proof = wire::run(
                &bytes,
                if matches!(format, Format::Json) {
                    wire::Format::Json
                } else {
                    wire::Format::JsonLines
                },
            )?;
            return Ok(wire::export(&proof, wire::Format::Json)?);
        }
        Command::VerifyCase { case, actual } => {
            let reference: &[u8] = if case == "FX-01" {
                include_bytes!("../fixtures/fx01.report.json")
            } else {
                include_bytes!("../fixtures/fx02.report.json")
            };
            verify::compare(reference, &read(actual, 8 * wire::MAX_BYTES)?)?;
            json!({"simulation":true,"case":case,"verified":true})
        }
        Command::Verify { reference, actual } => {
            verify::compare(
                &read(reference, 8 * wire::MAX_BYTES)?,
                &read(actual, 8 * wire::MAX_BYTES)?,
            )?;
            json!({"simulation":true,"verified":true})
        }
    };
    Ok(serde_json::to_string(&result)?)
}

fn output(path: Option<&Path>, text: &str) -> Result<()> {
    if let Some(path) = path {
        let mut file = OpenOptions::new().write(true).create_new(true).open(path)?;
        writeln!(file, "{text}")?;
        file.sync_all()?;
    } else {
        writeln!(std::io::stdout().lock(), "{text}")?;
    }
    Ok(())
}

fn main() -> ExitCode {
    let cli = Cli::parse();
    let destination = if matches!(cli.command, Command::Dashboard { .. }) {
        None
    } else {
        cli.output.as_deref()
    };
    match execute(&cli).and_then(|text| output(destination, &text)) {
        Ok(()) => ExitCode::SUCCESS,
        Err(e) => {
            let code = match e.downcast_ref::<verify::Difference>() {
                Some(verify::Difference::Invalid) => 2,
                Some(_) => 1,
                None if e.is::<std::io::Error>() => 3,
                _ => 2,
            };
            let _ = writeln!(
                std::io::stderr().lock(),
                "{}",
                if cli.json {
                    json!({"error":e.to_string(),"code":code}).to_string()
                } else {
                    format!("quantforge: {e}")
                }
            );
            ExitCode::from(code)
        }
    }
}
