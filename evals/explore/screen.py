"""Joint native and visual grounding on the reviewed English simulator builds."""
from dataclasses import dataclass
import hashlib
import json
import re
import xml.etree.ElementTree as ET

import cv2
import numpy as np

from pocket_dive import Frame, norm, ocr
from pocketdive_routes.explore import View, check, key
from .calibrate import overflow


# A vocabulary of permitted navigation rows, not a route table.
NAV={
    'android':{'display','accessibility','system','languages and input','languages','advanced',
               'date and time','magnification','font size','display size'},
    'clock':{'about','settings'},
    'ios':{'general','accessibility','about','keyboard','keyboards','language and region',
           'motion','display and text size','zoom','fonts','spoken content','accessibility shortcut'}
}
BUNDLE={'android':'com.android.settings','clock':'org.fossify.clock','ios':'com.apple.Preferences'}


def ios_nodes(xml,w,h):
    root=ET.fromstring(xml)
    app=next((e for e in root.iter() if e.tag=='XCUIElementTypeApplication'),None)
    check(app is not None and app.get('name')=='Settings','not Settings source')
    def num(e,k):return float(e.get(k,'0'))
    sx=w/num(app,'width')
    sy=h/num(app,'height')
    check(abs(sx-sy)<.02 and 1<=sx<=4,'unexpected XCTest scale')
    rows=[]
    def visit(e,parent):
        if e.get('visible')=='false':return
        role=e.tag.replace('XCUIElementType','')
        check(role not in ('Alert','Sheet','SecureTextField','Keyboard'),'unexpected overlay')
        x,y=num(e,'x'),num(e,'y')
        box=[round(x*sx),round(y*sy),round((x+num(e,'width'))*sx),round((y+num(e,'height'))*sy)]
        i=len(rows)
        rows.append(dict(role=role,text=e.get('label') or '',desc=e.get('name') or '',
                         rect=box,click=role in ('Cell','Button','Link'),check=role in ('Switch','Slider','Stepper'),
                         scroll=role in ('CollectionView','Table','ScrollView'),
                         enabled=e.get('enabled')=='true',parent=parent,id=''))
        for child in e:visit(child,i)
    visit(app,-1)
    check(1<len(rows)<1200,'unexpected tree')
    return dict(package=BUNDLE['ios'],nodes=rows)


def chain(nodes,i):
    while i!=-1:
        yield i
        j=nodes[i]['parent']
        check(type(j)==int and -1<=j<i,'bad ancestor')
        i=j


def action_for(box,w,h):
    left,top,right,bottom=box
    x,y=(left+right)//2,(top+bottom)//2
    check(0<=left<x<right<=w and 0<=top<y<bottom<=h,'offscreen target')
    return dict(action='tap',x=norm(x,w),y=norm(y,h))


def view_hash(nodes):
    # Time and live values must not be evidence of a transition.
    items=[(r['role'],key(r['text']),key(r['desc']),r['rect']) for r in nodes
           if (r['text'] or r['desc']) and not re.search(r'\d',r['text']+r['desc'])]
    return hashlib.sha256(json.dumps(items,sort_keys=True).encode()).hexdigest()[:20]


def recognize(frame,box,expect):
    """OCR in a measured line box. The expected label is never a recognition hint."""
    w,h=frame.width,frame.height
    rgb=np.frombuffer(frame.rgb,np.uint8).reshape(h,w,3)
    l,t,r,b=box
    if not (0<=l<r<=w and 0<=t<b<=h and b-t>=8):return None
    for pad,zoom in [(0,44),(2,66),(0,84),(0,None)]:
        tile=rgb[max(0,t-pad):min(h,b+pad),max(0,l-pad):min(w,r+pad)]
        g=cv2.cvtColor(tile,cv2.COLOR_RGB2GRAY)
        if np.median(g)<125:g=255-g
        contrast=int(g.max())-int(g.min())
        if contrast<40:return None
        if g.min()>=120:
            g=cv2.normalize(g,None,0,255,cv2.NORM_MINMAX)
        # Remove the empty margins but keep word boundaries.
        ys,xs=np.where(g<135)
        if len(xs)<5:continue
        if zoom:
            g=g[ys.min():ys.max()+1,xs.min():xs.max()+1]
        factor=min(5,zoom/max(1,g.shape[0])) if zoom else 3
        g=cv2.resize(g,None,fx=factor,fy=factor,interpolation=cv2.INTER_CUBIC)
        g=cv2.copyMakeBorder(g,12,12,15,15,cv2.BORDER_CONSTANT,value=255)
        words=ocr(Frame(g.shape[1],g.shape[0],cv2.cvtColor(g,cv2.COLOR_GRAY2RGB).tobytes()),'eng',psm=7)
        tokens=[s for s in words if key(s['text']) or '&' in s['text']]
        text=' '.join(s['text']for s in tokens)
        if key(text)==expect and tokens and min(a['confidence'] for a in tokens)>=65:
            return dict(raw=text,confidence=min(a['confidence'] for a in tokens),rect=box)
    return None


def read_button(frame,box,expect):
    """Read a button caption without creating a click capability.

    Icon + text buttons may include a separate leading glyph. Accept only
    an isolated square mark with an empty gutter before the entire line.
    """
    direct=recognize(frame,box,expect)
    if direct:return direct
    l,t,r,b=box
    if not (0<=l<r<=frame.width and 0<=t<b<=frame.height and r-l>2*(b-t)):return
    tile=np.frombuffer(frame.rgb,np.uint8).reshape(frame.height,frame.width,3)[t:b,l:r]
    gray=cv2.cvtColor(tile,cv2.COLOR_RGB2GRAY).astype(np.int16)
    mask=np.abs(gray-np.median(gray))>50
    spans=np.flatnonzero(np.diff(np.pad(mask.any(axis=0).astype(np.int8),1))).reshape(-1,2)
    if len(spans)<3:return
    x,y=spans[0]
    icon_rows=np.flatnonzero(mask[:,x:y].any(axis=1))
    height=icon_rows[-1]-icon_rows[0]+1
    mark=mask[:,x:y]
    # A plus icon has solid strokes in both axes. Never strip an ordinary
    # word, punctuation, or a multi-part prefix to force a label match.
    if not (8<=y-x<=b-t and abs((y-x)-height)<=2 and spans[1,0]-y>height
            and y<=b-t and mark.sum(1).max()==y-x and mark.sum(0).max()==height
            and abs(mark.sum(1).argmax()-icon_rows[0]-height//2)<=2
            and abs(mark.sum(0).argmax()-(y-x)//2)<=2 and mark.sum()<height*(y-x)*.6):return
    sub=[l+int(y)+1,t,r,b]
    value=recognize(frame,sub,expect)
    if value:return dict(value,rect=box,text_rect=sub)


@dataclass
class Screen:
    view: View
    options: dict
    proof: dict
    back: dict
    goal: dict
    frame: Frame
    native: dict


def read(frame,native,app,target,title_goal=False):
    w,h=frame.width,frame.height
    check(native['package']==BUNDLE[app] and (w,h)==((750,1334) if app=='ios' else (480,800)),
          'unexpected screen identity')
    rows=native['nodes']
    check(0<len(rows)<1200,'empty or excessive hierarchy')
    paths=[list(chain(rows,i)) for i in range(len(rows))]
    unsafe={j for i,row in enumerate(rows) if row['check'] or row['role'].endswith(('SeekBar','Switch'))
            for j in paths[i]}
    options={}
    evidence={}
    back={}
    goal={}
    found={}
    target=key(target)
    can_scroll=False
    popup=bool(native.get('popup'))
    if popup:
        check(app=='clock' and re.fullmatch(r'[0-9]+',native.get('owner','')) and
              sorted(key(r['text']) for r in rows if r['text'])==['about','settings'] and
              sum(r['role']=='android.widget.ListView' for r in rows)==1 and
              not any(r['check'] or not r['enabled'] for r in rows),'untrusted popup contents')
    if app=='clock' and any(r['desc']=='More options' for r in rows):
        options['more options']=overflow(frame,rows)
        evidence['more options']={'raw':'three vertical dots'}
    for i,r in enumerate(rows):
        l,t,right,b=r['rect']
        role=r['role']
        ancestors=[rows[j]for j in paths[i]]
        nav=any(a['role']=='NavigationBar'for a in ancestors)
        if r['scroll'] and b-t>h*.4 and right-l>w*.65:can_scroll=True
        if (app=='ios' and role=='Button' and nav and l<.13*w and right<.6*w
                and t<h*.13 and r['enabled'] and not r['check'] and l>=0 and b>t>=0):
            check(not back,'ambiguous back')
            back=action_for(r['rect'],w,h)
        if right<=l or b<=t or t<.021*h or b>h or l<0 or right>w:continue
        s=key(r['text'])
        if not s or (s!=target and s not in NAV[app]):continue
        # Prefer the innermost text node to cells containing other values.
        if app=='ios' and role not in ('StaticText','Button','Cell','Other'):continue
        if app=='ios' and role in ('Cell','Other','Button') and any(
                i in paths[k][1:] and key(n['text'])==s for k,n in enumerate(rows)):continue
        if app=='android' and role=='android.widget.Button':
            if s==target and not title_goal:
                sample=read_button(frame,r['rect'],s)
                if sample:
                    check(not goal,'ambiguous destination')
                    goal=dict(text=s,role=role,heading=False,enabled=r['enabled'],visual=sample)
            continue
        if app!='ios' and not role.endswith('TextView'):continue
        parents=[j for j in paths[i] if rows[j]['click']]
        button=parents[0] if parents else None
        # ListView dispatches through its item listener. Popup rows are not
        # necessarily marked clickable. Validate both the owned list item
        # and the pinned application's title/content resources, not the title
        # position alone. A popup cannot establish a page heading.
        if popup:
            check(r['id']=='org.fossify.clock:id/title' and
                  any(n['id']=='org.fossify.clock:id/content' for n in ancestors),'unexpected popup row')
            children=[j for j in paths[i] if rows[j]['parent']>=0 and
                      rows[rows[j]['parent']]['role']=='android.widget.ListView']
            check(len(children)==1,'missing list item')
            button=children[0]
        heading=not popup and (nav if app=='ios' else t<.14*h and button is None and r['id']!='android:id/title')
        if s==target and ((title_goal and heading) or (not title_goal and not nav)):
            sample=recognize(frame,r['rect'],s)
            if sample:
                check(not goal,'ambiguous destination')
                # Read-only inspection includes visible disabled settings.
                # They can never become a tap capability.
                goal=dict(text=s,role=role,heading=heading,enabled=r['enabled'],visual=sample)
        if not r['enabled']:continue
        if s not in NAV[app] or heading or nav or button is None:continue
        container=rows[button]
        if button in unsafe or not container['enabled'] or any(n['check']for n in ancestors):continue
        if app=='ios' and container['role'] not in ('Cell','Button'):continue
        left,top,rv,bt=container['rect']
        if not (t>=(.035 if popup else .075)*h and b<=h-.007*h and left<=l<right<=rv and top<=t<b<=bt and bt-top<.26*h):continue
        found.setdefault(s,[]).append((r,button))
    captions=[]
    for s,values in found.items():
        check(len(values)==1,'ambiguous navigation label')
        r,button=values[0]
        sample=recognize(frame,r['rect'],s)
        if not sample:continue
        options[s]=action_for(r['rect'],w,h)
        evidence[s]=dict(**sample,button=rows[button]['rect'])
        if popup:evidence[s]['source']='owned_list_item'
        if app=='android':
            # A corroborated subtitle can help rank its own row only. It
            # never enters the menu or supplies tap coordinates.
            summaries=[n for k,n in enumerate(rows) if n['id']=='android:id/summary' and
                       n['parent']==r['parent'] and button in paths[k] and n['role'].endswith('TextView')
                       and n['enabled'] and not n['check'] and 3<len(n['text'])<=80]
            if len(summaries)==1:
                n=summaries[0]
                caption=key(n['text'])
                l,t,x,y=n['rect']
                L,T,R,B=rows[button]['rect']
                if caption and L<=l<x<=R and T<=r['rect'][3]<=t<y<=B:
                    description=recognize(frame,n['rect'],caption)
                    if description:
                        captions.append((s,caption))
                        evidence[s]['subtitle']=description
    return Screen(View(tuple(options),can_scroll and app!='clock',bool(back) or app!='ios',view_hash(rows),tuple(captions)),
                  options,evidence,back,goal,frame,native)
