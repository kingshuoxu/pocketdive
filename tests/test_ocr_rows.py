"""New isolated-row verifier. No model download or app-specific test data."""
from importlib.metadata import PackageNotFoundError
from types import SimpleNamespace
from unittest import TestCase, skipUnless
from unittest.mock import Mock, patch

from locator import label_hits
from ocr_fallback import (_COMPLETE, _merge, _native_short_row, _nested_stroke, _title_band,
                          _verify_erased_values, _verify_han_title, recognize_chinese,
                          verify_summary_heading)
from ocr_rows import _decode, _engine, _predict, read_rows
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
    def test_only_complete_reads_can_replace_a_visibly_clipped_page_segment(self):
        frame = Frame(180, 160, b"")
        def observe(original, extra=(), *, first=("待机", 88), second=("待机", 93),
                    pair=("待机", 95), compact=True):
            return _merge(frame, [original, *extra], [(50, 30, 42, 20)],
                          [{0: first}, {0: second}], norm, {0: pair}, {0} if compact else set())
        prefix = token("待", 91, w=20)
        full = observe(prefix)
        self.assertEqual([(t["text"], t["box"], t["confidence"]) for t in full],
                         [("待机", [50, 30, 42, 20], 88)])
        for opts in (dict(first=("待机", 79)), dict(second=("待命", 97)),
                     dict(pair=("待机", 89)), dict(compact=False)):
            self.assertFalse(label_hits("待机", observe(prefix, **opts), lambda x,y:(x,y)))
        for other in (token("待", 91, w=40), token("机", 91, x=71, w=20),
                      token("开", 91, w=20), token("待机中", 91)):
            self.assertFalse(label_hits("待机", observe(other), lambda x,y:(x,y)))
        weak_copy = dict(token("待机", 10), box=[50, 110, 42, 20])
        with self.assertRaisesRegex(RuntimeError, "duplicate"):
            observe(prefix, [weak_copy])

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
    def test_overlapping_empty_value_requires_two_exact_literal_reads(self):
        rgb = np.full((160, 210, 3), 255, np.uint8)
        frame = Frame(210, 160, rgb.tobytes())
        row = [token("底", 43, 40, 20), token("色", 93, 60, 20), token("=", 73, 85, 10),
               token("口", 0, 100, 18), token("月", 0, 102, 15), token("五", 0, 120, 20)]
        def recover(original, field="底", mark="=", value="明红", score=87, pair_score=95):
            def line(pad):
                return [token(field, 70, pad, 20), token("色", 96, pad+20, 20),
                        token(mark, 90, pad+45, 10), token(value, score, pad+60, 40)]
            read = Mock(side_effect=[line(4), line(10)])
            with patch("ocr_rows.read_rows", return_value={0: ("底色=明红", pair_score)}):
                return _verify_erased_values(frame, rgb, [(40,30,100,20)], original, original,
                                             {0: ("底色=明红", 88)}, [], read, norm, cv2, np)
        self.assertEqual(recover(row)[0]["text"], "底色=明红")
        self.assertTrue(recover(row)[0]["readback_only"])
        for bad in (dict(score=79), dict(mark=":"), dict(value="亮红"), dict(field="亮"),
                    dict(pair_score=89)):
            self.assertEqual(recover(row, **bad), row)
        for i, change in [(0, dict(text="天", confidence=91)), (2, dict(text=":")),
                          (3, dict(confidence=1)), (4, dict(box=[119,30,1,20]))]:
            changed = list(row)
            changed[i] = dict(row[i], **change)
            self.assertEqual(recover(changed), changed)
        other = dict(token("底色=暗红", 54), box=[40,100,100,20])
        with self.assertRaisesRegex(RuntimeError, "duplicate"):
            recover([*row, other])

    def test_only_aligned_ink_caps_and_nested_zero_strokes(self):
        rgb = np.full((200, 180, 3), 255, np.uint8)
        rgb[36:56, 48:108] = 0
        rgb[26:34, 51:105] = 0
        self.assertEqual(_title_band(rgb, (48,36,60,20), np), (48,26,60,30))
        rgb[26:34, 12:20] = 0
        self.assertIsNone(_title_band(rgb, (48,36,60,20), np))
        rgb[26:34, 12:20] = 255
        rgb[16:19, 51:105] = 0
        self.assertIsNone(_title_band(rgb, (48,36,60,20), np))
        word = token("音色", 76, w=60)
        extra = dict(token("一", 0), box=[50, 28, 20, 6])
        self.assertEqual(_nested_stroke([extra, word], 26), "音色")
        self.assertIsNone(_nested_stroke([dict(extra, confidence=1), word], 26))
        self.assertIsNone(_nested_stroke([dict(extra, box=[25,28,20,6]), word], 26))

    def test_title_agreement_preserves_vetoes_and_does_not_authorize_taps(self):
        rgb = np.full((320, 180, 3), 255, np.uint8)
        rgb[26:34, 51:105] = rgb[36:56, 48:108] = 0
        frame = Frame(180, 320, rgb.tobytes())
        boxes = [(48,36,60,20), (48,125,40,20), (48,200,40,20)]
        old = dict(token("I", 32), box=[48,26,56,30])
        choices = [dict(token(t, 93), box=list(b)) for t,b in zip(["明亮","柔和"],boxes[1:])]
        def verify(pair=("音色", 96), sheet=("音色", 94), single=("音色", 88), extra=()):
            data = [old, *choices, *extra]
            crop = dict(token(*single), box=[6,6,60,30])
            with patch("ocr_rows.read_rows", return_value={0:pair}), patch(
                    "ocr_fallback._probe", return_value={0:sheet}):
                return _verify_han_title(frame, rgb, boxes, data, data, [{}],
                                         Mock(return_value=[crop]), norm, cv2, np)
        verified = verify()
        self.assertEqual(verified[0]["text"], "音色")
        self.assertEqual(verified[0]["confidence"], 88)
        self.assertEqual(verified[1:], choices)
        for label in ["音色", "I"]:
            with patch("pocket_dive.ocr", return_value=verified), self.assertRaisesRegex(
                    RuntimeError, "readback-only"):
                check_lossless_target(SimpleNamespace(lang="chi_sim",target_text=label), frame, {})
        for opts in [dict(pair=("音色",89)), dict(sheet=("音色",79)), dict(single=("音色",79)),
                     dict(sheet=("颜色",97)), dict(single=("颜色",97))]:
            self.assertEqual(verify(**opts), [old, *choices])
        with self.assertRaisesRegex(RuntimeError, "duplicate"):
            verify(extra=[dict(token("音色", 27), box=[48,260,60,30])])

    def test_native_glyphs_only_confirm_a_complete_source_read(self):
        rgb = np.full((100, 140, 3), 255, np.uint8)
        frame = Frame(140, 100, rgb.tobytes())
        first = dict(token("开关", 91), box=[4, 4, 40, 20])
        left = dict(token("开", 82), box=[10, 10, 20, 20])
        right = dict(token("关", 95), line=["2"], box=[30, 10, 20, 20])
        def check(start, end):
            with patch("ocr_rows.read_rows", return_value={0: ("开关", 96)}):
                read = Mock(side_effect=[start, end])
                result = _native_short_row(frame, rgb, (40, 40, 40, 20), ("开关", 94),
                                           read, cv2, np)
                self.assertEqual([c.args[0].height for c in read.call_args_list], [28, 40])
                return result
        self.assertEqual(check([first], [left, right]), ("开关", 82))
        self.assertIsNone(check([], [left, right]))
        self.assertIsNone(check([first], [left, dict(right, confidence=79)]))
        self.assertIsNone(check([first], [left, dict(right, box=[30, 22, 20, 20])]))
        with self.assertRaisesRegex(RuntimeError, "conflicting"):
            check([first], [left, dict(right, text="启")])

    def test_padding_does_not_depend_on_unrelated_rows(self):
        session = Mock()
        session.get_inputs.return_value = [SimpleNamespace(name="pixels")]
        widths = []
        def run(_, inputs):
            batch, _, _, width = inputs["pixels"].shape
            widths.append(width)
            return [np.tile([[[0, 1]]], (batch, 1, 1))]
        session.run.side_effect = run
        crops = [np.zeros((48, w, 3), np.uint8) for w in (220, 460, 112)]
        self.assertEqual(list(_predict((session, ["", "甲"]), crops, np)), [("甲", 100.)]*3)
        self.assertEqual(widths, [220, 460, 160])

    def test_weak_english_heading_needs_full_geometry_and_matching_reads(self):
        rgb = np.full((220, 240, 3), 255, np.uint8)
        rgb[30:50, 50:110:2] = rgb[100:120, 50:170:2] = 0
        rgb[30:50, 109] = rgb[100:120, 169] = 0
        frame = Frame(240, 220, rgb.tobytes())
        title = token("Profile", 21, w=60)
        row = dict(token("Fabric: Linen", 95), box=[50, 100, 120, 20])
        isolated = dict(token("Profile", 91), box=[4, 4, 60, 20])
        def check(words, pair=("profile", 99), crop=isolated):
            with patch("ocr_rows.read_rows", return_value={0: pair}):
                return verify_summary_heading(frame, words, Mock(return_value=[crop]))
        words = [title, row]
        verified = check(words)
        self.assertEqual(verified, [dict(title, confidence=91, readback_only=True), row])
        args = SimpleNamespace(lang="eng", target_text="Profile", target_region=None)
        with patch("pocket_dive.ocr", return_value=verified), self.assertRaisesRegex(
                RuntimeError, "readback-only"):
            check_lossless_target(args, frame, dict(x=norm(80,240), y=norm(40,220)))
        for altered in [dict(row, text="Profile"), dict(row, confidence=66),
                        dict(row, text="Change"), dict(row, text="Fabric: Linen: Silk")]:
            original = [title, altered]
            self.assertEqual(check(original), original)
        for bad in [dict(isolated, confidence=79), dict(isolated, text="Profiles"),
                    dict(isolated, box=[4, 4, 42, 20])]:
            self.assertEqual(check(words, crop=bad), words)
        for bad in [("profiles", 99), ("profile", 89), None]:
            self.assertEqual(check(words, pair=bad), words)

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
