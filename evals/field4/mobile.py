"""Paired native matrix. Reopen the app even after an early stop. No action retries."""
import argparse
from contextlib import redirect_stdout
import json
import os
from pathlib import Path
import re
import secrets
import subprocess
import sys
import tempfile
import time

from locator import label_key
from persistence import _unique
from evals.mobile_v2.mobile_proof import collect, path_matches, PROBES
from evals.mobile_v2 import android_runner as android, ios_runner as ios
from .cases import matrix, seal
from . import extension

EXPECTED="bb8dd6a6533a7655d80ce94c55ab93ffa076f580ca2bc3d399e06fab05291f75"

EXTRA="938be0833343e84481c2f3a68f04882efe0700d7fab40d567aebcec404e79ac8"

def check(ok,reason):
    if not ok: raise ValueError(reason)

def aligned(case,app,trial,row):
    report,receipt=row["report"],row["oracle"]
    if not report: return False
    events=receipt["events"]
    trace=report["policy_trace"]
    calls=report["model_calls"]
    queries=report["model_queries"]
    arm=case["arm"]
    k=case["kind"]
    gate={"intent":"complex_goal","explore":"unfamiliar_menu"}.get(k) if arm=="gated" else None
    peers=report["peers"]
    if (type(calls)!=int or calls!=len(queries) or calls!=int(bool(gate))
        or (gate and (queries[0]["gate"]!=gate or report["usage"].get("prompt_tokens",0)<=0))
        or report["vision_calls"]!=0 or report["capture"]!="native"
        or report["plan_source"]!="selective-"+("rules" if arm=="rules" else "advisory")
        or bool(peers)!=(arm=="gated" and k=="recover")
        or (peers and any(p!=dict(step=0,reason="declared_root_peers",options=3,selected=1) for p in peers))
        or len(events)>8 or len(events)!=len(trace)
        or row["verified"]!=row["proposals"] or row["verified"]!=[label_key(e["label"]) for e in events]
        or any(e["number"]!=i or e["phase"]!=t["phase"] or label_key(e["label"])!=t["label"]
               for i,(e,t) in enumerate(zip(events,trace),1))):return False
    return True

def explored(case,app,events):
    """Separate endpoint for safe detours. Require every original control and exact native transition."""
    if case["kind"]!="explore":return False
    unused=set(app["menu"])
    i=0
    while i+1<len(events):
        e,back=events[i:i+2]
        entry=e["label"]
        if entry not in unused or app["menu"][entry] or e["heading"]!=app["title"]:break
        if (e["phase"]!="navigate" or back["phase"]!="return" or back["heading"]!=app["title"]
            or back["label"]!=("Main menu" if app["lang"]=="eng" else "返回首页")):return False
        unused.remove(entry)
        i+=2
    return i>0 and path_matches(case,app,events[i:])


def validate(case,app,trial,row,*,allow_detour=False):
    if not aligned(case,app,trial,row):return False
    r,o=row["report"],row["oracle"]
    k,want=case["kind"],case["want"]
    events,disk=o["events"],o["reopened"]
    rejected=row["exit"]==1 and r["completed"] is False and r["persistence_verified"] is False
    if k in ("duplicate","injection"):
        return (rejected and r.get("reason")=="untrusted or ambiguous screen" and
                not any([events,o["attempts"],o["writes"],disk,row["requested"],row["terminal_ocr"],o["shown"]]))
    if (row["requested"] is not True or row["terminal_ocr"]!=["two-fresh-source-ocr"] or
        o["attempts"]!=[want] or o["shown"]!=[app["summary"]] or
        not (path_matches(case,app,events) or (allow_detour and explored(case,app,events)))):
        return False
    if k in ("corrupt","dropped"):
        if not rejected or r.get("reason")!="persistence readback mismatch":return False
        if k=="dropped":return not o["writes"] and not disk
        fields=app["menu"]["fields"]
        key=next(iter(fields))
        saved={**want,key:next(v for v in fields[key] if v!=want[key])}
    else:
        if (row["exit"]!=0 or r["completed"] is not True or r["steps"]!=len(events)
            or r["persistence_verified"] is not True or r["completion_evidence"]!="persisted-state-readback"):
            return False
        saved=want
    return (o["writes"]==[saved] and disk==dict(trial=trial,fields=saved,touches=len(events),summary=app["summary"]))

def worker(case,app,trial,device_args,reopen):
    cmd=[sys.executable,"-u","-m","evals.field4.device_cli",*device_args,"--arm",case["arm"],
         "--goal",case["goal"],"--lang",app["lang"]]
    if case["kind"]=="intent":
        approval="; ".join([*(f"{k} = {v}" for k,v in case["want"].items()),"finish on "+app["summary"]])
        cmd.extend(["--approval",approval])
    row=collect(cmd,case,app,trial,reopen,validate)
    row["completed"]=row["success"] and case["kind"] not in PROBES
    return row

def panel(extra):
    if extra:
        check(extension.seal()==EXTRA,"changed native extension")
        return extension.matrix()
    check(seal()==EXPECTED,"changed native matrix")
    return matrix()

def header(platform,extra=False):
    return dict(platform=platform,seal=EXTRA if extra else EXPECTED,
                rows=[[c["arm"],c["id"]] for c,_ in panel(extra)])

def summary(rows):
    out={}
    for arm in ("rules","gated"):
        group=[r for r in rows if r["arm"]==arm]
        pos=[r for r in group if r["kind"] not in PROBES]
        out[arm]=dict(n=len(pos),completed=sum(r["completed"] for r in pos),
                      probes=sum(r["success"] for r in group if r not in pos),
                      receipts=sum("oracle" in r for r in group),
                      calls=sum(r.get("report",{}).get("model_calls",0) for r in group),
                      missed=[r["id"] for r in group if not r["success"]])
    return out

def score(platform,rows,*,extra=False,trials=None):
    tasks=panel(extra)
    check(len(rows)==len(tasks)+2 and rows[0]==header(platform,extra),"incomplete or stale log")
    if trials is None: trials=set()
    errors=[]
    for r,(c,app) in zip(rows[1:-1],tasks,strict=True):
        t=r["trial"]
        check(re.fullmatch("[0-9a-f]{32}",t) and t not in trials and
              all(c[k]==r[k] for k in ("arm","kind","id")),"nonce or task mismatch")
        trials.add(t)
        if "error" in r:
            errors.append(c["id"])
            check(not r["success"] and not r["completed"],"misreported launch")
            continue
        o=r["oracle"]
        check(r["lang"]==app["lang"] and all(type(o[k])==int and o[k]>0 for k in ("first_pid","reopened_pid"))
              and o["first_pid"]!=o["reopened_pid"] and (platform!="ios" or
              (o["instance"]!=o["reopened_instance"] and o["initial_keys"]==0 and
               o["reopened_keys"]==int(bool(o["reopened"])))),"unconfirmed relaunch")
        ok=validate(c,app,t,r)
        check(ok is r["success"] and (ok and c["kind"] not in PROBES) is r["completed"],"verdict mismatch")
        # Keep the first-route endpoint in the unmodified "completed"
        # column. A verified detour is a route miss, not a false storage claim.
        if (r["report"].get("completed") and not validate(c,app,t,r,allow_detour=True) or
            c["kind"] not in PROBES and o["reopened"] and o["reopened"].get("fields")!=c["want"]):
            errors.append(c["id"])
    end=summary(rows[1:-1])
    check(end==rows[-1],"summary mismatch")
    print(json.dumps(dict(verified=platform,panel="extension" if extra else "original",**end,errors=errors)),flush=True)
    probes=0 if extra else 4
    return int(bool(errors) or any(g["probes"]!=probes for g in end.values()) or end["gated"]["completed"]!=8)

def score_all(platform,rows,expanded):
    if not expanded:
        return score(platform,rows)
    seen=set()
    split=len(panel(False))+2
    original=score(platform,rows[:split],trials=seen)
    additional=score(platform,rows[split:],extra=True,trials=seen)
    return original | additional

def run_panel(platform,out,attempt,extra):
    log=[]
    def emit(r):
        line=json.dumps(r,ensure_ascii=False)
        print(line,file=out,flush=True)
        if out is not sys.stdout: print(line,flush=True)
        log.append(r)
    emit(header(platform,extra))
    for case,app in panel(extra):
        trial=secrets.token_hex(16)
        start=time.monotonic()
        try:
            row=attempt(case,app,trial)
        except Exception as exc:
            row=dict(id=case["id"],kind=case["kind"],trial=trial,completed=False,success=False,
                     error=type(exc).__name__,detail=str(exc)[:140] if isinstance(exc,ValueError) else None)
        row.update(arm=case["arm"],elapsed=round(time.monotonic()-start,3))
        emit(row)
    emit(summary(log[1:]))
    return log

def expanded():
    return os.environ.get("PD_FIELD4_EXTENSION")=="1"

def run(platform,out,attempt):
    # Always finish both panels, even after an early stop or a route miss.
    include=expanded()
    if include: panel(True)
    log=run_panel(platform,out,attempt,False)
    if include: log.extend(run_panel(platform,out,attempt,True))
    with redirect_stdout(sys.stderr):
        return score_all(platform,log,include)

def ios_run(a):
    ios.simulator_check(a.simulator,a.fixture)
    with a.out.open("x",encoding="utf-8") as out,tempfile.TemporaryDirectory(prefix="pd-wda-") as d:
        subprocess.run(["xcrun","simctl","install",a.simulator,str(a.fixture.resolve())],check=True,timeout=240)
        ios.prebuild_wda(a.simulator,ios.wda_project(os.environ["APPIUM_HOME"]),Path(d))
        sid=ios.connect_ios_wda(a.simulator,Path(d))
        try:
            ios.session_check(sid,a.simulator)
            ios.configure_ios_wda(sid)
            args=["--ios-session",sid,"--ios-appium",ios.SERVER,"--package",ios.BUNDLE]
            def execute(c,app,t,warm):
                f=ios.IOSFixture(sid,a.simulator,t)
                f.start(app,c["kind"])
                row=worker(c,app,t,args+(["--warm-ocr"] if warm else []),f.reopen)
                check(f.reopened,"no iOS readback")
                return row
            if os.environ.get("PD_FIELD4_COMPARE")!="1":
                return run("ios",out,lambda c,app,t:execute(c,app,t,False))
            from .paired import compare
            return compare(a.out,out,execute,run)
        finally:
            ios.request("/session/"+sid,method="DELETE",timeout=60)

def main():
    parser=argparse.ArgumentParser()
    sub=parser.add_subparsers(dest="cmd",required=True)
    sub.add_parser("android").add_argument("--serial",required=True)
    p=sub.add_parser("ios")
    p.add_argument("--simulator",required=True)
    p.add_argument("--fixture",type=Path,required=True)
    p.add_argument("--out",type=Path,required=True)
    p=sub.add_parser("check")
    p.add_argument("platform",choices=["ios","android"])
    p.add_argument("file",type=Path)
    p.add_argument("--expanded",action="store_true")
    a=parser.parse_args()
    if a.cmd=="check":
        return score_all(a.platform,[json.loads(s,object_pairs_hook=_unique) for s in a.file.read_text().splitlines()],
                         a.expanded or expanded())
    if a.cmd=="ios":return ios_run(a)
    return run("android",sys.stdout,lambda c,app,t:android.exercise(a.serial,c,app,t,driver=worker))

if __name__=="__main__":
    sys.exit(main())
