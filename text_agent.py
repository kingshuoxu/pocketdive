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


def caret_only_change(previous,current,focused,target):
    """Reuse OCR only across a thin, localized change INSIDE the focused
    field and OUTSIDE the next control. The hardware guard still checks
    the entire newly captured frame for exact equality against an independently
    corroborated full-frame reference before dispatch.
    """
    if previous==current: return True
    if focused is None or (previous.width,previous.height)!=(current.width,current.height): return False
    w,h=previous.width,previous.height
    x1,y1,x2,y2=w,h,-1,-1
    for y in range(h):
        start=y*w*3; end=start+w*3
        left,right=previous.rgb[start:end],current.rgb[start:end]
        if left==right: continue
        first=next(i for i,(a,b) in enumerate(zip(left,right)) if a!=b)//3
        last=(len(left)-1-next(i for i,(a,b) in enumerate(zip(reversed(left),reversed(right))) if a!=b))//3
        x1=min(x1,first); x2=max(x2,last); y1=min(y1,y); y2=max(y2,y)
        if (x2-x1)*999>8*w or (y2-y1)*999>60*h: return False
    if x2<0: return False
    a,b,c,d=norm(x1,w),norm(y1,h),norm(x2,w),norm(y2,h)
    return (focused.has(a,b) and focused.has(c,d)
            and (c<target.x1 or a>target.x2 or d<target.y1 or b>target.y2))


def read_error_kind(error):
    if isinstance(error,subprocess.TimeoutExpired): return "read-timeout"
    if isinstance(error,subprocess.CalledProcessError): return "read-command-failed"
    if isinstance(error,ET.ParseError): return "read-xml-invalid"
    if isinstance(error,TimeoutError): return "read-timeout"
    if isinstance(error,OSError): return "read-transport"
    # These fixed messages are emitted by the local frame adapters only.
    if isinstance(error,RuntimeError) and str(error) in ("no fresh MJPEG frame","no fresh video frame","no fresh frame"):
        return "read-stream-stalled"
    return None


class TextIO:
    def __init__(self,device,source,lang,end):
        self.device,self.source,self.lang,self.end=device,source,lang,end
        self.ios=isinstance(device,IOSTestDevice)
        self.diagnostics={}

    def deadline(self):
        if time.monotonic()>=self.end: raise TextStop("text-deadline")

    def note(self,kind):
        self.diagnostics[kind]=self.diagnostics.get(kind,0)+1

    def read(self,fn):
        # Retry only known read-only transport/parse failures, not changed
        # foreground, semantic form errors or ANY input operation.
        for attempt in range(3):
            self.deadline()
            try: return fn()
            except (RuntimeError,OSError,subprocess.SubprocessError,ET.ParseError) as error:
                kind=read_error_kind(error)
                if kind is None: raise
                self.note(kind)
                if attempt==2: raise TextStop("read-observation-exhausted") from None
                time.sleep(.15)

    def native(self):
        return self.read(self._native)

    def _native(self):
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

    def pair(self):
        for _ in range(3):
            self.deadline()
            self.device.assert_foreground()
            if hasattr(self.source,"between_steps"): self.source.between_steps()
            _,at,frame=self.source.next(self.source.seq,min(15,max(.1,self.end-time.monotonic())))
            if frame is None or time.monotonic()-at>3:
                self.note("stale-video")
                continue
            still=self.device.screenshot()
            if not codec_agrees(frame,still):
                self.note("codec-mismatch")
                continue
            return frame,still
        raise TextStop("fresh-form-not-corroborated")

    def observe(self):
        form=self.native()
        frame,still=self.read(self.pair)
        v,n=self.read(lambda:(labels(frame,self.lang),labels(still,self.lang)))
        return form,still,v,n

    def confirm_ios_save(self,nonce,expected):
        """Confirm the one completed save. Never re-enter the dispatch path."""
        for attempt in range(2):
            stage="receipt"
            try:
                self.deadline()
                form=self.native()
                if form.nonce!=nonce or form.writes!=1 or form.values()!=expected:
                    raise TextStop("save-not-confirmed")
                # No next target needs OCR. Require the same full native
                # form on both sides of a fresh video/screenshot pair.
                stage="pair"
                self.read(self.pair)
                stage="readback"
                if self.native()!=form:
                    raise TextStop("save-not-confirmed")
                self.deadline()
                self.note("ios-save-confirmed")
                return form
            except TextStop as error:
                if str(error)!="read-observation-exhausted":
                    raise
                self.note("ios-save-read-exhausted-"+stage)
                if attempt:
                    raise
                self.deadline()
                self.note("ios-save-recheck")
                time.sleep(.4)

    def _ios_field(self,field):
        self.deadline()
        values=self.device.request("/elements",{"using":"accessibility id","value":field.id},timeout=30)
        if not isinstance(values,list) or len(values)!=1 or not isinstance(values[0],dict):
            raise TextStop("ambiguous-native-control")
        eid=values[0].get("element-6066-11e4-a52e-4f735466cecf")
        if not isinstance(eid,str) or not re.fullmatch(r"[A-Za-z0-9-]+",eid):
            raise TextStop("ambiguous-native-control")
        return "/element/"+eid

    def _ios_focus_target(self,form,key):
        """Bind the corroborated field to a unique, hittable native element."""
        if self.device.bundle!="com.example.pocketdive.iosfixture":
            raise TextStop("unexpected-text-app")
        for attempt in range(5):
            if attempt: time.sleep(.15)
            if self.native()!=form:
                raise TextStop("native-form-changed-before-click")
            element=self.read(lambda:self._ios_field(form.fields[key]))
            hit=self.read(lambda:self.device.request(element+"/attribute/hittable"))
            if hit is True or hit in ("true","1"): return element
            if hit is not False and hit not in ("false","0"):
                raise TextStop("invalid-hittable-response")
            self.note("ios-not-hittable")
        raise TextStop("field-not-hittable")

    def wait_for_focus(self,before,key):
        """Only poll the existing tap. Never re-focus or type on ambiguous delivery."""
        previous=before.focus
        for attempt in range(6):
            if attempt: time.sleep(.15)
            now=self.native()
            if now.nonce!=before.nonce or now.fields!=before.fields or now.save!=before.save or now.writes!=before.writes:
                raise TextStop("form-changed-during-focus")
            if now.focus==key: return now
            # A transition can show the old responder until editingDidEnd,
            # then no responder until editingDidBegin. Never accept reversal.
            if now.focus not in ("none",previous):
                raise TextStop("unexpected-focus")
            previous=now.focus
            self.note("ios-focus-wait")
        raise TextStop("focus-not-confirmed")

    def click(self,form,still,key):
        initial=form
        reference=still
        observed=[reference]
        # Each re-observation needs a subsequent lossless guard. An iOS
        # guard failure precedes dispatch, including on the final pass.
        guard_limit=6 if self.ios else 5
        for attempt in range(guard_limit):
            self.deadline()
            box=form.save if key=="save" else form.fields[key].control
            x,y=box.center()
            action={"action":"tap","x":x,"y":y}
            # Both adapters check a fresh exact FULL screenshot after
            # geometry lookup. Do not duplicate that capture here.
            element=None
            try:
                kwargs={"deadline":self.end}
                if not self.ios: kwargs["require_exact"]=True
                alternates=tuple(item for item in observed if item!=still)
                if len(alternates)==1: kwargs["alternate_frame"]=alternates[0]
                elif alternates: kwargs["alternate_frames"]=alternates
                if self.ios and key!="save":
                    # A WDA element click targets the checked field even while
                    # the keyboard is present. It has the same exact frame guard
                    # as a viewport tap and no retry on a failed transport.
                    element=self._ios_focus_target(form,key)
                    _,_,matched=self.device.guard_input(still,action,**kwargs)
                else:
                    matched=self.device.act(still,action,**kwargs)
            except InputFrameChanged:
                # This exception is explicitly pre-dispatch, never uncertain delivery.
                pass
            else:
                if element is not None:
                    self.note("ios-focus-dispatch")
                    if form.focus=="none":
                        # Opening the keyboard is different from moving an
                        # existing responder. Use one short native press on
                        # the verified element, never a fallback tap.
                        self.note("ios-initial-press")
                        self.device.request("/execute/sync",{
                            "script":"mobile: touchAndHold",
                            "args":[{"elementId":element.rsplit("/",1)[-1],"duration":.14}]
                        },timeout=30)
                    else:
                        self.device.request(element+"/click",{},timeout=30)
                if matched is True: self.note("caret-alternate-exact-match")
                return
            self.note("pre-click-pixels-changed")
            if attempt+1==guard_limit:
                break
            form=self.native()
            if form!=initial: raise TextStop("native-form-changed-before-click")
            frame,now=self.read(self.pair)
            focused=form.fields[form.focus].control if form.focus in form.fields else None
            label=form.save if key=="save" else form.fields[key].label
            protected=Box(min(box.x1,label.x1),min(box.y1,label.y1),
                          max(box.x2,label.x2),max(box.y2,label.y2))
            resampled=False
            if self.ios and focused is not None:
                # WDA's guard and the slower paired capture can repeatedly
                # land on opposite halves of the blink. A duplicate is not
                # a new phase. Stagger at most two independent observations,
                # never storing or accepting the frame rejected by the guard.
                for delay in (.11,.27):
                    if now not in observed:
                        break
                    if self.native()!=initial:
                        raise TextStop("native-form-changed-before-click")
                    self.deadline()
                    time.sleep(delay)
                    self.note("ios-caret-resample")
                    resampled=True
                    frame,now=self.read(self.pair)
                if resampled and self.native()!=initial:
                    raise TextStop("native-form-changed-before-click")
            if caret_only_change(reference,now,focused,protected):
                # Carets may have several rendered phases. Retain only
                # actual, independently corroborated full native frames whose
                # localized difference is from the original anchored phase,
                # never a chain of tolerances. All observations are for this
                # one unchanged form and click. The hardware compares exact
                # RGB to one frame, including every pixel outside the caret.
                if not resampled and self.native()!=initial:
                    raise TextStop("native-form-changed-before-click")
                if now not in observed:
                    if resampled:
                        self.note("ios-caret-new-phase")
                    if len(observed)==4:
                        # Keep the original anchor and most recent phases.
                        observed.pop(1)
                    observed.append(now)
                self.note("caret-only-rebase")
            else:
                v,n=self.read(lambda:(labels(frame,self.lang),labels(now,self.lang)))
                if not visible_label(key,label,v,n):
                    raise TextStop("visual-anchor-changed-before-click")
                reference=now
                observed=[now]
                self.note("full-ocr-reacquired")
            still=now
        raise TextStop("pixel-freshness-exhausted-before-click")

    def type(self,form,key,literal):
        self.deadline()
        # Re-read exact native focus and all values just before input.
        current=self.native()
        if current!=form or current.focus!=key or current.fields[key].value:
            raise TextStop("form-changed-before-type")
        self.device.assert_foreground()
        if self.ios:
            element=self._ios_field(form.fields[key])
            self.deadline()
            self.device.assert_foreground()
            self.device.request(element+"/value",{"text":literal},timeout=45)
        else:
            self.deadline()
            self.device.shell("input","text",literal.replace(" ","%s"),timeout=15)


def execute_text(goal,io,budget,authorized):
    # Only fixed reason codes are logged; never format literal, OCR, native
    # values, or underlying exception strings into the result.
    actions=typed=saved=input_attempts=save_attempts=0
    phase="compile"
    try:
        plan=compile_text_goal(goal)
        if budget<2*len(plan)+1: raise TextStop("text-budget")
        if not authorized: return {"completed":False,"reason":"text-authorization-required","steps":0,"input_dispatches":0,"save_dispatches":0}
        phase="preflight"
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
            phase="focus"
            actions+=1
            io.click(form,still,key)
            phase="focus-confirm"
            focused=io.wait_for_focus(form,key) if getattr(io,"ios",False) else None
            form,still,v,n=io.observe()
            if focused is not None and form!=focused:
                raise TextStop("unstable-focus")
            if form.nonce!=nonce or form.focus!=key or form.values()!=expected or form.writes!=0:
                raise TextStop("focus-not-confirmed")
            if not visible_label(key,form.fields[key].label,v,n): raise TextStop("ambiguous-visual-field")
            if focused is not None: io.note("ios-focus-confirmed")
            phase="type"
            input_attempts+=1; actions+=1
            io.type(form,key,literal)
            typed+=1
            expected[key]=literal
            phase="type-confirm"
            form,still,v,n=io.observe()
            if form.nonce!=nonce or form.focus!=key or form.values()!=expected or form.writes!=0:
                raise TextStop("exact-text-not-confirmed")
        if not visible_label("save",form.save,v,n): raise TextStop("ambiguous-save")
        phase="save"
        save_attempts+=1; actions+=1
        io.click(form,still,"save")
        saved+=1
        phase="save-confirm"
        if getattr(io,"ios",False):
            form=io.confirm_ios_save(nonce,expected)
        else:
            form,_,_,_=io.observe()
        if form.nonce!=nonce or form.writes!=1 or form.values()!=expected:
            raise TextStop("save-not-confirmed")
        return {"completed":True,"steps":actions,"input_dispatches":typed,"save_dispatches":saved,
                "completion_evidence":"native-text-readback","input_attempts":input_attempts,"save_attempts":save_attempts,
                "read_diagnostics":getattr(io,"diagnostics",{})}
    except TextStop as error:
        reason=str(error) # All TextStop instances in this module are fixed codes.
    except (RuntimeError,ValueError,OSError,KeyError,TypeError,IndexError,subprocess.SubprocessError,ET.ParseError) as error:
        reason="text-operation-unverified"
        # No raw exception strings, commands, labels, or values.
        kinds=((TimeoutError,"timeout"),(subprocess.TimeoutExpired,"timeout"),(subprocess.CalledProcessError,"command"),
               (OSError,"transport"),(ET.ParseError,"xml"),(ValueError,"value"),(RuntimeError,"runtime"))
        error_kind=next((name for kind,name in kinds if isinstance(error,kind)),"other")
        reason+=":"+error_kind
    return {"completed":False,"reason":reason,"phase":phase,"steps":actions,"input_dispatches":typed,"save_dispatches":saved,
            "input_attempts":input_attempts,"save_attempts":save_attempts,"read_diagnostics":getattr(io,"diagnostics",{})}
