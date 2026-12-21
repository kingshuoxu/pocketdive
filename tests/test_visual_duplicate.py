import hashlib
from pathlib import Path
import subprocess
from unittest import TestCase, mock
from argparse import Namespace

from pocket_dive import AmbiguousVisualTarget, Frame, check_lossless_target, norm
from visual_duplicate import has_visual_twin


def draw(*labels):
    font = "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"
    filters = ["color=white:size=480x640"]
    for text,x,y in labels:
        filters.append(f"drawtext=fontfile={font}:text='{text}':fontsize=32:fontcolor=black:x={x}:y={y}")
    output = subprocess.check_output(["ffmpeg","-hide_banner","-loglevel","error","-f","lavfi","-i",",".join(filters),
                                      "-frames:v","1","-threads","1","-pix_fmt","rgb24","-f","rawvideo","-"])
    return Frame(480,640,output)


class VisualDuplicateTest(TestCase):
    def test_duplicate_evidence_without_textual_detection(self):
        frame = draw(("RENDER",40,100),("RENDER",270,350))
        point = lambda x,y:(norm(x,frame.width),norm(y,frame.height))
        self.assertTrue(has_visual_twin(frame,(40,100,140,25),point))
        self.assertFalse(has_visual_twin(frame,(40,100,140,25),point,"top-left"))
        single = draw(("RENDER",40,100),("SETTINGS",270,350))
        self.assertFalse(has_visual_twin(single,(40,100,140,25),point))
        word = {"text":"RENDER","box":[40,100,140,25],"confidence":99}
        coords = dict(zip(("x","y"),point(110,112.5)))
        with mock.patch("pocket_dive.ocr", return_value=[word]):
            with self.assertRaises(AmbiguousVisualTarget):
                check_lossless_target(Namespace(target_text="RENDER",lang="eng"),frame,coords)

    def test_longer_label_and_similar_numeric_label_are_not_twins(self):
        frame = draw(("VIEW",30,100),("VIEW REPORT",220,350))
        point = lambda x,y:(norm(x,frame.width),norm(y,frame.height))
        self.assertTrue(has_visual_twin(frame,(30,100,87,25),point))
        self.assertFalse(has_visual_twin(frame,(30,100,87,25),point,longer_labels=[(216,345,220,36)]))
        numbers = draw(("TRACK 21",25,100),("TRACK 27",250,350))
        self.assertFalse(has_visual_twin(numbers,(25,100,150,25),point))

    def test_holdout_v2_unmodified(self):
        root = Path(__file__).resolve().parents[1]
        frozen = root / "tools/benchmark_holdout_v2.py"
        self.assertEqual(hashlib.sha256(frozen.read_bytes()).hexdigest(),
                         "1d27c4b1508270565d873807f7aaf756ed5f044e4e6609b5b337ca092a906325")


    def test_holdout_v3_unmodified(self):
        root = Path(__file__).resolve().parents[1]
        frozen = root / "tools/benchmark_holdout_v3.py"
        self.assertEqual(hashlib.sha256(frozen.read_bytes()).hexdigest(),
                         "06aaab2f3c46dca2d1d5596e59fd593cafa98e7b3ee9137eadfe8625807900ea")
