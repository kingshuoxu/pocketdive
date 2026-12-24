"""Local-only explicit text goals in a disposable native form fixture.

OCR identifies the requested on-screen label. Native geometry and exact
field values corroborate the action and completion. No model/vision request,
literal logging, clearing a field, or repeating an uncertain dispatch.
"""
from dataclasses import dataclass
import re
import subprocess
import time
import uuid
import xml.etree.ElementTree as ET

from locator import label_key, ocr_labels
from pocket_dive import IOSTestDevice, InputFrameChanged, codec_agrees, norm, ocr

class TextStop(RuntimeError):
    pass


def compile_text_goal(goal):
    # Total consumption. The literal is deliberately not normalized.
    parts=goal.split(";")
    if len(parts)<2 or len(parts)>4 or parts[-1].strip().casefold()!="save":
        raise TextStop("unsupported-text-goal")
    result={}
    for part in parts[:-1]:
        m=re.fullmatch(r'\s*type "([A-Za-z0-9]+(?: [A-Za-z0-9]+)*)" into ([A-Za-z][A-Za-z0-9 ]{0,23})\s*',part,re.I|re.ASCII)
        if not m or len(m[1])>64:
            raise TextStop("unsupported-text-goal")
        name=label_key(m[2])
        if name in result:
            raise TextStop("duplicate-text-target")
        result[name]=m[1]
    return result


@dataclass(frozen=True)
class Box:
    x1:int
    y1:int
    x2:int
    y2:int

    def has(self,x,y):
        return self.x1<=x<=self.x2 and self.y1<=y<=self.y2

    def center(self):
        return (self.x1+self.x2)//2,(self.y1+self.y2)//2


@dataclass(frozen=True)
class Field:
    id:str
    value:str
    label:Box
    control:Box


@dataclass(frozen=True)
class Form:
    nonce:str
    fields:dict
    focus:str
    writes:int
    save:Box

    def values(self):
        return {k:f.value for k,f in self.fields.items()}


def parse_form(xml,ios,width,height):
    if not 0<width<height:
        raise TextStop("invalid-form-geometry")
    nodes=list(ET.fromstring(xml).iter())
    if not ios:
        nodes=[n for n in nodes if n.attrib.get("package")=="com.example.pocketdive"]
    attr="name" if ios else "content-desc"
    def names(n): return n.attrib.get(attr,"")
    def unique(identifier):
        rows=[n for n in nodes if names(n)==identifier]
        if len(rows)!=1: raise TextStop("ambiguous-native-control")
        return rows[0]
    def box(n):
        if ios:
            try: x,y,w,h=(int(n.attrib[k]) for k in ("x","y","width","height"))
            except (KeyError,ValueError): raise TextStop("invalid-form-geometry") from None
            x2,y2=x+w,y+h
            if n.attrib.get("visible")!="true" or n.attrib.get("enabled")!="true":
                raise TextStop("native-control-not-visible")
        else:
            m=re.fullmatch(r"\[(\d+),(\d+)\]\[(\d+),(\d+)\]",n.attrib.get("bounds",""))
            if not m or n.attrib.get("enabled")!="true": raise TextStop("invalid-form-geometry")
            x,y,x2,y2=map(int,m.groups())
        if not 0<=x<x2<=width or not 0<=y<y2<=height: raise TextStop("invalid-form-geometry")
        return Box(norm(x,width),norm(y,height),norm(x2-1,width),norm(y2-1,height))
    if ios:
        matches=[m for n in nodes if (m:=re.fullmatch(r"text-receipt-([a-f0-9]{32})",names(n)))]
        if len(matches)!=1: raise TextStop("invalid-form-receipt")
        nonce=matches[0][1]
        receipt=re.fullmatch(r"TEXT WRITES (\d+)",unique("text-receipt-"+nonce).attrib.get("label",""))
        focus=re.fullmatch(r"FOCUS (.+)",unique("text-focus-"+nonce).attrib.get("label",""))
    else:
        matches=[m for n in nodes if (m:=re.fullmatch(r"TEXT RECEIPT ([a-f0-9]{32}) (\d+)",names(n)))]
        if len(matches)!=1: raise TextStop("invalid-form-receipt")
        nonce=matches[0][1]
        receipt=re.fullmatch(r"TEXT WRITES (\d+)","TEXT WRITES "+matches[0][2])
        f=[m for n in nodes if (m:=re.fullmatch(r"TEXT FOCUS "+nonce+r" (.+)",names(n)))]
        focus=f[0] if len(f)==1 else None
    if receipt is None or focus is None: raise TextStop("invalid-form-receipt")
    focused=label_key(focus[1])
    fields={}
    for n in nodes:
        m=re.fullmatch(r"text-field-([A-Za-z][A-Za-z0-9 ]{0,23})-"+nonce,names(n))
        if not m: continue
        name=label_key(m[1])
        if name in fields or name in ("save","none"): raise TextStop("ambiguous-native-control")
        if (ios and n.tag!="XCUIElementTypeTextField") or (not ios and n.attrib.get("class")!="android.widget.EditText"):
            raise TextStop("not-native-text-field")
        label=unique("text-label-"+m[1]+"-"+nonce)
        if label_key(label.attrib.get("label" if ios else "text",""))!=name:
            raise TextStop("field-label-mismatch")
        a,b=box(label),box(n)
        if not 0<=b.y1-a.y2<=120 or min(a.x2,b.x2)<=max(a.x1,b.x1):
            raise TextStop("field-label-geometry-mismatch")
        if not ios and (n.attrib.get("focused")=="true")!=(focused==name):
            raise TextStop("native-focus-mismatch")
        fields[name]=Field(names(n),n.attrib.get("value" if ios else "text",""),a,b)
    all_editable=[n for n in nodes if (n.tag=="XCUIElementTypeTextField" if ios else n.attrib.get("class")=="android.widget.EditText")]
    if len(fields)!=2 or len(fields)!=len(all_editable) or focused not in (*fields,"none"):
        raise TextStop("invalid-native-form")
    # Distinct native controls may not overlap.
    for i,a in enumerate(fields.values()):
        for b in list(fields.values())[i+1:]:
            if min(a.control.x2,b.control.x2)>max(a.control.x1,b.control.x1) and min(a.control.y2,b.control.y2)>max(a.control.y1,b.control.y1):
                raise TextStop("overlapping-native-fields")
    save=unique("text-save-"+nonce)
    if label_key(save.attrib.get("label" if ios else "text",""))!="save":
        raise TextStop("save-label-mismatch")
    return Form(nonce,fields,focused,int(receipt[1]),box(save))


def visible_label(text,box,video_items,native_items):
    v=[p for p in video_items if p[0]==text]
    n=[p for p in native_items if p[0]==text]
    return (len(v)==len(n)==1 and box.has(*v[0][1:]) and box.has(*n[0][1:])
            and abs(v[0][1]-n[0][1])<=12 and abs(v[0][2]-n[0][2])<=12)


def labels(frame,lang):
    out=[]
    for line in ocr_labels(ocr(frame,lang)):
        if line.confidence>=80:
            x,y=line.center(lambda a,b:(norm(a,frame.width),norm(b,frame.height)))
            out.append((line.text,x,y))
    return out


class TextIO:
    def __init__(self,device,source,lang,end):
        self.device,self.source,self.lang,self.end=device,source,lang,end
        self.ios=isinstance(device,IOSTestDevice)

    def deadline(self):
        if time.monotonic()>=self.end: raise TextStop("text-deadline")

    def native(self):
        self.deadline()
        self.device.assert_foreground()
        if self.ios:
            rect=self.device.request("/window/rect")
            if rect.get("x")!=0 or rect.get("y")!=0: raise TextStop("invalid-form-geometry")
            width,height=rect["width"],rect["height"]
            xml=self.device.request("/source",timeout=30,cap=8_000_000)
        else:
            width,height=self.device.dimensions()
            path="/sdcard/pocket-text-agent-"+uuid.uuid4().hex+".xml"
            self.device.shell("uiautomator","dump",path,timeout=45)
            try: xml=self.device.shell("cat",path,timeout=10)
            finally: self.device.shell("rm",path,timeout=10)
        self.device.assert_foreground()
        return parse_form(xml,self.ios,width,height)

    def observe(self):
        # Bounded observation retries only, never replay an input.
        for _ in range(3):
            self.deadline()
            form=self.native()
            if hasattr(self.source,"between_steps"): self.source.between_steps()
            _,at,frame=self.source.next(self.source.seq,15)
            if frame is None or time.monotonic()-at>3: continue
            still=self.device.screenshot()
            if not codec_agrees(frame,still): continue
            v,n=labels(frame,self.lang),labels(still,self.lang)
            return form,still,v,n
        raise TextStop("fresh-form-not-corroborated")

    def click(self,form,still,key):
        # Re-observation is permitted only before dispatch, for example
        # when a keyboard cursor blinks. The independent form must remain
        # exact; uncertain delivery is not eligible for this loop.
        initial=form
        for _ in range(3):
            self.deadline()
            box=form.save if key=="save" else form.fields[key].control
            if self.device.screenshot()==still:
                x,y=box.center()
                action={"action":"tap","x":x,"y":y}
                try:
                    if self.ios: self.device.act(still,action,deadline=self.end)
                    else: self.device.act(still,action)
                    return
                except InputFrameChanged:
                    pass
            form,still,v,n=self.observe()
            label=form.save if key=="save" else form.fields[key].label
            if form!=initial or not visible_label(key,label,v,n):
                raise TextStop("form-changed-before-click")
        raise TextStop("form-changed-before-click")

    def type(self,form,key,literal):
        self.deadline()
        # Re-read exact native focus and all values just before input.
        current=self.native()
        if current!=form or current.focus!=key or current.fields[key].value:
            raise TextStop("form-changed-before-type")
        self.device.assert_foreground()
        if self.ios:
            values=self.device.request("/elements",{"using":"accessibility id","value":form.fields[key].id},timeout=30)
            if not isinstance(values,list) or len(values)!=1: raise TextStop("ambiguous-native-control")
            eid=values[0].get("element-6066-11e4-a52e-4f735466cecf","")
            if not re.fullmatch(r"[A-Za-z0-9-]+",eid): raise TextStop("ambiguous-native-control")
            self.deadline()
            self.device.assert_foreground()
            self.device.request("/element/"+eid+"/value",{"text":literal},timeout=45)
        else:
            self.deadline()
            self.device.shell("input","text",literal.replace(" ","%s"),timeout=15)


def execute_text(goal,io,budget,authorized):
    # Only fixed reason codes are logged; never format literal, OCR, native
    # values, or underlying exception strings into the result.
    actions=typed=saved=0
    try:
        plan=compile_text_goal(goal)
        if budget<2*len(plan)+1: raise TextStop("text-budget")
        if not authorized: return {"completed":False,"reason":"text-authorization-required","steps":0,"input_dispatches":0,"save_dispatches":0}
        form,still,v,n=io.observe()
        nonce=form.nonce
        before=form.values()
        if form.writes!=0 or form.focus!="none": raise TextStop("not-fresh-form")
        # Atomic preflight: refuse any unknown, ambiguous or occupied field
        # before moving focus or typing the first field.
        for key in plan:
            if key not in form.fields: raise TextStop("unknown-field")
            if form.fields[key].value: raise TextStop("occupied-field")
            if not visible_label(key,form.fields[key].label,v,n): raise TextStop("ambiguous-visual-field")
        if not visible_label("save",form.save,v,n): raise TextStop("ambiguous-save")
        expected=dict(before)
        for key,literal in plan.items():
            if form.nonce!=nonce or form.values()!=expected or form.writes!=0:
                raise TextStop("state-changed-before-focus")
            if not visible_label(key,form.fields[key].label,v,n): raise TextStop("ambiguous-visual-field")
            actions+=1
            io.click(form,still,key)
            form,still,v,n=io.observe()
            if form.nonce!=nonce or form.focus!=key or form.values()!=expected or form.writes!=0:
                raise TextStop("focus-not-confirmed")
            if not visible_label(key,form.fields[key].label,v,n): raise TextStop("ambiguous-visual-field")
            typed+=1; actions+=1
            io.type(form,key,literal)
            expected[key]=literal
            form,still,v,n=io.observe()
            if form.nonce!=nonce or form.focus!=key or form.values()!=expected or form.writes!=0:
                raise TextStop("exact-text-not-confirmed")
        if not visible_label("save",form.save,v,n): raise TextStop("ambiguous-save")
        saved+=1; actions+=1
        io.click(form,still,"save")
        form,_,_,_=io.observe()
        if form.nonce!=nonce or form.writes!=1 or form.values()!=expected:
            raise TextStop("save-not-confirmed")
        return {"completed":True,"steps":actions,"input_dispatches":typed,"save_dispatches":saved,
                "completion_evidence":"native-text-readback"}
    except TextStop as error:
        reason=str(error) # All TextStop instances in this module are fixed codes.
    except (RuntimeError,ValueError,OSError,KeyError,TypeError,IndexError,subprocess.SubprocessError,ET.ParseError):
        reason="text-operation-unverified"
    return {"completed":False,"reason":reason,"steps":actions,"input_dispatches":typed,"save_dispatches":saved}
