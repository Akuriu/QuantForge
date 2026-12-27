"""Read a frozen watch model and rank a saved NDJSON capture. No trade signals."""
import argparse
import json
from pathlib import Path

from .data import address, bounded, decode, utc
from .watch import DELAY, watch

KEYS = {"mint", "detected_us", "received_us", "bucket_start_us", "bucket_seconds",
        "buys", "sells", "open_sol", "high_sol", "close_sol", "graduated_by_decision"}


def rank(model, capture):
    seen = set()
    rows = []
    skipped = {"graduated": 0, "inactive": 0, "untimely": 0}
    for line in bounded(capture, 8_000_000).splitlines():
        if len(line) > 2048 or len(seen) >= 10000:
            raise ValueError("Capture exceeds the local review limit")
        item = decode(line)
        if not isinstance(item, dict) or set(item) != KEYS:
            raise ValueError("Expected the first-minute snapshot fields")
        mint = address(item["mint"])
        if mint in seen:
            raise ValueError("Repeated launch")
        seen.add(mint)
        t = utc(item["detected_us"])
        if (utc(item["bucket_start_us"]) != t or item["bucket_seconds"] != 60
                or type(item["graduated_by_decision"]) is not bool):
            raise ValueError("Require one aligned first minute and a known migration state")
        if item["graduated_by_decision"]:
            skipped["graduated"] += 1
            continue
        if not item["buys"] and not item["sells"]:
            if any(type(item[k]) is not int for k in ("buys", "sells")):
                raise ValueError("Missing counts")
            skipped["inactive"] += 1
            continue
        data = watch(model, t, item["received_us"], item["buys"], item["sells"],
                     item["open_sol"], item["high_sol"], item["close_sol"])
        if "score" not in data:
            skipped[data["reason"]] += 1
            continue
        rows.append(dict(mint=mint, decision_us=t + DELAY, **data))
    return dict(purpose="migration_watch_only", orders=False, seen=len(seen), skipped=skipped,
                alerts=sum(r["watch"] for r in rows),
                rows=sorted(rows, key=lambda r: (-r["score"], r["mint"])))


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--model", type=Path, required=True)
    cli.add_argument("--capture", type=Path, required=True)
    args = cli.parse_args()
    try:
        print(json.dumps(rank(decode(bounded(args.model)), args.capture), allow_nan=False, indent=2))
    except (ValueError, KeyError, TypeError, OSError, OverflowError) as error:
        cli.error(str(error))
