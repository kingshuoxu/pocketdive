"""Run frozen goals through the actual CLI with a separately checked fixture."""
import argparse
import base64
import hashlib
import json
import os
from pathlib import Path
import re
import uuid
import subprocess
import tempfile
import sys
import time
import xml.etree.ElementTree as ET

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from tools.ios_acceptance import request, BUNDLE, SERVER

def run(args, case, sid=None):
    if args.serial:
        common=["--serial",args.serial,"--package","com.example.pocketdive"]
    else:
        common=["--ios-session",sid,"--package",BUNDLE]
    if args.contracts_dir:
        contract=args.contracts_dir.resolve()/(case["id"]+".json")
        planner=["--goal-contract",str(contract)]
    else:
        planner=["--planner-model","deepseek-flash" if args.provider=="deepseek" else "local-qwen",
                 "--provider",args.provider,"--max-model-calls","35"]
    command=[sys.executable,"autonomous.py",*common,*planner,
        "--goal",case["goal"],"--max-steps","30","--seconds","780","--authorize-sandbox"]
    started=time.monotonic()
    environment=dict(os.environ)
    if args.provider=="deepseek": environment["POCKETDIVE_DEEPSEEK_KEY"]=args.key
    result=subprocess.run(command,cwd=ROOT,capture_output=True,text=True,timeout=820,env=environment)
    print(result.stdout,flush=True)
    if result.stderr: print(result.stderr[-4000:],flush=True)
    try:
        final=json.loads(result.stdout.splitlines()[-1])
    except (ValueError,IndexError):
        final={}
    return result.returncode,final,round(time.monotonic()-started,2)

def adb(args,*cmd,timeout=35):
    return subprocess.check_output(["adb","-s",args.serial,*cmd],timeout=timeout,text=True)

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
    target="/sdcard/pocket-task-"+nonce+".xml"
    adb(args,"shell","uiautomator","dump",target,timeout=45)
    xml=adb(args,"shell","cat",target,timeout=10)
    adb(args,"shell","rm",target,timeout=10)
    return parse_android_receipt(xml,nonce)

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
    # Appium can then execute test-without-building using these products.
    started=time.monotonic()
    print(json.dumps({"ios_startup":"wda_build_started","simulator":simulator}),flush=True)
    subprocess.run(["xcodebuild","build-for-testing","-project",str(project),
                    "-derivedDataPath",str(derived),"-scheme","WebDriverAgentRunner",
                    "-destination","platform=iOS Simulator,id="+simulator,
                    "-parallel-testing-enabled","NO","CODE_SIGNING_ALLOWED=NO"],
                   check=True,timeout=480)
    products=Path(derived)/"Build"/"Products"
    xctestruns=list(products.glob("*.xctestrun"))
    runner=products/"Debug-iphonesimulator"/"WebDriverAgentRunner-Runner.app"
    if not xctestruns or not runner.is_dir():
        raise RuntimeError("WDA build returned but test-run metadata or runner app is missing")
    print(json.dumps({"ios_startup":"wda_build_ready","seconds":round(time.monotonic()-started,2),
                      "test_run_files":len(xctestruns)}),flush=True)


def connect_ios_wda(simulator,derived):
    started=time.monotonic()
    print(json.dumps({"ios_startup":"wda_launch_started"}),flush=True)
    response=request("/session",{"capabilities":{"alwaysMatch":{
        "platformName":"iOS","appium:automationName":"XCUITest","appium:udid":simulator,
        "appium:bundleId":BUNDLE,"appium:isHeadless":True,"appium:noReset":True,
        "appium:autoLaunch":False,"appium:forceAppLaunch":False,"appium:skipLogCapture":True,
        "appium:derivedDataPath":str(derived),"appium:usePrebuiltWDA":True,"appium:showXcodeLog":True,
        "appium:mjpegServerPort":9100,"appium:wdaStartupRetries":1,"appium:wdaLaunchTimeout":360000,
        "appium:newCommandTimeout":900}}},timeout=430)
    sid=response["sessionId"]
    print(json.dumps({"ios_startup":"wda_ready","seconds":round(time.monotonic()-started,2)}),flush=True)
    return sid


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
    # Launch through the already-started XCUITest session rather than a
    # separate simctl process (which can block before WDA is connected).
    started=time.monotonic()
    print(json.dumps({"ios_startup":"fixture_launch_started"}),flush=True)
    route="/session/"+sid+"/execute/sync"
    if restart:
        request(route,{"script":"mobile: terminateApp","args":[{"bundleId":BUNDLE}]},timeout=60)
    request(route,{"script":"mobile: launchApp","args":[{"bundleId":BUNDLE,
             "arguments":["--pages",payload(case),"--receipt",nonce]}]},timeout=180)
    active=request(route,{"script":"mobile: activeAppInfo","args":[]},timeout=30)
    if not isinstance(active,dict) or active.get("bundleId")!=BUNDLE:
        raise RuntimeError("fresh fixture not in foreground")
    # Fresh nonce/zero touches is a harness precondition, never planner input.
    if verify_ios(sid,nonce)!=(0,0,False):
        raise RuntimeError("fresh fixture receipt missing or already touched")
    print(json.dumps({"ios_startup":"fixture_ready","seconds":round(time.monotonic()-started,2)}),flush=True)


def verify_ios(sid,nonce):
    tree=ET.fromstring(request("/session/"+sid+"/source",timeout=30))
    labels=[n.attrib.get("label","") for n in tree.iter() if n.attrib.get("name")=="task-receipt-"+nonce]
    m=re.fullmatch(r"TOUCHES (\d+) WRONG (\d+)",labels[0]) if len(labels)==1 else None
    finished=any(n.attrib.get("name")=="task-heading" and n.attrib.get("label")=="SUMMARY" for n in tree.iter())
    return (*map(int,m.groups()),finished) if m else (-1,-1,False)


def main():
    p=argparse.ArgumentParser(description=__doc__)
    g=p.add_mutually_exclusive_group(required=True)
    g.add_argument("--serial")
    g.add_argument("--simulator")
    p.add_argument("--fixture",type=Path)
    group=p.add_mutually_exclusive_group(required=True)
    group.add_argument("--shard",type=int,choices=range(3))
    group.add_argument("--case-index",type=int,choices=range(6))
    p.add_argument("--contracts-dir",type=Path)
    p.add_argument("--suite",choices=["v1","v2"],default="v1")
    p.add_argument("--provider",choices=["local","deepseek"],default="local")
    args=p.parse_args()
    args.key=os.environ.pop("POCKETDIVE_DEEPSEEK_KEY","")
    if args.contracts_dir and args.provider!="local":
        p.error("contract verification is offline")
    if args.provider=="deepseek" and not args.key:
        p.error("missing DeepSeek credential")
    raw=(ROOT/f"tests/long/holdout-{args.suite}.json").read_bytes()
    expected={"v1":"61a9d3a867019fb9b6a7eb0f1f1dd75c1552916c14801d145a87884da080acb6",
        "v2":"a98ae4c6d0958bd8a158febde36c5b04ef12908b951c540c6d530605c59db433"}
    if hashlib.sha256(raw).hexdigest()!=expected[args.suite]:
        raise RuntimeError("frozen cases changed")
    all_cases=json.loads(raw)
    cases=[all_cases[args.case_index]] if args.case_index is not None else all_cases[args.shard*2:args.shard*2+2]
    if args.provider=="deepseek": cases=cases[:1]
    nonces=[uuid.uuid4().hex for _ in cases]
    sid=None
    wda_dir=None
    rows=[]
    try:
        if args.simulator:
            install_started=time.monotonic()
            subprocess.run(["xcrun","simctl","install",args.simulator,str(args.fixture.resolve())],check=True,timeout=90)
            print(json.dumps({"ios_startup":"fixture_installed","seconds":round(time.monotonic()-install_started,2)}),flush=True)
            home=Path(os.environ.get("APPIUM_HOME",str(Path.home()/".appium")))
            wda_dir=tempfile.TemporaryDirectory(prefix="pocketdive-wda-")
            prebuild_wda(args.simulator,wda_project(home),Path(wda_dir.name))
            sid=connect_ios_wda(args.simulator,Path(wda_dir.name))
            configure_ios_wda(sid)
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
                 "seconds":elapsed,"reason":report.get("reason"),"model_calls":report.get("model_calls"),
                 "success":code==0 and report.get("completed") is True and receipt==(case["steps"],0,True)
                   and report.get("steps")==case["steps"]}
            rows.append(row)
            print(json.dumps({"frozen_result":row}),flush=True)
    finally:
        try:
            if sid: request("/session/"+sid,method="DELETE")
        finally:
            if wda_dir: wda_dir.cleanup()
    print(json.dumps({"platform":"android" if args.serial else "ios","shard":args.shard,"case_index":args.case_index,
                      "success":sum(r["success"] for r in rows),"total":len(rows),"rows":rows}),flush=True)
    return int(not all(r["success"] for r in rows))

if __name__=="__main__":
    sys.exit(main())
