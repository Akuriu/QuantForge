"""Contract checks for the historical player."""
from pathlib import Path
import tempfile
import unittest

from research.playback import packet
from research.render_playback import render


class PlaybackTest(unittest.TestCase):
    def make(self, rows):
        return packet("demo", ["price"], 0, 100, 200, 15, 60, 1000, 3, rows, 2)

    def test_separate_and_sort_settlements(self):
        tape = self.make([(10, [2], False, [(20, 10, False), (22, None, True)]),
                          (15, [1], True, [(16, 11, True), (17, 9, True)])])
        self.assertEqual(tape["signals"], [[10, [2], False], [15, [1], True]])
        self.assertEqual(tape["settlements"], [[16, 1, 0, 11, True], [17, 1, 1, 9, True],
                                              [20, 0, 0, 10, False], [22, 0, 1, None, True]])

    def test_answer_window(self):
        for t in (9, 10, 26):
            with self.assertRaises(ValueError):
                self.make([(10, [2], True, [(t, 10, False), (12, 12, True)])])

    def test_bundle_escapes_payload_and_preserves_existing_files(self):
        with tempfile.TemporaryDirectory() as d:
            data, out = Path(d)/"input.json", Path(d)/"report.html"
            data.write_text('{"summer":{},"october":{"name":"</script><script>unexpected()"}}')
            render(data, out)
            html = out.read_text()
            self.assertEqual(html.count("</script>"), 1)
            self.assertNotIn("/*ENGINE*/", html)
            self.assertNotIn("/*INPUT*/null", html)
            with self.assertRaises(FileExistsError):
                render(data, out)
            self.assertEqual(out.read_text(), html)
