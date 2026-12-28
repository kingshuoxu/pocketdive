"""Model-action acceptance must prove both the selected taps and their effects."""
import io
import json
import os
import subprocess
import sys
import unittest
from contextlib import redirect_stderr, redirect_stdout
from types import SimpleNamespace
from unittest.mock import patch

from tools import long_task_acceptance as a


CASES=json.loads((a.ROOT/"tests/stateful/holdout-v1.json").read_bytes())[:2]
FLAGS=["--suite","v2","--shard","0","--provider","local"]
ANDROID=["--serial","emulator-5554"]
IOS=["--simulator","sim","--fixture","test.app"]


def report(case):
    labels=["dark"] if case["completed"] else ["quiet","dark"]
    result={"plan_source":"model-actions","model_steps":len(labels),"model_calls":len(labels),
            "model_trace":[{"phase":"field","label":label,"call":i+1} for i,label in enumerate(labels)],
            "vision_calls":0,"completed":case["completed"]}
    if case["completed"]:
        result.update(steps=1,completion_evidence="final-state-readback")
    else:
        result["reason"]="terminal readback does not independently confirm every requested value"
    return result


def cli(case):
    event={"terminal_readback":"two-fresh-source-ocr","step":case["touches"]}
    return subprocess.CompletedProcess([],int(not case["completed"]),
                                       json.dumps(event)+"\n"+json.dumps(report(case))+"\n","")


class ModelActionsTest(unittest.TestCase):
    def run_cases(self,ios=False,reads=None,outputs=None):
        args=SimpleNamespace(serial=None if ios else ANDROID[1],contracts_dir=None,provider="local")
        if reads is None:
            reads=[(c["expected"],(c["touches"],0,True)) for c in CASES for _ in range(2)]
        with patch.object(a,"launch_stateful") as launch, \
             patch.object(a,"verify_ios" if ios else "verify_android",return_value=(0,0,False)), \
             patch.object(a,"verify_stateful_fields",side_effect=reads), \
             patch.object(a.subprocess,"run",side_effect=outputs or list(map(cli,CASES))) as run, \
             redirect_stdout(io.StringIO()) as log:
            ok=a.model_actions_acceptance(args,"sid" if ios else None)
        self.assertEqual(log.getvalue().count('"model_actions_result"'),2)
        return ok,launch.call_args_list,run.call_args_list

    def test_real_cli_arguments_and_nonce_bound_reopen_on_each_platform(self):
        for ios in (False,True):
            with self.subTest(ios=ios):
                ok,launches,calls=self.run_cases(ios)
                self.assertTrue(ok)
                self.assertEqual([c.args[3] for c in launches],["start","reopen"]*2)
                nonces=[c.args[2] for c in launches]
                self.assertEqual(nonces,[nonces[0],nonces[0],nonces[2],nonces[2]])
                self.assertNotEqual(nonces[0],nonces[2])
                self.assertEqual(len(calls),2)
                for call in calls:
                    command=call.args[0]
                    self.assertIn("--model-actions",command)
                    self.assertIn("--ios-session" if ios else "--serial",command)
                    self.assertEqual(command[command.index("--planner-model")+1],"local-qwen")
                    self.assertEqual(command[command.index("--capture")+1],"video")
                    self.assertEqual(command[command.index("--seconds")+1],"360" if ios else "180")
                    self.assertEqual(call.kwargs["timeout"],400 if ios else 220)
                    if ios:
                        self.assertEqual(call.kwargs["env"]["OMP_THREAD_LIMIT"],"1")
                    self.assertFalse(set(command).intersection(nonces+["--transition-only","--require-model-plan"]))

    def test_ios_model_timeout_is_a_failure_without_replay(self):
        refusal=cli(CASES[1])
        refusal.stdout=json.dumps({"plan_source":"model-actions","model_calls":1,"vision_calls":0,
                                   "model_steps":0,"model_trace":[],"reason":"timed out","completed":False})
        ok,launches,calls=self.run_cases(ios=True,outputs=[cli(CASES[0]),refusal])
        self.assertFalse(ok)
        self.assertEqual(len(calls),2)
        self.assertEqual([c.args[3] for c in launches],["start","reopen"]*2)

    def test_each_outcome_requires_model_calls_trace_and_strict_readback(self):
        for c in CASES:
            r=dict(report(c),dual_readback=True)
            code=int(not c["completed"])
            self.assertTrue(a.model_action_outcome(c,code,r))
            self.assertFalse(a.model_action_outcome(c,2,r))
            for key,value in (("model_calls",c["touches"]-1),("model_calls",True),("vision_calls",1),
                              ("model_steps",0),("model_steps",False),("dual_readback",False),
                              ("plan_source","explicit-compiler"),("model_trace",[]),("completed",None),
                              ("completion_evidence","transition-only") if c["completed"] else ("reason","timeout")):
                with self.subTest(case=c["id"],key=key,value=value):
                    self.assertFalse(a.model_action_outcome(c,code,{**r,key:value}))
            r["model_trace"][0]["label"]="light"
            self.assertFalse(a.model_action_outcome(c,code,r))

    def test_negative_requires_one_fresh_two_source_event_and_specific_refusal(self):
        event,final=cli(CASES[1]).stdout.splitlines()
        for stdout in (final,event+"\n"+event+"\n"+final,"[]","",event+"\n{}",
                       '{"terminal_readback":"two-fresh-source-ocr","step":1}\n'+final,
                       '{"terminal_readback":"native","step":2}\n'+final):
            bad=cli(CASES[1])
            bad.stdout=stdout
            self.assertFalse(self.run_cases(outputs=[cli(CASES[0]),bad])[0])
        self.assertFalse(self.run_cases(outputs=[cli(CASES[0]),subprocess.TimeoutExpired([],1)])[0])

    def test_changed_neighbor_or_missing_nonce_fails_before_or_after_restart(self):
        for i in range(4):
            for wrong_receipt in (False,True):
                reads=[(c["expected"],(c["touches"],0,True)) for c in CASES for _ in range(2)]
                fields,receipt=reads[i]
                reads[i]=(fields,(-1,-1,False)) if wrong_receipt else (dict(fields,Language="French"),receipt)
                self.assertFalse(self.run_cases(reads=reads)[0])

    def test_ios_one_snapshot_and_stop_required_before_reopen(self):
        args=SimpleNamespace(serial=None)
        xml=('<App><Label name="task-heading" label="SUMMARY"/>'
             '<Label name="state-Theme" label="Theme = Dark"/>'
             '<Label name="task-receipt-n" label="TOUCHES 1 WRONG 0"/></App>')
        with patch.object(a,"request",return_value=xml) as request:
            self.assertEqual(a.verify_stateful_fields(args,"n","sid"),({"Theme":"Dark"},(1,0,True)))
            request.assert_called_once()
            self.assertEqual(a.verify_stateful_fields(args,"stale","sid")[1],(-1,-1,False))
        with patch.object(a,"request",side_effect=[True,4]),self.assertRaisesRegex(RuntimeError,"did not stop"):
            a.launch_stateful(args,CASES[0],"n","reopen","sid")


class AndroidObservationTest(unittest.TestCase):
    args=SimpleNamespace(serial=ANDROID[1])
    null_root="ERROR: null root node returned by UiTestAutomationBridge."
    xml=('<hierarchy><node text="SUMMARY"/><node text="Volume = Loud"/>'
         '<node content-desc="RECEIPT n TOUCHES 2 WRONG 0"/></hierarchy>')

    def setUp(self):
        self.focus=self.enterContext(patch("pocket_dive.Android.assert_foreground"))
        self.adb=self.enterContext(patch.object(a,"adb"))
        self.enterContext(patch.object(a.time,"sleep"))
        self.enterContext(redirect_stdout(io.StringIO()))

    def test_null_root_then_missing_file_only_retry_reads_with_new_paths(self):
        missing=subprocess.CalledProcessError(1,["adb","shell","cat"],stderr="No such file or directory")
        self.adb.side_effect=[self.null_root,"","ok",missing,"","ok",self.xml,"","ok",self.xml,""]
        self.assertEqual(a.verify_stateful_fields(self.args,"n"),({"Volume":"Loud"},(2,0,True)))
        self.assertEqual(a.verify_android(self.args,"n"),(2,0,True))
        commands=[c.args[1:] for c in self.adb.call_args_list]
        paths=[c[-1] for c in commands if c[:3]==("shell","uiautomator","dump")]
        self.assertEqual(len(set(paths)),4)
        self.assertEqual([c[1] for c in commands],["uiautomator","rm"]+["uiautomator","cat","rm"]*3)
        self.assertEqual([c[-1] for c in commands if c[1]=="cat"],paths[1:])
        self.assertEqual([c[-1] for c in commands if c[:3]==("shell","rm","-f")],paths)
        self.assertEqual(self.adb.call_args_list[0].kwargs["stderr"],subprocess.STDOUT)

    def test_three_null_roots_keep_original_diagnostic_even_if_cleanup_fails(self):
        self.adb.side_effect=[self.null_root,subprocess.CalledProcessError(1,["rm"])]*3
        with self.assertRaisesRegex(RuntimeError,"null root node"):
            a.verify_stateful_fields(self.args,"n")
        self.assertEqual(self.adb.call_count,6)

    def test_read_failure_keeps_original_exception_and_never_retries_unknown_errors(self):
        for error in (subprocess.CalledProcessError(1,["cat"],stderr="Permission denied"),
                      subprocess.TimeoutExpired(["cat"],10)):
            self.adb.side_effect=["ok",error,OSError("rm failed")]
            with self.assertRaises(type(error)) as ctx:
                a.verify_android(self.args,"n")
            self.assertIs(ctx.exception,error)

    def test_focus_change_stops_before_read_or_invalidates_capture(self):
        self.focus.side_effect=[None,RuntimeError("foreground lost")]
        with self.assertRaisesRegex(RuntimeError,"foreground lost"):
            a.verify_android(self.args,"n")
        self.adb.assert_not_called()
        self.focus.side_effect=[None,None,RuntimeError("foreground lost")]
        self.adb.side_effect=["ok",self.xml,""]
        with self.assertRaisesRegex(RuntimeError,"foreground lost"):
            a.verify_android(self.args,"n")
        self.assertEqual(self.adb.call_count,3)

    def test_stale_receipt_is_never_retried(self):
        self.adb.side_effect=["ok",self.xml,""]
        self.assertEqual(a.verify_android(self.args,"stale"),(-1,-1,False))
        self.assertEqual(self.adb.call_count,3)


class ModelActionsEntryPointTest(unittest.TestCase):
    def invoke(self,argv):
        with patch.object(sys,"argv",["acceptance",*argv]),patch.dict(os.environ), \
             redirect_stdout(io.StringIO()) as log,redirect_stderr(io.StringIO()):
            return a.main(),log.getvalue()

    def test_only_mode_skips_frozen_cases_and_cleans_up_wda_on_failure(self):
        with patch.object(a,"frozen_cases",side_effect=AssertionError("unexpected benchmark")), \
             patch.object(a,"model_actions_acceptance",side_effect=[True,False]) as check, \
             patch.object(a.subprocess,"run"),patch.object(a,"wda_project"),patch.object(a,"prebuild_wda"), \
             patch.object(a,"connect_ios_wda",return_value="sid"),patch.object(a,"configure_ios_wda"), \
             patch.object(a,"request") as req:
            self.assertEqual(self.invoke(ANDROID+FLAGS+["--model-actions-only"])[0],0)
            self.assertEqual(self.invoke(IOS+FLAGS+["--model-actions-only"])[0],1)
            self.assertEqual([c.args[1] for c in check.call_args_list],[None,"sid"])
            req.assert_called_once_with("/session/sid",method="DELETE")

    def test_invalid_only_modes_stop_before_startup(self):
        for options in (["--shard","1"],["--case-index","0"],["--suite","v1"],
                        ["--contracts-dir","offline"],["--provider","deepseek"]):
            with self.subTest(options=options),patch.object(a.subprocess,"run") as start,self.assertRaises(SystemExit):
                try:
                    self.invoke(IOS+FLAGS+["--model-actions-only"]+options)
                finally:
                    start.assert_not_called()

    def test_regular_gate_failure_preserves_frozen_score(self):
        cases=a.frozen_cases(SimpleNamespace(suite="v2",case_index=None,shard=0,provider="local"))
        outcomes=[(0,{"steps":c["steps"],"completed":True},1) for c in cases]
        receipts=[(c["steps"],0,True) for c in cases]
        with patch.object(a,"launch_android"),patch.object(a,"run",side_effect=outcomes), \
             patch.object(a,"verify_android",side_effect=receipts),patch.object(a,"stateful_acceptance",return_value=True), \
             patch.object(a,"scroll_acceptance",return_value=True),patch.object(a,"text_smoke_acceptance",return_value=True), \
             patch.object(a,"text_agent_acceptance",return_value=True),patch.object(a,"cross_app_acceptance",return_value=True), \
             patch.object(a,"foreground_recovery_acceptance",return_value=True),patch.object(a.subprocess,"run",return_value=cli(CASES[0])), \
             patch.object(a,"model_actions_acceptance",return_value=False) as check:
            code,output=self.invoke(ANDROID+FLAGS)
            check.assert_called_once()
        self.assertEqual(code,1)
        summary=json.loads(output.splitlines()[-1])
        self.assertEqual((summary["success"],summary["total"]),(2,2))
