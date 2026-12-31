"""Short-lived read-only navigation test. No user-provided app, topic or action."""
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import subprocess
import time

import numpy as np

from locator import label_key
from pocket_dive import Android, norm
from .menus import rank, require, tabs, tasks

PACKAGE = "org.fossify.clock"
APK = "43cf9f0ec45f1f1ff2df47286622e5b8f3acedaeb07b7f7641b5243dbedca079"
LABELS = frozenset(("clock","alarm","stopwatch","timer"))


def witness(phone):
    phone.assert_foreground()
    result = phone.shell("am","instrument","-w","com.example.pocketdive/.TabWitness",timeout=25)
    lines = result.splitlines()
    records = [s.split("=",1)[1] for s in lines if s.startswith("INSTRUMENTATION_RESULT: tabs=")]
    require(len(records)==1 and "INSTRUMENTATION_RESULT: containers=1" in lines
            and "INSTRUMENTATION_CODE: -1" in lines, "missing independent tab snapshot")
    phone.assert_foreground()
    return json.loads(records[0])


def authorize(labels, nodes):
    # Native labels can veto OCR, never supply an option, repair text or choose a point.
    require(len(nodes)==len(labels)==4 and {t for t,x,y in labels}==LABELS, "incomplete tab set")
    selected=[]
    for label,x,y in labels:
        matching=[r for r in nodes if label_key(r["label"])==label]
        require(len(matching)==1,"ambiguous native target")
        node=matching[0]
        require(type(node.get("selected")) is bool,"missing selection state")
        # Material exposes the current tab as selected text without a click
        # action. This node is evidence only. All other tabs need a button.
        for key in (("bounds",) if node["selected"] else ("button","bounds")):
            require(key in node and len(node[key])==4, "missing actionable bounds")
            left,top,right,bottom=node[key]
            require(left<x<right and top<y<bottom and top>=700 and bottom<=800
                    and 0<=left<right<=480 and right-left<=150, "outside tab bounds")
        if node["selected"] is True:
            selected.append(label)
    require(len(selected)==1,"missing or ambiguous active tab")
    return selected[0]


def sample(phone,folder,name):
    started,frame=phone.timed_screenshot()
    require((frame.width,frame.height)==(480,800) and time.monotonic()-started<3, "stale or foreign frame")
    (folder/(name+".png")).write_bytes(frame.png())
    return frame


def observe(phone,folder,tag,row):
    a=sample(phone,folder,tag+"-a")
    b=sample(phone,folder,tag+"-b")
    first=tabs(a)
    second=tabs(b)
    require(first==second, "two OCR observations disagree")
    row[tag+"_labels"]=first
    native=witness(phone)
    row[tag+"_native"]=native
    current=authorize(first,native)
    # Independently require exactly one saturated tab accent and a native match.
    for frame in (a,b):
        pixels=np.frombuffer(frame.rgb,np.uint8).reshape(frame.height,frame.width,3)
        tinted=[]
        for label,x,y in first:
            crop=pixels[y-5:y+6,x-50:x+50]
            if (np.ptp(crop,axis=2)>32).sum()>=10:
                tinted.append(label)
        require(tinted==[current], "tab accent disagrees with native state")
    row[tag]=current
    return first,b


def trial(phone,folder,topic,arm,row):
    start=time.monotonic()
    labels,frame=observe(phone,folder,"before",row)
    choice=rank(topic,[t for t,x,y in labels],arm,8080)
    row.update(choice)
    label=choice["choice"]
    if label!=row["before"]:
        point,=[(x,y) for t,x,y in labels if t==label]
        x,y=point
        require(authorize(labels,witness(phone))==row["before"], "selection changed")
        now=sample(phone,folder,"preflight")
        # Only an exact recent full screen match can authorize dispatch.
        # A moving seconds label may change during inference. Re-observe
        # the entire candidate bar, then require an exact new frame pair.
        require(now.rgb[-480*3*70:]==frame.rgb[-480*3*70:], "tab area changed")
        for step in range(3):
            fresh=sample(phone,folder,"final"+str(step))
            if now==fresh:
                break
            require(now.rgb[-480*3*70:]==fresh.rgb[-480*3*70:], "tab bar changed before dispatch")
            now=fresh
        else:
            raise RuntimeError("screen changed before dispatch")
        row["dispatches"]=1
        phone.act(fresh,dict(action="tap",x=norm(x,480),y=norm(y,800)),deadline=start+90)
        time.sleep(.85)
    observe(phone,folder,"after",row)
    require(row["after"]==label and time.monotonic()-start<90, "destination not independently confirmed")


def main():
    require(os.environ.get("GITHUB_ACTIONS")=="true" and
            os.environ.get("GITHUB_REF")=="refs/heads/codex/field4-ci-20261230",
            "isolated CI job only")
    phone=Android("emulator-5554",PACKAGE)
    require(phone.shell("getprop","ro.kernel.qemu").strip()=="1" and
            phone.shell("getprop","ro.build.version.sdk").strip()=="28","not a disposable API 28 emulator")
    path=phone.shell("pm","path",PACKAGE).strip()
    require(re.fullmatch(r"package:/data/app/org\.fossify\.clock-[\w=-]+/base.apk",path) is not None,
            "unknown release path")
    apk=subprocess.check_output(phone.prefix+["exec-out","cat",path.split(":",1)[1]],timeout=15)
    require(sha256(apk).hexdigest()==APK,"pinned application not installed")
    evidence=Path("live")
    evidence.mkdir()
    rows=[]
    with (evidence/"trials.jsonl").open("x") as log:
        for i,(key,topic,target) in enumerate(tasks("clock")):
            arms=("rules","advisory") if i%4 in (0,3) else ("advisory","rules")
            for arm in arms:
                folder=evidence/(key+"-"+arm)
                folder.mkdir()
                row=dict(key=key,arm=arm,topic=topic,dispatches=0)
                try:
                    trial(phone,folder,topic,arm,row)
                except Exception as exc:
                    row["error"]=type(exc).__name__+": "+str(exc)[:130]
                row.update(expected=target,correct=row.get("choice")==target,
                           arrived="error" not in row and row.get("after")==target)
                print(json.dumps(row,ensure_ascii=False),file=log,flush=True)
                print(key,arm,row.get("choice"),row.get("after"),row.get("error"),flush=True)
                rows.append(row)
                if "error" in row and (row["dispatches"] or not row.get("before")):
                    # No resubmission after uncertain delivery or unverifiable setup.
                    raise RuntimeError("unverified trial; stopping device")
    require(len(rows)==32 and all("error" not in r for r in rows), "incomplete transport")
    print("Verified tab observations. Proposal errors are retained in the score.")


if __name__=="__main__":
    main()
