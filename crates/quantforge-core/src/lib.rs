//! Deterministic virtual accounting and chronological market simulation.
//!
//! [`replay`] uses whole USD cents for the entire fill and whole units of
//! `DEMO_A`. [`wire`] converts declared ticks. [`market`] separates observations,
//! order reservations and later virtual fills. All inputs are synthetic.
//!
//! ```
//! use quantforge_core::{Scenario, replay};
//!
//! let report = replay(&Scenario::fx02())?;
//! assert_eq!(report.cash_minor(), 9_899);
//! assert_eq!(report.open_units("DEMO_A"), 100);
//! assert!(report.exit_blocked());
//! # Ok::<(), quantforge_core::ReplayError>(())
//! ```

#![forbid(unsafe_code)]
#![deny(missing_docs)]

use std::fmt;

pub mod market;
pub mod verify;
pub mod wire;

pub use wire::Config;

/// Synthetic asset used by the single-asset fixed-fill profile.
pub const DEMO_ASSET: &str = "DEMO_A";

/// A non-negative amount in whole USD cents.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub struct Cents(pub u128);

/// A non-negative count of whole synthetic asset units.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub struct Units(pub u128);

/// One complete virtual execution with a separately charged fixed fee.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub struct Fill {
    /// Strictly increasing event identifier within this scenario.
    pub seq: u64,
    /// Positive number of units changing hands.
    pub units: Units,
    /// Positive total amount before fees, in USD cents.
    pub gross: Cents,
    /// Fee in USD cents. A sale must cover its own fee.
    pub fee: Cents,
}

/// An ordered input to the single-asset accounting engine.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum Event {
    /// Pay the gross amount plus the fee and receive units.
    Buy(Fill),
    /// Deliver units and receive the gross amount less the fee.
    Sell(Fill),
    /// Stop accepting fills for the remainder of this scenario. No fee applies.
    MarketUnavailable {
        /// Strictly increasing event identifier within this scenario.
        seq: u64,
    },
}

impl Event {
    /// Identifier used to order events and link fills to ledger entries.
    pub fn seq(&self) -> u64 {
        match self {
            Self::Buy(fill) | Self::Sell(fill) => fill.seq,
            Self::MarketUnavailable { seq } => *seq,
        }
    }
}

/// An in-memory synthetic scenario starting with cash and no holdings.
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct Scenario {
    /// Starting cash in USD cents.
    pub initial_cash: Cents,
    /// Events for `DEMO_A` in execution order. Gaps in sequence numbers are allowed.
    pub events: Vec<Event>,
}

impl Scenario {
    const PURCHASE: Event = Event::Buy(Fill {
        seq: 1,
        units: Units(100),
        gross: Cents(100),
        fee: Cents(1),
    });

    /// Synthetic FX-01. Buy 100 units for 100 cents and sell for 120 cents,
    /// paying one cent per fill.
    pub fn fx01() -> Self {
        Self {
            initial_cash: Cents(10_000),
            events: vec![
                Self::PURCHASE,
                Event::Sell(Fill {
                    seq: 2,
                    units: Units(100),
                    gross: Cents(120),
                    fee: Cents(1),
                }),
            ],
        }
    }

    /// Synthetic FX-02. The market disappears after the same purchase as FX-01.
    pub fn fx02() -> Self {
        Self {
            initial_cash: Cents(10_000),
            events: vec![Self::PURCHASE, Event::MarketUnavailable { seq: 2 }],
        }
    }
}

/// The first rejected event and the reason it could not be applied.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub struct ReplayError {
    /// Sequence number supplied by the rejected event.
    pub seq: u64,
    /// Machine-readable cause of the rejection.
    pub kind: ErrorKind,
}

/// Validation and accounting failures.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum ErrorKind {
    /// An earlier event already used this sequence number.
    DuplicateEvent,
    /// The sequence number went backwards.
    InvalidSequence,
    /// A fill specified zero units.
    InvalidQuantity,
    /// A fill specified a zero gross amount.
    InvalidAmount,
    /// Cash cannot cover the full purchase including the fee.
    InsufficientCash,
    /// A sale exceeds the available position.
    InsufficientUnits,
    /// A sale would produce a negative credit.
    FeeExceedsProceeds,
    /// A fill followed a market closure.
    MarketUnavailable,
    /// A monetary amount or quantity exceeded the range of `u128`.
    ArithmeticOverflow,
}

impl fmt::Display for ReplayError {
    fn fmt(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
        write!(f, "event {} failed ({:?})", self.seq, self.kind)
    }
}

impl std::error::Error for ReplayError {}

/// Balances after one accepted fill, linked to the input by sequence number.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub struct Entry {
    /// Sequence number of the buy or sell.
    pub seq: u64,
    /// Available cash after charging the fee, in USD cents.
    pub cash_after: Cents,
    /// Remaining whole units of `DEMO_A`.
    pub units_after: Units,
    /// Fee for this fill only, in USD cents.
    pub fee: Cents,
}

/// Read-only ledger of a successful replay.
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct Report {
    initial_cash: Cents,
    entries: Vec<Entry>,
    fees: Cents,
    market_unavailable: bool,
}

impl Report {
    fn apply(&mut self, event: Event) -> Result<(), ErrorKind> {
        use ErrorKind::*;

        let Fill {
            seq,
            units: Units(quantity),
            gross: Cents(gross),
            fee: Cents(fee),
        } = match event {
            Event::MarketUnavailable { .. } => {
                self.market_unavailable = true;
                return Ok(());
            }
            Event::Buy(fill) | Event::Sell(fill) => fill,
        };
        if self.market_unavailable {
            return Err(MarketUnavailable);
        }
        if quantity == 0 {
            return Err(InvalidQuantity);
        }
        if gross == 0 {
            return Err(InvalidAmount);
        }

        let cash = self.cash_minor();
        let units = self.open_units(DEMO_ASSET);
        let (cash_after, units_after) = if matches!(event, Event::Buy(_)) {
            let debit = gross.checked_add(fee).ok_or(ArithmeticOverflow)?;
            (
                cash.checked_sub(debit).ok_or(InsufficientCash)?,
                units.checked_add(quantity).ok_or(ArithmeticOverflow)?,
            )
        } else {
            let remaining = units.checked_sub(quantity).ok_or(InsufficientUnits)?;
            let credit = gross.checked_sub(fee).ok_or(FeeExceedsProceeds)?;
            (
                cash.checked_add(credit).ok_or(ArithmeticOverflow)?,
                remaining,
            )
        };
        let fees = self.fees.0.checked_add(fee).ok_or(ArithmeticOverflow)?;

        // Commit the fill and its fee only after every check succeeds.
        self.entries.push(Entry {
            seq,
            cash_after: Cents(cash_after),
            units_after: Units(units_after),
            fee: Cents(fee),
        });
        self.fees = Cents(fees);
        Ok(())
    }

    /// One entry per accepted fill in input order. Market closure creates none.
    pub fn entries(&self) -> &[Entry] {
        &self.entries
    }

    /// Available USD cents, net of all booked fees.
    pub fn cash_minor(&self) -> u128 {
        self.entries
            .last()
            .map_or(self.initial_cash.0, |e| e.cash_after.0)
    }

    /// Whole units held for `asset`. Only `DEMO_A` can have a nonzero balance.
    pub fn open_units(&self, asset: &str) -> u128 {
        if asset == DEMO_ASSET {
            self.entries.last().map_or(0, |e| e.units_after.0)
        } else {
            0
        }
    }

    /// Total fees paid in USD cents.
    pub fn fees_minor(&self) -> u128 {
        self.fees.0
    }

    /// Conservative liquidation value in USD cents. Fixed fills provide no
    /// executable exit quote, so remaining units contribute zero to this view.
    pub fn liquidation_minor(&self) -> u128 {
        self.cash_minor()
    }

    /// Whether an explicit market closure prevents exiting an open position.
    pub fn exit_blocked(&self) -> bool {
        self.market_unavailable && self.open_units(DEMO_ASSET) > 0
    }
}

fn check_seq(previous: &[Event], seq: u64) -> Result<(), ReplayError> {
    if previous.last().is_some_and(|last| seq <= last.seq()) {
        // The accepted prefix is strictly sorted. Only search on rejection.
        let kind = if previous.binary_search_by_key(&seq, Event::seq).is_ok() {
            ErrorKind::DuplicateEvent
        } else {
            ErrorKind::InvalidSequence
        };
        return Err(ReplayError { seq, kind });
    }
    Ok(())
}

/// Replay from a fresh ledger in input order, without modifying the scenario.
///
/// # Errors
///
/// Returns the first [`ReplayError`] for an invalid sequence, invalid fill,
/// unavailable market, insufficient balance or arithmetic overflow. No partial
/// report is returned. A market closure by itself is a valid outcome.
pub fn replay(scenario: &Scenario) -> Result<Report, ReplayError> {
    let mut report = Report {
        initial_cash: scenario.initial_cash,
        entries: Vec::with_capacity(scenario.events.len()),
        fees: Cents(0),
        market_unavailable: false,
    };
    for (i, &event) in scenario.events.iter().enumerate() {
        let seq = event.seq();
        check_seq(&scenario.events[..i], seq)?;
        report
            .apply(event)
            .map_err(|kind| ReplayError { seq, kind })?;
    }
    Ok(report)
}

#[cfg(test)]
mod tests;
