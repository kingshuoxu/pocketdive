import unittest
from unittest.mock import patch
import numpy as np
import cv2
from pocket_dive import Frame, norm
from pocketdive_routes.cells import isolated_pair, _thin_artifact
def token(text,confidence,box):
    return dict(text=text,confidence=confidence,box=box,line=["1"],word_number=1)


class PairTests(unittest.TestCase):
    def test_shallow_bar_can_only_cover_existing_fragments(self):
        key = "果树"
        box = 30, 30, 60, 30
        row = [token("果", 15, [30,30,27,30]), token("|",96,[29,30,41,9]),
               token("村",0,[63,30,27,30])]
        self.assertTrue(_thin_artifact(row, box, key, (27,33)))
        for i, change in ((0, dict(text="人")), (2, dict(confidence=1)), (1, dict(text="一")),
                          (1,dict(box=[45,30,2,30])), (2,dict(box=[40,30,27,30]))):
            wrong = list(row)
            wrong[i] = dict(wrong[i], **change)
            self.assertFalse(_thin_artifact(wrong, box, key, (27,33)))

    def test_blank_control_bounds_and_duplicate_veto(self):
        image = np.full((400,200,3), 242, np.uint8)
        image[85:155, 10:190] = 255
        for x in (80,102):
            image[110:130,x:x+18:2] = image[110:130,x+17] = 0
        f = Frame(200,400,image.tobytes())
        key = "青竹"
        t = token(key,91,[80,110,40,20])
        def run(read, old=(), others=()):
            return isolated_pair(f,image,(80,110,40,20),[],old,others,read,norm,cv2,np,heading=False)

        def rec(frame,lang,psm):
            scale = frame.width//44
            return [token(key,84,[2*scale,2*scale,40*scale,20*scale])]

        with patch("ocr_rows.read_rows",return_value={0:(key,99)}), \
             patch("pocketdive_routes.cells._literal",return_value=True):
            self.assertEqual(run(rec)["text"],key)
            self.assertIsNone(run(rec,old=[t]))
            with self.assertRaises(RuntimeError):
                run(rec,others=[t])
            self.assertIsNone(run(lambda *a,**kw: []))
            self.assertIsNone(run(lambda *a,**kw: [dict(t,confidence=79)]))
            image[99,58] = 0
            self.assertIsNone(run(rec))
