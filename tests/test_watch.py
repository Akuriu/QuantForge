import unittest
from types import SimpleNamespace

from research.strategy import SECOND, SIGNAL, Trade
from research.watch import (DELAY, INPUTS, PROTOCOL, TEST, VALID, WINDOW, features, follow,
                            partition, train, tree_probability, watch)


class WatchTests(unittest.TestCase):
    def test_receipt_window_and_frozen_threshold(self):
        model = dict(kind="linear", protocol=PROTOCOL, inputs=INPUTS, validated_through=TEST-1,
                     mean=[0.]*6, scale=[1.]*6, weights=[0.]*6, bias=0., cutoff=.5)
        def run(age, start=TEST):
            return watch(model, start, start + age*SECOND, 4, 2, 1, 3, 2)
        self.assertFalse(run(59)["watch"])
        self.assertTrue(run(60)["watch"])
        self.assertTrue(run(65)["watch"])
        self.assertFalse(run(66)["watch"])
        with self.assertRaises(ValueError):
            run(62, TEST - DELAY - 1)

    def test_first_minute_must_be_valid(self):
        for args in [(0, 0, 1, 2, 1), (-1, 5, 1, 2, 1), (2, 1, 1, 2, 3),
                     (2, 1, 1, 2, float("nan")), (2, 1, 0, 2, 1)]:
            with self.assertRaises(ValueError):
                features(*args)

    def test_censoring_and_embargo(self):
        def group(t, holes=()):
            return partition(t, t+WINDOW, holes, TEST+WINDOW)
        self.assertEqual(group(VALID-WINDOW), "purged")
        self.assertEqual(group(VALID), "validation")
        self.assertEqual(group(TEST-WINDOW), "purged")
        self.assertEqual(group(TEST), "holdout")
        self.assertEqual(group(TEST+1), "censored")
        self.assertEqual(group(TEST, [(TEST-2, TEST+1)]), "gap")

    def test_follow_requires_a_later_migration_in_window(self):
        def case(mint, elapsed):
            at = TEST + elapsed + SIGNAL
            path = Trade(None, None, "entry_timeout", at + 50*SECOND)
            return SimpleNamespace(mint=mint, signal=SimpleNamespace(at=at), fixed=path, guarded=path)
        result = follow({"a": TEST, "b": TEST, "c": TEST},
                        [case("a", 0), case("x", 1), case("b", WINDOW), case("c", WINDOW+1)])
        self.assertEqual(result["linked"], 1)
        self.assertEqual(result["portfolio"]["guarded"]["50"]["unfilled"], 1)

    def test_invalid_forest_cannot_loop(self):
        with self.assertRaises(ValueError):
            tree_probability([[[0, .1, 0, 0]]]*32, [0.]*6)

    def test_forest_and_portable_scores(self):
        def rows(start):
            return [(start + i*SECOND, i, features(2+i%10, 4, 1, 3, 1+i%3),
                     6+i%10, 60 if i%4 == 0 else None) for i in range(400)]
        data = {"train": rows(VALID - 86400*SECOND), "validation": rows(VALID),
                "holdout": rows(TEST)}
        model, forest, report, alerts = train(data)
        for obj, name in [(model, "watch"), (forest, "forest_exploratory")]:
            hits = sum(watch(obj, t-DELAY, t, 2+i%10, 4, 1, 3, 1+i%3)["watch"]
                       for t, i, *_ in data["holdout"])
            self.assertEqual(hits, report["holdout"][name]["alerts"])
        self.assertTrue(alerts)
