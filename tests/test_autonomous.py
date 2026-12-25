import time
import unittest
from unittest.mock import patch
from autonomous import Candidate, NativeSource, SafeStop, parse_decision, run_goal, signature


class FakePhone:
    def __init__(self,pages):
        self.pages=pages
        self.stage=0
        self.taps=[]
        self.delay=0

    def screenshot(self):
        return self.stage

    def assert_foreground(self):
        pass

    def act(self,frame,action):
        assert self.stage==frame
        self.taps.append(action)
        self.stage+=1


class FixturePlanner:
    """Synthetic planner transport, NOT a model result."""
    def decision(self,goal,items,history,frame):
        for item in items:
            if item.text=="summary":
                return "finish", item
        return "tap", items[1]


class AgentTest(unittest.TestCase):
    def execute(self, phone, planner=FixturePlanner(), goal="Configure and finish on SUMMARY",steps=30,authorize=True):
        def candidates(frame,lang):
            return phone.pages[min(frame,len(phone.pages)-1)]
        with patch("autonomous.candidates",side_effect=candidates), \
             patch("autonomous.codec_agrees",side_effect=lambda a,b:a==b), \
             patch("autonomous.check_lossless_target"):
            return run_goal(phone,NativeSource(phone),planner,goal,"eng",steps,20,
                            emit=lambda x:None,authorize=authorize)

    def pages(self,n):
        return [[Candidate(1,f"page {i}",400,200),Candidate(2,f"choice {i}",400,400),
                 Candidate(3,f"decoy {i}",400,700)] for i in range(n)]+[[Candidate(1,"summary",400,200)]]

    def test_twelve_observed_states(self):
        phone=FakePhone(self.pages(12))
        result=self.execute(phone)
        self.assertEqual(result["steps"],12)
        self.assertTrue(result["completed"])
        self.assertEqual(len(result["history"]),12)
        self.assertEqual(len(phone.taps),12)

    def test_dry_run_never_clicks(self):
        phone=FakePhone(self.pages(2))
        self.assertEqual(self.execute(phone,authorize=False)["steps"],0)
        self.assertFalse(phone.taps)

    def test_unknown_label(self):
        with self.assertRaises(SafeStop):
            parse_decision({"action":"tap","id":999},self.pages(2)[0])
        with self.assertRaises(SafeStop):
            parse_decision({"action":"tap","id":2,"x":100},self.pages(2)[0])

    def test_unrequested_finish(self):
        phone=FakePhone([[Candidate(1,"summary",400,200)]])
        with self.assertRaisesRegex(SafeStop,"not requested"):
            self.execute(phone,goal="Find the settings")
        self.assertFalse(phone.taps)

    def test_duplicate_refusal(self):
        phone=FakePhone([[Candidate(1,"header",400,200),Candidate(2,"same",300,400),
                          Candidate(3,"same",700,700)]])
        with self.assertRaisesRegex(SafeStop,"ambiguous"):
            self.execute(phone)
        self.assertFalse(phone.taps)

    def test_budget_is_a_hard_limit(self):
        phone=FakePhone(self.pages(4))
        with self.assertRaisesRegex(SafeStop,"budget"):
            self.execute(phone,steps=2)
        self.assertEqual(len(phone.taps),2)

    def test_uncertain_dispatch_never_retries(self):
        from pocket_dive import GestureDeliveryUnknown
        class Uncertain(FakePhone):
            def act(self,frame,action):
                self.taps.append(action)
                raise GestureDeliveryUnknown("delivery unknown")
        phone=Uncertain(self.pages(2))
        with self.assertRaises(GestureDeliveryUnknown):
            self.execute(phone)
        self.assertEqual(len(phone.taps),1)

    def test_post_tap_mismatch_is_not_retried(self):
        phone=FakePhone(self.pages(2))
        # Advance a synthetic monotonic clock while preserving the actual
        # pre-input evidence and then repeatedly disagree on post-input frames.
        ticks=iter(range(1000))
        source=NativeSource(phone)
        with patch("autonomous.time.monotonic",side_effect=lambda:next(ticks)), \
             patch("autonomous.candidates",side_effect=lambda frame,lang:phone.pages[frame]), \
             patch("autonomous.codec_agrees",side_effect=lambda first,second:first==second==0), \
             patch("autonomous.check_lossless_target"):
            messages=[]
            with self.assertRaisesRegex(SafeStop,"dispatched tap outcome unverified"):
                run_goal(phone,source,FixturePlanner(),"Configure and finish on SUMMARY","eng",
                         30,100,emit=messages.append,authorize=True)
        self.assertEqual(len(phone.taps),1)
        self.assertTrue(any('"visual_mismatch":' in m for m in messages))

    def test_blank_post_tap_frame_is_not_completion_evidence(self):
        phone=FakePhone([self.pages(2)[0],[]])
        ticks=iter(range(1000))
        with patch("autonomous.time.monotonic",side_effect=lambda:next(ticks)), \
             patch("autonomous.candidates",side_effect=lambda frame,lang:phone.pages[frame]), \
             patch("autonomous.codec_agrees",return_value=True), \
             patch("autonomous.check_lossless_target"):
            messages=[]
            with self.assertRaisesRegex(SafeStop,"dispatched tap outcome unverified"):
                run_goal(phone,NativeSource(phone),FixturePlanner(),"Configure and finish on SUMMARY","eng",
                         30,100,emit=messages.append,authorize=True)
        self.assertEqual(len(phone.taps),1)
        self.assertFalse(any('"verified_step"' in m for m in messages))

    def test_screen_change_before_dispatch_is_never_clicked(self):
        class Changing(FakePhone):
            def screenshot(self):
                self.stage += 1
                return self.stage
        phone=Changing(self.pages(15))
        with self.assertRaisesRegex(SafeStop,"changes"):
            self.execute(phone)
        self.assertEqual(len(phone.taps),0)

    def test_contract_uses_requested_values_not_order(self):
        from autonomous import LocalPlanner, validate_contract
        plan=validate_contract({"criteria":[{"subject":"Contrast","value":"Strong"},
                            {"subject":"Border","value":"Square"}]},
                               "Strong for Contrast; Square for Border; finish on SUMMARY.")
        planner=LocalPlanner("http://127.0.0.1:8080/v1","test")
        planner.criteria=plan
        items=[Candidate(1,"border",400,100),Candidate(2,"round",400,400),
               Candidate(3,"square",400,700)]
        selected=planner.pick_criterion(items)
        self.assertEqual(selected.text,"square")
        planner.mark_verified(items,selected)
        self.assertEqual(planner.completed,{"border"})
        self.assertIsNone(planner.pick_criterion(items))

    def test_hallucinated_contract_rejected(self):
        from autonomous import validate_contract
        with self.assertRaisesRegex(SafeStop,"not grounded"):
            validate_contract({"criteria":[{"subject":"theme","value":"purple"}]},
                              "Set theme to green; finish at SUMMARY")

    def test_intermediate_label_is_not_completion(self):
        class Premature:
            def decision(self,goal,items,history,frame):
                return "finish",items[0]
        phone=FakePhone(self.pages(1))
        with self.assertRaisesRegex(SafeStop,"premature"):
            self.execute(phone,planner=Premature())
        self.assertFalse(phone.taps)

    def test_external_provider_is_fixed_text_only_and_budgeted(self):
        from autonomous import LocalPlanner
        import io,json,os
        from unittest.mock import Mock
        with patch.dict(os.environ,{"POCKETDIVE_DEEPSEEK_KEY":"synthetic-unit-token"}):
            planner=LocalPlanner("http://127.0.0.1:1/v1","deepseek-flash",provider="deepseek",max_calls=1)
            self.assertNotIn("POCKETDIVE_DEEPSEEK_KEY",os.environ)
        planner.opener=Mock()
        planner.opener.open.return_value.__enter__=Mock(return_value=io.BytesIO(
            json.dumps({"choices":[{"message":{"content":'{"criteria":[]}'}}]}).encode()))
        planner.opener.open.return_value.__exit__=Mock(return_value=False)
        planner.propose_contract("Finish at summary")
        req=planner.opener.open.call_args.args[0]
        self.assertEqual(req.full_url,"https://api.deepseek.com/chat/completions")
        self.assertEqual(req.headers["Authorization"],"Bearer synthetic-unit-token")
        self.assertIsInstance(json.loads(req.data)["messages"][1]["content"],str)
        self.assertNotIn(b"synthetic-unit-token",req.data)
        with self.assertRaisesRegex(SafeStop,"budget"):
            planner.propose_contract("Finish at summary")

    def test_reversed_operator_assignment_fails_closed(self):
        from autonomous import validate_contract
        for goal in ("set Volume to Quiet","Quiet for Volume","Quiet as the Volume","Volume = Quiet"):
            with self.subTest(goal=goal):
                with self.assertRaisesRegex(SafeStop,"reverses"):
                    validate_contract({"criteria":[{"subject":"quiet","value":"volume"}]},goal)
                self.assertEqual(validate_contract({"criteria":[{"subject":"volume","value":"quiet"}]},goal),
                                 {"volume":"quiet"})

    def test_independent_receipt_never_uses_previous_run(self):
        from tools.long_task_acceptance import parse_android_receipt
        old='<hierarchy><node content-desc="RECEIPT old TOUCHES 10 WRONG 0"/><node text="SUMMARY"/></hierarchy>'
        self.assertEqual(parse_android_receipt(old,"new"),(-1,-1,False))
        now='<hierarchy><node content-desc="RECEIPT new TOUCHES 2 WRONG 1"/><node text="SUMMARY"/></hierarchy>'
        self.assertEqual(parse_android_receipt(now,"new"),(2,1,True))

    def test_custom_https_provider_is_text_only_by_default(self):
        from autonomous import LocalPlanner
        import io,json,os
        from unittest.mock import Mock
        with patch.dict(os.environ,{"POCKETDIVE_MODEL_API_KEY":"dummy-unit-token"}):
            planner=LocalPlanner("https://models.example/v1","user-model",provider="openai-compatible")
            self.assertNotIn("POCKETDIVE_MODEL_API_KEY",os.environ)
        planner.opener=Mock()
        planner.opener.open.return_value.__enter__=Mock(return_value=io.BytesIO(
            json.dumps({"choices":[{"message":{"content":'{"criteria":[]}'}}]}).encode()))
        planner.opener.open.return_value.__exit__=Mock(return_value=False)
        planner.propose_contract("Finish on summary")
        req=planner.opener.open.call_args.args[0]
        self.assertEqual(req.full_url,"https://models.example/v1/chat/completions")
        self.assertEqual(req.headers["Authorization"],"Bearer dummy-unit-token")
        payload=json.loads(req.data)
        self.assertEqual(payload["model"],"user-model")
        self.assertNotIn("thinking",payload)
        self.assertIsInstance(payload["messages"][1]["content"],str)
        self.assertNotIn(b"dummy-unit-token",req.data)

    def test_custom_remote_vision_requires_explicit_permission(self):
        from autonomous import LocalPlanner
        from unittest.mock import patch
        import os
        with patch.dict(os.environ,{"POCKETDIVE_MODEL_API_KEY":"dummy-unit-token"}):
            with self.assertRaisesRegex(SafeStop,"requires --allow-remote-vision"):
                LocalPlanner("https://models.example/v1","user-model","my-vlm",provider="openai-compatible")

    def test_remote_fallback_image_sent_only_when_requested(self):
        from autonomous import LocalPlanner
        from pocket_dive import Frame
        from unittest.mock import Mock
        import io,json,os
        with patch.dict(os.environ,{"POCKETDIVE_MODEL_API_KEY":"dummy-unit-token"}):
            planner=LocalPlanner("https://models.example/v1","user-model", "my-vlm",
                                 provider="openai-compatible",allow_remote_vision=True,json_mode="prompt-only")
        planner.opener=Mock()
        responses=[{"action":"vision"},{"action":"tap","id":2}]
        def response(*a,**k):
            result=Mock()
            result.__enter__=Mock(return_value=io.BytesIO(json.dumps({"choices":[{"message":{
                "content":json.dumps(responses.pop(0))}}]}).encode()))
            result.__exit__=Mock(return_value=False)
            return result
        planner.opener.open.side_effect=response
        items=self.pages(2)[0]
        decision,item=planner.decision("Select the choice",items,[],Frame(1,1,b"\xff\xff\xff"))
        self.assertEqual((decision,item.id),("tap",2))
        calls=[json.loads(c.args[0].data) for c in planner.opener.open.call_args_list]
        self.assertEqual(calls[0]["model"],"user-model")
        self.assertIsInstance(calls[0]["messages"][1]["content"],str)
        self.assertEqual(calls[1]["model"],"my-vlm")
        self.assertIn("data:image/png;base64,",calls[1]["messages"][1]["content"][1]["image_url"]["url"])
        self.assertNotIn("response_format",calls[0])
        self.assertEqual(planner.vision_calls,1)

    def test_precompiled_contract_executes_criteria_not_route(self):
        import hashlib,json,tempfile
        from pathlib import Path
        from autonomous import ContractPlanner
        goal="Set Theme to Green, Density to Compact; finish on SUMMARY"
        packet={"schema":1,"goal_sha256":hashlib.sha256(goal.encode()).hexdigest(),
                "criteria":[{"subject":"density","value":"compact"},{"subject":"theme","value":"green"}]}
        with tempfile.TemporaryDirectory() as d:
            path=Path(d)/"contract.json";path.write_text(json.dumps(packet))
            planner=ContractPlanner(path)
            pages=[[Candidate(1,"theme",400,100),Candidate(2,"green",400,400),Candidate(3,"blue",400,700)],
                   [Candidate(1,"density",400,100),Candidate(2,"wide",400,400),Candidate(3,"compact",400,700)],
                   [Candidate(1,"summary",400,200)]]
            phone=FakePhone(pages)
            result=self.execute(phone,planner=planner,goal=goal)
            self.assertEqual(result["steps"],2)
            self.assertEqual([h["tap"] for h in result["history"]],["green","compact"])
            self.assertEqual(planner.calls,0)
            self.assertEqual(planner.completed,{"theme","density"})

    def test_contract_transition_tolerates_only_incidental_ocr_differences(self):
        from autonomous import transition_evidence, LocalPlanner
        planner=LocalPlanner("http://127.0.0.1:8080/v1","test")
        planner.criteria={"theme":"green","density":"compact","layout":"grid"}
        def labels(*values):
            return [Candidate(i+1,text,400,100+i*120) for i,text in enumerate(values)]
        prior=labels("theme","green","blue")
        tapped=prior[1]
        v=labels("density","compact","wide","updated")
        n=labels("density","compact","wide","updaled")
        def evidence(first,second):
            return transition_evidence(planner,prior,tapped,first,second,"summary")

        self.assertEqual(evidence(v,n),"goal-anchors")
        self.assertEqual(evidence(n,v),"goal-anchors")
        self.assertIsNone(evidence(v,labels("density","wide","updated")))
        self.assertIsNone(evidence(v,labels("density","compact","compact")))
        self.assertIsNone(evidence(v,labels("density","compact","layout","grid")))
        self.assertIsNone(evidence(v,labels("density","compact","green")))
        self.assertIsNone(evidence(v,prior))
        self.assertIsNone(evidence(v,[]))
        self.assertIsNone(evidence(v,[Candidate(1,"density",400,100),Candidate(2,"compact",900,220)]))
        self.assertIsNone(evidence(labels("unrelated","different"),labels("unrelated","noise")))
        self.assertIsNone(evidence(labels("theme","compact","wide"),n))
        self.assertEqual(evidence(labels("summary","updated"),labels("summary","updaled")),"terminal-anchor")
        self.assertIsNone(evidence(labels("summary","updated"),labels("not done","updated")))
        self.assertIsNone(transition_evidence(FixturePlanner(),prior,tapped,v,n,"summary"))

    def test_contract_agent_continues_when_independent_anchors_agree(self):
        from autonomous import LocalPlanner
        planner=LocalPlanner("http://127.0.0.1:8080/v1","test")
        planner.prepare=lambda goal: None
        planner.criteria={"theme":"green","density":"compact"}
        phone=FakePhone([])
        phone.screenshot=lambda:("native",phone.stage)
        def click(frame,action):
            self.assertEqual(frame,phone.screenshot())
            phone.taps.append(action)
            phone.stage+=1
        phone.act=click
        class Stream:
            seq=0
            def next(self,since,seconds):
                self.seq+=1
                return self.seq,time.monotonic(),("video",phone.stage)
        pages=[["theme","green","blue"],["density","compact","wide"],["summary"]]
        def recognize(frame,lang):
            source,stage=frame
            texts=pages[stage]+(["footnote" if source=="video" else "f00tnote"] if stage==1 else [])
            return [Candidate(i+1,text,400,100+120*i) for i,text in enumerate(texts)]
        with patch("autonomous.candidates",side_effect=recognize), \
             patch("autonomous.codec_agrees",side_effect=lambda x,y:x[1]==y[1]), \
             patch("autonomous.check_lossless_target"):
            result=run_goal(phone,Stream(),planner,"Set theme to green; set density to compact; finish on SUMMARY",
                            "eng",2,20,emit=lambda message:None,authorize=True)
        self.assertTrue(result["completed"])
        self.assertEqual(len(phone.taps),2)
        self.assertEqual(planner.completed,{"theme","density"})
        self.assertEqual(planner.calls,0)

    def test_ios_launch_uses_xcuitest_and_fresh_nonce(self):
        from tools.long_task_acceptance import launch_ios, BUNDLE
        from unittest.mock import Mock
        case={"pages":[{"title":"Setting","options":["yes","no"],"correct":"yes"}]}
        transport=Mock(side_effect=[False,1,None,{"bundleId":BUNDLE}])
        with patch("tools.long_task_acceptance.request",transport), \
             patch("tools.long_task_acceptance.verify_ios",return_value=(0,0,False)) as receipt:
            launch_ios("test",case,"fresh",restart=True)
        calls=[entry.args[1] for entry in transport.call_args_list]
        self.assertEqual([call["script"] for call in calls],
                         ["mobile: terminateApp","mobile: queryAppState","mobile: launchApp","mobile: activeAppInfo"])
        self.assertEqual(calls[2]["args"][0]["arguments"][-2:],["--receipt","fresh"])
        receipt.assert_called_once_with("test","fresh")
        with patch("tools.long_task_acceptance.request",side_effect=[None,{"bundleId":BUNDLE}]), \
             patch("tools.long_task_acceptance.verify_ios",return_value=(1,0,False)):
            with self.assertRaisesRegex(RuntimeError,"receipt"):
                launch_ios("test",case,"fresh")

    def test_fixture_launch_timeout_recovers_only_from_confirmed_stopped_state(self):
        from tools.long_task_acceptance import launch_ios,BUNDLE
        from unittest.mock import Mock
        case={"pages":[{"title":"Setting","options":["yes","no"],"correct":"yes"}]}
        timeout=RuntimeError('Appium reported HTTP 400: Error Domain=XCTDaemonErrorDomain Code=5 "Timed out attempting to launch app."')
        for background in (False,True):
            replies=[timeout,3,None,1,1,None,{"bundleId":BUNDLE}] if background else [timeout,1,1,1,None,{"bundleId":BUNDLE}]
            with self.subTest(background=background),patch("tools.long_task_acceptance.request",side_effect=replies) as req, \
                 patch("tools.long_task_acceptance.verify_ios",return_value=(0,0,False)) as receipt, \
                 patch("tools.long_task_acceptance.time.sleep"):
                launch_ios("test",case,"new")
                commands=[c.args[1]["script"] for c in req.call_args_list]
                self.assertEqual(commands.count("mobile: launchApp"),2)
                self.assertEqual(commands.count("mobile: terminateApp"),int(background))
                self.assertEqual(commands[-1],"mobile: activeAppInfo")
                receipt.assert_called_once_with("test","new")

    def test_fixture_no_relaunch_if_already_verified_or_state_uncertain(self):
        from tools.long_task_acceptance import launch_ios,BUNDLE
        case={"pages":[{"title":"Setting","options":["yes","no"],"correct":"yes"}]}
        timeout=RuntimeError('Appium reported HTTP 400: Error Domain=XCTDaemonErrorDomain Code=5 "Timed out attempting to launch app."')
        for observed in ((0,0,False),(1,0,False),(-1,-1,False)):
            with self.subTest(receipt=observed),patch("tools.long_task_acceptance.request",side_effect=[timeout,4,{"bundleId":BUNDLE}]) as req, \
                 patch("tools.long_task_acceptance.verify_ios",return_value=observed):
                if observed==(0,0,False): launch_ios("test",case,"new")
                else:
                    with self.assertRaisesRegex(RuntimeError,"receipt"):
                        launch_ios("test",case,"new")
                self.assertEqual(sum(c.args[1]["script"]=="mobile: launchApp" for c in req.call_args_list),1)
        for choices in ([timeout,0],[timeout,1,3],[timeout,1,1,4],[TimeoutError("transport")],[RuntimeError("invalid session")]):
            with self.subTest(choices=choices),patch("tools.long_task_acceptance.request",side_effect=choices) as req, \
                 patch("tools.long_task_acceptance.time.sleep"),self.assertRaises((RuntimeError,TimeoutError)):
                launch_ios("test",case,"new")
            self.assertEqual(sum(c.args[1]["script"]=="mobile: launchApp" for c in req.call_args_list),1)

    def test_fixture_second_launch_timeout_never_replays_again(self):
        from tools.long_task_acceptance import launch_ios
        case={"pages":[{"title":"Setting","options":["yes","no"],"correct":"yes"}]}
        timeout=RuntimeError('Appium reported HTTP 400: Error Domain=XCTDaemonErrorDomain Code=5 "Timed out attempting to launch app."')
        with patch("tools.long_task_acceptance.request",side_effect=[timeout,1,1,1,timeout]) as req, \
             patch("tools.long_task_acceptance.time.sleep"),self.assertRaises(RuntimeError):
            launch_ios("test",case,"new")
        self.assertEqual(sum(c.args[1]["script"]=="mobile: launchApp" for c in req.call_args_list),2)

    def test_ios_wda_compilation_and_launch_are_separate_on_same_simulator(self):
        from tools.long_task_acceptance import wda_project, prebuild_wda, connect_ios_wda
        from pathlib import Path
        import tempfile
        with tempfile.TemporaryDirectory() as d:
            home=Path(d)/"appium"
            project=home/"node_modules/appium-webdriveragent/WebDriverAgent.xcodeproj"
            project.mkdir(parents=True)
            (project/"project.pbxproj").write_text("test")
            self.assertEqual(wda_project(home),project)
            derived=Path(d)/"derived"
            with patch("tools.long_task_acceptance.subprocess.run") as compiler:
                with self.assertRaisesRegex(RuntimeError,"runner app is missing"):
                    prebuild_wda("sim",project,derived)
                products=derived/"Build/Products"
                (products/"Debug-iphonesimulator/WebDriverAgentRunner-Runner.app").mkdir(parents=True)
                (products/"WebDriverAgentRunner_iphonesimulator-arm64.xctestrun").write_text("test")
                prebuild_wda("sim",project,derived)
            cmd=compiler.call_args.args[0]
            self.assertIn("build-for-testing",cmd)
            self.assertIn("RUN_CLANG_STATIC_ANALYZER=NO",cmd)
            self.assertNotIn("test-without-building",cmd)
            self.assertIn("platform=iOS Simulator,id=sim",cmd)
            with patch("tools.long_task_acceptance.request",return_value={"sessionId":"sid"}) as req:
                self.assertEqual(connect_ios_wda("sim",derived,"xcodebuild"),"sid")
            caps=req.call_args.args[1]["capabilities"]["alwaysMatch"]
            self.assertTrue(caps["appium:usePrebuiltWDA"])
            self.assertEqual(caps["appium:derivedDataPath"],str(derived))
            self.assertEqual(caps["appium:udid"],"sim")
            self.assertFalse(caps["appium:autoLaunch"])
            self.assertGreater(req.call_args.kwargs["timeout"],caps["appium:wdaLaunchTimeout"]/1000)

    def test_wda_direct_launcher_uses_same_compiled_runner_and_no_retry(self):
        from tools.long_task_acceptance import connect_ios_wda
        from pathlib import Path
        import tempfile
        with tempfile.TemporaryDirectory() as d:
            derived=Path(d)
            runner=derived/"Build/Products/Debug-iphonesimulator/WebDriverAgentRunner-Runner.app"
            with patch("tools.long_task_acceptance.request") as req:
                with self.assertRaisesRegex(RuntimeError,"runner app is missing"):
                    connect_ios_wda("sim",derived)
                req.assert_not_called()
            runner.mkdir(parents=True)
            with patch("tools.long_task_acceptance.request",return_value={"sessionId":"sid"}) as req:
                self.assertEqual(connect_ios_wda("sim",derived),"sid")
                caps=req.call_args.args[1]["capabilities"]["alwaysMatch"]
                self.assertTrue(caps["appium:usePreinstalledWDA"])
                self.assertEqual(caps["appium:prebuiltWDAPath"],str(runner))
                self.assertEqual(caps["appium:udid"],"sim")
                self.assertFalse(caps["appium:autoLaunch"])
                self.assertNotIn("appium:usePrebuiltWDA",caps)
                self.assertNotIn("appium:derivedDataPath",caps)
                self.assertEqual(req.call_count,1)
                self.assertEqual(req.call_args.kwargs["timeout"],540)
            for failure in (TimeoutError(),RuntimeError("failed"),{"sessionId":"bad/path"}):
                with self.subTest(failure=failure), \
                     patch("tools.long_task_acceptance.request") as req, \
                     patch("tools.long_task_acceptance.report_wda_startup_diagnostics") as report:
                    if isinstance(failure,Exception): req.side_effect=failure
                    else: req.return_value=failure
                    with self.assertRaises((RuntimeError,OSError)):
                        connect_ios_wda("sim",derived)
                    self.assertEqual(req.call_count,1)
                    report.assert_called_once()

    def test_wda_settings_uses_bounded_timeout_and_readback(self):
        from tools.long_task_acceptance import configure_ios_wda, IOS_STREAM_SETTINGS
        from unittest.mock import call
        route="/session/sid/appium/settings"
        for initial in (None, TimeoutError("slow response")):
            with self.subTest(initial=initial):
                with patch("tools.long_task_acceptance.request",side_effect=[initial,dict(IOS_STREAM_SETTINGS)]) as req:
                    configure_ios_wda("sid")
                self.assertEqual(req.call_args_list,[
                    call(route,{"settings":IOS_STREAM_SETTINGS},timeout=90),
                    call(route,timeout=60)])
        with patch("tools.long_task_acceptance.request",side_effect=[TimeoutError(),{"screenshotQuality":0}]) as req:
            with self.assertRaisesRegex(RuntimeError,"not confirmed"):
                configure_ios_wda("sid")
            self.assertEqual(req.call_count,2)
        with patch("tools.long_task_acceptance.request",side_effect=RuntimeError("invalid session")) as req:
            with self.assertRaisesRegex(RuntimeError,"invalid session"):
                configure_ios_wda("sid")
            self.assertEqual(req.call_count,1)

    def test_transient_ocr_timeout_reobserves_after_input_never_replays(self):
        import subprocess
        for phase,at in (("after-input-stream",1),("after-input-native",2),("terminal-native",4)):
            with self.subTest(phase=phase):
                phone=FakePhone(self.pages(1))
                terminal_reads=0
                logs=[]
                def recognize(frame,lang):
                    nonlocal terminal_reads
                    if frame==1:
                        terminal_reads+=1
                        if terminal_reads==at:
                            raise subprocess.TimeoutExpired(["tesseract","stdin"],12)
                    return phone.pages[frame]
                with patch("autonomous.candidates",side_effect=recognize), \
                     patch("autonomous.codec_agrees",side_effect=lambda x,y:x==y), \
                     patch("autonomous.check_lossless_target"):
                    result=run_goal(phone,NativeSource(phone),FixturePlanner(),"Finish on SUMMARY",
                                    "eng",1,20,emit=logs.append,authorize=True)
                self.assertTrue(result["completed"])
                self.assertEqual(len(phone.taps),1)
                self.assertTrue(any('"ocr_timeout": "'+phase+'"' in row for row in logs))

    def test_repeated_post_input_ocr_timeout_stops_without_duplicate_tap(self):
        import subprocess
        phone=FakePhone(self.pages(1))
        logs=[]
        def recognize(frame,lang):
            if frame==1:
                raise subprocess.TimeoutExpired(["tesseract","stdin"],12)
            return phone.pages[frame]
        with patch("autonomous.candidates",side_effect=recognize), \
             patch("autonomous.codec_agrees",return_value=True), \
             patch("autonomous.check_lossless_target"):
            with self.assertRaisesRegex(SafeStop,"outcome unverified"):
                run_goal(phone,NativeSource(phone),FixturePlanner(),"Finish on SUMMARY",
                         "eng",1,20,emit=logs.append,authorize=True)
        self.assertEqual(len(phone.taps),1)
        self.assertEqual(sum('"ocr_timeout": "after-input-stream"' in row for row in logs),3)
        self.assertFalse(any('"verified_step"' in row for row in logs))

    def test_ocr_timeout_before_input_rechecks_fresh_state(self):
        import subprocess
        phone=FakePhone(self.pages(1))
        with patch("autonomous.candidates",side_effect=lambda frame,lang:phone.pages[frame]), \
             patch("autonomous.codec_agrees",return_value=True), \
             patch("autonomous.check_lossless_target",side_effect=[subprocess.TimeoutExpired(["tesseract"],12),None]):
            result=run_goal(phone,NativeSource(phone),FixturePlanner(),"Finish on SUMMARY",
                            "eng",1,20,emit=lambda x:None,authorize=True)
        self.assertTrue(result["completed"])
        self.assertEqual(len(phone.taps),1)

    def test_unrelated_subprocess_timeout_is_not_retried(self):
        import subprocess
        phone=FakePhone(self.pages(1))
        with patch("autonomous.candidates",side_effect=subprocess.TimeoutExpired(["ffmpeg"],12)) as read:
            with self.assertRaises(subprocess.TimeoutExpired):
                run_goal(phone,NativeSource(phone),FixturePlanner(),"Finish on SUMMARY",
                         "eng",1,20,emit=lambda x:None,authorize=True)
        self.assertEqual(read.call_count,1)
        self.assertEqual(phone.taps,[])

    def test_precompiled_wrong_goal_rejected_before_input(self):
        import tempfile,json
        from pathlib import Path
        from autonomous import ContractPlanner
        with tempfile.TemporaryDirectory() as d:
            path=Path(d)/"contract.json"
            path.write_text(json.dumps({"schema":1,"goal_sha256":"bad","criteria":[]}))
            with self.assertRaisesRegex(SafeStop,"different goal"):
                ContractPlanner(path).prepare("Finish at summary")

    def test_precompiled_contract_can_never_contain_tap_route(self):
        import tempfile,json
        from pathlib import Path
        from autonomous import ContractPlanner
        with tempfile.TemporaryDirectory() as d:
            path=Path(d)/"contract.json"
            path.write_text(json.dumps({"schema":1,"goal_sha256":"bad","criteria":[],"route":[{"x":10,"y":20}]}))
            with self.assertRaisesRegex(SafeStop,"invalid precompiled"):
                ContractPlanner(path)
