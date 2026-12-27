"""Reproduce the offline PumpSwap migration experiment on two pinned public tables."""
import argparse
from collections import Counter, defaultdict
from dataclasses import dataclass
from datetime import datetime, timezone
from decimal import Decimal
import hashlib
import json
import math
import os
from pathlib import Path
from statistics import mean

from .data import address, write_json
from .strategy import (FEATURES, HORIZON, PROTOCOL, SECOND, SIGNAL, WAIT,
                       Trade, Quote, Signal, decide, observe, portfolio,
                       replay, score, target)

REVISION = "13bec2bf3089d56d50c35e602616d1b993bb37f5"
FILES = {
    "migrations.parquet": "ef5d5141fd94acbcd121bed50e39e525cf7777d25338fc9852a67fd8a085105d",
    "postgard_snapshots.parquet": "34a63b8333a41b3cc84d05461febe725cf37842fa0e21d6ea00472dcdcfa1e72",
}
VALID, TEST = (int(datetime(2026, 7, day, tzinfo=timezone.utc).timestamp()) * SECOND
               for day in (7, 10))


@dataclass(frozen=True)
class Case:
    mint: str
    quotes: list
    signal: Signal
    fixed: Trade
    guarded: Trade


def units(value, multiplier):
    if not math.isfinite(value) or value < 0:
        raise ValueError("Invalid money field")
    return int(Decimal(str(value)) * multiplier)


def read_tables(root):
    import pyarrow as pa
    import pyarrow.parquet as pq

    for name, digest in FILES.items():
        with (root / name).open("rb") as stream:
            if hashlib.file_digest(stream, "sha256").hexdigest() != digest:
                raise ValueError(f"Unexpected historical input {name}")
    times = {}
    migrations = pq.ParquetFile(root / "migrations.parquet")
    for batch in migrations.iter_batches(columns=["mint", "migrated_at"]):
        for mint, at in zip(batch[0].to_pylist(), batch[1].cast(pa.int64()).to_pylist()):
            if mint in times:
                raise ValueError("Duplicate migration")
            times[address(mint)] = at
    columns = ("mint snapshot_time pair_address dex_id incomplete_data "
               "price_usd liquidity_usd volume_5m buys_5m sells_5m").split()
    quotes = defaultdict(list)
    totals = Counter()
    table = pq.ParquetFile(root / "postgard_snapshots.parquet")
    for batch in table.iter_batches(batch_size=16384, columns=columns):
        data = [c.to_pylist() if i != 1 else c.cast(pa.int64()).to_pylist()
                for i, c in enumerate(batch.columns)]
        for mint, at, pair, dex, incomplete, price, depth, volume, buys, sells in zip(*data):
            totals["input"] += 1
            if dex != "pumpswap":
                totals["other_market"] += 1
                continue
            if not 0 <= at - times[mint] <= SIGNAL + HORIZON + WAIT:
                totals["outside_window"] += 1
                continue
            if incomplete is not False or None in (pair, price, depth, volume, buys, sells):
                totals["incomplete"] += 1
                continue
            quotes[mint].append(Quote(at, pair, units(price, 10**12), units(depth, 100),
                                      units(volume, 100), buys, sells))
            totals["used"] += 1
    return times, quotes, totals


def cohort(times, quotes):
    counters = Counter()
    cases = []
    for mint, time in sorted(times.items(), key=lambda item: (item[1], item[0])):
        samples = sorted(quotes.get(mint, []), key=lambda q: q.at)
        if any(a.at == b.at for a, b in zip(samples, samples[1:])):
            raise ValueError("Duplicate snapshot timestamp")
        signal, state = observe(time + SIGNAL, samples)
        counters[state] += 1
        if signal:
            cases.append(Case(mint, samples, signal, replay(signal, samples, False),
                              replay(signal, samples)))
    return cases, counters


def split(cases):
    groups = {name: [] for name in ("train", "validation", "holdout", "purged")}
    for case in cases:
        t = case.signal.at
        if any(t < cut <= t + HORIZON + WAIT for cut in (VALID, TEST)):
            groups["purged"].append(case)
        else:
            name = "train" if t < VALID else "validation" if t < TEST else "holdout"
            groups[name].append(case)
    return groups


def fit(cases):
    import numpy as np
    import sklearn
    from sklearn.linear_model import LogisticRegression, Ridge
    from sklearn.preprocessing import StandardScaler

    rows = [r for r in cases if r.guarded.entry]
    if len(rows) < 100:
        raise ValueError("Insufficient independent training migrations")
    through = max(r.signal.at + HORIZON + WAIT for r in cases)
    if through >= VALID:
        raise ValueError("Training overlaps validation")
    edge, loss = zip(*(target(r.guarded) for r in rows))
    if min(loss.count(1), loss.count(0)) < 10:
        raise ValueError("Insufficient downside observations")
    scale = StandardScaler()
    x = np.clip(scale.fit_transform([r.signal.x for r in rows]), -4., 4.)
    value = Ridge(alpha=40, solver="cholesky").fit(x, edge)
    risk = LogisticRegression(C=.1, max_iter=500, random_state=17).fit(x, loss)
    if max(risk.n_iter_) >= 500:
        raise ValueError("Risk fit failed to converge")
    model = dict(protocol=PROTOCOL, features=list(FEATURES), trained_through=through,
                 train_fills=len(rows), sklearn=sklearn.__version__,
                 mean=scale.mean_.tolist(), scale=scale.scale_.tolist(),
                 edge=dict(coef=value.coef_.tolist(), bias=float(value.intercept_)),
                 loss=dict(coef=risk.coef_[0].tolist(), bias=float(risk.intercept_[0])),
                 prior_loss=mean(loss), prior_edge=mean(edge))
    ranks = value.predict(x) - .25 * risk.predict_proba(x)[:, 1]
    model["cutoff"] = float(np.quantile(ranks, .8))
    return model


def qualify(stats):
    """Fixed validation gate. Stress must survive deletion of the best fill."""
    return (stats["filled"] >= 30 and stats["days"] >= 3 and stats["open"] == 0
            and stats["zero_recovery_cents"] > 0 and stats["without_best_cents"] > 0)


def assess(rows, model, phase):
    events = defaultdict(list)
    forecasts, journal = [], []
    for r in rows:
        s = r.signal
        p = score(model, s)
        ranked = p["rank"] >= model["cutoff"]
        eligible = ranked and p["edge"] > 0 and p["loss"] <= model["prior_loss"]
        choices = {"all_fixed": True, "all_guarded": True, "momentum_fixed": s.momentum,
                   "ranked_fixed": ranked, "ranked_guarded": ranked, "candidate": eligible}
        if phase == "holdout":
            decision = decide(model, s.at, r.quotes)
            choices["policy"] = decision["paper"]
        for name, take in choices.items():
            seq = events[name]
            if take:
                seq.append((s.at, r.fixed if name.endswith("_fixed") else r.guarded))
        if r.guarded.entry:
            forecasts.append((p, *target(r.guarded)))
        journal.append(dict(mint=r.mint, at_us=s.at, phase=phase, forecast=p, signals=choices,
                            outcome=r.guarded.reason, release_us=r.guarded.release,
                            policy_reason=decision["reason"] if phase == "holdout" else None))
    if len(forecasts) < 20:
        raise ValueError("Insufficient evaluation coverage")
    results = {}
    for bps in (50, 200):
        results[str(bps)] = {name: portfolio(seq, bps) for name, seq in events.items()}
        results[str(bps)]["no_trade"] = portfolio([], bps)
    metrics = dict(
        filled=len(forecasts),
        adverse=sum(y for p, v, y in forecasts),
        brier=mean((p["loss"] - y)**2 for p, v, y in forecasts),
        prior_brier=mean((model["prior_loss"] - y)**2 for p, v, y in forecasts),
        value_mae=mean(abs(p["edge"] - v) for p, v, y in forecasts),
        prior_mae=mean(abs(model["prior_edge"] - v) for p, v, y in forecasts))
    return dict(metrics=metrics, portfolio=results,
                counterfactual_exits=dict(Counter(r.guarded.reason for r in rows))), journal


def run(root, out):
    if out.exists():
        raise ValueError("Use a new report directory")
    times, quotes, snapshots = read_tables(root)
    cases, coverage = cohort(times, quotes)
    groups = split(cases)
    model = fit(groups["train"])
    validation, journal = assess(groups["validation"], model, "validation")
    model["validation_passed"] = qualify(validation["portfolio"]["200"]["candidate"])
    model["validated_through"] = TEST - 1
    holdout, later = assess(groups["holdout"], model, "holdout")
    result = dict(protocol=PROTOCOL, source_revision=REVISION, files=FILES,
                  live_execution=False, simulated=True, migrations=len(times),
                  snapshots=dict(snapshots), coverage=dict(coverage),
                  groups={k: len(v) for k, v in groups.items()}, train_fills=model["train_fills"],
                  validation_passed=model["validation_passed"],
                  validation=validation, holdout=holdout)
    out.mkdir(parents=True)
    write_json(out / "evaluation.json", result)
    write_json(out / "model.json", model)
    with (out / "journal.jsonl").open("x", encoding="utf-8") as file:
        for record in journal + later:
            file.write(json.dumps(record, sort_keys=True, allow_nan=False) + "\n")
    return result


if __name__ == "__main__":
    for key in ("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS"):
        os.environ.setdefault(key, "1")
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--input", type=Path, required=True)
    cli.add_argument("--out", type=Path, required=True)
    args = cli.parse_args()
    try:
        summary = run(args.input, args.out)
    except (ImportError, OSError, ValueError, TypeError, KeyError) as error:
        cli.error(str(error))
    print(json.dumps({k: v for k, v in summary.items() if k not in ("validation", "holdout")}, indent=2))
