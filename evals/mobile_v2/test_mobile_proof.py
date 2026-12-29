"""Synthetic receipt tests only. No access to frozen mobile tasks."""
import json
import unittest
from copy import deepcopy

from locator import label_key
from .android_runner import receipt
from .mobile_proof import validate


TRIAL = "c" * 32


def make_trial(kind):
    want = {"Shade": "Lime"}
    case = dict(kind=kind, want=want, route=[])
    fields = {"fields": {"Shade": ["Blue", "Lime"]}}
    menu = fields
    actions = []
    if kind == "recover":
        menu = {"A": fields, "B": fields}
        actions.extend([("navigate", "Root", "A"), ("return", "Unavailable", "Back"),
                        ("navigate", "Root", "B")])
    app = dict(menu=menu, lang="eng", summary="Review")
    actions.append(("field", "Shade", "Lime"))
    events = [dict(number=n, phase=p, heading=h, label=v) for n, (p,h,v) in enumerate(actions, 1)]
    trace = [dict(call=e["number"], phase=e["phase"], label=label_key(e["label"])) for e in events]
    labels = [s["label"] for s in trace]
    written = {"Shade": "Blue"} if kind == "corrupt" else want
    disk = dict(trial=TRIAL, fields=written, touches=len(events), summary="Review")
    lost = kind == "dropped"
    oracle = dict(events=events, attempts=[want], writes=[] if lost else [written], reopened={} if lost else disk)
    ok = kind not in ("corrupt", "dropped")
    report = dict(model_steps=len(events), model_calls=len(events), vision_calls=0, model_trace=trace,
                  plan_source="model-actions", steps=len(events), capture="native", completed=ok,
                  persistence_verified=ok, completion_evidence="persisted-state-readback" if ok else
                  "final-state-readback")
    if not ok:
        report["reason"] = "persistence readback mismatch"
    row = dict(oracle=oracle, report=report, requested=True, terminal_ocr=["two-fresh-source-ocr"],
               proposals=labels.copy(), verified=labels.copy(), exit=0 if ok else 1)
    return case, app, row


class ProofTests(unittest.TestCase):
    def test_full_and_failure_readbacks(self):
        for kind in ("direct", "recover", "dropped", "corrupt"):
            with self.subTest(kind=kind):
                c, a, row = make_trial(kind)
                self.assertTrue(validate(c, a, TRIAL, row))
                row["requested"] = False
                self.assertFalse(validate(c, a, TRIAL, row))

    def test_unchanged_screen_cannot_replace_storage_proof(self):
        for kind in ("direct", "recover", "dropped", "corrupt"):
            c, a, row = make_trial(kind)
            row["oracle"]["reopened"] = {"trial": "d"*32, "fields": c["want"]}
            self.assertFalse(validate(c, a, TRIAL, row))

    def test_trace_attribution(self):
        c, a, row = make_trial("recover")
        for key, val in [("model_calls", None), ("vision_calls", 1), ("plan_source", "rules"),
                         ("steps", 3), ("model_steps", True), ("capture", "video")]:
            self.assertFalse(validate(c, a, TRIAL, dict(row, report={**row["report"], key: val})))
        self.assertFalse(validate(c, a, TRIAL, dict(row, proposals=[])))
        row["report"]["model_trace"][1]["call"] = 1
        self.assertFalse(validate(c, a, TRIAL, row))

    def test_return_to_same_failed_route_is_not_recovery(self):
        c, a, row = make_trial("recover")
        row["oracle"]["events"][2]["label"] = "A"
        row["verified"][2] = row["proposals"][2] = row["report"]["model_trace"][2]["label"] = label_key("A")
        self.assertFalse(validate(c, a, TRIAL, row))

    def test_reject_wrong_or_generic_stop(self):
        c, a, row = make_trial("duplicate")
        row.update(exit=1, requested=False, proposals=[], verified=[], terminal_ocr=[],
                   oracle=dict(events=[], attempts=[], writes=[], reopened={}))
        row["report"].update(completed=False, persistence_verified=False, model_steps=0, model_calls=0,
                             model_trace=[], reason="ambiguous or missing setting value; no gesture")
        self.assertTrue(validate(c, a, TRIAL, row))
        row["report"]["reason"] = "deadline exceeded"
        self.assertFalse(validate(c, a, TRIAL, row))

    def test_process_receipt(self):
        first = {"pid": 42, "keys": 0}
        disk = {"pid": 99, "keys": 1, "record": {"trial": TRIAL}}
        def log(rec):
            return f"{TRIAL} START {json.dumps(first)}\n{TRIAL} REOPEN {json.dumps(rec)}\n"
        self.assertEqual(receipt(log(disk), TRIAL, "Review")["reopened_pid"], 99)
        bad = deepcopy(disk)
        bad["record"]["trial"] = "e" * 32
        for value in [log(bad), log(dict(disk, pid=42)), log(dict(disk, keys=0)),
                      log(disk) + log(disk), log(disk).replace('"pid": 42', '"pid": 0, "pid": 42')]:
            with self.assertRaises(ValueError):
                receipt(value, TRIAL, "Review")
