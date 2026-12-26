"""Reproducible, local studies. Raw provider material stays private."""
from collections import Counter
import json
from pathlib import Path
import time

from .data import STEP, HORIZON, bounded, cohort, decode, examples, panel, write_json
from .model import PROTOCOL, digest, metrics, score, study, synthetic


def load(source, path=None):
    if source == "synthetic":
        if path is not None:
            raise ValueError("Synthetic study must use the built-in generator")
        series = synthetic()
        counts = Counter(received=sum(map(len,series.values())))
    elif source in ("gecko-ohlcv", "recorder-receipts") and path is not None:
        series, counts = (panel if source == "gecko-ohlcv" else cohort)(path,int(time.time()))
    else:
        raise ValueError("Choose exactly one source and provide the matching input")
    rows, outcomes = examples(series)
    counts.update(outcomes)
    coverage = dict(schema="qf-coverage/1", protocol=PROTOCOL, source=source,
                    digest=digest(series), series=len(series), eligible_series=len({r.key for r in rows}),
                    labeled_series=len({r.key for r in rows if r.y is not None}), counts=dict(counts))
    return series,rows,coverage


def stress(journal):
    # Skip overlapping decisions per pool before examining their labels.
    next_time, samples = {}, []
    for row in journal:
        if row["fold"] != 2:
            continue
        key = tuple(row["key"])
        if row["time"] < next_time.get(key,0):
            continue
        next_time[key] = row["time"] + HORIZON*STEP
        samples.append(row)
    return dict(count=len(samples), unresolved=sum(r["label"] is None for r in samples),
                models={k:metrics([(r["label"],r["probabilities"][k]) for r in samples
                                    if r["label"] is not None]) for k in ("prior","logistic","boosting")})


def forecast(source, path, model_path, out):
    if source == "synthetic":
        raise ValueError("Use the built-in synthetic evaluation")
    model = decode(bounded(model_path,32_768))
    if model["source"] != source or model["protocol"] != PROTOCOL:
        raise ValueError("Source or horizon mismatch")
    _, rows, coverage = load(source,path)
    eligible = [r for r in rows if r.t > model["trained_through"]]
    journal = [dict(key=r.key,time=r.t,p=score(model,r.x),label=r.y) for r in eligible]
    resolved = [r for r in journal if r["label"] is not None]
    summary = dict(schema="qf-shadow/1", coverage=coverage, scored=len(journal), resolved=len(resolved),
        model_train_through=model["trained_through"],training_digest=model["digest"],
        metrics=metrics([(r["label"],r["p"]) for r in resolved]),
        baseline=metrics([(r["label"],model["prior"]) for r in resolved]),execution=False)
    out.mkdir(parents=True,exist_ok=False)
    write_json(out/"shadow.json",summary)
    write_journal(out,journal)
    return summary


def write_journal(out, journal):
    with (out/"forecasts.ndjson").open("x", encoding="utf-8") as file:
        for record in journal:
            file.write(json.dumps(record, sort_keys=True, allow_nan=False)+"\n")


def train(source, path, out):
    series,rows,coverage = load(source,path)
    out.mkdir(parents=True,exist_ok=False)
    write_json(out/"coverage.json",coverage)
    model, folds, journal = study(rows,source)
    model["digest"] = coverage["digest"]
    reasons = ["No executable depth or verified fills", "No prospective replication"]
    if source == "synthetic":
        reasons.append("Fictional data")
    if min(f["models"]["prior"]["positives"] for f in folds) < 10:
        reasons.append("At least one evaluation window has <10 positive labels")
    if any(f["models"]["logistic"]["brier"] >= f["models"]["prior"]["brier"] for f in folds):
        reasons.append("Logistic Brier score did not improve in every window")
    result = dict(schema="qf-evaluation/1", protocol=PROTOCOL, coverage=coverage, folds=folds,
        nonoverlap=stress(journal),execution=False, limitations=reasons,
        sklearn=model["sklearn"])
    write_json(out/"model.json",model)
    write_json(out/"evaluation.json",result)
    write_journal(out,journal)
    if source == "synthetic":
        # Only the internal simulated path can produce a Rust ledger input.
        prices = {(key,bar.end):round(1e6*bar.close) for key,bars in series.items() for bar in bars}
        tape = [dict(time=r["time"], asset=r["key"][0], price_micros=prices[r["key"],r["time"]],
                     score_ppm=round(1e6*r["probabilities"]["logistic"]))
                for r in journal if r["fold"] == 2]
        write_json(out/"simulation.json",dict(schema="qf-sim-score/1",synthetic=True,rows=tape))
    return result
