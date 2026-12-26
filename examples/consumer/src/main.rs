use quantforge_core::{ReplayError, Scenario, replay};

fn main() -> Result<(), ReplayError> {
    let report = replay(&Scenario::fx02())?;
    assert_eq!(report.cash_minor(), 9899);
    assert_eq!(report.open_units("DEMO_A"), 100);
    assert!(report.exit_blocked());
    println!(
        "SIMULATION • FX-02 • {} cents • exit blocked",
        report.cash_minor()
    );
    Ok(())
}
