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
        self.assertEqual(b.assert_foreground.call_count,2)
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

    def test_foreground_timeout_is_bounded_and_never_hides_mismatch(self):
        d=Android("emulator-5554",c.ANDROID_FIXTURE)
        timeout=subprocess.TimeoutExpired(d.prefix+["shell","dumpsys","window","windows"],8)
        for last in (None,timeout,RuntimeError("changed foreground")):
            d.assert_foreground=Mock(side_effect=[timeout,last])
            counters={}
            if last is None:
                c._confirm_foreground(d,time.monotonic()+90,counters)
            else:
                with self.assertRaises(type(last)):
                    c._confirm_foreground(d,time.monotonic()+90,counters)
            self.assertEqual(counters,{"foreground-timeout":1})
            self.assertEqual(d.assert_foreground.call_count,2)
        d.assert_foreground=Mock(side_effect=timeout)
        with self.assertRaises(subprocess.TimeoutExpired):
            c._confirm_foreground(d,time.monotonic()+3)
        d.assert_foreground.assert_called_once()

    def test_android_switch_does_not_accept_a_transient_foreground(self):
        a=Android("emulator-5554",c.ANDROID_FIXTURE)
        b=Android("emulator-5554",c.ANDROID_SECONDARY)
        a.assert_foreground=Mock()
        b.assert_foreground=Mock(side_effect=[None,RuntimeError("other foreground")])
        b.shell=Mock(side_effect=["1234","Status: ok"])
        with patch("cross_app.time.sleep"),self.assertRaisesRegex(RuntimeError,"other foreground"):
            c.activate_prepared_app(a,b,time.monotonic()+30)
        self.assertEqual([call.args[0] for call in b.shell.call_args_list],["pidof","am"])

    def test_ios_single_activation_and_foreground_verification(self):
        a=IOSTestDevice("http://127.0.0.1:4723","test",c.IOS_FIXTURE)
        b=IOSTestDevice("http://127.0.0.1:4723","test",c.IOS_SECONDARY)
        a.assert_foreground=Mock(); b.assert_foreground=Mock()
        current={"bundleId":a.bundle,"pid":123}
        target={"bundleId":b.bundle,"pid":456}
        b.request=Mock(side_effect=[3,current,None,4,target])
        c.activate_prepared_app(a,b,time.monotonic()+60)
        self.assertEqual([call.args[1]["script"] for call in b.request.call_args_list],
                         ["mobile: queryAppState","mobile: activeAppInfo","mobile: activateApp",
                          "mobile: queryAppState","mobile: activeAppInfo"])
        b.assert_foreground.assert_called_once()
        b.request=Mock(side_effect=[3,current,TimeoutError()])
        with self.assertRaises(TimeoutError):
            c.activate_prepared_app(a,b,time.monotonic()+60)
        self.assertEqual(b.request.call_count,3)
        for state in (0,1,None,True,"3"):
            b.request=Mock(side_effect=[state,current])
            with self.assertRaises(autonomous.SafeStop):
                c.activate_prepared_app(a,b,time.monotonic()+60)
            self.assertEqual(b.request.call_count,2)

    def test_ios_handoff_waits_only_on_known_lifecycle_without_reactivation(self):
        a=IOSTestDevice("http://127.0.0.1:4723","test",c.IOS_FIXTURE)
        b=IOSTestDevice("http://127.0.0.1:4723","test",c.IOS_SECONDARY)
        a.assert_foreground=Mock(); b.assert_foreground=Mock()
        here={"bundleId":a.bundle}; there={"bundleId":b.bundle}
        b.request=Mock(side_effect=[4,here,3,here,None,3,here,4,there])
        with patch("cross_app.time.sleep"):
            c.activate_prepared_app(a,b,time.monotonic()+60)
        commands=[call.args[1]["script"] for call in b.request.call_args_list]
        self.assertEqual(commands.count("mobile: activateApp"),1)
        self.assertEqual(commands.count("mobile: queryAppState"),4)
        for replies in ([4,there],[3,{"bundleId":"other.app"}],[4,here]*4,
                        [3,here,None,1,there],[3,here,None,4,{"bundleId":"other.app"}]):
            b.request=Mock(side_effect=replies)
            with patch("cross_app.time.sleep"),self.assertRaises(autonomous.SafeStop):
                c.activate_prepared_app(a,b,time.monotonic()+60)
            commands=[call.args[1]["script"] for call in b.request.call_args_list]
            self.assertLessEqual(commands.count("mobile: activateApp"),1)
            if len(replies)<5: self.assertNotIn("mobile: activateApp",commands)

    def test_android_geometry_diagnostic_has_no_raw_text_and_does_not_authorize(self):
        xml='<hierarchy><node package="fixture" class="Button" text="secret-literal" clickable="true" bounds="[0,0][40,50]"/><node package="other" text="outside"/></hierarchy>'
        a=c.android_tree_geometry(xml,"fixture")
        b=c.android_tree_geometry(xml.replace("[0,0][40,50]","[0,5][40,65]"),"fixture")
        self.assertEqual(a["semantics_sha256"],b["semantics_sha256"])
        self.assertNotEqual(a["nodes"],b["nodes"])
        self.assertNotIn("secret-literal",json.dumps(a))
        self.assertNotIn("outside",json.dumps(a))
        self.assertNotEqual(a["semantics_sha256"],c.android_tree_geometry(xml.replace("secret-literal","other"),"fixture")["semantics_sha256"])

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
                if fail=="switch":
                    self.assertEqual(result["failure_phase"],"activation")
                    self.assertEqual(result["error_kind"],"TimeoutError")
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

    def test_android_receipt_retries_only_missing_trees_and_preserves_cleanup_errors(self):
        d=Android("emulator-5554",c.ANDROID_SECONDARY)
        d.assert_foreground=Mock()
        nonce="a"*32
        xml=f'<hierarchy><node package="{d.package}" content-desc="RECEIPT {nonce} TOUCHES 2 WRONG 0"/></hierarchy>'
        missing=subprocess.CalledProcessError(1,["cat"],stderr="No such file or directory")
        cleanup=subprocess.CalledProcessError(1,["rm"],stderr="private filename")
        d.shell=Mock(side_effect=["ERROR: null root node",cleanup,"ok",missing,cleanup,"ok",xml,""])
        diagnostics={}
        with patch("cross_app.time.sleep"):
            self.assertEqual(c.native_receipt(d,diagnostics=diagnostics),(nonce,2,0))
        self.assertEqual(diagnostics,{"receipt-null-root":1,"receipt-missing-xml":1,"receipt-cleanup":2})
        paths=[call.args[-1] for call in d.shell.call_args_list if call.args[0]=="uiautomator"]
        self.assertEqual(len(set(paths)),3)
        self.assertEqual([call.args for call in d.shell.call_args_list if call.args[0]=="rm"],
                         [("rm","-f",path) for path in paths])

    def test_android_receipt_refuses_foreign_or_failed_observations(self):
        d=Android("emulator-5554",c.ANDROID_SECONDARY)
        d.assert_foreground=Mock()
        d.shell=Mock(side_effect=["null root node",""]*3)
        with patch("cross_app.time.sleep"),self.assertRaisesRegex(autonomous.SafeStop,"null-root"):
            c.native_receipt(d)
        self.assertEqual(d.shell.call_count,6)
        d.shell=Mock(side_effect=["null root node",""])
        d.assert_foreground=Mock(side_effect=[None,RuntimeError("foreign")])
        with self.assertRaisesRegex(RuntimeError,"foreign"):
            c.native_receipt(d)
        self.assertEqual(d.shell.call_count,2)
        d.assert_foreground=Mock()
        failure=subprocess.CalledProcessError(1,["cat"],stderr="Permission denied")
        d.shell=Mock(side_effect=["ok",failure,subprocess.TimeoutExpired("rm",5)])
        with self.assertRaises(subprocess.CalledProcessError) as caught:
            c.native_receipt(d)
        self.assertIs(caught.exception,failure)
        self.assertEqual(d.shell.call_count,3)
        d.shell.reset_mock()
        with self.assertRaisesRegex(autonomous.SafeStop,"deadline"):
            c.native_receipt(d,deadline=time.monotonic()-1)
        d.shell.assert_not_called()

    def test_android_timeouts_before_and_after_dispatch_do_not_replay_taps(self):
        for where in ("before-dispatch","after-input","repeated","wrong-command","delivery"):
            with self.subTest(where=where):
                d=Android("emulator-5554",c.ANDROID_FIXTURE)
                d.assert_foreground=Mock()
                d.act=Mock()
                read_timeout=subprocess.TimeoutExpired(d.prefix+["shell","dumpsys","window","windows"],8)
                write_timeout=subprocess.TimeoutExpired(d.prefix+["shell","input","tap","20","30"],8)
                probes={"before-dispatch":[0,read_timeout,0,0,1,1],
                        "after-input":[0,0,read_timeout,1,1],
                        "repeated":[0,read_timeout]*3,
                        "wrong-command":[0,write_timeout],
                        "delivery":[0,0]}
                d.screenshot=Mock(side_effect=probes[where])
                d.timed_screenshot=Mock(side_effect=lambda:(time.monotonic(),int(d.act.called)))
                if where=="delivery": d.act.side_effect=read_timeout
                pages=[[autonomous.Candidate(1,"dark",400,300)],[autonomous.Candidate(1,"summary",400,300)]]
                planner=Mock(spec=["decision"])
                planner.decision.return_value=("tap",pages[0][0])
                diagnostics={}
                def execute():
                    return autonomous.run_goal(d,autonomous.NativeSource(d),planner,"Finish on SUMMARY",
                        "eng",1,30,emit=lambda _:None,authorize=True,read_diagnostics=diagnostics)
                with patch("autonomous.candidates",side_effect=lambda f,l:pages[f]), \
                     patch("autonomous.codec_agrees",side_effect=lambda v,n:v==n), \
                     patch("autonomous.check_lossless_target"):
                    if where in ("delivery","wrong-command"):
                        with self.assertRaises(subprocess.TimeoutExpired): execute()
                        self.assertEqual(d.act.call_count,int(where=="delivery"))
                        self.assertEqual(diagnostics,{})
                    elif where=="repeated":
                        with self.assertRaisesRegex(autonomous.SafeStop,"budget"): execute()
                        d.act.assert_not_called()
                    else:
                        self.assertTrue(execute()["completed"])
                        d.act.assert_called_once()
                        self.assertEqual(planner.decision.call_count,2 if where=="before-dispatch" else 1)
                        self.assertEqual(diagnostics,{where+"-foreground-timeout":1})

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
