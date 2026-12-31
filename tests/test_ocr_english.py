"""Synthetic pixel geometry and negative controls for English row corroboration."""
from types import SimpleNamespace
from unittest import TestCase, skipUnless
from unittest.mock import patch, Mock

from locator import label_hits
from ocr_english import recognize_english
from pocket_dive import Frame, check_lossless_target, norm

try:
    import cv2
    import numpy as np
except ImportError:
    np = None


def token(key, box, confidence=92):
    return dict(text=key, box=list(box), confidence=confidence)


@skipUnless(np is not None, "optional vision dependencies required")
class EnglishRowTest(TestCase):
    def setUp(self):
        self.a = token("Color", (20, 30, 80, 20))
        self.b = token("Violet", (100, 96, 70, 20))
        self.c = token("Red", (20, 172, 40, 20), 47)
        self.capture = np.full((300, 240, 3), 255, np.uint8)
        for t in [self.a,self.b,self.c]:
            x,y,w,h = t["box"]
            self.capture[y:y+h,x:x+w:2] = 0
            self.capture[y:y+h,x+w-1] = 0

    def frame(self):
        return Frame(240,300,self.capture.tobytes())

    def read(self, *, first=None, second=None, sparse=None, original=None):
        primary = [self.a,self.b] if original is None else original
        pages = [[self.a,self.b,self.c] if sparse is None else sparse,
                 [token("Red", (2,2,40,20))] if first is None else first,
                 [token("Red", (6,6,40,20), 85)] if second is None else second]
        self.reader = Mock(side_effect=pages)
        return recognize_english(self.frame(),primary,self.reader,norm)

    def test_missing_word_requires_two_crops_and_one_full_frame_anchor(self):
        result = self.read()
        self.assertEqual([t["text"] for t in result], ["Color","Violet","Red"])
        self.assertEqual(result[-1]["confidence"],85)
        self.assertEqual(result[-1]["box"],self.c["box"])
        self.assertEqual(label_hits("Red",result,lambda x,y:(x,y)),[(40,182)])
        self.assertEqual([call.kwargs["psm"] for call in self.reader.call_args_list], [11,7,7])
        self.assertEqual([call.args[0].width for call in self.reader.call_args_list], [240,44,52])
        self.assertEqual(self.c["confidence"],47)

    def test_partial_low_or_conflicting_evidence_is_not_promoted(self):
        for changes in [
            dict(first=[]), dict(second=[]),
            dict(second=[token("Reed", (6,6,40,20))]),
            dict(first=[token("Red", (2,2,39,20))]),
            dict(second=[token("Red",(6,6,40,20),79)]),
            dict(first=[token("Red",(2,2,40,20),85)]),
            dict(sparse=[self.a,self.b]), dict(sparse=[self.a,self.b,dict(self.c,confidence=34)]),
            dict(sparse=[self.a,self.b,dict(self.c,text="Reed")]),
            dict(sparse=[self.a,self.b,self.c,token("Red",(20,240,40,20))]),
            dict(sparse=[self.a,dict(self.b,text="Other"),self.c]),
        ]:
            with self.subTest(changes=changes):
                self.assertEqual(self.read(**changes),[self.a,self.b])

    def test_no_promoting_weak_conflicts_or_duplicates(self):
        for text in ("Red","Rose"):
            primary = [self.a,self.b,dict(self.c,text=text,confidence=41)]
            self.assertEqual(self.read(original=primary),primary)
        original = [self.a,dict(self.b,text="Red")]
        self.assertEqual(self.read(original=original, sparse=[*original,self.c]),original)
        self.capture[171,45] = 0
        self.assertEqual(self.read(),[self.a,self.b])

    def verify_title(self, *, heading="Color", pair=("color",98), sparse=None, score=95):
        body = [dict(self.b,text="Tint: Gray"),dict(self.c,text="Tone: Cool",confidence=96)]
        page = [self.a,*body] if sparse is None else sparse
        crop = token(heading,(6,6,80,20),score)
        with patch("ocr_rows.read_rows",return_value={0:pair}):
            result = recognize_english(self.frame(),body,Mock(side_effect=[[crop],page]),norm)
        return body,result

    def test_summary_title_is_never_a_touch_target(self):
        original,result = self.verify_title()
        self.assertTrue(result[0]["readback_only"])
        self.assertEqual(result[1:],original)
        with patch("pocket_dive.ocr",return_value=result),self.assertRaisesRegex(RuntimeError,"readback-only"):
            check_lossless_target(SimpleNamespace(lang="eng",target_text="color"),self.frame(),{})
        with self.assertRaisesRegex(RuntimeError,"conflicting"):
            self.verify_title(heading="Coat")
        with self.assertRaisesRegex(RuntimeError,"conflicting"):
            self.verify_title(pair=("coat",96))
        for changes in [dict(pair=("color",89)),
                        dict(score=79),dict(sparse=[]),dict(sparse=[dict(self.a,confidence=78)])]:
            body,result = self.verify_title(**changes)
            self.assertEqual(body,result)

    def test_four_read_consensus_handles_one_pale_anti_alias_edge_only(self):
        self.capture[30:50,20] = 146
        body = [dict(self.b,text="Tint: Gray"),dict(self.c,text="Tone: Cool",confidence=96)]
        title = token("Color",(21,30,79,20),36)
        crop = token("Color",(6,6,80,20),74)
        page = [title,*body]
        def verify(pair=("color",99), second=("color",99), isolated=crop):
            with patch("ocr_rows.read_rows",side_effect=[{0:pair},{0:second}]):
                return recognize_english(self.frame(),page,Mock(return_value=[isolated]),norm)
        verified = verify()
        self.assertTrue(verified[0]["readback_only"])
        self.assertEqual(verified[1:],body)
        for opts in [dict(pair=("colors",99)),dict(second=("coat",99)),dict(pair=("color",97)),
                     dict(second=("color",97))]:
            self.assertEqual(verify(**opts),page)
        with self.assertRaisesRegex(RuntimeError,"conflicting"):
            verify(isolated=dict(crop,text="Coat",confidence=91))
        self.capture[33,20] = 10
        self.assertEqual(verify(),page)

    def test_attached_pale_tip_requires_four_strong_reads_and_stays_read_only(self):
        # Page segmentation misses the pale first row. Band detection
        # independently drops a single bottom-edge pixel from its last row.
        self.capture[30,20:100] = 142
        self.capture[50,26] = 151
        body = [dict(self.b,text="Tint: Gray"),dict(self.c,text="Tone: Cool",confidence=96)]
        page = [token("Color",(20,31,80,19),51),*body]

        def verify(pair=("color",99), second=("color",99), isolated="Color"):
            readings = iter([pair, pair, second, second])

            def predict(engine, crops, np):
                return (next(readings) for _ in crops)

            # Preserve the real band, margin, and crop checks. Stub only
            # the character recognizers so no model is required by CI.
            crop = token(isolated,(4,4,80,21),95)
            with patch("ocr_rows._engine", return_value=object()), patch(
                    "ocr_rows._predict", side_effect=predict):
                return recognize_english(self.frame(),page,Mock(return_value=[crop]),norm)

        result = verify()
        self.assertEqual(result[0]["box"],[20,30,80,21])
        self.assertEqual(result[0]["confidence"],99)
        self.assertTrue(result[0]["readback_only"])
        self.assertEqual(result[1:],body)
        with patch("pocket_dive.ocr",return_value=result), self.assertRaisesRegex(
                RuntimeError,"readback-only"):
            check_lossless_target(SimpleNamespace(lang="eng",target_text="color"),self.frame(),{})
        for changes in (dict(pair=("coat",99)),dict(second=("coat",99)),
                        dict(pair=("color",97)),dict(second=("color",97))):
            self.assertEqual(verify(**changes),page)
        with self.assertRaisesRegex(RuntimeError,"conflicting"):
            verify(isolated="Coat")
        self.capture[50,26] = 80
        self.assertEqual(verify(),page)
        self.capture[50,26] = 255
        self.capture[50,27] = 151  # detached from the row above
        self.assertEqual(verify(),page)
        self.capture[50,27] = 255
        self.capture[50,26] = 151
        self.capture[51,35] = 145  # extra ink remains in the expanded margin
        self.assertEqual(verify(),page)

    def test_strong_summary_titles_cannot_be_used_as_controls(self):
        body = [dict(self.b,text="Tint: Gray"),dict(self.c,text="Tone: Cool",confidence=96)]
        heading = [token("Color",(20,30,50,20)),token("List",(78,30,32,20))]
        for title in [[self.a],heading]:
            page = [*title,*body]
            result = recognize_english(self.frame(),page,Mock(side_effect=AssertionError),norm)
            self.assertEqual(result[len(title):],body)
            self.assertEqual([t["text"] for t in result[:len(title)]],[t["text"] for t in title])
            key = " ".join(t["text"] for t in title)
            self.assertEqual(label_hits(key,result,lambda x,y:(x,y)),label_hits(key,page,lambda x,y:(x,y)))
            with patch("pocket_dive.ocr",return_value=result):
                for text in [key,*[t["text"] for t in title]]:
                    with self.assertRaisesRegex(RuntimeError,"readback-only"):
                        check_lossless_target(SimpleNamespace(lang="eng",target_text=text),self.frame(),{})
