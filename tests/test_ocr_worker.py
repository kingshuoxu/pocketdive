"""Lifecycle and measurement checks. No native library required for unit tests."""
from pathlib import Path
import subprocess
import tempfile
from unittest import TestCase
from unittest.mock import patch, Mock

from evals.field4.paired import compare, PAIRS, CONTROL_FIRST
from pocket_dive import trial_ocr, Frame, ocr
from pocketdive_routes import ocr_worker as worker


class ReaderTest(TestCase):
    frame = Frame(2,1,b'abcdef')

    def test_each_read_has_new_payload_and_result(self):
        with patch.object(worker,'_Worker') as w, trial_ocr('eng') as reader:
            sock = w.return_value.channel
            sock.recv.side_effect = [b'\0\0', b'\0\1',b'A',b'\0\0\0\1',b'B']
            self.assertEqual(reader.read(self.frame,'eng',6,12),b'level\nA')
            self.assertEqual(reader.read(self.frame,'eng',6,12),b'level\nB')
            self.assertEqual(sock.sendall.call_count,2)
            self.assertEqual(reader.starts,[1,0])
        w.return_value.close.assert_called_once()

    def test_failed_worker_discards_late_reply(self):
        with patch.object(worker,'_Worker') as create, trial_ocr('eng') as reader:
            a,b=Mock(),Mock()
            a.channel.recv.side_effect=TimeoutError
            b.channel.recv.side_effect=[b'\0\0\0\1',b'C']
            create.side_effect=[a,b]
            with self.assertRaises(subprocess.TimeoutExpired):
                ocr(self.frame,'eng')
            a.close.assert_called_once()
            self.assertEqual(reader.read(self.frame,'eng',6,12),b'level\nC')
            self.assertEqual(reader.starts,[2,0])
        b.close.assert_called_once()

    def test_damaged_or_foreign_frames_are_not_recognized(self):
        with trial_ocr('eng') as reader:
            for f,lang,mode in [(Frame(3,1,b'abc'),'eng',7),(self.frame,'chi_sim',6),
                                (self.frame,'eng',0),(Frame(-2,-1,b'abcdef'),'eng',3)]:
                with self.assertRaises(ValueError):
                    reader.read(f,lang,mode,12)
            self.assertEqual(sum(reader.starts),0)
            with self.assertRaises(RuntimeError),trial_ocr('eng'):
                pass

    def test_short_and_oversized_packets_fail_closed(self):
        for result in (b'',b'\xff'*4):
            with patch.object(worker,'_Worker') as w, trial_ocr('eng'):
                w.return_value.channel.recv.return_value=result
                with self.assertRaises(RuntimeError):
                    ocr(self.frame,'eng')
                w.return_value.close.assert_called_once()

    def test_controls_cannot_rescue_an_unsuccessful_main_trial(self):
        calls=[]
        def execute(c,app,t,warm):
            calls.append((c["id"],warm))
            return dict(success=not warm)
        def run(platform,out,attempt):
            for k in sorted(PAIRS):
                self.assertFalse(attempt(dict(id=k,arm="gated"),{},k)["success"])
            return 1
        with tempfile.TemporaryDirectory() as d:
            self.assertEqual(compare(Path(d)/"out.jsonl",None,execute,run),1)
        self.assertEqual(calls,[(k,w) for k in sorted(PAIRS) for w in (k not in CONTROL_FIRST,k in CONTROL_FIRST)])
