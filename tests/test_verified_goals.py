"""Durability, navigation and independent regression oracles."""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import time
import unittest
from unittest.mock import Mock, patch

from autonomous import Candidate, LocalPlanner, NativeSource, SafeStop, compile_operator_goal, run_goal
from goal_controls import choose_setting
from persistence import confirm, pipe_reader
from tools.vehicle_acceptance import observations

FIXTURE = Path(__file__).parent / "vehicles"


def labels(*names):
    return [Candidate(i+1, text, 230, 100+120*i) for i, text in enumerate(names)]


class IndependentGoalTests(unittest.TestCase):
    def test_frozen_vehicle_requests(self):
        for name, digest in {
            "vehicles-v1.json":"116272469c08634183e0e2ad59d8958de1d156fe42a3aab2585a35788925be30",
            "scenarios.json":"1a2d7de099d06e27ac074d361dbdc3d44bf2095a171c4dcc489e035cb584402b",
            "choices.json":"280fa9ea27569befcb0bf44de0a44f23d2a362c76fcbd60f930387c624a41ed1",
        }.items():
            self.assertEqual(hashlib.sha256((FIXTURE/name).read_bytes()).hexdigest(), digest)
        for row in json.loads((FIXTURE/"vehicles-v1.json").read_text()):
            with self.subTest(case=row["id"]):
                if row["expected"] is None:
                    phone = Mock(spec=["assert_foreground", "screenshot", "act"])
                    planner = LocalPlanner("http://127.0.0.1:8080", "unused", require_model_plan=True)
                    with patch.object(planner, "_call", side_effect=AssertionError), self.assertRaises(SafeStop):
                        run_goal(phone, None, planner, row["goal"], "eng", 6, 10, authorize=True)
                    self.assertEqual(phone.mock_calls, [])
                else:
                    self.assertEqual(compile_operator_goal(row["goal"]), (row["expected"],row["terminal"]))

    def test_multi_field_requires_clear_unambiguous_groups(self):
        goal = {"shape":"circle","color":"red"}
        valid = labels("color","red","blue","shape","square","circle")
        self.assertEqual(choose_setting(goal,set(),valid), valid[1])
        self.assertEqual(choose_setting(goal,{"color"},valid), valid[-1])
        for bad in (labels("color","circle","shape","red"),
                    labels("color","shape","red","circle"),
                    labels("color","red","shape","circle","red"),
                    labels("color","red","shape","shape","circle"),
                    labels("color","blue","shape","circle"),
                    valid[:-1]+[Candidate(6,"circle",900,700)]):
            self.assertIsNone(choose_setting(goal,set(),bad))
        self.assertIsNone(choose_setting({"alpha":"none","beta":"none"},set(),
                                         labels("alpha","none","beta","other")))

    def test_entry_is_terminal_scoped_and_duplicate_protected(self):
        planner = LocalPlanner("http://127.0.0.1:8080", "unused")
        planner.prepare("Price = Low. Finish on Results.")
        visible = labels("market","filters","favorites")
        with patch.object(planner, "_call", side_effect=AssertionError):
            self.assertEqual(planner.decision("",visible,[],None),("tap",visible[1]))
            for bad in (labels("market","filters","filter"), labels("market","filters","filters"),
                        labels("filters","buttons"), labels("market","low","filters")):
                self.assertEqual(planner.decision("",bad,[],None),("stop",None))

    def test_native_disagreement_never_dispatches(self):
        phone = Mock(spec=["assert_foreground", "screenshot", "act"])
        phone.screenshot.return_value = "native"
        planner = LocalPlanner("http://127.0.0.1:8080", "unused")
        for first, second in [
            (labels("menu","filter"), labels("menu","filter","filters")),
            (labels("shape","circle","color","red"),labels("shape","circle","other","red")),
            (labels("shape","circle","color","red"),labels("color","circle","shape","red"))
        ]:
            with patch("autonomous.recognize_with_words", side_effect=[(first,[]),(second,[])]), \
                    patch("autonomous.codec_agrees",return_value=True), \
                    self.assertRaisesRegex(SafeStop,"anchored"):
                run_goal(phone,NativeSource(phone),planner,"Shape = Circle; Color = Red; finish at Results",
                         "eng",4,20,authorize=True,require_final_values=True,emit=lambda _:None)
            phone.act.assert_not_called()


class PersistenceTests(unittest.TestCase):
    def check(self, reader):
        return confirm({"completed":True,"completion_evidence":"final-state-readback"},
                       {"theme":"dark","volume":"quiet"},reader,time.monotonic()+1)

    def test_only_full_independent_match_elevates_success(self):
        result = self.check(lambda _:{"Theme":"Dark","Volume":"Quiet","Language":"English"})
        self.assertTrue(result["completed"])
        self.assertTrue(result["persistence_verified"])
        self.assertEqual(result["completion_evidence"],"persisted-state-readback")
        for invalid in ({}, {"theme":"dark"}, {"theme":"dark","volume":"loud"},
                        {"Theme":"Dark","theme":"light","volume":"quiet"}, True, None,
                        {"theme":"dark","volume":True}):
            reader = Mock(return_value=invalid)
            result = self.check(reader)
            reader.assert_called_once()
            self.assertFalse(result["completed"])
            self.assertFalse(result["persistence_verified"])
        failed = self.check(Mock(side_effect=TimeoutError("sensitive-oracle-output")))
        self.assertNotIn("sensitive-oracle-output",str(failed))
        self.assertFalse(failed["completed"])

    def test_pipe_requires_exact_fresh_challenge_and_unique_fields(self):
        for mode in ("ok","stale","duplicate","truncated","trailing","silent"):
            r,w = os.pipe()
            def respond(event):
                request = json.loads(event)
                self.assertEqual(set(request),{"persistence_request"})
                nonce = request["persistence_request"] if mode != "stale" else "old"
                text = json.dumps({"challenge":nonce,"fields":{"theme":"dark","volume":"quiet"}})
                if mode == "duplicate":
                    text = text.replace('"theme":', '"theme":"light","theme":')
                if mode == "silent":
                    return
                if mode == "trailing":
                    text += "\ntrailing-bytes"
                os.write(w,(text+"\n").encode() if mode!="truncated" else text.encode())
            try:
                result = confirm({"completed":True},{"theme":"dark","volume":"quiet"},
                                 pipe_reader(r,respond),time.monotonic()+0.2)
                self.assertEqual(result["completed"],mode=="ok")
            finally:
                os.close(w)
                os.close(r)

    def test_unverified_mode_refused_before_device(self):
        phone = Mock(spec=["assert_foreground", "screenshot", "act"])
        planner = LocalPlanner("http://127.0.0.1:8080","unused")
        for authorized,strict,goal in ((True,False,"Theme = Dark; finish on Results"),
                                       (False,True,"Theme = Dark; finish on Results"),
                                       (True,True,"Finish on Results")):
            with self.assertRaisesRegex(SafeStop,"persistence"):
                run_goal(phone, None, planner, goal, "eng",4,10,authorize=authorized,
                         require_final_values=strict,read_persisted=Mock())
        self.assertEqual(phone.mock_calls, [])

    def test_audit_binds_only_one_reopen_to_current_trial(self):
        line = "I MarketCheck: fresh REOPEN fuel=Electric sort=Price\n"
        self.assertEqual(observations(line,"fresh")[0],{"fuel":"Electric","sort":"Price"})
        for log in ("", line+line, line.replace("fresh","older"), line.replace("sort=","")):
            with self.assertRaises(ValueError):
                observations(log,"fresh")


class NativeAgeTests(unittest.TestCase):
    def test_capture_age_includes_both_decode_and_postflight(self):
        import pocket_dive
        device = pocket_dive.Android("emulator-5554","com.example.pocketdive")
        events = []
        with patch.object(device, "assert_foreground", side_effect=lambda:events.append("focus")), \
                patch("pocket_dive.time.monotonic", side_effect=lambda:events.append("timestamp") or 12), \
                patch("pocket_dive.subprocess.run", side_effect=lambda *a,**kw:events.append("capture") or Mock(stdout=b"png")), \
                patch("pocket_dive.decode_png", side_effect=lambda _:events.append("decode") or "pixels"):
            self.assertEqual(NativeSource(device).next(0,5),(1,12,"pixels"))
        self.assertEqual(events,["focus","timestamp","capture","decode","focus"])

    def test_only_fresh_reacquired_pixels_can_pass(self):
        from autonomous import fresh
        from pocket_dive import Android
        for second in (96,99):
            device = Android("emulator-5554","com.example.pocketdive")
            with patch.object(device,"timed_screenshot",side_effect=[(90,"stale"),(second,"second")]) as grab, \
                    patch("autonomous.time.monotonic",return_value=100), patch.object(device,"act") as act:
                source=NativeSource(device)
                if second==96:
                    with self.assertRaisesRegex(SafeStop,"not fresh"):
                        fresh(source)
                else:
                    self.assertEqual(fresh(source),(2,"second"))
                self.assertEqual(grab.call_count,2)
                act.assert_not_called()

    def test_missing_verifier_refused(self):
        from persistence import ready_pipe
        with open(os.devnull,"rb") as f:
            self.assertFalse(ready_pipe(f))
        r,w=os.pipe()
        with os.fdopen(r,"rb") as source, os.fdopen(w,"wb") as sink:
            self.assertTrue(ready_pipe(source))
            sink.write(b"stale reply\n")
            sink.flush()
            self.assertFalse(ready_pipe(source))


class NavigationGuards(unittest.TestCase):
    def test_risky_model_selection_never_becomes_an_action(self):
        planner = LocalPlanner("http://127.0.0.1:8080","unused")
        planner.prepare("Shade = Red; finish at Results")
        with patch.object(planner,"_call",return_value={"action":"tap","id":1}):
            for target in ("pay","buy now","approve","delete","send","确认购买","允许","授权","支付订金"):
                with self.subTest(target=target),self.assertRaisesRegex(SafeStop,"unsafe"):
                    planner.decision("",labels(target,"catalog"),[],None)

    def test_missing_heading_or_value_above_header(self):
        for seen in (labels("electric","fuel","price"),labels("fuel","electric","price"),
                     labels("electric","fuel")):
            self.assertIsNone(choose_setting({"fuel":"electric","sort":"price"}, set(), seen))

    def test_extra_reply_across_read_boundary(self):
        r,w = os.pipe()
        def reply(event):
            nonce = json.loads(event)["persistence_request"]
            line = json.dumps({"challenge":nonce,"fields":{"color":"red"}})
            os.write(w,line.ljust(4095).encode()+b"\n{}\n")
        try:
            result=confirm({"completed":True},{"color":"red"},pipe_reader(r,reply),time.monotonic()+1)
            self.assertFalse(result["completed"])
        finally:
            os.close(r)
            os.close(w)
