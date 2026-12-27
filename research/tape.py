"""Rebuild the V14–V18 offline event tape from pinned PumpData Parquet tables."""
import argparse
from collections import Counter
import hashlib
import json
from pathlib import Path

from .data import address, write_json

RELEASE = "235e51a2b7541e9da45a6c4ea970b76a7d4040af"
BASE = "https://huggingface.co/datasets/pumpdatafun/pump-fun-trades-sample/resolve/" + RELEASE
FILES = json.loads(Path(__file__).with_name("october.json").read_text())
START = 1792022400
DURATION = 1020


def verify(root, name):
    file = root / name
    with file.open("rb") as stream:
        if hashlib.file_digest(stream, "sha256").hexdigest() != FILES[name]:
            raise ValueError(f"Unexpected data file {name}")
    return file


def keys(batch):
    import numpy as np
    slot, idx, seq = (batch.column(k).to_numpy().astype(np.int64) for k in ("slot", "idx", "seq"))
    if not ((idx >= 0) & (idx < 10000) & (seq >= 0) & (seq < 1000)).all():
        raise ValueError("Unexpected event key")
    return (slot * 10000 + idx) * 1000 + seq


def migrations(root):
    import pyarrow.parquet as pq
    events = pq.read_table(verify(root, next(f for f in FILES if f.startswith("events/"))))
    launches = pq.read_table(verify(root, next(f for f in FILES if f.startswith("launches/"))),
                             columns=["ts", "mint", "creator", "payer", "slot", "idx"])
    history = Counter()
    creators = {}
    # Strictly earlier slots only. A missing creator history stays unknown.
    last_slot = -1
    pending = []
    for r in sorted(launches.to_pylist(), key=lambda r: (r["slot"], r["idx"])):
        if r["slot"] != last_slot:
            history.update(pending)
            pending = []
            last_slot = r["slot"]
        who = r["creator"]
        if who:
            creators[r["mint"]] = (r["ts"], who, r["payer"], history[who])
            pending.append(who)
    pools = {}
    for e in sorted(events.to_pylist(), key=lambda r: (r["slot"], r["idx"])):
        if e["kind"] != "migrate":
            continue
        mint, pool = address(e["a"]), address(e["b"])
        if pool in pools:
            raise ValueError("Repeated pool")
        birth, creator, payer, prior = creators.get(mint, (None, None, None, None))
        if birth is not None and birth > e["ts"]:
            raise ValueError("Reversed birth")
        pools[pool] = dict(start=e["ts"], mint=mint, creator=creator, payer=payer, prior=prior)
    if len(set(p["mint"] for p in pools.values())) != len(pools):
        raise ValueError("Multiple migrations per mint")
    return pools


def compact(root):
    """Retain original WSOL migration pools only. Wallet IDs are local integers."""
    import numpy as np
    import pyarrow as pa
    import pyarrow.compute as pc
    import pyarrow.parquet as pq

    pools = migrations(root)
    info = list(pools.values())
    start = np.array([p["start"] for p in info], dtype=np.int64)
    index = pa.array(list(pools))
    chunks, total = [], 0
    cols = "ts slot idx seq pool migration_pool mint wallet side sol_lamports failed".split()
    for f in FILES:
        if not f.startswith("data/"):
            continue
        for b in pq.ParquetFile(verify(root, f)).iter_batches(batch_size=131072, columns=cols):
            total += len(b)
            loc = pc.index_in(b.column("pool"), value_set=index)
            keep = pc.and_(pc.is_valid(loc), pc.equal(b.column("migration_pool"), True))
            ids = pc.filter(loc, keep).to_numpy()
            b = b.filter(keep)
            age = b.column("ts").to_numpy() - start[ids]
            mask = (age >= 0) & (age <= DURATION)
            b = b.filter(mask)
            if not len(b):
                continue
            ids = ids[mask]
            if pc.any(b.column("failed")).as_py():
                raise ValueError("Failed trade in migration pool")
            mints = pc.take(pa.array([p["mint"] for p in info]), pa.array(ids))
            if not pc.all(pc.equal(mints, b.column("mint"))).as_py():
                raise ValueError("Mint mismatch")
            chunks.append(pa.table(dict(key=keys(b), pool_id=ids, age=age[mask],
                                        wallet=b.column("wallet"), side=b.column("side"),
                                        amount=b.column("sol_lamports"))))
        print("Read", f, flush=True)
    tape = pa.concat_tables(chunks).combine_chunks()
    target = tape["key"].to_numpy()
    if not (np.diff(target) > 0).all():
        order = np.argsort(target)
        tape = tape.take(order)
        target = target[order]
        if (np.diff(target) == 0).any():
            raise ValueError("Duplicate landed trade")
    matched = np.zeros(len(target), dtype=bool)
    fields = "r1_exact r2_exact r3_exact lp_fee_bps protocol_fee_bps creator_fee_bps cashback_bps".split()
    extra = {name: np.zeros(len(target), dtype=np.int64) for name in fields}
    detail = next(f for f in FILES if f.startswith("trade_detail/"))
    for b in pq.ParquetFile(verify(root, detail)).iter_batches(
            batch_size=131072, columns=["slot", "idx", "seq", *fields]):
        k = keys(b)
        where = np.minimum(np.searchsorted(target, k), len(target)-1)
        keep = target[where] == k
        if not keep.any():
            continue
        ids = where[keep]
        if matched[ids].any() or np.unique(ids).size != len(ids):
            raise ValueError("Duplicate reserve match")
        matched[ids] = True
        b = b.filter(keep)
        for name in fields:
            col = b.column(name)
            if col.null_count and name != "cashback_bps":
                raise ValueError(f"Missing field {name}")
            extra[name][ids] = pc.fill_null(col, 0).cast(pa.int64()).to_numpy()
    if not matched.all():
        raise ValueError("Missing reserve details")
    users = pc.dictionary_encode(tape["wallet"].combine_chunks())
    owners = pa.array([p["creator"] for p in info])
    payers = pa.array([p["payer"] for p in info])
    personal = pc.or_kleene(pc.equal(tape["wallet"], pc.take(owners, tape["pool_id"])),
                             pc.equal(tape["wallet"], pc.take(payers, tape["pool_id"])))
    fees = sum(extra[name] for name in fields[3:])
    if min(fees) < 0 or max(fees) >= 10000:
        raise ValueError("Invalid reported fee")
    clean = pa.table(dict(pool=tape["pool_id"], age=tape["age"], user=users.indices,
                          insider=pc.fill_null(personal, False), buy=pc.equal(tape["side"], "buy"),
                          amount=tape["amount"], slot=target // 10_000_000,
                          x=extra["r1_exact"], real=extra["r2_exact"],
                          virtual=extra["r3_exact"], bps=fees))
    meta = [dict(start=p["start"], prior=p["prior"]) for p in info]
    return clean, dict(source=RELEASE, scanned=total, matched=len(clean), pools=meta)


def build(root, dest):
    import pyarrow.parquet as pq
    if dest.exists():
        raise ValueError("Output must be new")
    tape, meta = compact(root)
    dest.mkdir(parents=True)
    pq.write_table(tape, dest / "ticks.parquet", compression="zstd")
    with (dest / "ticks.parquet").open("rb") as f:
        meta["digest"] = hashlib.file_digest(f, "sha256").hexdigest()
    write_json(dest / "index.json", meta)
    print(meta["scanned"], meta["matched"], len(meta["pools"]), meta["digest"])


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--input", type=Path, required=True)
    cli.add_argument("--out", type=Path, required=True)
    args = cli.parse_args()
    build(args.input, args.out)
