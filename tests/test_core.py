import base64
from http.server import BaseHTTPRequestHandler, HTTPServer
from io import BytesIO
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import threading
import unittest
from unittest.mock import Mock

from pocket_dive import Android, Frame, endpoint, frame_from, ocr, resolve_target, think, validate_action


class CoreTest(unittest.TestCase):
    def test_frame_and_png(self):
        original = Frame(2, 1, b"\x00\x00\x00\xff\xff\xff")
        self.assertEqual(frame_from(BytesIO(original.ppm())), original)
        self.assertTrue(original.png().startswith(b"\x89PNG\r\n\x1a\n"))
        with self.assertRaises(ValueError):
            frame_from(BytesIO(original.ppm()[:-1]))

    def test_schema_rejects_bool_and_extra_keys(self):
        for raw in [
            {"action":"tap", "x":True, "y":5}, {"action":"tap", "x":1000, "y":5},
            {"action":"tap", "x":5, "y":5, "command":"no"}, {"action":"home"},
            {"action":[]}, {"action":"swipe", "x":1, "y":3},
        ]:
            with self.subTest(raw=raw), self.assertRaises(ValueError):
                validate_action(raw)
        self.assertEqual(validate_action({"action":"stop"}), {"action":"stop"})

    def test_named_ocr_target_must_be_unique(self):
        action = validate_action({"action":"tap_text","text":" Enable "})
        matches = [{"text":"ENABLE","center":[500,400]}]
        self.assertEqual(resolve_target(action,matches+ [{"text":"ENABLE NEXT","center":[500,700]}]),
                         {"action":"tap","x":500,"y":400})
        for words in ([], matches*2):
            with self.assertRaises(ValueError):
                resolve_target(action, words)

    def test_loopback_only(self):
        for value in ["https://127.0.0.1:80/v1", "http://127.0.0.1.example.com:80/v1",
                      "http://user@127.0.0.1:80/v1", "http://localhost:80/v1", "http://127.0.0.1/v1",
                      "http://127.0.0.1:80/v1?data=1"]:
            with self.assertRaises(ValueError):
                endpoint(value)
        self.assertEqual(endpoint("http://127.0.0.1:1234/v1"), "http://127.0.0.1:1234/v1/chat/completions")

    def test_scope_and_coordinates(self):
        app = Android("test-5554", "demo.app")
        app.shell = Mock(side_effect=["Physical size: 3x5", "mCurrentFocus=Window{obj u0 demo.app/.Main}", ""])
        app.act(Frame(3, 5, b""), {"action":"swipe","x":0,"y":999,"end_x":999,"end_y":0})
        app.shell.assert_called_with("input", "swipe", "0", "4", "2", "0", "380", timeout=8)
        app.shell = Mock(side_effect=["Physical size: 3x5", "mCurrentFocus=Window{obj u0 other.app/.Main}"])
        with self.assertRaises(RuntimeError):
            app.act(Frame(3, 5, b""), {"action":"tap","x":2,"y":2})
        self.assertEqual(app.shell.call_count, 2)
        app.shell = Mock(return_value="Physical size: 5x3")
        with self.assertRaises(RuntimeError):
            app.act(Frame(5, 3, b""), {"action":"tap","x":2,"y":2})
        self.assertEqual(app.shell.call_count, 1)


class PipelineTest(unittest.TestCase):
    def test_replay_and_vision_contract(self):
        for binary in ("ffmpeg", "tesseract"):
            self.assertIsNotNone(shutil.which(binary), f"Required for integration test: {binary}")
        seen = []
        class VisionFixture(BaseHTTPRequestHandler):
            def do_POST(self):
                seen.append((self.path, json.loads(self.rfile.read(int(self.headers["Content-Length"])))))
                body = b'{"choices":[{"message":{"content":"{\\"action\\":\\"tap\\",\\"x\\":500,\\"y\\":500}"}}]}'
                self.send_response(200)
                self.end_headers()
                self.wfile.write(body)
            def log_message(self, *_):
                pass

        with tempfile.TemporaryDirectory() as tmp, HTTPServer(("127.0.0.1", 0), VisionFixture) as server:
            worker = threading.Thread(target=server.serve_forever, daemon=True)
            worker.start()
            try:
                video = str(Path(tmp) / "fixture.mp4")
                subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i",
                    "color=white:size=320x480:rate=2:duration=1,drawtext=text=HELLO:fontsize=60:fontcolor=black:x=58:y=180",
                    "-c:v", "libx264", video], check=True, timeout=10)
                result = subprocess.run([sys.executable, "pocket_dive.py", "--video", video, "--steps", "2",
                    "--model", "fixture", "--endpoint", f"http://127.0.0.1:{server.server_port}/v1",
                    "--task", "Locate HELLO"], text=True, capture_output=True, timeout=25)
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertEqual(len(result.stdout.splitlines()), 2)
                self.assertEqual(len(seen), 2)
                self.assertEqual(seen[0][0], "/v1/chat/completions")
                request = seen[0][1]["messages"][1]["content"]
                payload = json.loads(request[0]["text"])
                self.assertIn("HELLO", [item["text"] for item in payload["untrusted_ocr"]])
                image = request[1]["image_url"]["url"].split(",", 1)[1]
                self.assertTrue(base64.b64decode(image).startswith(b"\x89PNG"))
                # Same real OCR fixture, exact target: VLM HTTP count must not increase.
                local = subprocess.run([sys.executable, "pocket_dive.py", "--video", video, "--steps", "2",
                    "--model", "fixture", "--endpoint", f"http://127.0.0.1:{server.server_port}/v1",
                    "--task", "点击「HELLO」"], text=True, capture_output=True, timeout=25)
                self.assertEqual(local.returncode, 0, local.stderr)
                self.assertIn("locator=ocr", local.stderr)
                self.assertEqual(json.loads(local.stdout)["action"], "tap")
                self.assertEqual(len(seen), 2)
            finally:
                server.shutdown()
                worker.join(timeout=3)


if __name__ == "__main__":
    unittest.main()
