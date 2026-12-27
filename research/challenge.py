"""Offline-only micro-account benchmark. Fit and final evaluation are separate commands."""
import argparse
from collections import Counter
import hashlib
import heapq
import itertools
import json
from pathlib import Path
import numpy as np
from .curve import SOL, COSTS, TERMS, LIMITS, NAMES, SOURCE, valid, part
from .data import bounded, decode

SEED=2101
RATE=100
TARGET=1000


def execute(paths, stake, horizon, cost):
    """Return time since creation, proceeds, state. Monetary quantities are lamports."""
    if type(stake) is not int or stake<=0:
        raise ValueError("Invalid stake")
    _,slip,fee=COSTS[cost]
    (at,entry),(when,exit_state)=paths[cost][0],paths[cost][1+TERMS.index(horizon)]
    if not entry or stake<=fee:
        return at,stake,"missed"
    v,x,_,y,b=entry
    net=(stake-fee)*10000//(10000+max(b,125))
    units=x*net//(v+net)
    if not 0<units<y:
        return at,stake,"missed"
    units=units*(10000-slip)//10000
    if not units:
        return at,stake,"missed"
    if not exit_state:
        return when,0,"blocked"
    v,x,r,_,b=exit_state
    gross=v*units//(x+units)
    if gross>r or not gross:
        return when,0,"blocked"
    received=gross*(10000-max(b,125))//10000
    return when,max(0,received*(10000-slip)//10000-fee),"closed"


def account(rows, take, horizon, cost, rate=RATE, compound=True, detail=False):
    if rate not in (50,100,150):
        raise ValueError("Invalid conversion scenario")
    cash=initial=10*SOL//rate
    high=cash
    drawdown=blocked=closed=missed=wins=skips=best=0
    pending=[]
    daily=Counter()
    log=[]
    last=-1

    def settle(through):
        nonlocal cash,high,drawdown,blocked,closed,missed,wins,best
        while pending and pending[0][0]<=through:
            at,i,start,stake,payout,state=heapq.heappop(pending)
            cash+=payout
            pnl=payout-stake
            daily[at//86400]+=pnl
            blocked+=int(state=="blocked")
            closed+=int(state=="closed")
            wins+=int(pnl>0)
            missed+=int(state=="missed")
            best=max(pnl,best)
            equity=cash+sum(p[3] for p in pending)
            high=max(high,equity)
            drawdown=max(drawdown,high-equity)
            if detail:
                log.append([start,at,i,stake,payout,state,equity])

    for i,((now,_,paths),flag) in enumerate(zip(rows,take,strict=True)):
        if now<last:
            raise ValueError("Clock rollback")
        last=now
        if not flag:
            continue
        settle(now)
        stake=(cash if compound else initial)//100
        if (len(pending)+blocked>=3 or daily[now//86400]*100<=-3*initial
                or not stake or cash<stake):
            skips+=1
            continue
        when,payout,state=execute(paths,stake,horizon,cost)
        if when<=30:
            raise ValueError("Noncausal fill")
        cash-=stake
        heapq.heappush(pending,(now+when-30,i,now,stake,payout,state))
    settle(10**12)
    if cash != initial+sum(daily.values()) or cash<0:
        raise ArithmeticError("Reconciliation failed")
    return dict(initial=initial,cash=cash,peak=high,drawdown=drawdown,blocked=blocked,
                closed=closed,wins=wins,missed=missed,skips=skips,best=best,
                trimmed=cash-best,hit=high>=initial*TARGET,log=log)


def upper(rows, cost=0, rate=RATE):
    """Foresight diagnostics. No use in fitting, ranking, or selecting the policy."""
    initial=10*SOL//rate
    stake=initial//100
    fixed=loose=initial
    wins=best=0
    for _,_,paths in rows:
        payouts=[execute(paths,stake,h,cost)[1] for h in TERMS]
        gain=max(0,max(payouts)-stake)
        fixed+=gain
        wins+=int(gain>0)
        best=max(best,gain)
        entry=paths[cost][0][1]
        if not entry:
            continue
        possible=0
        for _,ex in paths[cost][1:]:
            if ex is None:
                continue
            # Price ratio upper bound ignores impact, fees, slip and capacity.
            num,den=entry[1]*ex[0],entry[0]*ex[1]
            possible=max(possible, (loose//100)*(num-den)//den)
        loose+=possible
    return dict(initial=initial,fixed=fixed,compounded=loose,winners=wins,best=best)


def train(rows,kind,horizon):
    from sklearn.linear_model import Ridge
    from sklearn.preprocessing import StandardScaler
    from sklearn.ensemble import ExtraTreesClassifier, ExtraTreesRegressor
    stake=10*SOL//RATE//100
    x,y=[],[]
    for _,features,paths in rows:
        _,cash,state=execute(paths,stake,horizon,1)
        if state=="missed":
            continue
        x.append(features)
        delta=cash-stake
        y.append(min(1.,delta/stake)-.25*(delta*5<=-stake))
    if len(x)<100 or min(y)>=0 or max(y)<=0:
        raise ValueError("Insufficient training labels")
    scaler=StandardScaler().fit(x)
    z=np.clip(scaler.transform(x),-4,4)
    model=dict(kind=kind,mean=scaler.mean_.tolist(),scale=scaler.scale_.tolist(),
               n=len(y),horizon=horizon)
    if kind=="ridge":
        reg=Ridge(50,solver="cholesky").fit(z,y)
        model.update(weights=reg.coef_.tolist(),bias=float(reg.intercept_))
        fitted=reg.predict(z)
    else:
        classifier=kind=="profit"
        if kind not in ("profit","return"):
            raise ValueError("Unknown estimator")
        cls=ExtraTreesClassifier if classifier else ExtraTreesRegressor
        reg=cls(n_estimators=64,max_depth=5,min_samples_leaf=40,random_state=SEED,n_jobs=1)
        reg.fit(z,np.array(y)>0 if classifier else y)
        fitted=reg.predict_proba(z)[:,1] if classifier else reg.predict(z)
        trees=[]
        for est in reg.estimators_:
            tree=est.tree_
            trees.append([tree.children_left.tolist(),tree.children_right.tolist(),
                          tree.feature.tolist(),tree.threshold.tolist(),
                          tree.value[:,0,int(classifier)].tolist()])
        model["trees"]=trees
    np.testing.assert_allclose(scores(model,x),fitted,rtol=0,atol=1e-10)
    return model,fitted


def scores(model,x):
    z=np.clip((np.asarray(x)-model["mean"])/model["scale"],-4,4)
    if model["kind"]=="ridge":
        return z@np.asarray(model["weights"])+model["bias"]
    z=z.astype(np.float32)
    rows=np.arange(len(z))
    out=np.zeros(len(z))
    for raw in model["trees"]:
        left,right,feature,cut,val=map(np.asarray,raw)
        at=np.zeros(len(z),dtype=int)
        for _ in range(5):
            work=rows[left[at]!=-1]
            node=at[work]
            at[work]=np.where(z[work,feature[node]]<=cut[node],left[node],right[node])
        if np.any(left[at]!=-1):
            raise ValueError("Unexpected tree depth")
        out+=val[at]
    return out/len(model["trees"])


def qualify(books):
    return all(b["closed"]>=12 and not b["blocked"] and b["trimmed"]>b["initial"] for b in books)


def select(first,second):
    experiments=[]
    for kind,h in itertools.product(("ridge","return","profit"),TERMS):
        model,y=train(first,kind,h)
        pred=scores(model,[r[1] for r in second])
        for q in (.97,.995):
            threshold=float(np.quantile(y,q))
            books=[account(second,pred>=threshold,h,cost) for cost in (0,1)]
            quality=min(2*(b["trimmed"]-b["initial"])-b["drawdown"] for b in books)
            experiments.append(dict(kind=kind,horizon=h,quantile=q,books=books,
                                    qualified=qualify(books),quality2=quality))
    choice=max(experiments,key=lambda r:(r["qualified"],r["quality2"]))
    model,y=train(first+second,choice["kind"],choice["horizon"])
    model.update(threshold=float(np.quantile(y,choice["quantile"])),quantile=choice["quantile"])
    return dict(schema="qf-10/1",execution=False,experiments=experiments,model=model,
                qualified=choice["qualified"],selection=experiments.index(choice),limits=LIMITS,
                features=NAMES,revision=SOURCE["revision"])


def evaluate(lock,rows,limits=LIMITS):
    model=lock["model"]
    if any(part(t,limits)!=len(limits)-2 for t,_,_ in rows):
        raise ValueError("Unexpected evaluation time")
    signal=scores(model,[r[1] for r in rows])>=model["threshold"]
    simulations={}
    for rate in (50,100,150):
        pair=[]
        for c in (0,1):
            b=account(rows,signal,model["horizon"],c,rate,detail=True)
            fixed=account(rows,signal,model["horizon"],c,rate,compound=False)
            limit=upper(rows,c,rate)
            if b["peak"]>limit["compounded"] or fixed["peak"]>limit["fixed"]:
                raise ArithmeticError("Invalid research bound")
            pair.append(dict(candidate=b,fixed=fixed,oracle=limit))
        simulations[str(rate)]=pair
    momentum=[account(rows,[r[1][3]>0 for r in rows],120,c,detail=True) for c in (0,1)]
    return dict(schema="qf-10-test/1",execution=False,count=len(rows),signals=int(signal.sum()),
                policy="candidate" if lock["qualified"] else "cash",results=simulations,
                baseline=momentum,heldout=limits[-2:],target=TARGET)


def dataset(src,limits=LIMITS):
    d=decode(bounded(src,100_000_000))
    if (d["schema"]!="qf-curve/1" or d["revision"]!=SOURCE["revision"]
            or d["limits"]!=list(limits) or d["features"]!=list(NAMES)):
        raise ValueError("Wrong packet")
    last=0
    partitions=[[] for _ in limits[1:]]
    for row in d["rows"]:
        t,x,paths=row
        if type(t) is not int or part(t,limits) is None or t<last or len(x)!=len(NAMES) or len(paths)!=2:
            raise ValueError("Invalid observation")
        if not all(type(v) in (float,int) and abs(v)<1e10 for v in x):
            raise ValueError("Invalid feature")
        last=t
        for k,options in enumerate(paths):
            if len(options)!=4:
                raise ValueError("Missing quote")
            for j,(at,s) in enumerate(options):
                delay=30+COSTS[k][0]+(0,*TERMS)[j]
                if type(at) is not int or not delay<=at<=delay+(45 if j else 10):
                    raise ValueError("Invalid window")
                if s is not None and not (all(type(v) is int for v in s) and valid(s)):
                    raise ValueError("Invalid reserves")
        partitions[part(t,limits)].append(row)
    if list(map(len,partitions))!=d["counts"] or not all(partitions):
        raise ValueError("Empty or inconsistent split")
    return partitions


def main():
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument("mode",choices=("fit","test"))
    cli.add_argument("data",type=Path)
    cli.add_argument("out",type=Path)
    cli.add_argument("--lock",type=Path)
    args=cli.parse_args()
    if args.out.exists():
        cli.error("Use a new file")
    first,second,third=dataset(args.data)
    if args.mode=="fit":
        result=select(first,second)
        result["input_sha256"]=hashlib.sha256(args.data.read_bytes()).hexdigest()
    else:
        if not args.lock:
            cli.error("Supply --lock from fit")
        raw=bounded(args.lock,5_000_000)
        lock=decode(raw)
        if lock["input_sha256"]!=hashlib.sha256(args.data.read_bytes()).hexdigest():
            raise ValueError("Different historical input")
        result=evaluate(lock,third)
        result["lock_sha256"]=hashlib.sha256(raw).hexdigest()
    with args.out.open("x") as f:
        json.dump(result,f,allow_nan=False,separators=(",",":"),sort_keys=True)
    print(args.mode, list(map(len,(first,second,third))),args.out)


if __name__=="__main__":
    main()
