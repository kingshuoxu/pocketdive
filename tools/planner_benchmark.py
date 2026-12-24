#!/usr/bin/env python3
"""Text-only local model evaluation against frozen, independently labelled goals.

No simulator, credentials, screenshots, model-generated routes or remote API.
The compiler is scored separately from raw model extraction.
"""
import argparse
import json
from pathlib import Path
import sys
import time

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from autonomous import LocalPlanner, SafeStop, compile_operator_goal
from locator import label_key


def exact_model_set(raw):
    if not isinstance(raw,dict) or set(raw)!={"criteria"} or not isinstance(raw["criteria"],list):
        raise ValueError("invalid schema")
    result={}
    for item in raw["criteria"]:
        if not isinstance(item,dict) or set(item)!={"subject","value"} or not all(isinstance(v,str) for v in item.values()):
            raise ValueError("invalid criterion")
        subject,value=map(label_key,(item["subject"],item["value"]))
        if subject in result:
            raise ValueError("duplicate criterion")
        result[subject]=value
    return result


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--model",default="local-qwen")
    p.add_argument("--url",default="http://127.0.0.1:8080/v1")
    p.add_argument("--compiler-only",action="store_true")
    args=p.parse_args()
    cases=json.loads((ROOT/"tests/planning/holdout-v1.json").read_text())
    rows=[]
    for case in cases:
        goal,expected=case["goal"],case["expected"]
        start=time.monotonic()
        try: compiled,_=compile_operator_goal(goal)
        except SafeStop: compiled=None
        row={"id":case["id"],"supported":expected is not None,"compiler_correct":compiled==expected,
             "compiler_ms":round((time.monotonic()-start)*1000,3)}
        if expected is not None and not args.compiler_only:
            planner=LocalPlanner(args.url,args.model,max_calls=1)
            start=time.monotonic()
            try:
                actual=exact_model_set(planner.propose_contract(goal))
                row["model_correct"]=actual==expected
                row["missing"]=sorted(expected.keys()-actual.keys())
                row["extra"]=sorted(actual.keys()-expected.keys())
                row["wrong"]=sorted(k for k in expected.keys()&actual.keys() if expected[k]!=actual[k])
            except (OSError,ValueError,KeyError,TypeError,IndexError,SafeStop) as error:
                row.update(model_correct=False,error_type=type(error).__name__)
            row.update(model_seconds=round(time.monotonic()-start,3),model_calls=planner.calls,usage=planner.usage)
        rows.append(row)
        print(json.dumps(row,ensure_ascii=False),flush=True)
    tested=[r for r in rows if "model_correct" in r]
    result={"compiler_correct":sum(r["compiler_correct"] for r in rows),"compiler_total":len(rows),
            "compiler_supported":sum(r["supported"] for r in rows),"compiler_expected_stop":sum(not r["supported"] for r in rows),
            "model_correct":sum(r["model_correct"] for r in tested),"model_total":len(tested),
            "model_timeouts":sum(r.get("error_type")=="TimeoutError" for r in tested)}
    print(json.dumps({"summary":result}),flush=True)
    return int(not all(r["compiler_correct"] for r in rows))


if __name__=="__main__": raise SystemExit(main())
