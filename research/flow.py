"""V14–16. Causal features and conservative, non-custodial PumpSwap replay."""
from collections import Counter
from dataclasses import dataclass
import heapq
import math
from statistics import median

SOL = 1_000_000_000  # lamports per simulated SOL
BET = SOL // 100
AT = 90  # seconds from archived migration
LAST = 540  # bounds decision + timeout + retries + stress latency
NAMES = ("short", "middle", "from_peak", "log_real", "log_accounts", "net_flow",
         "turnover", "top_buyer", "reversal", "cluster", "fresh_buyers", "creator_sales",
         "prior_known", "repeat_creator", "thin_share", "even_lots")
EXITS = ("clock120", "clock360", "lock")


@dataclass(frozen=True)
class Costs:
    delay: int
    slip: int
    fee: int


COSTS = {"standard": Costs(2, 30, 15000), "stress": Costs(8, 150, 75000)}


def snapshot(data, i):
    return tuple(int(data[k][i]) for k in ("x", "real", "virtual", "bps"))


def price(data, i):
    x, real, virtual, _ = snapshot(data, i)
    return (real + virtual) / x if x > 0 else 0.


def before(ages, second):
    return int(ages.searchsorted(second, side="left"))


def describe(data, prior, at=AT):
    """Only ticks strictly before the signal contribute. Never interpret IDs as identities."""
    step = at // 3
    age = data["age"]
    n = before(age, at)
    if n < 20 or age[n-1] < at - 8:
        return None, "thin_history"
    a, b = before(age, at-2*step)-1, before(age, at-step)-1
    if a < 0 or a >= b or b >= n-1 or age[a] < at-2*step-min(15,step) or age[b] < at-step-min(15,step):
        return None, "gaps"
    depth = int(data["real"][n-1])
    if depth < 10 * SOL or int(data["bps"][n-1]) > 200:
        return None, "depth"
    px = [price(data, i) for i in (a, b, n-1)]
    if min(px) <= 0:
        return None, "price"
    high = max((data["real"][:n] + data["virtual"][:n]) / data["x"][:n])
    if not math.isfinite(high) or high <= 0:
        return None, "invalid_peak"
    buys, sells, slots, sizes = Counter(), Counter(), Counter(), Counter()
    seen, lately = set(), set()
    insider, quiet, net30, sales30 = 0, 0, 0, 0
    ticks = zip(*(data[k][:n] for k in ("age", "slot", "user", "buy", "amount", "insider")))
    for t, slot, user, buy, amount, creator in ticks:
        value = int(amount)
        if value <= 0:
            continue
        if t < at-step:
            seen.add(user)
        elif buy:
            lately.add(user)
        if value < SOL//10000:
            quiet += 1
        if buy:
            buys[user] += value
            slots[slot] += value
            sizes[value] += 1
        else:
            sells[user] += value
            if creator:
                insider += value
        if t >= at-step:
            net30 += value if buy else -value
            sales30 += int(not buy)
    volume = sum(buys.values())
    turnover = volume + sum(sells.values())
    if not volume or not sales30 or len(buys) < 4:
        return None, "one_sided"
    features = (math.log(px[2]/px[1]), math.log(px[1]/px[0]), math.log(px[2]/high),
                math.log(depth/SOL), math.log1p(len(buys)), net30/depth, turnover/depth,
                max(buys.values())/volume,
                sum(min(v, sells[u]) for u, v in buys.items())/volume,
                max(slots.values())/volume, len(lately-seen)/max(1, len(lately)),
                insider/turnover, int(prior is not None), math.log1p(prior or 0),
                quiet/n, max(sizes.values())/sum(sizes.values()))
    return dict(zip(NAMES, features, strict=True)), "eligible"


def flags(f):
    tests = dict(dominant=f["top_buyer"] >= .30, churn=f["reversal"] >= .60,
                 burst=f["cluster"] >= .35, creator_exit=f["creator_sales"] >= .03,
                 factory=f["repeat_creator"] >= math.log1p(5),
                 micro=f["thin_share"] >= .50, repeated_size=f["even_lots"] >= .40)
    return [k for k, v in tests.items() if v]


def screen(f):
    risks = flags(f)
    return "creator_exit" not in risks and "dominant" not in risks and len(risks) < 2


def acquire(state, costs):
    """Constant product, floor quantities. Bps floor avoids inferring free boosted buys."""
    x, real, virtual, bps = state
    if x <= 0 or real < 10*SOL or real + virtual <= 0 or not 0 <= bps <= 200:
        return 0
    spend = (BET - costs.fee) * 10000 // (10000 + max(125, bps))
    return (x * spend // (real + virtual + spend)) * (10000-costs.slip) // 10000


def sell(units, state, costs):
    x, real, virtual, bps = state
    if min(units, x, real, real + virtual) <= 0 or not 0 <= bps <= 200:
        return None
    gross = (real + virtual) * units // (x+units)
    if gross > real or not gross:
        return None
    net = gross * (10000-max(125, bps)) // 10000
    return max(0, net * (10000-costs.slip) // 10000 - costs.fee)


@dataclass(frozen=True)
class Outcome:
    # Age at which reservation ends, proceeds arrive or a position remains open.
    end: int
    amount: int | None
    reason: str

    @property
    def filled(self):
        return self.reason != "unfilled"

    @property
    def pnl(self):
        return (self.amount or 0) - BET


def replay(data, method, costs, at=AT):
    if method not in (*EXITS, "clock30"):
        raise ValueError("Unknown exit rule")
    age = data["age"]
    i = before(age, at + costs.delay)
    if i == len(age) or age[i] > at + 15:
        return Outcome(at+15, BET, "unfilled")
    state = snapshot(data, i)
    units = acquire(state, costs)
    if units <= 0:
        return Outcome(int(age[i]), BET, "unfilled")
    deadline = at + (int(method[5:]) if method.startswith("clock") else 360)
    trigger, why = deadline, "timer"
    if method == "lock":
        peak = BET
        # First quote per later second. No fill on the observation that causes a sale.
        j = before(age, int(age[i])+1)
        while j < len(age) and age[j] < deadline:
            t = int(age[j])
            quote = snapshot(data, j)
            value = sell(units, quote, costs)
            if value is None or quote[1]*2 < state[1]:
                trigger, why = t, "depth"
                break
            peak = max(peak, value)
            if value * 100 <= BET * 80:
                trigger, why = t, "stop"
                break
            if peak * 100 >= 130 * BET and value * 100 <= peak * 84:
                trigger, why = t, "trail"
                break
            if t >= at+90 and value < BET and peak * 100 < BET * 110:
                trigger, why = t, "stalled"
                break
            j = before(age, t+1)
    j = before(age, trigger + costs.delay)
    if j < len(age) and age[j] <= trigger + 60:
        amount = sell(units, snapshot(data, j), costs)
        if amount is not None:
            return Outcome(int(age[j]), amount, why)
    return Outcome(trigger+60, None, "blocked")


def ledger(signals, at=AT):
    """Cash only. Open positions never free their slot. Loss stop is session-wide."""
    pending, rows = [], []
    cash, blocked, realized, last = SOL, 0, 0, -1
    paused, capacity, unfilled = 0, 0, 0
    curve = [SOL]

    def settle(now):
        nonlocal cash, realized
        while pending and pending[0][0] <= now:
            _, _, amount = heapq.heappop(pending)
            cash += amount
            realized += amount - BET
            curve.append(cash)

    for i, (start, result) in enumerate(signals):
        now = start + at
        if now < last or result.end <= at or result.end > LAST:
            raise ValueError("Invalid clock")
        last = now
        settle(now)
        if realized <= -6*BET:
            paused += 1
            continue
        if cash < BET or len(pending) + blocked >= 3:
            capacity += 1
            continue
        cash -= BET
        curve.append(cash)
        if result.amount is None:
            blocked += 1
        else:
            heapq.heappush(pending, (start + result.end, i, result.amount))
        if result.filled:
            rows.append(result)
        else:
            unfilled += 1
    settle(math.inf)
    pnl = [r.pnl for r in rows]
    if cash != SOL + sum(pnl) or realized - BET*blocked != sum(pnl) or min(curve) < 0:
        raise ArithmeticError("Inconsistent terminal ledger")
    return dict(requested=len(signals), filled=len(rows), wins=sum(v>0 for v in pnl),
                skipped_limit=capacity, skipped_pause=paused, unfilled=unfilled,
                blocked=blocked, realized=realized, cash=cash, conservative=cash-SOL,
                without_best=sum(pnl)-max(pnl) if pnl else None,
                median=median(pnl) if pnl else None, worst=min(pnl, default=None),
                exits=dict(Counter(r.reason for r in rows)))
