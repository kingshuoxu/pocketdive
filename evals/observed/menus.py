"""Read-only transfer probes. Only candidate text, never the expected answer, reaches the ranker."""
import json
from hashlib import sha256
from pathlib import Path
import re
import time

import cv2
import numpy as np

from autonomous import Candidate, LocalPlanner, SafeStop
from goal_language import unsafe_navigation
from locator import label_key, ocr_labels
from model_actions import _INSTRUCTION
from pocket_dive import Frame, norm, ocr
from selective import _MUTATION


def tasks(panel):
    data = Path(__file__).with_name("tasks.json").read_bytes()
    if sha256(data).hexdigest() != "a4d2d9b264bd15251683d297be13fc42ebe7146da5263f0a64a65b3c6c702110":
        raise ValueError("changed inspection topics")
    return [(key+"-"+lang,topic,answer) for key,en,zh,answer in json.loads(data)[panel]
            for lang,topic in (("en",en),("zh",zh))]


def require(condition, reason):
    if not condition:
        raise SafeStop(reason)


def rank(topic, options, arm, port):
    # Use the existing lexical/advisory ranker in isolation. Never grant the
    # full execution controller authority over a non-fixture package.
    require(arm in ("rules","advisory") and port in (8080,8149), "unknown trial")
    require(2 <= len(options) <= 24 and len(set(options)) == len(options), "ambiguous menu")
    require(all(s == label_key(s) and re.fullmatch(r"[a-z][a-z &-]{1,49}",s)
                and not unsafe_navigation(s) and not _INSTRUCTION.search(s)
                and not _MUTATION.search(s) for s in options), "invalid category")
    planner = LocalPlanner(f"http://127.0.0.1:{port}/v1", None if arm=="rules" else "local-qwen",
                           max_calls=1,selection_policy=arm)
    planner.criteria = {"topic":label_key(topic)}
    planner.actions.deadline = time.monotonic()+45
    # Positions below are *only* abstract order for the ranking interface.
    # They are not returned and can never be used as gesture positions.
    entries = [Candidate(i+1,s,500,150+30*i) for i,s in enumerate(options)]
    menu = [Candidate(0,"navigation",500,100),*entries]
    result, reason = planner.actions._entry(planner,menu,entries)
    require(result in entries and planner.calls <= int(arm=="advisory") and not planner.vision_calls,
            "untrusted ranker output")
    return dict(choice=result.text,reason=reason,calls=planner.calls,usage=planner.usage)


def _tab_label(crop):
    lum = crop.max(axis=2).astype(float)
    bg = np.median(lum)
    contrast = np.abs(lum-bg)
    require(contrast.max() >= 35, "unreadable tab contrast")
    ink = np.clip(255-contrast*255/contrast.max(),0,255).astype(np.uint8)
    labels = []
    for scale in (4,6):
        img = cv2.resize(ink,None,fx=scale,fy=scale,interpolation=cv2.INTER_CUBIC)
        rgb = cv2.cvtColor(img,cv2.COLOR_GRAY2RGB)
        frame = Frame(rgb.shape[1],rgb.shape[0],rgb.tobytes())
        words = list(ocr_labels(ocr(frame,"eng",psm=7)))
        require(len(words)==1 and words[0].confidence>=80, "low confidence tab")
        labels.append(words[0].text)
    require(labels[0]==labels[1],"tab readings disagree")
    return labels[0]


def tabs(frame):
    """Four evenly spaced captions at the bottom of a portrait page."""
    w,h = frame.width,frame.height
    require(h>w and w%4==0 and w>=320, "unsupported geometry")
    rgb = np.frombuffer(frame.rgb,np.uint8).reshape(h,w,3)
    # Locate the last band of ink dynamically, independent of time readout.
    footer=rgb[-round(.10*h):]
    delta=np.abs(footer.astype(np.int16)-np.median(footer,axis=1,keepdims=True))
    active=(delta.max(axis=2)>18).sum(axis=1)>=2
    spans=np.flatnonzero(np.diff(np.pad(active.astype(np.int8),1))).reshape(-1,2)
    require(len(spans)>=2, "missing icon or text row")
    a,b=map(int,spans[-1])
    pad=round(.5*(b-a))
    require(.007*h<=b-a<=.027*h and a-pad>=spans[-2,1] and b+pad<=len(footer),
            "crowded or truncated tab bar")
    labels=[]
    for slot in range(4):
        left,right=w*slot//4,w*(slot+1)//4
        crop=footer[a-pad:b+pad,left:right]
        ink=delta[a:b,left:right].max(axis=2)>18
        xs=np.flatnonzero(ink.any(axis=0))
        require(len(xs)>3 and xs.min()>.05*crop.shape[1] and xs.max()<.95*crop.shape[1] and
                abs((xs.min()+xs.max()+1)/2-crop.shape[1]/2)<.09*crop.shape[1], "unverified tab")
        text=_tab_label(crop)
        labels.append((text,(left+right)//2,h-len(footer)+(a+b)//2))
    require(len({r[0] for r in labels})==4, "duplicate tabs")
    return labels
