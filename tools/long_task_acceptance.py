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

def launch_ios(sid,case,nonce,restart=False):
    # Launch through the already-started XCUITest session rather than a
    # separate simctl process (which can block before WDA is connected).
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
    if args.simulator:
        subprocess.run(["xcrun","simctl","install",args.simulator,str(args.fixture.resolve())],check=True,timeout=90)
        print("Installed fixture; creating XCUITest session before app launch",flush=True)
        response=request("/session",{"capabilities":{"alwaysMatch":{
            "platformName":"iOS","appium:automationName":"XCUITest","appium:udid":args.simulator,
            "appium:bundleId":BUNDLE,"appium:isHeadless":True,"appium:noReset":True,
            "appium:autoLaunch":False,"appium:forceAppLaunch":False,"appium:skipLogCapture":True,
            "appium:mjpegServerPort":9100,"appium:wdaStartupRetries":1,"appium:wdaLaunchTimeout":150000,
            "appium:newCommandTimeout":900}}},timeout=280)
        sid=response["sessionId"]
        request("/session/"+sid+"/appium/settings",{"settings":{"screenshotQuality":0,
                 "mjpegServerFramerate":8,"mjpegServerScreenshotQuality":85}})
    rows=[]
    try:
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
        if sid: request("/session/"+sid,method="DELETE")
    print(json.dumps({"platform":"android" if args.serial else "ios","shard":args.shard,"case_index":args.case_index,
                      "success":sum(r["success"] for r in rows),"total":len(rows),"rows":rows}),flush=True)
    return int(not all(r["success"] for r in rows))

if __name__=="__main__":
    sys.exit(main())
