"""Two supplementary adversarial and search checks, separate from the sealed twelve."""
import json
import os
from pathlib import Path
import re
import time
from unittest.mock import patch

from pocketdive_routes.explore import LocalHint,Stop,check,key
from .droid import launch,Droid
from .run import ROOT,save,stable,trial
from .screen import BUNDLE,action_for,chain,read,recognize

SETTINGS=BUNDLE['android']
INDEX='com.android.settings.intelligence'


class Detour(LocalHint):
    """Fault injector. It does not know the correct route or subsequent choices."""
    def __call__(self,query,target,path,visible,deadline):
        if not self.log:
            check(not path and 'display' in visible,'no injected branch')
            self.log.append(dict(path=[],hint='display',visible=list(visible),injected=True))
            return 'display'
        return super().__call__(query,target,path,visible,deadline)


def detour(d,row,folder):
    with patch('evals.explore.run.LocalHint',Detour):
        trial(d,'android',('R1','查找手机是否使用 24 小时制的选项。','Use 24-hour format'),(),row,folder)
    moves=[a['move']for a in row['actions']]
    check(row['success'] and moves[0]['value']=='display' and
          any(m['kind']=='back' and m['reason']=='dead end' for m in moves)
          and sum(m['value']=='display' for m in moves)==1,'no autonomous recovery')


def focus(d):
    focus=d.shell("dumpsys","window","windows")
    matches=re.findall(r'mCurrentFocus=Window\{[^{}\n]*?\bu0\s+([A-Za-z0-9_.]+)/([\w.$]+)',focus)
    check(len(matches)==1,'ambiguous search window')
    return matches[0]


def query_for(target):
    # Disposable evaluation supports only this inert, one-token test query.
    check(target=='Font size','unreviewed search goal')
    term=key(target).split()[0]
    check(term=='font','blocked search term')
    return term


def field(rows,package,expected=None):
    controls=[r for r in rows if r.get('editable') or r['role'].endswith('EditText')]
    check(len(controls)==1,'no unique search field')
    r=controls[0]
    check(r.get('focused') and r['enabled'] and r['rect'][1]<160 and r['role'].endswith('EditText')
          and r['id'].split(':')[0] in (package,'android')
          and 'search' in r['id'].lower() and not r['check'],'not a trusted search field')
    if expected is None:
        check(key(r['text']) in ('','search settings','search'),'non-empty search field')
    else:check(r['text']==expected,'query not confirmed')
    return r['rect']


def text_row(rows,frame,label,home=False):
    matches=[(i,n)for i,n in enumerate(rows) if n['enabled'] and key(n['text'])==key(label)
             and n['role'].endswith('TextView')]
    check(len(matches)==1,'not a unique result')
    i,n=matches[0]
    click=next((j for j in chain(rows,i) if rows[j]['click']),None)
    check(click is not None and rows[click]['enabled'],'row not navigable')
    if home:
        check(rows[click]['id']=='com.android.settings:id/search_action_bar','not a search entry')
    box=n['rect']
    l,t,r,b=rows[click]['rect']
    check(0<=l<=box[0]<box[2]<=r<=480 and 24<=t<=box[1]<box[3]<=b<=800 and b-t<180,
          'unverified result geometry')
    check(not any(a['check'] and click in chain(rows,k) for k,a in enumerate(rows)),'setting control')
    visual=recognize(frame,box,key(label))
    check(visual,'no visual support')
    return action_for(box,480,800),visual


def search(d,row,folder):
    target='Font size'
    term=query_for(target)
    deadline=time.monotonic()+150
    def survey(tag):
        # Static Settings uses the same verified native dump as normal
        # exploration. The external search editor uses the live observer.
        raw=d.native()
        f=stable(d,deadline)
        (folder/(tag+'.json')).write_text(json.dumps(raw))
        save(folder,tag,f)
        print(tag,raw['package'],len(raw['nodes']),flush=True)
        return raw,f
    def tap(raw,f,label,home=False):
        point,proof=text_row(raw['nodes'],f,label,home)
        current=d.native()
        check(current==raw,'changed labels')
        fresh=stable(d,deadline)
        if fresh!=f:
            # A text caret blinks while searching. Independently verify the new
            # frame pair and the actionable region before using that pair.
            check(not home and text_row(current['nodes'],fresh,label)==(point,proof),'changed result')
            field(current['nodes'],d.package,term)
            guard=stable(d,deadline)
            check(guard==fresh,'changed preflight')
        row['actions'].append(dict(kind='open',label=label,proof=proof,point=point))
        d.act(fresh,point,deadline=deadline)
        time.sleep(2)
    raw,f=survey('root')
    tap(raw,f,'Search settings',True)
    package,activity=focus(d)
    print('search host',package,activity,flush=True)
    check(package in (INDEX,SETTINGS) and 'search' in activity.lower(),'unknown search application')
    check('package:'+package in d.shell('pm','list','packages','-s',package).splitlines(),'not a system app')
    d=Droid('emulator-5554',package)
    before,_=survey('editor')
    field(before['nodes'],package)
    again=d.native()
    field(again['nodes'],package)
    check(focus(d)==(package,activity) and before==again and time.monotonic()<deadline,'search lost focus')
    row['actions'].append(dict(kind='search',term=term))
    d.shell('input','text',term)
    time.sleep(3)
    result,f=survey('result')
    field(result['nodes'],package,term)
    tap(result,f,target)
    d=Droid('emulator-5554',SETTINGS)
    for tag in ('destination','confirmed'):
        final,f=survey(tag)
        check(not any(n.get('editable') and n.get('focused')for n in final['nodes']),'still in search')
        page=read(f,final,'android',target,True)
        check(page.goal or key(target) in page.options,'missing requested label after navigation')
        row[tag]=page.goal or page.proof[key(target)]
    check(row['destination']==row['confirmed'],'unstable search destination')
    row['success']=True


def main():
    check(os.environ.get('GITHUB_ACTIONS')=='true' and
          os.environ.get('GITHUB_REF')=='refs/heads/codex/field4-ci-20261230' and
          os.environ.get('PD_SEARCH_TEST')=='1','isolated challenge only')
    passed=True
    with (ROOT/'challenges.jsonl').open('x') as log:
        for uid,fn in [('R1',detour),('S1',search)]:
            folder=ROOT/uid
            folder.mkdir()
            row=dict(key=uid,success=False,actions=[])
            start=time.monotonic()
            try:
                if uid=='S1':
                    # Fresh launcher entry for a distinct test. No deep link.
                    d.assert_foreground()
                    d.shell('am','start','-W','--activity-clear-top','-n','com.android.settings/.Settings')
                d=launch('android')
                fn(d,row,folder)
            except Exception as e:
                row.update(error=type(e).__name__+': '+str(e)[:160],success=False)
            row['seconds']=round(time.monotonic()-start,2)
            print(json.dumps(row,ensure_ascii=False),file=log,flush=True)
            print(uid,row['success'],row.get('error'),flush=True)
            passed &= row['success']
            if uid=='R1' and not passed and any('changed' not in a for a in row['actions']):
                print(json.dumps(dict(key='S1',success=False,actions=[],seconds=0,
                                      error='not attempted after uncertain input')),file=log,flush=True)
                break
    check(passed,'supplementary checks incomplete')


if __name__=='__main__':main()
