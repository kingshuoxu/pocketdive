"""Conservative, fixture-only repair of geometrically impossible Han segmentations.

No operator goal, candidate dictionary, model output or app catalog can enter
these functions. All coordinates remain in the independently captured image.
"""
from __future__ import annotations
import re
from locator import label_key, ocr_labels
from ocr_rows import _engine, _predict
from ocr_fallback import _HAN

def _pair(ink,np):
    """Two adjacent physical cells with a real blank central gutter."""
    h,w=ink.shape
    if not 1.8<=w/h<=2.2:return
    cols=np.flatnonzero(ink.any(axis=0))
    if len(cols)<4 or cols[0] or cols[-1]!=w-1:return
    gaps=[(int(a)+1,int(b)) for a,b in zip(cols,cols[1:]) if b-a>=3 and abs((b+a)/2-w/2)<.16*h]
    if len(gaps)!=1:return
    end,start=gaps[0]
    if not .72*h<=min(end,w-start)<=max(end,w-start)<=1.12*h or start-end>.30*h:return
    if any(not .09<cell.mean()<.72 or cell.any(axis=1).mean()<.7
           for cell in (ink[:,:end],ink[:,start:])):return
    return end,start

def _literal(img,target,cv2,np,*,pads=(1,2,3)):
    """Every crop must agree on the full literal. No confidence pooling."""
    engine=_engine()
    if not engine:return False
    h,w=img.shape[:2]
    crops=[]
    for pad in pads:
        im=cv2.copyMakeBorder(img,pad,pad,pad,pad,cv2.BORDER_CONSTANT,value=(255,255,255))
        crops.append(cv2.resize(im,(round(48*im.shape[1]/im.shape[0]),48)))
    readings=list(_predict(engine,crops,np))
    return len(readings)==3 and all(v==target and score>=98 for v,score in readings)

def _broken_stack(row,box,gutter):
    # Both full-width weak glyph proposals occupy vertical halves of ONE
    # cell. There is no evidence for an alternate character in the other cell.
    x,y,w,h=box
    _,start=gutter
    if (len(row)!=2 or any(t["confidence"]>=50 or not re.fullmatch(_HAN,t["text"]) or
        len(t['text'])!=1 or t.get("readback_only") or t.get("veto_labels") for t in row)
        or not any(t['confidence']==0 for t in row)):return False
    (a,b,c,d),(u,v,r,s)=sorted((t["box"] for t in row),key=lambda q:q[1])
    return (abs(a-x-start)<=1 and abs(u-a)<=1 and abs(a+c-x-w)<=1 and abs(u+r-x-w)<=1
            and abs(b-y)<=1 and abs(v+s-y-h)<=1 and 0<=v-b-d<=2
            and .3*h<=min(d,s)<=max(d,s)<=.65*h)

def split_control(frame,rgb,box,raw,old,others,read,norm,cv2,np,confirm):
    x,y,w,h=box
    if not (18<=h<=44 and .25*frame.height>=h and y>.16*frame.height):return
    image=rgb[y:y+h,x:x+w]
    gutter=_pair(image[:,:,1]<153,np)
    if not gutter or not all(_broken_stack(row,box,gutter) for row in (raw,old)):return
    confirmed=confirm(frame,rgb,box,read,cv2,np,False)
    if not confirmed:return
    text,score=confirmed
    if len(text)!=2 or score<98 or not re.fullmatch(_HAN,text):return
    end,start=gutter
    if not (_literal(image,text,cv2,np) and _literal(image[:,:end],text[0],cv2,np)
            and _literal(image[:,start:],text[1],cv2,np)):return
    veto={text,*(label_key(t["text"]) for t in raw+old),*(t.text for t in ocr_labels(raw)),
          *(t.text for t in ocr_labels(old))}
    if (any(t.text in veto for t in ocr_labels(others)) or
        any(label_key(t["text"]) in veto or veto.intersection(t.get('veto_labels',())) for t in others)):
        raise RuntimeError("ambiguous secondary Han reading")
    return dict(text=text,confidence=score,box=list(box),word_number=1,line=["cell-pair",str(y)],
                center=[norm(x+w/2,frame.width),norm(y+h/2,frame.height)])

def broken_value(frame,rgb,box,raw,text,read,cv2,np):
    # A pair of weak overlapping boxes both occupy the first cell with
    # none in the second. No complete prior field or value may be replaced.
    if text.count('=')!=1 or len(raw)!=4:return False
    key,value=text.split('=')
    if len(value)!=2 or not re.fullmatch(_HAN,value):return False
    first,eq,a,b=sorted(raw,key=lambda t:t['box'][0])
    if (first['text']!=key or eq['text']!='=' or not all(len(t['text'])==1 and
            re.fullmatch(_HAN,t['text']) and t['confidence']<20 for t in (a,b))
            or min(a['confidence'],b['confidence'])!=0):return False
    x,y,w,h=box
    ink=rgb[y:y+h,x:x+w,1]<153
    col=np.flatnonzero(ink.any(axis=0))
    gaps=np.flatnonzero(np.diff(col)>.24*h)
    if len(gaps)!=2:return False
    s=int(col[gaps[1]+1])
    cuts=_pair(ink[:,s:],np)
    if not cuts:return False
    end,start=cuts
    ax,ay,aw,ah=a['box']
    bx,by,bw,bh=b['box']
    if (abs(ax-x-s)>1 or not end-1<=ax+aw-x-s<=start or bx<ax or bx+bw>ax+aw or
        max(ay,by)>=min(ay+ah,by+bh) or max(ah,bh)>.65*h or
        not x+col[gaps[0]]<eq['box'][0]<x+s):return False
    if not _literal(rgb[y:y+h,x+s:x+w],value,cv2,np):return False
    for pad in (round(h*.12),round(h*.20)):
        clip=rgb[y-pad:y+h+pad,x+s-pad:x+w+pad]
        words=read(type(frame)(clip.shape[1],clip.shape[0],clip.tobytes()),"chi_sim",psm=7)
        if (not words or label_key(" ".join(t['text'] for t in words))!=value
                or min(t['confidence'] for t in words)<80):return False
    return True


def _raw_pair(frame, rgb, box, text, read, cv2, *, heading):
    """Two page segmentations, plus a second scale for an absent control."""
    x, y, w, h = box
    if heading:
        checks = ((.28, 7, 1), (.34, 13, 1))
    else:
        checks = ((.12, 7, 1), (.12, 13, 1), (.12, 13, 2))
    scores = []
    for fraction, mode, scale in checks:
        p = round(h*fraction)
        if min(x, y, frame.width-x-w, frame.height-y-h) < p:
            return
        clip = rgb[y-p:y+h+p, x-p:x+w+p]
        outside = clip[:, :, 1] < 153
        outside[p:p+h, p:p+w] = False
        if outside.any():
            return
        if scale != 1:
            clip = cv2.resize(clip, None, fx=scale, fy=scale, interpolation=cv2.INTER_CUBIC)
        row = read(type(frame)(clip.shape[1], clip.shape[0], clip.tobytes()), "chi_sim", psm=mode)
        if not row or len(row)>2 or len({tuple(t["line"]) for t in row}) != 1:
            return
        left = min(t["box"][0] for t in row)/scale
        right = max(t["box"][0]+t["box"][2] for t in row)/scale
        score = min(t["confidence"] for t in row)
        if (max(abs(left-p), abs(right-p-w)) > .20*h or score < 80 or
                label_key(" ".join(t["text"] for t in row)) != text):
            return
        scores.append(score)
    return min(scores)


def _thin_artifact(tokens, box, text, gutter):
    """An apparent tall vertical bar is really a wide, shallow overlay."""
    if len(tokens) != 3 or len(text) != 2:
        return False
    x, y, w, h = box
    bar, left, right = sorted(tokens, key=lambda t: t["box"][3])
    if left["box"][0] > right["box"][0]:
        left, right = right, left
    a, b, c, d = bar["box"]
    return (bar["text"] == "|" and c > w/2 and d < .35*h and abs(b-y) < .15*h
            and a <= x and a+c > x+gutter[1] and left["text"] == text[0]
            and len(right["text"]) == 1 and re.fullmatch(_HAN, right["text"]) is not None
            and left["confidence"] < 50 and right["confidence"] == 0
            and all(abs(t["box"][0]-start) <= 1 and abs(t["box"][2]-width) <= 1
                    and t["box"][3] >= .8*h for t, start, width in
                    ((left, x, gutter[0]), (right, x+gutter[1], w-gutter[1]))))


def isolated_pair(frame, rgb, box, raw, old, others, read, norm, cv2, np, *, heading):
    """Opt-in Android only. Recheck a missing two-cell button or a damaged title."""
    from ocr_rows import read_rows
    x, y, w, h = box
    if not 18 <= h <= 44:
        return
    image = rgb[y:y+h, x:x+w]
    gutter = _pair(image[:, :, 1] < 153, np)
    if not gutter:
        return
    if not heading:
        # An entirely blank surround and exactly one text band inside a
        # complete white button, bounded above and below by a darker canvas.
        if raw or old or h > 28 or y < .19*frame.height or y+2*h >= frame.height:
            return
        lo, hi = round(.08*frame.width), round(.92*frame.width)
        if x < lo or x+w > hi or y < h:
            return
        region = rgb[y-h:y+2*h, lo:hi]
        # One antialiased edge pixel may fall outside the dark-ink box.
        outside = (region != 255).any(axis=2)
        outside[h-1:2*h+1, max(0,x-lo-1):x+w-lo+1] = False
        if outside.any():
            return
        center = y+h//2
        if (center-2*h < 0 or center+2*h >= frame.height or
                any((rgb[j, lo:hi, 1] >= 250).any() for j in (center-2*h, center+2*h))):
            return
    near = read_rows(rgb, [box], re.compile(_HAN), cv2, np, padding=(.20,.24)).get(0)
    far = read_rows(rgb, [box], re.compile(_HAN), cv2, np, padding=(.27,.32)).get(0)
    if not near or not far or near[0]!=far[0] or min(near[1],far[1])<98:
        return
    text = near[0]
    if len(text)!=2 or (heading and not all(_thin_artifact(ts, box, text, gutter) for ts in (raw,old))):
        return
    end, start = gutter
    pads = tuple(round(h*f) for f in (.12,.16,.20)) if heading else (1,2,3)
    if len(set(pads))!=3 or not (_literal(image[:,:end], text[0], cv2, np, pads=pads)
            and _literal(image[:,start:], text[1], cv2, np, pads=pads)):
        return
    if not heading and not _literal(image, text, cv2, np):
        return
    score = _raw_pair(frame, rgb, box, text, read, cv2, heading=heading)
    if score is None:
        return
    if (any(t.text==text for t in ocr_labels(others)) or
            any(label_key(t["text"])==text or text in t.get("veto_labels",()) for t in others)):
        raise RuntimeError("ambiguous isolated Han reading")
    return dict(text=text, confidence=min(score,near[1],far[1]), box=list(box), word_number=1,
                line=["isolated-pair", str(y)], center=[norm(x+w/2,frame.width),norm(y+h/2,frame.height)])
