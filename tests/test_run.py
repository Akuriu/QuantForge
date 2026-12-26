from pathlib import Path
import tempfile
import unittest
from research.data import decode
from research.run import train, load, forecast, stress


class ExperimentTest(unittest.TestCase):
    def test_synthetic_path(self):
        with tempfile.TemporaryDirectory() as folder:
            out = Path(folder)/"experiment"
            report = train("synthetic",None,out)
            self.assertFalse(report["execution"])
            tape = decode((out/"simulation.json").read_bytes())
            self.assertTrue(tape["synthetic"])
            self.assertNotIn("label",tape["rows"][0])
            self.assertLess(report["nonoverlap"]["count"],report["folds"][-1]["counts"])
            with self.assertRaises(FileExistsError):
                train("synthetic",None,out)
            with self.assertRaises(ValueError):
                forecast("gecko-ohlcv",out,out/"model.json",out/"other")
            with self.assertRaises(ValueError):
                load("synthetic",out)

    def test_nonoverlap_censors_before_scoring(self):
        j = [dict(fold=2,time=300*i,key=("a","p"), label=(1 if i else None),
                  probabilities=dict(logistic=.6, boosting=.6, prior=.3)) for i in range(7)]
        sample = stress(j)
        self.assertEqual(sample["count"],2)
        self.assertEqual(sample["unresolved"],1)
        self.assertEqual(sample["models"]["logistic"]["n"],1)
