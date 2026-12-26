//! Synthetic market replay with a virtual reception clock.
//!
//! The first line configures the ledger. Later lines carry observations,
//! intentions or availability changes. Only a later sequence with a fresh
//! observation can settle an order. One order per asset can be pending.
//! Cash includes reservations. A gap never liquidates a position.
//!
//! The full model requires sufficient executable depth for the entire order.
//! The optional partial-depth model consumes at most the quoted atoms once
//! and cancels any remainder. Full and partial trades both use adverse prices,
//! round buy debits and positive fees up, and round sale proceeds down.

use crate::wire::{self, Decimal, Error, MAX_BYTES, MAX_EVENTS, MAX_SAFE_INTEGER, Object};
use crate::{ErrorKind, ReplayError};
use serde::{Deserialize, Serialize};
use std::collections::BTreeMap;

const SCHEMA: &str = "qf-market/1";
const BPS: u128 = 10_000;
const EXPIRY_MS: u64 = 90_000;
const MAX_ASSETS: usize = 64;

#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct Line {
    schema: String,
    synthetic: bool,
    dataset: String,
    seq: u64,
    received_ms: u64,
    event: Object<Action>,
}

#[derive(Deserialize, Serialize, Clone, Copy)]
#[serde(rename_all = "snake_case")]
enum Model {
    Full,
    PartialDepth,
}

#[derive(Deserialize, Serialize)]
#[serde(deny_unknown_fields)]
struct Settings {
    currency: String,
    scale: u8,
    initial_minor: Decimal,
    latency_ms: u64,
    max_age_ms: u64,
    slippage_bps: u16,
    fee_bps: u16,
    fixed_minor: Decimal,
    model: Model,
}

#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct Quote {
    asset: String,
    symbol: String,
    quantity_scale: u8,
    price_scale: u8,
    price_ticks: Decimal,
    depth_atoms: Option<Decimal>,
    source_ms: Option<u64>,
    #[serde(default)]
    fail: bool,
}

#[derive(Deserialize)]
#[serde(tag = "type", rename_all = "snake_case", deny_unknown_fields)]
enum Action {
    Start(Settings),
    Observation(Quote),
    Buy {
        asset: String,
        budget_minor: Decimal,
    },
    Sell {
        asset: String,
        units_atoms: Decimal,
    },
    Gap {
        asset: String,
    },
    MarketUnavailable {
        asset: String,
    },
    Cancel {
        asset: String,
        order_seq: u64,
    },
}

impl Action {
    fn asset(&self) -> &str {
        match self {
            Self::Start(_) => "",
            Self::Observation(q) => &q.asset,
            Self::Buy { asset, .. }
            | Self::Sell { asset, .. }
            | Self::Gap { asset }
            | Self::MarketUnavailable { asset }
            | Self::Cancel { asset, .. } => asset,
        }
    }
}

#[derive(Clone, Copy, Serialize)]
#[serde(rename_all = "snake_case")]
enum Request {
    Buy(Decimal),
    Sell(Decimal),
}

#[derive(Clone, Copy, Serialize)]
struct Order {
    seq: u64,
    requested_ms: u64,
    request: Request,
    retry: bool,
}

#[derive(Serialize)]
struct Position {
    symbol: String,
    quantity_scale: u8,
    price_scale: u8,
    units_atoms: Decimal,
    basis_minor: Decimal,
    #[serde(serialize_with = "signed")]
    realized_minor: i128,
    blocked: bool,
    pending: Option<Order>,
    exit_failures_ms: Vec<u64>,
    last_ms: u64,
}

fn signed<S: serde::Serializer>(value: &i128, s: S) -> Result<S::Ok, S::Error> {
    s.collect_str(value)
}

#[derive(Serialize)]
struct Account {
    cash_minor: Decimal,
    reserved_minor: Decimal,
    fees_minor: Decimal,
}

#[derive(Serialize)]
struct Report {
    schema: &'static str,
    engine_version: &'static str,
    cost_model: &'static str,
    synthetic: bool,
    dataset: String,
    settings: Settings,
    #[serde(flatten)]
    account: Account,
    positions: BTreeMap<String, Position>,
    journal: Vec<Row>,
}

#[derive(Serialize)]
struct Row {
    seq: u64,
    received_ms: u64,
    asset: String,
    state: &'static str,
    reason: Option<&'static str>,
    order_seq: Option<u64>,
    request: Option<Request>,
    price_ticks: Option<Decimal>,
    source_ms: Option<u64>,
    depth_atoms: Option<Decimal>,
    rounding: Option<Rounding>,
    filled_atoms: Decimal,
    gross_minor: Decimal,
    fee_minor: Decimal,
    cash_minor: Decimal,
    reserved_minor: Decimal,
    units_atoms: Decimal,
}

#[derive(Serialize)]
struct Rounding {
    gross_numerator: Decimal,
    gross_denominator: Decimal,
    fee_numerator: Decimal,
    unfilled_atoms: Decimal,
    unused_minor: Decimal,
}

impl Row {
    fn new(line: &Line, asset: &str) -> Self {
        Self {
            seq: line.seq,
            received_ms: line.received_ms,
            asset: asset.into(),
            state: "observed",
            reason: None,
            order_seq: None,
            request: None,
            price_ticks: None,
            source_ms: None,
            depth_atoms: None,
            rounding: None,
            filled_atoms: Decimal(0),
            gross_minor: Decimal(0),
            fee_minor: Decimal(0),
            cash_minor: Decimal(0),
            reserved_minor: Decimal(0),
            units_atoms: Decimal(0),
        }
    }

    fn refuse(&mut self, reason: &'static str) {
        self.state = "refused";
        self.reason = Some(reason);
    }
}

fn rejected(seq: u64, kind: ErrorKind) -> Error {
    Error::Replay(ReplayError { seq, kind })
}

fn invalid(line: usize) -> Error {
    Error::InvalidRecord { line, column: 0 }
}

fn identifier(s: &str) -> bool {
    (1..=64).contains(&s.len())
        && s.bytes()
            .all(|b| b.is_ascii_alphanumeric() || b"_-.".contains(&b))
}

impl Position {
    fn new(q: &Quote) -> Self {
        Self {
            symbol: q.symbol.clone(),
            quantity_scale: q.quantity_scale,
            price_scale: q.price_scale,
            units_atoms: Decimal(0),
            basis_minor: Decimal(0),
            realized_minor: 0,
            blocked: false,
            pending: None,
            exit_failures_ms: Vec::new(),
            last_ms: 0,
        }
    }

    fn release(&mut self, account: &mut Account, order: Order) -> Result<(), Error> {
        if let Request::Buy(amount) = order.request {
            account.reserved_minor.0 = account
                .reserved_minor
                .0
                .checked_sub(amount.0)
                .ok_or(Error::Encoding)?;
        }
        self.pending = None;
        Ok(())
    }

    fn request(
        &mut self,
        account: &mut Account,
        row: &mut Row,
        request: Request,
    ) -> Result<(), Error> {
        row.order_seq = Some(row.seq);
        row.request = Some(request);
        if self.pending.is_some() {
            row.refuse("pending_order");
        } else if self.blocked {
            row.refuse("unavailable");
        } else if matches!(request, Request::Sell(_)) && self.exit_failures_ms.len() >= 3 {
            row.refuse("exit_retry_limit");
        } else {
            match request {
                Request::Buy(amount) => {
                    if amount.0 == 0 {
                        row.refuse("invalid_budget");
                        return Ok(());
                    }
                    if amount.0
                        > account
                            .cash_minor
                            .0
                            .checked_sub(account.reserved_minor.0)
                            .ok_or(Error::Encoding)?
                    {
                        row.refuse("insufficient_cash");
                        return Ok(());
                    }
                    account.reserved_minor.0 = account
                        .reserved_minor
                        .0
                        .checked_add(amount.0)
                        .ok_or(Error::Encoding)?;
                }
                Request::Sell(atoms) if atoms.0 == 0 || atoms.0 > self.units_atoms.0 => {
                    row.refuse("insufficient_units");
                    return Ok(());
                }
                Request::Sell(_) => {}
            }
            self.pending = Some(Order {
                seq: row.seq,
                requested_ms: row.received_ms,
                request,
                retry: false,
            });
            row.state = "pending";
        }
        Ok(())
    }

    fn observe(
        &mut self,
        q: &Quote,
        settings: &Settings,
        account: &mut Account,
        row: &mut Row,
    ) -> Result<(), Error> {
        row.source_ms = q.source_ms;
        row.price_ticks = Some(q.price_ticks);
        self.last_ms = row.received_ms;
        row.depth_atoms = q.depth_atoms;
        self.blocked = q
            .source_ms
            .is_some_and(|ms| row.received_ms - ms > settings.max_age_ms)
            || q.depth_atoms.is_none_or(|d| d.0 == 0);
        if self.blocked {
            row.state = "unavailable";
            row.reason = Some(match q.depth_atoms {
                None => "unknown_depth",
                Some(Decimal(0)) => "zero_depth",
                _ => "stale",
            });
            return Ok(());
        }
        let Some(order) = self.pending else {
            return Ok(());
        };
        if row.received_ms - order.requested_ms < settings.latency_ms {
            return Ok(());
        }
        row.order_seq = Some(order.seq);
        row.request = Some(order.request);
        if order.retry {
            row.reason = Some("exit_retry");
        }
        self.release(account, order)?;
        let overflow = || rejected(row.seq, ErrorKind::ArithmeticOverflow);
        let fixed = settings.fixed_minor.0;
        if matches!(order.request, Request::Buy(budget) if budget.0 <= fixed) {
            row.refuse("fee_exceeds_budget");
            return Ok(());
        }
        if q.fail {
            let available = account
                .cash_minor
                .0
                .checked_sub(account.reserved_minor.0)
                .ok_or(Error::Encoding)?;
            if available < fixed {
                row.refuse("insufficient_failure_fee");
                return Ok(());
            }
            account.cash_minor.0 = account
                .cash_minor
                .0
                .checked_sub(fixed)
                .ok_or_else(overflow)?;
            account.fees_minor.0 = account
                .fees_minor
                .0
                .checked_add(fixed)
                .ok_or_else(overflow)?;
            row.state = "failed";
            if matches!(order.request, Request::Sell(_)) {
                self.exit_failures_ms.push(row.received_ms);
            }
            row.fee_minor = Decimal(fixed);
            row.reason = Some("simulated_failure");
            return Ok(());
        }

        // Adverse price in minor units per atom, kept as a ratio until booking.
        let buy = matches!(order.request, Request::Buy(_));
        let slip = u128::from(settings.slippage_bps);
        let price = q
            .price_ticks
            .0
            .checked_mul(if buy { BPS + slip } else { BPS - slip })
            .ok_or_else(overflow)?;
        let exponent = u32::from(q.price_scale + q.quantity_scale - settings.scale);
        let divisor = 10u128
            .checked_pow(exponent)
            .and_then(|d| d.checked_mul(BPS))
            .ok_or_else(overflow)?;
        let rate = u128::from(settings.fee_bps);
        let requested = match order.request {
            Request::Buy(budget) => {
                let net = budget.0.checked_sub(fixed).ok_or_else(overflow)?;
                let nominal = net.checked_mul(BPS).ok_or_else(overflow)? / (BPS + rate);
                nominal.checked_mul(divisor).ok_or_else(overflow)? / price
            }
            Request::Sell(quantity) => quantity.0,
        };
        let depth = q.depth_atoms.ok_or(Error::Encoding)?.0;
        if requested == 0 {
            row.refuse("below_one_atom");
            return Ok(());
        }
        if requested > depth && matches!(settings.model, Model::Full) {
            row.refuse("insufficient_depth");
            return Ok(());
        }
        let quantity = requested.min(depth);
        let product = quantity.checked_mul(price).ok_or_else(overflow)?;
        let gross = if buy {
            product.div_ceil(divisor)
        } else {
            product / divisor
        };
        let fee_product = gross.checked_mul(rate).ok_or_else(overflow)?;
        let fee = fee_product
            .div_ceil(BPS)
            .checked_add(fixed)
            .ok_or_else(overflow)?;
        if gross == 0 || (!buy && gross < fee) {
            row.refuse("insufficient_proceeds");
            return Ok(());
        }
        // This account is local to the replay. Any arithmetic error drops the whole result.
        let mut unused = 0;
        match order.request {
            Request::Buy(budget) => {
                let debit = gross.checked_add(fee).ok_or_else(overflow)?;
                if debit > budget.0 {
                    return Err(Error::Encoding);
                }
                unused = budget.0 - debit;
                account.cash_minor.0 = account
                    .cash_minor
                    .0
                    .checked_sub(debit)
                    .ok_or_else(overflow)?;
                self.basis_minor.0 = self.basis_minor.0.checked_add(debit).ok_or_else(overflow)?;
                self.units_atoms.0 = self
                    .units_atoms
                    .0
                    .checked_add(quantity)
                    .ok_or_else(overflow)?;
            }
            Request::Sell(_) => {
                let credit = gross.checked_sub(fee).ok_or_else(overflow)?;
                let cost = if quantity == self.units_atoms.0 {
                    self.basis_minor.0
                } else {
                    self.basis_minor
                        .0
                        .checked_mul(quantity)
                        .ok_or_else(overflow)?
                        / self.units_atoms.0
                };
                let delta = i128::try_from(credit)
                    .ok()
                    .and_then(|c| c.checked_sub(i128::try_from(cost).ok()?))
                    .ok_or_else(overflow)?;
                self.realized_minor = self
                    .realized_minor
                    .checked_add(delta)
                    .ok_or_else(overflow)?;
                self.basis_minor.0 = self.basis_minor.0.checked_sub(cost).ok_or_else(overflow)?;
                self.units_atoms.0 = self
                    .units_atoms
                    .0
                    .checked_sub(quantity)
                    .ok_or_else(overflow)?;
                account.cash_minor.0 = account
                    .cash_minor
                    .0
                    .checked_add(credit)
                    .ok_or_else(overflow)?;
            }
        }
        account.fees_minor.0 = account.fees_minor.0.checked_add(fee).ok_or_else(overflow)?;
        row.rounding = Some(Rounding {
            gross_numerator: Decimal(if buy {
                (divisor - product % divisor) % divisor
            } else {
                product % divisor
            }),
            gross_denominator: Decimal(divisor),
            fee_numerator: Decimal((BPS - fee_product % BPS) % BPS),
            unfilled_atoms: Decimal(requested - quantity),
            unused_minor: Decimal(unused),
        });
        row.state = if requested > quantity {
            "partial"
        } else {
            "filled"
        };
        row.gross_minor = Decimal(gross);
        row.fee_minor = Decimal(fee);
        row.filled_atoms = Decimal(quantity);
        Ok(())
    }
}

impl Report {
    fn record(&mut self, mut row: Row) {
        row.cash_minor = self.account.cash_minor;
        row.reserved_minor = self.account.reserved_minor;
        if let Some(position) = self.positions.get(&row.asset) {
            row.units_atoms = position.units_atoms;
        }
        self.journal.push(row);
    }

    fn advance(&mut self, line: &Line) -> Result<(), Error> {
        for (asset, p) in &mut self.positions {
            p.exit_failures_ms
                .retain(|ms| line.received_ms - *ms < 300_000);
            if line.received_ms - p.last_ms > self.settings.max_age_ms {
                p.blocked = true;
            }
            if let Some(order) = p.pending
                && !order.retry
                && line.received_ms - order.requested_ms >= EXPIRY_MS
            {
                p.release(&mut self.account, order)?;
                if matches!(order.request, Request::Sell(_)) {
                    p.pending = Some(Order {
                        retry: true,
                        ..order
                    });
                }
                let mut row = Row::new(line, asset);
                row.state = "expired";
                row.order_seq = Some(order.seq);
                row.request = Some(order.request);
                row.cash_minor = self.account.cash_minor;
                row.reserved_minor = self.account.reserved_minor;
                row.units_atoms = p.units_atoms;
                self.journal.push(row);
            }
        }
        Ok(())
    }

    fn apply(&mut self, line: &Line, n: usize) -> Result<(), Error> {
        self.advance(line)?;
        let action = &line.event.0;
        let asset = action.asset();
        if !identifier(asset) {
            return Err(invalid(n));
        }
        let mut row = Row::new(line, asset);
        if let Action::Observation(q) = action {
            if !identifier(&q.symbol)
                || q.price_ticks.0 == 0
                || q.price_scale > 18
                || q.quantity_scale > 18
                || q.price_scale + q.quantity_scale < self.settings.scale
                || q.price_scale + q.quantity_scale - self.settings.scale > 34
                || q.source_ms.is_some_and(|ms| ms > line.received_ms)
            {
                return Err(invalid(n));
            }
            if self.positions.len() >= MAX_ASSETS && !self.positions.contains_key(asset) {
                return Err(invalid(n));
            }
            let p = self
                .positions
                .entry(asset.to_owned())
                .or_insert_with(|| Position::new(q));
            if (p.quantity_scale, p.price_scale, &p.symbol)
                != (q.quantity_scale, q.price_scale, &q.symbol)
            {
                return Err(invalid(n));
            }
        }
        if let Some(p) = self.positions.get_mut(asset) {
            match action {
                Action::Start(_) => return Err(invalid(n)),
                Action::Observation(q) => {
                    p.observe(q, &self.settings, &mut self.account, &mut row)?
                }
                Action::Buy { budget_minor, .. } => {
                    p.request(&mut self.account, &mut row, Request::Buy(*budget_minor))?
                }
                Action::Sell { units_atoms, .. } => {
                    p.request(&mut self.account, &mut row, Request::Sell(*units_atoms))?
                }
                Action::Gap { .. } | Action::MarketUnavailable { .. } => {
                    p.blocked = true;
                    row.state = if matches!(action, Action::Gap { .. }) {
                        "gap"
                    } else {
                        "market_unavailable"
                    };
                }
                Action::Cancel { order_seq, .. } => {
                    if *order_seq > MAX_SAFE_INTEGER {
                        return Err(invalid(n));
                    }
                    row.order_seq = Some(*order_seq);
                    if let Some(order) = p.pending.filter(|o| o.seq == *order_seq) {
                        p.release(&mut self.account, order)?;
                        row.state = "cancelled";
                    } else {
                        row.refuse("unknown_order");
                    }
                }
            }
        } else {
            row.refuse("unknown_asset");
        }
        self.record(row);
        Ok(())
    }
}

fn read_line(bytes: &[u8], n: usize) -> Result<Line, Error> {
    let line: Line = wire::parse(wire::check_line(bytes, n)?, n)?;
    wire::version(&line.schema, SCHEMA)?;
    if !line.synthetic
        || !identifier(&line.dataset)
        || line.seq > MAX_SAFE_INTEGER
        || line.received_ms > MAX_SAFE_INTEGER
    {
        return Err(invalid(n));
    }
    Ok(line)
}

/// Replay a complete `qf-market/1` JSON Lines stream and return a deterministic
/// `qf-market-report/1` JSON journal. Time advances only on input lines.
/// Pending orders expire at 90 seconds. No end-of-stream fill is inferred.
///
/// # Errors
/// Returns [`Error`] for invalid framing, identity, chronology, scales, size
/// or arithmetic. Business refusals are journal rows. No partial output escapes.
pub fn replay_jsonl(input: &[u8]) -> Result<String, Error> {
    if input.len() > MAX_BYTES {
        return Err(Error::InputTooLarge);
    }
    let mut lines = input
        .strip_suffix(b"\n")
        .unwrap_or(input)
        .split(|b| *b == b'\n');
    let mut session = Session::start(lines.next().unwrap_or_default())?;
    for bytes in lines {
        session = session.push(bytes)?;
    }
    session.finish()
}

/// Incremental version of [`replay_jsonl`]. Only the accepted prefix is visible.
/// Pushing consumes the old session so a rejected partial update cannot escape.
pub struct Session {
    report: Report,
    seen: Vec<u64>,
    now: u64,
    bytes: usize,
}

impl Session {
    /// Start a synthetic replay with a single JSON start record.
    ///
    /// # Errors
    /// Returns an input error for an invalid start record or unsupported settings.
    pub fn start(bytes: &[u8]) -> Result<Self, Error> {
        let first = read_line(bytes, 1)?;
        let mut start = Row::new(&first, "");
        start.state = "started";
        let Action::Start(settings) = first.event.0 else {
            return Err(invalid(1));
        };
        if settings.currency != "USD"
            || settings.scale > 18
            || settings.latency_ms >= EXPIRY_MS
            || settings.max_age_ms == 0
            || settings.max_age_ms > MAX_SAFE_INTEGER
            || settings.fee_bps > 10_000
            || settings.slippage_bps >= 10_000
        {
            return Err(invalid(1));
        }
        let mut result = Report {
            schema: "qf-market-report/1",
            engine_version: env!("CARGO_PKG_VERSION"),
            cost_model: "adverse-depth/1",
            synthetic: true,
            dataset: first.dataset,
            account: Account {
                cash_minor: settings.initial_minor,
                reserved_minor: Decimal(0),
                fees_minor: Decimal(0),
            },
            settings,
            positions: BTreeMap::new(),
            journal: Vec::new(),
        };
        result.record(start);
        Ok(Self {
            report: result,
            seen: vec![first.seq],
            now: first.received_ms,
            bytes: bytes.len(),
        })
    }

    /// Apply one line without its LF terminator, advancing the virtual clock.
    ///
    /// # Errors
    /// Returns the same chronology, size and validation errors as batch replay.
    pub fn push(mut self, bytes: &[u8]) -> Result<Self, Error> {
        if bytes.len() >= MAX_BYTES - self.bytes {
            return Err(Error::InputTooLarge);
        }
        self.bytes += 1 + bytes.len();
        let seen = &mut self.seen;
        let result = &mut self.report;
        let n = seen.len() + 1;
        if seen.len() >= MAX_EVENTS {
            return Err(Error::TooManyEvents);
        }
        let line = read_line(bytes, n)?;
        if line.dataset != result.dataset {
            return Err(invalid(n));
        }
        if seen.last().is_some_and(|last| line.seq <= *last) {
            let kind = if seen.binary_search(&line.seq).is_ok() {
                ErrorKind::DuplicateEvent
            } else {
                ErrorKind::InvalidSequence
            };
            return Err(rejected(line.seq, kind));
        }
        if line.received_ms < self.now {
            return Err(Error::ClockRegression { seq: line.seq });
        }
        seen.push(line.seq);
        self.now = line.received_ms;
        result.apply(&line, n)?;
        Ok(self)
    }

    /// Cash in minor units, including reservations.
    pub fn cash_minor(&self) -> u128 {
        self.report.account.cash_minor.0
    }
    /// Cash unavailable for new entries, in minor units.
    pub fn reserved_minor(&self) -> u128 {
        self.report.account.reserved_minor.0
    }
    /// Position size in atoms, zero before the first fill.
    pub fn units(&self, asset: &str) -> u128 {
        self.report
            .positions
            .get(asset)
            .map_or(0, |p| p.units_atoms.0)
    }
    /// Whether this asset already has a pending order.
    pub fn pending(&self, asset: &str) -> bool {
        self.report
            .positions
            .get(asset)
            .is_some_and(|p| p.pending.is_some())
    }
    /// The latest journal state, including refusals and partial fills.
    pub fn state(&self) -> &'static str {
        self.report.journal.last().map_or("started", |r| r.state)
    }
    /// Serialize the completed prefix without forcing an exit.
    ///
    /// # Errors
    /// Returns an encoding error if the report cannot be serialized.
    pub fn finish(self) -> Result<String, Error> {
        serde_json::to_string(&self.report).map_err(|_| Error::Encoding)
    }
}
