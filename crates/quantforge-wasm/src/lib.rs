//! JavaScript bindings for synthetic accounting and chronological scenarios.
#![forbid(unsafe_code)]
#![deny(missing_docs)]

use quantforge_core::wire::{self, Error, Format};
use serde_json::json;

fn failure(error: Error) -> String {
    let detail = match error {
        Error::InputTooLarge => json!({"code":"InputTooLarge","limit":wire::MAX_BYTES}),
        Error::LineTooLong { line } => {
            json!({"code":"LineTooLong","line":line,"limit":wire::MAX_LINE_BYTES})
        }
        Error::TooManyEvents => json!({"code":"TooManyEvents","limit":wire::MAX_EVENTS}),
        Error::InvalidRecord { line, column } => {
            json!({"code":"InvalidRecord","line":line,"column":column})
        }
        Error::UnsupportedVersion {
            received,
            supported,
        } => json!({"code":"UnsupportedVersion","received":received,"supported":supported}),
        Error::ClockRegression { seq } => json!({"code":"ClockRegression","seq":seq}),
        Error::Replay(e) => json!({"code":"Replay","seq":e.seq,"reason":format!("{:?}",e.kind)}),
        Error::Encoding => json!({"code":"Encoding"}),
    };
    json!({"schema":"qf-error/1","error":detail}).to_string()
}

/// Return UTF-8 JSON containing a fixed-fill proof or a structured error.
/// Set `json_lines` for header-plus-event input. Output is always one document.
pub fn evaluate(input: &[u8], json_lines: bool) -> String {
    let format = if json_lines {
        Format::JsonLines
    } else {
        Format::Json
    };
    wire::run(input, format)
        .and_then(|proof| wire::export(&proof, Format::Json))
        .unwrap_or_else(failure)
}

/// Return a chronological journal or structured error for a market JSONL stream.
pub fn evaluate_market(input: &[u8]) -> String {
    quantforge_core::market::replay_jsonl(input).unwrap_or_else(failure)
}

#[cfg(target_arch = "wasm32")]
fn bounded(input: &js_sys::Uint8Array) -> Result<Vec<u8>, Error> {
    use wasm_bindgen::JsCast;
    if !input.is_instance_of::<js_sys::Uint8Array>() {
        return Err(Error::InvalidRecord { line: 1, column: 0 });
    }
    if input.length() as usize > wire::MAX_BYTES {
        return Err(Error::InputTooLarge);
    }
    Ok(input.to_vec())
}

/// Validate a fixed-fill buffer before copying bytes into WebAssembly.
#[cfg(target_arch = "wasm32")]
#[wasm_bindgen::prelude::wasm_bindgen]
pub fn replay(input: &js_sys::Uint8Array, json_lines: bool) -> String {
    bounded(input).map_or_else(failure, |bytes| evaluate(&bytes, json_lines))
}

/// Validate a market JSON Lines buffer before copying bytes into WebAssembly.
#[cfg(target_arch = "wasm32")]
#[wasm_bindgen::prelude::wasm_bindgen(js_name = replayMarket)]
pub fn replay_market(input: &js_sys::Uint8Array) -> String {
    bounded(input).map_or_else(failure, |bytes| evaluate_market(&bytes))
}
