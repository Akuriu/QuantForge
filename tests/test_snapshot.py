import io
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from urllib.error import HTTPError

from research.data import download, panel


class SnapshotTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.page = self.root / "page.json"
        self.ids = ["A"*32,"B"*32]
        self.page.write_text(json.dumps({"data":[dict(id="solana_"+p,attributes={"address":p}) for p in self.ids]}))
        self.raw = json.dumps({"meta":{"base":{"address":"C"*32}},
            "data":{"attributes":{"ohlcv_list":[[0,1,1,1,1,1]]}}}).encode()

    @patch("research.data.time.sleep")
    @patch("research.data.urllib.request.build_opener")
    def test_quota_and_resume(self,opener,sleep):
        client = opener.return_value
        client.open.side_effect=[io.BytesIO(self.raw),HTTPError("https://example.test",429,"busy",{"Retry-After":"3600"},None)]
        first = self.root / "first"
        manifest = download(first,[self.page])
        self.assertEqual(len(manifest["pools"]),2)
        self.assertEqual(panel(first,600)[1]["unavailable_pools"],1)
        self.assertGreaterEqual(manifest["retry_after"],manifest["started"]+3600)
        with self.assertRaises(ValueError):
            download(self.root/"premature",resume=first)
        with patch("research.data.time.time",return_value=manifest["retry_after"]+1):
            client.open.side_effect=[io.BytesIO(self.raw)]
            second = self.root/"second"
            download(second,resume=first)
            self.assertEqual(client.open.call_count,3)
            self.assertEqual(panel(second,600)[1]["unavailable_pools"],0)
            (second/(self.ids[0]+".json")).write_bytes(self.raw+b" ")
            with self.assertRaises(ValueError):
                panel(second,600)

    def test_discovery_chain(self):
        self.page.write_text(self.page.read_text().replace("solana_","unknown_"))
        with self.assertRaises(ValueError):
            download(self.root/"unsafe",[self.page])
