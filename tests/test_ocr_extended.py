"""Guardrails for repeated source confirmation after invalid glyph geometry."""
from unittest import TestCase, skipUnless
from unittest.mock import Mock, patch

from ocr_fallback import (_attached_edge, _clipped_state, _confirm_splits, _cut_last_glyph,
                          _merge, _nested_boxes,
                          _nested_value, _recheck_edges, _segmentation_error, _source_confirmation,
                          _verify_erased_values, _verify_han_title)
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

        def observe(suffix="晴天", full="晴天", separator="=", score=92, key_score=89,
                    value_score=40, strict=False):
            def relation(pad):
                return [word("天气", key_score, pad, 40), word(separator, 96, pad+45, 10),
                        word(full, value_score, pad+60, 40)]
            read = Mock(side_effect=[[word(suffix, score, 2, 40)],
                                     [word(suffix, score, 4, 40)], relation(2), relation(4)])
            with patch("ocr_rows.read_rows", side_effect=[{0: ("天气=晴天", 94)},
                                                          {0: ("晴天", 93)}]):
                return _source_confirmation(self.frame, self.rgb, box, "天气=晴天", read, cv2, np,
                                            require_full=strict)

        self.assertEqual(observe(), 89)
        self.assertIsNone(observe(strict=True))
        self.assertEqual(observe(strict=True, value_score=86), 86)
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

    def test_cut_prefix_requires_intercell_gap_crossed_strokes_and_complete_reads(self):
        box = (40, 50, 60, 20)
        ink = np.ones((20, 60), bool)
        ink[:, [19, 20, 39, 40]] = False
        text = "咖啡杯"
        def check(prefix="咖啡", width=45, other=text, first=90, second=45):
            return _cut_last_glyph([word(prefix, 88, 40, width)], text, box,
                                   [(text, first), (other, second)], ink, np)
        self.assertTrue(check())
        for opts in (dict(width=40), dict(width=52), dict(prefix="咖色"), dict(other="咖啡机"),
                     dict(first=77), dict(second=0)):
            self.assertFalse(check(**opts))
        ink[:, 39:41] = True
        self.assertFalse(check())
        ink[:, 39:41] = False
        ink[1:, 46] = False
        self.assertFalse(check())

    def test_cut_prefix_does_not_override_source_or_hide_a_duplicate(self):
        self.rgb[50:70, 40:100] = 0
        self.rgb[50:70, [59, 60, 79, 80]] = 255
        boxes = [self.boxes[0], (40, 50, 60, 20)]
        def observe(*, native=88, alternate="咖啡杯", extra=()):
            row = [word("咖啡", 94, 40, 45), *extra]
            probes = [{1: ("咖啡杯", 93)}, {1: (alternate, 57)}]
            pairs = {1: ("咖啡杯", 98)}
            with patch("ocr_fallback._source_confirmation", return_value=native):
                remaining, confirmed, blocked = _confirm_splits(
                    self.frame, row, boxes, self.rgb, probes, pairs, set(), Mock(), cv2, np)
            return remaining, confirmed, blocked
        self.assertEqual(observe(), ([], {1: "咖啡杯"}, {"咖啡"}))
        self.assertFalse(observe(native=None)[1])
        self.assertFalse(observe(alternate="咖啡机")[1])
        for text in ("咖啡", "咖啡杯"):
            duplicate = dict(word(text, 12, 40, 60), box=[40, 120, 60, 20])
            with self.assertRaisesRegex(RuntimeError, "duplicate"):
                observe(extra=[duplicate])

    def test_state_truncation_requires_a_real_gap_and_a_reliable_value_prefix(self):
        box = (40, 50, 100, 20)
        ink = np.ones((20, 100), bool)
        row = [word("大", 57, 40, 20), word("气", 94, 61, 19), word("=", 96, 85, 10),
               word("晴", 95, 100, 20)]

        def check(words):
            return _clipped_state(words, "天气=晴天", box, ink, np)

        self.assertFalse(check(row))
        ink[:, 79:82] = False
        self.assertTrue(check(row))
        for i, change in [(0, dict(confidence=80)), (1, dict(text="温")), (1, dict(confidence=79)),
                          (2, dict(text=":")), (2, dict(confidence=79)), (3, dict(confidence=79)),
                          (3, dict(text="阴")), (3, dict(box=[100, 50, 39, 20])),
                          (3, dict(line=["other"]))]:
            altered = row.copy()
            altered[i] = dict(row[i], **change)
            self.assertFalse(check(altered))

    def test_exact_state_recheck_is_read_only_and_preserves_field_duplicates(self):
        boxes = [(40, 50, 100, 20)]
        row = [word("大", 57, 40, 20), word("气", 94, 61, 19), word("=", 96, 85, 10),
               word("晴", 95, 100, 20)]
        self.rgb[56:60, 85:95] = 0
        self.rgb[50:70, 100:140] = 0
        self.rgb[:, 120] = 255
        self.rgb[70, 58] = 0

        def check(extra=(), probe=None, native=88):
            page = [*row, *extra]
            probes = [{0: (probe, 85)}] if probe else []
            with patch("ocr_rows.read_rows", return_value={0: ("天气=晴天", 97)}), patch(
                    "ocr_fallback._source_confirmation", return_value=native) as verify:
                clipped = _recheck_edges(self.rgb, boxes, {}, probes, page, cv2, np)
                result = _verify_erased_values(self.frame, self.rgb, boxes, page, page, {},
                                               probes, Mock(), norm, cv2, np, clipped=clipped)
                if verify.called:
                    self.assertTrue(verify.call_args.kwargs["require_full"])
                return result

        result = check()
        self.assertEqual(len(result), 1)
        self.assertEqual(result[0]["text"], "天气=晴天")
        self.assertTrue(result[0]["readback_only"])
        self.assertEqual(result[0]["confidence"], 88)
        self.assertTrue({"天气", "大气"} <= set(result[0]["veto_labels"]))
        self.assertEqual(check(native=None), row)
        self.assertEqual(check(probe="天气=阴天"), row)
        for duplicate in ("天气=阴天", "大气"):
            with self.assertRaisesRegex(RuntimeError, "duplicate"):
                check(extra=[dict(word(duplicate, 17, 40, 100), box=[40, 120, 100, 20])])

    def test_omitted_title_needs_two_matching_erasure_sheets_and_every_control(self):
        rgb = np.full((400, 180, 3), 255, np.uint8)
        rgb[32:62, 60:120] = 0
        rgb[32:62, 89:92] = 255
        frame = Frame(180, 400, rgb.tobytes())
        boxes = [(60, 32, 60, 30), (50, 140, 40, 20), (50, 220, 40, 20), (90, 300, 40, 20)]
        controls = [dict(word(t, 92, 50, 40), box=list(b))
                    for t, b in zip(("电灯", "书桌", "地毯"), boxes[1:])]

        def check(probe="房问", score=0, prefix="房", other=0, initial=None, page=controls):
            probes = [{0: ("房问", 0)}, {0: (probe, score)}]
            words = [[word(prefix, 92, pad, 30), word("门", other, pad+31, 29)]
                     for pad in (3, 6)]
            with patch("ocr_rows.read_rows", side_effect=[{0: ("房间", 95)}, {0: ("房间", 96)}]):
                return _verify_han_title(frame, rgb, boxes, page, page, probes,
                                         Mock(side_effect=words), norm, cv2, np, initial)

        result = check()
        self.assertEqual(result[0]["text"], "房间")
        self.assertTrue(result[0]["readback_only"])
        self.assertEqual(result[1:], controls)
        self.assertEqual(check(page=controls[:-1]), controls[:-1])
        for opts in (dict(probe="房门"), dict(score=1), dict(prefix="店"), dict(other=1),
                     dict(initial=("房门", 88))):
            self.assertEqual(check(**opts), controls)

    def test_overlapping_title_cells_allow_no_conflict_in_complete_readings(self):
        rgb = np.full((400, 240, 3), 255, np.uint8)
        rgb[32:62, 60:180] = 0
        rgb[32:62, [90, 120, 150]] = 255
        boxes = [(60, 32, 120, 30), (50, 140, 40, 20), (90, 260, 40, 20)]
        old = [dict(word("关", 92, 60, 120), box=list(boxes[0])),
               dict(word("羊", 0, 99, 30), box=[99, 29, 30, 45]),
               dict(word("方式", 94, 121, 59), box=[121, 32, 59, 30])]
        options = [dict(word(t, 91, 50, 40), box=list(b))
                   for t, b in zip(("触摸", "声控"), boxes[1:])]

        def check(header=old, packed="开灯方式", native=89, extra=(), second="开灯方式",
                  retry=None, first_text="开灯方式"):
            page = [*header, *options, *extra]
            frame = Frame(240, 400, rgb.tobytes())
            single = dict(word(first_text, native, 6, 120), box=[6, 6, 120, 30])
            read = Mock(return_value=[single])
            if retry:
                read.side_effect = [[single], [dict(word(*retry, 4, 120), box=[4, 4, 120, 30])]]
            probes = [{0: ("开灯方式", 91)}, {0: (packed, 61)}]
            with patch("ocr_rows.read_rows", return_value={0: (second, 97)}):
                return _verify_han_title(frame, rgb, boxes, page, page, probes,
                                         read, norm, cv2, np, ("开灯方式", 96))

        result = check()
        self.assertEqual(result[0]["text"], "开灯方式")
        self.assertTrue(result[0]["readback_only"])
        self.assertTrue({"关", "羊", "方式", "关羊方式", "开灯方式"} <= set(result[0]["veto_labels"]))
        self.assertEqual(result[1:], options)
        retry = ("开灯方式", 86)
        confirmed = check(native=74, retry=retry)
        self.assertTrue(confirmed[0]["readback_only"])
        self.assertEqual(confirmed[0]["confidence"], 86)
        for opts in (dict(native=0, retry=retry), dict(native=74, retry=("开灯方式", 79)),
                     dict(native=74, retry=("关灯方式", 94)),
                     dict(native=74, retry=retry, first_text="关灯方式")):
            self.assertEqual(check(**opts), [*old, *options])
        for i, change in [(0, dict(box=[60, 32, 29, 30])), (0, dict(text="关灯")),
                          (1, dict(confidence=1)), (1, dict(box=[94, 32, 25, 30])),
                          (2, dict(text="类型")), (2, dict(confidence=79))]:
            header = old.copy()
            header[i] = dict(old[i], **change)
            self.assertEqual(check(header=header), [*header, *options])
        for opts in (dict(packed="关灯方式"), dict(native=79), dict(second="关灯方式")):
            self.assertEqual(check(**opts), [*old, *options])
        with self.assertRaisesRegex(RuntimeError, "duplicate"):
            check(extra=[dict(word("关", 42, 90, 30), box=[90, 330, 30, 20])])
        rgb[32:62, 120] = 0
        self.assertEqual(check(), [*old, *options])
