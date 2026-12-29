"""Natural-language conjunctions must still account for all operator intent."""
import unittest
from unittest.mock import Mock, patch

from autonomous import (LocalPlanner, NativeSource, SafeStop, compile_operator_goal,
                        run_goal, validate_contract)


class ExtendedSpokenTest(unittest.TestCase):
    def test_shared_verb_keeps_both_explicit_relations_and_direction(self):
        expected = ({"ink": "sky blue", "line weight": "thin"}, "sketch")
        for goal in (
            "I’d like Sky blue for Ink and Thin for Line weight. Please finish on Sketch.",
            "Please choose Sky blue for Ink and Thin for Line weight, then finish on Sketch.",
            "Please set Ink to Sky blue and Line weight to Thin, then stop at Sketch.",
            "I would like Sky blue for Ink. I want Thin for Line weight. Please end on Sketch.",
        ):
            with self.subTest(goal=goal):
                self.assertEqual(compile_operator_goal(goal), expected)

    def test_chinese_mixed_assignment_operators_and_title(self):
        for goal in (
            "请把墨水设为蓝色，线条选细线，最后停在选项页。",
            "墨水我想选蓝色，线条用细线，最后停在选项页。",
            "墨水我想用蓝色，线条选细线就好，最后停在选项页。",
            "麻烦把墨水换成蓝色，线条选细线就行，最后停在选项页。",
        ):
            with self.subTest(goal=goal):
                self.assertEqual(compile_operator_goal(goal), ({"墨水": "蓝色", "线条": "细线"}, "选项页"))
        self.assertEqual(compile_operator_goal("请把墨水设为蓝色，把线条设为细线，最后停在选题表。"),
                         ({"墨水": "蓝色", "线条": "细线"}, "选题表"))

    def test_model_may_not_drop_or_invent_a_conjunct(self):
        goal = "Please set Ink to Blue and Brush to Flat, then finish on Drawing."
        pairs = [{"subject": "Ink", "value": "Blue"}, {"subject": "Brush", "value": "Flat"}]
        self.assertEqual(validate_contract({"criteria": pairs[::-1]}, goal), {"ink": "blue", "brush": "flat"})
        for fields in (pairs[1:], pairs[:1], pairs * 2, pairs + [{"subject": "Tip", "value": "Dry"}]):
            with self.assertRaises(SafeStop):
                validate_contract({"criteria": fields}, goal)

    def test_unbound_or_unsafe_clauses_never_reach_planner_or_device(self):
        for goal in (
            "Set Ink to Blue and Brush to Flat; finish on Drawing.",
            "Please set Ink to Blue and Brush to Flat; finish on Drawing.",
            "Please set Ink to Blue and Brush to Flat.",
            "Please set Ink to Blue and Brush. Finish on Drawing.",
            "Please choose Round for Tip and Brush to Thin. End on Drawing.",
            "I want Blue for Ink and Green for Ink. Please finish on Drawing.",
            "I'd like Blue for Ink and Green for Brush, then please finish on Green.",
            "Please set Ink to Blue and Brush to Thin and click Save. End on Drawing.",
            "Please set Ink to Blue and Brush to Thin if available. End on Drawing.",
            "Please set Ink to Blue and Brush to Thin. End on Drawing then launch Settings.",
            "Please set Ink to Blue and Brush to Thin. End on Drawing. End at Home.",
            "Please set Ink to Blue and Brush to Thin. End on Drawing. Extra text.",
            "线条用细线，最后停在图册。",
            "墨水我想选蓝色，线条用细线用粗线，最后停在图册。",
            "墨水我想选蓝色，线条选细线用粗线，最后停在图册。",
            "墨水我想选蓝色，线条用细线选粗线，最后停在图册。",
            "墨水我想选蓝色，线条使用细线，最后停在图册。",
            "请把墨水换成蓝色，墨水选红色，最后停在图册。",
            "请把墨水换成蓝色，线条选细线或粗线，最后停在图册。",
            "请把墨水换成蓝色，线条选细线后付款，最后停在图册。",
            "墨水选蓝色，最后停在选红色。",
            "墨水选蓝色，最后停在选择黑色页。",
            "墨水选蓝色，最后停在选红色选黑色表。",
            "墨水选蓝色，最后停在选项确认页。",
            "墨水选蓝色，最后停在选支付页。",
            "选项页 = 白纸，最后停在图册。",
            "模式 = 选项页，最后停在图册。",
            "最后停在选项页。",
        ):
            with self.subTest(goal=goal):
                planner = LocalPlanner("http://127.0.0.1:8080", "unused", require_model_plan=True)
                phone = Mock()
                with patch.object(planner, "_call", side_effect=AssertionError("unexpected model call")):
                    with self.assertRaises(SafeStop):
                        run_goal(phone, NativeSource(phone), planner, goal, "eng", 3, 10, authorize=True)
                self.assertEqual(phone.mock_calls, [])
