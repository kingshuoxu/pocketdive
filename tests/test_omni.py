from argparse import Namespace
import base64
import contextlib
from http.server import BaseHTTPRequestHandler, HTTPServer
import io
import json
import threading
import unittest
from unittest.mock import patch

from omni_client import locate, locate_icon, parse_url
from pocket_dive import Frame, observe

SEARCH={"type":"icon","interactivity":True,"content":"A magnifying glass icon.","bbox":[.1,.2,.3,.4]}

class Omni(unittest.TestCase):
    def test_icon_caption_and_box_must_be_unique_interactive_and_valid(self):
        self.assertEqual(locate([SEARCH],"搜索"),(200,300))
        other = dict(SEARCH,bbox=[.7,.1,.9,.3])
        self.assertIsNone(locate([SEARCH,other],"搜索"))
        self.assertEqual(locate([SEARCH,other],"搜索","top-right"),(799,200))
        for bad in ([SEARCH,SEARCH], [dict(SEARCH,interactivity=False)], [dict(SEARCH,bbox=[0,0,2,1])],
                    [dict(SEARCH,bbox=[0,0,float("nan"),1])], [dict(SEARCH,content="green shape")],
                    [dict(SEARCH,type="text")]):
            self.assertIsNone(locate(bad,"搜索"))
        for u in ["https://127.0.0.1:1234", "http://127.0.0.1.example:1234", "http://127.0.0.1:1234/some/route"]:
            with self.assertRaises(ValueError): parse_url(u)

    def test_loopback_parse_contract(self):
        calls=[]
        class Server(BaseHTTPRequestHandler):
            def do_POST(self):
                raw=json.loads(self.rfile.read(int(self.headers['Content-Length'])))
                calls.append((self.path,base64.b64decode(raw['base64_image'])))
                b=json.dumps({'parsed_content_list':[SEARCH],'latency':0}).encode()
                self.send_response(200);self.end_headers();self.wfile.write(b)
            def log_message(self,*_):pass
        with HTTPServer(('127.0.0.1',0),Server) as srv:
            t=threading.Thread(target=srv.serve_forever,daemon=True)
            t.start()
            try:
                self.assertEqual(locate_icon(Frame(1,1,b"\0\0\0"),f'http://127.0.0.1:{srv.server_port}',"搜索"),(200,300))
                self.assertEqual(calls[0][0],"/parse/")
                self.assertTrue(calls[0][1].startswith(b'\x89PNG'))
            finally:
                srv.shutdown()
                t.join(timeout=3)

    def test_ocr_skips_omni_and_omni_skips_vlm(self):
        cfg=Namespace(target_text="Search",task="Search",lang="eng",icon_template=None,
                      model="model",endpoint="stub",omniparser="stub",structured_json=False,apply=False)
        frame=Frame(101,101,b"")
        token={"text":"Search","box":[10,10,20,20],"center":[200,200],"confidence":99}
        with (patch("pocket_dive.ocr",return_value=[token]) as ocr,
              patch("pocket_dive.locate_icon",return_value=(500,500)) as omni,
              patch("pocket_dive.think",return_value={"action":"stop"}) as vlm,
              contextlib.redirect_stdout(io.StringIO()),contextlib.redirect_stderr(io.StringIO())):
            self.assertEqual(observe(cfg,None,frame),{"action":"tap","x":200,"y":200})
            omni.assert_not_called()
            vlm.assert_not_called()
            ocr.return_value=[]
            self.assertEqual(observe(cfg,None,frame),{"action":"tap","x":500,"y":500})
            omni.assert_called_once()
            vlm.assert_not_called()
            omni.side_effect=OSError("unavailable")
            self.assertEqual(observe(cfg,None,frame),{"action":"stop"})
            vlm.assert_called_once()
