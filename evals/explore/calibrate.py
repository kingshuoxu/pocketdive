"""Check transport, foreground and the Clock overflow affordance. No model or scored goal."""
import json
import os
from pathlib import Path
import re
import time

import numpy as np

from pocket_dive import Android, norm
from evals.observed.menus import require


def snapshot(d):
    d.assert_foreground()
    obj=read_native(d)
    if obj is None:
        time.sleep(.35)
        d.assert_foreground()
        obj=read_native(d)
        require(obj is not None,'no active window after observer reattach')
    d.assert_foreground()
    return obj


def read_native(d):
    result=d.shell("am","instrument","-w","com.example.pocketdive/.MenuWitness",timeout=25)
    rows=[s.split("=",1)[1] for s in result.splitlines() if s.startswith("INSTRUMENTATION_RESULT: snapshot=")]
    failure=next((s.split("=",1)[-1] for s in result.splitlines() if s.startswith("INSTRUMENTATION_RESULT: failure=")),"missing result")
    if (not rows and failure=='ObserverUnavailable' and
            result.splitlines().count('INSTRUMENTATION_CODE: 0')==1):
        return None
    require(len(rows)==1 and "INSTRUMENTATION_CODE: -1" in result,"missing menu witness: "+failure[:70])
    obj=json.loads(rows[0])
    require(obj["package"]==d.package and 0<len(obj["nodes"])<=400,"invalid snapshot")
    return obj


def overflow(frame,rows):
    pts=[r for r in rows if r['desc']=='More options' and r['enabled'] and r['click']
         and not r['check'] and r['role'].endswith('ImageView')]
    require(len(pts)==1 and (frame.width,frame.height)==(480,800),'no unique overflow')
    l,t,r,b=pts[0]['rect']
    require(400<=l<r<=480 and 24<=t<b<=100 and 25<r-l<=64,'unexpected overflow geometry')
    x,y=(l+r)//2,(t+b)//2
    rgb=np.frombuffer(frame.rgb,np.uint8).reshape(800,480,3)
    mask=rgb[y-14:y+14,x-14:x+14].min(axis=2)>160
    spans=np.flatnonzero(np.diff(np.pad(mask.any(axis=1).astype(np.int8),1))).reshape(-1,2)
    require(len(spans)==3 and all(1<=z-a<=6 for a,z in spans) and
            1<mask.any(axis=0).sum()<=6,'overflow icon not grounded')
    return dict(action="tap",x=norm(x,480),y=norm(y,800))


def main():
    require(os.environ.get('GITHUB_ACTIONS')=='true' and
            os.environ['GITHUB_REF']=='refs/heads/codex/field4-ci-20261230','wrong host')
    for key,activity in [('android','com.android.settings/.Settings'),
                         ('clock','org.fossify.clock/.activities.SplashActivity')]:
        phone=Android('emulator-5554',activity.split('/')[0])
        require(phone.shell("getprop","ro.kernel.qemu").strip()=='1','not emulator')
        phone.shell("am","start","-W","-n",activity)
        time.sleep(4)
        def record(name):
            f=phone.screenshot()
            Path('expedition/'+name+'.png').write_bytes(f.png())
            nodes=snapshot(phone)
            Path('expedition/'+name+'.json').write_text(json.dumps(nodes))
            print(name,len(nodes['nodes']))
            return f,nodes['nodes']
        f,rows=record(key)
        if key=='clock':
            act=overflow(f,rows)
            a=phone.screenshot()
            for _ in range(6):
                b=phone.screenshot()
                if a==b:break
                a=b
            else:raise RuntimeError("unstable pair")
            require(a==b and act==overflow(b,rows),'unstable icon')
            phone.act(b,act)
            time.sleep(2)
            # Diagnostic only. Android attributes popup focus to a window token.
            # Do not send another input and do not capture another application's UI.
            windows=phone.shell('dumpsys','window','windows')
            for line in windows.splitlines():
                if any(s in line for s in ('mCurrentFocus=', 'PopupWindow:', 'mOwnerUid=', 'mFocusedApp=')):
                    print(line[:240])
            print(phone.shell('pm','list','packages','-U','org.fossify.clock').strip())
            print([s.strip()[:200] for s in phone.shell('dumpsys','activity','activities').splitlines()
                   if 'mResumedActivity' in s])
            data=read_native(phone)
            Path('expedition/overflow.json').write_text(json.dumps(data))


if __name__=='__main__':main()
