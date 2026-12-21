from argparse import Namespace
from io import StringIO
from pathlib import Path
from unittest import TestCase, mock
import contextlib
import hashlib

from locator import corroborated_sparse_hits, label_hits
from pocket_dive import Frame, observe, verify_tap


def token(text,x,y=20,w=42,h=20,confidence=99):
    return {"text":text,"box":[x,y,w,h],"confidence":confidence}


point = lambda x,y: (x,y)


class LabelTests(TestCase):
    def test_complete_labels_only_and_nearby_controls(self):
        line = [token("OPEN",10),token("DOCUMENT",60,w=92),token("OPEN",230)]
        self.assertEqual(label_hits("OPEN",line,point),[(251,30)])
        self.assertEqual(label_hits("OPEN DOCUMENT",line,point),[(81,30)])
        self.assertEqual(label_hits("DOCUMENT",line,point),[])
        self.assertEqual(label_hits("OPEN",line+[token("OPEN",10,y=100)],point),[(251,30),(31,110)])

    def test_chinese_spacing_and_confusable_digits(self):
        han = [token("查",20,w=20),token("看",45,w=20),token("备份",72,w=40)]
        self.assertEqual(label_hits("查看备份",han,point),[(66,30)])
        self.assertEqual(label_hits("查看",han,point),[])
        self.assertEqual(label_hits("查看备份",han[:-1]+[token("备份",72,w=40,confidence=61)],point),[])
        a = [token("VOLUME",50,w=70),token("82",125,w=28)]
        b = [token("VOLUME",50,w=70),token("28",125,w=28)]
        self.assertEqual(corroborated_sparse_hits("VOLUME 28",a,b,point),[])

    def test_sparse_does_not_override_confident_longer_label(self):
        full = [token("OPEN",20),token("DOCUMENT",66,w=95)]
        short = [token("OPEN",20)]
        self.assertEqual(corroborated_sparse_hits("OPEN",full,short,point),[])
        self.assertEqual(corroborated_sparse_hits("OPEN",[],short,point),[(41,30)])
        self.assertEqual(len(corroborated_sparse_hits("OPEN",[],short+[token("OPEN",230)],point)),2)

    def test_ambiguous_text_never_goes_to_template_or_vlm(self):
        args = Namespace(target_text="OPEN", lang="eng", model="model", icon_template="known.png",
                         omniparser="test", apply=False)
        with mock.patch("pocket_dive.ocr",return_value=[token("OPEN",20),token("OPEN",230)]), \
                mock.patch("pocket_dive.icon_hit") as icon, mock.patch("pocket_dive.think") as vlm, \
                contextlib.redirect_stdout(StringIO()):
            self.assertEqual(observe(args,None,Frame(400,300,b"")),{"action":"stop"})
            icon.assert_not_called()
            vlm.assert_not_called()

    def test_expected_result_can_contain_old_label_and_scope_is_local(self):
        before = Frame(400,300,b"")
        args = Namespace(target_text="SAVE",expect_text="ITEM SAVED",lang="eng",target_region="top-left")
        old = [token("SAVE",20)]
        after = [token("ITEM",20),token("SAVED",65,w=48),token("SAVE",230,y=230)]
        # A remaining same-name target in a different explicit region is not the old target.
        with mock.patch("pocket_dive.ocr",side_effect=[old,after]), contextlib.redirect_stdout(StringIO()) as output:
            fn = verify_tap(args,mock.Mock(spec=["assert_foreground"]),before,lambda seq,t:(2,before))
            fn(1)
            self.assertIn('"verified": true',output.getvalue())
        args = Namespace(target_text="COMPLETE",expect_text="JOB COMPLETE",lang="eng")
        for prev, final in [
            ([token("COMPLETE",20,w=80)], [token("JOB",20,w=32),token("COMPLETE",55,w=80)]),
        ]:
            with mock.patch("pocket_dive.ocr",side_effect=[prev,final]), contextlib.redirect_stdout(StringIO()) as out:
                verify_tap(args,mock.Mock(spec=["assert_foreground"]),before,lambda seq,t:(2,before))(1)
                self.assertIn('"verified": true',out.getvalue())

    def test_frozen_corpus_identity(self):
        frozen = Path(__file__).resolve().parents[1] / "tools/benchmark_holdout.py"
        self.assertEqual(hashlib.sha256(frozen.read_bytes()).hexdigest(),
                         "d4e6c906d1d5ef2a6d0dba2df66a930bcad85e124ae79ace0804ad7ec51873f5")
