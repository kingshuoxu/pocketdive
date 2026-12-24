"""Independent explicit text goals, verification, and literal privacy."""
import hashlib
import io
import json
import unittest
from pathlib import Path
from unittest.mock import patch
from contextlib import redirect_stdout, redirect_stderr
from dataclasses import replace
from text_agent import Box, Field, Form, TextStop, compile_text_goal, execute_text, parse_form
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
            self.assertEqual(r["input_dispatches"],1)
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
