"""Secondary activity controls. Freeze from validation data before evaluating any of them."""
from pathlib import Path
import argparse
import hashlib
import json
import numpy as np
from .challenge import dataset, train, decode, bounded


def controls(lock):
    trials=lock["experiments"]
    active=[i for i,r in enumerate(trials) if min(b["closed"] for b in r["books"])>=12]
    trading=[i for i,r in enumerate(trials) if r["books"][0]["closed"]]
    if not active or not trading:
        raise ValueError("Insufficient active controls")
    return {"volume":max(active,key=lambda i:trials[i]["quality2"]),
            "upside":max(trading,key=lambda i:trials[i]["books"][0]["cash"])}


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("data",type=Path)
    parser.add_argument("lock",type=Path)
    parser.add_argument("out",type=Path)
    args=parser.parse_args()
    lock=decode(bounded(args.lock,5_000_000))
    if lock["input_sha256"]!=hashlib.sha256(args.data.read_bytes()).hexdigest():
        raise ValueError("Input changed")
    first,second,_=dataset(args.data)
    args.out.mkdir()
    for title,i in controls(lock).items():
        c=lock["experiments"][i]
        model,y=train(first+second,c["kind"],c["horizon"])
        model.update(threshold=float(np.quantile(y,c["quantile"])),quantile=c["quantile"])
        result=dict(lock,model=model,selection=i,qualified=False,exploratory=title)
        with (args.out/(title+".json")).open("x") as f:
            json.dump(result,f,allow_nan=False,separators=(",",":"),sort_keys=True)
        print(title,i,model["kind"],model["n"])


if __name__=="__main__":
    main()
