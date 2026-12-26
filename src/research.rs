//! One predeclared observation per asset. Only labels can see the suffix.
use crate::{
    Result,
    lab::{self, Exit, History, Policy, Tape, Tick},
};
use serde_json::{Value, json};
use std::collections::BTreeMap;

const MULTIPLES: [u64; 7] = [2, 5, 10, 50, 100, 1000, 10000];

fn ratio(n: usize, d: usize) -> Option<f64> {
    if d == 0 {
        None
    } else {
        Some(n as f64 / d as f64)
    }
}

fn evaluate(series: &[&Tick], p: &Policy) -> Value {
    let mut row = json!({"asset":series[0].asset,"status":"insufficient_history"});
    let Some(prefix) = series.get(..4) else {
        return row;
    };
    let mut h = History::default();
    for tick in &prefix[..3] {
        h.update(tick);
    }
    let features = h.update(prefix[3]);
    let entry = prefix[3];
    let (Some(price), Some(_)) = (entry.price_micros, features.roc_bps) else {
        return row;
    };
    let (signal, rule) = lab::decision("Momentum", entry, &features, p.seed);
    row["signal"] = json!(signal);
    row["rule"] = json!(rule);
    row["decision_ms"] = json!(entry.received_ms);
    row["features"] = json!(features);
    row["entry_depth_atoms"] = json!(entry.depth_atoms);
    row["status"] = json!("incomplete_follow_up");
    let Some(window) = series.get(3..=3 + p.horizon_steps) else {
        return row;
    };
    if window.windows(2).any(|w| {
        w[1].received_ms - w[0].received_ms != 60000
            || (!w[1].closed && w[1].price_micros.is_none())
    }) {
        return row;
    }
    let end = window[p.horizon_steps];
    let mut first = [None; 7];
    let (mut low, mut high) = (price, price);
    let mut peak = price;
    let mut drawdown = 0;
    for tick in &window[1..] {
        let Some(v) = tick.price_micros else { continue };
        high = high.max(v);
        low = low.min(v);
        peak = peak.max(v);
        drawdown = drawdown.max(((peak - v) * 10000).div_ceil(peak));
        for (i, m) in MULTIPLES.iter().enumerate() {
            if first[i].is_none() && v >= price * m {
                first[i] = Some(tick.received_ms - entry.received_ms);
            }
        }
    }
    let bps = |n: u64| (i128::from(n) - i128::from(price)) * 10000 / i128::from(price);
    row["status"] = json!(if end.closed {
        "closed"
    } else if end.depth_atoms == Some(0) {
        "illiquid"
    } else if end.depth_atoms.is_none() {
        "unknown_depth"
    } else {
        "quoted"
    });
    row["end_ms"] = json!(end.received_ms);
    row["exit_depth_atoms"] = json!(end.depth_atoms);
    row["first_hit_ms"] = json!(first);
    row["mfe_bps"] = json!(bps(high).to_string());
    row["mae_bps"] = json!(bps(low).to_string());
    row["price_drawdown_bps"] = json!(drawdown);
    row["end_change_bps"] = json!(end.price_micros.map(|price| bps(price).to_string()));
    row
}

fn score(rows: &[Value], index: usize) -> Value {
    let (mut tp, mut fp, mut tn, mut missed) = (0, 0, 0, 0);
    for r in rows {
        if let (Some(signal), Some(time)) = (r["signal"].as_bool(), r["first_hit_ms"].get(index)) {
            match (signal, !time.is_null()) {
                (true, true) => tp += 1,
                (true, false) => fp += 1,
                (false, true) => missed += 1,
                (false, false) => tn += 1,
            }
        }
    }
    let n = tp + fp + tn + missed;
    let hits = tp + missed;
    let base = ratio(hits, n);
    let precision = ratio(tp, tp + fp);
    // Descriptive Wilson interval. Assets need not be independent.
    let interval = base.map(|q| {
        let z = 1.959963984540054;
        let size = n as f64;
        let norm = 1.0 + z * z / size;
        let center = (q + z * z / (2.0 * size)) / norm;
        let delta = z * ((q * (1.0 - q) + z * z / (4.0 * size)) / size).sqrt() / norm;
        [(center - delta).max(0.0), (center + delta).min(1.0)]
    });
    json!({"multiple":MULTIPLES[index],"evaluated":n,"excluded":rows.len()-n,"hits":hits,
    "tp":tp,"fp":fp,"tn":tn,"fn":missed,"base_rate":base,"wilson_95":interval,
    "precision":precision,"recall":ratio(tp,hits),"f1":ratio(2*tp,2*tp+fp+missed),
    "false_positive_rate":ratio(fp,fp+tn),"false_negative_rate":ratio(missed,hits),
    "lift":precision.zip(base).filter(|(_,b)|*b>0.0).map(|(p,b)|p/b)})
}

fn summaries(tape: &Tape, p: &Policy) -> Result<Value> {
    let mut portfolios = Vec::new();
    for strategy in lab::NAMES {
        let r = lab::run(strategy, tape, p)?;
        portfolios.push(json!({"strategy":strategy,"net_minor":r["net_minor"],"blocked":r["blocked"],"fees_minor":r["ledger"]["fees_minor"],"max_drawdown_bps":r["max_drawdown_bps"]}));
    }
    Ok(json!({"policy":p,"strategies":portfolios}))
}

pub fn study(tape: &Tape, p: &Policy) -> Result<Value> {
    tape.validate()?;
    p.validate()?;
    let mut groups = BTreeMap::new();
    for t in &tape.ticks {
        groups.entry(&t.asset).or_insert_with(Vec::new).push(t);
    }
    let rows: Vec<_> = groups.values().map(|v| evaluate(v, p)).collect();
    let thresholds: Vec<_> = (0..MULTIPLES.len()).map(|i| score(&rows, i)).collect();
    let mut exits = Vec::new();
    for exit in [Exit::Hold, Exit::Timed, Exit::Staged, Exit::Stop] {
        exits.push(summaries(tape, &Policy { exit, ..*p })?);
    }
    let zero = summaries(
        tape,
        &Policy {
            fee_bps: 0,
            slippage_bps: 0,
            fixed_minor: 0,
            ..*p
        },
    )?;
    Ok(
        json!({"schema":"qf-study/1","simulation":true,"synthetic":true,
        "input_sha256":lab::digest(tape)?,"engine":env!("CARGO_PKG_VERSION"),"policy":p,
        "experiment":lab::digest(&("qf-study/1",tape,p,lab::NAMES,env!("CARGO_PKG_VERSION")))?,
        "population":rows.len(),"closed_at_horizon":rows.iter().filter(|r|r["status"]=="closed").count(),
        "signal":"Momentum/1","thresholds":thresholds,"assets":rows,"exits":exits,"zero_cost":zero,
        "inference":"insufficient independent observed data for training, calibration or validation"}),
    )
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn future_changes_relabel_outcome_without_changing_signal() {
        let mut tape = lab::demo();
        let p: Policy = toml::from_str(lab::POLICY).unwrap();
        tape.ticks.retain(|t| t.asset == "KITE");
        let analyze = |t: &Tape| evaluate(&t.ticks.iter().collect::<Vec<_>>(), &p);
        let a = analyze(&tape);
        assert_eq!(a["first_hit_ms"][0], 600000);
        tape.ticks[13].price_micros = Some(1120);
        let b = analyze(&tape);
        assert_eq!(a["features"], b["features"]);
        assert_eq!(a["signal"], b["signal"]);
        assert_eq!(b["mae_bps"], "-9900");
        assert_eq!(score(&[b], 0)["fp"], 1);
        tape.ticks[9].price_micros = None;
        let c = analyze(&tape);
        assert_eq!(score(&[c], 0)["excluded"], 1);
    }
}
