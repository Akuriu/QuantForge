//! Build a local snapshot without an HTTP listener.
use crate::{Result, lab, paper, research, scanner, store};
use base64::{Engine, engine::general_purpose::STANDARD};
use serde_json::json;
use std::path::{Path, PathBuf};

pub fn render(
    input: Option<&Path>,
    paper: Option<&str>,
    policy: &lab::Policy,
    scan: bool,
    wasm: bool,
) -> Result<String> {
    let mut snapshot = if let Some(name) = paper {
        paper::execute(&mut store::open()?, name, &paper::Action::Status, policy)?
    } else {
        json!({"report":lab::compare(&crate::load(input)?,policy)?})
    };
    let tape = serde_json::from_value(snapshot["report"]["tape"].clone())?;
    let policy = serde_json::from_value(snapshot["report"]["policy"].clone())?;
    snapshot["study"] = research::study(&tape, &policy)?;
    if scan {
        snapshot["scan"] = scanner::scan(&mut store::open()?, &[], true)?;
    }
    if wasm {
        let js = crate::read(Path::new("target/wasm/quantforge_wasm.js"), 65536)?;
        let bytes = crate::read(Path::new("target/wasm/quantforge_wasm_bg.wasm"), 1 << 20)?;
        snapshot["wasm"] = json!({"module":STANDARD.encode(js),"bytes":STANDARD.encode(bytes),
            "cases":[include_str!("../fixtures/fx01.json"),include_str!("../fixtures/fx02.json"),
            include_str!("../fixtures/fx03.jsonl"),include_str!("../fixtures/fx04.jsonl"),include_str!("../fixtures/fx05.jsonl")]});
    }
    let html = include_str!("../apps/dashboard/index.html")
        .replace("/*style*/", include_str!("../apps/dashboard/style.css"))
        .replace("/*script*/", include_str!("../apps/dashboard/app.js"))
        .replace("DATA_HERE", &snapshot.to_string().replace('<', "\\u003c"));
    Ok(html)
}

pub fn save(path: Option<&Path>, html: &str) -> Result<PathBuf> {
    if let Some(path) = path {
        crate::output(Some(path), html)?;
        return Ok(path.to_owned());
    }
    let dir = Path::new("reports");
    if !dir.exists() {
        std::fs::create_dir(dir)?;
    }
    if !dir.symlink_metadata()?.is_dir() {
        return Err("invalid reports directory".into());
    }
    for i in 1..=1000 {
        let path = dir.join(format!("quantforge-{i}.html"));
        if !path.try_exists()? {
            crate::output(Some(&path), html)?;
            return Ok(path);
        }
    }
    Err("select a new dashboard path using --output".into())
}
