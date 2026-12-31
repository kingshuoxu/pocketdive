import unittest
from types import SimpleNamespace
from unittest.mock import patch

import cv2
import numpy as np
from pocket_dive import Frame, check_lossless_target
from pocketdive_routes.ios_rows import oversegmented, consensus, corroborate


def tok(text, box, confidence):
    return dict(text=text, box=box, confidence=confidence, line=["1"], word_number=1)


class ReadOnlyRows(unittest.TestCase):
    def test_narrow_extra_prefix_only(self):
        box = (20, 40, 80, 40)
        tiny = tok("口", [20, 40, 20, 40], 91)
        word = tok("园林", [40, 40, 60, 40], 62)
        self.assertTrue(oversegmented([tiny, word], "园林", box, 80))
        for bad in (dict(tiny, box=[20, 40, 40, 40]), dict(tiny, text="更多"),
                    dict(tiny, readback_only=True), dict(tiny, veto_labels=["林"])):
            self.assertFalse(oversegmented([bad, word], "园林", box, 80))
        for bad in (dict(word, text="园艺"), dict(word, confidence=80), dict(word, box=[38, 40, 51, 40])):
            self.assertFalse(oversegmented([tiny, bad], "园林", box, 80))

    def test_conflicts_no_confidence_pooling(self):
        img = np.zeros((40, 80, 3), np.uint8)
        with patch("pocketdive_routes.ios_rows._predict") as predict:
            for reads in ([("苹果", 99), ("平果", 99)], [("苹果", 100), ("苹果", 97)],
                          [("苹果", 100), ("苹果", 99), ("香蕉", 4)]):
                predict.return_value = reads
                self.assertIsNone(consensus(None, img, (.1, .2), 98, np, cv2))

    def test_independent_full_readings_and_veto(self):
        pixels = np.full((400, 200, 3), 255, np.uint8)
        for x in (60, 104):
            pixels[40:80, x:x+36:2] = pixels[40:80, x+35] = 0
        frame = Frame(200, 400, pixels.tobytes())
        box = (60, 40, 80, 40)
        row = [tok("口", [60, 40, 20, 40], 92), tok("园林", [80, 40, 60, 40], 66)]

        def rec(clip, lang, psm):
            pad = (clip.width-80)//2
            return [tok("园林", [pad, pad, 80, 40], 89)]

        def run(other, read=rec):
            return corroborate(frame, pixels, box, (row, other), False, read, cv2, np)

        with patch("pocketdive_routes.ios_rows._engine", return_value=True), \
             patch("pocketdive_routes.ios_rows.consensus", return_value=("园林", 99)):
            self.assertEqual(run(row), ("园林", 99))
            self.assertIsNone(run([]))
            self.assertIsNone(run([row[0], dict(row[1], text="园艺")]))
            self.assertIsNone(run(row, lambda *a, **kw: []))
            pixels[38, 64] = 0
            self.assertIsNone(run(row))

        args = SimpleNamespace(lang="chi_sim", target_text="园林")
        veto = dict(row[1], readback_only=True, veto_labels=["口", "园林"])
        with patch("pocket_dive.ocr", return_value=[veto]):
            for label in veto["veto_labels"]:
                args.target_text = label
                with self.assertRaisesRegex(RuntimeError, "cannot authorize"):
                    check_lossless_target(args, frame, {})

    def test_value_disagreement_requires_impossible_segmentation(self):
        from pocketdive_routes.ios_rows import invalid_value_boxes
        box = (20, 40, 220, 40)
        row = [tok("图案", box, 53), tok("=", [120, 36, 17, 62], 94),
               tok("蓝", [167, 36, 47, 62], 24), tok("花", [213, 36, 32, 62], 69)]

        def broken(tokens):
            return invalid_value_boxes(tokens, "图案=蓝色", box, 141, (31, 41))

        self.assertTrue(broken(row))
        # Higher confidence on agreeing tokens must not prevent independent
        # verification of the weak suffix. A reliable alternative still vetoes.
        self.assertTrue(broken([dict(row[0], confidence=93), row[1],
                                dict(row[2], confidence=90), row[3]]))
        self.assertFalse(broken([dict(row[0], text="底纹", confidence=93), *row[1:]]))
        for index, change in [(0, dict(box=[20, 40, 83, 40])), (1, dict(text="-")),
                              (2, dict(box=[161, 40, 31, 40])), (3, dict(confidence=80)),
                              (2, dict(text="黄")), (3, dict(readback_only=True))]:
            other = list(row)
            other[index] = dict(row[index], **change)
            self.assertFalse(broken(other))
