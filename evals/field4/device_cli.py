"""Single-use worker. No case ID, expected path or fixture receipt is passed in."""
import argparse
from contextlib import nullcontext
from pocket_dive import trial_ocr
import hashlib
import os
import json
from pathlib import Path
import sys
import time
import subprocess
from autonomous import (Android, IOSTestDevice, NativeSource, require_test_device, run_goal,
                        LocalPlanner, ANDROID_FIXTURE, IOS_FIXTURE, SafeStop)
from pocketdive_routes import ReadOnlyPeers, HostContext
from pocketdive_routes.referent import DescriptionPlanner
from persistence import ready_pipe, pipe_reader

# Reviewed against both app builds. Equivalent settings editors are immutable
# within this one CI run. Unknown builds fail closed, no text-derived metadata.
SOURCES = {
    ANDROID_FIXTURE: ("android/PlanningActivity.java","6beb2ff84c7fd9811a9aacfbe24005d8d6c95d0960c64d802246fefbbedd6e42"),
    IOS_FIXTURE: ("ios/MenuFixture.swift","8c7dbaa172735346c2b421febc7e076b749c1287a60a724cd58d59e4e315435d"),
}
def trusted(package):
    file, build = SOURCES[package]
    raw=(Path(__file__).resolve().parents[1]/"mobile_v2"/file).read_bytes()
    if hashlib.sha256(raw).hexdigest()!=build:
        raise SafeStop("unreviewed device fixture build")
    return HostContext(package,build,(
        ReadOnlyPeers(package,build,"Fitting Room",("North","West","South"),True),
        ReadOnlyPeers(package,build,"服装展厅",("东门","南门","西门"),True)))

class StopDiagnostic(NativeSource):
    """Keep only the last synthetic frame. No extra read, input or task hints."""
    last = None

    def next(self, since, seconds):
        seq, ts, frame = super().next(since, seconds)
        self.last = frame
        return seq, ts, frame

    def save(self):
        if self.last is None:
            return
        directory = Path(os.environ["PD_SYNTHETIC_STOPS"])
        directory.mkdir(exist_ok=True)
        data = self.last.png()
        (directory / (hashlib.sha256(data).hexdigest()+".png")).write_bytes(data)


def main():
    parser=argparse.ArgumentParser()
    d=parser.add_mutually_exclusive_group(required=True)
    d.add_argument("--serial")
    d.add_argument("--ios-session")
    parser.add_argument("--ios-appium",choices=["http://127.0.0.1:4723"])
    parser.add_argument("--package",required=True)
    parser.add_argument("--arm",required=True,choices=("rules","gated"))
    parser.add_argument("--lang",required=True,choices=("eng","chi_sim"))
    parser.add_argument("--goal",required=True)
    parser.add_argument("--approval")
    parser.add_argument("--warm-ocr",action="store_true")
    a=parser.parse_args()
    if not ready_pipe(sys.stdin) or not 1<=len(a.goal)<=500:
        parser.error("trusted pipe and bounded goal required")
    device=Android(a.serial,a.package) if a.serial else IOSTestDevice(a.ios_appium,a.ios_session,a.package)
    require_test_device(device,a)
    device.assert_foreground()
    os.environ["PD_FIELD4_READ_ONLY_ROWS"]="1"
    if a.ios_session and a.lang=="chi_sim":
        os.environ["PD_FIELD4_IOS_ROWS"]="1"
    if a.serial and a.lang=="chi_sim":
        os.environ["PD_FIELD4_PIXEL_CELLS"]="1"
    kw=dict(max_calls=4,approved_goal=a.approval)
    url="http://127.0.0.1:8080/v1"
    if a.arm=="rules":
        planner=LocalPlanner(url,None,selection_policy="rules",**kw)
    else:
        planner=DescriptionPlanner(url,"local-qwen",selection_policy="advisory",
                                    trusted_host=trusted(a.package),**kw)
    def emit(line): print(line,flush=True)
    diagnostic=(a.package in SOURCES and os.environ.get("GITHUB_ACTIONS")=="true" and
                os.environ.get("PD_SYNTHETIC_STOPS") and a.arm=="gated")
    source=StopDiagnostic(device) if diagnostic else NativeSource(device)
    if a.ios_session:
        # Two independent captures can outlast a 12 s OCR subprocess timeout.
        # Allow a second observation, never another dispatch. The 240 s task
        # cap, 3 s frame freshness and in-loop timeout limits stay in force.
        source.verification_seconds=36
        source.serial_ocr_retry=True
    if a.warm_ocr and not (a.ios_session and a.package==IOS_FIXTURE):
        raise ValueError("warm reader is restricted to the iOS fixture")
    reader = None
    start=time.monotonic()
    try:
        with (trial_ocr(a.lang) if a.warm_ocr else nullcontext()) as reader:
            def read(deadline):
                return device.timed("relaunch_readback", pipe_reader(sys.stdin.fileno(),emit), deadline)
            result=run_goal(device,source,planner,a.goal,a.lang,8,240,emit=emit,authorize=True,
                            require_final_values=True,read_persisted=read if a.ios_session else pipe_reader(sys.stdin.fileno(),emit))
    except (RuntimeError,OSError,ValueError,KeyError,TypeError,IndexError,subprocess.SubprocessError) as exc:
        result=dict(completed=False,reason=str(exc)[:180],persistence_verified=False)
    finally:
        if hasattr(source,"close"): source.close()
    if diagnostic and not result["completed"] and result.get("reason") not in (
            "persistence readback mismatch","untrusted or ambiguous screen"):
        source.save()
    result.update(plan_source=planner.plan_source,model_calls=planner.calls,vision_calls=planner.vision_calls,
                  goal_source=planner.actions.origin,policy_trace=planner.actions.steps,
                  model_queries=planner.actions.queries,peers=getattr(planner,"peer_observations",[]),
                  usage=planner.usage,capture="native",seconds=round(time.monotonic()-start,2))
    if a.ios_session:
        result["engine"] = "worker" if reader else "cli"
        if reader:
            result["ocr_calls"], result["ocr_starts"] = reader.calls, reader.starts
        emit(json.dumps(dict(ios_profile=device.timing_report())))
    emit(json.dumps(result,ensure_ascii=False))
    return int(not result["completed"])

if __name__=="__main__":
    sys.exit(main())
