"""Chronological controls for enriched inputs and triggered exits."""
import unittest
from types import SimpleNamespace
from research import arena, flow, strategy


class ArenaTest(unittest.TestCase):
    def test_strict_wallet_history(self):
        history = arena.Cohorts()
        gain = flow.Outcome(130, flow.BET*2, "timer")
        loss = flow.Outcome(130, 0, "timer")
        for t in (1, 2, 3):
            history.observe(t, {1: 1}, gain)
            history.observe(t, {2: 1}, loss)
        self.assertEqual(history.observe(183, {1: 1}, loss)[0], 0)
        x = history.observe(184, {1: 1, 3: 1}, loss)
        self.assertEqual(x[0], .5)
        self.assertGreater(x[1], 0)
        self.assertLess(history.observe(184, {2: 1}, gain)[1], 0)
        with self.assertRaises(ValueError):
            history.observe(182, {1: 1}, gain)

    def test_unfilled_does_not_count(self):
        history = arena.Cohorts()
        for t in range(5):
            history.observe(t, {1: 2}, flow.Outcome(40, flow.BET, "unfilled"))
        self.assertEqual(history.observe(300, {1: 2}, flow.Outcome(100, 0, "timer"))[0], 0)

    def test_thresholds(self):
        self.assertEqual(arena.barrier(105, 100, 120, 9, 10), "trail")
        self.assertEqual(arena.barrier(85, 100, 100, 9, 10), "stop")
        self.assertEqual(arena.barrier(130, 100, 130, 9, 10), "profit")
        self.assertEqual(arena.barrier(120, 100, 120, 5, 10), "depth")
        self.assertIsNone(arena.barrier(105, 100, 119, 9, 10))

    def test_summer_cannot_fill_on_trigger(self):
        def quote(t, price):
            return SimpleNamespace(at=t*strategy.SECOND, price=price, depth=900000,
                                   pair="same", sells=1, volume=5)
        entry = quote(4, 100)
        case = SimpleNamespace(signal=SimpleNamespace(at=0),
                               fixed=strategy.Trade(entry, None, "timer", 690*strategy.SECOND),
                               quotes=[entry, quote(40, 135), quote(41, 136), quote(42, 91)])
        p = arena.quote_exit(case)
        self.assertEqual((p.reason, p.exit.price), ("profit", 91))
        case.quotes.pop()
        self.assertIsNone(arena.quote_exit(case).exit)

    def test_october_waits_and_uses_actual_later_price(self):
        class Ages(list):
            def searchsorted(self, t, side):
                import bisect
                return bisect.bisect_left(self, t)
        data = dict(age=Ages([32, 33, 34, 35, 155]), x=[10**15]*5, bps=[125]*5,
                    real=[n*flow.SOL for n in (100, 160, 155, 90, 110)], virtual=[0]*5)
        cost = flow.COSTS["standard"]
        actual = arena.trade_exit(data, cost)
        units = flow.acquire(flow.snapshot(data, 0), cost)
        self.assertEqual((actual.reason, actual.end), ("profit", 35))
        self.assertEqual(actual.amount, flow.sell(units, flow.snapshot(data, 3), cost))
        self.assertLess(actual.amount, flow.BET)

    def test_net_flow_ignores_future_and_creator_trades(self):
        class Ages(list):
            def searchsorted(self, t, side):
                import bisect
                return bisect.bisect_left(self, t)
        fields = dict(age=Ages([1, 2, 3, 5, 30]), user=[1, 1, 2, 3, 4], amount=[9, 3, 10, 5, 9],
                      buy=[True, False, True, False, True], insider=[False, False, True, False, False])
        self.assertEqual(arena.net_buyers(fields), {1: 6})
