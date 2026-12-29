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
from persistence import _unique

DATASETS = {
    "v2": ("data", "95de09f0478a4a8fc77813f635448f22c904fdf582e925d0e9439276dee0ff1c"),
    "v3": ("reserve", "4b3e0d60cc1ff6011c0b71822f5aac85b8b6f19ba1d292fbb7745e3e31418280"),
    "v4": ("phrasing", "1a556215924debe44733ea5d3fe143148f38032d6a0fb6f6781dc83bb38915cc"),
    "v5": ("templates", "b4ab399a14fdc07088c70b3619d00d79569eca42b582b870d41491479df266cb"),
    "v6": ("generalization", "98d99e5d82a47a0d0f5b803c3e81e92057fa0a62bcd378ff1dd7c46aa8460f1e"),
    "v7": ("transfer", "17204d04ef39deb080d05fc8a0b78da2f2065a31860b57dcb9cb172acde5fa9d"),
    "v8": ("confirmation", "495631fed93b1db9dbf098196e04fab28c33257ca389c0d4aaf288027c7a1657"),
    "v9": ("replication", "377b0c2a6bad8cd9bc20223a90e26501f6835465f2edd0ad42d3d0b7ab25c083"),
    "v10": ("validation", "6a480c060b98e5de6b827bf5c4595aaf8d3cb68c9e2e3a63a173a684e1901b62"),
}
version = os.environ.get("PD_PLANNING_SET", "v2")
directory, PIN = DATASETS[version]
DATA = Path(__file__).resolve().with_name(directory)
ARMS = ("base", "reference", "matched", "actions", "original", "visible", "ordered", "board", "text", "graph_rules", "flow")


def corpus():
    manifest = (DATA / "SHA256SUMS").read_bytes()
    if hashlib.sha256(manifest).hexdigest() != PIN:
        raise ValueError("frozen manifest changed")
    files = {}
    for line in manifest.decode().splitlines():
        want, name = line.split()
        raw = (DATA / name).read_bytes()
        if hashlib.sha256(raw).hexdigest() != want:
            raise ValueError("frozen data changed")
        files[name] = json.loads(raw, object_pairs_hook=_unique)
    names = [c["id"] for c in files["cases.json"] + files["dependency.json"]]
    if len(names) != len(set(names)):
        raise ValueError("duplicate identifier")
    return files["cases.json"], files["apps.json"], files["dependency.json"]


def schedule(arm):
    cases, apps, tasks = corpus()
    if arm == "flow":
        return [(c, apps[c["app"]]) for c in cases if c["kind"] in ("explore", "direct")]
    if arm == "text":
        return [(c, apps[c["app"]]) for c in cases if c["kind"] in suite.POS]
    if arm in ("base", "actions", "matched", "reference"):
        return [(c, apps[c["app"]]) for c in cases]
    result = [] if arm in ("ordered", "board", "graph_rules") else [(c, apps[c["app"]]) for c in cases
                                                      if c["kind"] == "recover"]
    return result + [(c, None) for c in tasks]


def exercise(arm, c, app, browser, trial):
    if arm == "text":
        return suite.run_one(None, arm, c, app, trial)
    if arm in ("base", "actions", "matched", "reference"):
        return suite.run_one(browser, "actions" if arm == "base" else arm, c, app, trial)
    if arm in ("board", "graph_rules"):
        from .board import run_board
        return run_board(browser, c, trial, rules=(arm == "graph_rules"))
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
        if arm in ("base", "actions", "matched", "reference", "board", "graph_rules"):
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
        if suite.runtime_id() != runtime:
            raise RuntimeError("runtime changed during collection")
        emit(dict(end=key, count=len(matrix)))


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("arm", choices=ARMS)
    cli.add_argument("output", type=Path)
    args = cli.parse_args()
    collect(args.arm, args.output)
