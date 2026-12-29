"""Fast native captures retain pixel equality, deadlines and model attribution."""
import time
import base64
import json
import unittest
from unittest.mock import patch

import cv2
import numpy as np

from autonomous import Candidate, LocalPlanner, NativeSource, SafeStop, fresh
from pocket_dive import Frame, IOSTestDevice, decode_png


def device():
    return IOSTestDevice("http://127.0.0.1:4723", "work", "org.test.fixture")


class CaptureTest(unittest.TestCase):
    def test_process_decode_matches_rgb_and_refuses_alpha(self):
        frame = Frame(16,16,bytes(range(256))*3)
        self.assertEqual(frame,decode_png(frame.png(),in_process=True))
        bgr = np.frombuffer(frame.rgb,np.uint8).reshape((16,16,3))[:,:,::-1]
        opaque = cv2.cvtColor(bgr,cv2.COLOR_BGR2BGRA)
        def decode():
            return decode_png(cv2.imencode(".png",opaque)[1].tobytes(),in_process=True)
        self.assertEqual(frame,decode())
        opaque[3,3,3] = 200
        with self.assertRaises(ValueError):
            decode()

    def test_age_includes_all_work_after_request_begins(self):
        d = device()
        events = []
        def request(path, **kw):
            events.append(path)
            return base64.b64encode(b"png").decode()
        with patch.object(d,"assert_foreground",side_effect=lambda:events.append("check")), \
             patch.object(d,"request",side_effect=request), \
             patch.object(d,"timed",side_effect=lambda phase,fn:fn()), \
             patch("pocket_dive.time.monotonic",side_effect=lambda:events.append("clock") or 7), \
             patch("pocket_dive.decode_png",side_effect=lambda *a,**kw:events.append("decode") or "rgb"):
            self.assertEqual(NativeSource(d).next(0,10),(1,7,"rgb"))
        self.assertEqual(events, ["check","clock","/screenshot","decode","check"])

    def test_only_one_new_screenshot_can_replace_an_expired_observation(self):
        d = device()
        for age in (2,4):
            with patch.object(d,"timed_screenshot",side_effect=[(20,"old"),(30-age,"next")]) as read, \
                 patch("autonomous.time.monotonic",return_value=30),patch.object(d,"act") as send:
                if age <= 3:
                    self.assertEqual(fresh(NativeSource(d)),(2,"next"))
                else:
                    with self.assertRaisesRegex(SafeStop,"not fresh"):
                        fresh(NativeSource(d))
                self.assertEqual(read.call_count,2)
                send.assert_not_called()

    def test_resumption_has_one_choice_with_context_no_edge_replay(self):
        p=LocalPlanner("http://127.0.0.1:8080/v1","local",model_actions=True)
        p.prepare("Width = Wide; Length = Long; finish on Details")
        def screen(*labels):
            return [Candidate(i+1,t,400,150+i*130) for i,t in enumerate(labels)]
        home,away=screen("menu","alpha","beta","gamma"),screen("unavailable","back")
        p.actions.record(p,home,home[1],away,away)
        p.actions.record(p,away,away[1],home,home)
        for choice in ("beta","alpha",""):
            with patch.object(p,"_call",return_value={"choice":choice}) as ask:
                if choice=="beta":
                    self.assertEqual(p.actions.choose(p,home),("tap",home[2]))
                else:
                    with self.assertRaises(SafeStop):
                        p.actions.choose(p,home)
                self.assertEqual(ask.call_count,1)
                self.assertEqual(ask.call_args.kwargs["choices"],["beta","gamma"])
                self.assertEqual(json.loads(ask.call_args.args[1])["unavailable"],["alpha"])

    def test_native_pair_reuse_is_per_source_and_never_confirms_a_terminal(self):
        from autonomous import run_goal
        goal = "Width = Wide; Length = Long; finish on Details"
        pages = [["width","wide","thin"], ["length","short","long"],
                 ["details","width:wide","length:long"]]

        for drift in (None, 5, 6):
            p=LocalPlanner("http://127.0.0.1:8080/v1","local",model_actions=True)
            d=device()
            taps, reads, captures, logs = [], [], [], []
            def grab():
                captures.append(len(taps))
                return Frame(1000,1000,bytes([len(taps),int(len(captures)==drift)]))
            def act(frame, action, **kwargs):
                taps.append(action)
            def words(frame, lang):
                i=frame.rgb[0]
                reads.append(i)
                return [dict(text=t,confidence=96,box=[450,150+j*140,100,20])
                        for j,t in enumerate(pages[i])]
            def decide(*args,**kwargs):
                p.calls+=1
                return {"choice": ["wide","long"][len(taps)]}
            with patch.object(d,"assert_foreground"),patch.object(d,"timed_screenshot",side_effect=lambda:(time.monotonic(),grab())), \
                 patch.object(d,"act",side_effect=act),patch.object(p,"_call",side_effect=decide), \
                 patch("autonomous.ocr",side_effect=words),patch("pocket_dive.has_visual_twin",return_value=False), \
                 patch("autonomous.codec_agrees",return_value=True):
                result=run_goal(d, NativeSource(d), p, goal, "eng", 3, 30, authorize=True,
                                require_final_values=True, read_persisted=lambda _:{"width":"wide","length":"long"},
                                emit=lambda x:logs.append(json.loads(x)))
            self.assertTrue(result["completed"])
            self.assertEqual(len(taps),2)
            self.assertEqual(captures,[0,0,1,1,1,1,2,2,2,2])
            self.assertEqual(reads.count(2),4)
            self.assertEqual(reads.count(1),2+int(drift is not None))
            self.assertEqual([x["ocr_reuse"] for x in logs if "ocr_reuse" in x],
                             ([] if drift==5 else ["decision_video"])+([] if drift==6 else ["action_native"]))

    def test_independent_parallel_read_cannot_hide_a_failed_native_check(self):
        import threading
        import subprocess
        from autonomous import run_goal
        p=LocalPlanner("http://127.0.0.1:8080/v1","local",model_actions=True)
        d=device()
        grabs, taps = [], []
        both=threading.Barrier(2,timeout=4)
        def capture():
            grabs.append(len(taps))
            return time.monotonic(), Frame(10,10,bytes([len(grabs)]))
        def recognize(frame, language):
            if frame.rgb[0] > 2:
                both.wait()
                if frame.rgb[0] == 4:
                    raise RuntimeError("conflicting native label")
                raise subprocess.TimeoutExpired(["tesseract"],12)
            return [dict(text=t,confidence=96,box=[4,1+2*j,2,1])
                    for j,t in enumerate(["shade","red","blue"])]
        with patch.object(d,"assert_foreground"),patch.object(d,"timed_screenshot",side_effect=capture), \
             patch.object(d,"act",side_effect=lambda *a,**kw:taps.append(1)), \
             patch.object(p,"_call",return_value={"choice":"red"}),patch("autonomous.ocr",side_effect=recognize), \
             patch("autonomous.codec_agrees",return_value=True),patch("autonomous.check_lossless_target"):
            with self.assertRaisesRegex(RuntimeError, "conflicting native label"):
                run_goal(d, NativeSource(d), p, "Shade = Red; finish on Result", "eng",
                         3,30,authorize=True,require_final_values=True,emit=lambda message:None)
        self.assertEqual(grabs,[0,0,1,1])
        self.assertEqual(taps,[1])
        self.assertFalse(p.actions.steps)
