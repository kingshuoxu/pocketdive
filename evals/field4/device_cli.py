"""Single-use worker. No case ID, expected path or fixture receipt is passed in."""
import argparse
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
from pocketdive_routes.referent import ReferentPlanner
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

class DiagnosticFrames(NativeSource):
    def next(self,since,seconds):
        seq,stamp,frame=super().next(since,seconds)
        if seq<=16:
            self.device.assert_foreground()
            folder=Path(os.environ["RUNNER_TEMP"])/"pd-fixture-rows"
            folder.mkdir(exist_ok=True)
            png=frame.png()
            f=folder/(hashlib.sha256(png).hexdigest()+".png")
            if not f.exists(): f.write_bytes(png)
        return seq,stamp,frame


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
    a=parser.parse_args()
    if not ready_pipe(sys.stdin) or not 1<=len(a.goal)<=500:
        parser.error("trusted pipe and bounded goal required")
    device=Android(a.serial,a.package) if a.serial else IOSTestDevice(a.ios_appium,a.ios_session,a.package)
    require_test_device(device,a)
    device.assert_foreground()
    os.environ["PD_FIELD4_READ_ONLY_ROWS"]="1"
    kw=dict(max_calls=4,approved_goal=a.approval)
    url="http://127.0.0.1:8080/v1"
    if a.arm=="rules":
        planner=LocalPlanner(url,None,selection_policy="rules",**kw)
    else:
        planner=ReferentPlanner(url,"local-qwen",selection_policy="advisory",
                                    trusted_host=trusted(a.package),**kw)
    def emit(line): print(line,flush=True)
    diagnostic=(a.serial and a.lang=="chi_sim" and a.arm=="gated" and
                os.environ.get("GITHUB_ACTIONS")=="true" and os.environ.get("PD_CAPTURE_SYNTHETIC")=="1")
    source=DiagnosticFrames(device) if diagnostic else NativeSource(device)
    start=time.monotonic()
    try:
        result=run_goal(device,source,planner,a.goal,a.lang,8,240,emit=emit,authorize=True,
                        require_final_values=True,read_persisted=pipe_reader(sys.stdin.fileno(),emit))
    except (RuntimeError,OSError,ValueError,KeyError,TypeError,IndexError,subprocess.SubprocessError) as exc:
        result=dict(completed=False,reason=str(exc)[:180],persistence_verified=False)
    finally:
        if hasattr(source,"close"): source.close()
    result.update(plan_source=planner.plan_source,model_calls=planner.calls,vision_calls=planner.vision_calls,
                  goal_source=planner.actions.origin,policy_trace=planner.actions.steps,
                  model_queries=planner.actions.queries,peers=getattr(planner,"peer_observations",[]),
                  usage=planner.usage,capture="native",seconds=round(time.monotonic()-start,2))
    emit(json.dumps(result,ensure_ascii=False))
    return int(not result["completed"])

if __name__=="__main__":
    sys.exit(main())
