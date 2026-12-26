"""Bounded ingestion of closed five-minute price observations."""
import collections
import dataclasses
import hashlib
import email.utils
import json
import math
from pathlib import Path
import re
import time
import urllib.request

STEP = 300
LOOKBACK = 12
HORIZON = 6
NAMES = ("log_5m", "log_15m", "log_30m", "log_60m",
         "rms_60m", "log_volume", "volume_surprise")
ADDRESS = re.compile(r"[1-9A-HJ-NP-Za-km-z]{32,44}")
ROOT = Path(__file__).resolve().parents[1]


def address(value):
    if not isinstance(value, str) or not ADDRESS.fullmatch(value):
        raise ValueError("Invalid address")
    return value


def positive(value, zero=False):
    if isinstance(value, bool) or not isinstance(value, (str, float, int)):
        raise ValueError("Invalid number")
    number = float(value)
    if not math.isfinite(number) or not (0 <= number <= 1e30) or (not zero and number < 1e-30):
        raise ValueError("Out-of-range observation")
    return number


def utc(value):
    if type(value) is not int or value < 0 or value > 9_007_199_254_740_991:
        raise ValueError("Invalid time")
    return value


def write_json(path, obj):
    text = json.dumps(obj, sort_keys=True, allow_nan=False, indent=2)
    with path.open("x", encoding="utf-8") as file:
        file.write(text + "\n")


def decode(raw):
    def no_constant(name):
        raise ValueError("Non-finite number")
    def unique(pairs):
        obj = dict(pairs)
        if len(obj) != len(pairs):
            raise ValueError("Duplicate JSON field")
        return obj
    return json.loads(raw, parse_constant=no_constant, object_pairs_hook=unique)


def bounded(path, limit=1_500_000):
    with path.open("rb") as file:
        raw = file.read(limit + 1)
    if not raw or len(raw) > limit:
        raise ValueError("Empty or oversized input")
    return raw


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args):
        return None


def download(directory, discovery=(), resume=None):
    """Fetch the V6 panel or a frozen discovery sample from a fixed public endpoint."""
    panel = (ROOT / "apps/dashboard/terminal.js").read_text().split("sample?.ids || [", 1)[1].split("];", 1)[0]
    pools = [address(item) for item in re.findall("'([^']+)'", panel)]
    previous = None
    if resume:
        if discovery:
            raise ValueError("Choose discovery or resume")
        previous = decode(bounded(resume/"manifest.json"))
        if previous["schema"] != "qf-panel/1" or utc(previous.get("retry_after", 0)) > time.time():
            raise ValueError("Check snapshot format and provider cooldown")
        pools = [address(p) for p in previous["pools"]]
    if discovery:
        if len(discovery) > 2:
            raise ValueError("At most two discovery pages")
        pools = []
        for path in discovery:
            entries = decode(bounded(path))["data"]
            if not isinstance(entries,list) or len(entries) > 20:
                raise ValueError("Invalid discovery page")
            for item in entries:
                addr = address(item["attributes"]["address"])
                if item["id"] != "solana_" + addr:
                    raise ValueError("Expected a Solana pool")
                if addr not in pools:
                    pools.append(addr)
    if not 1 <= len(pools) <= 40 or len(set(pools)) != len(pools):
        raise ValueError("Invalid research panel")
    directory.mkdir(parents=True, exist_ok=False)
    opener = urllib.request.build_opener(NoRedirect)
    manifest = {"schema": "qf-panel/1", "started": int(time.time()), "pools": pools, "results": {}}
    write_json(directory / "population.json", {"pools":pools, "started":manifest["started"]})
    attempted = False
    for pool in pools:
        old = previous["results"].get(pool,{}) if previous else {}
        if "digest" in old:
            data = bounded(resume/(pool+".json"))
            if hashlib.sha256(data).hexdigest() != old["digest"]:
                raise ValueError("Previous input changed")
            with (directory/(pool+".json")).open("xb") as file:
                file.write(data)
            manifest["results"][pool] = old
            continue
        if attempted:
            time.sleep(10)
        attempted = True
        url = ("https://api.geckoterminal.com/api/v2/networks/solana/pools/" + pool +
               "/ohlcv/minute?aggregate=5&limit=1000&currency=usd")
        try:
            with opener.open(url, timeout=20) as response:
                raw = response.read(1_500_001)
            if len(raw) > 1_500_000:
                raise ValueError("Response too large")
            parsed = decode(raw)
            address(parsed["meta"]["base"]["address"])
            if not isinstance(parsed["data"]["attributes"]["ohlcv_list"], list):
                raise ValueError("Missing candles")
            with (directory / (pool + ".json")).open("xb") as file:
                file.write(raw)
            manifest["results"][pool] = {"received": int(time.time()), "digest": hashlib.sha256(raw).hexdigest()}
        except (OSError, ValueError, KeyError, TypeError) as error:
            manifest["results"][pool] = {"error": type(error).__name__, "status": getattr(error, "code", None)}
            if getattr(error, "code", None) == 429:
                retry = error.headers.get("Retry-After", "")
                until = int(time.time()) + 120
                try:
                    deadline = int(time.time()) + int(retry) if retry.isdigit() else int(email.utils.parsedate_to_datetime(retry).timestamp())
                    until = max(until, deadline)
                except (ValueError,TypeError,OverflowError):
                    pass
                manifest["retry_after"] = until
                break
    write_json(directory / "manifest.json", manifest)
    return manifest


@dataclasses.dataclass(frozen=True)
class Bar:
    end: int
    close: float
    volume: float


def panel(directory, cutoff):
    series, counts = {}, collections.Counter()
    manifest = directory / "manifest.json"
    provenance = decode(bounded(manifest)) if manifest.exists() else None
    paths = sorted(p for p in directory.glob("*.json") if p.name not in ("manifest.json", "population.json"))
    if not 1 <= len(paths) <= 40:
        raise ValueError("Expected 1 to 40 pool files")
    if provenance:
        if provenance["schema"] != "qf-panel/1":
            raise ValueError("Unknown panel")
        planned = set(provenance["pools"])
        available = {p.stem for p in paths}
        if not available <= planned:
            raise ValueError("Unexpected pool")
        counts["unavailable_pools"] = len(planned - available)
    for path in paths:
        raw = bounded(path)
        until = min(cutoff, int(path.stat().st_mtime))
        if provenance:
            rec = provenance["results"][path.stem]
            if rec["digest"] != hashlib.sha256(raw).hexdigest():
                raise ValueError("Snapshot changed")
            until = min(cutoff, utc(rec["received"]))
        data = decode(raw)
        rows = data["data"]["attributes"]["ohlcv_list"]
        if not isinstance(rows, list) or len(rows) > 1000:
            raise ValueError("Unexpected candle count")
        key = (address(data["meta"]["base"]["address"]), address(path.stem))
        values = series[key] = []
        seen = set()
        for row in rows:
            if not isinstance(row, list) or len(row) != 6:
                raise ValueError("Invalid OHLCV shape")
            t = utc(row[0])
            if t % STEP or t in seen:
                raise ValueError("Duplicate or misaligned candle")
            seen.add(t)
            counts["received"] += 1
            if t + STEP > until:
                counts["unfinished"] += 1
                continue
            o, h, low, c = map(positive, row[1:5])
            if not low <= min(o, c) <= max(o, c) <= h:
                raise ValueError("Invalid OHLC")
            values.append(Bar(t + STEP, c, positive(row[5], zero=True)))
        values.sort(key=lambda bar: bar.end)
    return series, counts


def cohort(path, cutoff):
    """Use only the last received point in a closed, indexed UTC window."""
    series, counts = collections.defaultdict(list), collections.Counter()
    last = -1
    if path.stat().st_size > 128 * 1024**2:
        raise ValueError("Split the archive into smaller studies")
    with path.open("rb") as file:
        while raw := file.readline(512_001):
            if len(raw) > 512_000:
                raise ValueError("Oversized history record")
            window = decode(raw)
            end, start = utc(window["end"]), utc(window["start"])
            if (window["schema"] != "qf-cohort/1" or end - start != STEP * 1000
                    or start % (STEP * 1000) or end <= last or end > cutoff * 1000):
                raise ValueError("Invalid, duplicated or unfinished window")
            if last >= 0:
                counts["missing_windows"] += (start - last) // (STEP * 1000)
            last = end
            counts["dropped_events"] += utc(window["droppedEvents"])
            counts["failed_rounds"] += utc(window["failedRounds"])
            if not isinstance(window["points"], list) or len(window["points"]) > 64:
                raise ValueError("Invalid cohort size")
            seen = set()
            for item in window["points"]:
                mint = address(item["mint"])
                if mint in seen:
                    raise ValueError("Duplicate mint")
                seen.add(mint)
                counts["received"] += 1
                admitted = utc(item["admitted"])
                t = item["received"]
                if t is None or any(item.get(k) is None for k in ("priceUsd", "pool", "volume5m")):
                    counts["missing"] += 1
                    continue
                if not max(start, admitted) <= utc(t) < end:
                    raise ValueError("Invalid receipt")
                if end - t > 90_000:
                    counts["stale"] += 1
                    continue
                # Separate admissions and pool switches. Receipt proxies are not exchange closes.
                key = (mint, address(item["pool"]), admitted)
                series[key].append(Bar(end // 1000, positive(item["priceUsd"]),
                                       positive(item["volume5m"], zero=True)))
    return dict(series), counts


def features(history):
    if len(history) != LOOKBACK + 1 or any(b.end - a.end != STEP for a, b in zip(history, history[1:])):
        return None
    close = history[-1].close
    change = [math.log(close / history[-i-1].close) for i in (1, 3, 6, 12)]
    rms = math.sqrt(sum(math.log(b.close / a.close)**2 for a, b in zip(history, history[1:])) / LOOKBACK)
    volume = math.log1p(history[-1].volume)
    return (*change, rms, volume, volume - math.log1p(sum(b.volume for b in history[:-1]) / LOOKBACK))


@dataclasses.dataclass(frozen=True)
class Example:
    t: int
    key: tuple
    x: tuple
    y: int | None
    future: tuple


def examples(series):
    rows, counts = [], collections.Counter()
    for key, bars in series.items():
        counts["warmup"] += min(len(bars), LOOKBACK)
        for i in range(LOOKBACK, len(bars)):
            x = features(bars[i-LOOKBACK:i+1])
            if x is None:
                counts["history_gap"] += 1
                continue
            now = bars[i]
            window = bars[i+1:i+HORIZON+1]
            future = []
            for j, bar in enumerate(window, 1):
                if bar.end != now.end + STEP * j:
                    break
                future.append(bar.close)
            y = int(future[-1] >= 1.01 * now.close) if len(future) == HORIZON else None
            counts["unresolved" if y is None else "labeled"] += 1
            rows.append(Example(now.end, key, x, y, tuple(future)))
    return sorted(rows, key=lambda row: (row.t, row.key)), counts
