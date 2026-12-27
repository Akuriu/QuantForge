import unittest
from dataclasses import replace

from research.strategy import (FEATURES, HORIZON, PROTOCOL, SECOND, WAIT,
                               Quote, decide, observe, portfolio,
                               proceeds, replay, score, target)
from research.pumpswap import VALID, TEST, Case, assess, fit, qualify, split


def q(t, price=100, depth=800000, pool="A", sells=3):
    return Quote(t * SECOND, pool * 44, price, depth, 154230, 9, sells)


T = 180 * SECOND
PAST = [q(54, 90), q(116, 95), q(178)]
SIG = observe(T, PAST)[0]


class StrategyTests(unittest.TestCase):
    def test_prefix_and_current_pair(self):
        self.assertEqual(observe(T, PAST + [q(181, 1000000, pool="B")])[0], SIG)
        self.assertEqual(observe(T, [q(55), q(117, pool="B")])[1], "pair_change")
        self.assertEqual(observe(T, [q(20), q(82)])[1], "stale")
        self.assertEqual(observe(T, [q(55), q(117)])[1], "unchanged")
        self.assertEqual(observe(T, PAST[:-1] + [q(178, depth=1)])[1], "thin")
        self.assertEqual(observe(T, PAST[:-1] + [q(178, sells=0)])[1], "inactive")
        with self.assertRaises(ValueError):
            observe(T, [q(55), q(55)])
        with self.assertRaises(ValueError):
            q(12, price=-3)

    def test_latency_entry_and_timer(self):
        path = replay(SIG, PAST + [q(181, 61), q(210), q(780, 500), q(842)])
        self.assertEqual((path.entry.at, path.exit.at), (210 * SECOND, 842 * SECOND))
        self.assertEqual(proceeds(path, 50), 990)
        self.assertEqual(proceeds(path, 200), 960)
        self.assertEqual(replay(SIG, [q(271)]).reason, "entry_timeout")
        self.assertEqual(replay(SIG, [q(200, pool="B"), q(240)]).reason, "entry_rejected")
        with self.assertRaises(ValueError):
            proceeds(path, -1)

    def test_stops_execute_on_later_sample(self):
        quotes = [q(203), q(270, 85), q(334, 57), q(790, 350)]
        guarded = replay(SIG, quotes)
        self.assertEqual((guarded.reason, guarded.exit.price), ("stop", 57))
        self.assertEqual(replay(SIG, quotes, False).exit.price, 350)
        self.assertEqual(target(guarded)[1], 1)
        self.assertEqual(target(replay(SIG, quotes, False)), (.5, 0))

    def test_trailing_and_liquidity(self):
        trailing = replay(SIG, [q(210), q(275, 125), q(340, 110), q(405, 111)])
        self.assertEqual((trailing.reason, trailing.exit.price), ("trailing", 111))
        depth = replay(SIG, [q(210), q(275, depth=380000), q(340, depth=2500)])
        self.assertEqual((depth.reason, depth.exit, target(depth)), ("blocked_liquidity", None, (-1, 1)))

    def test_unknown_exit_never_realized(self):
        for quotes in ([q(202)], [q(202), q(266, pool="B")], [q(202), q(871)]):
            path = replay(SIG, quotes)
            self.assertIsNone(proceeds(path, 50))
            stats = portfolio([(T, path)], 50)
            self.assertEqual((stats["open"], stats["cash_cents"], stats["realized_cents"]), (1, 99000, 0))

    def test_reservations_release_only_when_known(self):
        timeout = replay(SIG, [])
        success = replay(SIG, [q(200), q(790, 150)])
        stats = portfolio([(T, timeout)] * 3 + [(T+1, success), (T+WAIT, success)], 0)
        self.assertEqual((stats["unfilled"], stats["filled"], stats["capacity_skips"]), (3, 1, 1))
        self.assertEqual(stats["cash_cents"], 100500)
        self.assertEqual(stats["without_best_cents"], 0)

    def test_pause_follows_settlement(self):
        loss = replay(SIG, [q(200), q(265, 50), q(330, 1)])
        events = [(T, loss)] * 3 + [(331*SECOND, replace(loss, entry=q(370), exit=q(400), release=400*SECOND))]
        # Three losses of 990 each still leave ten cents per trade.
        self.assertEqual(portfolio(events, 0)["filled"], 4)
        self.assertEqual(portfolio(events, 9000)["paused"], 1)

    def test_embargo_and_validation(self):
        def case(t):
            return Case("id", [], replace(SIG, at=t), None, None)
        groups = split([case(VALID - HORIZON - WAIT), case(TEST-1), case(TEST)])
        self.assertEqual(len(groups["purged"]), 2)
        self.assertEqual(len(groups["holdout"]), 1)
        stats = dict(filled=30, days=3, open=0, zero_recovery_cents=20, without_best_cents=1)
        self.assertTrue(qualify(stats))
        for key, value in (("open", 1), ("days", 2), ("filled", 29), ("without_best_cents", -1)):
            self.assertFalse(qualify(dict(stats, **{key: value})))

    def test_model_rejects_overlap_and_failed_validation(self):
        model = dict(features=list(FEATURES), protocol=PROTOCOL, mean=[0]*10,
                     scale=[1]*10, edge=dict(coef=[0]*10, bias=.1),
                     loss=dict(coef=[0]*10, bias=-1), prior_loss=.4, cutoff=-.2,
                     trained_through=T-2, validated_through=T-1, validation_passed=False)
        self.assertEqual(decide(model, T, PAST)["reason"], "validation_failed")
        self.assertTrue(decide(dict(model, validation_passed=True), T, PAST)["paper"])
        with self.assertRaises(ValueError):
            score(dict(model, trained_through=T), SIG)
        with self.assertRaises(ValueError):
            decide(model, T-1, PAST)
        with self.assertRaises(ValueError):
            score(dict(model, scale=[float("nan")]*10), SIG)

    def test_fit_and_evaluate_offline(self):
        def make_case(i, start):
            t = start + i * 1200 * SECOND
            past = [replace(qt, at=qt.at+t-T) for qt in PAST]
            future = [replace(q(230), at=t+50*SECOND),
                      replace(q(795, 70 if i % 3 else 122), at=t+615*SECOND)]
            s = observe(t, past)[0]
            trade = replay(s, future)
            return Case(str(i), past + future, s, trade, trade)
        model = fit([make_case(i, T) for i in range(120)])
        result, journal = assess([make_case(i, VALID) for i in range(25)], model, "validation")
        self.assertEqual(len(journal), 25)
        self.assertEqual(result["metrics"]["adverse"], 16)
        self.assertEqual(result["portfolio"]["50"]["all_fixed"]["filled"], 24)
        self.assertEqual(result["portfolio"]["50"]["all_fixed"]["paused"], 1)
