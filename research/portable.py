"""Pack only anonymous scenario outcomes, then reproduce all ledgers with Python alone."""
import argparse
from dataclasses import asdict
import hashlib
import json
from pathlib import Path

from .flow import COSTS, Outcome, ledger


def pack(root, plans, final):
    from .data import bounded, decode
    from .forward import load, methods, rules
    from .timing import TIMES

    result = {}
    measured = decode(bounded(final))
    for at in TIMES:
        detail = measured["experiments"][str(at)]
        raw = bounded(plans/f"{at}.json")
        if hashlib.sha256(raw).hexdigest() != detail["frozen_sha256"]:
            raise ValueError("Selection file changed")
        locked = decode(raw)
        groups, record = load(root, ("test",), at)
        if record["tape"] != detail["tape"]:
            raise ValueError("Input changed")
        rows = []
        for t, f, outcomes in groups["test"]:
            active = [k for k, v in rules(locked["model"], f).items() if v]
            paths = {kind: {m: asdict(outcomes[kind, m]) for m in methods(at)} for kind in COSTS}
            rows.append(dict(t=t, rules=active, paths=paths))
        result[str(at)] = dict(rows=rows, expected=detail["diagnostics"])
    return result


def repeat(data):
    for sec, sample in data.items():
        for name, results in sample["expected"].items():
            rule, exit_rule = name.split("/")
            for cost, reference in results.items():
                events = [(r["t"], Outcome(**r["paths"][cost][exit_rule])) for r in sample["rows"]
                          if rule in r["rules"]]
                if ledger(events, int(sec)) != reference:
                    raise ArithmeticError(f"Mismatch at {sec}/{name}/{cost}")
                yield sec, name, cost, reference


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--pack", type=Path, help="Local tape directory")
    cli.add_argument("--plans", type=Path)
    cli.add_argument("--final", type=Path)
    cli.add_argument("--data", type=Path, default=Path("paper.json"))
    args = cli.parse_args()
    if args.pack:
        data = pack(args.pack, args.plans, args.final)
        with args.data.open("x", encoding="utf-8") as file:
            json.dump(data, file, allow_nan=False, separators=(",",":"))
    else:
        with args.data.open("rb") as file:
            raw = file.read(4_000_001)
        if len(raw) > 4_000_000:
            raise ValueError("Unexpected capture size")
        data = json.loads(raw)
    rows = list(repeat(data))
    if len(rows) != 98:
        raise ValueError("Incomplete report")
    print("seconds  simulation             costs          fills  net SOL     without best")
    for sec, name, cost, r in rows:
        net = r["conservative"] / 1e9
        other = r["without_best"]
        trimmed = "n/a" if other is None else f"{other/1e9:+.6f}"
        print(f"{sec:>7}  {name:<21}  {cost:<13}  {r['filled']:>5}  {net:+.6f}    {trimmed}")
    print("98 paper ledgers verified. Historical diagnostics only. Policy abstained.")


if __name__ == "__main__":
    main()
