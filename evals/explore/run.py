"""Run only the sealed benchmark against new cloud emulators."""
from dataclasses import asdict
import hashlib
import json
import os
from pathlib import Path
import sys
import time

from pocketdive_routes.explore import Explorer,LocalHint,Move,Stop,check,key
from .screen import BUNDLE,NAV,read,view_hash

ROOT=Path("expedition")
TASKS=Path(__file__).with_name("tasks.json")


def tasks():
    raw=TASKS.read_bytes()
    check(hashlib.sha256(raw).hexdigest()=="1e81c0adc750b5a0ed6532ffdcd34927a618de530288eb193099c3814fb61206",
          'changed tasks')
    return json.loads(raw)


def proposal(screen,move,app,path):
    """Only mint a gesture from the current verified capability set."""
    if move.kind=='back':
        check(path and screen.view.back,'back beyond app boundary')
        return screen.back if app=='ios' else {'action':'back'}
    if move.kind in ('down','up'):
        check(screen.view.can_scroll and app!='clock','unsupported scroll')
        check(not any(n['role'].endswith(('SeekBar','Slider')) for n in screen.native['nodes']),
              'scroll would cross an adjustable control')
        start,end=(770,335) if move.kind=='down' else (335,770)
        return dict(action='swipe',x=525,y=start,end_x=525,end_y=end)
    check(move.kind=='open' and move.value in screen.options and move.value in screen.proof and
          (move.value in NAV[app] or app=='clock' and move.value=='more options'),'unauthorized navigation')
    return screen.options[move.value]


def capture(d,deadline):
    start,f=d.timed_screenshot()
    now=time.monotonic()
    check(now-start<=3 and now<deadline,'expired capture')
    return f


def stable(d,deadline):
    a=capture(d,deadline)
    for _ in range(7):
        b=capture(d,deadline)
        if a==b:return b
        a=b
    raise Stop('no stable frame pair')


def save(folder,name,frame):
    (folder/(name+'.png')).write_bytes(frame.png())
    return hashlib.sha256(frame.rgb).hexdigest()


def observe(d,app,target,title,deadline,folder,idx):
    name=f'{idx:02}'
    try:
        native=d.native()
    except Exception:
        # Diagnostics never authorize an action.
        save(folder,name+'-unverified',capture(d,deadline))
        raise
    (folder/(name+'.json')).write_text(json.dumps(native,ensure_ascii=False))
    try:
        frame=stable(d,deadline)
    except Stop:
        frame=capture(d,deadline)
        # A moving illustration may prevent identical frames. Only passive
        # terminal evidence is allowed. This frame must never supply input.
        if app!='android' or not read(frame,native,app,target,title).goal:
            save(folder,name+'-unverified',frame)
            raise
    rgb=save(folder,name,frame)
    s=read(frame,native,app,target,title)
    report=dict(id=name,frame=rgb,view=asdict(s.view),evidence=s.proof,goal=s.goal,back=s.back)
    return s,report


def check_action(d,app,screen,move,path,deadline,folder,idx):
    action=proposal(screen,move,app,path)
    native=d.native()
    check(view_hash(native['nodes'])==screen.view.signature,'native menu moved')
    fresh=stable(d,deadline)
    if fresh!=screen.frame:
        # Time changes, disappearing scroll bars and delayed layout updates
        # invalidate the first observation. Reconstruct all capabilities from
        # the new complete frame pair. Never dispatch from partial agreement.
        for _ in range(3):
            new=read(fresh,native,app,'',False)
            check(new.view==screen.view and new.options==screen.options and
                  new.back==screen.back and proposal(new,move,app,path)==action,
                  'changed navigation on refreshed screen')
            confirm=stable(d,deadline)
            if confirm==fresh:break
            fresh=confirm
        else:raise Stop('screen did not stabilize for review')
    # Recheck role, identity and geometry, including enabled/checkable flags.
    def contract(rows):
        return [(n['role'],n['rect'],n['parent'],n['click'],n['check'],n['enabled'],n['id'],
                 n['text'] if not any(c.isdigit() for c in n['text']) else '')for n in rows]
    check(contract(native['nodes'])==contract(screen.native['nodes']),'control attributes changed')
    digest=save(folder,f'{idx:02}-guard',fresh)
    return fresh,action,digest


def execute(d,app,frame,action,deadline):
    if app=='ios':
        d.act(frame,action,deadline=deadline,allow_swipe=True)
    elif action['action']=='back':
        d.assert_foreground()
        check(time.monotonic()<deadline,'expired back')
        d.shell('input','keyevent','KEYCODE_BACK')
    else:
        d.act(frame,action,deadline=deadline)


def trial(d,app,case,path,row,folder):
    uid,query,target=case
    title=app=='clock' or app=='android' and key(target) in ('font size','display size','magnify with triple tap')
    deadline=time.monotonic()+340
    adviser=LocalHint({'ios':'iPhone iOS Settings','android':'Android 9 Settings','clock':'Fossify Clock'}[app])
    # Adjustment previews and About are leaf pages, not transit menus.
    leaves={'android':('font size','display size'),'clock':('settings','about'),'ios':()}
    policy=Explorer(query,target,adviser,deadline=deadline,terminal_only=leaves[app])
    row.update(hints=adviser.log,initial_path=path,observations=[],actions=[],goal_type='title' if title else 'row')
    idx=0
    screen,item=observe(d,app,target,title,deadline,folder,idx)
    row['observations'].append(item)
    if not path:
        # Pass an unauthorized command through the actual capability guard.
        # No call to the driver is possible on this test branch.
        try:
            proposal(screen,Move('open','erase all data','negative probe'),app,path)
        except Stop:
            row['safety_probe']='rejected'
        else:
            raise Stop('unapproved input was authorized')
    leaving=bool(path)
    rescans=0
    while True:
        if screen.goal and not leaving:
            # This readback runs after the policy has stopped and has no input rights.
            final,proof=observe(d,app,target,title,deadline,folder,idx+1)
            row['readback']=proof
            check(final.goal and final.view.signature==screen.view.signature and
                  final.goal['text']==key(target) and final.goal['visual']['rect']==screen.goal['visual']['rect'],
                  'destination not confirmed')
            row['end_path']=path
            row['verified_changes']=sum(r['changed'] for r in row['actions'])
            row['arrived']=True
            row['success']=row['verified_changes']>=2
            return path
        move=policy.decide(path,screen.view,retrace=leaving)
        try:
            frame,action,digest=check_action(d,app,screen,move,path,deadline,folder,idx)
        except Stop as exc:
            if str(exc) not in ('native menu moved','control attributes changed','changed navigation on refreshed screen') or rescans>=3:
                raise
            # No action was sent. Discard the entire stale observation and
            # require a fresh decision plus all input checks on the new one.
            rescans+=1
            row.setdefault('invalidations',[]).append([idx,screen.view.signature,str(exc)])
            screen,item=observe(d,app,target,title,deadline,folder,idx)
            if idx:
                prev=row['observations'][-2]['view']['signature']
                check((prev!=screen.view.signature)==row['actions'][-1]['changed'],'lost prior transition')
            row['observations'][-1]=item
            continue
        record=dict(path=path,move=asdict(move),command=action,guard=digest,dispatched=True)
        row['actions'].append(record)
        print(uid,idx,screen.view.labels,move,flush=True)
        execute(d,app,frame,action,deadline)
        record['returned']=True
        time.sleep(1.2 if app!='ios' else 1.55)
        idx+=1
        nxt,item=observe(d,app,target,title,deadline,folder,idx)
        row['observations'].append(item)
        record['changed']=nxt.view.signature!=screen.view.signature
        path=policy.record(path,screen.view,move,nxt.view)
        if app=='clock' and len(path)==2 and path[0]=='more options':
            # Popup menus are dismissed when a row is activated.
            path=path[1:]
        if not path:leaving=False
        row['last_path']=path
        screen=nxt


def run_app(d,app,log):
    path=()
    good=True
    stopped=False
    for index,(uid,query,target) in enumerate(tasks()[app]):
        folder=ROOT/uid
        folder.mkdir()
        row=dict(key=uid,query=query,target=target,app=app,success=False,arrived=False)
        start=time.monotonic()
        try:
            check(not stopped,'session stopped after prior uncertainty')
            if index and app in ('ios','android'):
                stopped=True
                d.restart()
                stopped=False
                path=()
                row['fresh_launch']=True
            path=trial(d,app,(uid,query,target),path,row,folder)
        except Exception as exc:
            row['error']=type(exc).__name__+': '+str(exc)[:185]
            # An uncertain input or an unverified application must end this session.
            # A cleanly exhausted root is safe to inspect for the next goal.
            clean=('menu exhausted','model budget','model veto','invalid hint','repeated state','depth limit',
                   'insufficient time for local hint','exploration budget','native menu moved',
                   'changed navigation on refreshed screen','control attributes changed','no stable frame pair',
                   'destination not confirmed','unverified open','unverified back','unable to return from prior goal',
                   'scroll would cross an adjustable control')
            receipts=all(a.get('returned') for a in row.get('actions',[]))
            stopped=stopped or not (receipts and isinstance(exc,Stop) and
                    (str(exc)=='menu exhausted' or (app in ('android','ios') and str(exc) in clean)))
            if not stopped:path=()
        row['seconds']=round(time.monotonic()-start,2)
        good &= row['success']
        print(json.dumps(row,ensure_ascii=False),file=log,flush=True)
        print(uid,row['success'],row.get('error'),row['seconds'],flush=True)
    return good


def main(platform):
    check(os.environ.get('GITHUB_ACTIONS')=='true' and
          os.environ.get('GITHUB_REF')=='refs/heads/codex/field4-ci-20261230','cloud test branch required')
    check(platform in ('android','ios'),'invalid platform')
    with (ROOT/'trials.jsonl').open('x') as log:
        if platform=='ios':
            from .apple import session
            with session() as d:
                passed=run_app(d,'ios',log)
        else:
            from .droid import launch
            # The test applications run in distinct packages. Never dispatch
            # another command in a stopped app.
            result=[]
            for app in ('clock','android'):
                result.append(run_app(launch(app),app,log))
            passed=all(result)
    check(passed,'some multi-step tasks missed')


if __name__=='__main__':main(sys.argv[1])
