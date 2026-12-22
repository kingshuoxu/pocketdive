"""Run frozen goals through the actual CLI with a separately checked fixture."""
import argparse
import base64
import hashlib
import json
import os
from pathlib import Path
import re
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
    command=[sys.executable,"autonomous.py",*common,"--planner-model","deepseek-flash" if args.provider=="deepseek" else "local-qwen", "--provider",args.provider, "--max-model-calls","35",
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

def launch_android(args,case):
    adb(args,"shell","am","force-stop","com.example.pocketdive")
    adb(args,"logcat","-c")
    adb(args,"shell","am","start","-W","-n","com.example.pocketdive/.LongTaskActivity","--es","pages",payload(case))
    time.sleep(.7)

def verify_android(args):
    logs=adb(args,"logcat","-d","-s","PocketDiveTask:I")
    receipts=re.findall(r"RECEIPT touches=(\d+) wrong=(\d+)",logs)
    return tuple(map(int,receipts[-1])) if receipts else (0,0)

def launch_ios(args,case):
    subprocess.run(["xcrun","simctl","terminate",args.simulator,BUNDLE],timeout=25,capture_output=True)
    subprocess.run(["xcrun","simctl","launch",args.simulator,BUNDLE,"--pages",payload(case)],timeout=40,check=True)
    time.sleep(.8)

def verify_ios(sid):
    tree=ET.fromstring(request("/session/"+sid+"/source",timeout=20))
    labels=[n.attrib.get("label","") for n in tree.iter() if n.attrib.get("name")=="task-receipt"]
    m=re.fullmatch(r"TOUCHES (\d+) WRONG (\d+)",labels[0]) if len(labels)==1 else None
    return tuple(map(int,m.groups())) if m else (-1,-1)

def main():
    p=argparse.ArgumentParser(description=__doc__)
    g=p.add_mutually_exclusive_group(required=True)
    g.add_argument("--serial")
    g.add_argument("--simulator")
    p.add_argument("--fixture",type=Path)
    p.add_argument("--shard",type=int,choices=range(3),required=True)
    p.add_argument("--suite",choices=["v1","v2"],default="v1")
    p.add_argument("--provider",choices=["local","deepseek"],default="local")
    args=p.parse_args()
    args.key=os.environ.pop("POCKETDIVE_DEEPSEEK_KEY","")
    if args.provider=="deepseek" and not args.key:
        p.error("missing DeepSeek credential")
    raw=(ROOT/f"tests/long/holdout-{args.suite}.json").read_bytes()
    expected={"v1":"61a9d3a867019fb9b6a7eb0f1f1dd75c1552916c14801d145a87884da080acb6",
        "v2":"a98ae4c6d0958bd8a158febde36c5b04ef12908b951c540c6d530605c59db433"}
    if hashlib.sha256(raw).hexdigest()!=expected[args.suite]:
        raise RuntimeError("frozen cases changed")
    cases=json.loads(raw)[args.shard*2:args.shard*2+2]
    sid=None
    if args.simulator:
        subprocess.run(["xcrun","simctl","install",args.simulator,str(args.fixture.resolve())],check=True,timeout=90)
        launch_ios(args,cases[0])
        response=request("/session",{"capabilities":{"alwaysMatch":{
            "platformName":"iOS","appium:automationName":"XCUITest","appium:udid":args.simulator,
            "appium:bundleId":BUNDLE,"appium:isHeadless":True,"appium:noReset":True,
            "appium:forceAppLaunch":False,"appium:skipLogCapture":True,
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
                if args.serial: launch_android(args,case)
                elif i: launch_ios(args,case)
                code,report,elapsed=run(args,case,sid)
            except (subprocess.SubprocessError,RuntimeError,ValueError,OSError) as e:
                code,report,elapsed=1,{"reason":str(e)[:300]},None
            try:
                receipt=verify_android(args) if args.serial else verify_ios(sid)
            except (RuntimeError,ValueError,OSError,subprocess.SubprocessError):
                receipt=(-1,-1)
            row={"case":case["id"],"required_steps":case["steps"],"touches":receipt[0],"wrong":receipt[1],
                 "agent_completed":report.get("completed") is True,"agent_steps":report.get("steps"),
                 "seconds":elapsed,"reason":report.get("reason"),"model_calls":report.get("model_calls"),
                 "success":code==0 and report.get("completed") is True and receipt==(case["steps"],0)
                   and report.get("steps")==case["steps"]}
            rows.append(row)
            print(json.dumps({"frozen_result":row}),flush=True)
    finally:
        if sid: request("/session/"+sid,method="DELETE")
    print(json.dumps({"platform":"android" if args.serial else "ios","shard":args.shard,
                      "success":sum(r["success"] for r in rows),"total":len(rows),"rows":rows}),flush=True)
    return int(not all(r["success"] for r in rows))

if __name__=="__main__":
    sys.exit(main())
