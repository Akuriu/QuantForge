import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from research.priority import rank
from research.watch import INPUTS, PROTOCOL, TEST, DELAY


class PriorityTests(unittest.TestCase):
    def setUp(self):
        self.model = dict(kind="linear", protocol=PROTOCOL, inputs=INPUTS, validated_through=TEST-1,
                          mean=[0.]*6, scale=[1.]*6, weights=[1.]+[0.]*5, bias=-2., cutoff=.5)
        self.row = dict(mint="A"*44, detected_us=TEST, received_us=TEST+DELAY,
                        bucket_start_us=TEST, bucket_seconds=60, buys=2, sells=1,
                        open_sol=1e-8, high_sol=3e-8, close_sol=2e-8, graduated_by_decision=False)

    def evaluate(self, *rows):
        with TemporaryDirectory() as d:
            capture = Path(d)/"capture.jsonl"
            capture.write_text("".join(json.dumps(r)+"\n" for r in rows))
            return rank(self.model, capture)

    def test_orders_disabled_and_late_skipped(self):
        data = self.evaluate(self.row, dict(self.row, mint="B"*44, buys=100),
                             dict(self.row, mint="C"*44, received_us=TEST+DELAY+1))
        self.assertFalse(data["orders"])
        self.assertEqual(data["alerts"], 1)
        self.assertEqual(data["skipped"]["untimely"], 1)
        self.assertEqual(data["rows"][0]["mint"], "B"*44)

    def test_no_duplicates_future_fields_or_misaligned_candles(self):
        for other in (self.row, dict(self.row, mint="B"*44, future_price=4),
                      dict(self.row, mint="C"*44, bucket_start_us=TEST+1)):
            with self.assertRaises(ValueError):
                self.evaluate(self.row, other)
