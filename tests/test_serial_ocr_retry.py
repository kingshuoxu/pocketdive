import subprocess
from unittest import TestCase
from unittest.mock import patch

from autonomous import serial_transition_read, SafeStop
from pocket_dive import _ocr_timeout, serial_ocr_window


class SerialReadTest(TestCase):
    def test_budget_is_remaining_and_scope_restored(self):
        with patch('pocket_dive.time.monotonic',return_value=100):
            self.assertEqual(_ocr_timeout(),12)
            with serial_ocr_window(160):
                self.assertEqual(_ocr_timeout(),20)
                with serial_ocr_window(102):
                    self.assertEqual(_ocr_timeout(),2)
                self.assertEqual(_ocr_timeout(),20)
            with self.assertRaises(subprocess.TimeoutExpired), serial_ocr_window(99):
                _ocr_timeout()
            self.assertEqual(_ocr_timeout(),12)

    def test_no_substitution_between_sources(self):
        trace=[]
        def measure(key,fn,frame,lang):
            trace.append((key,frame,_ocr_timeout()))
            return fn(frame,lang)
        def video(frame,lang): return [frame]
        def native(frame,lang): return [frame],"fresh"
        with patch('autonomous.time.monotonic',return_value=90):
            result=serial_transition_read(measure,video,native,17,18,"chi_sim",110)
            self.assertEqual(result,([17],[18],"fresh"))
            self.assertEqual(trace,[('verification_video_ocr',17,20),('verification_native_ocr',18,20)])
        self.assertEqual(_ocr_timeout(),12)

    def test_veto_and_expiry_never_produce_readback(self):
        def read(key,fn,*args):return fn(*args)
        def veto(*args):raise SafeStop("conflict")
        with self.assertRaisesRegex(SafeStop,"conflict"):
            serial_transition_read(read,lambda *a:[],veto,2,3,"eng",100)
        with self.assertRaisesRegex(SafeStop,"expired"):
            serial_transition_read(read,lambda *a:[],lambda *a:([],None),2,3,"eng",-1)
        self.assertEqual(_ocr_timeout(),12)
