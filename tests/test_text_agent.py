"""Independent explicit text goals, verification, and literal privacy."""
import hashlib
import io
import json
import unittest
from pathlib import Path
from unittest.mock import patch
from contextlib import redirect_stdout, redirect_stderr
from dataclasses import replace
from text_agent import Box, Field, Form, TextStop, TextIO, caret_only_change, compile_text_goal, execute_text, parse_form
from tools import long_task_acceptance as acceptance

NONCE="a"*32
A=Box(50,100,900,150)
B=Box(50,160,900,210)
C=Box(50,220,900,270)
D=Box(50,280,900,330)
SAVE=Box(50,370,900,430)

class FakeIO:
    def __init__(self,values,fail=None):
        self.form=Form(NONCE,{k:Field(k,v,*pair) for (k,v),pair in zip(values.items(),[(A,B),(C,D)])},"none",0,SAVE)
        self.calls=[]
        self.fail=fail

    def observe(self):
        seen=[(k,*f.label.center()) for k,f in self.form.fields.items()]+[("save",*SAVE.center())]
        native=seen.copy()
        if self.fail=="duplicate": native.append(seen[0])
        return self.form,object(),seen,native

    def click(self,form,still,key):
        self.calls.append(("click",key))
        if key=="save":
            self.form=replace(self.form,writes=1)
        else:
            self.form=replace(self.form,focus=("none" if self.fail=="focus" else key))

    def type(self,form,key,literal):
        self.calls.append(("type",key,literal))
        if self.fail=="timeout": raise TimeoutError("lost "+literal)
        fields=dict(self.form.fields)
        fields[key]=replace(fields[key],value=(literal.lower() if self.fail=="case" else literal))
        if self.fail=="neighbor":
            k=next(k for k in fields if k!=key)
            fields[k]=replace(fields[k],value="changed")
        self.form=replace(self.form,fields=fields)

class TextAgentTest(unittest.TestCase):
    def test_total_consumption_and_exact_literal(self):
        self.assertEqual(compile_text_goal('Type "North Loop" into Project Name; type "Q7" into Code; save'),
                         {"project name":"North Loop","code":"Q7"})
        for goal in ('type "A" into X', 'type "a; b" into X; save','type "a" into X; save; send',
                     'type "a" into X; type "B" into x; save','please type "a" into X; save',
                     'type "中文" into X; save','type "a  b" into X; save'):
            with self.assertRaises(TextStop): compile_text_goal(goal)

    def test_frozen_cases_across_labels_and_order(self):
        raw=(Path(__file__).parent/"text-agent/holdout-v1.json").read_bytes()
        self.assertEqual(hashlib.sha256(raw).hexdigest(),acceptance.TEXT_AGENT_HASH)
        for case in json.loads(raw):
            with self.subTest(case=case["id"]):
                f=FakeIO({k.lower():v for k,v in case["fields"]})
                r=execute_text(case["goal"],f,10,True)
                self.assertEqual(r["completed"],bool(case["writes"]))
                self.assertEqual(f.form.values(),{k.lower():v for k,v in case["expected"].items()})
                self.assertEqual(f.form.writes,case["writes"])
                self.assertEqual(r["input_dispatches"],case["inputs"])
                if not case["writes"]: self.assertEqual(f.calls,[])

    def test_wrong_focus_ambiguous_label_and_budget_fail_before_type(self):
        for fail in ("focus","duplicate"):
            f=FakeIO({"alias":"","other":"Keep"},fail)
            r=execute_text('type "Marker7" into Alias; save',f,10,True)
            self.assertFalse(r["completed"]);self.assertEqual(r["input_dispatches"],0)
        for budget,authorized in [(2,True),(10,False)]:
            f=FakeIO({"alias":"","other":"Keep"})
            self.assertFalse(execute_text('type "A" into Alias; save',f,budget,authorized)["completed"])
            self.assertEqual(f.calls,[])

    def test_exact_values_and_privacy_on_success_and_failures(self):
        literal="UniquePrivateMarker98"
        for fail in (None,"case","neighbor","timeout"):
            f=FakeIO({"alias":"","other":"Keep"},fail)
            stdout,stderr=io.StringIO(),io.StringIO()
            with redirect_stdout(stdout),redirect_stderr(stderr),patch("urllib.request.urlopen",side_effect=AssertionError("remote call")) as network:
                r=execute_text('type "'+literal+'" into Alias; save',f,10,True)
                print(json.dumps(r))
            self.assertNotIn(literal,stdout.getvalue()+stderr.getvalue())
            self.assertNotIn(literal.lower(),stdout.getvalue()+stderr.getvalue())
            self.assertEqual(network.call_count,0)
            self.assertEqual(r["completed"],fail is None)
            self.assertEqual(r["input_attempts"],1)
            self.assertEqual(r["input_dispatches"],int(fail!="timeout"))
            self.assertEqual(r["save_dispatches"],int(fail is None))
            self.assertIn(("type","alias",literal),f.calls)

    def test_native_form_rejects_ambiguous_or_unbound_field(self):
        fields=[]
        for key,top,value in [("Alias",100,""),("Reference",220,"Keep 82")]:
            fields.append(f'<node package="com.example.pocketdive" class="android.widget.TextView" content-desc="text-label-{key}-{NONCE}" text="{key}" enabled="true" bounds="[10,{top}][300,{top+30}]"/>')
            fields.append(f'<node package="com.example.pocketdive" class="android.widget.EditText" content-desc="text-field-{key}-{NONCE}" text="{value}" enabled="true" focused="false" bounds="[10,{top+30}][300,{top+80}]"/>')
        header=f'<node package="com.example.pocketdive" content-desc="TEXT RECEIPT {NONCE} 0"/><node package="com.example.pocketdive" content-desc="TEXT FOCUS {NONCE} none"/>'
        save=f'<node package="com.example.pocketdive" text="SAVE" content-desc="text-save-{NONCE}" enabled="true" bounds="[10,340][300,380]"/>'
        xml="<hierarchy>"+header+"".join(fields)+save+"</hierarchy>"
        f=parse_form(xml,False,320,640)
        self.assertEqual(f.values(),{"alias":"","reference":"Keep 82"})
        for bad in (xml.replace("text=\"Alias\"","text=\"Wrong\""),
                    xml.replace('focused="false"','focused="true"',1),
                    xml.replace("</hierarchy>",fields[1]+"</hierarchy>"),
                    xml.replace("text-field-Reference-","unbound-")):
            with self.assertRaises(TextStop): parse_form(bad,False,320,640)

    def test_cli_text_path_never_constructs_model(self):
        import autonomous
        argv=["autonomous.py","--serial","emulator-5554","--package","com.example.pocketdive",
              "--goal",'Type "UniquePrivateMarker98" into Alias; save',"--allow-text","--authorize-sandbox"]
        with patch("sys.argv",argv),patch("autonomous.LocalPlanner",side_effect=AssertionError("model construction")), \
             patch("autonomous.Android",autospec=True),patch("autonomous.require_test_device"),patch("autonomous.AndroidVideo"), \
             patch("text_agent.TextIO",return_value=FakeIO({"alias":"","other":"Keep"})),redirect_stdout(io.StringIO()) as output:
            self.assertEqual(autonomous.main(),0)
        result=json.loads(output.getvalue())
        self.assertEqual(result["model_calls"],0)
        self.assertNotIn("UniquePrivateMarker98",output.getvalue())

    def test_caret_only_rebase_keeps_all_other_pixels_exact(self):
        from pocket_dive import Frame
        w,h=200,400
        orig=Frame(w,h,bytes(w*h*3))
        def changed(x,y,width,height):
            rgb=bytearray(orig.rgb)
            for yy in range(y,y+height):
                for xx in range(x,x+width): rgb[(yy*w+xx)*3]=255
            return Frame(w,h,bytes(rgb))
        focus=Box(100,100,900,400); target=Box(100,500,900,700)
        caret=changed(50,80,1,15)
        self.assertTrue(caret_only_change(orig,caret,focus,target))
        for bad in (changed(50,220,1,10),changed(50,80,8,15),changed(50,80,1,40)):
            self.assertFalse(caret_only_change(orig,bad,focus,target))
        self.assertFalse(caret_only_change(orig,caret,focus,focus))
        self.assertFalse(caret_only_change(orig,caret,None,target))

    def test_ios_rebase_still_uses_exact_new_frame_guard_once(self):
        from pocket_dive import Frame, InputFrameChanged
        from types import SimpleNamespace
        import time
        w,h=200,400
        before=Frame(w,h,bytes(w*h*3))
        rgb=bytearray(before.rgb)
        for y in range(65,80): rgb[(y*w+100)*3]=255
        now=Frame(w,h,bytes(rgb))
        form=replace(FakeIO({"alias":"Typed","other":"Keep"}).form,focus="alias")
        calls=[]
        def act(frame,action,**kwargs):
            calls.append(frame)
            if len(calls)==1: raise InputFrameChanged("not dispatched")
            self.assertEqual(frame,now)
            self.assertEqual(kwargs["alternate_frame"],before)
        device=SimpleNamespace(act=act)
        io=TextIO(device,None,"eng",time.monotonic()+20);io.ios=True
        with patch.object(io,"native",return_value=form),patch.object(io,"pair",return_value=(now,now)), \
             patch("text_agent.labels",side_effect=AssertionError("unnecessary OCR")):
            io.click(form,before,"save")
        self.assertEqual(len(calls),2)
        self.assertEqual(io.diagnostics,{"pre-click-pixels-changed":1,"caret-only-rebase":1})

    def test_alternating_caret_phase_completes_with_one_real_adapter_dispatch(self):
        from pocket_dive import Frame,IOSTestDevice
        from unittest.mock import Mock
        import time
        # Different synthetic form labels/order from frozen E2E cases.
        form=replace(FakeIO({"caption":"Filled","category":""}).form,focus="caption")
        w,h=200,400
        before=Frame(w,h,bytes(w*h*3));rgb=bytearray(before.rgb)
        for y in range(65,80): rgb[(y*w+70)*3]=255
        blink=Frame(w,h,bytes(rgb))
        device=IOSTestDevice("http://127.0.0.1:4723","test","com.example.pocketdive.iosfixture")
        rect={"x":0,"y":0,"width":200,"height":400}
        elements=[{"element-6066-11e4-a52e-4f735466cecf":"field-id"}]
        device.request=Mock(side_effect=[elements,"true",rect,elements,"true",rect,None])
        device.screenshot=Mock(side_effect=[blink,before])
        io=TextIO(device,None,"eng",time.monotonic()+20)
        with patch.object(io,"native",return_value=form),patch.object(io,"pair",return_value=(blink,blink)), \
             patch("text_agent.labels",side_effect=AssertionError("full OCR unnecessary")):
            io.click(form,before,"category")
        routes=[c.args[0] for c in device.request.call_args_list]
        self.assertNotIn("/actions",routes)
        self.assertEqual(routes.count("/element/field-id/click"),1)
        self.assertEqual(device.screenshot.call_count,2)
        self.assertEqual(io.diagnostics,{"pre-click-pixels-changed":1,"caret-only-rebase":1,"caret-alternate-exact-match":1,
                                         "ios-focus-dispatch":1})

    def test_android_alternating_caret_phase_saves_once_with_real_adapter(self):
        from pocket_dive import Frame,Android
        from unittest.mock import Mock
        import time
        form=replace(FakeIO({"district":"Typed","memo":"Keep"}).form,focus="district")
        w,h=200,400
        before=Frame(w,h,bytes(w*h*3));rgb=bytearray(before.rgb)
        for y in range(65,80): rgb[(y*w+70)*3]=255
        blink=Frame(w,h,bytes(rgb))
        device=Android("emulator-5554","com.example.pocketdive")
        device.dimensions=Mock(return_value=(w,h))
        device.screenshot=Mock(side_effect=[blink,before])
        device.shell=Mock()
        io=TextIO(device,None,"eng",time.monotonic()+20)
        with patch.object(io,"native",return_value=form),patch.object(io,"pair",return_value=(blink,blink)), \
             patch("text_agent.labels",side_effect=AssertionError("full OCR unnecessary")):
            io.click(form,before,"save")
        device.shell.assert_called_once_with("input","tap","95","160",timeout=8)
        self.assertEqual(device.screenshot.call_count,2)
        self.assertEqual(io.diagnostics,{"pre-click-pixels-changed":1,"caret-only-rebase":1,"caret-alternate-exact-match":1})

    def test_multiple_actual_caret_phases_exact_match_once_on_both_adapters(self):
        from pocket_dive import Frame,Android,IOSTestDevice
        from unittest.mock import Mock
        import time
        form=replace(FakeIO({"district":"Typed","memo":"Keep"}).form,focus="district")
        w,h=200,400
        a=Frame(w,h,bytes(w*h*3))
        def phase(value):
            rgb=bytearray(a.rgb)
            for y in range(65,80): rgb[(y*w+70)*3]=value
            return Frame(w,h,bytes(rgb))
        b,c=phase(110),phase(220)
        for ios in (False,True):
            device=(IOSTestDevice("http://127.0.0.1:4723","test","com.example.pocketdive.iosfixture")
                    if ios else Android("emulator-5554","com.example.pocketdive"))
            if ios: device.request=Mock(side_effect=[{"x":0,"y":0,"width":w,"height":h}]*3+[None])
            else:
                device.dimensions=Mock(return_value=(w,h)); device.shell=Mock()
            # Novel phase first, then another; the final frame returns to
            # the oldest confirmed phase, which must still be eligible.
            device.screenshot=Mock(side_effect=[b,c,a])
            io=TextIO(device,None,"eng",time.monotonic()+20)
            with patch.object(io,"native",return_value=form),patch.object(io,"pair",side_effect=[(b,b),(c,c)]), \
                 patch("text_agent.labels",side_effect=AssertionError("no unrelated change")):
                io.click(form,a,"save")
            self.assertEqual(device.screenshot.call_count,3)
            if ios: self.assertEqual(sum(call.args[0]=="/actions" for call in device.request.call_args_list),1)
            else: device.shell.assert_called_once()
            self.assertEqual(io.diagnostics["caret-alternate-exact-match"],1)
            self.assertEqual(io.diagnostics["caret-only-rebase"],2)

    def test_android_guard_rejects_novel_pixels_wrong_package_deadline_and_unknown_delivery(self):
        from pocket_dive import Frame,Android,InputFrameChanged,GestureDeliveryUnknown
        from unittest.mock import Mock
        import subprocess,time
        a=Frame(200,400,bytes(200*400*3));data=bytearray(a.rgb);data[1000]=255
        b=Frame(200,400,bytes(data));data[2000]=255
        novel=Frame(200,400,bytes(data))
        tap={"action":"tap","x":400,"y":600}
        for snap,expected in ((a,True),(b,True),(novel,False)):
            d=Android("emulator-5554","com.example.pocketdive")
            d.dimensions=Mock(return_value=(200,400)); d.screenshot=Mock(return_value=snap);d.shell=Mock()
            if expected:
                self.assertEqual(d.act(a,tap,deadline=time.monotonic()+20,require_exact=True,alternate_frame=b),snap==b)
            else:
                with self.assertRaises(InputFrameChanged):
                    d.act(a,tap,deadline=time.monotonic()+20,require_exact=True,alternate_frame=b)
            self.assertEqual(d.shell.call_count,int(expected))
        d=Android("emulator-5554","other.app")
        d.dimensions=Mock();d.shell=Mock()
        with self.assertRaises(ValueError): d.act(a,tap,require_exact=True,alternate_frame=b)
        d.dimensions.assert_not_called();d.shell.assert_not_called()
        d=Android("emulator-5554","com.example.pocketdive")
        d.dimensions=Mock(return_value=(200,400)); d.screenshot=Mock(return_value=b);d.shell=Mock()
        with self.assertRaisesRegex(RuntimeError,"deadline"):
            d.act(a,tap,deadline=time.monotonic()-1,require_exact=True,alternate_frame=b)
        d.shell.assert_not_called()
        d.shell.side_effect=subprocess.TimeoutExpired("adb",8)
        with self.assertRaises(GestureDeliveryUnknown):
            d.act(a,tap,deadline=time.monotonic()+20,require_exact=True,alternate_frame=b)
        self.assertEqual(d.shell.call_count,1)

    def test_rebase_rejects_state_change_during_corroboration(self):
        from pocket_dive import Frame, InputFrameChanged
        from types import SimpleNamespace
        from unittest.mock import Mock
        import time
        w,h=200,400
        before=Frame(w,h,bytes(w*h*3))
        rgb=bytearray(before.rgb)
        for y in range(65,80): rgb[(y*w+100)*3]=255
        now=Frame(w,h,bytes(rgb))
        form=replace(FakeIO({"first":"Typed","second":"Keep"}).form,focus="first")
        device=SimpleNamespace(act=Mock(side_effect=InputFrameChanged("not dispatched")))
        io=TextIO(device,None,"eng",time.monotonic()+20);io.ios=True
        with patch.object(io,"native",side_effect=[form,replace(form,writes=1)]), \
             patch.object(io,"pair",return_value=(now,now)), \
             self.assertRaisesRegex(TextStop,"native-form-changed"):
            io.click(form,before,"save")
        self.assertEqual(device.act.call_count,1)

    def test_unrelated_pixel_change_drops_alternate_and_recognizes_both_sources(self):
        from pocket_dive import Frame,InputFrameChanged
        from types import SimpleNamespace
        from unittest.mock import Mock
        import time
        w,h=200,400
        before=Frame(w,h,bytes(w*h*3))
        rgb=bytearray(before.rgb);rgb[0]=255
        changed=Frame(w,h,bytes(rgb))
        form=replace(FakeIO({"first":"Typed","second":""}).form,focus="first")
        device=SimpleNamespace(guard_input=Mock(side_effect=[InputFrameChanged("not dispatched"),(w,h,None)]),
                               request=Mock())
        io=TextIO(device,None,"eng",time.monotonic()+20);io.ios=True
        label=[("second",*form.fields["second"].label.center())]
        with patch.object(io,"_ios_focus_target",return_value="/element/field-id"), \
             patch.object(io,"native",return_value=form),patch.object(io,"pair",return_value=(changed,changed)), \
             patch("text_agent.labels",return_value=label) as recognize:
            io.click(form,before,"second")
        self.assertEqual(recognize.call_count,2)
        self.assertNotIn("alternate_frame",device.guard_input.call_args.kwargs)
        device.request.assert_called_once_with("/element/field-id/click",{},timeout=30)
        self.assertEqual(io.diagnostics,{"pre-click-pixels-changed":1,"full-ocr-reacquired":1,"ios-focus-dispatch":1})

    def test_exact_alternate_guard_dispatches_only_observed_phase(self):
        from pocket_dive import Frame,IOSTestDevice,InputFrameChanged,GestureDeliveryUnknown
        from unittest.mock import Mock
        import time
        a=Frame(200,400,bytes(200*400*3));data=bytearray(a.rgb);data[1000]=255
        b=Frame(200,400,bytes(data));data[2000]=255
        novel=Frame(200,400,bytes(data))
        tap={"action":"tap","x":400,"y":600}
        for snap,expected in ((a,True),(b,True),(novel,False)):
            with self.subTest(expected=expected):
                d=IOSTestDevice("http://127.0.0.1:4723","test","com.example.pocketdive.iosfixture")
                d.request=Mock(side_effect=[{"x":0,"y":0,"width":200,"height":400},None])
                d.screenshot=Mock(return_value=snap)
                if expected:
                    self.assertEqual(d.act(a,tap,deadline=time.monotonic()+20,alternate_frame=b),snap==b)
                else:
                    with self.assertRaises(InputFrameChanged):
                        d.act(a,tap,deadline=time.monotonic()+20,alternate_frame=b)
                self.assertEqual(sum(c.args[0]=="/actions" for c in d.request.call_args_list),int(expected))
        d=IOSTestDevice("http://127.0.0.1:4723","test","org.other.fixture")
        d.request=Mock()
        with self.assertRaises(ValueError): d.act(a,tap,alternate_frame=b)
        d.request.assert_not_called()
        d=IOSTestDevice("http://127.0.0.1:4723","test","com.example.pocketdive.iosfixture")
        d.request=Mock(side_effect=[{"x":0,"y":0,"width":200,"height":400},TimeoutError()])
        d.screenshot=Mock(return_value=b)
        with self.assertRaises(GestureDeliveryUnknown):
            d.act(a,tap,deadline=time.monotonic()+20,alternate_frame=b)
        self.assertEqual(sum(c.args[0]=="/actions" for c in d.request.call_args_list),1)

    def test_reads_retry_but_semantic_or_unknown_error_does_not(self):
        from types import SimpleNamespace
        from unittest.mock import Mock
        import subprocess,time
        io=TextIO(SimpleNamespace(),None,"eng",time.monotonic()+20)
        action=Mock(side_effect=[subprocess.CalledProcessError(1,["secret-literal"]),"ok"])
        with patch("text_agent.time.sleep"):
            self.assertEqual(io.read(action),"ok")
        self.assertEqual(action.call_count,2)
        self.assertEqual(io.diagnostics,{"read-command-failed":1})
        bad=Mock(side_effect=RuntimeError("foreground changed"))
        with self.assertRaises(RuntimeError): io.read(bad)
        self.assertEqual(bad.call_count,1)

    def test_mjpeg_transport_reconnect_preserves_sequence_and_one_attempt(self):
        from autonomous import MjpegLatest, SafeStop
        from unittest.mock import Mock
        import threading,time
        source=MjpegLatest.__new__(MjpegLatest)
        source.port=9100;source.restarts=0;source.seq=7;source.jpeg=b"old";source.at=0
        source.cv=threading.Condition();source.stop=threading.Event()
        source.error=TimeoutError("read stalled")
        source.thread=Mock();source.thread.is_alive.return_value=False
        source.measure=lambda name,fn,*args:fn(*args)
        source._wait=Mock(side_effect=[SafeStop("no fresh MJPEG frame"),(8,time.monotonic(),b"new")])
        source._decode=Mock(return_value="fresh")
        with patch("autonomous.HTTPConnection"),patch("autonomous.threading.Thread"):
            self.assertEqual(source.next(7,8)[2],"fresh")
            self.assertEqual(source.restarts,1)
            self.assertEqual(source._wait.call_args.args[0],7)
            source.error=TimeoutError("again");source._wait.side_effect=SafeStop("no fresh MJPEG frame")
            with self.assertRaises(SafeStop): source.next(8,8)
            self.assertEqual(source.restarts,1)


class IOSFocusTest(unittest.TestCase):
    def setUp(self):
        from pocket_dive import IOSTestDevice,Frame
        from unittest.mock import Mock
        import time
        self.off=FakeIO({"title":"","note":""}).form
        self.on=replace(self.off,focus="note")
        self.frame=Frame(200,400,bytes(200*400*3))
        self.device=IOSTestDevice("http://127.0.0.1:4723","test","com.example.pocketdive.iosfixture")
        self.device.screenshot=Mock(return_value=self.frame)
        self.device.assert_foreground=Mock()
        self.io=TextIO(self.device,None,"eng",time.monotonic()+45)
        self.io.native=Mock(return_value=self.off)
        self.sleeper=patch("text_agent.time.sleep")
        self.sleeper.start()
        self.addCleanup(self.sleeper.stop)
        self.element={"element-6066-11e4-a52e-4f735466cecf":"bound-id"}
        self.rect={"x":0,"y":0,"width":200,"height":400}
        self.device.request=Mock()

    def test_waits_for_hittability_and_delayed_focus_once(self):
        replies=[self.element]
        self.device.request.side_effect=[replies,False,replies,"false",replies,"true",self.rect,None]
        self.io.click(self.off,self.frame,"note")
        self.io.native.side_effect=[self.off,self.off,self.on]
        self.io.wait_for_focus(self.off,"note")
        routes=[call.args[0] for call in self.device.request.call_args_list]
        self.assertEqual(routes.count("/execute/sync"),1)
        self.assertNotIn("/element/bound-id/click",routes)
        self.assertEqual(self.device.request.call_args.args,("/execute/sync",{
            "script":"mobile: touchAndHold","args":[{"elementId":"bound-id","duration":.14}]}))
        self.assertNotIn("/actions",routes)
        self.assertEqual(self.io.diagnostics,{"ios-not-hittable":2,"ios-focus-dispatch":1,
                                              "ios-initial-press":1,"ios-focus-wait":2})
        for call in self.device.request.call_args_list:
            if call.args[0]=="/elements":
                self.assertEqual(call.args[1],{"using":"accessibility id","value":"note"})

    def test_wrong_focus_loss_or_new_form_cannot_authorize_typing(self):
        prior=replace(self.off,focus="title")
        for invalid in (prior,replace(self.on,nonce="b"*32),replace(self.on,writes=1),
                        replace(self.on,fields=dict(self.on.fields,note=replace(self.on.fields["note"],id="different"))),
                        replace(self.on,fields=dict(self.on.fields,title=replace(self.on.fields["title"],value="modified")))):
            self.io.native.side_effect=[invalid,self.on]
            with self.assertRaises(TextStop):
                self.io.wait_for_focus(self.off,"note")
        self.io.native.side_effect=[prior,self.off,self.on]
        self.io.wait_for_focus(prior,"note")
        self.io.native.side_effect=[prior,self.off,prior,self.on]
        with self.assertRaisesRegex(TextStop,"unexpected-focus"): self.io.wait_for_focus(prior,"note")
        self.device.request.assert_not_called()

    def test_initial_and_followup_focus_use_distinct_element_gestures(self):
        from pocket_dive import IOSTestDevice
        from unittest.mock import Mock
        device=IOSTestDevice("http://127.0.0.1:4723","test","com.example.pocketdive.iosfixture")
        device.screenshot=Mock(return_value=self.frame)
        device._request=Mock(side_effect=[[self.element],"true",self.rect,None,
            [{"element-6066-11e4-a52e-4f735466cecf":"title-id"}],"true",self.rect,None])
        self.io.device=device
        self.io.click(self.off,self.frame,"note")
        self.io.native.return_value=self.on
        self.io.click(self.on,self.frame,"title")
        urls=[c.args[0] for c in device._request.call_args_list]
        self.assertEqual([urls[3],urls[-1]],["/execute/sync","/element/title-id/click"])
        self.assertEqual(device._request.call_args_list[3].args[1],{
            "script":"mobile: touchAndHold","args":[{"elementId":"bound-id","duration":.14}]})
        self.assertEqual(device.timing_report()["tap_rpc"]["count"],2)
        self.assertNotIn("foreground_rpc",device.timing_report())
        self.assertEqual(device.screenshot.call_count,2)
        self.assertEqual(self.io.diagnostics,{"ios-focus-dispatch":2,"ios-initial-press":1})

    def test_invisible_invalid_and_ambiguous_elements_fail_before_tap(self):
        for responses in (([[self.element],False]*5),[[self.element],None],[[self.element,self.element]],
                          [[{"element-6066-11e4-a52e-4f735466cecf":"unsafe/id"}]]):
            self.device.request.side_effect=responses
            with self.assertRaises(TextStop): self.io.click(self.off,self.frame,"note")
        self.io.native.return_value=replace(self.off,writes=1)
        with self.assertRaisesRegex(TextStop,"native-form-changed-before-click"):
            self.io.click(self.off,self.frame,"note")
        self.device.screenshot.assert_not_called()
        self.assertNotIn("ios-focus-dispatch",self.io.diagnostics)

    def test_uncertain_click_or_missing_focus_never_replays_or_types(self):
        from unittest.mock import Mock
        labels=[("title",*A.center()),("note",*C.center()),("save",*SAVE.center())]
        self.io.observe=Mock(return_value=(self.off,self.frame,labels,labels))
        self.io.type=Mock()
        for outcome in (TimeoutError("literalSecret"),None):
            self.device.request.reset_mock()
            self.device.request.side_effect=[[self.element],True,self.rect,outcome]
            r=execute_text('type "literalSecret" into Note; save',self.io,10,True)
            self.assertFalse(r["completed"])
            self.assertEqual(r["input_attempts"],0)
            self.assertEqual(r["save_attempts"],0)
            self.assertNotIn("literalSecret",json.dumps(r))
            self.assertEqual(r["phase"],"focus" if outcome else "focus-confirm")
            routes=[c.args[0] for c in self.device.request.call_args_list]
            self.assertEqual(routes.count("/execute/sync"),1)
            self.assertFalse(any(path.endswith("/click") or path=="/actions" for path in routes))
        self.assertEqual(self.io.diagnostics["ios-focus-wait"],6)
        self.io.type.assert_not_called()

    def test_focus_must_survive_the_second_observation(self):
        from unittest.mock import Mock
        labels=[("title",*A.center()),("note",*C.center()),("save",*SAVE.center())]
        self.io.observe=Mock(return_value=(self.off,self.frame,labels,labels))
        self.io.type=Mock()
        self.device.request.side_effect=[[self.element],True,self.rect,None]
        self.io.native.side_effect=[self.off,self.on]
        result=execute_text('type "Secret7" into Note; save',self.io,10,True)
        self.assertEqual(result["reason"],"unstable-focus")
        self.io.type.assert_not_called()
        self.assertEqual(result["save_attempts"],0)
        self.assertEqual(self.io.diagnostics,{"ios-focus-dispatch":1,"ios-initial-press":1})

    def _blinking_note(self):
        """The video/native pairs are independent of the last-moment guard."""
        from unittest.mock import Mock
        from pocket_dive import Frame
        self.io.native.return_value=self.on
        self.io.pair=Mock(return_value=(self.frame,self.frame))
        self.clicks=[]
        def request(path,body=None,**kwargs):
            if path=="/window/rect": return self.rect
            if path=="/elements":
                self.assertEqual(body["value"],self.on.fields["title"].id)
                return [self.element]
            if path=="/element/bound-id/attribute/hittable": return True
            self.assertEqual(path,"/element/bound-id/click")
            self.clicks.append(path)
        self.device.request.side_effect=request
        a=self.frame
        rgb=bytearray(a.rgb)
        for y in range(116,128): rgb[(y*a.width+80)*3]=230
        b=Frame(a.width,a.height,bytes(rgb))
        self.device.screenshot.return_value=b
        return a,b

    def test_repeated_phase_then_new_pair_permits_one_exact_field_click(self):
        a,b=self._blinking_note()
        self.io.pair.side_effect=[(a,a),(a,a),(b,b)]
        with patch("text_agent.labels",side_effect=AssertionError("caret stays inside Note")):
            self.io.click(self.on,a,"title")
        self.assertEqual(len(self.clicks),1)
        self.assertEqual(self.io.diagnostics["ios-caret-resample"],2)
        self.assertEqual(self.io.diagnostics["ios-caret-new-phase"],1)

    def test_unseen_guard_phase_cannot_authorize_a_click(self):
        a,_=self._blinking_note()
        with self.assertRaisesRegex(TextStop,"pixel-freshness-exhausted"):
            self.io.click(self.on,a,"title")
        self.assertFalse(self.clicks)
        self.assertGreater(self.io.diagnostics["ios-caret-resample"],0)
        self.assertLessEqual(self.io.diagnostics["ios-caret-resample"],10)
        self.assertEqual(self.io.diagnostics.get("ios-caret-new-phase",0),0)

    def test_form_change_during_extra_caret_sample_stops_before_click(self):
        a,b=self._blinking_note()
        def pair():
            if self.io.pair.call_count==1: return a,a
            self.io.native.return_value=replace(self.on,nonce="b"*32)
            return b,b
        self.io.pair.side_effect=pair
        with self.assertRaisesRegex(TextStop,"native-form-changed"):
            self.io.click(self.on,a,"title")
        self.assertFalse(self.clicks)

    def test_resample_outside_caret_needs_both_ocr_anchors(self):
        from pocket_dive import Frame
        a,_=self._blinking_note()
        changed=Frame(a.width,a.height,b"\xff"+a.rgb[1:])
        self.device.screenshot.return_value=changed
        self.io.pair.side_effect=[(a,a),(changed,changed)]
        with patch("text_agent.labels",side_effect=[[("title",*A.center())],[]]) as recognize, \
             self.assertRaisesRegex(TextStop,"visual-anchor-changed"):
            self.io.click(self.on,a,"title")
        self.assertEqual(recognize.call_count,2)
        self.assertFalse(self.clicks)
        self.assertEqual(self.io.diagnostics.get("ios-caret-new-phase",0),0)

    def test_final_corroborated_group_has_one_more_exact_guard(self):
        a,b=self._blinking_note()
        def pair():
            if self.device.screenshot.call_count<5: return a,a
            return b,b
        self.io.pair.side_effect=pair
        self.io.click(self.on,a,"title")
        self.assertEqual(self.device.screenshot.call_count,6)
        self.assertEqual(len(self.clicks),1)

    def _execute_ios_save(self,timeouts):
        """Use the iOS dispatch path, losing only post-save video reads."""
        from unittest.mock import Mock
        form=self.off
        evidence=[]
        labels=[("title",*A.center()),("note",*C.center()),("save",*SAVE.center())]
        def request(path,body=None,**kwargs):
            nonlocal form
            if path=="/window/rect": return self.rect
            if path=="/elements": return [self.element]
            if path=="/element/bound-id/attribute/hittable": return True
            if path=="/execute/sync":
                self.assertEqual(body["script"],"mobile: touchAndHold")
                self.assertEqual(body["args"][0]["elementId"],"bound-id")
                form=self.on
            elif path=="/element/bound-id/value":
                note=replace(form.fields["note"],value=body["text"])
                form=replace(form,fields=dict(form.fields,note=note))
            else:
                self.assertEqual(path,"/actions")
                form=replace(form,writes=form.writes+1)
        def native():
            if form.writes: evidence.append("native")
            return form
        def pair():
            nonlocal timeouts
            if form.writes:
                if timeouts:
                    timeouts-=1
                    evidence.append("timeout")
                    raise TimeoutError("secret transport details")
                evidence.append("pair")
            return self.frame,self.frame
        self.device.request.side_effect=request
        self.io.native.side_effect=native
        self.io.pair=Mock(side_effect=pair)
        with patch("text_agent.labels",return_value=labels):
            result=execute_text('type "Literal7" into Note; save',self.io,10,True)
        routes=[c.args[0] for c in self.device.request.call_args_list]
        self.assertEqual(routes.count("/execute/sync"),1)
        self.assertNotIn("/element/bound-id/click",routes)
        self.assertEqual(routes.count("/element/bound-id/value"),1)
        self.assertEqual(routes.count("/actions"),1)
        self.assertEqual(result["save_attempts"],1)
        self.assertEqual(result["save_dispatches"],1)
        self.assertNotIn("Literal7",json.dumps(result))
        self.assertNotIn("secret transport details",json.dumps(result))
        return result,evidence

    def test_ios_save_three_timeouts_require_new_receipt_and_fresh_pair(self):
        result,evidence=self._execute_ios_save(3)
        self.assertTrue(result["completed"],result)
        self.assertEqual(evidence,["native"]+["timeout"]*3+["native","pair","native"])
        diagnostics=result["read_diagnostics"]
        self.assertEqual(diagnostics["read-timeout"],3)
        self.assertEqual(diagnostics["ios-save-recheck"],1)
        self.assertEqual(diagnostics["ios-save-confirmed"],1)

    def test_ios_save_two_exhausted_rounds_never_replay_or_pass(self):
        result,evidence=self._execute_ios_save(6)
        self.assertFalse(result["completed"])
        self.assertEqual(result["phase"],"save-confirm")
        self.assertEqual(result["reason"],"read-observation-exhausted")
        self.assertEqual(evidence,(["native"]+["timeout"]*3)*2)
        self.assertEqual(result["read_diagnostics"]["ios-save-recheck"],1)
        self.assertNotIn("ios-save-confirmed",result["read_diagnostics"])

    def test_ios_save_invalid_receipt_or_changed_readback_is_final(self):
        from unittest.mock import Mock
        saved=replace(self.on,writes=1)
        changed=replace(saved.fields["title"],value="unexpected")
        for invalid in (replace(saved,nonce="b"*32),replace(saved,writes=0),replace(saved,writes=2),
                        replace(saved,fields=dict(saved.fields,title=changed)),replace(saved,focus="none")):
            for before_pair in (False,True):
                if before_pair and invalid.focus!=saved.focus: continue
                with self.subTest(invalid=invalid,before_pair=before_pair):
                    self.io.native.side_effect=[invalid] if before_pair else [saved,invalid]
                    self.io.pair=Mock(return_value=(self.frame,self.frame))
                    with self.assertRaisesRegex(TextStop,"save-not-confirmed"):
                        self.io.confirm_ios_save(NONCE,saved.values())
                    self.assertEqual(self.io.pair.call_count,0 if before_pair else 1)
                    self.assertNotIn("ios-save-recheck",self.io.diagnostics)
                    self.assertNotIn("ios-save-confirmed",self.io.diagnostics)

    def test_ios_save_requires_corroboration_and_respects_original_deadline(self):
        from unittest.mock import Mock
        saved=replace(self.on,writes=1)
        self.io.native.return_value=saved
        self.io.pair=Mock(side_effect=TextStop("fresh-form-not-corroborated"))
        with self.assertRaisesRegex(TextStop,"fresh-form-not-corroborated"):
            self.io.confirm_ios_save(NONCE,saved.values())
        self.io.pair.assert_called_once_with()
        def late_readback():
            self.io.end=0
            return saved
        self.io.pair=Mock(return_value=(self.frame,self.frame))
        self.io.native.side_effect=lambda: late_readback() if self.io.pair.called else saved
        with self.assertRaisesRegex(TextStop,"text-deadline"):
            self.io.confirm_ios_save(NONCE,saved.values())
        self.assertNotIn("ios-save-recheck",self.io.diagnostics)
        self.assertNotIn("ios-save-confirmed",self.io.diagnostics)

    def test_ios_save_exhausted_second_native_read_discards_first_pair(self):
        from unittest.mock import Mock
        saved=replace(self.on,writes=1)
        self.io.native.side_effect=[saved,TextStop("read-observation-exhausted"),saved,saved]
        self.io.pair=Mock(return_value=(self.frame,self.frame))
        self.assertEqual(self.io.confirm_ios_save(NONCE,saved.values()),saved)
        self.assertEqual(self.io.native.call_count,4)
        self.assertEqual(self.io.pair.call_count,2)
        self.assertEqual(self.io.diagnostics["ios-save-recheck"],1)
        self.assertEqual(self.io.diagnostics["ios-save-confirmed"],1)

    def test_ios_save_timeout_at_deadline_cannot_start_another_round(self):
        from unittest.mock import Mock
        saved=replace(self.on,writes=1)
        self.io.native.return_value=saved
        def timeout():
            if self.io.pair.call_count==3: self.io.end=0
            raise TimeoutError()
        self.io.pair=Mock(side_effect=timeout)
        with self.assertRaisesRegex(TextStop,"text-deadline"):
            self.io.confirm_ios_save(NONCE,saved.values())
        self.assertEqual(self.io.pair.call_count,3)
        self.io.native.assert_called_once_with()
        self.assertNotIn("ios-save-recheck",self.io.diagnostics)
        self.assertNotIn("ios-save-confirmed",self.io.diagnostics)
