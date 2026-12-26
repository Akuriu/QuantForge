"""QuantForge research CLI. All activity remains read-only or simulated."""
import argparse
import json
from pathlib import Path

from .data import download
from .model import SOURCES
from .run import load, forecast, train


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="action",required=True)
    fetch = commands.add_parser("fetch",help="Fetch a bounded GeckoTerminal snapshot")
    fetch.add_argument("--out",type=Path,required=True)
    fetch.add_argument("--discovery",type=Path,nargs="+",help="One or two existing Solana new-pools responses")
    fetch.add_argument("--resume",type=Path,help="Copy verified successes and request only missing pools")
    for action in ("coverage","train","shadow"):
        sub = commands.add_parser(action)
        sub.add_argument("--source",choices=SOURCES,required=True)
        sub.add_argument("--input",type=Path)
        if action != "coverage":
            sub.add_argument("--out",type=Path,required=True)
        if action == "shadow":
            sub.add_argument("--model",type=Path,required=True)
    args = parser.parse_args()
    try:
        if args.action == "fetch":
            data = download(args.out, args.discovery, args.resume)
            result = dict(planned=len(data["pools"]),fetched=sum("digest" in r for r in data["results"].values()))
        elif args.action == "coverage":
            result = load(args.source,args.input)[2]
        elif args.action == "shadow":
            result = forecast(args.source,args.input,args.model,args.out)
        else:
            report = train(args.source,args.input,args.out)
            result = dict(coverage=report["coverage"],holdout=report["folds"][-1]["models"],
                          limitations=report["limitations"])
        print(json.dumps(result, indent=2, allow_nan=False))
    except (OSError,ValueError,TypeError,KeyError,ImportError,OverflowError) as error:
        parser.error(str(error))


if __name__ == "__main__":
    main()
