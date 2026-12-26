import json
from pathlib import Path
import tempfile
import unittest

from research.data import Bar, STEP, cohort, examples, features, panel, decode
from research.history import validate_page

MINT = "A"*32
POOL = "B"*32


class DataTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.bars = [Bar(i*STEP, 1 + .002*i, 10) for i in range(26)]

    def test_causal_window_and_label(self):
        rows, c = examples({(MINT, POOL): self.bars})
        self.assertEqual(c["labeled"], 8)
        self.assertEqual(rows[0].y, 1)
        self.assertEqual(c["unresolved"], 6)
        self.bars[18] = Bar(18*STEP, .01, 99)
        changed = examples({(MINT, POOL): self.bars})[0][0]
        self.assertEqual(changed.x, rows[0].x)
        self.assertEqual(changed.y, 0)

    def test_gaps_in_history_and_followup(self):
        del self.bars[15]
        rows, counts = examples({(MINT, POOL): self.bars})
        self.assertIsNone(rows[0].y)
        self.assertEqual(len(rows[0].future), 2)
        self.assertGreater(counts["history_gap"], 0)
        self.assertIsNone(features(self.bars[4:17]))

    def test_panel_boundaries(self):
        path = self.root / (POOL + ".json")
        bars = [[900, 1, 2, 1, 2, 0], [600, 1, 1, 1, 1, 1]]
        obj = {"data":{"attributes":{"ohlcv_list":bars}}, "meta":{"base":{"address":MINT}}}
        path.write_text(json.dumps(obj))
        s, c = panel(self.root, 1199)
        self.assertEqual(c["unfinished"], 1)
        self.assertEqual(s[(MINT, POOL)][0].end, 900)
        bars.append(bars[-1])
        path.write_text(json.dumps(obj))
        with self.assertRaises(ValueError):
            panel(self.root, 1500)

    def test_history(self):
        path = self.root / "private.ndjson"
        point = dict(mint=MINT, pool=POOL, priceUsd="1", volume5m="0", received=275000, admitted=1)
        obj = dict(schema="qf-cohort/1", start=0, end=300000, points=[point], failedRounds=1, droppedEvents=0)
        raw = json.dumps(obj).encode() + b"\n"
        self.assertEqual(validate_page(raw, 0, "300000"), 300000)
        for cursor, batch in [("300001",raw), ("300000",raw+raw), ("300000",raw[:-1])]:
            with self.assertRaises(ValueError):
                validate_page(batch, 0, cursor)
        path.write_bytes(raw)
        s, c = cohort(path, 300)
        self.assertEqual(len(s), 1)
        self.assertEqual(c["failed_rounds"], 1)
        point.update(received=1)
        path.write_text(json.dumps(obj))
        self.assertEqual(cohort(path, 300)[1]["stale"], 1)
        point.update(received=None)
        path.write_text(json.dumps(obj))
        self.assertEqual(cohort(path, 300)[1]["missing"], 1)

    def test_bad_json(self):
        for value in ['{"a":1,"a":2}', 'NaN']:
            with self.assertRaises(ValueError):
                decode(value)
