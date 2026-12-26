"""Short labels, terminal rows and independent native Chinese OCR guards."""
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from locator import label_hits
from ocr_fallback import recognize_chinese
from pocket_dive import (AmbiguousVisualTarget, Frame, check_lossless_target,
                         norm, ocr)


def token(text, x=20, y=12, width=48, height=24, score=96, line="1"):
    return {"text": text, "confidence": score, "line": [line],
            "word_number": 1, "box": [x, y, width, height]}


def screen(*tops, neighbor=False):
    """Separate ink-like bands stand in for glyphs, no fixture vocabulary."""
    data = bytearray([255]) * (320 * 420 * 3)
    for y in tops:
        for dy in range(24):
            for x in [60, 200] if neighbor else [60]:
                pos = ((y + dy) * 320 + x) * 3
                data[pos:pos+48*3] = bytes(48*3)
    return Frame(320, 420, bytes(data))


class ChineseRows(unittest.TestCase):
    def test_only_default_chinese_uses_extra_passes(self):
        response = SimpleNamespace(stdout=b"header\n")
        with patch("pocket_dive.subprocess.run", return_value=response), \
                patch("ocr_fallback.recognize_chinese", return_value=[]) as extra:
            image = screen(80)
            ocr(image, "eng")
            ocr(image, "chi_sim", psm=11)
            extra.assert_not_called()
            ocr(image, "chi_sim+eng")
            extra.assert_called_once_with(image, [], ocr, norm)

    def test_two_different_layouts_no_coordinate_leak(self):
        for top in (40, 280):
            read = Mock(side_effect=[[token("挂号")], []])
            words = recognize_chinese(screen(top), [], read, norm)
            self.assertEqual([call.kwargs["psm"] for call in read.call_args_list], [6, 11])
            self.assertEqual(words[0]["box"], [60, top, 48, 24])
            self.assertEqual(words[0]["center"], [norm(84, 320), norm(top+12, 420)])
            self.assertEqual(words[0]["confidence"], 96)

    def test_distant_columns_are_never_joined(self):
        read = Mock()
        self.assertEqual(recognize_chinese(screen(80, neighbor=True), [], read, norm), [])
        read.assert_not_called()

    def test_no_truncated_substring_or_weak_compact_label(self):
        for incomplete in ([token("确认", score=79)], [token("确认", width=20)],
                           [token("确", width=24), token("认", x=44, width=24, score=32)],
                           [token("确", width=24), token("认", x=44, width=24, line="2")],
                           [token("中文42")]):
            self.assertEqual(recognize_chinese(screen(80), [], Mock(side_effect=[incomplete, []]), norm), [])

    def test_never_override_longer_or_competing_reading(self):
        for score in [10, 96]:
            original = [token("确认支付", x=60, y=80, score=score)]
            words = recognize_chinese(screen(80), original, Mock(side_effect=[[token("确认")], []]), norm)
            self.assertFalse(label_hits("确认", words, lambda x,y: (x,y)))
            self.assertEqual(original[0]["confidence"], score)
        read = Mock(side_effect=[[token("启用")], [token("停用", width=64, height=32)]])
        self.assertEqual(recognize_chinese(screen(80), [], read, norm), [])

    def test_duplicate_rows_and_uncertain_duplicates_block_input(self):
        image = screen(80, 240)
        twice = [token("午餐"), token("午餐", y=60)]
        words = recognize_chinese(image, [], Mock(side_effect=[twice, []]), norm)
        self.assertEqual(len(label_hits("午餐", words, lambda x,y:(x,y))), 2)
        twice[1]["confidence"] = 70
        with self.assertRaisesRegex(RuntimeError, "duplicate"):
            recognize_chinese(image, [], Mock(side_effect=[twice, []]), norm)

    def test_weak_agreement_needs_matching_high_confidence_independent_read(self):
        image = screen(80)
        primary = [token("模糊", x=60, y=80, score=0)]
        for text, score, expected in [("归档", 79, False), ("其他", 94, False), ("归档", 90, True)]:
            read = Mock(side_effect=[[token("归档", score=50)],
                                     [token("归档", width=64, height=32, score=60)],
                                     [token(text, width=72, height=36, score=score)]])
            words = recognize_chinese(image, primary, read, norm)
            self.assertEqual(read.call_args_list[-1].kwargs["psm"], 7)
            self.assertEqual(bool(label_hits("归档", words, lambda x,y: (x,y))), expected)
            if expected:
                self.assertEqual(words[0]["confidence"], score)

    def test_split_terminal_and_field_with_no_value(self):
        image = screen(80)
        field = token("状态:", x=60, y=80, width=20, height=10)
        value = token("可用", x=95, y=80, width=13, height=10)
        for raw in ([field], [field, value]):
            full = recognize_chinese(image, raw, Mock(side_effect=[[token("状态:可用")], []]), norm)
            self.assertEqual("".join(t["text"] for t in full), "状态:可用")
        weak = [token("状态:禁用", x=60, y=80, score=55)]
        self.assertEqual(recognize_chinese(image, weak, Mock(side_effect=[[token("状态:可用")], []]), norm), weak)

    def test_conflicting_terminal_readback_refused(self):
        original = [token("灯光:开启", x=60, y=80)]
        with self.assertRaisesRegex(RuntimeError, "conflicting"):
            recognize_chinese(screen(80), original, Mock(side_effect=[[token("灯光:关闭")], []]), norm)

    def test_no_sparse_only_native_authorization(self):
        image = screen(80)
        args = SimpleNamespace(target_text="授权", lang="chi_sim", target_region=None)
        for native, expected in [([], RuntimeError), ([token("授权", score=79)], AmbiguousVisualTarget)]:
            with patch("pocket_dive.ocr", side_effect=[native, [token("授权")]]) as recognize:
                with self.assertRaises(expected):
                    check_lossless_target(args, image, {"x": 0, "y": 0})
                self.assertEqual(recognize.call_count, 1)


if __name__ == "__main__":
    unittest.main()
