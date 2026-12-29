"""Preserve the whole topic before an explicit first-person preference."""
from unittest import TestCase

from autonomous import SafeStop, compile_operator_goal, validate_contract


class PreferenceTopicTest(TestCase):
    def test_initial_character_is_part_of_the_topic(self):
        goal = "把位我想用低音，将军等级我想选高级就好了，最后停在预览。"
        expected = {"把位":"低音", "将军等级":"高级"}
        self.assertEqual(compile_operator_goal(goal), (expected, "预览"))
        for short in ("把位", "将军等级"):
            fields = [{"subject":k[1:] if k == short else k, "value":v}
                      for k, v in expected.items()]
            with self.subTest(short=short), self.assertRaises(SafeStop):
                validate_contract({"criteria":fields}, goal)

    def test_imperative_consumes_only_the_grammatical_marker(self):
        self.assertEqual(
            compile_operator_goal("请把把位调为高音，将将军等级改为中级，最后停在预览。"),
            ({"把位":"高音", "将军等级":"中级"}, "预览"))
        self.assertEqual(compile_operator_goal("把亮度设为高，将音量调到低，停在预览。"),
                         ({"亮度":"高", "音量":"低"}, "预览"))

    def test_invalid_preferences_have_no_shorter_fallback(self):
        for goal in (
            "我想选低音，最后停在预览。",
            "把位我想选，最后停在预览。",
            "请把音量我想用低音，最后停在预览。",
            "把位我想用低音我想选高音，最后停在预览。",
            "将军等级我想选中级，把将军等级改为高级，最后停在预览。",
            "把位我想选中音并保存，最后停在预览。",
            "把位我想选低音或高音，最后停在预览。",
        ):
            with self.subTest(goal=goal), self.assertRaises(SafeStop):
                compile_operator_goal(goal)
