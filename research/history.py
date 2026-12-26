"""Resumable authenticated GET export of completed recorder windows."""
import argparse
import base64
import getpass
import os
from pathlib import Path
import re
import urllib.request

from .data import STEP, NoRedirect, decode, utc


def validate_page(raw, after, cursor):
    if len(raw) > 4_000_000 or (raw and not raw.endswith(b"\n")):
        raise ValueError("Invalid history page")
    records = raw.splitlines()
    if len(records) > 60:
        raise ValueError("Invalid page length")
    end = after
    for line in records:
        obj = decode(line)
        if (obj["schema"] != "qf-cohort/1" or utc(obj["end"]) <= end
                or utc(obj["start"]) + STEP*1000 != obj["end"]):
            raise ValueError("Wrong schema or non-increasing history")
        end = obj["end"]
    if str(end) != cursor:
        raise ValueError("Cursor mismatch")
    return end


def sync(host, directory):
    if not re.fullmatch(r"[a-z0-9][a-z0-9-]{0,62}\.[a-z0-9][a-z0-9-]{0,62}\.workers\.dev", host):
        raise ValueError("Use the exact hostname of your own Worker")
    password = getpass.getpass("Private recorder password for " + host + ": ")
    if not re.fullmatch(r"[!-~]{20,128}", password):
        raise ValueError("Invalid password format")
    auth = "Basic " + base64.b64encode(("qf:" + password).encode()).decode()
    opener = urllib.request.build_opener(NoRedirect)
    directory.mkdir(exist_ok=True, parents=True, mode=0o700)
    path = directory / (host + ".ndjson")
    after = 0
    if path.exists():
        if path.is_symlink() or not path.is_file():
            raise ValueError("Expected a regular private archive")
        with path.open("rb") as file:
            for line in file:
                end = str(decode(line)["end"])
                after = validate_page(line, after, end)
    with path.open("ab", opener=lambda p, flags: os.open(p, flags, 0o600)) as file:
        for _ in range(72):
            req = urllib.request.Request(f"https://{host}/history?after={after}")
            req.add_unredirected_header("Authorization", auth)
            with opener.open(req, timeout=20) as res:
                raw = res.read(4_000_001)
                cursor = res.headers.get("X-Next-Cursor")
            after = validate_page(raw, after, cursor)
            if not raw:
                break
            file.write(raw)
            file.flush()
            os.fsync(file.fileno())
    print(path, "last complete window", after)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("host")
    parser.add_argument("--out", type=Path, default=Path(".quantforge/history"))
    args = parser.parse_args()
    sync(args.host, args.out)
