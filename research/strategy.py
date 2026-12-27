"""One paper decision per observed PumpSwap migration. No transport or wallet."""
from collections import Counter
from dataclasses import dataclass
import heapq
import math
from statistics import median

from .data import address, utc

SECOND = 1_000_000  # All timestamps are UTC microseconds.
DAY = 86400 * SECOND
SIGNAL = 180 * SECOND
HORIZON = 600 * SECOND
WAIT = 90 * SECOND
LATENCY = 2 * SECOND
STAKE = 1000  # cents, total debit including entry costs
CAPITAL = 100_000
FEATURES = ("price_move", "depth_move", "log_depth", "turnover", "log_trades",
            "buy_fraction", "trade_growth", "volume_growth", "age_seconds", "gap_seconds")
PROTOCOL = "qf-pumpswap-3m/1"


@dataclass(frozen=True)
class Quote:
    at: int
    pair: str
    price: int  # trillionths of a USD
    depth: int  # reported pool liquidity in USD cents, not executable depth
    volume: int  # trailing five-minute USD cents
    buys: int
    sells: int

    def __post_init__(self):
        utc(self.at)
        address(self.pair)
        for n in (self.price, self.depth, self.volume, self.buys, self.sells):
            if type(n) is not int or not 0 <= n <= 10**25:
                raise ValueError("Invalid snapshot field")
        if not self.price:
            raise ValueError("Invalid price")


@dataclass(frozen=True)
class Signal:
    at: int
    pair: str
    x: tuple
    momentum: bool


def observe(at, quotes):
    """Use a prefix only. The first genuine pair binds this migration."""
    utc(at)
    seen = [q for q in quotes if at - SIGNAL <= q.at <= at]
    if len(seen) < 2:
        return None, "short_history"
    if any(b.at <= a.at for a, b in zip(seen, seen[1:])):
        raise ValueError("Ambiguous observation order")
    if len({q.pair for q in seen}) != 1:
        return None, "pair_change"
    a, b = seen[-2:]
    if at - b.at > WAIT or not 30 * SECOND <= b.at - a.at <= WAIT:
        return None, "stale"
    if b.depth < 500_000 or a.depth == 0:
        return None, "thin"
    if not min(b.volume, b.buys, b.sells):
        return None, "inactive"
    if (a.price, a.depth, a.volume, a.buys, a.sells) == (
            b.price, b.depth, b.volume, b.buys, b.sells):
        return None, "unchanged"
    n = b.buys + b.sells
    x = (math.log(b.price / a.price), math.log(b.depth / a.depth),
         math.log(b.depth / 100), math.log1p(b.volume / b.depth),
         math.log1p(n), b.buys / n, math.log((1 + n) / (1 + a.buys + a.sells)),
         math.log((100 + b.volume) / (100 + a.volume)),
         (at - b.at) / SECOND, (b.at - a.at) / SECOND)
    return Signal(at, b.pair, x, b.price > a.price), "eligible"


@dataclass(frozen=True)
class Trade:
    entry: Quote | None
    exit: Quote | None
    reason: str
    release: int  # expiry of reservation, exit time or end of unresolved window


def replay(signal, quotes, guarded=True):
    """Walk forward. A quote can either trigger or fill a sale, never both."""
    start = signal.at
    deadline = start + HORIZON
    entry = None
    trigger = None
    peak = 0
    reason = "timer"
    last = start
    for q in quotes:
        if q.at <= start:
            continue
        if q.at <= last:
            raise ValueError("Unordered follow-up quotes")
        last = q.at
        if entry is None:
            if q.at > start + WAIT:
                break
            if q.at < start + LATENCY:
                continue
            if q.pair != signal.pair or q.depth < 500_000 or not min(q.buys, q.sells, q.volume):
                return Trade(None, None, "entry_rejected", q.at)
            entry, peak = q, q.price
            continue
        # The scheduled timer is known before the quote arrives.
        if trigger is None and q.at >= deadline:
            trigger = deadline
        if trigger is not None:
            if q.at > trigger + WAIT:
                break
            if q.at < trigger + LATENCY:
                continue
            if q.pair != signal.pair or q.depth < 100_000 or not min(q.sells, q.volume):
                return Trade(entry, None, "blocked_" + reason, q.at)
            return Trade(entry, q, reason, q.at)
        if q.pair != signal.pair:
            return Trade(entry, None, "pool_changed", q.at)
        if guarded:
            peak = max(peak, q.price)
            if 2 * q.depth <= entry.depth:
                trigger, reason = q.at, "liquidity"
            elif 100 * q.price <= 85 * entry.price:
                trigger, reason = q.at, "stop"
            elif 100 * peak >= 120 * entry.price and 100 * q.price <= 88 * peak:
                trigger, reason = q.at, "trailing"
    if entry is None:
        return Trade(None, None, "entry_timeout", start + WAIT)
    return Trade(entry, None, "missing_" + reason, (trigger or deadline) + WAIT)


def proceeds(path, bps):
    """All-in per-side friction. Fixed debit. Floor net proceeds once, in cents."""
    if type(bps) is not int or not 0 <= bps < 10_000:
        raise ValueError("Invalid cost")
    if not path.entry or not path.exit:
        return None
    return (STAKE * path.exit.price * (10_000 - bps)
            // (path.entry.price * (10_000 + bps)))


def target(path):
    if path.entry is None:
        raise ValueError("An unfilled reservation has no training label")
    amount = proceeds(path, 50)
    # This is a conservative research target. Missing exits remain OPEN in the ledger.
    return min(.50, (amount or 0) / STAKE - 1), int(amount is None or amount <= STAKE * 8 // 10)


def score(model, signal):
    if (model.get("protocol") != PROTOCOL or model.get("features") != list(FEATURES)
            or signal.at <= utc(model["trained_through"]) or len(signal.x) != len(FEATURES)):
        raise ValueError("Incompatible model or historical overlap")
    z = []
    for value, mean, scale in zip(signal.x, model["mean"], model["scale"], strict=True):
        if not all(math.isfinite(v) for v in (value, mean, scale)) or scale <= 0:
            raise ValueError("Invalid model scale or feature")
        z.append(max(-4., min(4., (value - mean) / scale)))

    def predict(head):
        y = model[head]["bias"] + math.fsum(
            a * b for a, b in zip(z, model[head]["coef"], strict=True))
        if not math.isfinite(y):
            raise ValueError("Non-finite model score")
        return y

    edge = max(-1., min(.50, predict("edge")))
    loss = 1 / (1 + math.exp(-max(-60, min(60, predict("loss")))))
    return dict(edge=edge, loss=loss, rank=edge - .25 * loss)


def decide(model, at, quotes):
    """Frozen research policy. Only a strictly later, qualified paper signal may pass."""
    if at <= utc(model["validated_through"]):
        raise ValueError("Decision overlaps validation")
    signal, reason = observe(at, quotes)
    if signal is None:
        return {"paper": False, "reason": reason}
    prediction = score(model, signal)
    if model["validation_passed"] is not True:
        reason = "validation_failed"
    elif prediction["rank"] < model["cutoff"]:
        reason = "low_rank"
    elif prediction["edge"] <= 0:
        reason = "nonpositive_edge"
    elif prediction["loss"] > model["prior_loss"]:
        reason = "downside"
    else:
        reason = "paper_candidate"
    return dict(prediction, paper=reason == "paper_candidate", reason=reason)


def portfolio(events, bps):
    """Reserve at decision time. Returns a cash ledger, never a mark-to-market NAV."""
    cash, pending, moves, counts = CAPITAL, [], [], Counter()
    realized, daily = 0, Counter()
    previous = -1
    opened = 0
    days = set()

    def settle(now):
        nonlocal cash, realized
        while pending and pending[0][0] <= now:
            when, _, amount = heapq.heappop(pending)
            cash += amount
            if amount != STAKE:
                realized += amount - STAKE
                daily[when // DAY] += amount - STAKE

    for idx, (time, path) in enumerate(events):
        if time < previous or path.release <= time:
            raise ValueError("Invalid event chronology")
        previous = time
        settle(time)
        counts["requested"] += 1
        if daily[time // DAY] <= -3 * STAKE:
            counts["daily_pause"] += 1
            continue
        if cash < STAKE or opened + len(pending) >= 3:
            counts["capacity"] += 1
            continue
        cash -= STAKE
        if path.entry is None:
            heapq.heappush(pending, (path.release, idx, STAKE))
            counts["unfilled"] += 1
            continue
        days.add(time // DAY)
        amount = proceeds(path, bps)
        if amount is None:
            opened += 1
            moves.append(-STAKE)
        else:
            heapq.heappush(pending, (path.release, idx, amount))
            moves.append(amount - STAKE)
    settle(math.inf)
    if cash != CAPITAL + realized - opened * STAKE:
        raise ArithmeticError("Unreconciled cash balance")
    return dict(requested=counts["requested"], unfilled=counts["unfilled"],
                capacity_skips=counts["capacity"], paused=counts["daily_pause"],
                filled=len(moves), days=len(days), open=opened, cash_cents=cash,
                realized_cents=realized, zero_recovery_cents=sum(moves),
                without_best_cents=sum(moves) - max(moves) if moves else None,
                wins=sum(v > 0 for v in moves), bad=sum(v <= -STAKE // 5 for v in moves),
                median_cents=median(moves) if moves else None)
