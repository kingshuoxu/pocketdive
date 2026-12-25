"""One bounded foreground recovery from a fully verified gesture boundary.

Only the two disposable, prestarted simulator fixtures are eligible. A lost
gesture response, unverified transition, unknown foreground, changed receipt,
or changed screen is not a resumable checkpoint.
"""
import subprocess
import json
import time
from dataclasses import dataclass
from types import SimpleNamespace

from autonomous import (Android, IOSTestDevice, AndroidVideo, MjpegLatest, SafeStop,
                        compile_operator_goal, require_test_device, run_goal, fresh,
                        candidates, signature, codec_agrees)
from cross_app import app_map, ExplicitPlanner, activate_prepared_app, native_receipt
from pocket_dive import Frame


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


def pixel_change_summary(before,after):
    """Diagnostic geometry only. The result never authorizes a gesture."""
    if not isinstance(before,Frame) or not isinstance(after,Frame):
        return {"shape":"unknown"}
    if (before.width,before.height)!=(after.width,after.height):
        return {"shape":"changed","before":[before.width,before.height],"after":[after.width,after.height]}
    stride=before.width*3
    changed=[]
    for y in range(before.height):
        start=y*stride
        if before.rgb[start:start+stride]!=after.rgb[start:start+stride]: changed.append(y)
    return {"shape":"same","changed_rows":len(changed),
            "first_row":changed[0] if changed else None,"last_row":changed[-1] if changed else None}


class ForegroundRecovery:
    def __init__(self,device,other,lang,nonce,emit):
        self.device,self.other,self.lang,self.nonce,self.emit=device,other,lang,nonce,emit
        self.checkpoint=None
        self.attempts=self.recoveries=0
        self.verified_steps=0
        self.settle_observations=0
        self.settle_mismatches={"native_pixels":0,"codec":0}
        self.last_pixel_change=None
        self.checkpoint_geometry=None
        self.return_geometry=None

    def record(self,step,native,video_items,native_items,deadline):
        # Called only after normal independent transition verification, never
        # from an uncertain dispatch or post-input exception.
        geometry={} if isinstance(self.device,Android) else None
        receipt=(native_receipt(self.device,geometry=geometry) if geometry is not None else native_receipt(self.device))
        if receipt!=(self.nonce,step,0):
            raise SafeStop("verified checkpoint native receipt mismatch")
        if self.device.screenshot()!=native or time.monotonic()>=deadline:
            raise SafeStop("verified checkpoint pixels or deadline changed")
        v,n=signature(video_items),signature(native_items)
        if not v or not n: raise SafeStop("verified checkpoint has no stable labels")
        self.checkpoint=Checkpoint(receipt,native,v,n)
        self.checkpoint_geometry=geometry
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
        geometry={} if isinstance(self.device,Android) else None
        receipt=(native_receipt(self.device,geometry=geometry) if geometry is not None else native_receipt(self.device))
        if receipt!=cp.receipt:
            raise SafeStop("recovery receipt changed; no new gesture")
        self.return_geometry=geometry
        if geometry is not None:
            self.emit(json.dumps({"recovery_geometry":{"checkpoint":self.checkpoint_geometry,
                                                        "returned":geometry,"frame_shape":[cp.native.width,cp.native.height]}}))
        source.open()
        # Returning from the other app can expose transient compositor frames
        # or old video pixels. Wait for exactly the OLD verified full native
        # frame and independently corroborated fresh video; never rebase,
        # ignore regions, mask pixels, or adopt a new reference. Only reads
        # are repeated, and any changed receipt or foreground stops immediately.
        settle_end=min(deadline,time.monotonic()+(45 if isinstance(self.device,IOSTestDevice) else 15))
        for attempt in range(5):
            if time.monotonic()>=settle_end:
                raise SafeStop("recovery screen settling budget exhausted; no new gesture")
            if attempt and native_receipt(self.device)!=cp.receipt:
                raise SafeStop("recovery receipt changed while settling; no new gesture")
            self.device.assert_foreground()
            _,video=fresh(source)
            native=self.device.screenshot()
            self.settle_observations+=1
            exact=native==cp.native
            corroborated=codec_agrees(video,native)
            if not exact:
                self.settle_mismatches["native_pixels"]+=1
                self.last_pixel_change=pixel_change_summary(cp.native,native)
            if not corroborated: self.settle_mismatches["codec"]+=1
            if time.monotonic()>=settle_end:
                raise SafeStop("recovery screen settling budget exhausted; no new gesture")
            if exact and corroborated:
                break
            self.emit(json.dumps({"foreground_recovery_settling":attempt+1,
                                  "native_exact":exact,"codec_agrees":corroborated,
                                  "pixel_change":self.last_pixel_change}))
            time.sleep(.35)
        else:
            raise SafeStop("recovery screen settling budget exhausted; no new gesture")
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
            "settle_observations":controller.settle_observations if controller else 0,
            "settle_mismatches":controller.settle_mismatches if controller else {},
            "last_pixel_change":controller.last_pixel_change if controller else None,
            "checkpoint_geometry":controller.checkpoint_geometry if controller else None,
            "return_geometry":controller.return_geometry if controller else None,
            "model_calls":0,"vision_calls":0,"capture":"video",
            "seconds":round(time.monotonic()-started,2)}
