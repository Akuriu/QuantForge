"""Build anonymized tapes for the V19 offline player from V18 and V13 inputs."""
import argparse
from datetime import datetime, timezone
import json
from pathlib import Path

from . import flow, forward, pumpswap, strategy


def utc(iso):
    return int(datetime.fromisoformat(iso).replace(tzinfo=timezone.utc).timestamp())


def packet(key, names, start, live, end, horizon, step, capital, limit, rows, population):
    signals, settlements = [], []
    for i, (t, x, allowed, paths) in enumerate(rows):
        signals.append([t, x, allowed])
        for cost, (when, amount, entered) in enumerate(paths):
            if not t < when <= t + horizon:
                raise ValueError("Invalid execution window")
            settlements.append([when, i, cost, amount, entered])
    return dict(schema="qf-replay/1", key=key, names=names, start=start, live=live, end=end,
                horizon=horizon, step=step, capital=capital, stop=limit, population=population,
                signals=signals, settlements=sorted(settlements))


def october(root):
    groups, record = forward.load(root, ("fit", "selection", "test"), at=30)
    rows = []
    for group in ("fit", "selection", "test"):
        for t, f, outcomes in groups[group]:
            paths = [outcomes[cost, "clock120"] for cost in ("standard", "stress")]
            rows.append((t+30, [f[k] for k in flow.NAMES], flow.screen(f),
                         [(t+p.end, p.amount, p.filled) for p in paths]))
    start = forward.START
    return packet("october", flow.NAMES, start, start+28800, start+86400, 180, 1800,
                  flow.SOL, 6, rows, record["migrations"])


def summer(root):
    times, snapshots, _ = pumpswap.read_tables(root)
    cases, _ = pumpswap.cohort(times, snapshots)
    start, live, end = map(utc, ("2026-06-09", "2026-07-01", "2026-07-14T15:27:46"))
    rows = []
    for c in cases:
        t = (c.signal.at+999999)//1000000
        if t+690 >= end:
            continue
        p = c.fixed
        paths = []
        for bps in (50, 200):
            amount = strategy.proceeds(p, bps) if p.entry else strategy.STAKE
            paths.append(((p.release+999999)//1000000, amount, p.entry is not None))
        rows.append((t, c.signal.x, True, paths))
    return packet("summer", strategy.FEATURES, start, live, end, 690, 86400,
                  strategy.CAPITAL, 3, rows, len(times))


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--october", type=Path)
    cli.add_argument("--summer", type=Path)
    cli.add_argument("--out", type=Path, required=True)
    args = cli.parse_args()
    if not (args.summer or args.october):
        cli.error("Supply at least one source")
    tapes = {}
    if args.october:
        tapes["october"] = october(args.october)
    if args.summer:
        tapes["summer"] = summer(args.summer)
    with args.out.open("x", encoding="utf-8") as f:
        json.dump(tapes, f, allow_nan=False, separators=(",", ":"))
    for name, tape in tapes.items():
        print(name, len(tape["signals"]), "eligible")


if __name__ == "__main__":
    main()
