use quantforge_core::{market::replay_jsonl, wire::Error};
use serde_json::{Value, json};

const GAP_PRICE: &str = include_str!("../fixtures/fx03.jsonl");
const GAP_TIME: &str = include_str!("../fixtures/fx04.jsonl");
const SAME_SYMBOL: &str = include_str!("../fixtures/fx05.jsonl");

fn run(source: &str) -> Value {
    serde_json::from_str(&replay_jsonl(source.as_bytes()).unwrap()).unwrap()
}

fn append(source: &str, time: u64, event: Value) -> String {
    let mut line: Value = serde_json::from_str(source.lines().last().unwrap()).unwrap();
    line["seq"] = json!(line["seq"].as_u64().unwrap() + 1);
    line["received_ms"] = json!(time);
    line["event"] = event;
    format!("{source}{line}\n")
}

fn observe(source: &str, time: u64, price: &str, depth: &str) -> String {
    append(
        source,
        time,
        json!({"type":"observation","asset":"A","symbol":"DEMO","quantity_scale":2,"price_scale":3,"price_ticks":price,"depth_atoms":depth}),
    )
}

#[test]
fn fx03_only_later_eligible_prices_can_fill() {
    let a = run(GAP_PRICE);
    let b = run(&GAP_PRICE.replace("\"20\"", "\"25\""));
    assert_eq!(
        &a["journal"].as_array().unwrap()[..4],
        &b["journal"].as_array().unwrap()[..4]
    );
    assert_eq!(a["journal"][2]["reserved_minor"], "101");
    assert_eq!(a["journal"][3]["units_atoms"], "0");
    assert_eq!(a["journal"][4]["order_seq"], 3);
    assert_eq!(a["journal"][4]["price_ticks"], "20");
    assert_ne!(
        a["journal"][4]["units_atoms"],
        b["journal"][4]["units_atoms"]
    );
    assert_eq!(a, run(GAP_PRICE));
}

#[test]
fn fx04_missing_data_suspends_entries_and_creates_no_fill() {
    let result = run(GAP_TIME);
    assert_eq!(result["journal"][2]["state"], "gap");
    assert_eq!(result["journal"][3]["reason"], "unavailable");
    assert_eq!(result["cash_minor"], "10000");
    assert_eq!(result["fees_minor"], "0");
}

#[test]
fn fx05_same_symbol_does_not_merge_assets_or_reservations() {
    let result = run(SAME_SYMBOL);
    assert_eq!(result["journal"][4]["reserved_minor"], "202");
    assert_ne!(
        result["positions"]["A"]["units_atoms"],
        result["positions"]["B"]["units_atoms"]
    );
    assert_eq!(result["reserved_minor"], "0");
    let small = run(&SAME_SYMBOL.replace("\"10000\"", "\"101\""));
    assert_eq!(small["journal"][4]["reason"], "insufficient_cash");
    assert_eq!(small["positions"]["B"]["units_atoms"], "0");
    assert_eq!(small["cash_minor"], "0");
}

#[test]
fn reservations_expire_cancel_or_fail_once() {
    let expired = run(&GAP_PRICE.replace("\"received_ms\":2000", "\"received_ms\":92000"));
    assert_eq!(expired["journal"][4]["state"], "expired");
    let pending = GAP_PRICE.lines().take(3).collect::<Vec<_>>().join("\n") + "\n";
    let cancelled = run(&append(
        &pending,
        1100,
        json!({"type":"cancel","asset":"A","order_seq":3}),
    ));
    assert_eq!(cancelled["journal"][3]["state"], "cancelled");
    let failed = run(&GAP_PRICE.replace("\"20\",", "\"20\",\"fail\":true,"));
    assert_eq!(failed["journal"][4]["state"], "failed");
    assert_eq!(failed["cash_minor"], "9999");
    for r in [cancelled, expired, failed] {
        assert_eq!(r["reserved_minor"], "0");
        assert_eq!(r["positions"]["A"]["units_atoms"], "0");
    }
}

#[test]
fn only_explicit_depth_can_partially_fill_and_sales_reconcile() {
    let thin = GAP_PRICE.replace("\"50000\"", "\"75\"");
    assert_eq!(run(&thin)["journal"][4]["reason"], "insufficient_depth");
    let partial = thin.replace("\"full\"", "\"partial_depth\"");
    let r = run(&partial);
    assert_eq!(r["journal"][4]["state"], "partial");
    assert_eq!(r["positions"]["A"]["units_atoms"], "75");
    assert_eq!(r["cash_minor"], "9997");
    let sale = append(
        &partial,
        2000,
        json!({"type":"sell","asset":"A","units_atoms":"75"}),
    );
    let sold = run(&observe(&sale, 3000, "100", "100"));
    assert_eq!(sold["cash_minor"], "10003");
    assert_eq!(sold["positions"]["A"]["units_atoms"], "0");
    assert_eq!(sold["positions"]["A"]["realized_minor"], "3");
    assert_eq!(sold["fees_minor"], "2");
}

#[test]
fn disappearance_never_books_a_sale_and_recovery_keeps_basis() {
    let pending = append(
        GAP_PRICE,
        2001,
        json!({"type":"sell","asset":"A","units_atoms":"5000"}),
    );
    let blocked = append(
        &pending,
        4000,
        json!({"type":"market_unavailable","asset":"A"}),
    );
    let a = run(&blocked);
    assert_eq!(a["positions"]["A"]["units_atoms"], "5000");
    assert_eq!(a["positions"]["A"]["blocked"], true);
    assert_eq!(a["positions"]["A"]["realized_minor"], "0");
    let b = run(&observe(&blocked, 5000, "20", "5000"));
    assert_eq!(b["positions"]["A"]["units_atoms"], "0");
    assert_eq!(b["positions"]["A"]["realized_minor"], "-2");
    let oversold = run(&append(
        GAP_PRICE,
        2001,
        json!({"type":"sell","asset":"A","units_atoms":"5001"}),
    ));
    assert_eq!(oversold["journal"][5]["reason"], "insufficient_units");
}

#[test]
fn invalid_streams_fail_closed() {
    for s in [
        GAP_PRICE.replace("\"seq\":5", "\"seq\":2"),
        GAP_PRICE.replace("FX-03\",\"seq\":3", "FX-04\",\"seq\":3"),
        GAP_PRICE.replace("\"20\"", "\"0\""),
        GAP_PRICE.replace("\"20\"", "null"),
        GAP_PRICE.replace("\"20\"", &format!("\"{}\"", u128::MAX)),
        GAP_PRICE.replace("\"quantity_scale\":2", "\"quantity_scale\":50"),
        GAP_PRICE.replace("\"10000\"", "\"-1\""),
        GAP_PRICE.replace(
            "\"price_ticks\":\"20\"",
            "\"price_ticks\":\"20\",\"unknown\":1",
        ),
    ] {
        assert!(replay_jsonl(s.as_bytes()).is_err(), "{s}");
    }
    assert!(matches!(
        replay_jsonl(GAP_PRICE.replace("2000", "999").as_bytes()),
        Err(Error::ClockRegression { seq: 5 })
    ));
}

#[test]
fn fees_and_slippage_never_spend_the_reserved_surplus() {
    for rate in [0, 1, 25, 100, 9999, 10000] {
        for slip in [0, 1, 250, 5000, 9999] {
            let input = GAP_PRICE
                .replace("\"fee_bps\":0", &format!("\"fee_bps\":{rate}"))
                .replace("\"slippage_bps\":0", &format!("\"slippage_bps\":{slip}"));
            let r = run(&input);
            let row = &r["journal"][4];
            let qty = row["filled_atoms"]
                .as_str()
                .unwrap()
                .parse::<u128>()
                .unwrap();
            let gross = (qty * 20 * (10000 + slip)).div_ceil(10_000_000);
            let fees = (gross * rate).div_ceil(10000) + 1;
            assert_eq!(row["gross_minor"], gross.to_string());
            assert_eq!(row["fee_minor"], fees.to_string());
            assert!(gross + fees <= 101);
            assert_eq!(r["cash_minor"], (10000 - gross - fees).to_string());
            assert_eq!(r["reserved_minor"], "0");
        }
    }
}

#[test]
fn missing_depth_differs_from_zero_and_stale_data() {
    for (field, reason) in [
        ("", "unknown_depth"),
        (",\"depth_atoms\":\"0\"", "zero_depth"),
        (",\"depth_atoms\":\"20\",\"source_ms\":0", "stale"),
    ] {
        let source = GAP_PRICE
            .replace(",\"depth_atoms\":\"50000\"", field)
            .replace("30000", "500");
        let result = run(&source);
        assert_eq!(result["journal"][1]["reason"], reason);
        assert_eq!(result["journal"][2]["state"], "refused");
        assert_eq!(result["fees_minor"], "0");
    }
}

#[test]
fn expired_sell_waits_for_a_valid_observation_without_rebuying() {
    let pending = append(
        GAP_PRICE,
        2000,
        json!({"type":"sell","asset":"A","units_atoms":"5000"}),
    );
    let blocked = append(
        &pending,
        92000,
        json!({"type":"market_unavailable","asset":"A"}),
    );
    let frozen = run(&blocked);
    assert_eq!(frozen["journal"][6]["state"], "expired");
    assert_eq!(frozen["positions"]["A"]["units_atoms"], "5000");
    let result = run(&observe(&blocked, 93000, "20", "5000"));
    assert_eq!(result["journal"][8]["order_seq"], 6);
    assert_eq!(result["positions"]["A"]["units_atoms"], "0");
    assert_eq!(result["cash_minor"], "9998");
}

#[test]
fn exit_failure_limit_reopens_only_after_the_window() {
    let mut source = GAP_PRICE.to_owned();
    let sale = json!({"type":"sell","asset":"A","units_atoms":"5000"});
    for t in [2000, 3000, 4000] {
        source = append(&source, t, sale.clone());
        source = append(
            &source,
            t + 1000,
            json!({"type":"observation","asset":"A","symbol":"DEMO","quantity_scale":2,"price_scale":3,"price_ticks":"20","depth_atoms":"5000","fail":true}),
        );
    }
    source = append(&source, 5000, sale.clone());
    let refused = run(&source);
    assert_eq!(refused["journal"][11]["reason"], "exit_retry_limit");
    assert_eq!(refused["fees_minor"], "4");
    let fresh = observe(&source, 303000, "20", "5000");
    let exit = append(&fresh, 303000, sale);
    let result = run(&observe(&exit, 304000, "20", "5000"));
    assert_eq!(result["positions"]["A"]["units_atoms"], "0");
    assert_eq!(result["fees_minor"], "5");
}

#[test]
fn single_record_session_matches_batch_and_never_uses_future_quotes() {
    use quantforge_core::market::Session;
    let mut lines = GAP_PRICE.lines();
    let mut s = Session::start(lines.next().unwrap().as_bytes()).unwrap();
    for line in lines.by_ref().take(3) {
        s = s.push(line.as_bytes()).unwrap();
    }
    assert_eq!(s.units("A"), 0);
    assert!(s.pending("A"));
    assert_eq!(s.reserved_minor(), 101);
    s = s.push(lines.next().unwrap().as_bytes()).unwrap();
    assert_eq!(s.units("A"), 5000);
    assert_eq!(s.cash_minor(), 9899);
    assert_eq!(s.finish(), replay_jsonl(GAP_PRICE.as_bytes()));
}

#[test]
fn fx06_thin_quote_cannot_fill_a_full_order() {
    let result = run(&GAP_PRICE.replace("\"depth_atoms\":\"50000\"", "\"depth_atoms\":\"1\""));
    assert_eq!(result["journal"][4]["reason"], "insufficient_depth");
    assert_eq!(result["fees_minor"], "0");
    assert_eq!(result["positions"]["A"]["units_atoms"], "0");
}

#[test]
fn fx07_invalid_decimal_rejects_the_document() {
    let bad = GAP_PRICE.replace("\"price_ticks\":\"20\"", "\"price_ticks\":\"20.5\"");
    assert!(replay_jsonl(bad.as_bytes()).is_err());
}

#[test]
fn fx11_incomplete_exit_quote_retains_units_and_explicit_reason() {
    let held = run(GAP_PRICE);
    let intent = append(
        GAP_PRICE,
        2100,
        json!({"type":"sell","asset":"A","units_atoms":held["positions"]["A"]["units_atoms"]}),
    );
    let later = append(
        &intent,
        3300,
        json!({"type":"observation","asset":"A","symbol":"DEMO","quantity_scale":2,"price_scale":3,"price_ticks":"21"}),
    );
    let end = run(&later);
    assert_eq!(end["journal"][6]["reason"], "unknown_depth");
    assert_eq!(held["cash_minor"], end["cash_minor"]);
    assert_eq!(
        held["positions"]["A"]["units_atoms"],
        end["positions"]["A"]["units_atoms"]
    );
}

#[test]
fn fx12_late_correction_does_not_rewrite_the_earlier_fill() {
    let corrected = append(
        GAP_PRICE,
        3100,
        json!({"type":"observation","asset":"A","symbol":"DEMO","quantity_scale":2,"price_scale":3,"price_ticks":"33","depth_atoms":"50000","source_ms":2000}),
    );
    let end = run(&corrected);
    assert_eq!(end["journal"][5]["source_ms"], 2000);
    assert_eq!(
        run(GAP_PRICE)["journal"].as_array().unwrap(),
        &end["journal"].as_array().unwrap()[..5]
    );
}
