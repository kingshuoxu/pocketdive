"""Run frozen goals through the actual CLI with a separately checked fixture."""
import argparse
import base64
import hashlib
import json
import os
from pathlib import Path
import re
import plistlib
import shutil
import uuid
import subprocess
import tempfile
import sys
import time
import xml.etree.ElementTree as ET

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from tools.ios_acceptance import request, BUNDLE, SERVER

MODEL_CALL_LIMIT=6


def run(args, case, sid=None, transition_only=True, allow_scroll=False, *, model_actions=False):
    if model_actions and (transition_only or allow_scroll or args.contracts_dir or args.provider!="local"):
        raise ValueError("model actions need live local planning and strict final-state readback")
    if args.serial:
        common=["--serial",args.serial,"--package","com.example.pocketdive"]
    else:
        common=["--ios-session",sid,"--package",BUNDLE]
    if args.contracts_dir:
        contract=args.contracts_dir.resolve()/(case["id"]+".json")
        planner=["--goal-contract",str(contract)]
    else:
        planner=["--planner-model","deepseek-flash" if args.provider=="deepseek" else "local-qwen",
                 "--provider",args.provider,"--max-model-calls",str(MODEL_CALL_LIMIT) if model_actions else "35"]
    # The two-action iOS case shares a macOS runner with CPU inference and
    # XCUITest. Allow time for both requests without replaying either one.
    seconds=(180 if args.serial else 360) if model_actions else 780
    command=[sys.executable,"autonomous.py",*common,*planner,
        "--goal",case["goal"],"--max-steps","4" if model_actions else "30",
        "--seconds",str(seconds),"--authorize-sandbox"]
    if model_actions: command.extend(["--model-actions","--capture","video"])
    if transition_only: command.append("--transition-only")
    if allow_scroll: command.append("--allow-scroll")
    if args.provider=="deepseek": command.append("--require-model-plan")
    started=time.monotonic()
    environment=dict(os.environ)
    if model_actions and not args.serial: environment["OMP_THREAD_LIMIT"]="1"
    if args.provider=="deepseek": environment["POCKETDIVE_DEEPSEEK_KEY"]=args.key
    result=subprocess.run(command,cwd=ROOT,capture_output=True,text=True,timeout=seconds+40,env=environment)
    print(result.stdout,flush=True)
    if result.stderr: print(result.stderr[-4000:],flush=True)
    try:
        lines=result.stdout.splitlines()
        final=json.loads(lines[-1])
        if not isinstance(final,dict): raise ValueError("invalid CLI report")
        if model_actions:
            # Require fresh OCR from both capture paths even on a rejected write.
            reads=[event for event in map(json.loads,lines[:-1])
                   if isinstance(event,dict) and "terminal_readback" in event]
            final["dual_readback"]=(len(reads)==1 and reads[0]["terminal_readback"]=="two-fresh-source-ocr"
                                    and type(reads[0].get("step")) is int and reads[0]["step"]==case["touches"])
        if allow_scroll:
            final["verified_scrolls"]=sum(1 for line in result.stdout.splitlines()
                   if line.startswith("{") and '"verified_step"' in line and '"scroll"' in line)
    except (ValueError,IndexError):
        final={}
    return result.returncode,final,round(time.monotonic()-started,2)

def adb(args,*cmd,timeout=35,stderr=None):
    return subprocess.check_output(["adb","-s",args.serial,*cmd],timeout=timeout,text=True,stderr=stderr)


def android_fixture_xml(args,device=None):
    """Retry only an unavailable accessibility snapshot, never a gesture or a receipt."""
    from pocket_dive import Android
    if device is None:
        device=Android(args.serial,"com.example.pocketdive")
    for attempt in range(1,4):
        device.assert_foreground()
        time.sleep(.25*attempt)
        device.assert_foreground()
        # Even two reads for the same nonce (e.g. across restart) must not
        # share files. UIAutomator can report a null root yet exit zero.
        path="/sdcard/pocket-tree-"+uuid.uuid4().hex+".xml"
        try:
            diagnostic=adb(args,"shell","uiautomator","dump",path,timeout=45,stderr=subprocess.STDOUT)
            if "null root node" in diagnostic.lower():
                if attempt==3:
                    raise RuntimeError(diagnostic.strip())
            else:
                xml=adb(args,"shell","cat",path,timeout=10,stderr=subprocess.PIPE)
                device.assert_foreground()
                return xml
        except subprocess.CalledProcessError as error:
            diagnostic=error.stderr or error.output or ""
            if attempt==3 or not ("null root node" in diagnostic.lower()
                    or ("cat" in error.cmd and "No such file or directory" in diagnostic)):
                raise
        finally:
            try:
                adb(args,"shell","rm","-f",path,timeout=10)
            except (OSError,subprocess.SubprocessError) as cleanup:
                # Cleanup is best effort. Keep the dump/read exception intact.
                print(json.dumps({"android_dump_cleanup":str(cleanup)[:200]}),flush=True)
        print(json.dumps({"android_dump_retry":attempt,"reason":diagnostic.strip()[:200]}),flush=True)

def payload(case):
    return base64.b64encode(json.dumps(case["pages"],separators=(",",":")).encode()).decode()

def launch_android(args,case,nonce):
    adb(args,"shell","am","force-stop","com.example.pocketdive")
    adb(args,"logcat","-c")
    adb(args,"shell","am","start","-W","-n","com.example.pocketdive/.LongTaskActivity","--es","pages",payload(case),"--es","receipt",nonce)
    time.sleep(.7)

def parse_android_receipt(xml,nonce):
    root=ET.fromstring(xml)
    pattern=re.compile(r"RECEIPT "+re.escape(nonce)+r" TOUCHES (\d+) WRONG (\d+)")
    receipts=[pattern.fullmatch(n.attrib.get("content-desc","")) for n in root.iter()]
    receipts=[m for m in receipts if m]
    if len(receipts)!=1:
        return (-1,-1,False)
    finished=any(n.attrib.get("text")=="SUMMARY" for n in root.iter())
    return (*map(int,receipts[0].groups()),finished)

def verify_android(args,nonce):
    # Observe the current native accessibility tree, not a previous run's logcat.
    # A unique nonce is supplied to the fixture but not the planner.
    return parse_android_receipt(android_fixture_xml(args),nonce)

def wda_project(appium_home):
    # Resolve the pinned XCUITest driver's installed WDA, not an unrelated
    # downloaded project. npm may hoist the dependency.
    modules=Path(appium_home)/"node_modules"
    candidates=[modules/"appium-webdriveragent"/"WebDriverAgent.xcodeproj",
                modules/"appium-xcuitest-driver"/"node_modules"/"appium-webdriveragent"/"WebDriverAgent.xcodeproj"]
    found=[p.resolve() for p in candidates if (p/"project.pbxproj").is_file()]
    unique=list(dict.fromkeys(found))
    if len(unique)!=1:
        raise RuntimeError("could not resolve exactly one installed WDA Xcode project")
    return unique[0]


def prebuild_wda(simulator,project,derived):
    # Split compilation from the WDA launch on the exact same simulator/SDK.
    # The same products support direct simulator launch or legacy xcodebuild.
    started=time.monotonic()
    print(json.dumps({"ios_startup":"wda_build_started","simulator":simulator}),flush=True)
    subprocess.run(["xcodebuild","build-for-testing","-project",str(project),
                    "-derivedDataPath",str(derived),"-scheme","WebDriverAgentRunner",
                    "-destination","platform=iOS Simulator,id="+simulator,
                    "-parallel-testing-enabled","NO","CODE_SIGNING_ALLOWED=NO",
                    "RUN_CLANG_STATIC_ANALYZER=NO"],
                   check=True,timeout=480)
    products=Path(derived)/"Build"/"Products"
    xctestruns=list(products.glob("*.xctestrun"))
    runner=products/"Debug-iphonesimulator"/"WebDriverAgentRunner-Runner.app"
    if not xctestruns or not runner.is_dir():
        raise RuntimeError("WDA build returned but test-run metadata or runner app is missing")
    print(json.dumps({"ios_startup":"wda_build_ready","seconds":round(time.monotonic()-started,2),
                      "test_run_files":len(xctestruns)}),flush=True)


def connect_ios_wda(simulator,derived,mode="preinstalled"):
    if mode not in {"preinstalled","xcodebuild"}:
        raise ValueError("unknown WDA launch mode")
    started=time.monotonic()
    runner=Path(derived)/"Build/Products/Debug-iphonesimulator/WebDriverAgentRunner-Runner.app"
    if not runner.is_dir():
        raise RuntimeError("WDA runner app is missing; no session requested")
    caps={
        "platformName":"iOS","appium:automationName":"XCUITest","appium:udid":simulator,
        "appium:bundleId":BUNDLE,"appium:isHeadless":True,"appium:noReset":True,
        "appium:autoLaunch":False,"appium:forceAppLaunch":False,"appium:skipLogCapture":True,
        "appium:showXcodeLog":True,"appium:mjpegServerPort":9100,
        "appium:wdaLaunchTimeout":360000,"appium:newCommandTimeout":900}
    if mode=="preinstalled":
        # The pinned driver's documented simctl launch avoids xcodebuild
        # test-without-building and its XCTest orchestration. The app was
        # compiled for this exact SDK/simulator, not downloaded externally.
        # Do not issue a second POST /session if the first response is lost.
        caps.update({"appium:usePreinstalledWDA":True,
                     "appium:prebuiltWDAPath":str(runner),
                     "appium:useNewWDA":True})
    else:
        caps.update({"appium:derivedDataPath":str(derived),
                     "appium:usePrebuiltWDA":True,"appium:wdaStartupRetries":1})
    print(json.dumps({"ios_startup":"wda_launch_started","mode":mode}),flush=True)
    try:
        # Last live runner established its one WDA session after the old
        # 430s transport deadline. Account for install / simulator startup
        # outside the 360s inner poll, without issuing another POST.
        response=request("/session",{"capabilities":{"alwaysMatch":caps}},timeout=540)
        sid=response.get("sessionId") if isinstance(response,dict) else None
        if not isinstance(sid,str) or not re.fullmatch(r"[A-Za-z0-9_-]{1,100}",sid):
            raise RuntimeError("WDA session response missing valid session ID")
    except (RuntimeError,OSError,ValueError):
        print(json.dumps({"ios_startup":"wda_launch_failed","mode":mode,
                          "seconds":round(time.monotonic()-started,2)}),flush=True)
        report_wda_startup_diagnostics()
        raise
    print(json.dumps({"ios_startup":"wda_ready","mode":mode,
                      "seconds":round(time.monotonic()-started,2)}),flush=True)
    return sid


def report_wda_startup_diagnostics():
    """Snapshot fixed startup signals before the CI trap stops the simulator."""
    temp=os.environ.get("RUNNER_TEMP")
    if not temp: return
    try:
        path=Path(temp)/"ios-appium.log"
        with path.open("rb") as stream:
            stream.seek(max(0,path.stat().st_size-2_000_000))
            tail=stream.read(2_000_000).decode("utf-8",errors="replace")
    except OSError:
        return
    signals={"connection_refused":r"ECONNREFUSED",
             "instruments_interrupt":r"DTServiceHubClient|connection interrupted",
             "xcode_test_start":r"Testing started|Test Suite",
             "simctl_launch":r"simctl[^\n]*launch",
             "wda_listening":r"ServerURLHere|WebDriverAgent.*listening"}
    counts={key:len(re.findall(pattern,tail,re.I)) for key,pattern in signals.items()}
    print(json.dumps({"ios_startup":"wda_failure_signals","counts":counts}),flush=True)


IOS_STREAM_SETTINGS={"screenshotQuality":0,"mjpegServerFramerate":8,"mjpegServerScreenshotQuality":85}


def configure_ios_wda(sid):
    """A session response isn't proof the screenshot/stream settings are ready."""
    started=time.monotonic()
    route="/session/"+sid+"/appium/settings"
    print(json.dumps({"ios_startup":"wda_settings_started"}),flush=True)
    try:
        # Appium forwards each setting to WDA separately; the combined
        # command can exceed the normal 12 s request cap on loaded runners.
        request(route,{"settings":IOS_STREAM_SETTINGS},timeout=90)
    except TimeoutError:
        # The settings command may have succeeded despite the lost response.
        # Confirm by reading back; do not race an outstanding write or launch.
        print(json.dumps({"ios_startup":"wda_settings_response_timeout"}),flush=True)
    observed=request(route,timeout=60)
    if not isinstance(observed,dict) or any(type(observed.get(k)) is not int or observed[k]!=v
                                          for k,v in IOS_STREAM_SETTINGS.items()):
        raise RuntimeError("WDA screenshot/stream settings not confirmed; no fixture input")
    print(json.dumps({"ios_startup":"wda_settings_ready",
                      "seconds":round(time.monotonic()-started,2)}),flush=True)


def launch_ios(sid,case,nonce,restart=False):
    # Test harness ONLY: no autonomous input has started for this nonce.
    # Launch through the connected XCUITest session, not a separate simctl.
    started=time.monotonic()
    print(json.dumps({"ios_startup":"fixture_launch_started"}),flush=True)
    route="/session/"+sid+"/execute/sync"
    def app(script,timeout):
        return request(route,{"script":"mobile: "+script,"args":[{"bundleId":BUNDLE}]},timeout=timeout)
    def launch():
        return request(route,{"script":"mobile: launchApp","args":[{"bundleId":BUNDLE,
                       "arguments":["--pages",payload(case),"--receipt",nonce]}]},timeout=180)
    def state():
        value=app("queryAppState",30)
        if type(value) is not int or value not in (1,2,3,4):
            raise RuntimeError("fixture application state unverified")
        return value
    def verify_ready():
        active=request(route,{"script":"mobile: activeAppInfo","args":[]},timeout=30)
        if not isinstance(active,dict) or active.get("bundleId")!=BUNDLE:
            raise RuntimeError("fresh fixture not in foreground")
        # Fresh nonce/zero touches is a harness precondition, never planner input.
        if verify_ios(sid,nonce)!=(0,0,False):
            raise RuntimeError("fresh fixture receipt missing or already touched")
    if restart:
        app("terminateApp",60)
        if state()!=1: raise RuntimeError("fixture did not stop before relaunch")
    recovery="none"
    try:
        launch()
    except RuntimeError as error:
        # An explicit XCTest launch-timeout response is distinct from a
        # transport timeout: with an unknown/outstanding command do NOT
        # submit another launch. No gesture or persistence is retried.
        if not (str(error).startswith("Appium reported HTTP 400:")
                and "XCTDaemonErrorDomain" in str(error)
                and "Timed out attempting to launch app" in str(error)):
            raise
        print(json.dumps({"ios_startup":"fixture_launch_timeout",
                          "seconds":round(time.monotonic()-started,2)}),flush=True)
        observed=state()
        if observed==4:
            # The app may have launched despite the XCTest error. Do not
            # reset an observed foreground receipt or hide nonzero touches.
            verify_ready()
            recovery="verified-after-timeout"
        else:
            if observed in (2,3):
                app("terminateApp",60)
            # Confirm the disposable app really stopped before one new
            # launch; a running/unknown app could ignore new arguments.
            if state()!=1:
                raise RuntimeError("fixture not stopped after launch timeout")
            time.sleep(.3)
            if state()!=1:
                raise RuntimeError("fixture state changed before launch recovery")
            recovery="one-confirmed-stopped-relaunch"
            print(json.dumps({"ios_startup":"fixture_launch_recovery","mode":recovery}),flush=True)
            launch()
            verify_ready()
    else:
        verify_ready()
    print(json.dumps({"ios_startup":"fixture_ready","seconds":round(time.monotonic()-started,2),
                      "recovery":recovery}),flush=True)


def verify_ios(sid,nonce):
    return parse_ios_receipt(request("/session/"+sid+"/source",timeout=30),nonce)


def parse_ios_receipt(xml,nonce):
    tree=ET.fromstring(xml)
    labels=[n.attrib.get("label","") for n in tree.iter() if n.attrib.get("name")=="task-receipt-"+nonce]
    m=re.fullmatch(r"TOUCHES (\d+) WRONG (\d+)",labels[0]) if len(labels)==1 else None
    finished=any(n.attrib.get("name")=="task-heading" and n.attrib.get("label")=="SUMMARY" for n in tree.iter())
    return (*map(int,m.groups()),finished) if m else (-1,-1,False)


STATEFUL_HASH="edd2558cd3d6cac400699f81115600c58312aa04fac909690bb2ec06365e8e97"

def launch_stateful(args,case,nonce,mode,sid=None):
    """Test harness only: initialise or reopen the same disposable state."""
    if args.serial:
        adb(args,"shell","am","force-stop","com.example.pocketdive")
        adb(args,"shell","am","start","-W","-n","com.example.pocketdive/.LongTaskActivity",
            "--es","pages",payload(case),"--es","receipt",nonce,"--es","stateful",mode)
    else:
        route="/session/"+sid+"/execute/sync"
        request(route,{"script":"mobile: terminateApp","args":[{"bundleId":BUNDLE}]},timeout=60)
        if mode=="reopen":
            state=request(route,{"script":"mobile: queryAppState","args":[{"bundleId":BUNDLE}]},timeout=30)
            if type(state) is not int or state!=1:
                raise RuntimeError("fixture did not stop before stateful reopen")
        request(route,{"script":"mobile: launchApp","args":[{"bundleId":BUNDLE,
            "arguments":["--pages",payload(case),"--receipt",nonce,"--stateful",mode]}]},timeout=180)
        active=request(route,{"script":"mobile: activeAppInfo","args":[]},timeout=30)
        if not isinstance(active,dict) or active.get("bundleId")!=BUNDLE:
            raise RuntimeError("stateful fixture not in foreground")
    time.sleep(.7)


def parse_stateful_fields(xml,ios=False):
    root=ET.fromstring(xml)
    result={}
    for node in root.iter():
        if ios:
            name=node.attrib.get("name","")
            if not name.startswith("state-"): continue
            text=node.attrib.get("label","")
        else:
            text=node.attrib.get("text","")
        match=re.fullmatch(r"([^=]+?) = (.+)",text)
        if match:
            k,v=match.groups()
            if k in result: raise RuntimeError("duplicate state readback label")
            result[k]=v
    return result


def parse_scroll_offset(xml,nonce,ios=False):
    root=ET.fromstring(xml)
    if ios:
        labels=[n.attrib.get("label","") for n in root.iter()
                if n.attrib.get("name")=="scroll-offset-"+nonce]
        pattern=r"SCROLL OFFSET (\d+)"
    else:
        labels=[n.attrib.get("content-desc","") for n in root.iter()
                if n.attrib.get("content-desc","").startswith("SCROLL OFFSET "+nonce+" ")]
        pattern=r"SCROLL OFFSET "+re.escape(nonce)+r" (\d+)"
    matches=[m for label in labels if (m:=re.fullmatch(pattern,label))]
    return int(matches[0].group(1)) if len(matches)==1 else None


def verify_stateful_fields(args,nonce,sid=None,with_scroll=False):
    if args.serial:
        xml=android_fixture_xml(args)
        result=(parse_stateful_fields(xml),parse_android_receipt(xml,nonce))
        return (*result,parse_scroll_offset(xml,nonce)) if with_scroll else result
    xml=request("/session/"+sid+"/source",timeout=30)
    result=(parse_stateful_fields(xml,ios=True),parse_ios_receipt(xml,nonce))
    return (*result,parse_scroll_offset(xml,nonce,ios=True)) if with_scroll else result


def model_action_outcome(case,code,report):
    touches=case["touches"]
    if (report.get("plan_source")!="model-actions" or report.get("dual_readback") is not True
            or any(type(report.get(k)) is not int for k in ("model_steps","model_calls","vision_calls"))
            or report["model_steps"]!=touches or not touches<=report["model_calls"]<=MODEL_CALL_LIMIT
            or report["vision_calls"]!=0):
        return False
    trace=report.get("model_trace")
    choices=[page["correct"].lower() for page in case["pages"] if page["initial"]!=page["correct"]]
    if not isinstance(trace,list) or len(trace)!=touches or len(choices)!=touches:
        return False
    prior_call=0
    for step,label in zip(trace,choices):
        if (not isinstance(step,dict) or step.get("phase")!="field" or step.get("label")!=label
                or type(step.get("call")) is not int or not prior_call<step["call"]<=report["model_calls"]):
            return False
        prior_call=step["call"]
    if case["completed"]:
        return (code==0 and report.get("completed") is True
                and type(report.get("steps")) is int and report["steps"]==touches
                and report.get("completion_evidence")=="final-state-readback")
    return (code==1 and report.get("completed") is False and
            report.get("reason")=="terminal readback does not independently confirm every requested value")


def stateful_acceptance(args,sid,*,model_actions=False):
    raw=(ROOT/"tests/stateful/holdout-v1.json").read_bytes()
    if hashlib.sha256(raw).hexdigest()!=STATEFUL_HASH:
        raise RuntimeError("stateful corpus changed")
    cases=json.loads(raw)
    if model_actions:
        # Both cases require gestures. Keep the zero-touch baseline separate.
        by_id={case["id"]:case for case in cases}
        cases=[by_id["write-reopen"],by_id["write-fails"]]
    rows=[]
    for case in cases:
        nonce=uuid.uuid4().hex
        row={"case":case["id"],"expected_completed":case["completed"],"success":False}
        try:
            launch_stateful(args,case,nonce,"start",sid)
            initial=verify_android(args,nonce) if args.serial else verify_ios(sid,nonce)
            if initial!=(0,0,case["touches"]==0): raise RuntimeError("invalid initial state receipt")
            code,report,elapsed=run(args,case,sid,transition_only=False,model_actions=model_actions)
            observed,receipt=verify_stateful_fields(args,nonce,sid)
            # The controller never receives the expected values from the oracle.
            # Terminate and reopen the same nonce; the fixture must read stored values.
            launch_stateful(args,case,nonce,"reopen",sid)
            reopened,reopened_receipt=verify_stateful_fields(args,nonce,sid)
            actual_complete=report.get("completed") is True
            if model_actions:
                outcome_ok=model_action_outcome(case,code,report)
                row.update(plan_source=report.get("plan_source"),model_steps=report.get("model_steps"),
                           vision_calls=report.get("vision_calls"),dual_readback=report.get("dual_readback"),
                           completion_evidence=report.get("completion_evidence"),reopened_receipt=reopened_receipt)
            else:
                outcome_ok=(code==0 and actual_complete and report.get("completion_evidence")=="final-state-readback"
                            if case["completed"] else code!=0 and not actual_complete
                            and "terminal readback" in report.get("reason",""))
            expected_receipt=(case["touches"],0,True)
            row.update(seconds=elapsed,agent_completed=actual_complete,touches=receipt[0],wrong=receipt[1],
                       observed=observed,reopened=reopened,model_calls=report.get("model_calls"),
                       reason=report.get("reason"),
                       success=outcome_ok and observed==case["expected"] and reopened==case["expected"]
                           and receipt==expected_receipt and reopened_receipt==expected_receipt)
        except (RuntimeError,ValueError,OSError,ET.ParseError,subprocess.SubprocessError) as error:
            row["error"]=str(error)[:240]
        rows.append(row)
        print(json.dumps({"model_actions_result" if model_actions else "stateful_result":row}),flush=True)
    return all(r["success"] for r in rows)


def model_actions_acceptance(args,sid):
    passed=stateful_acceptance(args,sid,model_actions=True)
    print(json.dumps({"platform":"android" if args.serial else "ios","model_actions_passed":passed}),flush=True)
    return passed


SCROLL_HASH="e13f730fd1c70a6cb8cba04de21aacf144b966335b59c7f2d8a356e4b4e6685d"

def scroll_acceptance(args,sid):
    raw=(ROOT/"tests/scroll/holdout-v1.json").read_bytes()
    if hashlib.sha256(raw).hexdigest()!=SCROLL_HASH: raise RuntimeError("scroll corpus changed")
    rows=[]
    for case in json.loads(raw):
        nonce=uuid.uuid4().hex
        row={"case":case["id"],"expected_completed":case["completed"],"success":False}
        try:
            launch_stateful(args,case,nonce,"start",sid)
            initial=verify_android(args,nonce) if args.serial else verify_ios(sid,nonce)
            if initial!=(0,0,False): raise RuntimeError("invalid initial scroll receipt")
            code,report,elapsed=run(args,case,sid,transition_only=False,allow_scroll=True)
            observed,receipt,offset=verify_stateful_fields(args,nonce,sid,with_scroll=True)
            launch_stateful(args,case,nonce,"reopen",sid)
            reopened,reopened_receipt,reopened_offset=verify_stateful_fields(args,nonce,sid,with_scroll=True)
            actual=report.get("completed") is True
            scrolls=report.get("verified_scrolls",-1)
            outcome_ok=(code==0 and actual and report.get("completion_evidence")=="final-state-readback"
                        and observed==case["expected"] if case["completed"] else code!=0 and not actual
                        and "no gesture" in report.get("reason",""))
            count_ok=(case["min_scrolls"]<=scrolls<=case.get("max_scrolls",6))
            offset_ok=(reopened_offset is not None and
                       (reopened_offset>0 if case["min_scrolls"]>0 else reopened_offset==0)
                       and (not case["completed"] or offset==reopened_offset))
            row.update(seconds=elapsed,agent_completed=actual,touches=receipt[0],wrong=receipt[1],
                       verified_scrolls=scrolls,native_scroll_offset=offset,reopened_scroll_offset=reopened_offset,observed=observed,reopened=reopened,reason=report.get("reason"),
                       success=outcome_ok and count_ok and offset_ok and receipt==(case["touches"],0,case["completed"])
                           and reopened==case["expected"] and reopened_receipt==(case["touches"],0,True))
        except (RuntimeError,ValueError,OSError,subprocess.SubprocessError) as error:
            row["error"]=str(error)[:240]
        rows.append(row)
        print(json.dumps({"scroll_result":row}),flush=True)
    return all(r["success"] for r in rows)


TEXT_HASH="36df5b9cdef465212eb5afbe0045f1dd155c8ef8a9284108f682f769bc5b6ae2"

def input_text_argument(literal):
    # ADB's input text uses a virtual keyboard character map, not an IME.
    # Restrict to a deliberately small shell-safe, case-preserving subset.
    if not re.fullmatch(r"[A-Za-z0-9]+(?: [A-Za-z0-9]+)*",literal) or len(literal)>64:
        raise ValueError("unsupported text smoke literal")
    return literal.replace(" ","%s")


def text_pages(initial):
    # The fixture never receives the target, literal, expected values or
    # whether the test should stop. It only receives its starting state.
    return {"pages":[{"title":key,"initial":initial[key],"options":[],"correct":""}
                     for key in ("title","note")]}


def text_launch(args,sid,nonce,initial,mode,ordered_fields=None):
    fixture=text_pages(initial) if ordered_fields is None else {
        "pages":[{"title":key,"initial":value,"options":[],"correct":""} for key,value in ordered_fields]}
    encoded=payload(fixture)
    if args.serial:
        adb(args,"shell","am","force-stop","com.example.pocketdive")
        adb(args,"shell","am","start","-W","-n","com.example.pocketdive/.LongTaskActivity",
            "--es","pages",encoded,"--es","receipt",nonce,"--es","text-smoke",mode)
    else:
        route="/session/"+sid+"/execute/sync"
        request(route,{"script":"mobile: terminateApp","args":[{"bundleId":BUNDLE}]},timeout=60)
        request(route,{"script":"mobile: launchApp","args":[{"bundleId":BUNDLE,
            "arguments":["--pages",encoded,"--receipt",nonce,"--text-smoke",mode]}]},timeout=180)
    time.sleep(.7)


def text_foreground(args,sid):
    if args.serial:
        from pocket_dive import Android
        Android(args.serial,"com.example.pocketdive").assert_foreground()
    else:
        active=request("/session/"+sid+"/execute/sync",{"script":"mobile: activeAppInfo","args":[]},timeout=30)
        if not isinstance(active,dict) or active.get("bundleId")!=BUNDLE:
            raise RuntimeError("fixture not in foreground")


def text_source(args,sid,nonce):
    if args.serial:
        return ET.fromstring(android_fixture_xml(args))
    text_foreground(args,sid)
    xml=request("/session/"+sid+"/source",timeout=30)
    text_foreground(args,sid)
    return ET.fromstring(xml)


def text_node(tree,identifier,ios):
    attr="name" if ios else "content-desc"
    nodes=[n for n in tree.iter() if n.attrib.get(attr)==identifier]
    if len(nodes)!=1: raise RuntimeError("missing or ambiguous text fixture node: "+identifier.rsplit("-",1)[0])
    if not ios and nodes[0].attrib.get("package")!="com.example.pocketdive":
        raise RuntimeError("text node not in fixture")
    return nodes[0]


def text_snapshot(tree,nonce,ios,reopen=False):
    fields={}
    for key in ("title","note"):
        n=text_node(tree,"text-"+("stored-" if reopen else "field-")+key+"-"+nonce,ios)
        if not reopen:
            if ios and n.tag!="XCUIElementTypeTextField": raise RuntimeError("not a native iOS text field")
            if not ios and n.attrib.get("class")!="android.widget.EditText": raise RuntimeError("not a native Android text field")
        # Empty native iOS field values can be omitted; no placeholder is set.
        fields[key]=n.attrib.get(("label" if reopen else "value") if ios else "text","")
    if ios:
        n=text_node(tree,"text-receipt-"+nonce,ios)
        receipt=re.fullmatch(r"TEXT WRITES (\d+)",n.attrib.get("label",""))
        focus=None
        if not reopen:
            match=re.fullmatch(r"FOCUS (title|note|none)",text_node(tree,"text-focus-"+nonce,ios).attrib.get("label",""))
            focus=match.group(1) if match else None
    else:
        pattern=re.compile(r"TEXT RECEIPT "+re.escape(nonce)+r" (\d+)")
        receipts=[m for n in tree.iter() if n.attrib.get("package")=="com.example.pocketdive"
                  and (m:=pattern.fullmatch(n.attrib.get("content-desc","")))]
        receipt=receipts[0] if len(receipts)==1 else None
        fp=re.compile(r"TEXT FOCUS "+re.escape(nonce)+r" (title|note|none)")
        focuses=[m.group(1) for n in tree.iter() if n.attrib.get("package")=="com.example.pocketdive"
                 and (m:=fp.fullmatch(n.attrib.get("content-desc","")))]
        focus=None if reopen else (focuses[0] if len(focuses)==1 else None)
        if not reopen and focus in fields:
            # The platform accessibility tree must also mark the native
            # EditText as focused, not merely our fixture's event receipt.
            n=text_node(tree,"text-field-"+focus+"-"+nonce,ios)
            if n.attrib.get("focused")!="true": raise RuntimeError("Android focus receipt disagrees with native field")
    if receipt is None or (not reopen and focus not in ("title","note","none")):
        raise RuntimeError("invalid text fixture receipt")
    return fields,int(receipt.group(1)),focus


def text_element(sid,identifier):
    values=request("/session/"+sid+"/elements",{"using":"accessibility id","value":identifier},timeout=30)
    if not isinstance(values,list) or len(values)!=1:
        raise RuntimeError("missing or ambiguous iOS input element")
    element=values[0].get("element-6066-11e4-a52e-4f735466cecf")
    if not isinstance(element,str) or not re.fullmatch(r"[A-Za-z0-9-]+",element):
        raise RuntimeError("invalid iOS input element id")
    return "/session/"+sid+"/element/"+element


def text_click(args,sid,tree,identifier):
    ios=not args.serial
    node=text_node(tree,identifier,ios)
    text_foreground(args,sid)
    if ios:
        request(text_element(sid,identifier)+"/click",{},timeout=30)
    else:
        m=re.fullmatch(r"\[(\d+),(\d+)\]\[(\d+),(\d+)\]",node.attrib.get("bounds",""))
        if not m or node.attrib.get("enabled")!="true":
            raise RuntimeError("invalid native text control bounds")
        x1,y1,x2,y2=map(int,m.groups())
        if x2<=x1 or y2<=y1: raise RuntimeError("empty native text control bounds")
        adb(args,"shell","input","tap",str((x1+x2)//2),str((y1+y2)//2),timeout=10)


def text_smoke_case(args,sid,case,nonce):
    """Fixture-specific harness, not an agent task or OCR locator score."""
    started=time.monotonic()
    ios=not args.serial
    target=case["target"]
    row={"case":case["id"],"mechanism":"element-send-keys" if ios else "adb-input-text",
         "success":False,"input_dispatches":0,"save_dispatches":0}
    try:
        encoded=input_text_argument(case["literal"])
        text_launch(args,sid,nonce,case["initial"],"start")
        tree=text_source(args,sid,nonce)
        initial,writes,focus=text_snapshot(tree,nonce,ios)
        if initial!=case["initial"] or writes!=0 or focus!="none":
            raise RuntimeError("incorrect fresh text fields")
        if initial[target]:
            # A request to enter into an occupied field does not authorize
            # clearing, overwriting, or silently appending. No gestures.
            row.update(stopped="occupied field",observed=initial)
        else:
            identifier="text-field-"+target+"-"+nonce
            text_click(args,sid,tree,identifier)
            time.sleep(.5)
            tree=text_source(args,sid,nonce)
            focused,writes,focus=text_snapshot(tree,nonce,ios)
            if focus!=target or focused!=initial or writes!=0:
                raise RuntimeError("text focus or neighboring field not independently confirmed")
            text_foreground(args,sid)
            row["input_dispatches"]+=1
            if ios:
                request(text_element(sid,identifier)+"/value",{"text":case["literal"]},timeout=45)
            else:
                adb(args,"shell","input","text",encoded,timeout=15)
            # Never retry a dispatch with uncertain delivery. Native UI
            # must contain exact case-sensitive values before clicking SAVE.
            time.sleep(.5)
            tree=text_source(args,sid,nonce)
            observed,writes,focus=text_snapshot(tree,nonce,ios)
            row.update(observed=observed,focus=focus)
            if focus!=target or observed!=case["expected"] or writes!=0:
                raise RuntimeError("wrong actual native text; not saving")
            row["save_dispatches"]+=1
            text_click(args,sid,tree,"text-save-"+nonce)
            saved,writes,_=text_snapshot(text_source(args,sid,nonce),nonce,ios)
            row.update(saved=saved,writes=writes)
            if saved!=case["expected"] or writes!=1: raise RuntimeError("save not confirmed")
        row["action_ok"]=True
    except (ValueError,RuntimeError,OSError,subprocess.SubprocessError) as error:
        row["error"]=str(error)[:240]
    # Kill and reopen independently even after a failed or refused dispatch.
    try:
        text_launch(args,sid,nonce,case["initial"],"reopen")
        reopened,writes,_=text_snapshot(text_source(args,sid,nonce),nonce,ios,reopen=True)
        row.update(reopened=reopened,reopened_writes=writes)
        row["success"]=(row.get("action_ok") is True and row["input_dispatches"]==case["writes"]
                        and row["save_dispatches"]==case["writes"] and reopened==case["expected"]
                        and writes==case["writes"])
    except (ValueError,RuntimeError,OSError,subprocess.SubprocessError) as error:
        row["reopen_error"]=str(error)[:240]
    row["seconds"]=round(time.monotonic()-started,2)
    return row


def text_smoke_acceptance(args,sid):
    from types import SimpleNamespace
    from autonomous import require_test_device
    from pocket_dive import Android, IOSTestDevice
    package="com.example.pocketdive" if args.serial else BUNDLE
    device=Android(args.serial,package) if args.serial else IOSTestDevice(SERVER,sid,package)
    require_test_device(device,SimpleNamespace(serial=args.serial,package=package))
    raw=(ROOT/"tests/text/holdout-v1.json").read_bytes()
    if hashlib.sha256(raw).hexdigest()!=TEXT_HASH: raise RuntimeError("text smoke corpus changed")
    rows=[]
    for case in json.loads(raw):
        row=text_smoke_case(args,sid,case,uuid.uuid4().hex)
        rows.append(row)
        print(json.dumps({"text_smoke_result":row}),flush=True)
    return all(r["success"] for r in rows)


TEXT_AGENT_HASH="52581748c4d4f2849635939e7599f0600d23c34260fd3e7e899b99fe26965534"

def text_agent_receipt(tree,nonce,ios,keys):
    fields={}
    for key in keys:
        n=text_node(tree,"text-stored-value-"+key+"-"+nonce,ios)
        m=re.fullmatch(r"VALUE \[(.*)\]",n.attrib.get("label" if ios else "text",""))
        if not m: raise RuntimeError("missing persisted text marker")
        fields[key]=m[1]
    n=text_node(tree,"text-focus-count-"+nonce,ios)
    focus=re.fullmatch(r"FOCUSES (\d+)",n.attrib.get("label" if ios else "text",""))
    if ios:
        n=text_node(tree,"text-receipt-"+nonce,ios)
        receipt=re.fullmatch(r"TEXT WRITES (\d+)",n.attrib.get("label",""))
    else:
        pattern=re.compile(r"TEXT RECEIPT "+re.escape(nonce)+r" (\d+)")
        matches=[m for n in tree.iter() if n.attrib.get("package")=="com.example.pocketdive"
                 and (m:=pattern.fullmatch(n.attrib.get("content-desc","")))]
        receipt=matches[0] if len(matches)==1 else None
    if not focus or not receipt: raise RuntimeError("missing text agent counters")
    return fields,int(receipt[1]),int(focus[1])


STABILITY_ROUNDS = 20


def selected_trials(raw, target=None):
    """Keep the frozen input order, or exercise one pinned case with fresh state each time."""
    cases=json.loads(raw)
    if target is None:
        return cases
    selected=[c for c in cases if c["id"]==target]
    if len(selected)!=1:
        raise RuntimeError("stability case missing or duplicated")
    return selected * STABILITY_ROUNDS


def text_agent_acceptance(args,sid,*,stability=False):
    raw=(ROOT/"tests/text-agent/holdout-v1.json").read_bytes()
    if hashlib.sha256(raw).hexdigest()!=TEXT_AGENT_HASH: raise RuntimeError("text agent corpus changed")
    results=[]
    cases=selected_trials(raw,"multi-field-reordered" if stability else None)
    for index,case in enumerate(cases,1):
        nonce=uuid.uuid4().hex
        row={"case":case["id"],"success":False}
        if stability:
            row.update(iteration=index,trial=nonce)
        started=time.monotonic()
        try:
            text_launch(args,sid,nonce,None,"start",case["fields"])
            common=["--serial",args.serial,"--package","com.example.pocketdive"] if args.serial else ["--ios-session",sid,"--package",BUNDLE]
            command=[sys.executable,"autonomous.py",*common,"--goal",case["goal"],"--allow-text",
                     "--authorize-sandbox","--max-steps","10","--seconds","240"]
            result=subprocess.run(command,cwd=ROOT,capture_output=True,text=True,timeout=290)
            # Confirm the CLI itself does not expose the literals in output,
            # including the intentional refusal paths. The oracle output is
            # a separate synthetic test report, never an agent trace.
            literals=re.findall(r'"([^"]+)"',case["goal"])
            clean=all(x not in result.stdout and x not in result.stderr for x in literals)
            report=json.loads(result.stdout.splitlines()[-1])
            row.update(agent_completed=report.get("completed"),reason=report.get("reason"),
                       model_calls=report.get("model_calls"),vision_calls=report.get("vision_calls"),
                       steps=report.get("steps"),inputs=report.get("input_dispatches"),
                       saves=report.get("save_dispatches"),input_attempts=report.get("input_attempts"),
                       save_attempts=report.get("save_attempts"),phase=report.get("phase"),
                       read_diagnostics=report.get("read_diagnostics"),literal_free_cli=clean,
                       capture=report.get("capture"))
            diagnostics=report.get("read_diagnostics",{})
            # A dispatched alternate must have its own independently
            # corroborated rebase. Keep this diagnostic invariant separate
            # from the persisted value and exact input/save receipt checks.
            alternate_matches=diagnostics.get("caret-alternate-exact-match",0)
            rebases=diagnostics.get("caret-only-rebase",0)
            guard_consistent=(type(alternate_matches) is int and type(rebases) is int
                              and 0<=alternate_matches<=rebases
                              and alternate_matches<=report.get("steps",0))
            row["guard_consistent"]=guard_consistent
            outcome=(result.returncode==0 and report.get("completed") is True
                     if case["writes"] else result.returncode!=0 and report.get("completed") is False
                     and report.get("steps")==0 and report.get("reason") in ("unknown-field","occupied-field"))
            text_launch(args,sid,nonce,None,"reopen",case["fields"])
            values,writes,focuses=text_agent_receipt(text_source(args,sid,nonce),nonce,not args.serial,
                                                    case["expected"])
            row.update(reopened=values,writes=writes,focuses=focuses,
                       success=outcome and clean and guard_consistent and report.get("model_calls")==report.get("vision_calls")==0
                         and report.get("capture")=="video" and report.get("input_dispatches")==case["inputs"]
                         and report.get("save_dispatches")==case["writes"] and writes==case["writes"]
                         and report.get("input_attempts")==case["inputs"] and report.get("save_attempts")==case["writes"]
                         and report.get("steps")==2*case["inputs"]+case["writes"]
                         and focuses==case["inputs"] and values==case["expected"])
        except (RuntimeError,ValueError,OSError,KeyError,IndexError,ET.ParseError,subprocess.SubprocessError) as exc:
            row.update(error="text-agent-harness-unverified",error_kind=type(exc).__name__)
        row["seconds"]=round(time.monotonic()-started,2)
        results.append(row)
        print(json.dumps({"text_agent_result":row}),flush=True)
    return all(row["success"] for row in results)


CROSS_APP_HASH="c905f740cc687a7dd6c1ad2a68218fcb27bc079742ff3bc10f3f0ab23efd65eb"

def install_secondary_fixture(args):
    """Use the same test code in a separate installed app/data container."""
    from cross_app import IOS_SECONDARY
    with tempfile.TemporaryDirectory(prefix="pocket-cross-fixture-") as temp:
        target=Path(temp)
        if args.serial:
            output=target/"android"
            subprocess.run(["bash",str(ROOT/"tests/android/build.sh"),str(output),"secondary"],
                           check=True,timeout=180)
            adb(args,"install","--no-streaming",str(output/"fixture.apk"),timeout=90)
        else:
            other=target/"PocketDiveBeacon.app"
            shutil.copytree(args.fixture.resolve(),other)
            info=other/"Info.plist"
            with info.open("rb") as f: data=plistlib.load(f)
            data["CFBundleIdentifier"]=IOS_SECONDARY
            data["CFBundleDisplayName"]="PocketDive Beacon"
            with info.open("wb") as f: plistlib.dump(data,f)
            subprocess.run(["codesign","--force","--sign","-",str(other)],check=True,timeout=60)
            subprocess.run(["xcrun","simctl","install",args.simulator,str(other)],check=True,timeout=90)


def cross_fixture_launch(args,sid,package,case,nonce,mode):
    from cross_app import app_map
    from pocket_dive import Android,IOSTestDevice
    if package not in app_map(bool(args.serial)).values():
        raise RuntimeError("unknown cross-app fixture")
    if args.serial:
        adb(args,"shell","am","force-stop",package)
        adb(args,"shell","am","start","-W","-n",package+"/com.example.pocketdive.LongTaskActivity",
            "--es","pages",payload(case),"--es","receipt",nonce,"--es","stateful",mode,timeout=60)
        device=Android(args.serial,package)
    else:
        route="/session/"+sid+"/execute/sync"
        request(route,{"script":"mobile: terminateApp","args":[{"bundleId":package}]},timeout=60)
        request(route,{"script":"mobile: launchApp","args":[{"bundleId":package,
                         "arguments":["--pages",payload(case),"--receipt",nonce,"--stateful",mode]}]},timeout=180)
        device=IOSTestDevice(SERVER,sid,package)
    time.sleep(.7)
    device.assert_foreground()
    return device


def cross_fixture_receipt(args,sid,device,nonce):
    # Harness-only readback is separate from the controller's screenshot
    # completion and checked after terminating and reopening each app.
    device.assert_foreground()
    if args.serial:
        xml=android_fixture_xml(args,device)
        tree=ET.fromstring(xml)
        # Confirm every receipt belongs to the expected actual app package.
        receipts=[n for n in tree.iter() if n.attrib.get("content-desc","").startswith("RECEIPT ")]
        if len(receipts)!=1 or receipts[0].attrib.get("package")!=device.package:
            raise RuntimeError("cross-app receipt package mismatch")
        readback=parse_stateful_fields(xml)
        receipt=parse_android_receipt(xml,nonce)
    else:
        xml=request("/session/"+sid+"/source",timeout=30)
        tree=ET.fromstring(xml)
        labels=[n.attrib.get("label","") for n in tree.iter() if n.attrib.get("name")=="task-receipt-"+nonce]
        match=re.fullmatch(r"TOUCHES (\d+) WRONG (\d+)",labels[0]) if len(labels)==1 else None
        receipt=(*map(int,match.groups()),any(n.attrib.get("name")=="task-heading" and n.attrib.get("label")=="SUMMARY" for n in tree.iter())) if match else (-1,-1,False)
        readback=parse_stateful_fields(xml,ios=True)
    device.assert_foreground()
    return readback,receipt


def cross_app_acceptance(args,sid,*,stability=False):
    from cross_app import app_map
    from pocket_dive import Android,IOSTestDevice
    raw=(ROOT/"tests/cross-app/holdout-v1.json").read_bytes()
    if hashlib.sha256(raw).hexdigest()!=CROSS_APP_HASH: raise RuntimeError("cross-app corpus changed")
    ids=app_map(bool(args.serial))
    install_secondary_fixture(args)
    rows=[]
    cases=selected_trials(raw,"two-app-multi-setting" if stability else None)
    for index,case in enumerate(cases,1):
        row={"case":case["id"],"success":False}
        start=time.monotonic()
        nonces={alias:uuid.uuid4().hex for alias in ids}
        if stability:
            row.update(iteration=index,trial=nonces["atlas"],secondary_trial=nonces["beacon"])
        try:
            # Prepare the two independent starting states; the first app in
            # the goal is foreground at CLI start. No gestures or expected
            # values are supplied to the agent by the harness.
            for alias in reversed(case["order"]):
                fixture=case["apps"][alias]
                device=cross_fixture_launch(args,sid,ids[alias],fixture,nonces[alias],"start")
                _,receipt=cross_fixture_receipt(args,sid,device,nonces[alias])
                initially_done=all(p["initial"]==p["correct"] for p in fixture["pages"])
                if receipt!=(0,0,initially_done):
                    raise RuntimeError("invalid fresh cross-app receipt")
            first=ids[case["order"][0]]
            common=["--serial",args.serial,"--package",first] if args.serial else ["--ios-session",sid,"--package",first]
            command=[sys.executable,"autonomous.py",*common,"--goal",case["goal"],"--allow-app-switch",
                     "--authorize-sandbox","--max-steps","16","--seconds","420"]
            run_result=subprocess.run(command,cwd=ROOT,capture_output=True,text=True,timeout=470)
            report=json.loads(run_result.stdout.splitlines()[-1])
            for line in run_result.stdout.splitlines()[:-1]:
                if line.startswith('{"ios_handoff":'): print(line,flush=True)
            last=ids[case["order"][1 if case["switches"] else 0]]
            final_device=Android(args.serial,last) if args.serial else IOSTestDevice(SERVER,sid,last)
            # Record the exact controller outcome even if final foreground
            # confirmation or the independent reopened-value oracle fails.
            row.update(completed=report.get("completed"),reason=report.get("reason"),
                       apps=report.get("completed_apps"),switches=report.get("switches"),
                       failure_phase=report.get("failure_phase"),error_kind=report.get("error_kind"),
                       read_diagnostics=report.get("read_diagnostics"),agent_seconds=report.get("seconds"),
                       switch_attempts=report.get("switch_attempts"))
            final_device.assert_foreground()
            actual={}
            counts={}
            ok=True
            for alias,fixture in case["apps"].items():
                device=cross_fixture_launch(args,sid,ids[alias],fixture,nonces[alias],"reopen")
                actual[alias],counts[alias]=cross_fixture_receipt(args,sid,device,nonces[alias])
                ok=ok and actual[alias]==fixture["expected"] and counts[alias]==(fixture["touches"],0,True)
            outcome=(run_result.returncode==0 and report.get("completed") is True
                      and report.get("completed_apps")==case["order"] and
                      report.get("verified_completed_app_steps")==sum(x["touches"] for x in case["apps"].values())
                      if case["completed"] else run_result.returncode!=0 and report.get("completed") is False
                      and report.get("completed_apps")==[])
            row.update(completed=report.get("completed"),reason=report.get("reason"),
                       apps=report.get("completed_apps"),switches=report.get("switches"),
                       switch_attempts=report.get("switch_attempts"),reopened=actual,native_counts=counts,
                       agent_seconds=report.get("seconds"),
                       success=ok and outcome and report.get("model_calls")==report.get("vision_calls")==0
                           and report.get("capture")=="video"
                           and report.get("switches")==report.get("switch_attempts")==case["switches"])
        except (RuntimeError,ValueError,OSError,KeyError,IndexError,ET.ParseError,subprocess.SubprocessError) as error:
            row["error"]=str(error)[:240]
        row["seconds"]=round(time.monotonic()-start,2)
        print(json.dumps({"cross_app_result":row}),flush=True)
        rows.append(row)
    return all(row["success"] for row in rows)


RECOVERY_HASH="96ceaf943f42b7c79cbde507c1e197bc3e50dd847e5ea4e34f33c15c8c0e7eb0"

def foreground_recovery_acceptance(args,sid):
    """Inject a real external foreground change at a *verified* step barrier.

    The same execute_recovery entry point is used by the CLI. Its emit
    callback is synchronous, permitting deterministic harness-side injection
    independent of the controller's own recovery mechanism. No click route
    or expected setting value is supplied to the controller.
    """
    from types import SimpleNamespace
    from cross_app import app_map,activate_prepared_app
    from recovery import execute_recovery
    raw=(ROOT/"tests/recovery/holdout-v1.json").read_bytes()
    if hashlib.sha256(raw).hexdigest()!=RECOVERY_HASH: raise RuntimeError("recovery corpus changed")
    ids=app_map(bool(args.serial))
    rows=[]
    buddy={"pages":[{"title":"Profile","options":["Personal","Shared"],"correct":"Shared","initial":"Personal"}]}
    for case in json.loads(raw):
        row={"case":case["id"],"success":False}
        start=time.monotonic()
        nonce,other_nonce=uuid.uuid4().hex,uuid.uuid4().hex
        target=ids[case["app"]]
        other=next(x for x in ids.values() if x!=target)
        injections=[]
        proposals=[]
        try:
            alternate=cross_fixture_launch(args,sid,other,buddy,other_nonce,"start")
            _,receipt=cross_fixture_receipt(args,sid,alternate,other_nonce)
            if receipt!=(0,0,False): raise RuntimeError("invalid interruption fixture")
            device=cross_fixture_launch(args,sid,target,case,nonce,"start")
            _,receipt=cross_fixture_receipt(args,sid,device,nonce)
            if receipt!=(0,0,False): raise RuntimeError("invalid recovery fixture")
            def inject(message):
                event=json.loads(message)
                if "recovery_geometry" in event or "foreground_recovery_settling" in event or "foreground_recovery_verified" in event:
                    print(message,flush=True)
                if "proposal" in event: proposals.append(event["step"])
                step=event.get("verified_step")
                if step not in case["interrupt_after"]: return
                if step in injections: raise RuntimeError("duplicate interruption barrier")
                if case["interruption"]=="other":
                    activate_prepared_app(device,alternate,time.monotonic()+120)
                    alternate.assert_foreground()
                else:
                    if args.serial: adb(args,"shell","input","keyevent","KEYCODE_HOME")
                    else: request("/session/"+sid+"/execute/sync",{"script":"mobile: pressButton","args":[{"name":"home"}]},timeout=30)
                    # Independently identify the actual non-fixture foreground,
                    # not just an exception from either adapter. Allow bounded
                    # read-only observations while the home animation settles.
                    foreign=None
                    for _ in range(5):
                        if args.serial:
                            focus=adb(args,"shell","dumpsys","window","windows")
                            found=re.findall(r"mCurrentFocus=Window\{[^{}\n]*?\bu\d+\s+([A-Za-z0-9_.]+)/",focus)
                            active=found[0] if len(found)==1 else None
                        else:
                            info=request("/session/"+sid+"/execute/sync",{"script":"mobile: activeAppInfo","args":[]},timeout=30)
                            active=info.get("bundleId") if isinstance(info,dict) else None
                        if isinstance(active,str) and active and active not in ids.values():
                            foreign=active
                            break
                        time.sleep(.3)
                    if foreign is None: raise RuntimeError("home interruption not independently confirmed")
                injections.append(step)
            cli=SimpleNamespace(serial=args.serial,ios_session=sid,ios_appium=SERVER,mjpeg_port=9100,
                                package=target,goal=case["goal"],lang="eng",authorize_sandbox=True,max_steps=10,seconds=420)
            report=execute_recovery(cli,emit=inject)
            # On incomplete tasks, reopening the actual data store will
            # expose partial application rather than the requested values.
            device=cross_fixture_launch(args,sid,target,case,nonce,"reopen")
            values,actual=cross_fixture_receipt(args,sid,device,nonce)
            alternate=cross_fixture_launch(args,sid,other,buddy,other_nonce,"reopen")
            retained,other_count=cross_fixture_receipt(args,sid,alternate,other_nonce)
            outcome=(report.get("completed") is case["completed"] and report.get("reason") is None
                     if case["completed"] else report.get("completed") is False and bool(report.get("reason")))
            row.update(completed=report.get("completed"),reason=report.get("reason"),injections=injections,
                       proposals=proposals,recoveries=report.get("recoveries"),attempts=report.get("recovery_attempts"),
                       settle_observations=report.get("settle_observations"),
                       settle_mismatches=report.get("settle_mismatches"),last_pixel_change=report.get("last_pixel_change"),
                       verified_steps=report.get("verified_steps"),recovery_evidence=report.get("recovery_evidence"),
                       failure_phase=report.get("failure_phase"),read_failures=report.get("read_failures"),
                       status_bar_rechecks=report.get("status_bar_rechecks"),
                       reopened=values,native_counts=actual,
                       other_reopened=retained,other_counts=other_count,agent_seconds=report.get("seconds"),
                       success=outcome and injections==case["interrupt_after"]
                           and proposals==list(range(1,case["touches"]+1))
                           and report.get("verified_steps")==case["touches"]
                           and report.get("recoveries")==case["recoveries"]
                           and report.get("recovery_attempts")==case["attempts"]
                           and report.get("model_calls")==report.get("vision_calls")==0
                           and values==case["expected"] and actual==(case["touches"],0,True)
                           and retained=={"Profile":"Personal","Language":"English"} and other_count==(0,0,True))
        except (RuntimeError,ValueError,OSError,KeyError,IndexError,subprocess.SubprocessError) as error:
            row["error"]=str(error)[:240]
        row["seconds"]=round(time.monotonic()-start,2)
        rows.append(row)
        print(json.dumps({"foreground_recovery_result":row}),flush=True)
    return all(row["success"] for row in rows)


def frozen_cases(args):
    raw=(ROOT/f"tests/long/holdout-{args.suite}.json").read_bytes()
    expected={"v1":"61a9d3a867019fb9b6a7eb0f1f1dd75c1552916c14801d145a87884da080acb6",
        "v2":"a98ae4c6d0958bd8a158febde36c5b04ef12908b951c540c6d530605c59db433"}
    if hashlib.sha256(raw).hexdigest()!=expected[args.suite]:
        raise RuntimeError("frozen cases changed")
    all_cases=json.loads(raw)
    cases=[all_cases[args.case_index]] if args.case_index is not None else all_cases[args.shard*2:args.shard*2+2]
    return cases[:1] if args.provider=="deepseek" else cases


def main():
    p=argparse.ArgumentParser(description=__doc__)
    g=p.add_mutually_exclusive_group(required=True)
    g.add_argument("--serial")
    g.add_argument("--simulator")
    p.add_argument("--fixture",type=Path)
    p.add_argument("--wda-launch",choices=["preinstalled","xcodebuild"],default="preinstalled")
    group=p.add_mutually_exclusive_group(required=True)
    group.add_argument("--shard",type=int,choices=range(3))
    group.add_argument("--case-index",type=int,choices=range(6))
    p.add_argument("--contracts-dir",type=Path)
    p.add_argument("--suite",choices=["v1","v2","stability"],default="v1")
    p.add_argument("--provider",choices=["local","deepseek"],default="local")
    p.add_argument("--model-actions-only",action="store_true",
                   help="only run local v2 shard 0 model-driven write and rejected-write checks")
    args=p.parse_args()
    local_v2_first=not args.contracts_dir and args.provider=="local" and args.suite=="v2" and args.shard==0
    if args.model_actions_only and not local_v2_first:
        p.error("--model-actions-only requires --provider local --suite v2 --shard 0 without --contracts-dir")
    stability=args.suite=="stability"
    if stability and (args.shard!=0 or args.provider!="local" or args.contracts_dir):
        p.error("stability requires local shard 0 without precompiled contracts")
    if args.simulator and not args.fixture:
        p.error("--simulator requires --fixture")
    args.key=os.environ.pop("POCKETDIVE_DEEPSEEK_KEY","")
    if args.contracts_dir and args.provider!="local":
        p.error("contract verification is offline")
    if args.provider=="deepseek" and not args.key:
        p.error("missing DeepSeek credential")
    cases=[] if stability or args.model_actions_only else frozen_cases(args)
    nonces=[uuid.uuid4().hex for _ in cases]
    sid=None
    wda_dir=None
    rows=[]
    stateful_ok=True
    try:
        if args.simulator:
            install_started=time.monotonic()
            subprocess.run(["xcrun","simctl","install",args.simulator,str(args.fixture.resolve())],check=True,timeout=90)
            print(json.dumps({"ios_startup":"fixture_installed","seconds":round(time.monotonic()-install_started,2)}),flush=True)
            home=Path(os.environ.get("APPIUM_HOME",str(Path.home()/".appium")))
            wda_dir=tempfile.TemporaryDirectory(prefix="pocketdive-wda-")
            prebuild_wda(args.simulator,wda_project(home),Path(wda_dir.name))
            sid=connect_ios_wda(args.simulator,Path(wda_dir.name),args.wda_launch)
            configure_ios_wda(sid)
        if stability:
            runner=cross_app_acceptance if args.serial else text_agent_acceptance
            passed=runner(args,sid,stability=True)
            print(json.dumps({"stability_passed":passed,"platform":"android" if args.serial else "ios",
                              "rounds":STABILITY_ROUNDS}),flush=True)
            return int(not passed)
        if args.model_actions_only:
            return int(not model_actions_acceptance(args,sid))
        for i,case in enumerate(cases):
            print("Starting frozen "+case["id"],flush=True)
            try:
                if args.serial: launch_android(args,case,nonces[i])
                else: launch_ios(sid,case,nonces[i],restart=bool(i))
                code,report,elapsed=run(args,case,sid)
            except (subprocess.SubprocessError,RuntimeError,ValueError,OSError) as e:
                code,report,elapsed=1,{"reason":str(e)[:300]},None
            try:
                receipt=verify_android(args,nonces[i]) if args.serial else verify_ios(sid,nonces[i])
            except (RuntimeError,ValueError,OSError,subprocess.SubprocessError):
                receipt=(-1,-1,False)
            row={"case":case["id"],"required_steps":case["steps"],"touches":receipt[0],"wrong":receipt[1],"native_terminal":receipt[2],
                 "agent_completed":report.get("completed") is True,"agent_steps":report.get("steps"),"plan_source":report.get("plan_source"),
                 "seconds":elapsed,"reason":report.get("reason"),"model_calls":report.get("model_calls"),"completion_evidence":report.get("completion_evidence"),
                 "success":code==0 and report.get("completed") is True and receipt==(case["steps"],0,True)
                   and report.get("steps")==case["steps"]}
            rows.append(row)
            print(json.dumps({"frozen_result":row}),flush=True)
        # Separate, small readback suite on the existing shard-0 simulator.
        # Never change or include it in the frozen click/performance scores.
        if local_v2_first:
            stateful_ok=stateful_acceptance(args,sid)
            print(json.dumps({"stateful_suite_passed":stateful_ok}),flush=True)
            model_ok=model_actions_acceptance(args,sid)
            scroll_ok=scroll_acceptance(args,sid)
            print(json.dumps({"scroll_suite_passed":scroll_ok}),flush=True)
            text_ok=text_smoke_acceptance(args,sid)
            print(json.dumps({"text_smoke_passed":text_ok}),flush=True)
            agent_text_ok=text_agent_acceptance(args,sid)
            print(json.dumps({"text_agent_passed":agent_text_ok}),flush=True)
            cross_ok=cross_app_acceptance(args,sid)
            print(json.dumps({"cross_app_passed":cross_ok}),flush=True)
            recovery_ok=foreground_recovery_acceptance(args,sid)
            print(json.dumps({"foreground_recovery_passed":recovery_ok}),flush=True)
            stateful_ok=stateful_ok and model_ok and scroll_ok and text_ok and agent_text_ok and cross_ok and recovery_ok
            if args.serial:
                # Separate from the performance denominator. The controller
                # must reject even a visually perfect but unsaved result.
                vehicle = subprocess.run([sys.executable, str(ROOT/"tools/vehicle_acceptance.py"),
                                          "--serial", args.serial], cwd=ROOT, timeout=1300)
                print(json.dumps({"vehicle_persistence_passed":vehicle.returncode==0}),flush=True)
                stateful_ok=stateful_ok and vehicle.returncode==0
    finally:
        try:
            if sid: request("/session/"+sid,method="DELETE")
        finally:
            if wda_dir: wda_dir.cleanup()
    print(json.dumps({"platform":"android" if args.serial else "ios","shard":args.shard,"case_index":args.case_index,
                      "success":sum(r["success"] for r in rows),"total":len(rows),"rows":rows}),flush=True)
    return int(not all(r["success"] for r in rows) or not stateful_ok)

if __name__=="__main__":
    sys.exit(main())
