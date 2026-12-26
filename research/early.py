"""Audit whether the first two minutes of launches are observable."""
import argparse
from collections import Counter
import json
from pathlib import Path
import time

from .data import address, cohort, decode, positive, utc, write_json


def review(path):
    # Validate envelope, ordering, window sizes and primary quotes first.
    _, quality = cohort(path,int(time.time()))
    records = {}
    with path.open("rb") as file:
        for raw in file:
            batch = decode(raw)
            for item in batch["points"]:
                key = (address(item["mint"]),utc(item["admitted"]))
                records.setdefault(key,{})
            ticks = batch.get("early",[])
            if not isinstance(ticks,list) or len(ticks) > 256:
                raise ValueError("Invalid fast sample")
            for item in ticks:
                admitted = utc(item["admitted"])
                at = utc(item["received"])
                if not batch["start"] <= at < batch["end"] or at < admitted:
                    raise ValueError("Early sample outside its window")
                key = (address(item["mint"]),admitted)
                quotes = records.setdefault(key,{})
                if item.get("priceUsd") is None or item.get("pool") is None:
                    continue
                elapsed = at-admitted
                slot = next((name for low,high,name in [(0,30000,"initial"),(90000,120000,"decision"),
                                                         (690000,720000,"outcome")] if low <= elapsed <= high),None)
                if slot and (slot not in quotes or at > quotes[slot][0]):
                    quotes[slot] = (at,address(item["pool"]),positive(item["priceUsd"]))
    counts, rows = Counter(), []
    for (mint,start),quotes in sorted(records.items(),key=lambda x:x[0][1]):
        row = dict(mint=mint,admitted=start,decision=start+120000,change=None,label=None)
        if "initial" not in quotes or "decision" not in quotes:
            state = "insufficient_early_prices"
        elif quotes["initial"][1] != quotes["decision"][1]:
            state = "pool_changed_before_decision"
        else:
            row["change"] = quotes["decision"][2]/quotes["initial"][2]-1
            if "outcome" not in quotes:
                state = "unresolved"
            elif quotes["outcome"][1] != quotes["decision"][1]:
                state = "pool_changed_after_decision"
            else:
                state = "resolved"
                row["label"] = int(quotes["outcome"][2] >= 1.01*quotes["decision"][2])
        counts[state] += 1
        rows.append(dict(row,state=state))
    return dict(schema="qf-early-coverage/1",admissions=len(rows),outcomes=dict(counts),
                ingestion=dict(quality),rows=rows,execution=False)


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("history",type=Path)
    cli.add_argument("--out",type=Path,required=True)
    args = cli.parse_args()
    result = review(args.history)
    write_json(args.out,result)
    print(json.dumps({k:v for k,v in result.items() if k != "rows"},indent=2))
