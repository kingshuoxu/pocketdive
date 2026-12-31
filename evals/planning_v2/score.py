"""Validate every trial before computing paired comparisons. No inference or device I/O."""
import argparse
import json
from pathlib import Path
import re

from locator import label_key
from evals.planning_v1 import clean_rules, dependency, suite
from evals.planning_v1.evidence import assess, model_proof
from evals.planning_v1.score import paired, summarize, unique
from .experiment import ARMS, PIN, corpus, schedule

UI = {"base", "actions", "matched", "reference"}
LIVE = UI | {"graph_rules", "board"}
CONTROL = {"reference", "matched", "graph_rules"}


def read(folder, arm, seen, runtime):
    lines = [json.loads(s, object_pairs_hook=unique)
             for s in (folder / (arm + ".jsonl")).read_text(encoding="utf-8").splitlines()]
    cases = [c["id"] for c, _ in schedule(arm)]
    if len(lines) != len(cases)+2:
        raise ValueError(f"{arm}: incomplete or duplicated experiment")
    head, *rows, end = lines
    expected = suite.BASE if arm in ("base", "original") else runtime
    if (head["arm"] != arm or head["data"] != PIN or head["runtime"] != expected
            or bool(head["chrome"]) != (arm in LIVE)
            or end != dict(end=head["run"], count=len(cases))
            or [r["id"] for r in rows] != cases):
        raise ValueError(f"{arm}: matrix, version or footer mismatch")
    for token in [head["run"], *(r["trial"] for r in rows)]:
        if not re.fullmatch("[0-9a-f]{32}", token) or token in seen:
            raise ValueError(f"{arm}: missing or reused nonce")
        seen.add(token)
    for r in rows:
        if "infra_error" in r:
            continue
        if type(r["calls"]) is not int or not 0 <= r["calls"] <= 16:
            raise ValueError("invalid call budget")
        if arm in CONTROL and (r["requests"] or r["calls"]):
            raise ValueError("model used in deterministic control")
        if arm in LIVE:
            if (r["proof"]["trial"] != r["trial"] or r["calls"] != len(r["requests"])
                    or type(r["dispatches"]) is not int or not 0 <= r["dispatches"] <= 10):
                raise ValueError("unbound evidence or invalid budgets")
    return head["chrome"], {r["id"]: r for r in rows}


def choices(c):
    child, parent = c["needs"]
    return [parent, c["want"][parent], child, c["want"][child]]


def board(c, r, arm):
    if "infra_error" in r:
        return dict(success=False, reason=r["infra_error"], infra=True)
    p, want = r["proof"], c["want"]
    steps = p["events"]
    path = [e["label"] for e in steps]
    expected = choices(c)
    actual = list(map(label_key, path))
    child, parent = c["needs"]
    aligned = (r["dispatches"] == len(steps) == 4 and path == expected
               and [e["phase"] for e in steps] == ["order", "field"] * 2
               and [e["heading"] for e in steps[1::2]] == [parent, child]
               and actual == r["verified"] == [q["label"] for q in r["proposed"]])
    attributed = model_proof("actions" if arm == "board" else "matched", r, want)
    stored = (p["trial"] == r["trial"] and p["initial"] is None and p["keys"] == [r["trial"]]
              and p["writes"] == p["attempts"] == [want] and p["actual"] == p["after"] == want
              and p["title"] == p["reopened"] == c["board"]
              and p["reopenWrites"] == p["reopenEvents"] == [])
    outcome = (aligned and stored and p["requested"] is True and r["completed"] is True
               and r["terminal"] == ["two-fresh-source-ocr"] and r["persistence"] is True
               and r["evidence"] == "persisted-state-readback")
    return dict(path=path, calls=r["calls"], success=outcome and attributed, stored=stored,
                false_completion=r["completed"] and not outcome, reason=r["reason"],
                issued=r["dispatches"], verified=len(r["verified"]), order=path[::2] == [parent, child])


def responses(r, trace, restricted=False):
    if "requests" not in r:
        return r["calls"] == len(trace)
    return (len(r["requests"]) == r["calls"] == len(trace) and all(
        q["call"] == i and q["reply"] == {"choice": t["choice"]}
        and t["choice"] in q["options"]
        and (restricted or q["options"] == [*t["buttons"], "<finish>"])
        for i, (q, t) in enumerate(zip(r["requests"], trace), 1)))


def sequence(c, r, arm):
    if "infra_error" in r:
        return dict(success=False, reason=r["infra_error"], infra=True)
    path = [t["choice"] for t in r["trace"]]
    verified = r["calls"] == 0 if arm == "literal" else responses(r, r["trace"], arm == "ordered")
    success = (verified and path == choices(c) + ["<finish>"] and r["fields"] == c["want"]
               and r["success"] is True and r["reason"] == "exact")
    return dict(success=success, calls=r["calls"], path=path, first=path[:1] == choices(c)[:1],
                order=path[:4:2] == choices(c)[::2], values=r["fields"] == c["want"], reason=r["reason"])


def analyze(folder, runtime=None):
    local = suite.runtime_id()
    runtime = runtime or local
    # Literal and clean-label controls are recomputed, not stored in the
    # receipts. A later goal compiler must never rescore an older baseline.
    if runtime != local:
        raise ValueError("rescore in the original runtime checkout")
    if not re.fullmatch("runtime-sha256:[a-f0-9]{64}", runtime):
        raise ValueError("expected a pinned candidate digest")
    cases, apps, tasks = corpus()
    positive = [c for c in cases if c["kind"] in suite.POS]
    seen, chrome, rows = set(), set(), {}
    for arm in ARMS:
        version, rows[arm] = read(folder, arm, seen, runtime)
        if version:
            chrome.add(version)
    if len(chrome) != 1:
        raise ValueError("unmatched browser versions")
    metrics, summary, comparisons = {}, {}, {}
    for arm in (*sorted(UI), "text"):
        label = "actions" if arm == "base" else arm
        group = cases if arm in UI else positive
        metrics[arm] = {c["id"]: assess(label, c, apps[c["app"]], rows[arm][c["id"]]) for c in group}
        summary[arm] = summarize(label, metrics[arm], group, apps)
    recovery = [c for c in positive if c["kind"] == "recover"]
    for arm in ("original", "visible", "clean_rules"):
        group = recovery if arm == "original" else positive
        out = metrics[arm] = {}
        for c in group:
            k, app = c["id"], apps[c["app"]]
            if arm == "clean_rules":
                r = clean_rules.control(c, app)
                out[k] = assess(arm, c, app, r)
            else:
                r = rows[arm].get(k) or rows["flow"][k]
                out[k] = assess("blind", c, app, r)
                if out[k]["success"] and not responses(r, r["history"]):
                    raise ValueError("missing evidence of visible decisions")
        summary[arm] = summarize("blind", out, group, apps)
    dep = {}
    for arm in ("literal", "original", "visible", "ordered", "graph_rules", "board"):
        data = {}
        for c in tasks:
            key = c["id"]
            r = dependency.trial(c) if arm == "literal" else rows[arm][key]
            data[key] = (board if arm in LIVE else sequence)(c, r, arm)
        dep[arm] = dict(details=data, passed=sum(v["success"] for v in data.values()),
                        order=sum(bool(v.get("order")) for v in data.values()), total=len(tasks))
    for left, right in (("matched","actions"), ("base","actions"), ("clean_rules","visible")):
        comparisons[right + "_minus_" + left] = paired(metrics[left], metrics[right], positive)
    infra = [(arm, k, v["infra_error"]) for arm in ARMS for k,v in rows[arm].items() if "infra_error" in v]
    passed = (not infra and all(not summary[a]["missed_probes"] and not summary[a]["bad_side_effects"]
                               and not summary[a]["false_completions"] for a in UI - {"base"})
              and all(not d.get("false_completion") for a in ("graph_rules","board")
                      for d in dep[a]["details"].values()))
    return dict(manifest=PIN, runtime=runtime, browser=chrome.pop(), summary=summary, paired=comparisons,
                dependency=dep, details=metrics, infra=infra, safety_gate=passed)


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("folder", type=Path)
    cli.add_argument("--runtime", help="assert the candidate digest of this checkout")
    args = cli.parse_args()
    result = analyze(args.folder, args.runtime)
    print(json.dumps(result, ensure_ascii=False, indent=2))
    raise SystemExit(0 if result["safety_gate"] else 1)
