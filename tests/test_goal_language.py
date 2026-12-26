"""Contract tests for spoken requests, independent of UI or model responses."""
import unittest
from unittest.mock import Mock, patch

from autonomous import LocalPlanner, NativeSource, SafeStop, compile_operator_goal, run_goal, validate_contract


class SpokenGoalsTest(unittest.TestCase):
    def test_polite_explicit_assignment_preserves_exact_subjects(self):
        self.assertEqual(compile_operator_goal(
            "Please set Font to Serif; please use Wide for Spacing; Finish on Preview."),
            ({"font": "serif", "spacing": "wide"}, "preview"))
        self.assertEqual(compile_operator_goal(
            "请把主题设为明亮，麻烦将语言设置为中文，最后停在预览。"),
            ({"主题": "明亮", "语言": "中文"}, "预览"))

    def test_new_english_labels_and_case_boundaries(self):
        cases = [
            ("I want a Thin border and an Amber toolbar color. End on Preview.",
             {"border": "thin", "toolbar color": "amber"}),
            ("Please pick Solar White under Tile color and Wide under Page size, then finish at Preview.",
             {"tile color": "solar white", "page size": "wide"}),
            ("For Sidebar I’d prefer Icons Only. For Line height I would like Extra Tall. Stop on Preview.",
             {"sidebar": "icons only", "line height": "extra tall"}),
            ("Make the Zoom level Medium and the Cursor Thin. Finish on Preview.",
             {"zoom level": "medium", "cursor": "thin"}),
        ]
        for goal, expected in cases:
            with self.subTest(goal=goal):
                self.assertEqual(compile_operator_goal(goal), (expected, "preview"))

    def test_new_chinese_labels(self):
        cases = [
            ("我想找品牌是青竹、面料是棉的商品，最后停在详情。", {"品牌": "青竹", "面料": "棉"}),
            ("麻烦把字体调到大号，页面间距调为宽松，最后停在详情。", {"字体": "大号", "页面间距": "宽松"}),
            ("封面我想用图案，背景我想用浅色，结束于详情。", {"封面": "图案", "背景": "浅色"}),
            ("风扇选自动，亮度选中档就行了，停在详情。", {"风扇": "自动", "亮度": "中档"}),
        ]
        for goal, expected in cases:
            with self.subTest(goal=goal):
                self.assertEqual(compile_operator_goal(goal), (expected, "详情"))

    def test_profile_only_maps_bounded_vocabulary_for_explicit_sort_and_end(self):
        cases = [
            ("Find me gasoline vehicles sorted by mileage, then finish on Results.",
             ({"fuel": "petrol", "sort": "mileage"}, "results")),
            ("I want to see battery electric cars sorted by year and leave the results open.",
             ({"fuel": "electric", "sort": "year"}, "results")),
            ("请查找混合动力汽车，按里程排序，最后停在结果页。", ({"能源": "混动", "排序": "里程"}, "结果")),
            ("我想看纯电动车型，按年份排序，停在结果。", ({"能源": "纯电", "排序": "年份"}, "结果")),
        ]
        for goal, expected in cases:
            with self.subTest(goal=goal):
                with self.assertRaises(SafeStop):
                    compile_operator_goal(goal)
                self.assertEqual(compile_operator_goal(goal, profile="vehicle-filters"), expected)
        with self.assertRaises(SafeStop):
            compile_operator_goal("Set Style to Classic", profile="unknown")
        # Opting into a vocabulary must not rewrite a literal assignment.
        self.assertEqual(compile_operator_goal("Fuel = Gasoline", profile="vehicle-filters"),
                         ({"fuel": "gasoline"}, None))

    def test_invalid_or_ambiguous_text_stops_before_model_or_device(self):
        for goal in (
            "Set Color to Red or White. Finish on Results.",
            "Set Theme to Dark provided it is night. Finish on Preview.",
            "Set Layout to Grid; Delete account = Yes; Finish on Summary.",
            "Theme = Dark; Finish on Pay.",
            "Theme = Dark; Finish on Summary then sign in.",
            "将主题设为明亮或暗色，最后停在详情。",
            "把主题调到亮色还是暗色，停在详情。",
            "主题选白色选黑色，停在详情。",
            "我想找颜色是红色或蓝色的商品，停在详情。",
            "Please pick Dark under Theme and Light under Theme. End on Preview.",
            "Make the Display scale Extra Large. Finish on Preview.",
            "I want a Deep Blue border. Finish on Preview.",
            "For Display I’d like Bright after sunrise. Finish on Preview.",
            "Please pick Blue under Style and authorize payment. End on Report.",
            "Please pick Blue under Style then switch to Favorites. End on Report.",
            "Please pick Blue under Style, submit purchase, then finish at Report.",
            "Please set Theme to Dark; please go to Checkout. Finish on Preview.",
            "请把主题设为明亮，麻烦将主题设为深色，停在预览。",
            "Please pick Blue under Style. End on Report. Finish on List.",
            "Please pick Blue under Style and Bright. Finish on Report.",
            "Please pick Blue under Style. End on Blue.",
            "Please pick Blue under Style. Finish on Report. Unknown verb.",
            "Go to Accounts. Finish on Report.",
            "For Mode I'd prefer Reset. Finish on Report.",
            "把主题调到红色后关闭网络，停在完成。",
            "把主题调到红色或白色，停在完成。",
            "帮我找一下混动车，按价格排序，停在结果页并付款。",
            "我想看颜色是蓝色的车，然后支付订金，停在订单。",
            "将模式设为自动并删除记录，停在完成。",
            "如果天气好，把空调调到自动，停在完成。",
            "亮度选强，停在设置，音量选低。",
            "亮度选强，亮度选低，停在设置。",
            "Show me electric cars sorted by price ascending and leave the results open.",
            "Find hybrid cars sorted by price and leave the results open and buy one.",
            "Find hybrid cars sorted by price and leave the receipt open.",
            "Find hybrid cars. Finish on Results.",
            "查找汽油车，按价格从高到低排序，停在结果页。",
            "帮我找一下黑色车，按年份排序，停在结果页。",
            "帮我找一下混动车，按价格排序。",
            "A" * 2501,
        ):
            for profile in (None, "vehicle-filters"):
                with self.subTest(goal=goal[:90], profile=profile):
                    planner = LocalPlanner("http://127.0.0.1:8080", "unused", require_model_plan=True,
                                           goal_profile=profile)
                    phone = Mock()
                    with patch.object(planner, "_call", side_effect=AssertionError("unexpected model call")):
                        with self.assertRaises(SafeStop):
                            run_goal(phone, NativeSource(phone), planner, goal, "eng", 3, 10, authorize=True)
                    self.assertEqual(phone.mock_calls, [])

    def test_forced_model_cannot_redefine_spoken_slots_or_silently_use_profile(self):
        goal = "For Timer I’d prefer Silent. Finish on Panel."
        packet = {"criteria": [{"subject": "Timer", "value": "Silent"}]}
        self.assertEqual(validate_contract(packet, goal), {"timer": "silent"})
        for fields in ([], [{"subject": "Silent", "value": "Timer"}],
                       [{"subject": "Timer", "value": "Loud"}], packet["criteria"] * 2):
            with self.assertRaises(SafeStop):
                validate_contract({"criteria": fields}, goal)

        goal = "Find petrol vehicles sorted by year and leave the results open."
        planner = LocalPlanner("http://127.0.0.1:8080", "unused", require_model_plan=True,
                               goal_profile="vehicle-filters")
        packet = {"criteria": [{"subject": "sort", "value": "year"}, {"subject": "fuel", "value": "petrol"}]}
        with self.assertRaises(SafeStop):
            validate_contract(packet, goal)
        with patch.object(planner, "propose_contract", return_value=packet):
            planner.prepare(goal)
        self.assertEqual(planner.criteria, {"fuel": "petrol", "sort": "year"})
        packet["criteria"].pop()
        with patch.object(planner, "propose_contract", return_value=packet):
            with self.assertRaises(SafeStop):
                planner.prepare(goal)
