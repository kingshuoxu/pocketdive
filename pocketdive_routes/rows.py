"""Opt-in, pixel-only fallback for isolated noninteractive rows in a single-panel fixture.

The whole line must be reproducible. Never use a requested field, target value,
route or application tree to resolve an OCR disagreement.
"""
import os
import re

from locator import label_key, ocr_labels
from ocr_fallback import _bands, _canonical, _COMPLETE, _HAN, _read_only_heading
from ocr_rows import _engine, _predict, read_rows


def _state(frame,rgb,box,cv2,np):
    # A real equals sign often sits between unusually wide word spaces. The
    # regular label reader excludes those spaces to guard adjacent buttons.
    # This path only accepts read-only full statements, never button labels.
    engine=_engine()
    if engine is None:return
    x,y,w,h=box
    if not 3.8<=w/h<=14 or min(x,y,frame.width-x-w,frame.height-y-h)<.35*h:return
    crops=[]
    for margin in sorted({max(1,round(h*p)) for p in (.04,.08,.12,.16,.20,.26,.32)}):
        img=rgb[y-margin:y+h+margin,x-margin:x+w+margin]
        outside=img[:,:,1]<153
        outside[margin:margin+h,margin:margin+w]=False
        if outside.any():return
        width=round(48*img.shape[1]/img.shape[0])
        crops.append(cv2.resize(img,(width,48)))
    reads=list(_predict(engine,crops,np))
    scores=[v for _,v in reads if v>=80]
    if len(scores)<4 or sum(v>=90 for v in scores)<2 or len({t for t,_ in reads})!=1:return
    return reads[0][0],min(scores)



def _row(tokens):
    return _canonical(label_key(" ".join(t["text"] for t in sorted(tokens,key=lambda t:t["box"][0]))))


def compatible(row,text):
    # Complete alternate statements and nonzero contradictory values veto replacement.
    current=_row(row)
    if current==text or not row:
        return True
    if text in current or any(t.get("readback_only") or t.get("veto_labels") for t in row):
        return False
    if "=" in current or ":" in current:
        if "=" not in text or current.count("=")!=1 or ":" in current:
            return False
        old=current.split("=")[1]
        if old and old!=text.split("=")[1]:
            return False
    if any(t.confidence>=80 and t.text not in text for t in ocr_labels(row)):
        return False
    if all(t["confidence"]>=80 for t in row):
        return False
    cursor=0
    for t in sorted(row,key=lambda w:w['box'][0]):
        if t["confidence"]>=80:
            part=label_key(t["text"])
            pos=text.find(part,cursor)
            if pos<0:return False
            cursor=pos+len(part)
    return True


def _equals(ink,np,*,gap=.24):
    # Exactly two separated, overlapping horizontal strokes, with Han ink on both sides.
    cols=np.flatnonzero(ink.any(axis=0))
    gaps=np.flatnonzero(np.diff(cols)>gap*ink.shape[0])
    if len(gaps)!=2:return False
    eq=ink[:,cols[gaps[0]+1]:cols[gaps[1]]+1]
    if not .3*ink.shape[0]<=eq.shape[1]<=.85*ink.shape[0]:return False
    occupied=eq.any(axis=1)
    edges=np.flatnonzero(np.diff(np.pad(occupied.astype("int8"),1)))
    return len(edges)==4 and all(eq[a:b].any(axis=0).mean()>=.85 for a,b in edges.reshape(-1,2))


def _confirmed(frame,rgb,box,read,cv2,np,state):
    x,y,w,h=box
    if not (14<=h<=96 and 1.6<=w/h<=13):return
    ink=rgb[y:y+h,x:x+w,1]<153
    if not .05<ink.mean()<.68:return
    if state!=_equals(ink,np):return
    # Two disjoint pairs of margins. A second pair cannot erase disagreement.
    near=_state(frame,rgb,box,cv2,np) if state else read_rows(rgb,[box],_COMPLETE,cv2,np,padding=(.08,.14,.19,.22)).get(0)
    if not near:return
    text,conf=near
    if state:
        if not re.fullmatch(r"[\u3400-\u9fff]{2,6}=[\u3400-\u9fff]{2,6}",text):return
    elif not (2<=len(text)<=8 and re.fullmatch(_HAN,text)):return
    if not .84<=w/h/len(text)<=1.23:return
    far=near if state else read_rows(rgb,[box],_COMPLETE,cv2,np,padding=(.26,.31,.36,.42,.5)).get(0)
    if not far or far[0]!=text or (not state and min(conf,far[1])<90):return
    # Original pixels, no interpolation. Additional independent segmentation must
    # reproduce the entire literal row. Never join competing partial hypotheses.
    agreed=0
    modes=((.20,7),(.25,7),(.30,7),(.40,6))
    if not state and os.environ.get("PD_FIELD4_PIXEL_CELLS")=="1":
        modes+=((.20,13),)
    for fraction,mode in modes:
        margin=round(fraction*h)
        if min(x,y,rgb.shape[0]-y-h,rgb.shape[1]-x-w)<margin:return
        clip=rgb[y-margin:y+h+margin,x-margin:x+w+margin]
        outside=clip[:,:,1]<153
        outside[margin:margin+h,margin:margin+w]=False
        if outside.any():return
        tokens=read(type(frame)(clip.shape[1],clip.shape[0],clip.tobytes()),"chi_sim",psm=mode)
        if not tokens or len(tokens)>=100:continue
        if len({tuple(t['line']) for t in tokens})!=1:continue
        if _row(tokens)!=text:
            if all(t["confidence"]>=80 for t in tokens):return
            continue
        if (abs(min(t["box"][0] for t in tokens)-margin)>.22*h or
            abs(max(t["box"][0]+t["box"][2] for t in tokens)-margin-w)>.22*h):continue
        agreed+=1
        if agreed==2:
            return text,min(conf,far[1])


def supplement(frame,words,read,norm,primary=()):
    try:
        import numpy as np
        import cv2
    except ImportError:
        return words
    rgb=np.frombuffer(frame.rgb,dtype=np.uint8).reshape(frame.height,frame.width,3)
    boxes=_bands(rgb,np)
    if not 2<=len(boxes)<=5 or boxes[0][1]+boxes[0][3]>.25*frame.height:return words
    cells=os.environ.get("PD_FIELD4_PIXEL_CELLS")=="1"
    if cells:
        from pocketdive_routes.cells import split_control,broken_value,isolated_pair
    ios=os.environ.get("PD_FIELD4_IOS_ROWS")=="1"
    out=list(words)
    for index,box in enumerate(boxes):
        x,y,w,h=box
        # _bands ignores a scanline with just one dark pixel. Retain the
        # actual extremities before testing for a blank surrounding margin.
        if x<2 or y<2:continue
        yy,xx=np.where(rgb[y-2:y+h+2,x-2:x+w+2,1]<153)
        if not len(xx):continue
        box=(x-2+int(xx.min()),y-2+int(yy.min()),int(xx.max()-xx.min()+1),int(yy.max()-yy.min()+1))
        x,y,w,h=box
        old=[t for t in out if y<=t["box"][1]+t["box"][3]/2<y+h]
        if any(t.get('readback_only') or t.get('veto_labels') or t['box'][0]<x-.25*h
               or t['box'][0]+t['box'][2]>x+w+.25*h for t in old):continue
        initial=[t for t in primary if y<=t["box"][1]+t["box"][3]/2<y+h]
        if cells and len(boxes)>=3 and (
                (index==0 and len(initial)==len(old)==3 and boxes[1][1]>=y+2*h)
                or (index>0 and not initial and not old)):
            others=[t for t in out if t not in old]
            extra=isolated_pair(frame,rgb,box,initial,old,others,read,norm,cv2,np,heading=index==0)
            if extra:
                if index==0:
                    prior=list(ocr_labels(old))+list(ocr_labels(initial))
                    out=_read_only_heading(frame,box,prior,old,others,extra["text"],extra["confidence"],norm)
                else:
                    out=others+[extra]
                continue
        if cells and index>0 and len(boxes)>=3 and len(initial)==len(old)==2:
            others=[t for t in out if t not in old]
            restored=split_control(frame,rgb,box,initial,old,others,read,norm,cv2,np,_confirmed)
            if restored:
                out=others+[restored]
                continue
        if index==0:
            if (len(boxes)<3 or boxes[1][1]<y+2*h or
                any(t.confidence>=80 for t in ocr_labels(old))):continue
        else:
            if old and all(t['confidence']>=80 for t in old) and '=' in _row(old):continue
            ink=rgb[y:y+h,x:x+w,1]<153
            standard=_equals(ink,np)
            if not standard and not (ios and _equals(ink,np,gap=.34)):continue
        proposal=_confirmed(frame,rgb,box,read,cv2,np,index!=0) if index==0 or standard else None
        if not proposal or not (compatible(old,proposal[0]) and compatible(initial,proposal[0])):
            if ios:
                from .ios_rows import corroborate
                proposal=corroborate(frame,rgb,box,(old,initial),index!=0,read,cv2,np)
                if not proposal:continue
            elif not (proposal and cells and index>0 and _row(old)==_row(initial) and
                      broken_value(frame,rgb,box,initial,proposal[0],read,cv2,np)):continue
        text,confidence=proposal
        others=[t for t in out if t not in old]
        prior=list(ocr_labels(old))+list(ocr_labels(initial))
        if index==0:
            out=_read_only_heading(frame,box,prior,old,others,text,confidence,norm)
        else:
            key=text.split('=')[0]
            if any(label_key(t['text'])==key or _canonical(label_key(t['text'])).startswith(key+'=')
                   for t in others):raise RuntimeError("ambiguous state row")
            blocked={text,key,*(label_key(t['text']) for t in old),*(t.text for t in prior)}
            if ios:
                blocked.update([_row(old),_row(initial),*(label_key(t['text']) for t in initial)])
            others.append(dict(text=text,box=list(box),confidence=confidence,readback_only=True,
                          veto_labels=sorted(blocked),line=['verified-state',str(index)],word_number=1,
                          center=[norm(x+w/2,frame.width),norm(y+h/2,frame.height)]))
            out=others
    return sorted(out,key=lambda t:(t['box'][1],t['box'][0]))
