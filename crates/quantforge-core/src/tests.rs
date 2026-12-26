use super::*;

fn fill(seq: u64, units: u128, gross: u128, fee: u128) -> Fill {
    Fill {
        seq,
        units: Units(units),
        gross: Cents(gross),
        fee: Cents(fee),
    }
}

#[test]
fn fx01_charges_each_fee_once() {
    let report = replay(&Scenario::fx01()).unwrap();

    assert_eq!(report.cash_minor(), 10_018);
    assert_eq!(report.open_units("DEMO_A"), 0);
    assert_eq!(report.fees_minor(), 2);
    assert_eq!(report.liquidation_minor(), 10_018);
    assert!(!report.exit_blocked());
    assert_eq!(
        report.entries(),
        &[
            Entry {
                seq: 1,
                cash_after: Cents(9_899),
                units_after: Units(100),
                fee: Cents(1),
            },
            Entry {
                seq: 2,
                cash_after: Cents(10_018),
                units_after: Units(0),
                fee: Cents(1),
            },
        ]
    );
}

#[test]
fn fx02_retains_units_without_booking_a_sale() {
    let report = replay(&Scenario::fx02()).unwrap();

    assert_eq!(report.cash_minor(), 9_899);
    assert_eq!(report.open_units("DEMO_A"), 100);
    assert_eq!(report.open_units("OTHER"), 0);
    assert_eq!(report.fees_minor(), 1);
    assert_eq!(report.liquidation_minor(), 9_899);
    assert!(report.exit_blocked());
    assert_eq!(
        report.entries(),
        &replay(&Scenario::fx01()).unwrap().entries()[..1]
    );
}

#[test]
fn fee_variants_match_hand_calculations() {
    for (fee, expected) in [(0, 10_020), (1, 10_018), (10, 10_000), (15, 9_990)] {
        let scenario = Scenario {
            initial_cash: Cents(10_000),
            events: vec![
                Event::Buy(fill(1, 100, 100, fee)),
                Event::Sell(fill(2, 100, 120, fee)),
            ],
        };
        let report = replay(&scenario).unwrap();
        assert_eq!(report.cash_minor(), expected);
        assert_eq!(report.fees_minor(), 2 * fee);
    }
}

#[test]
fn no_fills_preserve_cash_without_a_blocked_position() {
    for events in [vec![], vec![Event::MarketUnavailable { seq: 1 }]] {
        let scenario = Scenario {
            initial_cash: Cents(u128::MAX),
            events,
        };
        let report = replay(&scenario).unwrap();
        assert_eq!(report.cash_minor(), u128::MAX);
        assert_eq!(report.fees_minor(), 0);
        assert!(report.entries().is_empty());
        assert!(!report.exit_blocked());
    }
}

#[test]
fn duplicate_and_backwards_sequences_are_rejected_before_application() {
    let buy = Event::Buy(fill(4, 1, 10, 1));
    for (next, kind) in [
        (buy, ErrorKind::DuplicateEvent),
        (
            Event::MarketUnavailable { seq: 4 },
            ErrorKind::DuplicateEvent,
        ),
        (Event::Sell(fill(3, 1, 10, 0)), ErrorKind::InvalidSequence),
    ] {
        let scenario = Scenario {
            initial_cash: Cents(11),
            events: vec![buy, next],
        };
        assert_eq!(
            replay(&scenario),
            Err(ReplayError {
                seq: next.seq(),
                kind
            })
        );
    }
}

#[test]
fn rejected_fills_leave_the_ledger_unchanged() {
    use ErrorKind::*;

    let mut scenario = Scenario::fx01();
    scenario.events.truncate(1);
    let mut ledger = replay(&scenario).unwrap();
    let before = ledger.clone();
    for (event, kind) in [
        (Event::Buy(fill(2, 0, 1, 0)), InvalidQuantity),
        (Event::Sell(fill(2, 1, 0, 0)), InvalidAmount),
        (Event::Buy(fill(2, 1, 9_899, 1)), InsufficientCash),
        (Event::Sell(fill(2, 101, 100, 1)), InsufficientUnits),
        (Event::Sell(fill(2, 1, 1, 2)), FeeExceedsProceeds),
        (Event::Buy(fill(2, 1, u128::MAX, 1)), ArithmeticOverflow),
        (Event::Buy(fill(2, u128::MAX, 1, 0)), ArithmeticOverflow),
        (Event::Sell(fill(2, 1, u128::MAX, 0)), ArithmeticOverflow),
    ] {
        assert_eq!(ledger.apply(event), Err(kind));
        assert_eq!(ledger, before);
        scenario.events.push(event);
        assert_eq!(replay(&scenario), Err(ReplayError { seq: 2, kind }));
        scenario.events.pop();
    }
}

#[test]
fn cumulative_fee_overflow_rejects_an_otherwise_valid_sale() {
    let scenario = Scenario {
        initial_cash: Cents(u128::MAX),
        events: vec![Event::Buy(fill(1, 1, 1, u128::MAX - 1))],
    };
    let mut ledger = replay(&scenario).unwrap();
    assert_eq!(ledger.cash_minor(), 0);
    let before = ledger.clone();
    assert_eq!(
        ledger.apply(Event::Sell(fill(2, 1, 2, 2))),
        Err(ErrorKind::ArithmeticOverflow)
    );
    assert_eq!(ledger, before);
}

#[test]
fn no_fills_after_market_disappears() {
    for event in [
        Event::Sell(fill(3, 100, 120, 1)),
        Event::Buy(fill(3, 1, 1, 0)),
    ] {
        let mut scenario = Scenario::fx02();
        scenario.events.push(event);
        assert_eq!(
            replay(&scenario),
            Err(ReplayError {
                seq: 3,
                kind: ErrorKind::MarketUnavailable
            })
        );
    }
}

#[test]
fn same_price_round_trip_loses_exactly_the_fees() {
    for gross in 1..=16 {
        for buy_fee in 0..=16 {
            for sell_fee in 0..=gross {
                let scenario = Scenario {
                    initial_cash: Cents(gross + buy_fee),
                    events: vec![
                        Event::Buy(fill(0, 1, gross, buy_fee)),
                        Event::Sell(fill(u64::MAX, 1, gross, sell_fee)),
                    ],
                };
                let report = replay(&scenario).unwrap();
                assert_eq!(report.entries()[0].cash_after, Cents(0));
                assert_eq!(report.open_units(DEMO_ASSET), 0);
                assert_eq!(report.fees_minor(), buy_fee + sell_fee);
                assert_eq!(
                    report.cash_minor() + report.fees_minor(),
                    scenario.initial_cash.0
                );
            }
        }
    }
}

#[test]
fn all_short_fill_sequences_reconcile_or_stop_at_the_first_invalid_fill() {
    // Enumerate all 4^6 histories. Signed deltas provide an independent oracle.
    for mut code in 0..4_u32.pow(6) {
        let mut scenario = Scenario {
            initial_cash: Cents(10),
            events: Vec::new(),
        };
        let mut cash = 10_i32;
        let mut units = 0_i32;
        let mut fees = 0;
        let mut rejection = None;
        let mut balances = Vec::new();
        for seq in 1..=6 {
            let (event, cash_delta, units_delta, fee) = match code % 4 {
                0 => (Event::Buy(fill(seq, 1, 2, 0)), -2, 1, 0),
                1 => (Event::Buy(fill(seq, 3, 5, 1)), -6, 3, 1),
                2 => (Event::Sell(fill(seq, 1, 4, 1)), 3, -1, 1),
                _ => (Event::Sell(fill(seq, 2, 3, 0)), 3, -2, 0),
            };
            code /= 4;
            scenario.events.push(event);
            if rejection.is_some() {
                continue;
            }
            cash += cash_delta;
            units += units_delta;
            fees += fee;
            if cash < 0 {
                rejection = Some(ReplayError {
                    seq,
                    kind: ErrorKind::InsufficientCash,
                });
            } else if units < 0 {
                rejection = Some(ReplayError {
                    seq,
                    kind: ErrorKind::InsufficientUnits,
                });
            } else {
                balances.push((cash, units));
            }
        }

        let result = replay(&scenario);
        assert_eq!(result, replay(&scenario));
        if let Some(error) = rejection {
            assert_eq!(result, Err(error));
        } else {
            let report = result.unwrap();
            assert_eq!(report.fees_minor(), fees);
            assert_eq!(report.entries().len(), balances.len());
            for (entry, (cash, units)) in report.entries().iter().zip(balances) {
                assert_eq!(entry.cash_after, Cents(cash.try_into().unwrap()));
                assert_eq!(entry.units_after, Units(units.try_into().unwrap()));
            }
        }
    }
}

#[test]
fn replay_100k_fixed_fills() {
    use std::{hint::black_box, time::Instant};

    let scenario = Scenario {
        initial_cash: Cents(10_000),
        events: (1..=100_000)
            .map(|seq| {
                if seq % 2 == 1 {
                    Event::Buy(fill(seq, 100, 100, 1))
                } else {
                    Event::Sell(fill(seq, 100, 120, 1))
                }
            })
            .collect(),
    };

    let start = Instant::now();
    let report = black_box(replay(black_box(&scenario))).unwrap();
    let elapsed = start.elapsed();
    assert_eq!(report.entries().len(), 100_000);
    assert_eq!(report.cash_minor(), 910_000);
    assert_eq!(report.fees_minor(), 100_000);
    assert_eq!(report.open_units(DEMO_ASSET), 0);
    println!(
        "replay={elapsed:?} input_bytes={} ledger_bytes={}",
        size_of_val(scenario.events.as_slice()),
        size_of_val(report.entries()),
    );
}
