"""Read-only resegmentation of a physically impossible pair of nested boxes.

The test fixture has isolated, dark-on-light, two-cell rows. This path is
never called for the standard recognizer or to promote a tappable control.
"""
import re

from locator import label_key, ocr_labels
from ocr_fallback import _bands, _canonical
from .cells import _literal, _pair, _raw_pair
from .rows import _equals, _row, _state


def nested_pair(tokens, x, y, w, h):
    # A single Han box spans *both* glyphs, and the second is much too
    # tall, starts in the rightmost third and overlaps the first.
    if len(tokens) != 2 or any(not re.fullmatch(r"[\u3400-\u9fff]", t["text"]) or
                               t.get("readback_only") or t.get("veto_labels") for t in tokens):
        return False
    a, b, c, d = tokens[0]["box"]
    u, v, r, s = tokens[1]["box"]
    return (max(abs(a-x), abs(b-y), abs(c-w), abs(d-h)) <= 1
            and x+.65*w <= u < x+.85*w and v < y and v+s > y+h
            and s > 1.4*h and .4*h <= r <= h and abs(u+r-x-w) <= .2*h)


def resegment(frame, primary, read, norm):
    import cv2
    import numpy as np
    if len(primary) >= 100:
        return
    rgb = np.frombuffer(frame.rgb, dtype=np.uint8).reshape(frame.height, frame.width, 3)
    boxes = _bands(rgb, np)
    if not (3 <= len(boxes) <= 5 and boxes[0][1]+boxes[0][3] < .25*frame.height):
        return
    # This must be a panel of literal relations, never a button list.
    if any(not _equals(rgb[y:y+h,x:x+w,1] < 153, np) for x,y,w,h in boxes[1:]):
        return
    for box in boxes[1:]:
        x,y,w,h = box
        if not 18 <= h <= 32:
            continue
        row = sorted((t for t in primary if y <= t["box"][1]+t["box"][3]/2 < y+h),
                     key=lambda t:t["box"][0])
        if (len(row) != 5 or row[2]["text"] != "=" or row[2]["confidence"] < 80
                or max(t["confidence"] for t in row[:2]) >= 80):
            continue
        ink = rgb[y:y+h,x:x+w,1] < 153
        cols = np.flatnonzero(ink.any(axis=0))
        first, last = np.flatnonzero(np.diff(cols) > .24*h)
        k, v = int(cols[first])+1, int(cols[last+1])
        if not (nested_pair(row[:2], x,y,k,h) and nested_pair(row[-2:], x+v,y,w-v,h)
                and x+k < row[2]["box"][0] < x+v):
            continue
        whole = _state(frame,rgb,box,cv2,np)
        if not whole or whole[1] < 98 or not re.fullmatch(
                r"[\u3400-\u9fff]{2}=[\u3400-\u9fff]{2}", whole[0]):
            continue
        text, confidence = whole
        key, value = text.split("=")
        if row[3]["text"] != value[0]:
            continue
        for start, width, target in ((x,k,key), (x+v,w-v,value)):
            img = rgb[y:y+h,start:start+width]
            cuts = _pair(img[:,:,1] < 153, np)
            if not (cuts and _literal(img,target,cv2,np)
                    and _literal(img[:,:cuts[0]],target[0],cv2,np)
                    and _literal(img[:,cuts[1]:],target[1],cv2,np)):
                return
        if not _raw_pair(frame,rgb,(x+v,y,w-v,h),value,read,cv2,heading=False):
            continue
        for mode, frac in ((7, .20), (13, .24)):
            p = round(h*frac)
            crop = rgb[y-p:y+h+p,x-p:x+w+p]
            ts = read(type(frame)(crop.shape[1],crop.shape[0],crop.tobytes()),"chi_sim",psm=mode)
            if not ts or _row(ts) != text or len({tuple(t['line']) for t in ts}) != 1:
                return
        other = [t for t in primary if t not in row]
        blocked = {text,key,value,_row(row),*(t.text for t in ocr_labels(row)),
                   *(label_key(t["text"]) for t in row)}
        if any(_canonical(t.text).split("=")[0] in blocked for t in ocr_labels(other)):
            raise RuntimeError("duplicate nested row")
        replacement = dict(text=text, confidence=confidence, box=list(box),
                           center=[norm(x+w/2,frame.width),norm(y+h/2,frame.height)],
                           line=["nested-state",str(y)], word_number=1, readback_only=True,
                           veto_labels=sorted(blocked))
        return other, replacement


def recognize_panel(frame, tokens, read, norm, recognize):
    fix = resegment(frame, tokens, read, norm)
    if not fix:
        return recognize(frame,tokens,read,norm)
    other, replacement = fix
    words = recognize(frame,other+[replacement],read,norm)
    x,y,w,h = replacement["box"]
    row = [t for t in words if y <= t["box"][1]+t["box"][3]/2 < y+h]
    if len(row)!=1 or _row(row)!=replacement["text"] or row[0]["confidence"]<80:
        raise RuntimeError("nested row not independently confirmed")
    rest = [t for t in words if t not in row]
    key = replacement["text"].split("=")[0]
    if any(_canonical(t.text).split("=")[0] == key for t in ocr_labels(rest)):
        raise RuntimeError("ambiguous nested row")
    return sorted([*rest,replacement],key=lambda t:(t["box"][1],t["box"][0]))
