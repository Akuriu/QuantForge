"""Research-only V20 transformations. Keep identity data outside both replay files."""
import argparse
from collections import Counter, deque
from pathlib import Path
import math

from . import flow, forward, playback, pumpswap, strategy
from .data import bounded, decode, write_json

OCT_NAMES = ["experienced_share", "prior_effect", "flow_weighted_effect",
             "top_three_net", "net_hhi", "net_breadth"]
SUM_NAMES = ["price_depth_gap", "thin_momentum", "buy_pressure", "activity_gap"]


def barrier(value, basis, peak, depth, origin):
    if 2*depth <= origin:
        return "depth"
    if 100*value <= 85*basis:
        return "stop"
    if 100*value >= 130*basis:
        return "profit"
    if 100*peak >= 120*basis and 100*value <= 88*peak:
        return "trail"
    return None


def trade_exit(data, cost):
    """Reuse the original entry and timer assumptions. Inspect one later state per second."""
    age = data["age"]
    i = flow.before(age, 30 + cost.delay)
    if i == len(age) or age[i] > 45:
        return flow.Outcome(45, flow.BET, "unfilled")
    state = flow.snapshot(data, i)
    units = flow.acquire(state, cost)
    if units <= 0:
        return flow.Outcome(int(age[i]), flow.BET, "unfilled")
    trigger, why, peak = 150, "timer", flow.BET
    j = flow.before(age, int(age[i])+1)
    while j < len(age) and age[j] < 150:
        now = int(age[j])
        quote = flow.snapshot(data, j)
        mark = flow.sell(units, quote, cost)
        if mark is None:
            trigger, why = now, "depth"
            break
        peak = max(peak, mark)
        hit = barrier(mark, flow.BET, peak, quote[1], state[1])
        if hit:
            trigger, why = now, hit
            break
        j = flow.before(age, now+1)
    j = flow.before(age, trigger+cost.delay)
    if j < len(age) and age[j] <= trigger+60:
        amount = flow.sell(units, flow.snapshot(data, j), cost)
        if amount is not None:
            return flow.Outcome(int(age[j]), amount, why)
    return flow.Outcome(trigger+60, None, "blocked_" + why)


def quote_exit(case):
    """Summer has quotes only. After a barrier, wait for a later executable quote."""
    entry = case.fixed.entry
    if entry is None:
        return case.fixed
    peak = entry.price
    deadline = case.signal.at + strategy.HORIZON
    for q in case.quotes:
        if q.at <= entry.at:
            continue
        if q.at >= deadline or q.pair != entry.pair:
            return case.fixed
        peak = max(peak, q.price)
        hit = barrier(q.price, entry.price, peak, q.depth, entry.depth)
        if not hit:
            continue
        for later in case.quotes:
            if later.at < q.at + strategy.LATENCY:
                continue
            if later.at > q.at + strategy.WAIT:
                break
            if later.pair != entry.pair or later.depth < 100_000 or not min(later.sells, later.volume):
                return strategy.Trade(entry, None, "blocked_" + hit, later.at)
            return strategy.Trade(entry, later, hit, later.at)
        return strategy.Trade(entry, None, "missing_" + hit, q.at + strategy.WAIT)
    return case.fixed


def net_buyers(data):
    n = flow.before(data["age"], 30)
    amounts = Counter()
    for u, buy, amount, insider in zip(*(data[k][:n] for k in ("user", "buy", "amount", "insider"))):
        if not insider and amount > 0:
            amounts[int(u)] += int(amount) * (1 if buy else -1)
    return +amounts


class Cohorts:
    """Track hypothetical follow-on outcomes. Each migration counts at most once per address."""
    def __init__(self):
        self.queue = deque()
        self.total = self.count = 0
        self.sums = Counter()
        self.counts = Counter()
        self.last = -1

    def observe(self, t, buyers, outcome):
        if t < self.last:
            raise ValueError("Reversed decision")
        self.last = t
        while self.queue and self.queue[0][0] < t:
            _, users, y = self.queue.popleft()
            self.total += y
            self.count += 1
            for u in users:
                self.sums[u] += y
                self.counts[u] += 1
        avg = self.total / max(1, self.count)
        weights = sum(buyers.values()) or 1
        n = len(buyers) or 1
        known = [u for u in buyers if self.counts[u] >= 3]
        effects = {u: (self.sums[u]-avg*self.counts[u])/(8+self.counts[u]) for u in known}
        shares = sorted((v/weights for v in buyers.values()), reverse=True)
        features = [len(known)/n, sum(effects.values())/n,
                    sum(effects[u]*buyers[u]/weights for u in known),
                    sum(shares[:3]), sum(v*v for v in shares), math.log1p(len(buyers))]
        if outcome.filled:
            y = min(1., outcome.pnl / flow.BET)
            self.queue.append((t+180, tuple(buyers), y))
        return features


def october(root, tape):
    import numpy as np
    import pyarrow.parquet as pq

    meta = decode(bounded(root/"index.json"))
    table = pq.read_table(root/"ticks.parquet")
    arrays = {k: table[k].to_numpy() for k in table.column_names}
    order = np.argsort(arrays["pool"], kind="stable")
    ids = arrays["pool"][order]
    history = Cohorts()
    for i, item in sorted(enumerate(meta["pools"]), key=lambda pair: pair[1]["start"]):
        start = item["start"]
        if forward.window(start) == "purged":
            continue
        a, b = np.searchsorted(ids, (i, i+1))
        data = {k: v[order[a:b]] for k, v in arrays.items()}
        f, _ = flow.describe(data, item["prior"], at=30)
        if not f:
            continue
        fixed = flow.replay(data, "clock120", flow.COSTS["stress"], 30)
        x = history.observe(start+30, net_buyers(data), fixed)
        paths = []
        for cost in ("standard", "stress"):
            p = trade_exit(data, flow.COSTS[cost])
            paths.append([start+p.end, p.amount, p.filled, p.reason])
        yield start+30, [f[k] for k in flow.NAMES], x, paths


def summer(root, tape):
    times, snapshots, _ = pumpswap.read_tables(root)
    cases, _ = pumpswap.cohort(times, snapshots)
    for case in cases:
        t = (case.signal.at+999999)//1000000
        if t+tape["horizon"] >= tape["end"]:
            continue
        r, d, _, vol, _, f, count, value, _, _ = case.signal.x
        x = [r-d, max(r, 0)*max(-d, 0), (2*f-1)*vol, count-value]
        p = quote_exit(case)
        paths = []
        for bps in (50, 200):
            amount = strategy.proceeds(p, bps) if p.entry else strategy.STAKE
            paths.append([(p.release+999999)//1000000, amount, p.entry is not None, p.reason])
        yield t, list(case.signal.x), x, paths


def enrich(tape, names, records):
    tape["extra_names"] = names
    tape["extra"] = []
    outcomes = []
    for i, (signal, record) in enumerate(zip(tape["signals"], records, strict=True)):
        t, x, extra, paths = record
        if signal[0] != t or list(signal[1]) != x or len(names) != len(extra) or len(paths) != 2:
            raise ValueError("Feature mismatch")
        tape["extra"].append(extra)
        for k, (when, amount, entered, reason) in enumerate(paths):
            if not t < when <= t+tape["horizon"]:
                raise ValueError("Invalid exit time")
            outcomes.append([when, i, k, amount, entered, reason])
    tape["barriers"] = sorted(outcomes)
    return tape


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--october", type=Path, required=True)
    cli.add_argument("--summer", type=Path, required=True)
    cli.add_argument("--out", type=Path, required=True)
    args = cli.parse_args()
    if args.out.exists():
        cli.error("Use a new file")
    oct_tape, sum_tape = playback.october(args.october), playback.summer(args.summer)
    result = {"october": enrich(oct_tape, OCT_NAMES, october(args.october, oct_tape)),
              "summer": enrich(sum_tape, SUM_NAMES, summer(args.summer, sum_tape))}
    write_json(args.out, result)
    for name, tape in result.items():
        print(name, len(tape["signals"]), "eligible")


if __name__ == "__main__":
    main()
