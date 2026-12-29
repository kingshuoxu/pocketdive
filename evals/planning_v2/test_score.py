"""Counterexamples for attribution, terminal proof and completeness."""
import json
from pathlib import Path
import tempfile
from unittest import TestCase

from .score import board, sequence, read, PIN, schedule

CASE = dict(needs=["Filter", "Lens"], want={"Lens":"Wide", "Filter":"Cool"}, board="Camera")
RUNTIME = "runtime-sha256:" + "e"*64


def receipt():
    trial = "a"*32
    names = ["Lens", "Wide", "Filter", "Cool"]
    phases = ["order", "field"]*2
    events = [dict(phase=phase, heading=h, label=label)
              for phase,h,label in zip(phases, ["Settings", "Lens", "Settings", "Filter"], names)]
    proof = dict(events=events, requested=True, trial=trial, initial=None, keys=[trial],
                 actual=CASE["want"], after=CASE["want"], writes=[CASE["want"]], attempts=[CASE["want"]],
                 title="Camera", reopened="Camera", reopenWrites=[], reopenEvents=[])
    props = [dict(call=i, label=s.lower(), observed=[s.lower()]) for i,s in enumerate(names,1)]
    requests = [dict(call=p["call"], reply=dict(choice=p["label"]), options=p["observed"], kind="choice")
                for p in props]
    trace = [dict(call=p["call"], label=p["label"], phase=phase) for phase,p in zip(phases, props)]
    return dict(proof=proof, trial=trial, calls=4, dispatches=4, requests=requests, proposed=props,
                verified=[p["label"] for p in props], trace=trace, completed=True, persistence=True,
                evidence="persisted-state-readback", terminal=["two-fresh-source-ocr"], reason=None)


class HistoricalControlTest(TestCase):
    def test_recomputed_controls_cannot_change_their_runtime(self):
        from .score import analyze
        with self.assertRaisesRegex(ValueError, "original runtime"):
            analyze(None, RUNTIME)


class EvidenceTest(TestCase):
    def test_persisted_value_and_attribution_are_independent(self):
        r = receipt()
        self.assertTrue(board(CASE, r, "board")["success"])
        r["requests"][0]["reply"] = {"choice": ""}
        self.assertFalse(board(CASE, r, "board")["success"])
        self.assertTrue(board(CASE, r, "board")["stored"])

    def test_no_upgrade_from_forensics_or_wrong_relaunch(self):
        for changes in (dict(requested=False), dict(after={}), dict(trial="b"*32),
                        dict(reopenWrites=[CASE["want"]]), dict(writes=[]), dict(keys=["other"])):
            r = receipt()
            r["proof"].update(changes)
            self.assertFalse(board(CASE, r, "board")["success"])

    def test_raw_must_keep_all_choices(self):
        seq = ["Lens", "Wide", "Filter", "Cool", "<finish>"]
        t = [dict(choice=c,buttons=["other", c] if c != "<finish>" else []) for c in seq]
        q = [dict(reply=dict(choice=s["choice"]), options=[*s["buttons"], "<finish>"], call=i)
             for i,s in enumerate(t,1)]
        r = dict(calls=5, trace=t, requests=q, success=True, reason="exact", fields=CASE["want"])
        self.assertTrue(sequence(CASE,r,"visible")["success"])
        q[0]["options"].remove("other")
        self.assertFalse(sequence(CASE,r,"visible")["success"])

    def test_incomplete_or_reused_runs_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            header = dict(arm="flow", data=PIN, runtime=RUNTIME, chrome=None, run="b"*32)
            rows = [dict(id=c["id"], trial=f"{i:032x}", infra_error="timeout")
                    for i,(c,_) in enumerate(schedule("flow"))]
            end = dict(end=header["run"],count=len(rows))
            def check(items):
                (folder/"flow.jsonl").write_text("\n".join(map(json.dumps,items)))
                return read(folder,"flow",set(),RUNTIME)
            self.assertEqual(len(check([header,*rows,end])[1]), len(rows))
            with self.assertRaises(ValueError):
                check([header,*rows])
            rows[-1]["trial"] = rows[0]["trial"]
            with self.assertRaises(ValueError):
                check([header,*rows,end])
