"""Bundle the trusted V19 playback engine and two prepared research tapes offline."""
import argparse
import json
from pathlib import Path
import re

from .data import bounded, decode

HERE = Path(__file__).parent


def render(tapes, out):
    payload = decode(bounded(tapes, 5_000_000))
    if set(payload) != {"summer", "october"}:
        raise ValueError("Both historical periods required")
    inputs = json.dumps(payload, separators=(",", ":"), allow_nan=False).replace("<", "\\u003c")
    js = re.sub(r"^export ", "", (HERE/"playback.mjs").read_text(), flags=re.MULTILINE)
    template = (HERE/"player.html").read_text()
    with out.open("x", encoding="utf-8") as file:
        file.write(template.replace("/*ENGINE*/", js).replace("/*INPUT*/null", inputs))


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("data", type=Path)
    cli.add_argument("out", type=Path)
    args = cli.parse_args()
    render(args.data, args.out)
