import hashlib
import json
from pathlib import Path
from types import SimpleNamespace
import time
import unittest
from unittest.mock import Mock,patch
import subprocess

import cross_app as c
import autonomous
from pocket_dive import Android,IOSTestDevice
from tools.long_task_acceptance import CROSS_APP_HASH


class CrossAppTests(unittest.TestCase):
    def test_frozen_contract_and_full_consumption(self):
        raw=(Path(__file__).parent/"cross-app/holdout-v1.json").read_bytes()
        self.assertEqual(hashlib.sha256(raw).hexdigest(),CROSS_APP_HASH)
        for case in json.loads(raw):
            if case["id"]=="unapproved-app-atomic-stop":
                with self.assertRaises(autonomous.SafeStop): c.compile_cross_goal(case["goal"])
            else:
                self.assertEqual([p.alias for p in c.compile_cross_goal(case["goal"])],case["order"])
        for goal in (
            "In Atlas: set Theme to Dark; finish on Summary; then in Atlas: set Theme to Light; finish on Summary",
            "In Atlas: set Theme to Dark; finish on Summary; then in Beacon: finish on Summary",
            "In Atlas: set Theme to Dark; then in Beacon: set Theme to Light; finish on Summary",
            "In Atlas: set Theme to Dark; finish on Summary; then in Beacon: set Theme to Light; finish on Summary; send it",
            "In Atlas: set Theme to Dark; finish on Summary; then in Beacon: set Theme to Light; finish on Summary; then in Atlas: set Theme to Light; finish on Summary"):
            with self.subTest(goal=goal),self.assertRaises(autonomous.SafeStop): c.compile_cross_goal(goal)

    def test_android_activation_guard_and_once_only(self):
        a=Android("emulator-5554",c.ANDROID_FIXTURE)
        b=Android("emulator-5554",c.ANDROID_SECONDARY)
        a.assert_foreground=Mock(); b.assert_foreground=Mock()
        b.shell=Mock(side_effect=["1234\n","Status: ok\n"])
        c.activate_prepared_app(a,b,time.monotonic()+30)
        self.assertEqual(b.shell.call_args_list[0].args,("pidof",b.package))
        self.assertEqual(b.shell.call_args_list[1].args[:4],("am","start","-W","-n"))
        b.assert_foreground.assert_called_once()
        b.shell=Mock(side_effect=["1234",subprocess.TimeoutExpired("adb",30)])
        with self.assertRaises(subprocess.TimeoutExpired):
            c.activate_prepared_app(a,b,time.monotonic()+30)
        self.assertEqual(b.shell.call_count,2)
        b.shell=Mock(return_value="")
        with self.assertRaises(autonomous.SafeStop):
            c.activate_prepared_app(a,b,time.monotonic()+30)
        self.assertEqual(b.shell.call_count,1)
        b.package="other.app"; b.shell.reset_mock()
        with self.assertRaises(autonomous.SafeStop):
            c.activate_prepared_app(a,b,time.monotonic()+30)
        b.shell.assert_not_called()

    def test_ios_single_activation_and_foreground_verification(self):
        a=IOSTestDevice("http://127.0.0.1:4723","test",c.IOS_FIXTURE)
        b=IOSTestDevice("http://127.0.0.1:4723","test",c.IOS_SECONDARY)
        a.assert_foreground=Mock(); b.assert_foreground=Mock()
        b.request=Mock(side_effect=[3,None,4])
        c.activate_prepared_app(a,b,time.monotonic()+60)
        self.assertEqual([call.args[1]["script"] for call in b.request.call_args_list],
                         ["mobile: queryAppState","mobile: activateApp","mobile: queryAppState"])
        b.assert_foreground.assert_called_once()
        b.request=Mock(side_effect=[3,TimeoutError()])
        with self.assertRaises(TimeoutError):
            c.activate_prepared_app(a,b,time.monotonic()+60)
        self.assertEqual(b.request.call_count,2)
        b.request=Mock(return_value=1)
        with self.assertRaises(autonomous.SafeStop):
            c.activate_prepared_app(a,b,time.monotonic()+60)
        self.assertEqual(b.request.call_count,1)

    def args(self,goal=None):
        return SimpleNamespace(goal=goal or "In Atlas: set Theme to Dark; finish on Summary; then in Beacon: set Theme to Light; finish on Summary",
            serial="emulator-5554", package=c.ANDROID_FIXTURE, authorize_sandbox=True,seconds=90,max_steps=5,lang="eng")

    def test_cross_phase_guard_no_first_app_failure_switch_or_unknown_retry(self):
        for fail in ("first","stale","switch","none"):
            with self.subTest(fail=fail):
                a,b=Mock(spec=Android),Mock(spec=Android);s1,s2=Mock(),Mock()
                good={"completed":True,"completion_evidence":"final-state-readback","steps":1}
                runner=[autonomous.SafeStop("terminal mismatch")] if fail=="first" else [good,good]
                receipts=[("a",0,0),("a",1,0),("a" if fail=="stale" else "b",0,0),("b",1,0)]
                with patch.object(c,"Android",side_effect=[a,b]),patch.object(c,"require_test_device"), \
                     patch.object(c,"AndroidVideo",side_effect=[s1,s2]) as video,patch.object(c,"run_goal",side_effect=runner) as run, \
                     patch.object(c,"native_receipt",side_effect=receipts),patch.object(c,"activate_prepared_app",side_effect=TimeoutError() if fail=="switch" else None) as activate:
                    result=c.execute_cross(self.args(),emit=lambda _:None)
                self.assertEqual(result["completed"],fail=="none")
                self.assertEqual(activate.call_count,int(fail!="first"))
                self.assertEqual(run.call_count,2 if fail=="none" else 1)
                self.assertEqual(video.call_count,2 if fail=="none" else 1)
                s1.close.assert_called_once()
                self.assertEqual(s2.close.call_count,int(fail=="none"))
                self.assertEqual(result["switch_attempts"],int(fail!="first"))
                self.assertEqual(result["switches"],int(fail in ("stale","none")))
                if fail=="none":
                    self.assertIsNot(run.call_args_list[0].args[2],run.call_args_list[1].args[2])
                    self.assertEqual(run.call_args_list[1].args[5],4)

    def test_invalid_or_unauthorized_goal_never_constructs_device(self):
        bad=self.args("In Atlas: set Theme to Dark; finish on Summary; then in Unknown: set Theme to Light; finish on Summary")
        unauthorized=self.args();unauthorized.authorize_sandbox=False
        for args in (bad,unauthorized):
            with patch.object(c,"Android",side_effect=AssertionError("device creation")) as d:
                report=c.execute_cross(args)
            self.assertFalse(report["completed"]);self.assertEqual(report["switch_attempts"],0)
            d.assert_not_called()

    def test_receipt_is_package_bound_and_unique(self):
        d=Android("emulator-5554",c.ANDROID_SECONDARY)
        d.assert_foreground=Mock()
        nonce="a"*32
        row=f'<node package="{d.package}" content-desc="RECEIPT {nonce} TOUCHES 2 WRONG 0"/>'
        d.shell=Mock(side_effect=["ok","<hierarchy>"+row+"</hierarchy>","ok"])
        self.assertEqual(c.native_receipt(d),(nonce,2,0))
        for xml in ("<hierarchy>"+row+row+"</hierarchy>","<hierarchy>"+row.replace(d.package,"other.app")+"</hierarchy>"):
            d.shell=Mock(side_effect=["ok",xml,"ok"])
            with self.assertRaises(autonomous.SafeStop): c.native_receipt(d)

    def test_cli_does_not_construct_model_and_rejects_mixed_flags(self):
        import contextlib,io
        goal=self.args().goal
        argv=["autonomous.py","--serial","emulator-5554","--package",c.ANDROID_FIXTURE,
              "--goal",goal,"--allow-app-switch","--authorize-sandbox"]
        with patch("sys.argv",argv),patch.object(c,"execute_cross",return_value={"completed":True}) as execute, \
             patch.object(autonomous,"LocalPlanner",side_effect=AssertionError("model")):
            with contextlib.redirect_stdout(io.StringIO()): self.assertEqual(autonomous.main(),0)
        execute.assert_called_once()
        with patch("sys.argv",argv+["--allow-text"]),contextlib.redirect_stderr(io.StringIO()),self.assertRaises(SystemExit):
            autonomous.main()


if __name__=="__main__": unittest.main()
