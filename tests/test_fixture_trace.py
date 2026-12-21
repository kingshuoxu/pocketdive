import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from fixture_trace import FixtureTrace, pixel_diff
from pocket_dive import Frame


class TraceTest(unittest.TestCase):
    def test_cli_does_not_write_trace_for_arbitrary_packages(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "trace"
            run = subprocess.run([sys.executable, "pocket_dive.py", "--serial", "emulator-5554",
                                  "--package", "unrelated.example", "--fixture-trace", str(path)],
                                 capture_output=True, text=True, timeout=5)
            self.assertNotEqual(run.returncode, 0)
            self.assertIn("only for the disposable emulator fixture", run.stderr)
            self.assertFalse(path.exists())

    def test_diff_distinguishes_identical_pixels_and_dimensions(self):
        small = Frame(2, 2, b"\0" * 12)
        changed = Frame(2, 2, b"\0" * 10 + bytes([3, 24]))
        self.assertEqual(pixel_diff(small, small), {"changed_pixels": 0, "bbox": None, "max_channel_delta": 0})
        self.assertEqual(pixel_diff(small, changed), {"changed_pixels": 1, "bbox": [1, 1, 1, 1], "max_channel_delta": 24})
        self.assertEqual(pixel_diff(small, Frame(2, 1, b"\0" * 6)), {"dimensions_changed": True})

    def test_trace_flush_produces_png_pair_and_ordered_timeline(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "trace"
            trace = FixtureTrace(path)
            trace.frame("native-before", Frame(1, 1, b"\0\0\0"))
            trace.frame("native-after", Frame(1, 1, b"\0\0\1"))
            trace.flush()
            self.assertEqual((path / "native-before.png").read_bytes()[:8], b"\x89PNG\r\n\x1a\n")
            timeline = json.loads((path / "timeline.json").read_text())
            self.assertEqual([x["event"] for x in timeline], ["native-before", "native-after", "native-frame-diff"])
            self.assertEqual(timeline[-1]["changed_pixels"], 1)
            self.assertLessEqual(timeline[0]["host_ms"], timeline[1]["host_ms"])
