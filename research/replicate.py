"""Fresh dates only. Enforce the locked model bytes used in the original comparison."""
import argparse
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
from .curve import prepare, SOURCE
from .challenge import dataset, evaluate, bounded, decode
from .ceiling import ceiling
from .data import write_json

DATES=tuple(int(datetime(2026,9,d,h,tzinfo=timezone.utc).timestamp())
            for d,h in ((18,16),(24,14)))
SOURCE2=json.loads(Path(__file__).with_name("confirmation.json").read_text())
HASHES={"frozen":"5292f03456485e5dda6dd51d3a85ce87258bbc918730631c9c673dba1e8a520d",
        "volume":"c04601c89f72d744cd7a8b610a43f0c99b6f8348a1937c6e4b8614f16926c17a",
        "upside":"a85887827687066c96c46ec5fcdd7b84e31508b393bb58799f8c0d1ae6026c26"}


def replicate(data,models,out):
    if SOURCE2["revision"]!=SOURCE["revision"] or set(SOURCE2["files"]) & set(SOURCE["files"]):
        raise ValueError("Non-independent file set")
    locks={}
    for name,digest in HASHES.items():
        raw=bounded(models/(name+".json"),5_000_000)
        if hashlib.sha256(raw).hexdigest()!=digest:
            raise ValueError("Frozen weights changed")
        locks[name]=decode(raw)
    rows=dataset(data,DATES)[0]
    out.mkdir()
    for title,lock in locks.items():
        report=evaluate(lock,rows,DATES)
        report["lock_sha256"]=HASHES[title]
        write_json(out/(title+".json"),report)
    write_json(out/"ceiling.json",{str(r):[ceiling(rows,c,r) for c in (0,1)] for r in (50,100,150)})


if __name__=="__main__":
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument("data",type=Path)
    cli.add_argument("models",type=Path)
    cli.add_argument("out",type=Path)
    cli.add_argument("--source",type=Path)
    args=cli.parse_args()
    if args.source:
        packet=prepare(args.source,SOURCE2,DATES)
        with args.data.open("x") as f:
            json.dump(packet,f,allow_nan=False,separators=(",",":"))
    replicate(args.data,args.models,args.out)
