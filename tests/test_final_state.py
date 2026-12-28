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
             patch("autonomous.recognize_with_words",side_effect=lambda frame,lang:(phone.pages[frame],phone.pages[frame])), \
             patch("autonomous.state_readback_from_words",side_effect=lambda frame,words:readback if readback is not None else words), \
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

    def test_two_fresh_ocr_invocations_produce_same_real_readback(self):
        import subprocess,time
        from types import SimpleNamespace
        from unittest.mock import Mock
        import autonomous
        from pocket_dive import decode_png
        def render(accent):
            strings=["SUMMARY","Accent = "+accent,"Format = Journal","Language = English"]
            draw=",".join(f"drawtext=fontfile=/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf:text='{s}':fontsize=40:fontcolor=black:x=(w-tw)/2:y={100+i*125}"
                          for i,s in enumerate(strings))
            return decode_png(subprocess.check_output(["ffmpeg","-v","error","-f","lavfi","-i","color=white:size=540x800,"+draw,
                    "-frames:v","1","-threads","1","-c:v","png","-f","image2pipe","-"]))
        good=render("Coral"); wrong=render("Slate")
        class Source:
            seq=0
            def next(self,since,seconds):
                self.seq+=1
                return self.seq,time.monotonic(),good
        for native,expected in ((good,True),(wrong,False)):
            with self.subTest(expected=expected):
                # Compare the original two parsers with their same-word
                # equivalents on independent synthetic source frames.
                for frame in (good,native):
                    items,words=autonomous.recognize_with_words(frame,"eng")
                    self.assertEqual(items,autonomous.candidates(frame,"eng"))
                    self.assertEqual(autonomous.state_readback_from_words(frame,words),
                                     autonomous.state_readback_candidates(frame,"eng"))
                device=SimpleNamespace(assert_foreground=Mock(),screenshot=Mock(return_value=native),act=Mock())
                planner=LocalPlanner("http://127.0.0.1:8080","unused")
                events=[]
                with patch("autonomous.ocr",wraps=autonomous.ocr) as recognize, \
                     patch("autonomous.codec_agrees",return_value=True):
                    args=(device,Source(),planner,"Accent = Coral; Format = Journal; finish at SUMMARY","eng",5,20)
                    if expected:
                        result=run_goal(*args,authorize=True,require_final_values=True,emit=events.append)
                        self.assertTrue(result["completed"])
                        self.assertEqual(result["steps"],0)
                    else:
                        with self.assertRaisesRegex(SafeStop,"readback"):
                            run_goal(*args,authorize=True,require_final_values=True,emit=events.append)
                    self.assertEqual([c.args[0] for c in recognize.call_args_list],[good,native])
                self.assertTrue(any("two-fresh-source-ocr" in e for e in events))
                device.act.assert_not_called()

    def test_raw_words_keep_low_confidence_and_duplicate_rows(self):
        import time
        from types import SimpleNamespace
        from unittest.mock import Mock
        from pocket_dive import Frame
        from autonomous import recognize_with_words,state_readback_from_words
        video=Frame(300,600,bytes(300*600*3))
        native=Frame(300,600,bytes([1])+video.rgb[1:])
        def word(text,x,y,confidence=95):
            return {"text":text,"box":[x,y,30,22],"confidence":confidence}
        good=[word("SUMMARY",100,80),word("Accent",50,220),word("=",100,220),word("Coral",150,220)]
        low=[dict(w,confidence=55) if w["text"]=="=" else w for w in good]
        duplicate=good+[word("Accent",50,330),word("=",100,330),word("Coral",150,330)]
        class Source:
            seq=0
            def next(self,since,seconds):
                self.seq+=1
                return self.seq,time.monotonic(),video
        for raw in (low,duplicate):
            for both in ((good,raw),(raw,good)):
                with self.subTest(both=both):
                    device=SimpleNamespace(assert_foreground=Mock(),screenshot=Mock(return_value=native),act=Mock())
                    planner=LocalPlanner("http://127.0.0.1:8080","unused")
                    with patch("autonomous.ocr",side_effect=both) as recognize,patch("autonomous.codec_agrees",return_value=True):
                        with self.assertRaisesRegex(SafeStop,"readback"):
                            run_goal(device,Source(),planner,"Accent = Coral; finish at SUMMARY","eng",5,20,
                                     authorize=True,require_final_values=True,emit=lambda x:None)
                        self.assertEqual([c.args[0] for c in recognize.call_args_list],[video,native])
                    device.act.assert_not_called()
