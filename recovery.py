"""One bounded foreground recovery from a fully verified gesture boundary.

Only the two disposable, prestarted simulator fixtures are eligible. A lost
gesture response, unverified transition, unknown foreground, changed receipt,
or changed screen is not a resumable checkpoint.
"""
import subprocess
import time
from dataclasses import dataclass
from types import SimpleNamespace

from autonomous import (Android, IOSTestDevice, AndroidVideo, MjpegLatest, SafeStop,
                        compile_operator_goal, require_test_device, run_goal, fresh,
                        candidates, signature, codec_agrees)
from cross_app import app_map, ExplicitPlanner, activate_prepared_app, native_receipt


class RestartableVideo:
    def __init__(self,factory):
        self.factory=factory
        self.source=None
        self.open()

    def open(self):
        if self.source is not None: raise SafeStop("old capture still open")
        self.source=self.factory()

    @property
    def seq(self): return self.source.seq

    @property
    def verification_seconds(self): return getattr(self.source,"verification_seconds",16)

    def next(self,*args): return self.source.next(*args)

    def between_steps(self):
        if hasattr(self.source,"between_steps"): self.source.between_steps()

    def close(self):
        if self.source is not None:
            old,self.source=self.source,None
            old.close()


@dataclass(frozen=True)
class Checkpoint:
    receipt: tuple
    native: object
    video_labels: tuple
    native_labels: tuple


class ForegroundRecovery:
    def __init__(self,device,other,lang,nonce,emit):
        self.device,self.other,self.lang,self.nonce,self.emit=device,other,lang,nonce,emit
        self.checkpoint=None
        self.attempts=self.recoveries=0
        self.verified_steps=0

    def record(self,step,native,video_items,native_items,deadline):
        # Called only after normal independent transition verification, never
        # from an uncertain dispatch or post-input exception.
        receipt=native_receipt(self.device)
        if receipt!=(self.nonce,step,0):
            raise SafeStop("verified checkpoint native receipt mismatch")
        if self.device.screenshot()!=native or time.monotonic()>=deadline:
            raise SafeStop("verified checkpoint pixels or deadline changed")
        v,n=signature(video_items),signature(native_items)
        if not v or not n: raise SafeStop("verified checkpoint has no stable labels")
        self.checkpoint=Checkpoint(receipt,native,v,n)
        self.verified_steps=step

    def before_observe(self,source,deadline):
        try:
            self.device.assert_foreground()
            return False
        except RuntimeError:
            # The original failure alone is not proof of a safe foreground.
            pass
        source.close()
        if self.checkpoint is None or self.attempts:
            raise SafeStop("no eligible foreground recovery checkpoint or budget exhausted")
        # Only an explicitly allowlisted and independently observed other
        # fixture qualifies. A launcher, permission dialog or unknown app does not.
        self.other.assert_foreground()
        if time.monotonic()>=deadline:
            raise SafeStop("foreground recovery deadline")
        self.attempts+=1
        activate_prepared_app(self.other,self.device,deadline)
        cp=self.checkpoint
        if native_receipt(self.device)!=cp.receipt:
            raise SafeStop("recovery receipt changed; no new gesture")
        source.open()
        _,video=fresh(source)
        native=self.device.screenshot()
        if native!=cp.native or not codec_agrees(video,native):
            raise SafeStop("recovery screen changed; no new gesture")
        # New independent recognitions, not prior pixel/label cache or a
        # tolerance for changed text. Recheck receipt after the observations.
        if (signature(candidates(video,self.lang))!=cp.video_labels
                or signature(candidates(native,self.lang))!=cp.native_labels
                or native_receipt(self.device)!=cp.receipt
                or self.device.screenshot()!=native
                or time.monotonic()>=deadline):
            raise SafeStop("recovery fresh evidence changed; no new gesture")
        self.recoveries+=1
        self.emit('{"foreground_recovery_verified":true}')
        return True


def execute_recovery(args,emit=print):
    started=time.monotonic()
    source=controller=None
    result={}
    reason=None
    try:
        criteria,terminal=compile_operator_goal(args.goal)
        if not criteria or not terminal or not args.authorize_sandbox:
            raise SafeStop("explicit authorized recovery goal required")
        ids=app_map(bool(args.serial))
        if args.package not in ids.values():
            raise SafeStop("recovery is restricted to the two simulator fixtures")
        target=args.package
        other=next(x for x in ids.values() if x!=target)
        def device_for(package):
            d=Android(args.serial,package) if args.serial else IOSTestDevice(args.ios_appium,args.ios_session,package)
            require_test_device(d,SimpleNamespace(serial=args.serial,package=package),cross_app=True)
            return d
        device,alternate=device_for(target),device_for(other)
        nonce,touches,wrong=native_receipt(device)
        if touches or wrong: raise SafeStop("recovery task requires a fresh untouched fixture")
        source=RestartableVideo(lambda:AndroidVideo(device) if args.serial else MjpegLatest(args.mjpeg_port,measure=device.timed))
        controller=ForegroundRecovery(device,alternate,args.lang,nonce,emit)
        result=run_goal(device,source,ExplicitPlanner(),args.goal,args.lang,args.max_steps,
                        max(0,args.seconds-(time.monotonic()-started)),emit=emit,authorize=True,
                        require_final_values=True,recovery=controller)
        if not result.get("completed") or native_receipt(device)!=(nonce,result["steps"],0):
            raise SafeStop("recovered task terminal receipt unverified")
    except (RuntimeError,OSError,ValueError,KeyError,TypeError,IndexError,subprocess.SubprocessError) as error:
        reason=str(error) if type(error) is SafeStop else "recovery foreground or observation unverified"
    finally:
        if source is not None: source.close()
    return {"completed":reason is None and result.get("completed") is True,"reason":reason,
            "verified_steps":controller.verified_steps if controller else 0,
            "recovery_attempts":controller.attempts if controller else 0,
            "recoveries":controller.recoveries if controller else 0,
            "model_calls":0,"vision_calls":0,"capture":"video",
            "seconds":round(time.monotonic()-started,2)}
