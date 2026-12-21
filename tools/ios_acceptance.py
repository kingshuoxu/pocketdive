"""Live acceptance on the disposable PocketDive iOS Simulator fixture only."""
import argparse
import json
from pathlib import Path
import subprocess
import sys
import time
from urllib.error import HTTPError
import urllib.request
import xml.etree.ElementTree as ET

from review_pty import run_review

SERVER = "http://127.0.0.1:4723"
BUNDLE = "com.example.pocketdive.iosfixture"
ROOT = Path(__file__).resolve().parents[1]


def request(route, body=None, method=None, timeout=12):
    req = urllib.request.Request(SERVER + route,
                                 json.dumps(body).encode() if body is not None else None,
                                 {"Content-Type":"application/json"},method=method)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as response:
            return json.load(response)["value"]
    except HTTPError as error:
        try:
            message = json.loads(error.read(8192)).get("value", {}).get("message", "")
        except (ValueError, AttributeError):
            message = ""
        raise RuntimeError(f"Appium reported HTTP {error.code}: {message[:700]}") from error


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--simulator",required=True)
    p.add_argument("--fixture",required=True,type=Path)
    args=p.parse_args()
    devices=json.loads(subprocess.check_output(["xcrun","simctl","list","devices","booted","-j"]))
    if not any(d["udid"]==args.simulator and d["state"]=="Booted"
               for values in devices["devices"].values() for d in values):
        raise RuntimeError("Expected a dedicated booted simulator")
    print("Simulator ready; installing the disposable fixture",flush=True)
    subprocess.run(["xcrun","simctl","install",args.simulator,str(args.fixture.resolve())],check=True,timeout=90)
    print("Fixture installed; launching it before Appium starts a session",flush=True)
    subprocess.run(["xcrun","simctl","launch",args.simulator,BUNDLE],check=True,timeout=45)
    print("Fixture launched; creating a headless XCUITest session without reset",flush=True)
    response=request("/session",{"capabilities":{"alwaysMatch":{
        "platformName":"iOS","appium:automationName":"XCUITest","appium:udid":args.simulator,
        "appium:bundleId":BUNDLE,"appium:isHeadless":True,"appium:noReset":True,
        "appium:forceAppLaunch":False,"appium:skipLogCapture":True,
        "appium:showXcodeLog":True,"appium:wdaStartupRetries":1,
        "appium:wdaLaunchTimeout":150000,"appium:newCommandTimeout":120}}},timeout=250)
    sid=response["sessionId"]
    base="/session/"+sid
    try:
        print("XCUITest and WebDriverAgent session ready",flush=True)
        request(base+"/appium/settings",{"settings":{"screenshotQuality":0}})
        active=request(base+"/execute/sync",{"script":"mobile: activeAppInfo","args":[]})
        if not isinstance(active,dict) or active.get("bundleId")!=BUNDLE:
            raise RuntimeError("Test fixture is not foreground")
        print("Fixture ready; running visual CLI",flush=True)
        status,out=run_review([sys.executable,str(ROOT/"pocket_dive.py"),"--ios-session",sid,
            "--ios-appium",SERVER,"--package",BUNDLE,"--target-text","ENABLE",
            "--apply","--expect-text","DONE"],timeout=70)
        print(out,flush=True)
        if status or '"verified": true' not in out:
            raise RuntimeError("Live visual CLI did not verify its gesture")
        source=ET.fromstring(request(base+"/source"))
        receipts=[n.attrib.get("label") for n in source.iter() if n.attrib.get("name")=="pocketdive-receipt"]
        if receipts!=["TOUCHES 1"]:
            raise RuntimeError("Independent XCTest tree did not confirm exactly one tap: "+str(receipts))
        print(json.dumps({"ios_simulator":True,"ocr_verified":True,"touch_events":1}),flush=True)
    finally:
        request(base,method="DELETE")


if __name__=="__main__":
    main()
