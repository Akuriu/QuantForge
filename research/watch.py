"""Prioritize read-only follow-up after the first closed minute of a launch."""
import argparse
from collections import Counter
import hashlib
import json
import math
import os
import struct
from pathlib import Path
from statistics import median

from .data import utc, write_json
from .pumpswap import REVISION, TEST, VALID, cohort, read_tables, split
from .strategy import DAY, SECOND, SIGNAL, portfolio

FILES = {
    "tokens.parquet": "c005d86d424013e5c78701161b025f3d8c3d472afb61466e0ad6fd5afe9e8ea6",
    "snapshots.parquet": "41b6a221dca6ea01d68fac2129c3c5cd3966a27839f267e0f6aa4e980b6fc7d8",
}
PROTOCOL = "qf-watch-65s/1"
INPUTS = ["log_buys", "log_sells", "buy_share", "log_close_sol", "log_return", "log_fade"]
DELAY = 65 * SECOND
WINDOW = 1800 * SECOND


def features(buys, sells, opening, high, close):
    if any(type(n) is not int or not 0 <= n <= 10**8 for n in (buys, sells)):
        raise ValueError("Invalid activity")
    if (buys + sells == 0 or not all(math.isfinite(x) and 0 < x <= high <= 1e6
                                   for x in (opening, close))):
        raise ValueError("Inactive or invalid candle")
    return (math.log1p(buys), math.log1p(sells), buys / (buys + sells),
            math.log(close), math.log(close / opening), math.log(close / high))


def tree_probability(trees, x):
    """Bound the walk even for malformed JSON. Match the estimator's float32 input."""
    values = struct.unpack("<6f", struct.pack("<6f", *x))
    if len(trees) != 32:
        raise ValueError("Invalid tree count")
    result = 0.
    for tree in trees:
        i = 0
        for depth in range(8):
            if type(i) is not int or not 0 <= i < len(tree):
                raise ValueError("Invalid child")
            node = tree[i]
            if len(node) == 1 and 0 <= node[0] <= 1:
                result += node[0]
                break
            j, cut, left, right = node
            if type(j) is not int or not 0 <= j < len(x) or not math.isfinite(cut):
                raise ValueError("Invalid node")
            i = left if values[j] <= cut else right
        else:
            raise ValueError("Invalid tree depth")
    return result / len(trees)


def export_tree(tree):
    return [[float(tree.value[i, 0, 1])] if tree.children_left[i] == -1 else
            [int(tree.feature[i]), float(tree.threshold[i]),
             int(tree.children_left[i]), int(tree.children_right[i])]
            for i in range(tree.node_count)]


def watch(model, detected, received, buys, sells, opening, high, close):
    """Score only a timely first candle, expressed in SOL, for ungraduated launches."""
    t = utc(detected) + DELAY
    if (model.get("protocol") != PROTOCOL or model.get("inputs") != INPUTS
            or t <= utc(model["validated_through"])):
        raise ValueError("Incompatible watch model or overlapping time")
    if not t - 5 * SECOND <= utc(received) <= t:
        return {"watch": False, "reason": "untimely"}
    x = features(buys, sells, opening, high, close)
    if model.get("kind") == "forest":
        if not 0 < model["cutoff"] <= 1:
            raise ValueError("Invalid watch cutoff")
        value = tree_probability(model["trees"], x)
        return {"watch": value >= model["cutoff"], "score": value, "reason": "archive_priority"}
    if model.get("kind") != "linear":
        raise ValueError("Unknown estimator")
    z = []
    for value, mean, scale in zip(x, model["mean"], model["scale"], strict=True):
        if not math.isfinite(mean) or not math.isfinite(scale) or scale <= 0:
            raise ValueError("Invalid feature scaling")
        z.append(max(-5., min(5., (value - mean) / scale)))
    logit = model["bias"] + math.fsum(a*b for a, b in zip(z, model["weights"], strict=True))
    if not math.isfinite(logit) or not 0 < model["cutoff"] <= 1:
        raise ValueError("Invalid watch parameters")
    value = 1 / (1 + math.exp(-max(-60., min(60., logit))))
    return {"watch": value >= model["cutoff"], "score": value, "reason": "archive_priority"}


def first_minutes(root):
    import numpy as np
    import pyarrow as pa
    import pyarrow.compute as pc
    import pyarrow.parquet as pq

    for name, digest in FILES.items():
        with (root / name).open("rb") as stream:
            if hashlib.file_digest(stream, "sha256").hexdigest() != digest:
                raise ValueError(f"Unexpected historical input {name}")
    table = pq.ParquetFile(root / "tokens.parquet").read(
        columns=["mint", "detected_at", "graduated_at", "top10_pct_suspect"])
    times = table[1].cast(pa.int64()).combine_chunks()
    if pc.count_distinct(times).as_py() != len(times) or pc.count_distinct(table[0]).as_py() != len(times):
        raise ValueError("Ambiguous launches")
    candles = np.full((len(times), 6), np.nan)
    seen = np.zeros(len(times), dtype=bool)
    cols = ("mint bucket_start bucket_seconds trade_count buy_count sell_count "
            "price_open price_high price_close").split()
    data = pq.ParquetFile(root / "snapshots.parquet")
    for batch in data.iter_batches(batch_size=524288, columns=cols):
        # Match the exact launch clock AND mint. No later bucket can substitute.
        starts = batch[1].cast(pa.int64())
        loc = pc.index_in(starts, value_set=times)
        mask = pc.and_(pc.is_valid(loc), pc.equal(batch[2], 60))
        idx = pc.filter(loc, mask)
        part = batch.filter(mask)
        same = pc.equal(pc.take(table[0], idx).cast(pa.large_string()), part[0])
        ids = pc.filter(idx, same).to_numpy()
        if seen[ids].any() or np.unique(ids).size != len(ids):
            raise ValueError("Ambiguous opening bucket")
        seen[ids] = True
        part = part.filter(same)
        for k in range(6):
            candles[ids, k] = part[3+k].to_numpy(zero_copy_only=False)
    return table, candles, data.metadata.num_rows


def partition(at, end, gaps, limit):
    """Purge outcome windows touching receipt gaps or split boundaries."""
    from bisect import bisect_right
    if end > limit:
        return "censored"
    i = bisect_right(gaps, (end, math.inf)) - 1
    if i >= 0 and gaps[i][1] > at - DELAY:
        return "gap"
    if any(at < cut <= end for cut in (VALID, TEST)):
        return "purged"
    return "train" if at < VALID else "validation" if at < TEST else "holdout"


def prepare(table, candles):
    import numpy as np
    import pyarrow as pa
    import pyarrow.compute as pc

    times = table[1].cast(pa.int64()).to_numpy()
    graduated = pc.fill_null(table[2].cast(pa.int64()), -1).to_numpy()
    flagged = pc.fill_null(table[3], False).to_numpy()
    ordered = np.sort(times)
    gaps = [(int(ordered[i]), int(ordered[i+1]))
            for i in np.flatnonzero(np.diff(ordered) > 600 * SECOND)]
    coverage, data = Counter(), {"train": [], "validation": [], "holdout": []}
    for i in np.argsort(times):
        t = int(times[i]) + DELAY
        g = int(graduated[i])
        total, buy, sell, opening, high, close = candles[i]
        if 0 <= g <= t:
            coverage["already_graduated"] += 1
        elif flagged[i]:
            coverage["source_flag"] += 1
        elif math.isnan(total):
            coverage["no_first_minute"] += 1
        elif not total:
            coverage["no_activity"] += 1
        elif not (buy + sell == total and 0 < opening <= high and 0 < close <= high
                  and math.isfinite(high)):
            coverage["invalid_or_missing"] += 1
        else:
            group = partition(t, t + WINDOW, gaps, ordered[-1])
            coverage[group] += 1
            if group in data:
                x = features(int(buy), int(sell), opening, high, close)
                lead = (g-t)/SECOND if t < g <= t + WINDOW else None
                data[group].append((t, i, x, int(total), lead))
    return coverage, data


def train(data):
    import numpy as np
    import sklearn
    from sklearn.linear_model import LogisticRegression
    from sklearn.ensemble import RandomForestClassifier
    from sklearn.metrics import average_precision_score
    from sklearn.preprocessing import StandardScaler

    def arrays(rows):
        x = np.asarray([r[2] for r in rows])
        y = np.asarray([int(r[4] is not None) for r in rows])
        if y.sum() < 20 or len(y) - y.sum() < 20:
            raise ValueError("Insufficient watch labels")
        return x, y

    x, y = arrays(data["train"])
    scaler = StandardScaler().fit(x)

    def norm(a):
        return np.clip(scaler.transform(a), -5, 5)

    clf = LogisticRegression(C=.1, max_iter=500, random_state=17).fit(norm(x), y)
    if max(clf.n_iter_) >= 500:
        raise ValueError("Watch fit did not converge")
    v, _ = arrays(data["validation"])
    cutoff = float(np.quantile(clf.predict_proba(norm(v))[:, 1], .99))
    activity = float(np.quantile([r[3] for r in data["validation"]], .99))
    model = dict(kind="linear", protocol=PROTOCOL, inputs=INPUTS, validated_through=TEST-1,
                 mean=scaler.mean_.tolist(), scale=scaler.scale_.tolist(),
                 weights=clf.coef_[0].tolist(), bias=float(clf.intercept_[0]),
                 cutoff=cutoff, sklearn=sklearn.__version__)
    # Exploratory challenger after the documented July 3 collection break.
    recent = [row for row in data["train"] if row[0] - DELAY >= VALID - 3 * DAY]
    rx, ry = arrays(recent)
    forest = RandomForestClassifier(n_estimators=32, max_depth=7, min_samples_leaf=40,
                                    random_state=17, n_jobs=1).fit(rx, ry)
    forest_cut = float(np.quantile(forest.predict_proba(v)[:, 1], .99))
    challenger = dict(kind="forest", protocol=PROTOCOL, inputs=INPUTS, validated_through=TEST-1,
                      cutoff=forest_cut, sklearn=sklearn.__version__,
                      trees=[export_tree(est.tree_) for est in forest.estimators_])
    report = {"training": {"rows": len(y), "positives": int(y.sum()),
                           "recent_rows": len(ry), "recent_positives": int(ry.sum())}}
    alerts = []
    for phase in ("validation", "holdout"):
        rows = data[phase]
        a, b = arrays(rows)
        scores = clf.predict_proba(norm(a))[:, 1]
        baseline = np.array([r[3] for r in rows])
        report[phase] = {"rows": len(b), "positives": int(b.sum()), "base_rate": float(b.mean())}
        tree_scores = forest.predict_proba(a)[:, 1]
        for name, values, threshold in (("watch", scores, cutoff), ("activity", baseline, activity),
                                        ("forest_exploratory", tree_scores, forest_cut)):
            selected = values >= threshold
            n = int(selected.sum())
            hits = int(b[selected].sum())
            leads = [r[4] for r, keep in zip(rows, selected) if keep and r[4] is not None]
            report[phase][name] = dict(
                alerts=n, matched=hits, unmatched=n-hits, threshold=threshold,
                # Same-budget ranking diagnostic, never used to generate alerts.
                matched_top_500=int(b[np.argsort(-values, kind="stable")[:500]].sum()),
                precision=hits/n if n else None, recall=hits/int(b.sum()),
                median_lead_seconds=median(leads) if leads else None,
                average_precision=float(average_precision_score(b, values)))
        if phase == "holdout":
            for r, s, f in zip(rows, scores, tree_scores):
                if s >= cutoff or f >= forest_cut:
                    alerts.append((r[1], r[0], float(s), float(f), r[4]))
    return model, challenger, report, alerts


def follow(alert_times, cases):
    """Descriptive check only. No graduation outcome field is used for admission."""
    matched = [r for r in cases if r.mint in alert_times and
               0 < (r.signal.at - SIGNAL) - alert_times[r.mint] <= WINDOW]
    results = {}
    for kind in ("fixed", "guarded"):
        events = [(r.signal.at, getattr(r, kind)) for r in matched]
        results[kind] = {str(bps): portfolio(events, bps) for bps in (50, 200)}
    return dict(alerts=len(alert_times), linked=len(matched), portfolio=results)


def run(root, out, paper=False):
    if out.exists():
        raise ValueError("Use a new report directory")
    table, candles, count = first_minutes(root)
    coverage, data = prepare(table, candles)
    model, challenger, report, alerts = train(data)
    selected = {i: (s >= model["cutoff"], f >= challenger["cutoff"]) for i, t, s, f, lead in alerts}
    for t, i, x, n, lead in data["holdout"]:
        _, buys, sells, opening, high, close = candles[i]
        p = watch(model, t - DELAY, t, int(buys), int(sells), opening, high, close)
        f = watch(challenger, t - DELAY, t, int(buys), int(sells), opening, high, close)
        if (p["watch"], f["watch"]) != selected.get(i, (False, False)):
            raise ArithmeticError("Portable watch mismatch")
    report.update(protocol=PROTOCOL, source_revision=REVISION, files=FILES,
                  launches=len(table), buckets=count, coverage=dict(coverage), live_execution=False)
    if paper:
        times, quotes, _ = read_tables(root)
        cases, _ = cohort(times, quotes)
        alert_times = {table[0][int(i)].as_py(): t for i, t, s, f, lead in alerts
                       if f >= challenger["cutoff"]}
        report["exploratory_followup"] = follow(alert_times, split(cases)["holdout"])
    out.mkdir(parents=True)
    write_json(out / "watch.json", model)
    write_json(out / "forest.json", challenger)
    write_json(out / "evaluation.json", report)
    with (out / "alerts.jsonl").open("x", encoding="utf-8") as file:
        for i, t, s, f, lead in alerts:
            file.write(json.dumps(dict(mint=table[0][int(i)].as_py(), at_us=t,
                                      linear=s, forest=f, lead_seconds=lead), allow_nan=False) + "\n")
    return report


if __name__ == "__main__":
    for key in ("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS"):
        os.environ.setdefault(key, "1")
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--input", type=Path, required=True)
    cli.add_argument("--out", type=Path, required=True)
    cli.add_argument("--paper", action="store_true", help="Link alerts to the offline PumpSwap replay")
    args = cli.parse_args()
    try:
        print(json.dumps(run(args.input, args.out, args.paper), indent=2))
    except (ImportError, OSError, ValueError, TypeError, KeyError) as error:
        cli.error(str(error))
