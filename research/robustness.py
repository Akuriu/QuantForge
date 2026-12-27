"""Diagnostic only. Resample hourly contributions without reselecting a rule."""
import argparse
import json
from pathlib import Path
import random

from .data import bounded, decode, write_json
from .flow import COSTS, ledger
from .forward import BLOCK, START, load, rules


def diagnostic(groups, count=10000):
    """Fixed seed. Percentile range is descriptive with only eight hours."""
    rng = random.Random(1837)
    values = sorted(sum(rng.choices(groups, k=len(groups))) for _ in range(count))
    return dict(p05=values[count//20], p95=values[19*count//20],
                positive_draws=sum(x > 0 for x in values), draws=count,
                hours_up=sum(x>0 for x in groups), hours=groups)


def inspect(root, frozen, report):
    # This path was identified after test inspection. It cannot change the gate.
    spec = decode(bounded(frozen/"30.json"))
    groups, record = load(root, ("test",), 30)
    raw = decode(bounded(report))
    test = raw["experiments"]["30"]
    if spec["tape"] != record["tape"] or test["tape"] != record["tape"]:
        raise ValueError("Mismatched data")
    result = {}
    for kind in COSTS:
        matches = [(start, out[kind, "clock120"]) for start, f, out in groups["test"]
                   if rules(spec["model"], f)["selective"]]
        expected = test["diagnostics"]["selective/clock120"][kind]
        if ledger(matches, 30) != expected or expected["filled"] != len(matches):
            raise ValueError("Cannot attribute skipped or inconsistent entries")
        hours = [0]*8
        for start, trade in matches:
            hours[(start - START - 2*BLOCK)//3600] += trade.pnl
        result[kind] = diagnostic(hours)
    for kind in COSTS:
        cases = [v[kind] for d in raw["experiments"].values() for v in d["diagnostics"].values()]
        result[kind]["variants"] = len(cases)
        result[kind]["positive"] = sum(x["conservative"]>0 for x in cases)
        result[kind]["positive_without_best"] = sum((x["without_best"] or 0)>0 for x in cases)
    return dict(exploratory=True, method="selective/clock120", decision_second=30, results=result)


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--tape", type=Path, required=True)
    cli.add_argument("--frozen", type=Path, required=True)
    cli.add_argument("--report", type=Path, required=True)
    cli.add_argument("--out", type=Path, required=True)
    args = cli.parse_args()
    result = inspect(args.tape, args.frozen, args.report)
    write_json(args.out, result)
    print(json.dumps(result, indent=2))
