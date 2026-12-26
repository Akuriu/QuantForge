"""Fixed protocol for exploratory five-minute studies."""
import hashlib
import json
import math
import os
import random

from .data import STEP, HORIZON, NAMES, Bar

for var in ("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS"):
    os.environ.setdefault(var, "1")

PROTOCOL = "qf-up-1pct-30m/1"
SOURCES = ("synthetic", "gecko-ohlcv", "recorder-receipts")


def synthetic():
    # An artificial, persistent return process with known learnable structure.
    # It is for integration checks, never a proxy for an investable universe.
    rng = random.Random(57419)
    series = {}
    for i in range(4):
        price, trend = 5000000, 0
        bars = []
        for j in range(800):
            trend = .93 * trend + rng.gauss(0, .0013)
            price = max(10000, round(price * math.exp(trend + rng.gauss(0, .004))))
            bars.append(Bar((j+1)*STEP, price / 1e6, round(500 + 20000 * abs(trend) + 60*rng.random())))
        series[("DEMO_" + str(i), "FICTIONAL")] = bars
    return series


def digest(series):
    hasher = hashlib.sha256()
    for key in sorted(series):
        for bar in series[key]:
            hasher.update(json.dumps([key,bar.end,bar.close,bar.volume],
                                     separators=(",", ":"), allow_nan=False).encode() + b"\n")
    return hasher.hexdigest()


def split(rows):
    times = sorted({r.t for r in rows})
    if len(times) < 120:
        raise ValueError("Insufficient distinct decision times (minimum 120)")
    cuts = [times[len(times)*q//100] for q in (50, 65, 80)] + [times[-1]+STEP]
    for index, (start, stop) in enumerate(zip(cuts, cuts[1:])):
        train = [r for r in rows if r.t + HORIZON*STEP < start and r.y is not None]
        pending = [r for r in rows if start <= r.t < stop]
        # Include every eligible forecast in the log. Discard crossing labels from metrics.
        if len(train) < 100 or min(sum(r.y==c for r in train) for c in (0,1)) < 5:
            raise ValueError("Insufficient training examples or positive/negative outcomes")
        yield index, start, stop, train, pending


def score(model, values):
    if (model.get("schema") != "qf-linear/1" or model.get("protocol") != PROTOCOL
            or model.get("features") != list(NAMES) or model.get("source") not in SOURCES):
        raise ValueError("Incompatible model")
    z = float(model["intercept"])
    for value, mean, scale, weight in zip(values, model["mean"], model["scale"], model["coef"], strict=True):
        if scale <= 0 or not all(math.isfinite(a) for a in (value, mean, scale, weight)):
            raise ValueError("Invalid feature or coefficient")
        z += weight * ((value - mean) / scale)
    if not math.isfinite(z) or len(values) != len(NAMES):
        raise ValueError("Invalid prediction")
    return 1/(1+math.exp(-max(-60,min(60,z))))


def fit(train, source):
    import sklearn
    from sklearn.linear_model import LogisticRegression
    from sklearn.ensemble import HistGradientBoostingClassifier
    from sklearn.preprocessing import StandardScaler
    if source not in SOURCES:
        raise ValueError("Unsupported training source")
    x, y = [r.x for r in train], [r.y for r in train]
    scaler = StandardScaler().fit(x)
    linear = LogisticRegression(C=.1, max_iter=500, random_state=17).fit(scaler.transform(x), y)
    if max(linear.n_iter_) >= 500:
        raise ValueError("Logistic fit did not converge")
    tree = HistGradientBoostingClassifier(max_iter=60,max_leaf_nodes=7,min_samples_leaf=30,
        learning_rate=.05, l2_regularization=1, early_stopping=False, random_state=17).fit(x,y)
    model = dict(schema="qf-linear/1", protocol=PROTOCOL, source=source,
        features=list(NAMES), mean=scaler.mean_.tolist(), scale=scaler.scale_.tolist(),
        coef=linear.coef_[0].tolist(), intercept=float(linear.intercept_[0]),
        sklearn=sklearn.__version__, trained_through=max(r.t for r in train)+STEP*HORIZON,
        train_rows=len(train), prior=sum(y)/len(y))
    return model, tree, scaler, linear


def metrics(items):
    n = len(items)
    if not n:
        return None
    tp = sum(p >= .5 and y == 1 for y, p in items)
    fp = sum(p >= .5 and y == 0 for y, p in items)
    positives = sum(y for y, p in items)
    bins = []
    for i in range(5):
        bucket = [(y,p) for y,p in items if min(4,int(p*5)) == i]
        if bucket:
            bins.append(dict(lower=i/5, n=len(bucket),
                observed=sum(y for y,p in bucket)/len(bucket),
                forecast=sum(p for y,p in bucket)/len(bucket)))
    return dict(n=n, positives=positives, alerts=tp+fp,
        precision=tp/(tp+fp) if tp+fp else None, recall=tp/positives if positives else None,
        brier=math.fsum((y-p)**2 for y,p in items)/n,
        log_loss=-math.fsum(math.log(max(1e-15,p if y else 1-p)) for y,p in items)/n,
        calibration=bins)


def study(rows, source):
    folds, journal = [], []
    for index,start,stop,train,test in split(rows):
        model,tree,scaler,linear = fit(train,source)
        xx = [r.x for r in test]
        linear_probs = linear.predict_proba(scaler.transform(xx))[:,1]
        tree_probs = tree.predict_proba(xx)[:,1]
        pairs = {key:[] for key in ("prior","logistic","boosting")}
        per_pool = {}
        for r,p,g in zip(test,linear_probs,tree_probs,strict=True):
            prob = score(model,r.x)
            if abs(prob-p) > 1e-10:
                raise ValueError("Portable model mismatch")
            observed = r.y is not None and r.t + STEP*HORIZON < stop
            values = dict(prior=model["prior"],logistic=prob,boosting=float(g))
            journal.append(dict(fold=index,time=r.t,key=r.key,probabilities=values,
                                label=r.y if observed else None))
            if observed:
                for k,v in values.items():
                    pairs[k].append((r.y,v))
                per_pool.setdefault(r.key[0] if source=="synthetic" else r.key[1],[]).append((r.y,prob))
        if len(pairs["prior"]) < 20:
            raise ValueError("Too few resolved evaluation outcomes")
        folds.append(dict(name="holdout" if index == 2 else "walk-"+str(index+1),
                start=start, stop=stop, train_end=model["trained_through"],train=len(train),
                counts=len(test), censored=len(test)-len(pairs["prior"]),
                models={k:metrics(v) for k,v in pairs.items()},
                linear_by_pool={k:metrics(v) for k,v in per_pool.items()}))
    return model, folds, journal
