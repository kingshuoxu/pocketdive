"""The matrix and all raw trial output. Run from the repository root with -m."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import secrets
import time

from autonomous import LocalPlanner, SafeStop, compile_operator_goal
from tools.planner_benchmark import exact_model_set
from .blind import probe

BASE = "c3a78a542eb219799a8b85f5c9a7f83c0e2fcee3"
HERE = Path(__file__).resolve().parent
MODEL = "local-qwen"
URL = "http://127.0.0.1:8080/v1"
HASHES = {
    "apps.json": "24ef724cc0072899f9271a704eee3da83266e34e91b7e96da352c149c4d729b5",
    "cases.json": "d1bbfe7b8313abc24db2c7b7825c867d2135564e443c3317edc6ef6c4722c9fa",
    "fixture.html": "097a8097c0b711cb989e0f00106963bf948cd952b67b7fc917ffd80eee69ef88",
}
POS = {"explore", "direct", "recover"}
OFFLINE = ("text", "blind")
UI = ("reference", "rules", "matched", "default", "plan", "actions", "joint")
NO_MODEL = {"reference", "rules", "matched"}


def frozen(name):
    data = (HERE / name).read_bytes()
    if hashlib.sha256(data).hexdigest() != HASHES[name]:
        raise ValueError("changed v1 input: " + name)
    return data.decode()


def corpus():
    cases, apps = json.loads(frozen("cases.json")), json.loads(frozen("apps.json"))
    frozen("fixture.html")
    if len({c["id"] for c in cases}) != len(cases):
        raise ValueError("duplicate case")
    return cases, apps


def schedule(cases, arm):
    for c in cases:
        if c["kind"] in POS or (arm == "text" and c["kind"] == "language"):
            yield c
        elif arm in UI and c["kind"] != "language":
            yield c


def text_only(planner, goal):
    try:
        compiled, terminal = compile_operator_goal(goal)
    except SafeStop:
        compiled = terminal = None
    data = dict(compiler=compiled, terminal=terminal, extracted=None)
    try:
        data["extracted"] = exact_model_set(planner.propose_contract(goal))
    except (OSError, SafeStop, ValueError, KeyError, TypeError, IndexError) as error:
        data["error"] = type(error).__name__
    return data


def run_one(browser, arm, c, app, trial):
    if arm in OFFLINE:
        planner = LocalPlanner(URL, MODEL, max_calls=1 if arm == "text" else 11)
        data = (text_only(planner, c["goal"]) if arm == "text"
                else probe(planner, c["goal"], app, c["kind"]))
        return dict(**data, calls=planner.calls, usage=planner.usage)
    from .browser import exercise
    ctx = browser.new_context(viewport={"width": 720, "height": 1050},
                              device_scale_factor=1, service_workers="block")
    try:
        return exercise(ctx, arm, c, app, trial)
    finally:
        ctx.close()


def runtime_id():
    """Resolve the tested runtime by contents, including when delivered as a source archive."""
    root = HERE.parents[1]
    files = sorted(root.glob("*.py")) + [root / "tools" / name for name in
                                        ("planner_benchmark.py", "vehicle_web_acceptance.py")]
    digest = hashlib.sha256()
    for file in files:
        digest.update(file.relative_to(root).as_posix().encode() + b"\0"
                      + hashlib.sha256(file.read_bytes()).digest())
    value = digest.hexdigest()
    if value == "a9e2c216ed9a57053814d6682c2d470961df6e4dc7fda6d7c171bfc45a62ffdf":
        return BASE
    return "runtime-sha256:" + value


def collect(browser, arm, out):
    cases, apps = corpus()
    header = dict(arm=arm, base=runtime_id(), dataset=HASHES, model=None if arm in NO_MODEL else MODEL,
                  chromium=browser.version if browser else None, run=secrets.token_hex(16))
    def save(obj):
        out.write(json.dumps(obj, ensure_ascii=False) + "\n")
        out.flush()
    save({"header": header})
    count = 0
    for c in schedule(cases, arm):
        started = time.monotonic()
        trial = secrets.token_hex(16)
        try:
            row = run_one(browser, arm, c, apps[c["app"]], trial)
        except Exception as exc:
            # Infrastructure failures stay in the denominator. Never retry a trial.
            row = {"infra_error": type(exc).__name__}
        save(dict(id=c["id"], trial=trial, seconds=round(time.monotonic()-started, 3), **row))
        count += 1
    save({"end": header["run"], "count": count})


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("arm", choices=OFFLINE + UI)
    cli.add_argument("out", type=Path, help="fresh path, never overwritten")
    args = cli.parse_args()
    corpus()
    if args.arm not in NO_MODEL:
        from urllib.request import ProxyHandler, build_opener
        from pocket_dive import NoRedirect
        with build_opener(ProxyHandler({}), NoRedirect()).open(
                "http://127.0.0.1:8080/health", timeout=5) as reply:
            if json.load(reply).get("status") != "ok":
                raise RuntimeError("loopback model is not ready")
    with args.out.open("x", encoding="utf-8") as out:
        if args.arm in OFFLINE:
            collect(None, args.arm, out)
        else:
            from playwright.sync_api import sync_playwright
            with sync_playwright() as pw:
                browser = pw.chromium.launch(executable_path=os.environ.get("CHROME_BIN"), headless=True)
                try:
                    collect(browser, args.arm, out)
                finally:
                    browser.close()


if __name__ == "__main__":
    main()
