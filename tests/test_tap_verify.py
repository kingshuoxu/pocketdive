"""CLI regression: real FFmpeg/OCR, simulated Android transport, no real tap."""
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest import mock

from tools.review_pty import run_review
from pocket_dive import Frame, verify_tap

FAKE_ADB = r"""#!/bin/sh
case "$3 $4" in
  'shell dumpsys')
    echo 'mCurrentFocus=Window{ff u0 demo.app/.Main}'
    ;;
  'shell wm') echo 'Physical size: 320x480';;
  'shell input')
    echo "$*" >> "$FIXTURE/taps"
    if [ "${FIXTURE_TIMEOUT:-0}" = 1 ]; then exec sleep 12; fi
    ;;
  'exec-out screencap')
    label="$FIXTURE_START"
    if [ -e "$FIXTURE/changed" ]; then label=CHANGED; fi
    if [ -e "$FIXTURE/taps" ]; then label=DONE; fi
    exec ffmpeg -loglevel error -f rawvideo -pix_fmt rgb24 -video_size 320x480 -i "$FIXTURE/$label" -frames:v 1 -threads 1 -c:v png -f image2pipe -
    ;;
  'exec-out screenrecord')
    python3 -u "$FIXTURE/source.py" | ffmpeg -hide_banner -loglevel error -re -f rawvideo -pix_fmt rgb24 -video_size 320x480 -framerate 16 -i - -threads 1 -c:v libx264rgb -preset ultrafast -tune zerolatency -crf 0 -g 16 -f h264 -
    ;;
  *) exit 8;;
esac
"""


class VerifyTapTest(unittest.TestCase):
    def verify_fixture(self, start, *, stale=False, input_timeout=False):
        with TemporaryDirectory() as tmp:
            folder = Path(tmp)
            adb = folder / "adb"
            adb.write_text(FAKE_ADB)
            adb.chmod(0o700)
            for name in ("ENABLE", "DONE", "BOTH"):
                font = "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"
                text = name if name != "BOTH" else "ENABLE"
                draw = f"drawtext=fontfile={font}:fontsize=42:fontcolor=black:x=12"
                flt = f"color=white:size=320x480,{draw}:text='{text}':y=200"
                if name == "BOTH":
                    flt += f",{draw}:text='DONE':y=310"
                subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", flt, "-frames:v", "1",
                                "-threads", "1", "-pix_fmt", "rgb24", "-f", "rawvideo", str(folder / name)], check=True)
            (folder / "CHANGED").write_bytes((folder / "ENABLE").read_bytes()[:-1] + b"\x00")
            (folder / "source.py").write_text(
                "from pathlib import Path\nimport os, sys\np = Path(os.environ['FIXTURE'])\n"
                "before = (p/os.environ['FIXTURE_START']).read_bytes()\nafter = (p/'DONE').read_bytes()\n"
                "try:\n while True: sys.stdout.buffer.write(after if (p/'taps').exists() "
                "else before)\nexcept BrokenPipeError: pass\n")
            env = dict(os.environ, PATH=tmp + ":" + os.environ["PATH"], FIXTURE=tmp,
                       FIXTURE_START=start, FIXTURE_TIMEOUT=str(int(input_timeout)))
            status, output = run_review([sys.executable, "pocket_dive.py", "--serial", "test",
                "--package", "demo.app", "--target-text", "ENABLE", "--expect-text", "DONE", "--apply"],
                env=env, approve=(lambda: (folder / "changed").touch()) if stale else (lambda: None), timeout=30)
            return status, output, (folder / "taps").read_text().splitlines() if (folder / "taps").exists() else []

    def test_exactly_one_tap_then_new_label_on_live_pipe(self):
        status, output, taps = self.verify_fixture("ENABLE")
        self.assertEqual(status, 0, output)
        self.assertIn("locator=ocr", output)
        self.assertIn('"verified": true', output)
        self.assertEqual(len(taps), 1)

    def test_expected_label_already_present_means_no_tap(self):
        status, output, taps = self.verify_fixture("BOTH")
        self.assertNotEqual(status, 0, output)
        self.assertIn("already visible", output)
        self.assertEqual(taps, [])

    def test_lossless_difference_stops_even_when_video_is_unchanged(self):
        status, output, taps = self.verify_fixture("ENABLE", stale=True)
        self.assertNotEqual(status, 0, output)
        self.assertIn("lossless screen changed", output)
        self.assertEqual(taps, [])

    def test_input_timeout_can_be_verified_without_resending(self):
        status, output, taps = self.verify_fixture("ENABLE", input_timeout=True)
        self.assertEqual(status, 0, output)
        self.assertIn("input timed out", output)
        self.assertIn('"verified": true', output)
        self.assertEqual(len(taps), 1)

    def test_unverified_outcome_never_retries(self):
        frame = Frame(100, 200, b"")
        target = {"text": "ENABLE", "confidence": 90, "box": [1, 1, 30, 15],
                  "line": [1, 1, 1, 1], "word_number": 1}
        args = type("Args", (), {"expect_text": "DONE", "lang": "eng", "target_text": "ENABLE"})()
        grab = mock.Mock(side_effect=[(8, frame), RuntimeError("live video ended")])
        with mock.patch("pocket_dive.ocr", return_value=[target]):
            verify = verify_tap(args, mock.Mock(spec=["assert_foreground"]), frame, grab)
            with self.assertRaisesRegex(RuntimeError, "live video ended"):
                verify(7)
        self.assertEqual([call.args[0] for call in grab.call_args_list], [7, 8])
