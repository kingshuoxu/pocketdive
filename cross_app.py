"""Local, opt-in two-app goals on disposable simulator fixtures only.

No route, coordinates, app identifier or operation is inferred from a model.
Both complete explicit setting contracts are validated before any input.
"""
from dataclasses import dataclass
import re
import hashlib
import json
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


def ios_handoff_observation(current,target,phase,deadline):
    """Read-only lifecycle trace for the two authorized simulator apps.

    Unknown, terminated and malformed state never grant a switch. A stale
    foreground enum can only be waited on while the expected incumbent is
    independently confirmed. Do not log non-fixture bundle identifiers.
    """
    def rpc(script,args):
        remaining=deadline-time.monotonic()
        if remaining<=0: raise SafeStop("cross-app deadline during lifecycle observation")
        return target.request("/execute/sync",{"script":"mobile: "+script,"args":args},
                              timeout=min(30,remaining))
    state=rpc("queryAppState",[{"bundleId":target.bundle}])
    info=rpc("activeAppInfo",[])
    active=info.get("bundleId") if isinstance(info,dict) else None
    pid=info.get("pid") if isinstance(info,dict) else None
    active_role="current" if active==current.bundle else "target" if active==target.bundle else "other-or-unknown"
    print(json.dumps({"ios_handoff":{"phase":phase,"target_state":state if type(state) is int else None,
                                    "state_type":type(state).__name__,"active":active_role,
                                    "pid":pid if type(pid) is int else None}}),flush=True)
    if type(state) is not int or state not in (2,3,4) or active_role=="other-or-unknown":
        raise SafeStop("iOS handoff lifecycle unknown or stopped")
    return state,active_role


def wait_ios_handoff(current,target,phase,deadline):
    end=min(deadline,time.monotonic()+30)
    for _ in range(4):
        state,active=ios_handoff_observation(current,target,phase,end)
        if phase=="before":
            if active!="current":
                raise SafeStop("iOS incumbent foreground changed before activation")
            if state in (2,3):
                return
        elif active=="target" and state==4:
            return
        # Only repeat read-only observations of the two known apps. A
        # successful activation is never replayed and a stopped/unknown app
        # never becomes eligible merely because the deadline has not passed.
        if time.monotonic()>=end: break
        time.sleep(.35)
    raise SafeStop("iOS handoff lifecycle did not settle; no new gesture")


def _confirm_foreground(device,deadline,diagnostics=None):
    """A timed-out read can be repeated once. A mismatch is final."""
    try:
        device.assert_foreground()
    except subprocess.TimeoutExpired as error:
        if (not isinstance(device,Android) or error.cmd!=device.prefix+["shell","dumpsys","window","windows"]
                or deadline is None or time.monotonic()+8>=deadline):
            raise
        if diagnostics is not None:
            diagnostics["foreground-timeout"]=diagnostics.get("foreground-timeout",0)+1
        device.assert_foreground()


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
    _confirm_foreground(current,deadline)
    if android:
        if current.prefix!=target.prefix:
            raise SafeStop("cross-app device mismatch")
        pids=target.shell("pidof",target_id).strip().split()
        if len(pids)!=1 or not pids[0].isdigit():
            raise SafeStop("target app is not already running")
    else:
        if current.base!=target.base:
            raise SafeStop("cross-app session mismatch")
        wait_ios_handoff(current,target,"before",deadline)
    _confirm_foreground(current,deadline)
    if time.monotonic()>=deadline:
        raise SafeStop("cross-app deadline before activation")
    if android:
        output=target.shell("am","start","-W","-n",target_id+"/com.example.pocketdive.LongTaskActivity",
                            "-f","0x10020000",timeout=30)
        if "Error:" in output or "Status: ok" not in output:
            raise SafeStop("Android activation not confirmed")
    else:
        target.request("/execute/sync",{"script":"mobile: activateApp","args":[{"bundleId":target_id}]},timeout=90)
        wait_ios_handoff(current,target,"after",deadline)
    _confirm_foreground(target,deadline)
    if android:
        # The ActivityManager reply can precede window settling. Require
        # a second, separated confirmation. Never poll past a foreign app.
        if time.monotonic()+.25>=deadline:
            raise SafeStop("cross-app deadline during Android handoff")
        time.sleep(.25)
        _confirm_foreground(target,deadline)
    if time.monotonic()>=deadline:
        raise SafeStop("cross-app deadline after activation")


def _bounds(attrs):
    match=re.fullmatch(r"\[(\d+),(\d+)\]\[(\d+),(\d+)\]",attrs.get("bounds",""))
    if not match: return None
    box=list(map(int,match.groups()))
    return box if box[0]<box[2] and box[1]<box[3] else None


def android_layout_proof(root,package):
    """A complete, package-bound native tree, without storing raw text.

    The only optional node is the framework-provided, inert status-bar
    background (AOSP DecorView). Excluding its *structure* does not mask
    screen pixels. Unknown nodes/windows or malformed geometry refuse proof.
    """
    rows=[]
    bars=[]
    def walk(node,path):
        attrs=node.attrib
        if node.tag!="node" or attrs.get("package")!=package:
            raise ValueError("foreign native tree node")
        bounds=_bounds(attrs)
        if bounds is None: raise ValueError("invalid native bounds")
        cls=attrs.get("class")
        rid=attrs.get("resource-id","")
        if rid=="android:id/statusBarBackground":
            if (len(path)!=2 or cls!="android.view.View" or len(node)
                or attrs.get("text","") or attrs.get("content-desc","")
                or any(attrs.get(k)!="false" for k in
                       ("clickable","focusable","focused","scrollable","long-clickable","checkable","checked","selected"))):
                raise ValueError("status decoration not inert")
            bars.append(bounds)
            return False
        if cls not in ("android.widget.FrameLayout","android.widget.LinearLayout",
                       "android.widget.TextView","android.widget.Button"):
            raise ValueError("unknown native widget for inset proof")
        semantic={k:v for k,v in attrs.items() if k not in ("bounds","index")}
        rows.append({"path":list(path),"class":cls,"resource_id":rid,"bounds":bounds,
                     "semantic":hashlib.sha256(json.dumps(semantic,sort_keys=True).encode()).hexdigest()})
        child_index=0
        for child in node:
            if walk(child,path+(child_index,)): child_index+=1
        return True
    try:
        if root.tag!="hierarchy" or len(root)!=1: return None
        if not walk(root[0],(0,)) or len(bars)>1 or not 1<=len(rows)<=100: return None
        content=[r for r in rows if r["resource_id"]=="android:id/content"]
        if len(content)!=1: return None
        return {"nodes":rows,"bar":bars[0] if bars else None,"content":content[0]["path"],
                "rotation":root.attrib.get("rotation")}
    except (ValueError,TypeError,RecursionError):
        return None


def verified_status_inset_change(before,after,width,height):
    """Prove a status inset reflow, not arbitrary semantic-only rebasing.

    Every non-framework node, parent path, text/flags/resource and horizontal
    bound must agree. All content descendants must follow the measured
    viewport affine change (one pixel of layout rounding, never a pixel
    similarity threshold). Other nodes must retain exact bounds. A new
    viewport must be justified by a real inert framework decor view.
    """
    if not isinstance(before,dict) or not isinstance(after,dict): return False
    if before.get("rotation")!=after.get("rotation") or before.get("content")!=after.get("content"): return False
    a,b=before.get("nodes"),after.get("nodes")
    if not a or not b or len(a)!=len(b): return False
    area=before["content"]
    if not isinstance(area,list) or not area: return False
    if a[0]["bounds"]!=[0,0,width,height] or b[0]["bounds"]!=[0,0,width,height]: return False
    old=next((n["bounds"] for n in a if n["path"]==area),None)
    new=next((n["bounds"] for n in b if n["path"]==area),None)
    if old is None or new is None or old==new: return False
    def justified(box,bar):
        if box[0]!=0 or box[2]!=width or box[3]!=height or not 0<=box[1]<height: return False
        return bar is None if box[1]==0 else bar==[0,0,width,box[1]]
    if not justified(old,before.get("bar")) or not justified(new,after.get("bar")): return False
    if (before.get("bar") is None)==(after.get("bar") is None): return False
    for x,y in zip(a,b):
        if {k:v for k,v in x.items() if k!="bounds"}!={k:v for k,v in y.items() if k!="bounds"}: return False
        q,r=x["bounds"],y["bounds"]
        if x["path"][:len(area)]!=area:
            if q!=r: return False
        else:
            if q[0]!=r[0] or q[2]!=r[2] or not (old[1]<=q[1]<q[3]<=old[3] and new[1]<=r[1]<r[3]<=new[3]): return False
            # Integer arithmetic avoids a floating-point tolerance. Only
            # rounding of the native layout, not image contents, is allowed.
            oh,nh=old[3]-old[1],new[3]-new[1]
            if any(abs((r[j]-new[1])*oh-(q[j]-old[1])*nh)>oh for j in (1,3)): return False
    return True


def android_tree_geometry(xml,package):
    """Only fixture-native geometry and a semantic digest; no screen content."""
    root=ET.fromstring(xml)
    rows=[]
    semantic=[]
    for node in root.iter("node"):
        if node.attrib.get("package")!=package: continue
        attrs=node.attrib
        bounds=attrs.get("bounds","")
        match=re.fullmatch(r"\[(\d+),(\d+)\]\[(\d+),(\d+)\]",bounds)
        rows.append({"class":attrs.get("class"),"bounds":list(map(int,match.groups())) if match else None,
                     "focus":attrs.get("focused"),"clickable":attrs.get("clickable"),
                     "resource_id":attrs.get("resource-id")})
        semantic.append({k:v for k,v in attrs.items() if k not in ("bounds","focused","selected","index")})
    return {"nodes":rows[:60],"count":len(rows),
            "semantics_sha256":hashlib.sha256(json.dumps(semantic,sort_keys=True).encode()).hexdigest(),
            "layout_proof":android_layout_proof(root,package)}


def _android_receipt_xml(device,deadline,diagnostics):
    """Retry only an unavailable snapshot, never an identity/counter mismatch."""
    def budget(limit):
        if deadline is None:
            return limit
        remaining=deadline-time.monotonic()
        if remaining<=0:
            raise SafeStop("Android receipt deadline exhausted")
        return min(limit,remaining)

    def note(kind):
        if diagnostics is not None:
            diagnostics[kind]=diagnostics.get(kind,0)+1

    for attempt in range(3):
        if attempt:
            time.sleep(budget(.2*attempt))
        budget(45)
        _confirm_foreground(device,deadline,diagnostics)
        path="/sdcard/pocket-cross-"+uuid.uuid4().hex+".xml"
        operation="dump"
        try:
            diagnostic=device.shell("uiautomator","dump",path,timeout=budget(45))
            if "null root node" in diagnostic.lower():
                reason="null-root"
            else:
                operation="cat"
                return device.shell("cat",path,timeout=budget(10))
        except subprocess.TimeoutExpired:
            reason=operation+"-timeout"
        except subprocess.CalledProcessError as error:
            message=(str(error.stderr)+" "+str(error.output)).lower()
            if operation=="dump" and "null root node" in message:
                reason="null-root"
            elif operation=="cat" and "no such file or directory" in message:
                # Some Android versions exit 0 with a null root on stderr.
                reason="missing-xml"
            else:
                raise
        finally:
            # A missing dump must not hide the original failure. A retry
            # cannot read stale XML because it has a different nonce path.
            try:
                device.shell("rm","-f",path,timeout=5)
            except (OSError,subprocess.SubprocessError):
                note("receipt-cleanup")
        note("receipt-"+reason)
        _confirm_foreground(device,deadline,diagnostics)
    raise SafeStop("Android receipt unavailable: "+reason)


def native_receipt(device,*,geometry=None,deadline=None,diagnostics=None):
    """Read only the current disposable app's native identity and counters."""
    if isinstance(device,Android):
        xml=_android_receipt_xml(device,deadline,diagnostics)
        if geometry is not None:
            geometry.update(android_tree_geometry(xml,device.package))
        rows=[n for n in ET.fromstring(xml).iter()
              if n.attrib.get("content-desc","").startswith("RECEIPT ")]
        if len(rows)!=1 or rows[0].attrib.get("package")!=device.package:
            raise SafeStop("current app receipt is missing, foreign or ambiguous")
        match=re.fullmatch(r"RECEIPT ([a-f0-9]{32}) TOUCHES (\d+) WRONG (\d+)",
                           rows[0].attrib["content-desc"])
        receipts=[(match[1],int(match[2]),int(match[3]))] if match else []
    else:
        _confirm_foreground(device,deadline,diagnostics)
        tree=ET.fromstring(device.request("/source",timeout=30,cap=8_000_000))
        receipts=[]
        for n in tree.iter():
            nonce=re.fullmatch(r"task-receipt-([a-f0-9]{32})",n.attrib.get("name",""))
            row=re.fullmatch(r"TOUCHES (\d+) WRONG (\d+)",n.attrib.get("label",""))
            if nonce and row: receipts.append((nonce[1],int(row[1]),int(row[2])))
    _confirm_foreground(device,deadline,diagnostics)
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
    reason=error_kind=None
    diagnostics={}
    stage="compile"
    try:
        phases=compile_cross_goal(args.goal)
        ids=app_map(bool(args.serial))
        if not args.authorize_sandbox:
            raise SafeStop("cross-app authorization required")
        if args.package!=ids[phases[0].alias]:
            raise SafeStop("initial package does not match first app")
        stage="preflight"
        devs=[]
        for phase in phases:
            package=ids[phase.alias]
            d=Android(args.serial,package) if args.serial else IOSTestDevice(args.ios_appium,args.ios_session,package)
            require_test_device(d,SimpleNamespace(serial=args.serial,package=package),cross_app=True)
            devs.append(d)
        _confirm_foreground(devs[0],deadline,diagnostics)
        for index,(phase,device) in enumerate(zip(phases,devs)):
            if time.monotonic()>=deadline:
                raise SafeStop("cross-app deadline")
            if index:
                stage="activation"
                switch_attempts+=1
                activate_prepared_app(devs[index-1],device,deadline)
                switches+=1
                emit('{"cross_app_switch_verified":true}')
            stage="initial-receipt"
            _confirm_foreground(device,deadline,diagnostics)
            nonce,touches,wrong=native_receipt(device,deadline=deadline,diagnostics=diagnostics)
            if nonce in seen_nonces or touches!=0 or wrong!=0:
                raise SafeStop("app receipt is stale, duplicated or already modified")
            seen_nonces.add(nonce)
            stage="video-start"
            source=AndroidVideo(device) if args.serial else MjpegLatest(args.mjpeg_port,measure=device.timed)
            try:
                stage="goal"
                result=run_goal(device,source,ExplicitPlanner(),phase.goal,args.lang,
                                args.max_steps-steps,max(0,deadline-time.monotonic()),
                                emit=emit,authorize=True,require_final_values=True,read_diagnostics=diagnostics)
                _confirm_foreground(device,deadline,diagnostics)
            finally:
                source.close()
            if not result.get("completed") or result.get("completion_evidence")!="final-state-readback":
                raise SafeStop("app phase not independently completed")
            stage="verified-receipt"
            if native_receipt(device,deadline=deadline,diagnostics=diagnostics)!=(nonce,touches+result["steps"],0):
                raise SafeStop("app identity or native action counters changed")
            if time.monotonic()>=deadline:
                raise SafeStop("cross-app deadline during phase readback")
            steps+=result["steps"]
            completed.append(phase.alias)
    except (RuntimeError,OSError,ValueError,KeyError,TypeError,IndexError,ET.ParseError,subprocess.SubprocessError) as error:
        # No raw screenshots or exception details. Preserve the number of
        # completed phases and attempted switches to distinguish an unknown
        # activation from a verified switch, without claiming failed steps.
        error_kind=type(error).__name__
        reason=str(error) if type(error) is SafeStop else "cross-app-observation-or-activation-unverified"
    return {"completed":reason is None and len(completed)==2,"reason":reason,
            "failure_phase":stage if reason else None,"error_kind":error_kind,"read_diagnostics":diagnostics,
            "completed_apps":completed,"verified_completed_app_steps":steps,
            "switch_attempts":switch_attempts,"switches":switches,
            "model_calls":0,"vision_calls":0,"capture":"video",
            "seconds":round(time.monotonic()-started,2)}
