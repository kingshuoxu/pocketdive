"""New isolated-row verifier. No model download or app-specific test data."""
from importlib.metadata import PackageNotFoundError
from types import SimpleNamespace
from unittest import TestCase, skipUnless
from unittest.mock import Mock, patch

from locator import label_hits
from ocr_fallback import _COMPLETE, _merge, recognize_chinese
from ocr_rows import _decode, _engine, read_rows
from pocket_dive import AmbiguousVisualTarget, Frame, check_lossless_target, norm

try:
    import cv2
    import numpy as np
except ImportError:
    np = None


def token(text, score, x=50, w=40):
    return dict(text=text, confidence=score, box=[x, 30, w, 20], line=["1"], word_number=1)


def merge(original, text, probes=()):
    return _merge(Frame(200, 110, b""), original, [(50, 30, 40, 20)], list(probes),
                  norm, {0: (text, 97.)})


class LanguageGuard(TestCase):
    def test_only_corroborated_compact_longer_label_can_explain_a_twin(self):
        frame = Frame(200, 140, b"")
        args = SimpleNamespace(lang="chi_sim", target_text="打印", target_region=None)
        point = dict(x=norm(70, 200), y=norm(40, 140))
        for text, compact, score, expected in [
            ("打印机", {0}, 75, [(50, 80, 60, 20)]),
            ("打印机", set(), 75, []),
            ("打印机", {0}, 0, []),
            ("复印机", {0}, 75, []),
            ("打印打印", {0}, 75, []),
        ]:
            words = _merge(frame, [token("打印", 95)], [(50, 80, 20*len(text), 20)],
                           [{0: (text, score)}], norm, {0: (text, 99)}, compact)
            with patch("pocket_dive.ocr", return_value=words), patch(
                    "pocket_dive.has_visual_twin", return_value=False) as twins:
                check_lossless_target(args, frame, point)
                self.assertEqual(twins.call_args.args[-1], expected)
        duplicate = dict(token("打印", 99), box=[50, 80, 40, 20], verified_han_row=True)
        with patch("pocket_dive.ocr", return_value=[token("打印", 92), duplicate]), \
                self.assertRaises(AmbiguousVisualTarget):
            check_lossless_target(args, frame, point)

    def test_missing_dependency_does_not_fetch(self):
        with patch("ocr_rows.distribution", side_effect=PackageNotFoundError):
            self.assertIsNone(_engine.__wrapped__())

    def test_bad_model_never_reaches_runtime(self):
        package = Mock(version="3.10.1")
        package.locate_file.return_value.read_bytes.return_value = b"not the pinned weights"
        with patch.dict("sys.modules", {"onnxruntime": Mock()}), patch(
                "ocr_rows.distribution", return_value=package), self.assertRaisesRegex(RuntimeError, "model"):
            _engine.__wrapped__()

    def test_no_substring_expansion_or_replacement_of_reliable_label(self):
        for old, new in [("同意", "不同意"), ("不同意", "同意"), ("当月", "次月")]:
            row = merge([token(old, 96)], new)
            self.assertFalse(label_hits(new, row, lambda x,y:(x,y)))

    def test_fragmented_evidence_keeps_original_anchor(self):
        words = merge([token("节", 96, w=14), token("际", 0, x=66, w=22)], "节奏")
        self.assertEqual(len(words), 1)
        self.assertEqual(words[0]["text"], "节奏")
        self.assertEqual(words[0]["center"], [norm(70,200),norm(40,110)])

    def test_relationship_evidence_is_never_silently_rewritten(self):
        with self.assertRaisesRegex(RuntimeError, "conflicting"):
            merge([token("明暗=亮", 90)], "明暗=暗")
        for old, new in [("明暗=亮", "明暗=暗"), ("明暗=亮", "明暗"), ("甲:乙", "甲=乙")]:
            row = merge([token(old, 55)], new)
            self.assertFalse(label_hits(new, row, lambda x,y:(x,y)))
        # Zero confidence on the subject does not erase a nonzero value.
        self.assertFalse(label_hits("明暗=暗", merge([token("亮度", 0, w=20),
                                                   token("=亮", 51, x=70, w=20)],
                                                  "明暗=暗"), lambda x,y:(x,y)))

    def test_displaced_weak_duplicate_remains_a_veto(self):
        words = [token("节拍", 12), dict(token("节拍", 99), box=[50, 80, 40, 20])]
        with self.assertRaisesRegex(RuntimeError, "duplicate"):
            merge(words, "节奏")

    def test_contradictory_reliable_tesseract_crop_is_a_veto(self):
        words = merge([], "启用", [{0:("停用", 92)}])
        self.assertFalse(label_hits("启用", words, lambda x,y:(x,y)))


@skipUnless(np is not None, "requires optional OpenCV and NumPy")
class RowRecognizer(TestCase):
    def test_ctc_never_averages_a_weak_separator(self):
        observations = np.array([[0,.98,0,0], [0,.99,0,0], [.99,0,0,0], [0,.93,0,0],
                                 [0,0,.55,0], [0,0,0,.97]])
        text, confidence = _decode(observations, ["", "哒", "=", "甲"])
        self.assertEqual(text, "哒哒=甲")
        self.assertAlmostEqual(confidence, 55.)

    def test_two_crops_and_confidence_floor(self):
        rgb = np.full((70,120,3),255,np.uint8)
        rgb[30:50,50:90:2] = 0
        def read(*results):
            replies = iter(results)
            def predict(engine,crops,np):
                return [next(replies, ("", 0)) for _ in crops]
            with patch("ocr_rows._engine", return_value=object()), patch("ocr_rows._predict", predict):
                return read_rows(rgb, [(50,30,40,20)], _COMPLETE, cv2, np)
        self.assertEqual(read(("暂停", 99), ("暂停", 79)), {})
        self.assertEqual(read(("暂停", 99), ("暂停", 87)), {0: ("暂停", 87)})
        self.assertEqual(read(("工厂A", 99), ("工厂A", 90)), {})
        self.assertEqual(read(("缩", 99), ("缩", 96)), {})
        with self.assertRaisesRegex(RuntimeError, "conflicting"):
            read(("暂停", 99), ("继续", 96))

    def test_full_frame_still_respects_unknown_adjacent_columns(self):
        rgb = np.full((70,200,3),255,np.uint8)
        rgb[30:50,40:80:2] = rgb[30:50,140:180:2] = 0
        frame = Frame(200,70,rgb.tobytes())
        with patch("ocr_rows.read_rows") as read:
            self.assertEqual(recognize_chinese(frame, [], Mock(), norm), [])
            read.assert_not_called()
