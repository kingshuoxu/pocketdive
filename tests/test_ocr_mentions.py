"""A verified relation may explain only its endpoints, never another button."""
from types import SimpleNamespace
from unittest import TestCase, skipUnless
from unittest.mock import Mock, patch

from ocr_fallback import _verify_mentions
from pocket_dive import AmbiguousVisualTarget, Frame, check_lossless_target, norm

try:
    import cv2
    import numpy as np
except ImportError:
    np = None


@skipUnless(np is not None, "requires optional OpenCV and NumPy")
class MentionGuard(TestCase):
    def setUp(self):
        self.rgb = np.full((260, 220, 3), 255, np.uint8)
        # Repeat the exact same two glyph masks within the longer row.
        rng = np.random.default_rng(0)
        for i in range(6):
            mask = rng.integers(0, 2, (20, 18, 1), dtype=np.uint8)
            self.rgb[30:50, 30+20*i:48+20*i] = mask * 255
        self.rgb[100:120, 40:80] = self.rgb[30:50, 110:150]
        self.rgb[150:170, 40:80] = self.rgb[30:50, 30:70]
        self.text = "亮度依赖电源"
        self.box = (30, 30, 118, 20)
        self.buttons = [dict(text=k, confidence=95, box=[40,y,38,20], verified_han_row=True)
                        for k,y in (("电源",100),("亮度",150))]

    def verify(self, source=93, weak=40, changed=None, pair=96, compact=True, extra=()):
        frame = Frame(220, 260, self.rgb.tobytes())
        words = [dict(text=self.text, confidence=98, box=list(self.box)), *self.buttons, *extra]
        def line(pad):
            return [dict(text=self.text, confidence=source, line=[1], box=[pad,pad,118,20])]
        read = Mock(side_effect=[line(7),line(10)])
        with patch("ocr_rows.read_rows", return_value={0: (self.text, pair)}):
            _verify_mentions(frame, self.rgb, [self.box], words, [{0:(changed or self.text, weak)}],
                             {0:(self.text,97)}, {0} if compact else set(), read, cv2, np)
        return words

    def test_attests_only_literal_endpoints_with_two_strong_crops(self):
        verified = self.verify()
        self.assertEqual(verified[0]["verified_han_mentions"], ("亮度", "电源"))
        self.assertTrue(verified[0]["readback_only"])
        self.assertEqual(verified[1:], self.buttons)
        for options in (dict(source=89), dict(pair=89), dict(changed="亮度依赖电池"),
                        dict(compact=False), dict(extra=[dict(self.buttons[0], confidence=1)])):
            self.assertNotIn("verified_han_mentions", self.verify(**options)[0])
        self.rgb[30:50, 65:75] = 255
        self.assertNotIn("verified_han_mentions", self.verify()[0])

    def test_real_visual_duplicate_still_blocks_and_relation_cannot_authorize_touch(self):
        words = self.verify()
        args = SimpleNamespace(lang="chi_sim", target_text="电源", target_region=None)
        point = dict(x=norm(59,220), y=norm(110,260))
        def check(rows):
            with patch("pocket_dive.ocr", return_value=rows):
                check_lossless_target(args, Frame(220,260,self.rgb.tobytes()), point)
        with self.assertRaises(AmbiguousVisualTarget):
            check(self.verify(source=89))
        check(words)
        self.rgb[210:230, 40:80] = self.rgb[100:120, 40:80]
        with self.assertRaises(AmbiguousVisualTarget):
            check(words)
        args.target_text = self.text
        with self.assertRaisesRegex(RuntimeError, "readback-only"):
            check(words)
