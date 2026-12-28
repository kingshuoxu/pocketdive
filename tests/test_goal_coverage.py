"""Independent text-only coverage and controller safety regressions."""
import hashlib
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from autonomous import (Candidate, ContractPlanner, LocalPlanner, NativeSource,
                        SafeStop, compile_operator_goal, run_goal, validate_contract)
from test_autonomous import FakePhone

CASES=json.loads((Path(__file__).parent/"planning/holdout-v1.json").read_text())
def packet(criteria):
    return {"criteria":[{"subject":k,"value":v} for k,v in criteria.items()]}


class GoalCoverageTest(unittest.TestCase):
    def test_frozen_independent_corpus(self):
        for case in CASES:
            with self.subTest(case=case["id"]):
                if case["expected"] is None:
                    with self.assertRaises(SafeStop): compile_operator_goal(case["goal"])
                    with self.assertRaises(SafeStop): validate_contract(packet({}),case["goal"])
                else:
                    self.assertEqual(compile_operator_goal(case["goal"])[0],case["expected"])
                    self.assertEqual(validate_contract(packet(case["expected"]),case["goal"]),case["expected"])

    def test_every_single_omission_and_wrong_value_is_rejected(self):
        for case in CASES:
            expected=case["expected"]
            if not expected:
                continue
            for subject,value in expected.items():
                with self.subTest(case=case["id"],subject=subject):
                    omitted=dict(expected); del omitted[subject]
                    with self.assertRaises(SafeStop): validate_contract(packet(omitted),case["goal"])
                    wrong=dict(expected); wrong[subject]="unrequested"
                    with self.assertRaises(SafeStop): validate_contract(packet(wrong),case["goal"])
                    with self.assertRaises(SafeStop): validate_contract(packet({**expected,"extra":"unrequested"}),case["goal"])

    def test_frozen_mobile_goal_exact_vs_independent_receipts(self):
        for name in ("holdout-v1.json","holdout-v2.json"):
            for case in json.loads((Path(__file__).parent/"long"/name).read_text()):
                with self.subTest(case=case["id"]):
                    expected={p["title"].casefold():p["correct"].casefold() for p in case["pages"]}
                    self.assertEqual(compile_operator_goal(case["goal"]),(expected,"summary"))

    def test_incomplete_precompiled_contract_cannot_touch_or_finish(self):
        goal="Set Theme to Dark; set Volume to Quiet; finish on SUMMARY"
        p=packet({"theme":"dark"})
        p.update(schema=1,goal_sha256=hashlib.sha256(goal.encode()).hexdigest())
        with tempfile.TemporaryDirectory() as tmp:
            path=Path(tmp)/"partial.json";path.write_text(json.dumps(p))
            phone=FakePhone([[Candidate(1,"summary",400,200)]])
            with self.assertRaisesRegex(SafeStop,"omits"):
                run_goal(phone,NativeSource(phone),ContractPlanner(path),goal,"eng",5,20,authorize=True)
            self.assertEqual(phone.taps,[])

    def test_model_wrong_or_missing_assignment_fails_before_input(self):
        goal="Theme = Dark; Volume = Quiet; finish on SUMMARY"
        for proposed in ({"theme":"dark"},{"theme":"quiet","volume":"dark"},{}):
            planner=LocalPlanner("http://127.0.0.1:8080","unused",require_model_plan=True)
            phone=FakePhone([])
            with patch.object(planner,"propose_contract",return_value=packet(proposed)):
                with self.assertRaises(SafeStop):
                    run_goal(phone,NativeSource(phone),planner,goal,"eng",5,20,authorize=True)
            self.assertEqual(phone.taps,[])

    def test_compiler_no_model_dependency_for_supported_goals(self):
        planner=LocalPlanner("http://127.0.0.1:8080","unused")
        with patch.object(planner,"_call",side_effect=AssertionError("network called")):
            planner.prepare("Set Paper to Legal; Use Blue for Accent; finish at SUMMARY")
            self.assertEqual(planner.criteria,{"paper":"legal","accent":"blue"})
            self.assertEqual(planner.calls,0)

    def test_conflicting_terminal_override_rejected(self):
        planner=LocalPlanner("http://127.0.0.1:8080","unused")
        phone=FakePhone([])
        with self.assertRaisesRegex(SafeStop,"conflicts"):
            run_goal(phone,NativeSource(phone),planner,"Theme = Dark; finish at SUMMARY","eng",5,20,
                     done_label="Different",authorize=True)
        self.assertEqual(phone.taps,[])

    def test_unsupported_goal_never_calls_model_or_taps(self):
        planner=LocalPlanner("http://127.0.0.1:8080","unused")
        phone=FakePhone([])
        with patch.object(planner,"_call",side_effect=AssertionError("network called")):
            with self.assertRaises(SafeStop):
                run_goal(phone,NativeSource(phone),planner,"Theme = Dark; open contacts; finish at SUMMARY",
                         "eng",5,20,authorize=True)
        self.assertEqual(phone.taps,[])

    def test_terminal_seen_after_partial_execution_cannot_finish(self):
        goal="Theme = Dark; Volume = Quiet; finish at SUMMARY"
        planner=LocalPlanner("http://127.0.0.1:8080","unused")
        phone=FakePhone([[Candidate(1,"theme",400,100),Candidate(2,"dark",400,400)],
                         [Candidate(1,"summary",400,200)]])
        with patch("autonomous.candidates",side_effect=lambda frame,lang:phone.pages[frame]), \
             patch("autonomous.codec_agrees",side_effect=lambda a,b:a==b), \
             patch("autonomous.check_lossless_target"):
            with self.assertRaisesRegex(SafeStop,"remain unverified"):
                run_goal(phone,NativeSource(phone),planner,goal,"eng",5,20,authorize=True,emit=lambda x:None)
        self.assertEqual(len(phone.taps),1)
