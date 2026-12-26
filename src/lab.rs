//! Finite synthetic research protocol. One causal pass per strategy.
use quantforge_core::{market::Session, wire::MAX_SAFE_INTEGER};
use serde::{Deserialize, Serialize};
use serde_json::{Value, json};
use sha2::{Digest, Sha256};
use std::collections::BTreeMap;

use crate::Result;

pub const POLICY: &str = include_str!("../config/demo.toml");
pub const NAMES: [&str; 5] = [
    "NoTrade",
    "BuyAndHold",
    "RandomSeeded",
    "Momentum",
    "VolumeBreakout",
];

#[derive(Debug, Clone, Copy, Serialize, Deserialize, PartialEq, Eq)]
#[serde(rename_all = "snake_case")]
pub enum Exit {
    Hold,
    Timed,
    Staged,
    Stop,
}

#[derive(Debug, Clone, Deserialize, Serialize)]
#[serde(deny_unknown_fields)]
pub struct Policy {
    pub capital_minor: u64,
    pub budget_minor: u64,
    pub fixed_minor: u64,
    pub fee_bps: u16,
    pub slippage_bps: u16,
    pub latency_ms: u64,
    pub seed: u64,
    pub exit: Exit,
    pub horizon_steps: usize,
    pub max_positions: usize,
    pub max_drawdown_bps: u16,
}

impl Policy {
    pub fn validate(&self) -> Result<()> {
        if self.capital_minor == 0
            || self.capital_minor > 1_000_000_000
            || self.budget_minor == 0
            || self.budget_minor > self.capital_minor
            || self.fixed_minor >= self.budget_minor
            || self.fee_bps > 10000
            || self.slippage_bps >= 10000
            || self.latency_ms >= 90000
            || !(2..=1000).contains(&self.horizon_steps)
            || !(1..=16).contains(&self.max_positions)
            || self.max_drawdown_bps > 10000
            || self.seed > MAX_SAFE_INTEGER
        {
            return Err("invalid policy bounds".into());
        }
        Ok(())
    }
}

#[derive(Debug, Clone, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct Tick {
    pub received_ms: u64,
    pub asset: String,
    pub price_micros: Option<u64>,
    pub depth_atoms: Option<u64>,
    pub volume_usd: Option<u64>,
    pub closed: bool,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct Tape {
    pub schema: String,
    pub synthetic: bool,
    pub ticks: Vec<Tick>,
}

impl Tape {
    pub fn validate(&self) -> Result<()> {
        if self.schema != "qf-tape/1"
            || !self.synthetic
            || self.ticks.is_empty()
            || self.ticks.len() > 1500
        {
            return Err("expected qf-tape/1 with 1..1500 synthetic records".into());
        }
        let mut last = BTreeMap::new();
        let mut now = 0;
        for t in &self.ticks {
            if t.asset.is_empty()
                || t.asset.len() > 24
                || !t
                    .asset
                    .bytes()
                    .all(|b| b.is_ascii_uppercase() || b.is_ascii_digit() || b == b'_')
                || t.received_ms < now
                || t.received_ms > MAX_SAFE_INTEGER
                || last.insert(&t.asset, t.received_ms) == Some(t.received_ms)
                || last.len() > 16
                || t.price_micros
                    .is_some_and(|p| p == 0 || p > 1_000_000_000_000)
                || t.volume_usd.is_some_and(|v| v > MAX_SAFE_INTEGER)
                || t.depth_atoms.is_some_and(|v| v > MAX_SAFE_INTEGER)
                || (t.closed && (t.price_micros.is_some() || t.depth_atoms.is_some_and(|v| v > 0)))
            {
                return Err("invalid synthetic observation, identity or time order".into());
            }
            now = t.received_ms;
        }
        Ok(())
    }
}

pub fn demo() -> Tape {
    let mut ticks = Vec::new();
    for i in 0..=24u64 {
        for (asset, price) in [
            (
                "KITE",
                100_000 + 4_000 * i + if i >= 13 { 96_000 } else { 0 },
            ),
            ("DUST", 100_000 - 4_100 * i),
            ("REEF", 100_000 + i * 700),
            (
                "ECHO",
                100_000
                    + if (9..15).contains(&i) {
                        (i - 8) * 16_000
                    } else {
                        (i % 4) * 1200
                    },
            ),
        ] {
            let closed = asset == "REEF" && i >= 12;
            ticks.push(Tick {
                received_ms: i * 60_000,
                asset: asset.into(),
                price_micros: (!closed).then_some(price),
                depth_atoms: Some(if closed { 0 } else { 2_000_000 }),
                volume_usd: (!closed).then_some(if asset == "ECHO" && i == 8 {
                    140_000
                } else {
                    5_000 + (i % 5) * 500
                }),
                closed,
            });
        }
    }
    Tape {
        schema: "qf-tape/1".into(),
        synthetic: true,
        ticks,
    }
}

pub fn digest(value: &impl Serialize) -> Result<String> {
    Ok(format!("{:x}", Sha256::digest(serde_json::to_vec(value)?)))
}

#[derive(Default)]
pub(crate) struct History<'a> {
    ticks: Vec<&'a Tick>,
    entered: Option<(usize, u64)>,
    scaled_out: bool,
    requested: bool,
    last_mark: Option<u64>,
}

#[derive(Default, Serialize)]
pub struct Features {
    pub roc_bps: Option<i64>,
    pub relative_volume: Option<f64>,
    pub sma_micros: Option<f64>,
    pub volatility: Option<f64>,
}

impl<'a> History<'a> {
    pub(crate) fn update(&mut self, t: &'a Tick) -> Features {
        if self
            .ticks
            .last()
            .is_some_and(|prev| t.received_ms - prev.received_ms != 60_000)
            || t.price_micros.is_none()
        {
            self.ticks.clear();
        }
        let mut result = Features::default();
        if let Some(price) = t.price_micros {
            self.last_mark = Some(price);
            if let Some(window) = self.ticks.last_chunk::<3>() {
                let sum: Option<u64> = window.iter().map(|x| x.volume_usd).sum();
                if let (Some(v), Some(total)) = (t.volume_usd, sum)
                    && total > 0
                {
                    result.relative_volume = Some(v as f64 * 3.0 / total as f64);
                }
                if let [Some(a), Some(b), Some(c)] = window.map(|p| p.price_micros) {
                    result.roc_bps =
                        Some(((i128::from(price) - i128::from(a)) * 10000 / i128::from(a)) as i64);
                    result.sma_micros = Some((b + c + price) as f64 / 3.0);
                    let returns = [a, b, c, price]
                        .windows(2)
                        .map(|w| (w[1] as f64 / w[0] as f64).ln().powi(2))
                        .sum::<f64>();
                    result.volatility = Some(returns.sqrt());
                }
            }
        }
        self.ticks.push(t);
        result
    }
}

pub(crate) fn decision(name: &str, t: &Tick, f: &Features, seed: u64) -> (bool, &'static str) {
    match name {
        "BuyAndHold" => (true, "first observation"),
        "RandomSeeded" => {
            let mut rng = Sha256::new();
            rng.update(seed.to_le_bytes());
            rng.update(t.received_ms.to_le_bytes());
            rng.update(t.asset.as_bytes());
            (rng.finalize()[0] < 32, "seeded draw below 32/256")
        }
        "Momentum" => match f.roc_bps {
            Some(v) => (v >= 1000, "3-minute change >= 10%"),
            None => (false, "missing price window"),
        },
        "VolumeBreakout" => match f.relative_volume {
            Some(v) => (v >= 3.0, "relative volume >= 3"),
            None => (false, "missing volume window"),
        },
        _ => (false, "cash benchmark"),
    }
}

fn line(seq: u64, time: u64, event: Value) -> Result<Vec<u8>> {
    Ok(serde_json::to_vec(
        &json!({"schema":"qf-market/1","synthetic":true,"dataset":"research","seq":seq,"received_ms":time,"event":event}),
    )?)
}

#[derive(Default)]
struct Valuation<'a> {
    liquid: u128,
    marked: u128,
    blocked: Vec<&'a str>,
    exits: BTreeMap<&'a str, u128>,
}

// USD microticks × hundredths of a token / 10^6 gives USD cents.
fn value<'a>(
    s: &Session,
    histories: &BTreeMap<&'a str, History>,
    p: &Policy,
    now: u64,
) -> Result<Valuation<'a>> {
    let mut liquid = s.cash_minor();
    let mut marked = liquid;
    let mut blocked = Vec::new();
    let mut exits = BTreeMap::new();
    for (asset, h) in histories {
        let units = s.units(asset);
        if units == 0 {
            continue;
        }
        let Some(t) = h.ticks.last() else { continue };
        let gross = units
            .checked_mul(u128::from(h.last_mark.ok_or("missing mark")?))
            .ok_or("mark overflow")?;
        marked = marked
            .checked_add(gross / 1_000_000)
            .ok_or("value overflow")?;
        if now - t.received_ms > 75_000
            || t.price_micros.is_none()
            || t.depth_atoms.is_none_or(|d| u128::from(d) < units)
        {
            blocked.push(*asset);
            continue;
        }
        let proceeds = gross
            .checked_mul(10_000 - u128::from(p.slippage_bps))
            .ok_or("value overflow")?
            / 10_000_000_000;
        let fee = proceeds
            .checked_mul(u128::from(p.fee_bps))
            .ok_or("fee overflow")?
            .div_ceil(10_000)
            + u128::from(p.fixed_minor);
        if proceeds < fee || proceeds == 0 {
            blocked.push(*asset);
        } else {
            exits.insert(*asset, proceeds - fee);
            liquid = liquid.checked_add(proceeds - fee).ok_or("value overflow")?;
        }
    }
    Ok(Valuation {
        liquid,
        marked,
        blocked,
        exits,
    })
}

pub(crate) fn run(name: &str, tape: &Tape, p: &Policy) -> Result<Value> {
    let mut s = Session::start(&line(
        1,
        0,
        json!({"type":"start","currency":"USD","scale":2,"initial_minor":p.capital_minor.to_string(),
        "latency_ms":p.latency_ms,"max_age_ms":75000,"slippage_bps":p.slippage_bps,"fee_bps":p.fee_bps,"fixed_minor":p.fixed_minor.to_string(),"model":"full"}),
    )?)?;
    let mut histories: BTreeMap<&str, History> = BTreeMap::new();
    let mut decisions = Vec::new();
    let mut equity = Vec::new();
    let mut peak = u128::from(p.capital_minor);
    let mut dd = 0;
    let mut seq = 1;
    let mut last = Valuation::default();
    for (step, t) in tape.ticks.iter().enumerate() {
        let id = t.asset.as_str();
        let now = t.received_ms;
        let event = match t.price_micros {
            Some(price) => {
                json!({"type":"observation","asset":id,"symbol":id,"price_scale":6,"quantity_scale":2,"price_ticks":price.to_string(),"depth_atoms":t.depth_atoms.map(|v|v.to_string())})
            }
            None => json!({"type":if t.closed{"market_unavailable"}else{"gap"},"asset":id}),
        };
        let before = s.units(id);
        seq += 1;
        s = s.push(&line(seq, now, event)?)?;
        let units = s.units(id);
        let h = histories.entry(id).or_default();
        let features = h.update(t);
        if before == 0 && units > 0 {
            h.entered = Some((step, t.price_micros.ok_or("missing fill price")?));
        }
        if units < before {
            h.scaled_out = true;
        }
        last = value(&s, &histories, p, now)?;
        peak = peak.max(last.liquid);
        dd = dd.max(
            (peak - last.liquid)
                .checked_mul(10000)
                .ok_or("drawdown overflow")?
                .div_ceil(peak),
        );
        equity.push(json!({"ms":now,"minor":last.liquid.to_string(),"marked_minor":last.marked.to_string()}));
        let active = histories
            .keys()
            .filter(|a| s.units(a) > 0 || s.pending(a))
            .count();
        let h = histories.get_mut(id).ok_or("missing asset")?;
        let mut action = "abstain";
        let mut order = None;
        let reason;
        if t.closed || t.price_micros.is_none() || t.depth_atoms.is_none_or(|d| d == 0) {
            reason = "unavailable depth or price";
        } else if s.pending(id) {
            reason = "pending";
        } else if let Some((entry, price)) = h.entered {
            let age = (now - tape.ticks[entry].received_ms) / 60_000;
            let horizon = p.horizon_steps as u64;
            let half =
                p.exit == Exit::Staged && !h.scaled_out && age >= horizon / 2 && age < horizon;
            let stop =
                p.exit == Exit::Stop && t.price_micros.is_some_and(|v| v * 100 <= price * 80);
            if units > 0 && (half || stop || (p.exit != Exit::Hold && age >= horizon)) {
                action = "sell";
                reason = if half {
                    "half horizon"
                } else if stop {
                    "20% decline"
                } else {
                    "time horizon"
                };
                let amount = if half { units.div_ceil(2) } else { units };
                order = Some(json!({"type":"sell","asset":id,"units_atoms":amount.to_string()}));
            } else {
                reason = if units == 0 {
                    "position closed"
                } else {
                    "hold"
                };
            }
        } else {
            let (signal, rule) = decision(name, t, &features, p.seed);
            if !signal || h.requested {
                reason = if h.requested { "attempted" } else { rule };
            } else if active >= p.max_positions {
                reason = "position cap";
            } else if dd >= u128::from(p.max_drawdown_bps) {
                reason = "drawdown limit";
            } else if s
                .cash_minor()
                .checked_sub(s.reserved_minor())
                .ok_or("reservation invariant")?
                < u128::from(p.budget_minor)
            {
                reason = "cash limit";
            } else {
                action = "buy";
                reason = rule;
                h.requested = true;
                order = Some(
                    json!({"type":"buy","asset":id,"budget_minor":p.budget_minor.to_string()}),
                );
            }
        }
        decisions.push(json!({"asof_seq":seq,"ms":now,"asset":id,"action":action,"reason":reason,"features":features}));
        if let Some(event) = order {
            seq += 1;
            s = s.push(&line(seq, now, event)?)?;
        }
    }
    let ledger: Value = serde_json::from_str(&s.finish()?)?;
    let net = i128::try_from(last.liquid)?
        .checked_sub(p.capital_minor.into())
        .ok_or("net overflow")?;
    let mut realized = 0i128;
    let mut basis = 0u128;
    let mut contributions = BTreeMap::new();
    let mut total = 0i128;
    let (mut best, mut best_profit) = (None, 0i128);
    for (asset, pos) in ledger["positions"].as_object().ok_or("positions")? {
        let closed = pos["realized_minor"]
            .as_str()
            .ok_or("realized")?
            .parse::<i128>()?;
        let cost = pos["basis_minor"]
            .as_str()
            .ok_or("basis")?
            .parse::<u128>()?;
        realized = realized.checked_add(closed).ok_or("realized overflow")?;
        basis = basis.checked_add(cost).ok_or("basis overflow")?;
        let exit = last.exits.get(asset.as_str()).copied().unwrap_or_default();
        let held = i128::try_from(exit)?
            .checked_sub(i128::try_from(cost)?)
            .ok_or("holding overflow")?;
        let profit = closed.checked_add(held).ok_or("contribution overflow")?;
        contributions.insert(asset, profit.to_string());
        total = total.checked_add(profit).ok_or("total overflow")?;
        if profit > best_profit {
            best = Some(asset);
            best_profit = profit;
        }
    }
    if total != net {
        return Err("portfolio contributions do not reconcile".into());
    }
    let remainder = net.checked_sub(best_profit).ok_or("attribution overflow")?;
    let fragility = json!({"best_asset":best,"without_best_minor":remainder.to_string(),
        "profit_depends_on_best":net>0&&remainder<=0,"contributions_minor":contributions});
    let cash = ledger["cash_minor"]
        .as_str()
        .ok_or("cash")?
        .parse::<u128>()?;
    let unrealized = i128::try_from(last.marked - cash)?
        .checked_sub(i128::try_from(basis)?)
        .ok_or("unrealized overflow")?;
    Ok(
        json!({"strategy":name,"version":1,"net_minor":net.to_string(),"liquidation_minor":last.liquid.to_string(),"marked_minor":last.marked.to_string(),
        "unrealized_minor":unrealized.to_string(),"realized_minor":realized.to_string(),"blocked":last.blocked.len(),"blocked_assets":last.blocked,"max_drawdown_bps":dd,
        "fragility":fragility,"decisions":decisions,"equity":equity,"ledger":ledger}),
    )
}

pub fn compare(tape: &Tape, policy: &Policy) -> Result<Value> {
    tape.validate()?;
    policy.validate()?;
    let strategies = NAMES
        .iter()
        .map(|name| run(name, tape, policy))
        .collect::<Result<Vec<_>>>()?;
    Ok(
        json!({"schema":"qf-comparison/1","simulation":true,"synthetic":true,"engine":env!("CARGO_PKG_VERSION"),
        "input_sha256":digest(tape)?,"experiment":digest(&(tape,policy,NAMES,env!("CARGO_PKG_VERSION")))?,
        "policy":policy,"tape":tape,"strategies":strategies}),
    )
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn fx09_identifies_dependency_on_one_winner() {
        let p: Policy = toml::from_str(POLICY).unwrap();
        let r = run("Momentum", &demo(), &p).unwrap();
        assert_eq!(r["fragility"]["best_asset"], "KITE");
        assert_eq!(
            r["fragility"]["without_best_minor"],
            r["fragility"]["contributions_minor"]["ECHO"]
        );
        assert_eq!(r["fragility"]["profit_depends_on_best"], true);
    }
    #[test]
    fn fx10_flat_prices_expose_impact_of_costs_against_cash() {
        let p: Policy = toml::from_str(POLICY).unwrap();
        let mut tape = demo();
        tape.ticks.retain(|t| t.asset == "KITE");
        for t in &mut tape.ticks {
            t.price_micros = Some(100000);
        }
        let report = compare(&tape, &p).unwrap();
        let hold = &report["strategies"][1];
        assert_eq!(report["strategies"][0]["net_minor"], "0");
        assert_ne!(hold["ledger"]["fees_minor"], "0");
        assert!(hold["net_minor"].as_str().unwrap().starts_with('-'));
    }
    #[test]
    fn feature_windows_and_missing_data() {
        let tape = demo();
        let mut h = History::default();
        for t in tape.ticks.iter().step_by(4).take(3) {
            assert!(h.update(t).roc_bps.is_none());
        }
        let f = h.update(&tape.ticks[12]);
        assert_eq!(f.roc_bps, Some(1200));
        assert_eq!(f.sma_micros, Some(108000.0));
        assert!((f.relative_volume.unwrap() - 6500.0 / 5500.0).abs() < 1e-10);
        let mut missing = tape.ticks[16].clone();
        missing.price_micros = None;
        assert!(h.update(&missing).roc_bps.is_none());
        assert!(h.update(&tape.ticks[20]).volatility.is_none());
    }
    #[test]
    fn decisions_and_equity_are_prefix_invariant() {
        let mut tape = demo();
        let p: Policy = toml::from_str(POLICY).unwrap();
        let a = compare(&tape, &p).unwrap();
        for t in &mut tape.ticks[60..] {
            if !t.closed {
                t.price_micros = Some(1);
            }
        }
        let b = compare(&tape, &p).unwrap();
        for i in 0..NAMES.len() {
            for field in ["equity", "decisions"] {
                let prefix =
                    |d: &Value| d["strategies"][i][field].as_array().unwrap()[..60].to_vec();
                assert_eq!(prefix(&a), prefix(&b));
            }
        }
    }
    #[test]
    fn exit_methods_respect_remaining_cost_basis_and_net_losses() {
        let mut p: Policy = toml::from_str(POLICY).unwrap();
        for exit in [Exit::Timed, Exit::Stop, Exit::Staged] {
            p.exit = exit;
            let r = run("BuyAndHold", &demo(), &p).unwrap();
            let positions = r["ledger"]["positions"].as_object().unwrap();
            assert!(
                positions
                    .values()
                    .all(|v| v["basis_minor"] == "0" || v["units_atoms"] != "0")
            );
            assert!(
                r["ledger"]["positions"]["DUST"]["realized_minor"]
                    .as_str()
                    .unwrap()
                    .starts_with('-')
            );
        }
    }
}
