"""Guardrails for repeated source confirmation after invalid glyph geometry."""
from unittest import TestCase, skipUnless
from unittest.mock import Mock, patch

from ocr_fallback import (_attached_edge, _confirm_splits, _merge, _nested_boxes, _nested_value,
                          _recheck_edges, _segmentation_error, _source_confirmation,
                          _verify_han_title)
from pocket_dive import Frame, norm

try:
    import cv2
    import numpy as np
except ImportError:
    np = None


def word(text, score, x, width, height=20):
    return dict(text=text, confidence=score, box=[x, 50, width, height], line=["line"])


@skipUnless(np is not None, "requires optional OCR dependencies")
class SourceProof(TestCase):
    def setUp(self):
        self.rgb = np.full((180, 250, 3), 255, np.uint8)
        self.rgb[50:70, 40:80:2] = 0
        self.rgb[50:70, 79] = 0
        self.frame = Frame(250, 180, self.rgb.tobytes())
        self.boxes = [(40, 10, 40, 20), (40, 50, 40, 20)]

    def test_nested_geometry_requires_both_overlapping_words_and_overhang(self):
        lead = word("材", 98, 40, 40)
        end = word("料", 92, 66, 16, 32)
        self.assertTrue(_nested_boxes([lead, end], 20))
        for left, right in [(word("材", 98, 40, 20), end),
                            (lead, word("料", 99, 66, 16, 22)),
                            (lead, word("料", 99, 76, 16, 32)),
                            (lead, word("料", 99, 64, 16, 32)),
                            (lead, word("料子", 98, 66, 16, 32))]:
            self.assertFalse(_nested_boxes([left, right], 20))

    def test_no_conflict_repair_without_geometric_proof_and_source_agreement(self):
        def observe(*, primary=(), alternate="材质", nested=True, reading=89, neural=94,
                    extra=False):
            probes = [{1: (alternate, 92)}]
            if extra:
                probes.append({1: (alternate, 93)})
            pairs = {1: ("纸质", neural)}
            with patch("ocr_fallback._source_confirmation", return_value=reading):
                words, confirmed, _ = _confirm_splits(
                    self.frame, list(primary), self.boxes, self.rgb, probes, pairs,
                    {(0, 1), (1, 1)} if nested else set(), Mock(), cv2, np)
            output = _merge(self.frame, words, self.boxes, probes, norm, pairs)
            return confirmed, output

        verified, output = observe()
        self.assertEqual(verified, {1: "纸质"})
        self.assertEqual(output[0]["confidence"], 89)
        self.assertEqual(output[0]["box"], list(self.boxes[1]))
        for change in (dict(primary=[word("材质", 95, 40, 40)]), dict(nested=False),
                       dict(reading=None), dict(neural=89), dict(extra=True),
                       dict(alternate="材料"), dict(alternate="质")):
            self.assertFalse(observe(**change)[0])
        for text in ("材质", "纸质"):
            duplicate = dict(word(text, 12, 40, 40), box=[40, 110, 40, 20])
            with self.assertRaisesRegex(RuntimeError, "duplicate"):
                observe(primary=[duplicate])

    def test_both_native_margins_are_required(self):
        def check(second="宽松", conf=88, pair=("宽松", 96)):
            read = Mock(side_effect=[[word("宽松", 91, 2, 40)], [word(second, conf, 4, 40)]])
            with patch("ocr_rows.read_rows", return_value={0: pair}):
                return _source_confirmation(self.frame, self.rgb, self.boxes[1], "宽松", read, cv2, np)
        self.assertEqual(check(), 88)
        self.assertIsNone(check(conf=79))
        self.assertIsNone(check(second="紧凑"))
        self.assertIsNone(check(pair=("宽松", 89)))
        self.rgb[50:70, 54:65] = 0
        self.assertIsNone(check())
        self.rgb[:, 54:65] = 255
        self.assertIsNone(check())

    def test_state_requires_exact_suffix_and_a_stroke_crossing_the_cut(self):
        box = (40, 50, 100, 20)
        row = [word("颜色", 96, 40, 40), word("=", 95, 85, 10), word("口", 60, 97, 10),
               word("亮", 90, 106, 16), word("红", 95, 122, 18)]
        ink = np.zeros((20, 100), bool)
        def split(original):
            return _segmentation_error(original, box, "颜色=亮红", ink)
        self.assertFalse(split(row))
        ink[8, 65:69] = True
        self.assertTrue(split(row))
        for i, change in [(0, dict(text="背景")), (1, dict(confidence=79)), (1, dict(text=":")),
                          (2, dict(confidence=80)), (3, dict(text="暗")), (4, dict(text="蓝"))]:
            altered = row.copy()
            altered[i] = dict(row[i], **change)
            self.assertFalse(split(altered))

    def test_relation_confirmed_only_when_value_crop_and_literal_row_agree(self):
        # Two cells, a separate equals sign, then two value cells.
        self.rgb[56:60, 85:95] = 0
        self.rgb[50:70, 100:140] = 0
        self.rgb[50:70, 120] = 255
        box = (40, 50, 100, 20)

        def observe(suffix="晴天", full="晴天", separator="=", score=92, key_score=89):
            def relation(pad):
                return [word("天气", key_score, pad, 40), word(separator, 96, pad+45, 10),
                        word(full, 40, pad+60, 40)]
            read = Mock(side_effect=[[word(suffix, score, 2, 40)],
                                     [word(suffix, score, 4, 40)], relation(2), relation(4)])
            with patch("ocr_rows.read_rows", side_effect=[{0: ("天气=晴天", 94)},
                                                          {0: ("晴天", 93)}]):
                return _source_confirmation(self.frame, self.rgb, box, "天气=晴天", read, cv2, np)

        self.assertEqual(observe(), 89)
        for change in (dict(suffix="阴天"), dict(full="阴天"), dict(score=79),
                       dict(key_score=79), dict(separator=":")):
            self.assertIsNone(observe(**change))
        self.rgb[56:60, 80:85] = 0
        self.assertIsNone(observe())

    def test_tiny_fragment_requires_a_second_overlapping_box_and_missing_stroke(self):
        box = self.boxes[1]
        part = word("工", 88, 40, 9)
        group = [part, word("、", 55, 38, 18), word("上", 0, 61, 19)]
        ink = np.zeros((20, 40), bool)
        def check(words):
            return _segmentation_error(words, box, "材质", ink)
        self.assertFalse(check(group))
        ink[12, 7:11] = True
        self.assertTrue(check(group))
        self.assertFalse(check(group[::2]))
        self.assertFalse(check([*group, word("止", 91, 61, 19)]))
        self.assertFalse(check([*group, word("=", 32, 55, 5)]))

    def test_band_tip_must_touch_ink_and_remain_inside_the_row(self):
        box = self.boxes[1]
        self.assertIsNone(_attached_edge(self.rgb, box, np))
        self.rgb[70, 52] = 0
        self.assertEqual(_attached_edge(self.rgb, box, np), (40, 50, 40, 21))
        self.rgb[49, 42] = 0
        self.assertIsNone(_attached_edge(self.rgb, box, np))
        self.rgb[70, 52] = 255
        self.assertEqual(_attached_edge(self.rgb, box, np), (40, 49, 40, 21))
        self.rgb[50, 42] = 255
        self.assertIsNone(_attached_edge(self.rgb, box, np))
        self.rgb[49, 42] = 255
        self.rgb[49:51, 23] = 0
        self.assertIsNone(_attached_edge(self.rgb, box, np))

    def test_edge_recheck_retains_field_value_separator_and_prior_vetoes(self):
        self.rgb[70, 52] = 0
        line = "天气=晴天"
        def check(value="晴天", label=70, sep=96, strength=93, probe=line):
            row = [word("大气", label, 40, 40), word("=", sep, 85, 10), word(value, 87, 100, 40)]
            pairs = {}
            with patch("ocr_rows.read_rows", return_value={0: (line, strength)}):
                _recheck_edges(self.rgb, [(40, 50, 100, 20)], pairs, [{0: (probe, 30)}],
                               row, cv2, np)
            return pairs
        self.assertEqual(check(), {0: (line, 87)})
        for opts in (dict(value="阴天"), dict(label=80), dict(sep=79), dict(strength=89),
                     dict(probe="天气=阴天")):
            self.assertFalse(check(**opts))

    def test_missing_heading_cell_requires_four_full_reads_and_two_erasure_checks(self):
        rgb = np.full((320, 180, 3), 255, np.uint8)
        rgb[32:62, 60:120] = 0
        rgb[32:62, 89:92] = 255
        frame = Frame(180, 320, rgb.tobytes())
        boxes = [(60, 32, 60, 30), (50, 140, 40, 20), (50, 200, 40, 20)]
        old = dict(word("明", 53, 92, 28), box=[92, 32, 28, 30])
        controls = [dict(word(t, 92, 50, 40), box=list(b))
                    for t, b in zip(("电灯", "书桌"), boxes[1:])]
        def verify(pair=("房间", 94), initial=None, fragment="房", other=0,
                   probe=("房问", 0), extra=()):
            page = [old, *controls, *extra]
            words = [[word(fragment, 92, pad, 30), word("门", other, pad+31, 29)]
                     for pad in (3, 6)]
            with patch("ocr_rows.read_rows", side_effect=[{0: ("房间", 95)}, {0: pair}]):
                return _verify_han_title(frame, rgb, boxes, page, page, [{0: probe}],
                                         Mock(side_effect=words), norm, cv2, np, initial)
        result = verify()
        self.assertTrue(result[0]["readback_only"])
        self.assertEqual(result[0]["text"], "房间")
        self.assertEqual(set(result[0]["veto_labels"]), {"明", "房间", "房门", "房问"})
        self.assertEqual(result[1:], controls)
        for opts in (dict(pair=("房门", 92)), dict(pair=("房间", 89)), dict(other=1),
                     dict(fragment="店"), dict(probe=("房问", 87)), dict(initial=("房门", 85))):
            self.assertEqual(verify(**opts), [old, *controls])
        with self.assertRaisesRegex(RuntimeError, "duplicate"):
            verify(extra=[dict(word("房问", 20, 50, 40), box=[50, 245, 40, 20])])

    def test_overlapping_value_needs_an_unchanged_key_and_two_matching_probes(self):
        row = [word("天气", 96, 40, 40), word("=", 95, 85, 10),
               word("阴", 51, 100, 40), word("天", 0, 126, 16, 32)]
        line = "天气=晴天"
        def overlap(words, probes=(line, line)):
            return _nested_value(words, line, (40, 50, 100, 20), [(p, 50) for p in probes])
        self.assertTrue(overlap(row))
        self.assertFalse(overlap(row, [line]))
        self.assertFalse(overlap(row, [line, "天气=阴天"]))
        for i, change in [(0, dict(text="气温")), (1, dict(confidence=78)), (1, dict(text=":")),
                          (2, dict(confidence=81)), (2, dict(box=[100,50,20,20])),
                          (3, dict(confidence=1)), (3, dict(text="雨"))]:
            altered = row.copy()
            altered[i] = dict(row[i], **change)
            self.assertFalse(overlap(altered))

    def test_clipped_two_cell_control_rechecks_source_and_keeps_duplicate_vetoes(self):
        self.rgb[70, 52] = 0
        def check(prior=0, second="亮度", native=87, extra=()):
            row = [word("明", prior, 40, 40, 21), *extra]
            probes = [{0: ("亮度", 60)}, {0: (second, 67)}]
            pairs = {}
            with patch("ocr_rows.read_rows", return_value={0: ("亮度", 98)}), patch(
                    "ocr_fallback._source_confirmation", return_value=native):
                _recheck_edges(self.rgb, [self.boxes[1]], pairs, probes, row, cv2, np,
                               frame=self.frame, read=Mock())
            return pairs
        self.assertEqual(check(), {0: ("亮度", 87)})
        for opts in (dict(prior=1), dict(second="明度"), dict(native=None)):
            self.assertFalse(check(**opts))
        for label in ("亮度", "明"):
            duplicate = dict(word(label, 0, 40, 40), box=[40, 105, 40, 20])
            with self.assertRaisesRegex(RuntimeError, "duplicate"):
                check(extra=[duplicate])
