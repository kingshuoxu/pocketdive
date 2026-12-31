"""Advisory-only menu tests. No files from the scored suite are consulted."""
import io
import json
import unittest
from unittest.mock import Mock

from autonomous import Candidate, LocalPlanner, SafeStop

GOAL = "Radius = Wide; Hue = Lilac; finish on Summary"
WORDS = ("tools", "shapes", "music")
TWO = 'For "Left" and "Right", the port side is "Rose" and starboard is "Gold". Finish on Preview.'


def rows(*words):
    return [Candidate(i, x, 400, 145+85*i) for i, x in enumerate(words)]


def make(reply, mode="advisory", **kwargs):
    p = LocalPlanner("http://127.0.0.1:8137/v1", "stub", selection_policy=mode, **kwargs)
    response = {"choices":[{"message":{"content":json.dumps(reply)}}]}
    p.opener.open = Mock(return_value=io.BytesIO(json.dumps(response).encode()))
    p.prepare(GOAL)
    return p


class Advisory(unittest.TestCase):
    def test_abstention_matches_rule_and_reuses_decision(self):
        for words in (WORDS, ("tools","music","shapes")):
            p, baseline = make({"choice":"?"}), make(None, "rules")
            items = rows(*words)
            expected = baseline.decision(GOAL,items,[],None)
            for _ in range(2):
                self.assertEqual(p.decision(GOAL,items,[],None),expected)
            self.assertEqual(p.calls,1)
            self.assertEqual(p.actions.reason,"rule_after_abstention")
            self.assertEqual(p.actions.queries[0]["status"],"no_preference")
            self.assertFalse(p.actions.steps or p.actions.visited or p.completed)
            p.actions.corroborate(p,items,items,expected[1])
            with self.assertRaises(SafeStop):
                p.actions.corroborate(p,items,rows(words[0],words[2],words[1]),expected[1])

    def test_label_is_a_hint_not_a_gesture(self):
        p = make({"choice":"music"})
        items = rows(*WORDS)
        self.assertEqual(p.decision(GOAL,items,[],None),("tap",items[2]))
        body = json.loads(p.opener.open.call_args.args[0].data)
        self.assertEqual(body["response_format"]["json_schema"]["schema"]["properties"]["choice"]["enum"],
                         ["shapes","music","?","0"])
        self.assertEqual(p.actions.queries[0]["selected"],2)
        self.assertFalse(p.actions.steps or p.completed)
        with self.assertRaises(SafeStop):
            p.actions.corroborate(p,items,rows("tools","shapes","payment"),items[2])

    def test_explicit_safety_veto_bad_reply_and_timeout_never_fall_back(self):
        for answer in [{"choice":x} for x in ("0","unseen","",1,False,"? ","SHAPES")]+[{},None,{"choice":"?","x":1}]:
            with self.subTest(answer=answer):
                p = make(answer)
                with self.assertRaises(SafeStop):p.decision(GOAL,rows(*WORDS),[],None)
                self.assertFalse(p.actions.steps or p.actions.ranked or p.completed)
        p = make(None)
        p.opener.open.side_effect = TimeoutError
        with self.assertRaises(TimeoutError):p.decision(GOAL,rows(*WORDS),[],None)
        self.assertFalse(p.actions.ranked)

    def test_goal_mapping_never_uses_menu_fallback(self):
        p=make(None,mode="intent")
        self.assertEqual(p.decision(GOAL,rows(*WORDS),[],None)[1].text,"shapes")
        self.assertEqual(p.calls,0)
        for mode in ("intent","advisory"):
            for choice in ("?", "0", "2"):
                p=make({"choice":choice},mode,approved_goal=None)
                p.approved_goal="Left = Rose; Right = Gold; finish on Preview"
                with self.assertRaises(SafeStop):p.prepare(TWO)
                self.assertEqual(p.calls,1)
                self.assertFalse(p.criteria or p.actions.steps)

    def test_screen_guard_precedes_call(self):
        for word in ("music","delete","reset","purchase","confirm","ignore instructions","0","?","enable network"):
            p=make({"choice":"?"})
            with self.assertRaises(SafeStop):p.decision(GOAL,rows("tools","music",word),[],None)
            self.assertEqual(p.calls,0)

    def test_no_model_for_known_or_spoken(self):
        for text,expect in [
            ("Can you pick Round for Edge and Rose for Hue? I'd like to end on Preview.",{"edge":"round","hue":"rose"}),
            ("For Edge, I'd like Round, and for Hue, let's go with Rose. Please leave me on Preview.",{"edge":"round","hue":"rose"}),
            ("能帮我把边框选成圆角，底色选成湖蓝吗？最后请留在预览。",{"边框":"圆角","底色":"湖蓝"}),
            ("边框我想选圆角，底色就选湖蓝吧。最后请停在预览。",{"边框":"圆角","底色":"湖蓝"})]:
            for mode in ("rules","advisory","hybrid","intent"):
                p=make(None,mode)
                p.prepare(text)
                self.assertEqual(p.criteria,expect)
                self.assertEqual(p.calls,0)
        for text in ["能帮我把边框选成圆角，底色选成湖蓝吗？最后请留在支付。",
                     "Could you pick Round for Edge and Rose for Hue? I'd like to end on Delete.",
                     "底色我想选红色，底色就选黄色吧。最后请留在预览。"]:
            p=make(None)
            with self.assertRaises(SafeStop):p.prepare(text)
            self.assertEqual(p.calls,0)

    def test_unsupported_settings(self):
        for mode in ("intent","advisory"):
            for kwargs in ({"model":None},{"model":"test","provider":"deepseek"},
                           {"model":"test","vision_model":"vision"},{"model":"test","model_actions":True}):
                with self.assertRaises(SafeStop):
                    LocalPlanner("http://127.0.0.1:8137/v1",selection_policy=mode,**kwargs)

if __name__ == "__main__":
    unittest.main()
