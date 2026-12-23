from base64 import b64encode, b64decode
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
import json
import subprocess
import sys
import threading
import time
import unittest

from pocket_dive import IOSTestDevice, decode_png
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"tools"))
from review_pty import run_review


def make_png(text,duplicate=False):
    font = "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"
    draw = f"drawtext=fontfile={font}:text='{text}':fontsize=42:fontcolor=black:x=55:y=210"
    if duplicate:
        draw+=","+draw.replace("y=210","y=350")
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
            state["captures"]+=1
            if "pages_png" in state:
                value=state["capture_overrides"].get(state["captures"],
                    state["pages_png"][min(len(state["gestures"]),len(state["pages_png"])-1)])
            else:
                value=state["done_png"] if state["done"] or state["captures"] in state["changed_captures"] else state["start_png"]
            if state["captures"] in state["switch_foreground_after_capture"]:
                state["active"]="org.other.app"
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
                    "gestures":[],"done":False,"captures":0,"changed_captures":set(),
                    "switch_foreground_after_capture":set()}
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


    def goal_loop(self,device):
        from autonomous import run_goal
        state=self.state
        start,done=(decode_png(b64decode(state[k])) for k in ("start_png","done_png"))
        class Source:
            seq=0
            def next(self,since,seconds):
                self.seq+=1
                return self.seq,time.monotonic(),done if state["done"] else start
        class Planner:
            def decision(self,goal,items,history,frame):
                return "tap",next(item for item in items if item.text=="enable")
        return run_goal(device,Source(),Planner(),"finish on DONE","eng",2,30,
                        authorize=True,emit=lambda x:None)

    def test_autonomous_uses_one_final_fresh_capture_not_two(self):
        device=IOSTestDevice(self.url,"test-ios","org.demo.fixture")
        result=self.goal_loop(device)
        self.assertTrue(result["completed"])
        self.assertEqual(result["steps"],1)
        self.assertEqual(len(self.state["gestures"]),1)
        # anchor, final exact guard, post-tap independent image, terminal.
        self.assertEqual(self.state["captures"],4)
        profile=device.timing_report()
        self.assertEqual(profile["screenshot_rpc"]["count"],4)
        self.assertEqual(profile["screenshot_decode"]["count"],4)
        self.assertEqual(profile["tap_rpc"]["count"],1)
        self.assertEqual(profile["foreground_rpc"]["count"],10)
        self.assertEqual(profile["geometry_rpc"]["count"],1)
        self.assertEqual(sum(row["count"] for name,row in profile.items() if name.endswith("_rpc")),16)
        self.assertEqual(profile["verification_native_ocr"]["count"],1)

    def test_final_guard_reobserves_before_input_but_does_not_replay(self):
        self.state["changed_captures"]={2}
        device=IOSTestDevice(self.url,"test-ios","org.demo.fixture")
        result=self.goal_loop(device)
        self.assertTrue(result["completed"])
        self.assertEqual(len(self.state["gestures"]),1)
        self.assertEqual(self.state["captures"],6)

    def test_foreground_switch_during_final_capture_stops(self):
        self.state["switch_foreground_after_capture"]={2}
        device=IOSTestDevice(self.url,"test-ios","org.demo.fixture")
        with self.assertRaisesRegex(RuntimeError,"foreground"):
            self.goal_loop(device)
        self.assertEqual(self.state["gestures"],[])

    def test_deadline_checked_after_final_capture(self):
        device=IOSTestDevice(self.url,"test-ios","org.demo.fixture")
        frame=decode_png(b64decode(self.state["start_png"]))
        with self.assertRaisesRegex(RuntimeError,"deadline"):
            device.act(frame,{"action":"tap","x":500,"y":500},deadline=time.monotonic()-1)
        self.assertEqual(self.state["captures"],1)
        self.assertEqual(self.state["gestures"],[])

    def test_repeated_changed_final_capture_never_taps(self):
        self.state["changed_captures"]={2,4,6}
        device=IOSTestDevice(self.url,"test-ios","org.demo.fixture")
        with self.assertRaisesRegex(RuntimeError,"changed repeatedly"):
            self.goal_loop(device)
        self.assertEqual(self.state["gestures"],[])
        self.assertEqual(self.state["captures"],6)

    def test_ios_lost_tap_response_is_not_retried(self):
        from pocket_dive import GestureDeliveryUnknown
        from unittest.mock import patch
        device=IOSTestDevice(self.url,"test-ios","org.demo.fixture")
        real_request=device.request
        def request(route,*args,**kwargs):
            result=real_request(route,*args,**kwargs)
            if route=="/actions":
                raise TimeoutError("simulated lost input response")
            return result
        with patch.object(device,"request",side_effect=request):
            with self.assertRaises(GestureDeliveryUnknown):
                self.goal_loop(device)
        self.assertEqual(len(self.state["gestures"]),1)


    def exercise_ocr_reuse(self,change_video=False,change_native=False,duplicate_mid=False):
        from autonomous import run_goal
        from pocket_dive import Frame,ocr
        from unittest.mock import patch
        state=self.state
        state["pages_png"]=[state["start_png"],make_png("NEXT",duplicate=duplicate_mid),state["done_png"]]
        state["capture_overrides"]={}
        state["gestures"].clear()
        frames=[decode_png(b64decode(png)) for png in state["pages_png"]]
        mid=frames[1]
        # A one-pixel change outside text must invalidate exact cache reuse
        # without affecting OCR or the independent codec agreement.
        other=Frame(mid.width,mid.height,bytes([mid.rgb[0]^1])+mid.rgb[1:])
        if change_native:
            state["capture_overrides"]={4:b64encode(other.png()).decode(),5:b64encode(other.png()).decode()}
        class Source:
            seq=0
            def next(self,since,seconds):
                self.seq+=1
                index=min(len(state["gestures"]),2)
                image=other if change_video and self.seq==3 else frames[index]
                return self.seq,time.monotonic(),image
        class Planner:
            def decision(self,goal,items,history,frame):
                return "tap",next(item for item in items if item.text in {"enable","next"})
        logs=[]
        device=IOSTestDevice(self.url,"test-ios","org.demo.fixture")
        with patch("autonomous.ocr",wraps=ocr) as recognition, patch("pocket_dive.ocr",wraps=ocr) as target_ocr:
            if duplicate_mid:
                with self.assertRaisesRegex(RuntimeError,"ambiguous"):
                    run_goal(device,Source(),Planner(),"finish on DONE","eng",3,40,
                             authorize=True,emit=logs.append)
                self.assertEqual(len(self.state["gestures"]),1)
                self.assertTrue(any('"ocr_reuse": "decision_video"' in entry for entry in logs))
                return
            result=run_goal(device,Source(),Planner(),"finish on DONE","eng",3,40,
                            authorize=True,emit=logs.append)
        self.assertTrue(result["completed"])
        self.assertEqual(result["steps"],2)
        self.assertEqual(len(self.state["gestures"]),2)
        self.assertEqual(self.state["captures"],7)
        cached=[json.loads(row)["ocr_reuse"] for row in logs if "ocr_reuse" in row]
        expected=([] if change_video else ["decision_video"])+([] if change_native else ["target_native"])
        self.assertEqual(cached,expected)
        self.assertEqual(recognition.call_count,7+int(change_video))
        self.assertEqual(target_ocr.call_count,1+int(change_native))
        # Terminal video/native OCR and both verified post-tap OCRs remain real.
        profile=device.timing_report()
        self.assertEqual(profile["terminal_ocr"]["count"],1)
        self.assertEqual(profile["verification_native_ocr"]["count"],2)
        self.assertEqual(profile["verification_video_ocr"]["count"],2)

    def test_same_source_identical_fresh_frame_reuses_ocr(self):
        self.exercise_ocr_reuse()

    def test_video_pixel_change_requires_fresh_video_ocr_only(self):
        self.exercise_ocr_reuse(change_video=True)

    def test_native_pixel_change_requires_fresh_native_ocr_only(self):
        self.exercise_ocr_reuse(change_native=True)


    def test_cached_duplicate_video_labels_still_refuse_second_tap(self):
        self.exercise_ocr_reuse(duplicate_mid=True)
