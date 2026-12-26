//! Versioned, bounded synthetic fixed-fill inputs and replay evidence.
//!
//! JSON Lines starts with the JSON header without `events`, then one event
//! object per line. All monetary values and quantities are canonical unsigned
//! decimal strings. Times and sequences are nonnegative JSON integers within
//! the exact JavaScript range. Equal UTC millisecond timestamps use input order.
//!
//! ```
//! use quantforge_core::{Scenario, replay};
//! let input = r#"{
//!   "schema":"qf-scenario/1","synthetic":true,"profile":"fixed-fill",
//!   "currency":"USD","scale":2,"initial_minor":"10000","asset":"DEMO_A",
//!   "quantity_scale":0,"price_scale":3,"events":[
//!     {"seq":1,"received_ms":1000,"type":"buy_fill","units":"100","price_ticks":"10","fee_minor":"1"},
//!     {"seq":2,"received_ms":2000,"type":"sell_fill","units":"100","price_ticks":"12","fee_minor":"1"}
//!   ]}"#;
//! let report = replay(&Scenario::from_json(input)?)?;
//! assert_eq!(report.cash_minor(), 10018);
//! assert_eq!(report.open_units("DEMO_A"), 0);
//! # Ok::<(), Box<dyn std::error::Error>>(())
//! ```

use crate::{
    Cents, DEMO_ASSET, ErrorKind, Event, Fill, ReplayError, Report, Scenario, Units, check_seq,
    replay,
};
use serde::{Deserialize, Deserializer, Serialize, Serializer, de};
use sha2::{Digest, Sha256};
use std::fmt;

/// Maximum input in bytes, including whitespace and line endings.
pub const MAX_BYTES: usize = 1 << 20;
/// Maximum bytes per JSON Lines record, excluding LF or CRLF.
pub const MAX_LINE_BYTES: usize = 4096;
/// Maximum events in a serialized scenario.
pub const MAX_EVENTS: usize = 10_000;
/// Version of the fixed-fill input schema.
pub const SCHEMA: &str = "qf-scenario/1";
/// Largest sequence number or timestamp accepted at a JSON boundary.
pub const MAX_SAFE_INTEGER: u64 = (1 << 53) - 1;

/// Declared units of the fixed-fill accounting profile.
#[derive(Clone, Copy, Debug, Eq, PartialEq)]
pub struct Config {
    /// Accounting currency.
    pub currency: &'static str,
    /// Decimal places in the cash ledger.
    pub scale: u8,
    /// Decimal places in a position.
    pub quantity_scale: u8,
    /// Decimal places in the input price per whole unit.
    pub price_scale: u8,
}

impl Config {
    /// USD cents, whole units and thousandths of a dollar per price tick.
    pub const FIXED_FILL: Self = Self {
        currency: "USD",
        scale: 2,
        quantity_scale: 0,
        price_scale: 3,
    };
}

/// Explicit framing.
#[derive(Clone, Copy, Debug, Eq, PartialEq)]
pub enum Format {
    /// One UTF-8 JSON object.
    Json,
    /// One UTF-8 object per line, with an optional final newline.
    JsonLines,
}

/// Input, execution and export failures.
#[derive(Debug, Clone, PartialEq, Eq)]
pub enum Error {
    /// The input exceeds [`MAX_BYTES`].
    InputTooLarge,
    /// A JSON Lines record exceeds [`MAX_LINE_BYTES`].
    LineTooLong {
        /// One-based record number.
        line: usize,
    },
    /// The scenario exceeds [`MAX_EVENTS`].
    TooManyEvents,
    /// Invalid syntax, fields, decimal encoding, profile or framing.
    InvalidRecord {
        /// One-based input line, or the start of the offending record.
        line: usize,
        /// Byte column reported by the decoder, zero if unavailable.
        column: usize,
    },
    /// The supplied schema version is unsupported.
    UnsupportedVersion {
        /// Received schema identifier.
        received: String,
        /// Accepted schema identifier.
        supported: &'static str,
    },
    /// A reception timestamp preceded the previous one.
    ClockRegression {
        /// First offending sequence number.
        seq: u64,
    },
    /// The ledger rejected an event.
    Replay(ReplayError),
    /// The report could not be encoded.
    Encoding,
}

impl fmt::Display for Error {
    fn fmt(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
        match self {
            Self::Replay(e) => e.fmt(f),
            _ => write!(f, "{self:?}"),
        }
    }
}

impl std::error::Error for Error {}

#[derive(Deserialize, Debug, Clone, Copy, PartialEq, Eq)]
#[serde(try_from = "String")]
pub(crate) struct Decimal(pub u128);

impl TryFrom<String> for Decimal {
    type Error = &'static str;

    fn try_from(s: String) -> Result<Self, Self::Error> {
        if s.len() > 39
            || (s.starts_with('0') && s.len() > 1)
            || !s.bytes().all(|c| c.is_ascii_digit())
        {
            return Err("invalid decimal");
        }
        s.parse().map(Self).map_err(|_| "invalid integer")
    }
}

impl Serialize for Decimal {
    fn serialize<S: Serializer>(&self, s: S) -> Result<S::Ok, S::Error> {
        s.collect_str(&self.0)
    }
}

#[derive(Deserialize, Serialize, Debug)]
#[serde(deny_unknown_fields)]
struct Trade {
    seq: u64,
    received_ms: u64,
    units: Decimal,
    price_ticks: Decimal,
    fee_minor: Decimal,
}

#[derive(Deserialize, Serialize, Debug)]
#[serde(tag = "type", rename_all = "snake_case", deny_unknown_fields)]
enum Record {
    BuyFill(Trade),
    SellFill(Trade),
    MarketUnavailable { seq: u64, received_ms: u64 },
}

impl Record {
    fn timing(&self) -> (u64, u64) {
        match self {
            Self::BuyFill(t) | Self::SellFill(t) => (t.seq, t.received_ms),
            Self::MarketUnavailable { seq, received_ms } => (*seq, *received_ms),
        }
    }

    fn execution(&self) -> Result<(Event, Option<Decimal>), Error> {
        let trade = match self {
            Self::MarketUnavailable { seq, .. } => {
                return Ok((Event::MarketUnavailable { seq: *seq }, None));
            }
            Self::BuyFill(t) | Self::SellFill(t) => t,
        };
        let rejected = |kind| {
            Error::Replay(ReplayError {
                seq: trade.seq,
                kind,
            })
        };
        if trade.units.0 == 0 {
            return Err(rejected(ErrorKind::InvalidQuantity));
        }
        let ticks = trade
            .units
            .0
            .checked_mul(trade.price_ticks.0)
            .ok_or_else(|| rejected(ErrorKind::ArithmeticOverflow))?;
        let buy = matches!(self, Self::BuyFill(_));
        let gross = if buy { ticks.div_ceil(10) } else { ticks / 10 };
        if gross == 0 {
            return Err(rejected(ErrorKind::InvalidAmount));
        }
        let fill = Fill {
            seq: trade.seq,
            units: Units(trade.units.0),
            gross: Cents(gross),
            fee: Cents(trade.fee_minor.0),
        };
        let rounding = if buy {
            (10 - ticks % 10) % 10
        } else {
            ticks % 10
        };
        Ok((
            if buy {
                Event::Buy(fill)
            } else {
                Event::Sell(fill)
            },
            Some(Decimal(rounding)),
        ))
    }
}

// Internally tagged enums can also accept positional arrays. Require an object.
#[derive(Debug, Serialize, PartialEq, Eq)]
pub(crate) struct Object<T>(pub T);

impl<'de, T: Deserialize<'de>> Deserialize<'de> for Object<T> {
    fn deserialize<D: Deserializer<'de>>(d: D) -> Result<Self, D::Error> {
        struct ObjectVisitor<T>(std::marker::PhantomData<T>);
        impl<'de, T: Deserialize<'de>> de::Visitor<'de> for ObjectVisitor<T> {
            type Value = Object<T>;
            fn expecting(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
                f.write_str("an event object")
            }
            fn visit_map<A: de::MapAccess<'de>>(self, map: A) -> Result<Object<T>, A::Error> {
                T::deserialize(de::value::MapAccessDeserializer::new(map)).map(Object)
            }
        }
        d.deserialize_map(ObjectVisitor(std::marker::PhantomData))
    }
}

#[derive(Deserialize, Serialize, Debug)]
#[serde(deny_unknown_fields)]
struct Document {
    schema: String,
    synthetic: bool,
    profile: String,
    currency: String,
    scale: u8,
    initial_minor: Decimal,
    asset: String,
    quantity_scale: u8,
    price_scale: u8,
    #[serde(default, deserialize_with = "events")]
    events: Option<Vec<Object<Record>>>,
}

// Distinguish an absent array (JSONL) from an explicit null (always invalid).
fn events<'de, D: Deserializer<'de>>(d: D) -> Result<Option<Vec<Object<Record>>>, D::Error> {
    struct Events;
    impl<'de> de::Visitor<'de> for Events {
        type Value = Vec<Object<Record>>;
        fn expecting(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
            f.write_str("an array of events")
        }
        fn visit_seq<A: de::SeqAccess<'de>>(self, mut seq: A) -> Result<Self::Value, A::Error> {
            let mut events = Vec::new();
            while let Some(event) = seq.next_element()? {
                // Retain one overflow marker for a typed limit error.
                if events.len() <= MAX_EVENTS {
                    events.push(event);
                }
            }
            Ok(events)
        }
    }
    d.deserialize_seq(Events).map(Some)
}

pub(crate) fn parse<'de, T: Deserialize<'de>>(bytes: &'de [u8], line: usize) -> Result<T, Error> {
    if !bytes.trim_ascii_start().starts_with(b"{") {
        return Err(Error::InvalidRecord { line, column: 0 });
    }
    serde_json::from_slice(bytes).map_err(|e| Error::InvalidRecord {
        line: line + e.line().saturating_sub(1),
        column: e.column(),
    })
}

pub(crate) fn check_line(bytes: &[u8], line: usize) -> Result<&[u8], Error> {
    let bytes = bytes.strip_suffix(b"\r").unwrap_or(bytes);
    if bytes.len() > MAX_LINE_BYTES {
        return Err(Error::LineTooLong { line });
    }
    Ok(bytes)
}

pub(crate) fn version(received: &str, supported: &'static str) -> Result<(), Error> {
    if received == supported {
        return Ok(());
    }
    if received.len() > 64
        || !received
            .bytes()
            .all(|b| b.is_ascii_alphanumeric() || b"-/._".contains(&b))
    {
        return Err(Error::InvalidRecord { line: 1, column: 0 });
    }
    Err(Error::UnsupportedVersion {
        received: received.into(),
        supported,
    })
}

fn decode(bytes: &[u8], format: Format) -> Result<(Document, Scenario), Error> {
    if bytes.len() > MAX_BYTES {
        return Err(Error::InputTooLarge);
    }
    let mut lines = bytes
        .strip_suffix(b"\n")
        .unwrap_or(bytes)
        .split(|b| *b == b'\n');
    let first = match format {
        Format::Json => bytes,
        Format::JsonLines => check_line(lines.next().unwrap_or_default(), 1)?,
    };
    let mut doc: Document = match parse(first, 1) {
        Ok(doc) => doc,
        Err(error) => {
            #[derive(Deserialize)]
            struct Version {
                schema: String,
            }
            if let Ok(v) = parse::<Version>(first, 1) {
                version(&v.schema, SCHEMA)?;
            }
            return Err(error);
        }
    };
    version(&doc.schema, SCHEMA)?;
    let invalid = Error::InvalidRecord { line: 1, column: 0 };
    let config = Config::FIXED_FILL;
    if !doc.synthetic
        || doc.asset != DEMO_ASSET
        || doc.profile != "fixed-fill"
        || doc.currency != config.currency
        || (doc.scale, doc.quantity_scale, doc.price_scale)
            != (config.scale, config.quantity_scale, config.price_scale)
    {
        return Err(invalid);
    }
    let records = match (format, &mut doc.events) {
        (Format::Json, Some(records)) => records,
        (Format::JsonLines, slot @ None) => {
            let records = slot.insert(Vec::new());
            for (i, line) in lines.enumerate() {
                if i >= MAX_EVENTS {
                    return Err(Error::TooManyEvents);
                }
                records.push(parse(check_line(line, i + 2)?, i + 2)?);
            }
            records
        }
        _ => return Err(invalid),
    };
    if records.len() > MAX_EVENTS {
        return Err(Error::TooManyEvents);
    }
    let mut events = Vec::with_capacity(records.len());
    let mut previous_ms = 0;
    for Object(record) in records {
        let (seq, ms) = record.timing();
        if seq > MAX_SAFE_INTEGER || ms > MAX_SAFE_INTEGER {
            return Err(invalid);
        }
        check_seq(&events, seq).map_err(Error::Replay)?;
        if ms < previous_ms {
            return Err(Error::ClockRegression { seq });
        }
        previous_ms = ms;
        events.push(record.execution()?.0);
    }
    let scenario = Scenario {
        initial_cash: Cents(doc.initial_minor.0),
        events,
    };
    Ok((doc, scenario))
}

impl Scenario {
    /// Decode a fixed-fill JSON scenario. Buy debits round up to cents and
    /// sale proceeds round down. Use [`run`] to retain the original ticks.
    ///
    /// # Errors
    /// Rejects invalid framing, units, versions, chronology or tick arithmetic.
    /// [`replay`] checks cash, holdings and availability.
    pub fn from_json(input: &str) -> Result<Self, Error> {
        decode(input.as_bytes(), Format::Json).map(|(_, s)| s)
    }

    /// Decode a header and one fixed event per line.
    ///
    /// # Errors
    /// Same checks as [`Self::from_json`], plus the per-line size bound.
    pub fn from_jsonl(input: &str) -> Result<Self, Error> {
        decode(input.as_bytes(), Format::JsonLines).map(|(_, s)| s)
    }
}

/// An immutable link between validated input and accounting results.
#[derive(Debug)]
pub struct Proof {
    doc: Document,
    report: Report,
}

impl Proof {
    /// The same ledger returned by [`replay`].
    pub fn report(&self) -> &Report {
        &self.report
    }
}

/// Validate and replay a bounded document. Stream readers should stop after
/// [`MAX_BYTES`] + 1 bytes.
///
/// # Errors
/// Returns an input or ledger error without exposing a partial result.
pub fn run(bytes: &[u8], format: Format) -> Result<Proof, Error> {
    let (doc, scenario) = decode(bytes, format)?;
    let report = replay(&scenario).map_err(Error::Replay)?;
    Ok(Proof { doc, report })
}

#[derive(Serialize)]
struct Summary<'a> {
    schema: &'static str,
    engine_version: &'static str,
    cost_model: &'static str,
    input_sha256: String,
    synthetic: bool,
    currency: &'a str,
    scale: u8,
    initial_minor: Decimal,
    asset: &'a str,
    quantity_scale: u8,
    price_scale: u8,
    cash_minor: Decimal,
    fees_minor: Decimal,
    open_units: Decimal,
    liquidation_minor: Decimal,
    exit_blocked: bool,
    #[serde(skip_serializing_if = "Option::is_none")]
    journal: Option<&'a [Movement<'a>]>,
}

#[derive(Serialize)]
struct Movement<'a> {
    #[serde(flatten)]
    record: &'a Record,
    state: &'static str,
    gross_minor: Option<Decimal>,
    rounding_ticks: Option<Decimal>,
    cash_after_minor: Decimal,
    units_after: Decimal,
}

/// Export evidence as one JSON document or a summary followed by JSON Lines.
/// Each row preserves the input event. Rounding costs use thousandths of USD.
/// No execution, gross amount or fee is invented for an unavailable market.
///
/// # Errors
/// Returns [`Error::Encoding`] on serialization or reconciliation failure.
pub fn export(proof: &Proof, format: Format) -> Result<String, Error> {
    let Proof { doc, report } = proof;
    let canonical = serde_json::to_vec(doc).map_err(|_| Error::Encoding)?;
    let records = doc.events.as_ref().ok_or(Error::Encoding)?;
    let mut entries = report.entries().iter();
    let mut journal = Vec::with_capacity(records.len());
    let mut cash = doc.initial_minor;
    let mut units = Decimal(0);
    for Object(record) in records {
        let (event, rounding_ticks) = record.execution()?;
        let (state, gross_minor) = match event {
            Event::MarketUnavailable { .. } => (
                if units.0 > 0 {
                    "exit_blocked"
                } else {
                    "market_unavailable"
                },
                None,
            ),
            Event::Buy(fill) | Event::Sell(fill) => {
                let entry = entries
                    .next()
                    .filter(|e| e.seq == fill.seq)
                    .ok_or(Error::Encoding)?;
                cash = Decimal(entry.cash_after.0);
                units = Decimal(entry.units_after.0);
                ("filled", Some(Decimal(fill.gross.0)))
            }
        };
        journal.push(Movement {
            record,
            state,
            gross_minor,
            rounding_ticks,
            cash_after_minor: cash,
            units_after: units,
        });
    }
    let summary = Summary {
        schema: "qf-report/1",
        engine_version: env!("CARGO_PKG_VERSION"),
        cost_model: "fixed-fill/1",
        input_sha256: format!("{:x}", Sha256::digest(canonical)),
        synthetic: true,
        currency: &doc.currency,
        scale: doc.scale,
        initial_minor: doc.initial_minor,
        asset: &doc.asset,
        quantity_scale: doc.quantity_scale,
        price_scale: doc.price_scale,
        cash_minor: Decimal(report.cash_minor()),
        fees_minor: Decimal(report.fees_minor()),
        open_units: Decimal(report.open_units(DEMO_ASSET)),
        liquidation_minor: Decimal(report.liquidation_minor()),
        exit_blocked: report.exit_blocked(),
        journal: (format == Format::Json).then_some(&journal),
    };
    let mut output = serde_json::to_string(&summary).map_err(|_| Error::Encoding)?;
    if format == Format::JsonLines {
        output.push('\n');
        for entry in journal {
            output.push_str(&serde_json::to_string(&entry).map_err(|_| Error::Encoding)?);
            output.push('\n');
        }
    }
    Ok(output)
}
