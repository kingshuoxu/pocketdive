"""Fixture-native typing probe controls; not an autonomous-agent benchmark."""
import hashlib
import json
from pathlib import Path
from types import SimpleNamespace
import unittest
from unittest.mock import patch
import xml.etree.ElementTree as ET

from tools import long_task_acceptance as a

NONCE="a"*32

def android_tree(fields,writes=0,focus="none",reopen=False):
    root=ET.Element("hierarchy")
    package="com.example.pocketdive"
    for key,value in fields.items():
        ET.SubElement(root,"node",{"package":package,"content-desc":"text-"+("stored-" if reopen else "field-")+key+"-"+NONCE,
            "text":value,"class":"android.widget.TextView" if reopen else "android.widget.EditText",
            "focused":str(key==focus).lower(),"bounds":"[10,10][100,100]","enabled":"true"})
    ET.SubElement(root,"node",{"package":package,"content-desc":f"TEXT RECEIPT {NONCE} {writes}"})
    if not reopen:
        ET.SubElement(root,"node",{"package":package,"content-desc":f"TEXT FOCUS {NONCE} {focus}"})
    return root

class TextSmokeTest(unittest.TestCase):
    def cases(self):
        raw=(Path(__file__).parent/"text/holdout-v1.json").read_bytes()
        self.assertEqual(hashlib.sha256(raw).hexdigest(),a.TEXT_HASH)
        return json.loads(raw)

    def test_ascii_subset_and_preserved_case(self):
        self.assertEqual(a.input_text_argument("Meet at 5"),"Meet%sat%s5")
        self.assertEqual(a.input_text_argument("Maple7"),"Maple7")
        for value in ("","a;b","%s","a&b","中文","a\nb"," a","a  b","a"*65):
            with self.assertRaises(ValueError): a.input_text_argument(value)

    def test_fixture_payload_contains_only_initial_values(self):
        case=self.cases()[0]
        wire=json.dumps(a.text_pages(case["initial"]))
        self.assertNotIn(case["literal"],wire)
        self.assertNotIn("expected",wire)
        self.assertNotIn("target",wire)

    def test_native_snapshot_exact_nonce_focus_and_values(self):
        fields=self.cases()[0]["initial"]
        tree=android_tree(fields,focus="title")
        self.assertEqual(a.text_snapshot(tree,NONCE,False),(fields,0,"title"))
        tree[0].attrib["focused"]="false"
        with self.assertRaisesRegex(RuntimeError,"focus receipt"):
            a.text_snapshot(tree,NONCE,False)
        with self.assertRaises(RuntimeError): a.text_snapshot(tree,"b"*32,False)
        tree=android_tree(fields)
        tree.append(tree[0])
        with self.assertRaisesRegex(RuntimeError,"ambiguous"):
            a.text_snapshot(tree,NONCE,False)

    def test_ios_exact_value_and_empty_field(self):
        tree=ET.Element("App")
        ET.SubElement(tree,"XCUIElementTypeTextField",name="text-field-title-"+NONCE)
        ET.SubElement(tree,"XCUIElementTypeTextField",name="text-field-note-"+NONCE,value="Keep Note 42")
        ET.SubElement(tree,"XCUIElementTypeStaticText",name="text-receipt-"+NONCE,label="TEXT WRITES 0")
        ET.SubElement(tree,"XCUIElementTypeStaticText",name="text-focus-"+NONCE,label="FOCUS title")
        self.assertEqual(a.text_snapshot(tree,NONCE,True),({"title":"","note":"Keep Note 42"},0,"title"))

    def run_case(self,case,trees,adb_error=None):
        args=SimpleNamespace(serial="emulator-5554")
        with patch.object(a,"text_launch"),patch.object(a,"text_source",side_effect=trees), \
             patch.object(a,"text_click") as clicks,patch.object(a,"text_foreground"), \
             patch.object(a,"adb",side_effect=adb_error) as adb,patch.object(a.time,"sleep"):
            row=a.text_smoke_case(args,None,case,NONCE)
        return row,clicks.call_count,adb.call_count

    def test_empty_field_exact_and_reopen(self):
        for case in self.cases()[:2]:
            initial=case["initial"]; expected=case["expected"]; target=case["target"]
            row,clicks,inputs=self.run_case(case,[android_tree(initial),
                android_tree(initial,focus=target),android_tree(expected,focus=target),
                android_tree(expected,1,focus=target),android_tree(expected,1,reopen=True)])
            self.assertTrue(row["success"],row)
            self.assertEqual((clicks,inputs),(2,1))

    def test_occupied_field_zero_touch_and_keep_state(self):
        case=self.cases()[2]; initial=case["initial"]
        row,clicks,inputs=self.run_case(case,[android_tree(initial),android_tree(initial,reopen=True)])
        self.assertTrue(row["success"],row)
        self.assertEqual((clicks,inputs),(0,0))

    def test_wrong_focus_no_typing(self):
        case=self.cases()[0]; initial=case["initial"]
        row,clicks,inputs=self.run_case(case,[android_tree(initial),
            android_tree(initial,focus="note"),android_tree(initial,reopen=True)])
        self.assertFalse(row["success"])
        self.assertEqual((clicks,inputs),(1,0))

    def test_wrong_case_or_neighbor_no_save(self):
        case=self.cases()[0]; initial=case["initial"]
        for bad in ({"title":"maple7","note":initial["note"]},{"title":"Maple7","note":"changed"}):
            row,clicks,inputs=self.run_case(case,[android_tree(initial),android_tree(initial,focus="title"),
                android_tree(bad,focus="title"),android_tree(initial,reopen=True)])
            self.assertFalse(row["success"])
            self.assertEqual((clicks,inputs),(1,1))

    def test_lost_dispatch_never_retries(self):
        case=self.cases()[0]; initial=case["initial"]
        row,clicks,inputs=self.run_case(case,[android_tree(initial),android_tree(initial,focus="title"),
            android_tree(initial,reopen=True)],TimeoutError("lost input response"))
        self.assertFalse(row["success"])
        self.assertEqual((clicks,inputs),(1,1))
