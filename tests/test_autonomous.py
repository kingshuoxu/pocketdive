import time
import unittest
from unittest.mock import patch
from autonomous import Candidate, NativeSource, SafeStop, parse_decision, run_goal, signature


class FakePhone:
    def __init__(self,pages):
        self.pages=pages
        self.stage=0
        self.taps=[]
        self.delay=0

    def screenshot(self):
        return self.stage

    def assert_foreground(self):
        pass

    def act(self,frame,action):
        assert self.stage==frame
        self.taps.append(action)
        self.stage+=1


class FixturePlanner:
    """Synthetic planner transport, NOT a model result."""
    def decision(self,goal,items,history,frame):
        for item in items:
            if item.text=="summary":
                return "finish", item
        return "tap", items[1]


class AgentTest(unittest.TestCase):
    def execute(self, phone, planner=FixturePlanner(), goal="Configure and finish on SUMMARY",steps=30,authorize=True):
        def candidates(frame,lang):
            return phone.pages[min(frame,len(phone.pages)-1)]
        with patch("autonomous.candidates",side_effect=candidates), \
             patch("autonomous.codec_agrees",side_effect=lambda a,b:a==b), \
             patch("autonomous.check_lossless_target"):
            return run_goal(phone,NativeSource(phone),planner,goal,"eng",steps,20,
                            emit=lambda x:None,authorize=authorize)

    def pages(self,n):
        return [[Candidate(1,f"page {i}",400,200),Candidate(2,f"choice {i}",400,400),
                 Candidate(3,f"decoy {i}",400,700)] for i in range(n)]+[[Candidate(1,"summary",400,200)]]

    def test_twelve_observed_states(self):
        phone=FakePhone(self.pages(12))
        result=self.execute(phone)
        self.assertEqual(result["steps"],12)
        self.assertTrue(result["completed"])
        self.assertEqual(len(result["history"]),12)
        self.assertEqual(len(phone.taps),12)

    def test_dry_run_never_clicks(self):
        phone=FakePhone(self.pages(2))
        self.assertEqual(self.execute(phone,authorize=False)["steps"],0)
        self.assertFalse(phone.taps)

    def test_unknown_label(self):
        with self.assertRaises(SafeStop):
            parse_decision({"action":"tap","id":999},self.pages(2)[0])
        with self.assertRaises(SafeStop):
            parse_decision({"action":"tap","id":2,"x":100},self.pages(2)[0])

    def test_unrequested_finish(self):
        phone=FakePhone([[Candidate(1,"summary",400,200)]])
        with self.assertRaisesRegex(SafeStop,"not requested"):
            self.execute(phone,goal="Find the settings")
        self.assertFalse(phone.taps)

    def test_duplicate_refusal(self):
        phone=FakePhone([[Candidate(1,"header",400,200),Candidate(2,"same",300,400),
                          Candidate(3,"same",700,700)]])
        with self.assertRaisesRegex(SafeStop,"ambiguous"):
            self.execute(phone)
        self.assertFalse(phone.taps)

    def test_budget_is_a_hard_limit(self):
        phone=FakePhone(self.pages(4))
        with self.assertRaisesRegex(SafeStop,"budget"):
            self.execute(phone,steps=2)
        self.assertEqual(len(phone.taps),2)

    def test_uncertain_dispatch_never_retries(self):
        from pocket_dive import GestureDeliveryUnknown
        class Uncertain(FakePhone):
            def act(self,frame,action):
                self.taps.append(action)
                raise GestureDeliveryUnknown("delivery unknown")
        phone=Uncertain(self.pages(2))
        with self.assertRaises(GestureDeliveryUnknown):
            self.execute(phone)
        self.assertEqual(len(phone.taps),1)

    def test_screen_change_before_dispatch_is_never_clicked(self):
        class Changing(FakePhone):
            def screenshot(self):
                self.stage += 1
                return self.stage
        phone=Changing(self.pages(15))
        with self.assertRaisesRegex(SafeStop,"changes"):
            self.execute(phone)
        self.assertEqual(len(phone.taps),0)
