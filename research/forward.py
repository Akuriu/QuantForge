"""Offline strategy selection. The final eight hours cannot affect the frozen rules."""
import argparse
from collections import Counter
import hashlib
import json
import math
import os
from pathlib import Path

from .data import bounded, decode, write_json
from .flow import AT, BET, COSTS, EXITS, LAST, NAMES, describe, flags, ledger, replay, screen
from .tape import RELEASE, START

BLOCK = 8*3600
RULES = ("blind", "momentum", "screened", "pullback", "pressure", "rank", "selective")
POLICY = "qf-forward/1"


def window(t):
    if not START <= t < START + 3*BLOCK:
        raise ValueError("Invalid migration time")
    block, offset = divmod(t-START, BLOCK)
    return "purged" if offset+LAST >= BLOCK else ("fit", "selection", "test")[block]


def load(root, phases, at=AT):
    import numpy as np
    import pyarrow.parquet as pq

    meta = decode(bounded(root/"index.json"))
    with (root/"ticks.parquet").open("rb") as f:
        if meta["source"] != RELEASE or hashlib.file_digest(f, "sha256").hexdigest() != meta["digest"]:
            raise ValueError("Unexpected event tape")
    table = pq.read_table(root/"ticks.parquet")
    ids = table["pool"].to_numpy()
    order = np.argsort(ids, kind="stable")
    sorted_ids = ids[order]
    arrays = {k: table[k].to_numpy() for k in table.column_names}
    counts, reasons = Counter(), Counter()
    groups = {k: [] for k in phases}
    for i, item in enumerate(meta["pools"]):
        start = item["start"]
        phase = window(start)
        if phase not in groups:
            continue
        left, right = np.searchsorted(sorted_ids, (i, i+1))
        data = {k: a[order[left:right]] for k, a in arrays.items()}
        if (np.diff(data["age"])<0).any():
            raise ValueError("Reversed block time")
        f, status = describe(data, item["prior"], at)
        counts[phase, status] += 1
        if not f:
            continue
        reasons.update(flags(f))
        outcomes = {(k, method): replay(data, method, cost, at)
                    for k, cost in COSTS.items() for method in methods(at)}
        groups[phase].append((start, f, outcomes))
    for rows in groups.values():
        rows.sort(key=lambda r:r[0])
    coverage = {p: {k:n for (label,k),n in counts.items() if label == p} for p in groups}
    return groups, dict(coverage=coverage, risk_flags=dict(reasons), tape=meta["digest"],
                        migrations=len(meta["pools"]), purged=sum(window(p["start"])=="purged"
                                                                for p in meta["pools"]))


def fit(rows):
    import numpy as np
    from sklearn.linear_model import Ridge
    from sklearn.preprocessing import StandardScaler

    examples = [(f, out["stress","clock120"]) for _,f,out in rows
                if out["stress","clock120"].filled]
    if len(examples) < 60:
        raise ValueError("Not enough training fills")
    x = [[f[k] for k in NAMES] for f, _ in examples]
    # Penalize downside. Cap gains for fitting only. Unresolved exits cost the stake.
    target = [min(1., o.pnl / BET) - .25 * int(o.pnl <= -BET//5) for _, o in examples]
    scaler = StandardScaler()
    scaled = np.clip(scaler.fit_transform(x), -3, 3)
    reg = Ridge(alpha=50, solver="cholesky").fit(scaled, target)
    return dict(names=list(NAMES), mean=scaler.mean_.tolist(), scale=scaler.scale_.tolist(),
                weights=reg.coef_.tolist(), bias=float(reg.intercept_),
                cutoff=float(np.quantile(reg.predict(scaled), .75)), train_n=len(target))


def rules(model, f):
    if model["names"] != list(NAMES):
        raise ValueError("Feature mismatch")
    z = []
    for key, mu, sigma in zip(NAMES, model["mean"], model["scale"], strict=True):
        if not all(map(math.isfinite, (f[key], mu, sigma))) or sigma <= 0:
            raise ValueError("Invalid feature")
        z.append(max(-3., min(3., (f[key]-mu)/sigma)))
    v = model["bias"] + math.fsum(a*b for a,b in zip(z, model["weights"], strict=True))
    if not math.isfinite(v) or not math.isfinite(model["cutoff"]):
        raise ValueError("Invalid score")
    ok = screen(f)
    return dict(blind=True, momentum=f["short"]>0, screened=ok,
                pullback=ok and -.5 <= f["from_peak"] <= -.06 and f["short"]>0,
                pressure=ok and f["net_flow"]>0 and f["fresh_buyers"]>=.4 and f["short"]<.4,
                rank=v>=model["cutoff"], selective=ok and v>=model["cutoff"])


def methods(at):
    return EXITS if at == AT else ("clock30", "clock120")


def compare(model, rows, at=AT):
    groups = {rule: [] for rule in RULES}
    for start, f, outcomes in rows:
        for rule, selected in rules(model, f).items():
            if selected:
                groups[rule].append((start, outcomes))
    return {rule+"/"+exit_rule: {cost: ledger([(t, o[cost, exit_rule]) for t,o in group], at)
                                 for cost in COSTS}
            for rule,group in groups.items() for exit_rule in methods(at)}


def passes(result):
    return all(r["filled"] >= 15 and not r["blocked"] and r["conservative"]>0
               and r["without_best"]>0 for r in result.values())


def choose(comparison):
    # Controls never qualify. Select once on validation, retaining even a losing challenger.
    def key(name):
        stats = comparison[name]
        worst = min(r["without_best"] for r in stats.values())
        return (passes(stats), worst, name)
    candidates = [s for s, scenarios in comparison.items()
                  if s.split("/")[0] not in ("blind", "momentum")
                  and min(r["filled"] for r in scenarios.values()) >= 15]
    return max(candidates, key=key) if candidates else None


def freeze(root, at=AT):
    groups, record = load(root, ("fit", "selection"), at)
    model = fit(groups["fit"])
    comparison = compare(model, groups["selection"], at)
    choice = choose(comparison)
    if at != AT:
        record["decision_second"] = at
    return dict(protocol=POLICY, **record, model=model, selection=comparison, selected=choice,
                passed=bool(choice and passes(comparison[choice])), execution=False)


def evaluate(root, frozen, at=AT):
    data = bounded(frozen)
    spec = decode(data)
    if spec.get("decision_second", AT) != at or spec["protocol"] != POLICY or spec["selected"] != choose(spec["selection"]):
        raise ValueError("Incompatible selection")
    groups, record = load(root, ("test",), at)
    if record["tape"] != spec["tape"]:
        raise ValueError("Mismatched dataset")
    choice = spec["selected"]
    passed = bool(choice and passes(spec["selection"][choice]))
    if spec["passed"] != passed:
        raise ValueError("Inconsistent gate")
    diagnostics = compare(spec["model"], groups["test"], at)
    abstain = {k: ledger([]) for k in COSTS}
    result = diagnostics[choice] if passed else abstain
    return dict(protocol=POLICY, **record, frozen_sha256=hashlib.sha256(data).hexdigest(),
                selected=choice, passed=passed, execution=False, policy=result,
                control=abstain, diagnostics=diagnostics,
                replicated=bool(passed and passes(result)))


if __name__ == "__main__":
    for key in ("OMP_NUM_THREADS","OPENBLAS_NUM_THREADS","MKL_NUM_THREADS"):
        os.environ.setdefault(key, "1")
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--tape", type=Path, required=True)
    cli.add_argument("--out", type=Path, required=True)
    cli.add_argument("--evaluate", type=Path, help="Previously frozen selection JSON")
    args = cli.parse_args()
    research = evaluate(args.tape, args.evaluate) if args.evaluate else freeze(args.tape)
    write_json(args.out, research)
    print(json.dumps({k:v for k,v in research.items() if k not in ("selection", "diagnostics", "model")},indent=2))
