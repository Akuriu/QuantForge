"""Anonymous research tapes from the pinned Slinky21 September curve captures."""
from collections import Counter
import argparse
from datetime import datetime, timezone
import hashlib
import json
import math
from pathlib import Path
import numpy as np

M = 1_000_000   # microseconds per second
SOL = 10**9
TERMS = (30, 120, 300)
COSTS = ((2,30,15000), (8,150,75000))  # seconds, adverse basis points, fixed lamports per side
NAMES = ("log_depth", "p10", "p20", "p30", "drawdown", "activity", "freshness",
         "flow", "buy_share", "unique", "dominance", "turnover", "reversals",
         "late_buys", "dev_sale", "fee", "acceleration")
LIMITS = tuple(int(datetime(2026, 9, d, h, tzinfo=timezone.utc).timestamp())
               for d,h in ((12,16),(14,16),(16,16),(18,14)))
SOURCE = json.loads(Path(__file__).with_name("september.json").read_text())


def part(t,limits=LIMITS):
    for k,(a,b) in enumerate(zip(limits,limits[1:])):
        if a+31 <= t and t+360 < b:
            return k
    return None


def state(r):
    return [int(r[k]) for k in ("vsol","vtok","rsol","rtok","bps")]


def valid(s):
    v,x,r,y,b=s
    return 0<r<v and 0<y<x and 0<=b<=300 and v-r==30*SOL and x-y==279_900_000_000_000


def features(a):
    """a only contains events known strictly before 30 seconds."""
    if len(a)<12 or a["us"][-1]<25*M:
        return None
    ids=[int(np.searchsorted(a["us"],sec*M))-1 for sec in (10,20,30)]
    if not (0<=ids[0]<ids[1]<ids[2]) or any(not valid(state(a[i])) for i in ids):
        return None
    if a["rsol"][-1]<5*SOL or a["rsol"][-1]>75*SOL:
        return None
    buys,sells=Counter(),Counter()
    late=dev=net=0
    for u,b,v,t,issuer in zip(*(a[k] for k in ("user","buy","amount","us","issuer"))):
        if v<=0:
            continue
        v=int(v)
        if b:
            buys[u]+=v
        else:
            sells[u]+=v
            if issuer:
                dev+=v
        if t>=20*M:
            late+=int(b)
            net+=v if b else -v
    if len(buys)<6 or len(sells)<2 or not late:
        return None
    total=sum(buys.values())
    vol=total+sum(sells.values())
    if np.min(a["vtok"])<=0:
        return None
    px=a["vsol"]/a["vtok"]
    p,q,r=map(float,px[ids])
    d=int(a["rsol"][-1])
    return [math.log(d/SOL),math.log(p/(30*SOL/1073000000000000)), math.log(q/p),
            math.log(r/q),math.log(r/float(px.max())),math.log1p(len(a)),30-a["us"][-1]/M,
            net/d,total/vol,math.log1p(len(buys)),max(buys.values())/total,vol/d,
            sum(min(v,sells[u]) for u,v in buys.items())/total,late/len(a),dev/vol,
            int(a["bps"][-1]),(len(a)-ids[1]-1)/(1+ids[1]-ids[0])]


def quote(a, target, wait):
    i=int(np.searchsorted(a["us"],target*M))
    if i>=len(a) or a["us"][i]>(target+wait)*M:
        return [target+wait,None]
    s=state(a[i])
    return [(int(a["us"][i])+M-1)//M,s if valid(s) else None]


def record(t,a):
    cut=int(np.searchsorted(a["us"],30*M))
    x=features(a[:cut])
    if x is None:
        return None
    paths=[]
    for delay,_,_ in COSTS:
        paths.append([quote(a,30+delay,10)]+[quote(a,30+h+delay,45) for h in TERMS])
    return [t+30,x,paths]


def sources(root,source=SOURCE):
    for path,sha in source["files"].items():
        f=root/Path(path).name
        with f.open("rb") as stream:
            if hashlib.file_digest(stream,"sha256").hexdigest()!=sha:
                raise ValueError(f"Unverified input {f.name}")
        yield f


def create_map(files,limits=LIMITS):
    import pyarrow.parquet as pq
    import pyarrow as pa
    starts={}
    raw=0
    cols="ingested_at mint virtual_sol_reserves virtual_token_reserves real_token_reserves is_mayhem_mode".split()
    for f in files:
        if f.name.startswith("create"):
            tb=pq.read_table(f,columns=cols)
            raw+=len(tb)
            for u,m,v,x,y,mode in zip(tb[0].cast(pa.int64()).to_pylist(),*(c.to_pylist() for c in tb.columns[1:])):
                if not m or not u or mode is not False or (v,x,y)!=(30*SOL,1073000000000000,793100000000000):
                    continue
                t=(u+M-1)//M
                if part(t+30,limits) is not None:
                    starts[m]=min(t,starts.get(m,t))
    return raw,starts


def chunks(files,starts):
    import pyarrow as pa
    import pyarrow.compute as pc
    import pyarrow.parquet as pq
    index=pa.array(list(starts))
    origins=np.array(list(starts.values()),dtype=np.int64)
    cols="ingested_at mint slot tx_index trade_user creator is_buy sol_amount virtual_sol_reserves virtual_token_reserves real_sol_reserves real_token_reserves fee_basis_points creator_fee_basis_points".split()
    raw=0
    for f in files:
        if not f.name.startswith("trade"):
            continue
        for b in pq.ParquetFile(f).iter_batches(batch_size=65536,columns=cols):
            raw+=len(b)
            loc=pc.index_in(b.column(1),value_set=index)
            keep=pc.is_valid(loc)
            ids=pc.filter(loc,keep).to_numpy()
            b=b.filter(keep)
            elapsed=b.column(0).to_numpy().astype('int64')-origins[ids]*M
            mask=(elapsed>=-M)&(elapsed<=383*M)
            if not mask.any():
                continue
            b=b.filter(mask)
            if any(b.column(i).null_count for i in (0,2,4,7,8,9,10,11)):
                raise ValueError("Missing state")
            def arr(j):
                return b.column(j).to_numpy(zero_copy_only=False)
            yield pa.table(dict(idx=ids[mask],us=elapsed[mask],slot=arr(2),tx=pc.fill_null(b.column(3),2147483647),user=b.column(4),
                 issuer=pc.fill_null(pc.equal(b.column(4),b.column(5)),False),
                 buy=pc.fill_null(b.column(6),False),amount=arr(7),vsol=arr(8),vtok=arr(9),
                 rsol=arr(10),rtok=arr(11),bps=pc.add(pc.fill_null(b.column(12),0),pc.fill_null(b.column(13),0))))
    print("Source trade rows",raw,flush=True)


def prepare(root,source=SOURCE,limits=LIMITS):
    import pyarrow as pa
    import pyarrow.compute as pc
    files=list(sources(root,source))
    n,starts=create_map(files,limits)
    print("Create records and eligible clock/curve",n,len(starts),flush=True)
    tb=pa.concat_tables(list(chunks(files,starts))).combine_chunks()
    users=pc.dictionary_encode(tb["user"].combine_chunks())
    tb=tb.set_column(tb.schema.get_field_index("user"),"user",users.indices)
    del users
    data={name:tb[name].to_numpy(zero_copy_only=False) for name in tb.column_names}
    order=np.lexsort((data["tx"],data["slot"],data["us"],data["idx"]))
    ids=data["idx"][order]
    print("Curve events within windows",len(ids),flush=True)
    bounds=np.searchsorted(ids,np.arange(len(starts)+1))
    records=[]
    for i,t in enumerate(starts.values()):
        rows=order[bounds[i]:bounds[i+1]]
        if len(rows)<12:
            continue
        a=np.rec.fromarrays([v[rows] for v in data.values()], names=list(data))
        result=record(t,a)
        if result is not None:
            records.append(result)
    records.sort(key=lambda r:r[0])
    counts=[sum(part(t,limits)==i for t,_,_ in records) for i in range(len(limits)-1)]
    print("Prepared",counts,flush=True)
    return dict(schema="qf-curve/1",revision=source["revision"],limits=limits,features=NAMES,
                create_rows=n,launches=len(starts),ticks=len(ids),counts=counts,rows=records)


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source",type=Path)
    parser.add_argument("out",type=Path)
    args=parser.parse_args()
    if args.out.exists():
        parser.error("Use a new output file")
    packet=prepare(args.source)
    with args.out.open("x") as f:
        json.dump(packet,f,allow_nan=False,separators=(",",":"))
