from base64 import b64encode
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
import json
import subprocess
import sys
import threading
import unittest

from pocket_dive import IOSTestDevice
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"tools"))
from review_pty import run_review


def make_png(text):
    font = "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"
    draw = f"drawtext=fontfile={font}:text='{text}':fontsize=42:fontcolor=black:x=55:y=210"
    return b64encode(subprocess.check_output(
        ["ffmpeg","-v","error","-f","lavfi","-i","color=white:size=320x480,"+draw,
         "-frames:v","1","-threads","1","-c:v","png","-f","image2pipe","-"])).decode()


class Server(BaseHTTPRequestHandler):
    def log_message(self,*_):
        pass

    def do_POST(self):
        self.serve(json.loads(self.rfile.read(int(self.headers["Content-Length"]))))

    def do_GET(self):
        self.serve(None)

    def serve(self,data):
        state = self.server.state
        route=self.path.removeprefix("/session/test-ios")
        if route == "/execute/sync" and data == {"script":"mobile: activeAppInfo","args":[]}:
            value={"bundleId":state["active"]}
        elif route == "/screenshot":
            value=state["done_png"] if state["done"] else state["start_png"]
        elif route == "/window/rect":
            value=state["rect"]
        elif route == "/actions":
            state["gestures"].append(data)
            state["done"]=True
            value=None
        else:
            self.send_error(404)
            return
        body=json.dumps({"value":value}).encode()
        self.send_response(200)
        self.send_header("Content-Type","application/json")
        self.send_header("Content-Length",str(len(body)))
        self.end_headers()
        self.wfile.write(body)


class IOSEndToEnd(unittest.TestCase):
    def setUp(self):
        self.state={"active":"org.demo.fixture","rect":{"x":0,"y":0,"width":160,"height":240},
                    "start_png":make_png("ENABLE"),"done_png":make_png("DONE"),
                    "gestures":[],"done":False}
        self.server = ThreadingHTTPServer(("127.0.0.1",0),Server)
        self.server.state=self.state
        thread=threading.Thread(target=self.server.serve_forever,daemon=True)
        thread.start()
        self.addCleanup(self.server.server_close)
        self.addCleanup(thread.join,3)
        self.addCleanup(self.server.shutdown)
        self.url=f"http://127.0.0.1:{self.server.server_port}"

    def cli(self,*args,apply=False):
        cmd=[sys.executable,"pocket_dive.py","--ios-session","test-ios","--package","org.demo.fixture",
             "--ios-appium",self.url,"--target-text","ENABLE",*args]
        if apply:
            return run_review(cmd,timeout=30)
        r=subprocess.run(cmd,capture_output=True,text=True,timeout=20)
        return r.returncode,r.stdout+r.stderr

    def test_mock_xcuitest_real_ocr_and_once_only(self):
        status,log=self.cli("--apply","--expect-text","DONE",apply=True)
        self.assertEqual(status,0,log)
        self.assertIn('"verified": true',log)
        self.assertEqual(len(self.state["gestures"]),1)
        payload=self.state["gestures"][0]["actions"][0]
        self.assertEqual(payload["parameters"],{"pointerType":"touch"})
        self.assertEqual([a["type"] for a in payload["actions"]],["pointerMove","pointerDown","pause","pointerUp"])
        self.assertLess(payload["actions"][0]["x"],120)
        self.assertTrue(90 < payload["actions"][0]["y"] < 145)

    def test_observe_default_does_not_tap(self):
        status,log=self.cli()
        self.assertEqual(status,0,log)
        self.assertIn('"action": "tap"',log)
        self.assertEqual(self.state["gestures"],[])

    def test_changed_foreground_stops(self):
        self.state["active"]="org.other.app"
        status,log=self.cli()
        self.assertNotEqual(status,0,log)
        self.assertIn("foreground",log)
        self.assertEqual(self.state["gestures"],[])

    def test_geometry_mismatch_stops(self):
        self.state["rect"]["width"]=200
        status,log=self.cli("--apply","--expect-text","DONE",apply=True)
        self.assertNotEqual(status,0,log)
        self.assertIn("geometry disagree",log)
        self.assertEqual(self.state["gestures"],[])

    def test_remote_appium_is_refused_before_request(self):
        for url in ("http://192.168.1.10:4723","http://127.0.0.1.example:4723",
                    "http://127.0.0.1:4723/wd/hub/something","http://127.0.0.1:4723/?x=y"):
            with self.subTest(url=url),self.assertRaises(ValueError):
                IOSTestDevice(url,"test-ios","org.demo.fixture")
