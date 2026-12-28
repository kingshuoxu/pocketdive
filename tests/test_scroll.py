"""Independent scroll controls; fixture acceptance runs separately on simulators."""
import unittest
from types import SimpleNamespace
from unittest.mock import patch
from autonomous import Candidate, LocalPlanner, NativeSource, SafeStop, scroll_anchor, scroll_evidence, run_goal
from pocket_dive import IOSTestDevice, InputFrameChanged
from test_autonomous import FakePhone

def screen(*names):
    return [Candidate(i+1,t,500,y) for i,(t,y) in enumerate(zip(names,[120,320,490,660,760,900]))]

class ScrollTest(unittest.TestCase):
    def planner(self):
        p=LocalPlanner("http://127.0.0.1:8080","unused")
        p.prepare("Accent = Coral; finish at SUMMARY")
        return p

    def test_scroll_only_when_target_absent_and_section_unique(self):
        p=self.planner()
        self.assertEqual(scroll_anchor(p,screen("accent","slate","navy")).text,"accent")
        for items in (screen("accent","coral","navy"),screen("accent","coral","coral"),
                      screen("accent","accent","slate","navy"),screen("accent","navy"),
                      screen("other","slate","navy")):
            self.assertIsNone(scroll_anchor(p,items))

    def test_new_content_must_match_position_and_section_in_both_sources(self):
        prior=screen("accent","slate","navy","amber")
        a=prior[0]
        after=screen("accent","navy","amber","coral")
        self.assertEqual(scroll_evidence(a,prior,prior,after,after),"scroll-new-content")
        self.assertIsNone(scroll_evidence(a,prior,prior,screen("accent","slate","navy","coral"),
                                             screen("accent","slate","navy","coral")))
        for bad in (prior,screen("other","navy","amber","coral"),
                    screen("accent","navy","coral","amber"),
                    screen("accent","navy","amber","copper"),
                    screen("accent","accent","amber","coral")):
            self.assertIsNone(scroll_evidence(a,prior,prior,after,bad))

    def test_retained_row_crossing_upper_band_still_verifies(self):
        def row(t,y,x=500): return Candidate(1,t,x,y)
        prior=[row("section",120),row("old",320),row("retained",690)]
        after=[row("section",120),row("retained",225),row("new",540)]
        self.assertEqual(scroll_evidence(prior[0],prior,prior,after,after),"scroll-new-content")
        # Never infer movement if either source has no shared retained row.
        for native_before,native_after in [
            ([prior[0],prior[1]],after),
            (prior,[after[0],row("retained",167),after[2]]),
            (prior,[after[0],row("retained",225,535),after[2]]),
            (prior,[after[0],row("retained",225),row("retained",225),after[2]]),
            (prior,[after[0],row("different",225),after[2]]),
        ]:
            self.assertIsNone(scroll_evidence(prior[0],prior,native_before,after,native_after))

    def test_novel_label_already_seen_in_native_does_not_verify(self):
        prior=screen("section","old","retained")
        before_native=prior+[Candidate(4,"new",500,820)]
        after=screen("section","retained","new")
        self.assertIsNone(scroll_evidence(prior[0],prior,before_native,after,after))

    def run_phone(self,phone,allow=True,budget=10):
        p=self.planner()
        with patch("autonomous.candidates",side_effect=lambda f,l:phone.pages[f]), \
             patch("autonomous.recognize_with_words",side_effect=lambda f,l:(phone.pages[f],phone.pages[f])), \
             patch("autonomous.state_readback_from_words",side_effect=lambda f,words:words), \
             patch("autonomous.codec_agrees",side_effect=lambda a,b:a==b), \
             patch("autonomous.check_lossless_target"), \
             patch.object(p,"_call",side_effect=AssertionError("network fallback")):
            return run_goal(phone,NativeSource(phone),p,"Accent = Coral; finish at SUMMARY","eng",
                            budget,20,authorize=True,require_final_values=True,allow_scroll=allow,emit=lambda x:None)

    def test_scroll_then_tap_then_readback(self):
        phone=FakePhone([screen("accent","slate","navy","amber"),
                         screen("accent","navy","amber","coral"),
                         screen("summary","accent = coral")])
        result=self.run_phone(phone)
        self.assertTrue(result["completed"])
        self.assertEqual(result["scrolls"],1)
        self.assertEqual([a["action"] for a in phone.taps],["swipe","tap"])

    def test_visible_target_never_scrolls(self):
        phone=FakePhone([screen("accent","coral","navy"),screen("summary","accent = coral")])
        self.assertEqual(self.run_phone(phone)["scrolls"],0)
        self.assertEqual([a["action"] for a in phone.taps],["tap"])

    def test_duplicate_target_no_gesture(self):
        phone=FakePhone([screen("accent","coral","coral","navy")])
        with self.assertRaises(SafeStop): self.run_phone(phone)
        self.assertEqual(phone.taps,[])

    def test_opt_in_required(self):
        phone=FakePhone([screen("accent","slate","navy","amber")])
        with self.assertRaises(SafeStop): self.run_phone(phone,allow=False)
        self.assertEqual(phone.taps,[])

    def test_budget_includes_scroll(self):
        phone=FakePhone([screen("accent","slate","navy","amber"),
                         screen("accent","navy","amber","coral"),
                         screen("summary","accent = coral")])
        with self.assertRaisesRegex(SafeStop,"budget"):
            self.run_phone(phone,budget=1)
        self.assertEqual([a["action"] for a in phone.taps],["swipe"])

    def test_unchanged_scroll_is_never_resent(self):
        class NoMovement(FakePhone):
            def act(self,frame,action):
                self.taps.append(action)
        phone=NoMovement([screen("accent","slate","navy","amber")])
        p=self.planner()
        source=NativeSource(phone); source.verification_seconds=.02
        with patch("autonomous.candidates",return_value=phone.pages[0]), \
             patch("autonomous.recognize_with_words",return_value=(phone.pages[0],phone.pages[0])), \
             patch("autonomous.codec_agrees",return_value=True):
            with self.assertRaisesRegex(SafeStop,"not retried"):
                run_goal(phone,source,p,"Accent = Coral; finish at SUMMARY","eng",10,20,
                         authorize=True,require_final_values=True,allow_scroll=True,emit=lambda x:None)
        self.assertEqual([a["action"] for a in phone.taps],["swipe"])

    def test_offset_oracle_is_nonce_bound_and_rejects_duplicate_receipts(self):
        from tools.long_task_acceptance import parse_scroll_offset
        nonce="a"*32
        xml=f'<App><node content-desc="SCROLL OFFSET {nonce} 278"/></App>'
        self.assertEqual(parse_scroll_offset(xml,nonce),278)
        self.assertIsNone(parse_scroll_offset(xml,"b"*32))
        self.assertIsNone(parse_scroll_offset(f'<App><node content-desc="SCROLL OFFSET {nonce} 278"/><node content-desc="SCROLL OFFSET {nonce} 0"/></App>',nonce))
        self.assertEqual(parse_scroll_offset(f'<App><Label name="scroll-offset-{nonce}" label="SCROLL OFFSET 91"/></App>',nonce,ios=True),91)

    def test_ios_scroll_uses_one_touch_trace_and_exact_fresh_guard(self):
        device=IOSTestDevice("http://127.0.0.1:4723","test","com.example.test")
        frame=SimpleNamespace(width=300,height=600)
        action={"action":"swipe","x":500,"y":710,"end_x":500,"end_y":330}
        def response(route,*args,**kw):
            if route=="/window/rect": return {"x":0,"y":0,"width":150,"height":300}
            return None
        with patch.object(device,"request",side_effect=response) as rpc, patch.object(device,"screenshot",return_value=frame):
            with self.assertRaises(ValueError): device.act(frame,action)
            device.act(frame,action,allow_swipe=True)
            calls=[c for c in rpc.call_args_list if c.args[0]=="/actions"]
            self.assertEqual(len(calls),1)
            events=calls[0].args[1]["actions"][0]["actions"]
            self.assertEqual([e["type"] for e in events],["pointerMove","pointerDown","pointerMove","pause","pointerUp"])
            self.assertEqual(events[2]["duration"],850)
            self.assertEqual(events[3]["duration"],160)
        with patch.object(device,"request",side_effect=response) as rpc,patch.object(device,"screenshot",return_value=SimpleNamespace(width=300,height=600,changed=True)):
            with self.assertRaises(InputFrameChanged): device.act(frame,action,allow_swipe=True)
            self.assertFalse(any(c.args[0]=="/actions" for c in rpc.call_args_list))
