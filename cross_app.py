"""Local, opt-in two-app goals on disposable simulator fixtures only.

No route, coordinates, app identifier or operation is inferred from a model.
Both complete explicit setting contracts are validated before any input.
"""
from dataclasses import dataclass
import re
import subprocess
import time
import uuid
import xml.etree.ElementTree as ET
from types import SimpleNamespace

# Import lazily in autonomous.main so the existing single-app path is unchanged.
from autonomous import (ANDROID_FIXTURE, IOS_FIXTURE, Android, IOSTestDevice,
                        AndroidVideo, MjpegLatest, ContractPlanner, SafeStop,
                        compile_operator_goal, require_test_device, run_goal)

ANDROID_SECONDARY=ANDROID_FIXTURE+".secondary"
IOS_SECONDARY=IOS_FIXTURE+".secondary"


def app_map(android):
    return {"atlas":ANDROID_FIXTURE if android else IOS_FIXTURE,
            "beacon":ANDROID_SECONDARY if android else IOS_SECONDARY}


@dataclass(frozen=True)
class Phase:
    alias: str
    goal: str


def compile_cross_goal(goal):
    if not isinstance(goal,str) or len(goal)>2500:
        raise SafeStop("invalid cross-app goal")
    match=re.fullmatch(r"In ([A-Za-z]+):\s*(.+?)\s*;\s*then in ([A-Za-z]+):\s*(.+)",goal.strip(),re.I)
    if not match:
        raise SafeStop("explicit two-app goal required")
    a,first,b,second=match.groups()
    a,b=a.lower(),b.lower()
    if a==b or a not in app_map(True) or b not in app_map(True):
        raise SafeStop("cross-app goal contains unknown or repeated app")
    out=[]
    for alias,clause in ((a,first),(b,second)):
        criteria,terminal=compile_operator_goal(clause)
        if not criteria or not terminal:
            raise SafeStop("each app requires complete explicit assignments and terminal")
        out.append(Phase(alias,clause))
    return tuple(out)


class ExplicitPlanner(ContractPlanner):
    """No external contract file or model; the complete goal is the contract."""
    def __init__(self):
        self.criteria={}
        self.completed=set()
        self.calls=self.vision_calls=0
        self.usage={}

    def prepare(self,goal):
        self.criteria,_=compile_operator_goal(goal)
        self.completed.clear()


def activate_prepared_app(current,target,deadline):
    """One explicit switch to a previously started allowlisted fixture.

    Unknown command outcome never causes a repeated activation or follow-up
    gesture. A different foreground or stopped target fails closed.
    """
    android=isinstance(current,Android)
    if type(current) is not type(target):
        raise SafeStop("cross-app platform mismatch")
    current_id=current.package if android else current.bundle
    target_id=target.package if android else target.bundle
    allowed=set(app_map(android).values())
    if {current_id,target_id}!=allowed:
        raise SafeStop("cross-app activation is restricted to the two fixtures")
    current.assert_foreground()
    if android:
        if current.prefix!=target.prefix:
            raise SafeStop("cross-app device mismatch")
        pids=target.shell("pidof",target_id).strip().split()
        if len(pids)!=1 or not pids[0].isdigit():
            raise SafeStop("target app is not already running")
    else:
        if current.base!=target.base:
            raise SafeStop("cross-app session mismatch")
        state=target.request("/execute/sync",{"script":"mobile: queryAppState","args":[{"bundleId":target_id}]},timeout=30)
        if type(state) is not int or state not in (2,3):
            raise SafeStop("target app is not backgrounded")
    current.assert_foreground()
    if time.monotonic()>=deadline:
        raise SafeStop("cross-app deadline before activation")
    if android:
        output=target.shell("am","start","-W","-n",target_id+"/com.example.pocketdive.LongTaskActivity",
                            "-f","0x10020000",timeout=30)
        if "Error:" in output or "Status: ok" not in output:
            raise SafeStop("Android activation not confirmed")
    else:
        target.request("/execute/sync",{"script":"mobile: activateApp","args":[{"bundleId":target_id}]},timeout=90)
        if target.request("/execute/sync",{"script":"mobile: queryAppState","args":[{"bundleId":target_id}]},timeout=30)!=4:
            raise SafeStop("iOS activation not confirmed")
    target.assert_foreground()
    if time.monotonic()>=deadline:
        raise SafeStop("cross-app deadline after activation")


def native_receipt(device):
    """Read only the current disposable app's native identity and counters."""
    device.assert_foreground()
    if isinstance(device,Android):
        path="/sdcard/pocket-cross-"+uuid.uuid4().hex+".xml"
        device.shell("uiautomator","dump",path,timeout=45)
        try: xml=device.shell("cat",path,timeout=10)
        finally: device.shell("rm",path,timeout=10)
        rows=[re.fullmatch(r"RECEIPT ([a-f0-9]{32}) TOUCHES (\d+) WRONG (\d+)",
                           n.attrib.get("content-desc","")) for n in ET.fromstring(xml).iter()
              if n.attrib.get("package")==device.package]
        receipts=[(r[1],int(r[2]),int(r[3])) for r in rows if r]
    else:
        tree=ET.fromstring(device.request("/source",timeout=30,cap=8_000_000))
        receipts=[]
        for n in tree.iter():
            nonce=re.fullmatch(r"task-receipt-([a-f0-9]{32})",n.attrib.get("name",""))
            row=re.fullmatch(r"TOUCHES (\d+) WRONG (\d+)",n.attrib.get("label",""))
            if nonce and row: receipts.append((nonce[1],int(row[1]),int(row[2])))
    device.assert_foreground()
    if len(receipts)!=1:
        raise SafeStop("current app receipt is missing or ambiguous")
    return receipts[0]


def execute_cross(args,emit=print):
    """A fresh source and planner for each app; no pending gesture across switch."""
    started=time.monotonic()
    deadline=started+args.seconds
    phases=()
    completed=[]
    seen_nonces=set()
    steps=switch_attempts=switches=0
    reason=None
    try:
        phases=compile_cross_goal(args.goal)
        ids=app_map(bool(args.serial))
        if not args.authorize_sandbox:
            raise SafeStop("cross-app authorization required")
        if args.package!=ids[phases[0].alias]:
            raise SafeStop("initial package does not match first app")
        devs=[]
        for phase in phases:
            package=ids[phase.alias]
            d=Android(args.serial,package) if args.serial else IOSTestDevice(args.ios_appium,args.ios_session,package)
            require_test_device(d,SimpleNamespace(serial=args.serial,package=package),cross_app=True)
            devs.append(d)
        devs[0].assert_foreground()
        for index,(phase,device) in enumerate(zip(phases,devs)):
            if time.monotonic()>=deadline:
                raise SafeStop("cross-app deadline")
            if index:
                switch_attempts+=1
                activate_prepared_app(devs[index-1],device,deadline)
                switches+=1
                emit('{"cross_app_switch_verified":true}')
            device.assert_foreground()
            nonce,touches,wrong=native_receipt(device)
            if nonce in seen_nonces or touches!=0 or wrong!=0:
                raise SafeStop("app receipt is stale, duplicated or already modified")
            seen_nonces.add(nonce)
            source=AndroidVideo(device) if args.serial else MjpegLatest(args.mjpeg_port,measure=device.timed)
            try:
                result=run_goal(device,source,ExplicitPlanner(),phase.goal,args.lang,
                                args.max_steps-steps,max(0,deadline-time.monotonic()),
                                emit=emit,authorize=True,require_final_values=True)
                device.assert_foreground()
            finally:
                source.close()
            if not result.get("completed") or result.get("completion_evidence")!="final-state-readback":
                raise SafeStop("app phase not independently completed")
            if native_receipt(device)!=(nonce,touches+result["steps"],0):
                raise SafeStop("app identity or native action counters changed")
            if time.monotonic()>=deadline:
                raise SafeStop("cross-app deadline during phase readback")
            steps+=result["steps"]
            completed.append(phase.alias)
    except (RuntimeError,OSError,ValueError,KeyError,TypeError,IndexError,subprocess.SubprocessError) as error:
        # No raw screenshots or exception details. Preserve the number of
        # completed phases and attempted switches to distinguish an unknown
        # activation from a verified switch, without claiming failed steps.
        reason=str(error) if type(error) is SafeStop else "cross-app-observation-or-activation-unverified"
    return {"completed":reason is None and len(completed)==2,"reason":reason,
            "completed_apps":completed,"verified_completed_app_steps":steps,
            "switch_attempts":switch_attempts,"switches":switches,
            "model_calls":0,"vision_calls":0,"capture":"video",
            "seconds":round(time.monotonic()-started,2)}
