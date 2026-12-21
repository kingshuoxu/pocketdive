from argparse import Namespace
import contextlib
import io
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from locator import icon_hit, target_from_task, text_hits
from pocket_dive import Frame, observe


class Locators(unittest.TestCase):
    def test_simple_intent_only(self):
        self.assertEqual(target_from_task("点击「下一步」"), "下一步")
        self.assertEqual(target_from_task('Tap "Search"'), "Search")
        self.assertIsNone(target_from_task("点击「下一步」然后付款"))
        self.assertIsNone(target_from_task("打开设置，把字体调大一点"))

    def test_exact_span_confidence_and_no_cross_line(self):
        def word(text, x, confidence=99, line=1, index=1):
            return {"text":text,"box":[x,20,10,10],"confidence":confidence,
                    "line":[line],"word_number":index}
        words = [word("Continue",10), word("setup",30,index=2)]
        point = lambda x,y:(x,y)
        self.assertEqual(text_hits("continue SETUP", words, point),[(25,25)])
        self.assertEqual(text_hits("Continue setup", words[:1]+[word("setup",30,line=2)], point),[])
        self.assertEqual(text_hits("Continue setup", words[:1]+[word("setup",30,index=3)], point),[])
        self.assertEqual(text_hits("Continue", [word("Continue",10,54)], point),[])
        self.assertEqual(len(text_hits("Continue",words+[word("Continue",50,line=2)],point)),2)
        self.assertEqual(text_hits("下一步", [word("下",10),word("一步",20,index=2)],point),[(20,25)])

    def test_router_priority_and_fallback(self):
        frame = Frame(101,101,b"")
        configs = Namespace(lang="eng", model="fixture", target_text="Search", icon_template="known.png",
                            task="Search", endpoint="test", structured_json=False, apply=False)
        token = {"text":"Search","center":[297,396],"box":[20,30,20,20],"confidence":99}
        with patch("pocket_dive.ocr", return_value=[token]) as ocr, \
             patch("pocket_dive.icon_hit",return_value=(50,50)) as icon, \
             patch("pocket_dive.think",return_value={"action":"stop"}) as vlm, \
             contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
            self.assertEqual(observe(configs,None,frame),{"action":"tap","x":300,"y":400})
            icon.assert_not_called()
            vlm.assert_not_called()
            ocr.return_value=[]
            self.assertEqual(observe(configs,None,frame),{"action":"tap","x":500,"y":500})
            vlm.assert_not_called()
            icon.return_value=None
            self.assertEqual(observe(configs,None,frame),{"action":"stop"})
            vlm.assert_called_once()

    def test_known_icon_and_duplicate_real_template_matching(self):
        import cv2
        import numpy as np
        canvas=np.full((100,120,3),255,dtype=np.uint8)
        template=np.full((20,20),255,dtype=np.uint8)
        cv2.circle(template,(10,10),7,0,2)
        cv2.line(template,(10,4),(10,16),0,2)
        cv2.line(template,(4,10),(16,10),0,2)
        canvas[22:42,44:64,:]=template[:,:,None]
        with tempfile.TemporaryDirectory() as folder:
            name=str(Path(folder)/"icon.png")
            self.assertTrue(cv2.imwrite(name,template))
            self.assertEqual(icon_hit(Frame(120,100,canvas.tobytes()),name),(53.5,31.5))
            canvas[60:80,14:34,:]=template[:,:,None]
            self.assertIsNone(icon_hit(Frame(120,100,canvas.tobytes()),name))
