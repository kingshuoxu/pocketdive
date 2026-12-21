"""Synthetic ADB pipe test: real H.264 decoder, no device or actual input."""
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest


class LivePipeTest(unittest.TestCase):
    def test_live_pipe_reaches_real_ocr(self):
        with tempfile.TemporaryDirectory() as tmp:
            fake = Path(tmp) / "adb"
            fake.write_text("""#!/bin/sh
case "$3 $4" in
    'shell dumpsys')
      printf 'mCurrentFocus=Window{ff u0 demo.app/.Main}\n'
      ;;
    'exec-out screencap')
      exec ffmpeg -hide_banner -loglevel error -f lavfi -i 'color=white:size=320x480:rate=2:duration=1,drawtext=text=HELLO:fontsize=60:fontcolor=black:x=58:y=180' -frames:v 1 -threads 1 -f image2pipe -c:v png -
      ;;
    'exec-out screenrecord')
      exec ffmpeg -hide_banner -loglevel error -re -f lavfi -i 'color=white:size=320x480:rate=12:duration=4,drawtext=text=HELLO:fontsize=60:fontcolor=black:x=58:y=180' -c:v libx264 -preset ultrafast -tune zerolatency -f h264 -
      ;;
    *)
      exit 8
      ;;
esac
""")
            fake.chmod(0o700)
            env = dict(os.environ, PATH=tmp + os.pathsep + os.environ["PATH"])
            process = subprocess.run([sys.executable, "pocket_dive.py", "--serial", "test-5554",
               "--package", "demo.app", "--steps", "2"], text=True,
               capture_output=True, env=env, timeout=20)
            self.assertEqual(process.returncode, 0, process.stderr)
            self.assertEqual(process.stdout.splitlines(), ['{"ocr_words": 1}', '{"ocr_words": 1}'])
            png = subprocess.run([sys.executable, "pocket_dive.py", "--serial", "test-5554",
                "--package", "demo.app", "--capture", "screencap", "--steps", "1"],
                text=True, capture_output=True, env=env, timeout=15)
            self.assertEqual(png.returncode, 0, png.stderr)
            self.assertEqual(png.stdout.splitlines(), ['{"ocr_words": 1}'])
            denied = subprocess.run([sys.executable, "pocket_dive.py", "--serial", "test-5554",
                "--package", "other.app", "--steps", "1"], text=True,
                capture_output=True, env=env, timeout=8)
            self.assertNotEqual(denied.returncode, 0)
            self.assertIn("foreground", denied.stderr)
            self.assertEqual(denied.stdout, "")
