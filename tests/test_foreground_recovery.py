import hashlib
import json
from pathlib import Path
from types import SimpleNamespace
import time
import unittest
from unittest.mock import Mock,patch

from autonomous import Candidate, NativeSource, SafeStop, run_goal, compile_operator_goal
from pocket_dive import GestureDeliveryUnknown
from recovery import ForegroundRecovery, RestartableVideo, Checkpoint
from tools.long_task_acceptance import RECOVERY_HASH
from test_autonomous import FakePhone, FixturePlanner

NONCE="a"*32
LABELS=[Candidate(1,"layout",400,200),Candidate(2,"grid",400,400)]
SIG=("grid","layout")


class RecoveryTest(unittest.TestCase):
    def test_frozen_holdout(self):
        raw=(Path(__file__).parent/"recovery/holdout-v1.json").read_bytes()
        self.assertEqual(hashlib.sha256(raw).hexdigest(),RECOVERY_HASH)
        for row in json.loads(raw):
            criteria,end=compile_operator_goal(row["goal"])
            self.assertEqual(len(criteria),len(row["pages"]))
            self.assertEqual(end,"summary")
            self.assertLessEqual(row["recoveries"],1)

    def controller(self,checkpoint=True):
        device=SimpleNamespace(assert_foreground=Mock(side_effect=RuntimeError("wrong foreground")),screenshot=Mock(return_value="still"))
        other=SimpleNamespace(assert_foreground=Mock())
        c=ForegroundRecovery(device,other,"eng",NONCE,Mock())
        if checkpoint: c.checkpoint=Checkpoint((NONCE,1,0),"still",SIG,SIG)
        return c

    def test_resume_fresh_sources_receipt_and_once_only_budget(self):
        c=self.controller();source=Mock()
        c.device.assert_foreground.side_effect=[RuntimeError("other foreground"),None,RuntimeError("other foreground")]
        with patch("recovery.activate_prepared_app") as activate,patch("recovery.native_receipt",return_value=(NONCE,1,0)) as receipt, \
             patch("recovery.fresh",return_value=(1,"video")),patch("recovery.codec_agrees",return_value=True), \
             patch("recovery.candidates",return_value=LABELS) as recognize:
            self.assertTrue(c.before_observe(source,time.monotonic()+30))
            activate.assert_called_once();self.assertEqual(receipt.call_count,2)
            self.assertEqual(recognize.call_count,2);source.open.assert_called_once()
            self.assertEqual(c.recoveries,1)
            with self.assertRaisesRegex(SafeStop,"budget exhausted"):
                c.before_observe(source,time.monotonic()+30)
            activate.assert_called_once()
        self.assertEqual(c.attempts,1)

    def test_no_recovery_from_unverified_boundary_unknown_foreground_or_changed_receipt(self):
        for kind in ("no-checkpoint","unknown-app","changed-receipt","changed-screen","unknown-activation"):
            with self.subTest(kind=kind):
                c=self.controller(kind!="no-checkpoint");source=Mock()
                if kind=="unknown-app": c.other.assert_foreground.side_effect=RuntimeError("unknown foreground")
                if kind=="changed-screen":
                    c.device.screenshot.return_value="new"
                    c.device.assert_foreground.side_effect=[RuntimeError("other foreground")]+[None]*5
                receipt=("b"*32,1,0) if kind=="changed-receipt" else (NONCE,1,0)
                with patch("recovery.activate_prepared_app",side_effect=TimeoutError() if kind=="unknown-activation" else None) as activate, \
                     patch("recovery.native_receipt",return_value=receipt),patch("recovery.fresh",return_value=(1,"video")), \
                     patch("recovery.codec_agrees",return_value=True),patch("recovery.time.sleep"),self.assertRaises((SafeStop,RuntimeError,TimeoutError)):
                    c.before_observe(source,time.monotonic()+30)
                self.assertEqual(activate.call_count,int(kind not in ("no-checkpoint","unknown-app")))
                self.assertEqual(c.recoveries,0)
                self.assertEqual(source.open.call_count,int(kind=="changed-screen"))

    def test_read_only_settling_waits_for_original_frame_and_codec(self):
        c=self.controller();source=Mock()
        c.device.assert_foreground.side_effect=[RuntimeError("other foreground")]+[None]*3
        c.device.screenshot.side_effect=["new","still","still","still"]
        with patch("recovery.activate_prepared_app") as activate,patch("recovery.native_receipt",return_value=(NONCE,1,0)) as receipt, \
             patch("recovery.fresh",side_effect=[(1,"video1"),(2,"video2"),(3,"video3")]), \
             patch("recovery.codec_agrees",side_effect=[True,False,True]),patch("recovery.candidates",return_value=LABELS) as recognize, \
             patch("recovery.time.sleep"):
            self.assertTrue(c.before_observe(source,time.monotonic()+30))
        activate.assert_called_once();source.open.assert_called_once()
        self.assertEqual(c.settle_observations,3)
        self.assertEqual(c.settle_mismatches,{"native_pixels":1,"codec":1})
        self.assertEqual(recognize.call_count,2)
        self.assertEqual(receipt.call_count,4)
        self.assertEqual(c.checkpoint.native,"still")

    def test_read_only_settling_never_adopts_new_reference_or_changed_receipt(self):
        for changed_receipt in (False,True):
            c=self.controller();source=Mock()
            c.device.assert_foreground.side_effect=[RuntimeError("other foreground")]+[None]*5
            c.device.screenshot.return_value="new-reference"
            receipts=[(NONCE,1,0),("b"*32,1,0)] if changed_receipt else [(NONCE,1,0)]*5
            with patch("recovery.activate_prepared_app") as activate,patch("recovery.native_receipt",side_effect=receipts), \
                 patch("recovery.fresh",return_value=(1,"video")),patch("recovery.codec_agrees",return_value=True), \
                 patch("recovery.candidates",side_effect=AssertionError("unverified frame OCR")),patch("recovery.time.sleep"), \
                 self.assertRaisesRegex(SafeStop,"receipt changed" if changed_receipt else "settling budget"):
                c.before_observe(source,time.monotonic()+30)
            activate.assert_called_once()
            self.assertEqual(c.settle_observations,1 if changed_receipt else 5)
            self.assertEqual(c.recoveries,0)
            self.assertEqual(c.checkpoint.native,"still")

    def test_status_inset_requires_complete_native_tree_and_measured_geometry(self):
        from cross_app import android_tree_geometry,verified_status_inset_change
        # A different size and bar height from the live fixture demonstrates
        # the property is native-tree/viewport based, not an expected case.
        def xml(inset=0,bar=False,change="",offset=0):
            h=1000
            def y(v): return round(inset+v*(h-inset)/h)
            def node(cls,box,children="",rid="",text="",extra=""):
                return (f'<node package="fixture" class="{cls}" resource-id="{rid}" text="{text}" '
                        f'bounds="{box}" {extra}>{children}</node>')
            shade=(node("android.view.View",f"[0,0][600,{inset}]",
                        rid="android:id/statusBarBackground",
                        extra='clickable="false" focusable="false" focused="false" scrollable="false" long-clickable="false" checkable="false" checked="false" selected="false"')
                   if bar else "")
            button=node("android.widget.Button",f"[25,{y(300)}][575,{y(475)+offset}]",
                        text="target"+change,extra='clickable="true" enabled="true"')
            heading=node("android.widget.TextView",f"[0,{y(0)}][600,{y(200)}]",text="heading")
            content=node("android.widget.FrameLayout",f"[0,{inset}][600,1000]",heading+button,rid="android:id/content")
            return '<hierarchy rotation="0">'+node("android.widget.FrameLayout","[0,0][600,1000]",content+shade)+'</hierarchy>'
        def proof(raw): return android_tree_geometry(raw,"fixture")["layout_proof"]
        old=proof(xml());new=proof(xml(37,True))
        self.assertTrue(verified_status_inset_change(old,new,600,1000))
        self.assertTrue(verified_status_inset_change(new,old,600,1000))
        for bad in (xml(37,False),xml(37,True,change="new"),xml(37,True,offset=5),
                    xml(37,True).replace('enabled="true"','enabled="false"'),
                    xml(37,True).replace('android:id/statusBarBackground','fixture:id/overlay'),
                    xml(37,True).replace('selected="false"','selected="true"'),
                    xml(37,True).replace('package="fixture"','package="foreign"',1),
                    xml(37,True).replace('rotation="0"','rotation="1"')):
            self.assertFalse(verified_status_inset_change(old,proof(bad),600,1000))

    def test_reflow_requires_independent_ocr_and_exact_fresh_native_confirmation(self):
        from pocket_dive import Android,Frame
        device=Android("emulator-5554","com.example.pocketdive")
        device.assert_foreground=Mock(side_effect=[RuntimeError("other foreground"),None])
        old=Frame(4,8,bytes(96));now=Frame(4,8,bytes([1])*96)
        device.screenshot=Mock(side_effect=[now,now])
        controller=ForegroundRecovery(device,SimpleNamespace(assert_foreground=Mock()),"eng",NONCE,Mock())
        controller.checkpoint=Checkpoint((NONCE,1,0),old,SIG,SIG)
        controller.checkpoint_geometry={"layout_proof":{"old":1}}
        def receipt(_device,*,geometry=None):
            if geometry is not None: geometry.update({"layout_proof":{"new":1}})
            return (NONCE,1,0)
        with patch("recovery.activate_prepared_app") as act,patch("recovery.native_receipt",side_effect=receipt), \
             patch("recovery.fresh",return_value=(1,now)),patch("recovery.codec_agrees",return_value=True), \
             patch("recovery.verified_status_inset_change",return_value=True) as prove, \
             patch("recovery.candidates",return_value=LABELS) as recognize:
            self.assertTrue(controller.before_observe(Mock(),time.monotonic()+30))
            act.assert_called_once();prove.assert_called_once()
            self.assertEqual(recognize.call_count,2)
            self.assertEqual(controller.recovery_evidence,"framework-status-inset")
            self.assertEqual(controller.checkpoint.native,old)
        # Neither a changed OCR label nor changed fresh pixels is authorized.
        for changed_ocr in (True,False):
            device.assert_foreground.side_effect=[RuntimeError("other foreground"),None]
            device.screenshot.side_effect=[now,old]
            controller.attempts=controller.recoveries=0
            with patch("recovery.activate_prepared_app"),patch("recovery.native_receipt",side_effect=receipt), \
                 patch("recovery.fresh",return_value=(1,now)),patch("recovery.codec_agrees",return_value=True), \
                 patch("recovery.verified_status_inset_change",return_value=True), \
                 patch("recovery.candidates",return_value=[] if changed_ocr else LABELS), \
                 self.assertRaises(SafeStop):
                controller.before_observe(Mock(),time.monotonic()+30)
            self.assertEqual(controller.recoveries,0)

    def test_status_bar_recheck_requires_three_identical_full_frames_and_fresh_proof(self):
        from pocket_dive import Android,Frame
        def changed(row,value):
            data=bytearray([1]*96)
            data[row*12]=value
            return Frame(4,8,bytes(data))
        old=Frame(4,8,bytes(96))
        first=Frame(4,8,bytes([1])*96)
        tick=changed(0,2)
        for case in ("stable","content","bar-absent","motion","second-tick","receipt",
                     "geometry","new-geometry","new-receipt","ocr","codec","deadline"):
            with self.subTest(case=case):
                device=Android("emulator-5554","com.example.pocketdive")
                device.assert_foreground=Mock(side_effect=[RuntimeError("other foreground"),None,None])
                frames=[first,changed(1,2) if case=="content" else tick,
                        changed(0,3) if case=="motion" else tick,
                        changed(0,4) if case=="second-tick" else tick]
                device.screenshot=Mock(side_effect=frames)
                c=ForegroundRecovery(device,SimpleNamespace(assert_foreground=Mock()),"eng",NONCE,Mock())
                cp=Checkpoint((NONCE,1,0),old,SIG,SIG)
                c.checkpoint=cp
                c.checkpoint_geometry={"layout_proof":{"old":1}}
                original={"layout_proof":{"bar":None if case=="bar-absent" else [0,0,4,1]}}
                def receipt(i):
                    if (i==1 and case=="receipt") or (i==2 and case=="new-receipt"):
                        return (NONCE,2,0),original
                    if (i==1 and case=="geometry") or (i==2 and case=="new-geometry"):
                        return cp.receipt,{"different":True}
                    return cp.receipt,original
                c.observe_receipt=Mock(side_effect=[receipt(i) for i in range(3)])
                ocr=[LABELS,LABELS,LABELS,[] if case=="ocr" else LABELS]
                source=Mock()
                now=lambda:100 if case=="deadline" and device.screenshot.call_count>=2 else 0
                with patch("recovery.activate_prepared_app") as act,patch("recovery.time.monotonic",side_effect=now), \
                     patch("recovery.verified_status_inset_change",return_value=True), \
                     patch("recovery.fresh",side_effect=[(1,first),(2,tick)]) as acquire, \
                     patch("recovery.codec_agrees",side_effect=[True,case!="codec"]), \
                     patch("recovery.candidates",side_effect=ocr) as recognize:
                    if case=="stable":
                        self.assertTrue(c.before_observe(source,60))
                        self.assertEqual((device.screenshot.call_count,recognize.call_count,c.observe_receipt.call_count),(4,4,3))
                    else:
                        with self.assertRaises(SafeStop):
                            c.before_observe(source,60)
                self.assertEqual(c.recoveries,int(case=="stable"))
                self.assertIs(c.checkpoint,cp)
                retry=case in ("stable","motion","second-tick","new-geometry","new-receipt","ocr","codec")
                self.assertEqual((c.status_bar_rechecks,acquire.call_count),(int(retry),1+int(retry)))
                act.assert_called_once()
                source.open.assert_called_once()

    def test_changed_row_diagnostic_is_not_a_pixel_tolerance(self):
        from pocket_dive import Frame
        from recovery import pixel_change_summary
        a=Frame(4,3,bytes(36))
        b=Frame(4,3,bytes(12)+bytes([255])+bytes(23))
        self.assertNotEqual(a,b)
        self.assertEqual(pixel_change_summary(a,b),{"shape":"same","changed_rows":1,"first_row":1,"last_row":1})

    def test_record_requires_exact_receipt_and_full_frame_at_verified_boundary(self):
        c=self.controller(False);c.device.screenshot.return_value="still"
        for receipt,still in (((NONCE,2,0),"still"),((NONCE,1,1),"still"),((NONCE,1,0),"different")):
            with patch("recovery.native_receipt",return_value=receipt),self.assertRaises(SafeStop):
                c.record(1,still,LABELS,LABELS,time.monotonic()+30)
            self.assertIsNone(c.checkpoint)
        with patch("recovery.native_receipt",return_value=(NONCE,1,0)):
            c.record(1,"still",LABELS,LABELS,time.monotonic()+30)
        self.assertEqual(c.checkpoint.receipt,(NONCE,1,0))

    def test_uncertain_dispatch_never_records_checkpoint_or_resumes(self):
        class Uncertain(FakePhone):
            def act(self,frame,action):
                self.taps.append(action)
                raise GestureDeliveryUnknown("delivery unknown")
        phone=Uncertain([[Candidate(1,"theme",400,200),Candidate(2,"dark",400,400)],[Candidate(1,"summary",400,200)]])
        recovery=Mock()
        recovery.before_observe.return_value=False
        with patch("autonomous.candidates",side_effect=lambda frame,lang:phone.pages[frame]), \
             patch("autonomous.codec_agrees",return_value=True),patch("autonomous.check_lossless_target"), \
             self.assertRaises(GestureDeliveryUnknown):
            run_goal(phone,NativeSource(phone),FixturePlanner(),"finish on SUMMARY","eng",5,30,
                     authorize=True,recovery=recovery,emit=lambda _:None)
        self.assertEqual(len(phone.taps),1);recovery.record.assert_not_called()
        recovery.before_observe.assert_called_once()

    def test_goal_loop_reacquires_after_verified_boundary_without_replaying(self):
        pages=[
            [Candidate(1,"one",400,200),Candidate(2,"choice one",400,400)],
            [Candidate(1,"two",400,200),Candidate(2,"choice two",400,400)],
            [Candidate(1,"three",400,200),Candidate(2,"choice three",400,400)],
            [Candidate(1,"summary",400,200)]]
        phone=FakePhone(pages)
        active={"target":True}
        def verify_target():
            if not active["target"]: raise RuntimeError("other foreground")
        phone.assert_foreground=verify_target
        other=SimpleNamespace(assert_foreground=Mock())
        controller=ForegroundRecovery(phone,other,"eng",NONCE,lambda _:None)
        class TestSource(NativeSource):
            def close(self): pass
        source=RestartableVideo(lambda:TestSource(phone))
        def emit(message):
            if json.loads(message).get("verified_step")==1:
                active["target"]=False
        def restore(*_): active["target"]=True
        def recognize(frame,lang): return pages[frame]
        with patch("recovery.activate_prepared_app",side_effect=restore) as activate, \
             patch("recovery.native_receipt",side_effect=lambda d:(NONCE,phone.stage,0)), \
             patch("recovery.codec_agrees",side_effect=lambda a,b:a==b),patch("recovery.candidates",side_effect=recognize), \
             patch("autonomous.candidates",side_effect=recognize),patch("autonomous.codec_agrees",side_effect=lambda a,b:a==b), \
             patch("autonomous.check_lossless_target"):
            # NativeSource is an artificial deterministic stream in this
            # unit test only; real simulator acceptance uses live video.
            result=run_goal(phone,source,FixturePlanner(),"finish on SUMMARY","eng",5,30,
                            authorize=True,recovery=controller,emit=emit)
        source.close()
        self.assertTrue(result["completed"]);self.assertEqual(result["steps"],3)
        self.assertEqual(len(phone.taps),3);self.assertEqual(controller.recoveries,1)
        activate.assert_called_once()

    def test_source_reset_discards_old_capture_and_closes_once(self):
        first,second=Mock(),Mock()
        first.seq=10;second.seq=0
        source=RestartableVideo(Mock(side_effect=[first,second]))
        self.assertEqual(source.seq,10)
        source.close();source.open()
        self.assertEqual(source.seq,0)
        source.close();source.close()
        first.close.assert_called_once();second.close.assert_called_once()


if __name__=="__main__": unittest.main()
