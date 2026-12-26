import unittest
from research.data import examples, STEP, HORIZON
from research.model import split, score, metrics, study, synthetic, digest


class ModelTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.series = synthetic()
        cls.rows, _ = examples(cls.series)

    def test_expanding_and_purged(self):
        prev = None
        for i, start, stop, train, test in split(self.rows):
            self.assertLess(max(r.t for r in train) + STEP*HORIZON, start)
            self.assertTrue(all(start <= r.t < stop for r in test))
            if prev:
                self.assertEqual(prev, start)
            prev = stop

    def test_reproducibility(self):
        self.assertEqual(digest(self.series),digest(synthetic()))
        model, folds, journal = study(self.rows, "synthetic")
        self.assertEqual(len(folds),3)
        self.assertTrue(all(0 <= p <= 1 for r in journal for p in r["probabilities"].values()))
        self.assertIsNone(journal[-1]["label"])
        self.assertLess(model["trained_through"],folds[-1]["start"])
        with self.assertRaises(ValueError):
            score(dict(model,scale=[0]*7),self.rows[0].x)
        with self.assertRaises(ValueError):
            score(model,self.rows[0].x[:-1])

    def test_insufficient_evidence(self):
        with self.assertRaises(ValueError):
            list(split(self.rows[:6]))
        self.assertIsNone(metrics([]))
        self.assertIsNone(metrics([(0,.1)])["precision"])
        self.assertAlmostEqual(metrics([(1,.8),(0,.2)])["brier"],.04)
