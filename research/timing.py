"""One fixed comparison across three observation periods. No tuning on final outcomes."""
import argparse
import hashlib
import json
from pathlib import Path

from .data import bounded, decode, write_json
from .forward import evaluate, freeze, passes

TIMES = (30, 90, 180)


def select(specs):
    def quality(second):
        spec = specs[second]
        if not spec["selected"]:
            return (False, float("-inf"))
        scenarios = spec["selection"][spec["selected"]]
        return passes(scenarios), min(s["without_best"] for s in scenarios.values())

    return max(TIMES, key=quality)


def develop(tape, out):
    out.mkdir(parents=True)
    specs = {k: freeze(tape, k) for k in TIMES}
    for sec, spec in specs.items():
        write_json(out/f"{sec}.json", spec)
    plan = dict(second=select(specs), files={str(t):hashlib.sha256(
        bounded(out/f"{t}.json")).hexdigest() for t in TIMES})
    write_json(out/"plan.json", plan)
    return plan


def test(tape, path):
    plan = decode(bounded(path/"plan.json"))
    specs = {}
    for t in TIMES:
        raw = bounded(path/f"{t}.json")
        if hashlib.sha256(raw).hexdigest() != plan["files"][str(t)]:
            raise ValueError("Frozen experiment changed")
        specs[t] = decode(raw)
    at = select(specs)
    if plan["second"] != at:
        raise ValueError("Changed timing")
    results = {str(t):evaluate(tape, path/f"{t}.json", t) for t in TIMES}
    return dict(second=at, selected=specs[at]["selected"], passed=specs[at]["passed"],
                experiments=results, execution=False)


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--tape", type=Path, required=True)
    cli.add_argument("--out", type=Path, required=True)
    cli.add_argument("--evaluate", type=Path)
    args = cli.parse_args()
    if args.evaluate:
        report = test(args.tape, args.evaluate)
        write_json(args.out, report)
        print(report["second"], report["selected"], report["passed"])
    else:
        print(json.dumps(develop(args.tape, args.out), indent=2))
