import json
from pathlib import Path
import tempfile
import unittest

from research.early import review


class EarlyTest(unittest.TestCase):
    def test_exact_windows_and_missing_exit(self):
        with tempfile.TemporaryDirectory() as tmp:
            path=Path(tmp)/"history"
            def tick(t,price):
                return dict(mint="A"*32,pool="B"*32,priceUsd=str(price),received=t,admitted=0)
            def window(t,early):
                return dict(schema="qf-cohort/1",start=t,end=t+300000,points=[],early=early,failedRounds=0,droppedEvents=0)
            batch=window(0,[tick(30000,10),tick(120000,11),tick(120001,90)])
            line=json.dumps(batch)+"\n"
            path.write_text(line)
            partial=review(path)["rows"][0]
            self.assertIsNone(partial["label"])
            self.assertAlmostEqual(partial["change"],.1)
            final=tick(710000,12)
            path.write_text(line+json.dumps(window(600000,[final])))
            full=review(path)["rows"][0]
            self.assertEqual(full["label"],1)
            self.assertEqual(full["change"],partial["change"])
            final["pool"]="C"*32
            path.write_text(line+json.dumps(window(600000,[final])))
            self.assertEqual(review(path)["outcomes"],{"pool_changed_after_decision":1})
