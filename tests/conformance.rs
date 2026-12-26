use quantforge_core::verify::{Difference, compare};

const FX01: &[u8] = include_bytes!("../fixtures/fx01.report.json");
const FX02: &[u8] = include_bytes!("../fixtures/fx02.report.json");

#[test]
fn detects_a_missing_sell_fee_at_the_first_affected_event() {
    let source = std::str::from_utf8(FX01).unwrap();
    let bad = source
        .replace("10018", "10019")
        .replace("\"fees_minor\":\"2\"", "\"fees_minor\":\"1\"")
        .replace(
            "\"fee_minor\":\"1\",\"state\":\"filled\",\"gross_minor\":\"120\"",
            "\"fee_minor\":\"0\",\"state\":\"filled\",\"gross_minor\":\"120\"",
        );
    assert_eq!(
        compare(FX01, bad.as_bytes()),
        Err(Difference::Cash {
            seq: 2,
            delta: "+1".into()
        })
    );
}

#[test]
fn comparison_rejects_bad_units_truncation_and_wrong_hashes() {
    for expected in [FX01, FX02] {
        assert_eq!(compare(expected, expected), Ok(()));
        assert_eq!(compare(expected, b""), Err(Difference::Invalid));
        assert_eq!(
            compare(expected, &expected[..expected.len() - 3]),
            Err(Difference::Invalid)
        );
        let source = std::str::from_utf8(expected).unwrap();
        assert_eq!(
            compare(expected, source.replace("USD", "SOL").as_bytes()),
            Err(Difference::Invalid)
        );
        assert_eq!(
            compare(
                expected,
                source
                    .replace("\"seq\":1", "\"seq\":1,\"seq\":1")
                    .as_bytes()
            ),
            Err(Difference::Invalid)
        );
        let changed = source.replace("\"cash_minor\"", "\"cash_minor\":\"1\",\"cash_minor\"");
        assert_eq!(
            compare(expected, changed.as_bytes()),
            Err(Difference::Invalid)
        );
        let mut bad: serde_json::Value = serde_json::from_slice(expected).unwrap();
        bad["input_sha256"] = serde_json::Value::String("0".repeat(64));
        assert_eq!(
            compare(expected, bad.to_string().as_bytes()),
            Err(Difference::Summary)
        );
        bad["journal"][1]["state"] = serde_json::json!("refused");
        assert_eq!(
            compare(expected, bad.to_string().as_bytes()),
            Err(Difference::Event { seq: 2 })
        );
    }
}

#[test]
fn sealed_json_reports_match_real_exports() {
    use quantforge_core::wire::{Format::Json, export, run};
    for (input, expected) in [
        (include_bytes!("../fixtures/fx01.json").as_slice(), FX01),
        (include_bytes!("../fixtures/fx02.json").as_slice(), FX02),
    ] {
        let proof = run(input, Json).unwrap();
        let exported = export(&proof, Json).unwrap();
        assert_eq!(compare(expected, exported.as_bytes()), Ok(()));
    }
}

#[test]
fn unavailable_markets_require_explicit_nulls_and_no_fake_fee() {
    let closure = std::str::from_utf8(FX02).unwrap();
    for invalid in [
        closure.replace("\"gross_minor\":null,", ""),
        closure.replace("\"rounding_ticks\":null,", ""),
        closure.replace(
            "\"gross_minor\":null",
            "\"gross_minor\":null,\"fee_minor\":null",
        ),
    ] {
        assert_eq!(compare(FX02, invalid.as_bytes()), Err(Difference::Invalid));
    }
}
