import unittest

import numpy as np

from research.flow import (AT, BET, COSTS, LAST, SOL, Outcome, acquire, describe, flags,
                           ledger, replay, screen, sell)
from research.forward import BLOCK, START, choose, compare, fit, passes, rules, window
from research.robustness import diagnostic
from research.timing import select


def market():
    i = np.arange(600, dtype=np.int64)
    return dict(age=i, x=np.full_like(i, 10**14), real=np.full_like(i, 85*SOL),
                virtual=np.full_like(i, 16*SOL), bps=np.full_like(i, 125),
                slot=i, user=i%41, insider=i<0, amount=(i+1)*100000, buy=i%3!=0)


class Research(unittest.TestCase):
    def test_virtual_reserves_and_costs(self):
        state = (10**14, 85*SOL, 16*SOL, 125)
        c = COSTS["standard"]
        q = acquire(state, c)
        self.assertLess(q, acquire((10**14, 85*SOL, 0, 125), c))
        self.assertGreater(q, acquire(state, COSTS["stress"]))
        self.assertLess(sell(q, state, c), BET)
        self.assertIsNone(sell(q, (1, 200, 300, 125), c))
        self.assertEqual(acquire((1000, 0, 16*SOL, 100), c), 0)

    def test_chronological_embargo(self):
        self.assertEqual(window(START+BLOCK-LAST), "purged")
        self.assertEqual(window(START+BLOCK), "selection")
        self.assertEqual(window(START+2*BLOCK), "test")
        self.assertEqual(window(START+BLOCK*3-1), "purged")

    def test_feature_prefix_is_immutable(self):
        for at in (30, 90, 180):
            ticks = market()
            original, reason = describe(ticks, None, at)
            self.assertEqual(reason, "eligible")
            ticks["real"][at:] = 0
            ticks["insider"][at:] = True
            ticks["user"][at:] = 1
            self.assertEqual(original, describe(ticks, None, at)[0])
            self.assertEqual(original["prior_known"], 0)

    def test_wallet_and_creator_signals(self):
        ticks = market()
        ticks["insider"][:] = True
        f = describe(ticks, 7)[0]
        self.assertIn("factory", flags(f))
        self.assertIn("creator_exit", flags(f))
        self.assertFalse(screen(f))
        self.assertFalse(screen(dict(f, creator_sales=0, top_buyer=.5)))
        self.assertFalse(screen(dict(f, creator_sales=0, top_buyer=.05, reversal=.8, cluster=.8)))

    def test_later_exit_and_latency(self):
        ticks = market()
        ticks["real"][AT+3:AT+5] = 45*SOL
        ticks["real"][AT+5:] = 25*SOL
        result = replay(ticks, "lock", COSTS["standard"])
        self.assertEqual(result.reason, "stop")
        self.assertEqual(result.end, AT+5)
        self.assertLess(result.amount, BET//2)
        self.assertEqual(replay(ticks, "clock120", COSTS["stress"], 30).end, 158)

    def test_no_fill_and_unavailable_exit(self):
        data = market()
        short = {k:v[:AT] for k,v in data.items()}
        answer = replay(short,"clock30",COSTS["standard"])
        self.assertFalse(answer.filled)
        self.assertEqual(answer.pnl, 0)
        short = {k:v[:110] for k,v in data.items()}
        blocked = replay(short, "clock30", COSTS["standard"])
        self.assertIsNone(blocked.amount)
        row = ledger([(1,blocked), (2,blocked), (3,blocked), (1000,blocked)])
        self.assertEqual((row["realized"],row["blocked"],row["cash"]), (0,3,SOL-3*BET))
        self.assertEqual(row["skipped_limit"], 1)

    def test_stop_and_reservations(self):
        dropped = Outcome(100, BET, "unfilled")
        failure = Outcome(200, 0, "stop")
        stats = ledger([(0,dropped)]*3 + [(1,failure)] + [(500*i,failure) for i in range(1,8)])
        self.assertEqual((stats["skipped_limit"],stats["skipped_pause"],stats["filled"]), (1,1,6))
        self.assertEqual(stats["cash"], SOL-6*BET)

    def test_robust_gate_cannot_promote_a_lucky_trade(self):
        small = dict(filled=7, blocked=0, conservative=5, without_best=1)
        self.assertFalse(passes({"stress":small}))
        single = dict(small, filled=30, without_best=-2)
        self.assertFalse(passes({"standard":single}))
        clean = dict(single, without_best=2)
        self.assertTrue(passes({"standard":clean, "stress":clean}))
        comp = {"blind/clock30":{"stress":clean}, "rank/clock30":{"stress":single}}
        self.assertEqual(choose(comp), "rank/clock30")
        specs = {t:dict(selected="rank/clock30",selection=comp) for t in (30,90,180)}
        specs[180] = dict(selected="rank/clock30",selection={"rank/clock30":{"stress":clean}})
        self.assertEqual(select(specs), 180)

    def test_training_and_reporting(self):
        rows = []
        for j in range(65):
            t = market()
            t["real"][210:] += (j%3 - 1)*SOL
            f = describe(t, j%5)[0]
            paths = {(kind,mode):replay(t,mode,cost)
                     for mode in ("clock30","clock120") for kind,cost in COSTS.items()}
            rows.append((j*600,f,paths))
        model = fit(rows)
        self.assertEqual(len(compare(model,rows,30)), 14)
        with self.assertRaises(ValueError):
            rules(dict(model, names=[]),rows[0][1])
        self.assertEqual(diagnostic([1]*8,100)["p05"],8)
