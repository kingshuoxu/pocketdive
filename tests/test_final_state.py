"""State read-back tests are independent of dispatch history."""
import unittest
from unittest.mock import patch
from autonomous import Candidate, LocalPlanner, NativeSource, SafeStop, final_state_evidence, run_goal
from test_autonomous import FakePhone

def labels(*texts):
    return [Candidate(i+1,t,400,100+120*i) for i,t in enumerate(texts)]

class FinalStateTest(unittest.TestCase):
    def test_ambiguous_visible_setting_never_falls_through_to_model(self):
        planner=LocalPlanner("http://127.0.0.1:8080","unused")
        planner.prepare("Theme = Dark; finish at SUMMARY")
        for items in (labels("theme","theme","dark"),labels("theme","dark","dark"),labels("theme","light")):
            with patch.object(planner,"_call",side_effect=AssertionError("model fallback")):
                self.assertEqual(planner.decision("",items,[],None),("stop",None))

    def test_independent_exact_value_and_location(self):
        want={"theme":"dark","volume":"quiet"}
        good=labels("summary","theme = dark","volume: quiet")
        self.assertTrue(final_state_evidence(want,good,good))
        for bad in (labels("summary","theme = dark"),
                    labels("summary","theme = dark","volume = loud"),
                    labels("summary","theme = dark","volume = quiet","volume = loud"),
                    labels("summary","theme = dark","volume = quiet","volume = quiet"),
                    labels("summary","volume = quiet","theme = dark")):
            self.assertFalse(final_state_evidence(want,good,bad))
            self.assertFalse(final_state_evidence(want,bad,good))

    def execute(self,phone,readback=None):
        planner=LocalPlanner("http://127.0.0.1:8080","unused")
        with patch("autonomous.candidates",side_effect=lambda frame,lang:phone.pages[frame]), \
             patch("autonomous.state_readback_candidates",side_effect=lambda frame,lang:readback if readback is not None else phone.pages[frame]), \
             patch("autonomous.codec_agrees",side_effect=lambda a,b:a==b), \
             patch("autonomous.check_lossless_target"), \
             patch.object(planner,"_call",side_effect=AssertionError("unexpected model call")):
            return run_goal(phone,NativeSource(phone),planner,
                   "Theme = Dark; Volume = Quiet; finish at SUMMARY","eng",5,20,
                    authorize=True,require_final_values=True,emit=lambda x:None)

    def test_correct_tap_that_did_not_write_must_not_complete(self):
        phone=FakePhone([labels("theme","dark","light"),labels("volume","quiet","loud"),
                         labels("summary","theme = light","volume = quiet","language = english")])
        with self.assertRaisesRegex(SafeStop,"readback"):
            self.execute(phone)
        self.assertEqual(len(phone.taps),2)

    def test_successful_write_and_existing_value_need_no_redundant_tap(self):
        phone=FakePhone([labels("volume","quiet","loud"),
                        labels("summary","theme = dark","volume = quiet","language = english")])
        result=self.execute(phone)
        self.assertTrue(result["completed"])
        self.assertEqual(result["completion_evidence"],"final-state-readback")
        self.assertEqual(len(phone.taps),1)

    def test_terminal_may_repeat_tapped_value_but_readback_must_still_match(self):
        # A real OCR engine can split "Volume = Quiet" into three labels.
        terminal=labels("summary","theme","=","dark","volume","=","quiet")
        for value,completed in (("quiet",True),("loud",False)):
            phone=FakePhone([labels("volume","quiet","loud"),terminal])
            readback=labels("theme = dark","volume = "+value)
            if completed:
                self.assertTrue(self.execute(phone,readback)["completed"])
            else:
                with self.assertRaisesRegex(SafeStop,"readback"):
                    self.execute(phone,readback)
            self.assertEqual(len(phone.taps),1)

    def test_already_correct_finishes_without_touch(self):
        phone=FakePhone([labels("summary","theme = dark","volume = quiet","language = english")])
        self.assertTrue(self.execute(phone)["completed"])
        self.assertFalse(phone.taps)

class StateOracleTest(unittest.TestCase):
    def test_native_oracle_rejects_duplicate_values_and_parses_both_platforms(self):
        from tools.long_task_acceptance import parse_stateful_fields
        self.assertEqual(parse_stateful_fields('<hierarchy><node text="Theme = Dark"/><node text="Language = English"/></hierarchy>'),
                         {"Theme":"Dark","Language":"English"})
        self.assertEqual(parse_stateful_fields('<App><Label name="state-Theme" label="Theme = Dark"/><Label name="other" label="Theme = Light"/></App>',ios=True),
                         {"Theme":"Dark"})
        with self.assertRaises(RuntimeError):
            parse_stateful_fields('<App><node text="Theme = Dark"/><node text="Theme = Light"/></App>')


class RealOCRStateTest(unittest.TestCase):
    def test_split_equals_are_read_with_real_ocr_without_changing_tap_locator(self):
        import subprocess
        from autonomous import state_readback_candidates
        from pocket_dive import decode_png
        strings=["SUMMARY","Theme = Dark","Volume = Quiet","Language = English","TOUCHES 2 WRONG 0"]
        draw=",".join(f"drawtext=fontfile=/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf:text='{s}':fontsize=40:fontcolor=black:x=(w-tw)/2:y={100+i*125}"
                      for i,s in enumerate(strings))
        png=subprocess.check_output(["ffmpeg","-v","error","-f","lavfi","-i","color=white:size=540x800,"+draw,
                       "-frames:v","1","-threads","1","-c:v","png","-f","image2pipe","-"])
        rows=state_readback_candidates(decode_png(png),"eng")
        self.assertTrue(final_state_evidence({"theme":"dark","volume":"quiet"},rows,rows))
        self.assertFalse(final_state_evidence({"theme":"dark","volume":"loud"},rows,rows))
