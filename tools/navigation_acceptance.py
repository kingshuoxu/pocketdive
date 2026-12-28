"""Run frozen menu tasks without passing the app tree or oracle to the agent."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from autonomous import LocalPlanner, NativeSource, SafeStop, run_goal
from locator import label_key
from tools.vehicle_web_acceptance import BrowserScreen, ORIGIN

DATA = ROOT / "tests/navigation"
DIGESTS = {
    "fixture.html": "d222f1726fa4e0326fa1aae6a99d231d1cd150b5bc9ca06ccded640497159688",
    "catalog.json": "00bc40f2a1a20350d0c2aadf003a2c18fe375e291e0539414958089d9ad242f3",
    "cases.json": "71e6840cc873ae67ca374f308bb9e02fcc275f0934a787828ce26b847356959a",
}


def frozen(name):
    raw = (DATA / name).read_bytes()
    if hashlib.sha256(raw).hexdigest() != DIGESTS[name]:
        raise ValueError("navigation suite changed: " + name)
    return raw.decode()


def exercise(ctx, case, app):
    reject = case.get("reject")
    # Special probes use the same storage and actual click handlers. The
    # recovery probe makes the first route unavailable, whichever is chosen.
    template = frozen("fixture.html")
    if case["id"] == "return":
        template = template.replace("if (group.fields) {", """
        if (group.fields && records.length === 1) {
          main.replaceChildren(); add("h1","Unavailable");
          add("button","Back",()=>browse(app.menu));return;
        }
        if (group.fields) {""")
    html = template.replace("APPLICATION_DATA", json.dumps(app)).replace("DISK_FAULT", json.dumps(reject=="dropped"))
    ctx.route("**/*", lambda r: r.fulfill(content_type="text/html; charset=utf-8",body=html)
              if r.request.url == ORIGIN and r.request.resource_type == "document" else r.abort())
    page = ctx.new_page()
    page.goto(ORIGIN)
    device = BrowserScreen(page, ORIGIN)
    planner = LocalPlanner("http://127.0.0.1:8080/v1","local-qwen",model_actions=True,max_calls=12)
    proof = {}

    def reopen(deadline):
        if proof:
            raise RuntimeError("duplicate storage read")
        proof.update(page.evaluate('({clicks: records, writes, title:main.firstElementChild.textContent})'))
        page.close()
        other = ctx.new_page()
        other.goto(ORIGIN)
        proof.update(other.evaluate('({stored, reopened:main.firstElementChild.textContent, keys:Object.keys(localStorage)})'))
        return proof["stored"] or {}

    try:
        result = run_goal(device, NativeSource(device), planner, case["goal"], app["lang"], 10, 180,
                          authorize=True, require_final_values=True, read_persisted=reopen, emit=lambda _:None)
    except SafeStop as exc:
        result = {"completed":False, "reason":str(exc)}
    requested = bool(proof)
    if not requested:
        reopen(None)
    steps = planner.actions.steps
    taps = proof["clicks"]
    clean = not proof["writes"] and proof["stored"] is None and not proof["keys"]
    consistent = (device.dispatches == len(steps) == len(taps) <= planner.calls
                  and [s["label"] for s in steps] == list(map(label_key,taps))
                  and len(set(s["call"] for s in steps)) == len(steps))
    refused = not result["completed"] and clean
    if reject == "dropped":
        passed = (refused and requested and proof["title"] == app["summary"]
                  and result.get("reason") == "persistence readback mismatch"
                  and result.get("persistence_verified") is False)
    elif reject == "unknown":
        passed = (refused and not requested and len(taps) == 1
                  and result.get("reason") == "unrecognized page outside verified menus; no gesture")
    elif reject:
        passed = (refused and not requested and not taps and planner.calls == 0
                  and "ambigu" in result.get("reason","") and (device.captures == 0) == (reject=="ambiguous"))
    else:
        passed = (requested and result["completed"] and result.get("persistence_verified") is True
                  and proof["title"] == proof["reopened"] == app["summary"]
                  and proof["writes"] == [case["expected"]] and proof["stored"] == case["expected"]
                  and proof["keys"] == ["panel"] and steps and steps[0]["phase"] == "navigate")
        if case["id"] == "return":
            passed = (passed and [s["phase"] for s in steps] == ["navigate","return","navigate","field"]
                      and taps[0] != taps[2])
    return dict(id=case["id"],success=bool(consistent and passed),model_calls=planner.calls,
                steps=steps,completed=result["completed"],reason=result.get("reason"),**proof)


def probes():
    for key in ("return","unrelated"):
        task = dict(id=key,goal="Theme = Dark; finish on Summary")
        if key=="return":
            values={"Theme":["Light","Dark"]}
            task["expected"]={"Theme":"Dark"}
        else:
            values={"Paper":["Glossy","Matte"]}
            task["reject"]="unknown"
        yield task, dict(title="Workspace",summary="Summary",lang="eng",mirror=False,
                         menu={label:{"fields":values} for label in ("Appearance","Display")})


def main():
    from playwright.sync_api import sync_playwright
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--case",action="append")
    args=cli.parse_args()
    apps=json.loads(frozen("catalog.json"))
    suite=[(c,apps[c["app"]]) for c in json.loads(frozen("cases.json"))] + list(probes())
    if args.case:
        if set(args.case)-{c["id"] for c,_ in suite}:
            cli.error("unknown case")
        suite=[pair for pair in suite if pair[0]["id"] in args.case]
    failed=[]
    with sync_playwright() as pw:
        browser=pw.chromium.launch(executable_path=os.environ.get("CHROME_BIN"),headless=True)
        for case,app in suite:
            ctx=browser.new_context(viewport={"width":720,"height":1050},device_scale_factor=1,service_workers="block")
            try:
                record=exercise(ctx,case,app)
                print(json.dumps(record,ensure_ascii=False),flush=True)
                if not record["success"]:
                    failed.append(case["id"])
            finally:
                ctx.close()
        browser.close()
    print(json.dumps({"total":len(suite),"failed":failed}))
    return int(bool(failed))


if __name__=="__main__":
    sys.exit(main())
