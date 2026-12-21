from argparse import Namespace
import hashlib
from pathlib import Path
from unittest import TestCase, mock

from pocket_dive import Frame, locate_text_on_frame, zoom_for_ocr, zoom_recovery_language


def word(text, box, confidence=99):
    return {"text":text,"box":box,"confidence":confidence}


class ZoomOCRTest(TestCase):
    def test_real_enlargement_and_bounded_coordinates(self):
        source = Frame(36,48,b"\xff"*(36*48*3))
        zoom = zoom_for_ocr(source)
        self.assertEqual((zoom.width,zoom.height),(72,96))
        self.assertEqual(zoom.rgb,b"\xff"*(72*96*3))
        self.assertIsNone(zoom_for_ocr(Frame(5000,5000,b"")))

    def test_script_choice_never_adds_an_unconfigured_language(self):
        self.assertEqual(zoom_recovery_language("筛选", "chi_sim+eng"), "chi_sim")
        self.assertEqual(zoom_recovery_language("筛选", "eng"), "eng")
        self.assertEqual(zoom_recovery_language("关闭 2", "chi_sim+eng"), "chi_sim+eng")

    def test_recovery_maps_coordinates_and_respects_conflicts(self):
        frame = Frame(101,101,b"")
        zoom = Frame(202,202,b"")
        args = Namespace(target_text="PAPER",lang="eng")
        recovered = [word("PAPER",[40,60,40,40])]
        evidence = []
        with mock.patch("pocket_dive.zoom_for_ocr",return_value=zoom), \
                mock.patch("pocket_dive.ocr",side_effect=[[],recovered]):
            self.assertEqual(locate_text_on_frame(frame,args,[],evidence),[(300,400)])
            self.assertEqual(evidence[0].box,(20,30,20,20))
        with mock.patch("pocket_dive.zoom_for_ocr",return_value=zoom), \
                mock.patch("pocket_dive.ocr",side_effect=[[word("PIPER",[20,30,20,20])],recovered]):
            self.assertEqual(locate_text_on_frame(frame,args,[]),[])

    def test_duplicate_candidates_no_zoom_overrides(self):
        args = Namespace(target_text="PAPER",lang="eng")
        frame = Frame(400,400,b"")
        words = [word("PAPER",[20,30,50,20]),word("PAPER",[260,30,50,20])]
        with mock.patch("pocket_dive.zoom_for_ocr") as zoom:
            self.assertEqual(len(locate_text_on_frame(frame,args,words)),2)
            zoom.assert_not_called()

    def test_preregistered_corpus_is_unchanged(self):
        path = Path(__file__).resolve().parents[1] / "tools/benchmark_holdout_v3.py"
        self.assertEqual(hashlib.sha256(path.read_bytes()).hexdigest(),
                         "06aaab2f3c46dca2d1d5596e59fd593cafa98e7b3ee9137eadfe8625807900ea")
