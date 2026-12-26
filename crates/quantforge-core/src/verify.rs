//! Offline comparison of fixed-fill evidence. No replay or pricing logic is used.

use crate::wire::{Decimal, MAX_BYTES, MAX_EVENTS, MAX_SAFE_INTEGER, Object, parse};
use serde::Deserialize;

/// First difference in two fixed-fill reports.
#[derive(Debug, PartialEq, Eq)]
pub enum Difference {
    /// Missing, malformed, oversized or incompatible document.
    Invalid,
    /// The two cash balances differ after the same event.
    Cash {
        /// Sequence number of that event.
        seq: u64,
        /// Actual minus expected, signed USD cents.
        delta: String,
    },
    /// A missing, extra or different event.
    Event {
        /// First mismatching sequence, using the reference when available.
        seq: u64,
    },
    /// Different totals or input hash after matching journal rows.
    Summary,
}

impl std::fmt::Display for Difference {
    fn fmt(&self, f: &mut std::fmt::Formatter<'_>) -> std::fmt::Result {
        write!(f, "{self:?}")
    }
}
impl std::error::Error for Difference {}

#[derive(Deserialize, PartialEq, Eq)]
#[serde(deny_unknown_fields)]
struct Evidence {
    schema: String,
    engine_version: String,
    cost_model: String,
    input_sha256: String,
    synthetic: bool,
    currency: String,
    scale: u8,
    initial_minor: Decimal,
    asset: String,
    quantity_scale: u8,
    price_scale: u8,
    cash_minor: Decimal,
    fees_minor: Decimal,
    open_units: Decimal,
    liquidation_minor: Decimal,
    exit_blocked: bool,
    journal: Vec<Object<Row>>,
}

#[derive(Deserialize, PartialEq, Eq)]
#[serde(deny_unknown_fields)]
struct Row {
    seq: u64,
    received_ms: u64,
    r#type: String,
    state: String,
    #[serde(default, deserialize_with = "amount")]
    units: Option<Decimal>,
    #[serde(default, deserialize_with = "amount")]
    price_ticks: Option<Decimal>,
    #[serde(default, deserialize_with = "amount")]
    fee_minor: Option<Decimal>,
    #[serde(deserialize_with = "Option::deserialize")]
    gross_minor: Option<Decimal>,
    #[serde(deserialize_with = "Option::deserialize")]
    rounding_ticks: Option<Decimal>,
    cash_after_minor: Decimal,
    units_after: Decimal,
}

fn amount<'de, D: serde::Deserializer<'de>>(d: D) -> Result<Option<Decimal>, D::Error> {
    Decimal::deserialize(d).map(Some)
}

fn read(bytes: &[u8]) -> Result<Evidence, Difference> {
    if bytes.len() > 8 * MAX_BYTES {
        return Err(Difference::Invalid);
    }
    let mut doc: Evidence = parse(bytes, 1).map_err(|_| Difference::Invalid)?;
    if doc.schema != "qf-report/1"
        || !doc.synthetic
        || doc.currency != "USD"
        || doc.asset != "DEMO_A"
        || doc.cost_model != "fixed-fill/1"
        || (doc.scale, doc.quantity_scale, doc.price_scale) != (2, 0, 3)
        || doc.engine_version.is_empty()
        || doc.engine_version.len() > 64
        || doc.input_sha256.len() != 64
        || !doc
            .input_sha256
            .bytes()
            .all(|b| b.is_ascii_digit() || (b'a'..=b'f').contains(&b))
        || doc.journal.len() > MAX_EVENTS
    {
        return Err(Difference::Invalid);
    }
    for Object(row) in &doc.journal {
        let fields = [
            row.units,
            row.price_ticks,
            row.fee_minor,
            row.gross_minor,
            row.rounding_ticks,
        ];
        let valid = match row.r#type.as_str() {
            "buy_fill" | "sell_fill" => fields.iter().all(Option::is_some),
            "market_unavailable" => fields.iter().all(Option::is_none),
            _ => false,
        };
        if !valid
            || row.rounding_ticks.is_some_and(|v| v.0 >= 10)
            || row.seq > MAX_SAFE_INTEGER
            || row.received_ms > MAX_SAFE_INTEGER
            || row.state.is_empty()
        {
            return Err(Difference::Invalid);
        }
    }
    // A compatible independent implementation can have its own package version.
    doc.engine_version.clear();
    Ok(doc)
}

/// Compare one trusted reference and one candidate JSON report, in journal order.
/// Both documents are capped at 8 MiB. This checks equality against a reference,
/// not the authenticity of the reference.
///
/// # Errors
/// Returns [`Difference::Invalid`] for an invalid document or the first divergence.
pub fn compare(expected: &[u8], actual: &[u8]) -> Result<(), Difference> {
    let a = read(expected)?;
    let b = read(actual)?;
    for (Object(x), Object(y)) in a.journal.iter().zip(&b.journal) {
        if x.seq == y.seq
            && x.state == y.state
            && x.r#type == y.r#type
            && x.cash_after_minor != y.cash_after_minor
        {
            let (before, after) = (x.cash_after_minor.0, y.cash_after_minor.0);
            let sign = if after > before { '+' } else { '-' };
            return Err(Difference::Cash {
                seq: x.seq,
                delta: format!("{sign}{}", after.abs_diff(before)),
            });
        }
        if x != y {
            return Err(Difference::Event { seq: x.seq });
        }
    }
    if let Some(Object(row)) = a
        .journal
        .get(b.journal.len())
        .or_else(|| b.journal.get(a.journal.len()))
    {
        return Err(Difference::Event { seq: row.seq });
    }
    if a != b {
        return Err(Difference::Summary);
    }
    Ok(())
}
