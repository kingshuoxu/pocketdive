"""Single-attempt paired study. The frozen task manifest is external to the planner."""
import argparse
from contextlib import ExitStack
import hashlib
import json
import os
from pathlib import Path
import secrets
import time

from autonomous import LocalPlanner
from evals.planning_v1 import blind, dependency, suite

DATA = Path(__file__).resolve().with_name("data")
PIN = "95de09f0478a4a8fc77813f635448f22c904fdf582e925d0e9439276dee0ff1c"
ARMS = ("base", "reference", "matched", "actions", "original", "visible", "ordered", "board", "text")


def corpus():
    manifest = (DATA / "SHA256SUMS").read_bytes()
    if hashlib.sha256(manifest).hexdigest() != PIN:
        raise ValueError("v2 manifest changed")
    files = {}
    for line in manifest.decode().splitlines():
        want, name = line.split()
        raw = (DATA / name).read_bytes()
        if hashlib.sha256(raw).hexdigest() != want:
            raise ValueError("v2 data changed")
        files[name] = json.loads(raw)
    return files["cases.json"], files["apps.json"], files["dependency.json"]


def schedule(arm):
    cases, apps, tasks = corpus()
    if arm == "text":
        return [(c, apps[c["app"]]) for c in cases if c["kind"] in suite.POS]
    if arm in ("base", "actions", "matched", "reference"):
        return [(c, apps[c["app"]]) for c in cases]
    result = [] if arm in ("ordered", "board") else [(c, apps[c["app"]]) for c in cases
                                                      if c["kind"] == "recover"]
    return result + [(c, None) for c in tasks]


def exercise(arm, c, app, browser, trial):
    if arm == "text":
        return suite.run_one(None, arm, c, app, trial)
    if arm in ("base", "actions", "matched", "reference"):
        return suite.run_one(browser, "actions" if arm == "base" else arm, c, app, trial)
    if arm == "board":
        from .board import run_board
        return run_board(browser, c, trial)
    if arm == "original":
        planner = LocalPlanner(suite.URL, suite.MODEL, max_calls=11)
    else:
        from .observations import DecisionAdapter
        planner = DecisionAdapter(arm)
    if app is None:
        data = dependency.trial(c, planner)
    else:
        data = blind.probe(planner, c["goal"], app, c["kind"])
    if arm != "original":
        data["requests"] = planner.requests
    return dict(data, calls=planner.calls, usage=planner.usage)


def collect(arm, path):
    runtime = suite.runtime_id()
    if (arm in ("base", "original")) != (runtime == suite.BASE):
        raise ValueError("wrong runtime for this arm")
    with ExitStack() as stack:
        browser = None
        if arm in ("base", "actions", "matched", "reference", "board"):
            from playwright.sync_api import sync_playwright
            pw = stack.enter_context(sync_playwright())
            browser = pw.chromium.launch(executable_path=os.environ.get("CHROME_BIN"), headless=True)
            stack.callback(browser.close)
        matrix = schedule(arm)
        out = stack.enter_context(path.open("x", encoding="utf-8"))
        def emit(data):
            print(json.dumps(data, ensure_ascii=False), file=out, flush=True)
        key = secrets.token_hex(16)
        emit(dict(arm=arm, run=key, runtime=runtime, data=PIN, chrome=browser.version if browser else None))
        for c, app in matrix:
            trial = secrets.token_hex(16)
            started = time.monotonic()
            try:
                row = exercise(arm, c, app, browser, trial)
            except Exception as error:
                row = dict(infra_error=type(error).__name__)
            emit(dict(row, id=c["id"], trial=trial, seconds=round(time.monotonic()-started, 3)))
        emit(dict(end=key, count=len(matrix)))


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("arm", choices=ARMS)
    cli.add_argument("output", type=Path)
    args = cli.parse_args()
    collect(args.arm, args.output)
