"""Read-only context can never restore an editable or missing goal field."""
from copy import deepcopy
from unittest import TestCase, skipUnless
from unittest.mock import Mock, patch

from autonomous import Candidate
from board_context import moved_label
from pocket_dive import Frame, NativeOCRObservation

try:
    import cv2
    import numpy as np
except ImportError:
    np = None


def frame(rgb):
    return Frame(rgb.shape[1], rgb.shape[0], rgb.tobytes())


def token(text, score, index, *box):
    return dict(text=text, line=[str(index)], confidence=score, box=list(box))


@skipUnless(np is not None, "requires optional OpenCV and NumPy")
class BoardContext(TestCase):
    def setUp(self):
        self.goals = {"颜色": "浅紫", "材质": "布料"}
        self.identity = ("图层", ("颜色", "材质", "间距"), {("材质", "颜色")})
        self.rows = [Candidate(i, k, 200, 100*i)
                     for i,k in enumerate(("图层", "颜色依赖材质", "材质=布料", "颜色", "材质"), 1)]
        old = np.full((260, 240, 3), 255, np.uint8)
        old[110:130, 40:80] = 0
        old[110:130, 59:61] = 255
        label = dict(token("间距", 98, 0, 40,110,40,20), line=["compact","4"])
        self.ref = NativeOCRObservation(frame(old), "chi_sim", [label])
        self.now = np.full_like(old, 255)
        self.now[180:200, 120:160] = old[110:130, 40:80]
        self.words = [token("上", 30, 1, 120,180,19,20), token("xx", 96, 2, 145,185,8,10)]

    def observe(self, *, terminal="样品", value="间距", source=93, score=96):
        read = Mock(side_effect=[[token(value,source,1,p,p,40,20)] for p in (2,4)])
        with patch("ocr_rows.read_rows", return_value={0: ("间距",score)}):
            return moved_label(self.ref, self.identity, self.goals, terminal,
                               frame(self.now), self.words, self.rows, read)

    def test_requires_whole_label_agreement_and_keeps_raw_tokens(self):
        original = deepcopy(self.words)
        self.assertEqual(self.observe(), ("间距",140,190))
        self.assertEqual(self.words, original)
        self.assertIsNone(self.observe(terminal="间距"))
        self.assertIsNone(self.observe(source=89))
        self.assertIsNone(self.observe(score=89))
        self.assertIsNone(self.observe(value="间隔"))
        self.words[0]["confidence"] = 86
        self.assertIsNone(self.observe())

    def test_changed_or_duplicated_pixels_fail_closed(self):
        self.now[184,125,0] = 1
        self.assertIsNone(self.observe())
        self.now[184,125,0] = 0
        self.now[80:100, 120:160] = self.now[180:200, 120:160]
        self.assertIsNone(self.observe())

    def test_never_fills_a_missing_goal_or_reinterprets_a_modified_board(self):
        self.goals["颜色"] = "间距"
        self.assertIsNone(self.observe())
        self.goals["颜色"] = "浅紫"
        self.rows[0] = Candidate(1, "其他", 200, 100)
        self.assertIsNone(self.observe())
        self.rows[0] = Candidate(1, "图层", 200, 100)
        self.rows.pop()
        self.assertIsNone(self.observe())
