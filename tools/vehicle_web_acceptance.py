"""Exercise the unmodified OCR/gesture controller on isolated Chromium pages.

Only test routes are fulfilled. The adapter has no DOM access during gesture
selection. The storage oracle opens a new tab only after the controller stops
or requests independent proof. See docs/autonomous-agent.md for dependencies.
"""
import argparse
import json
import os
from pathlib import Path
import sys
import subprocess
import time
from urllib.parse import urlencode

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from autonomous import LocalPlanner, NativeSource, SafeStop, run_goal
from locator import label_key
from pocket_dive import decode_png, validate_action

FIXTURE = ROOT / "tests/vehicles"
ORIGIN = "http://127.0.0.1:17845/"  # intercepted in memory, no listening port


class BrowserScreen:
    def __init__(self, page, url):
        self.page = page
        self.url = url
        self.dispatches = 0
        self.captures = 0

    def assert_foreground(self):
        if self.page.is_closed() or self.page.url != self.url or self.page.context.pages != [self.page]:
            raise SafeStop("browser fixture lost foreground")

    def screenshot(self):
        self.assert_foreground()
        self.captures += 1
        return decode_png(self.page.screenshot())

    def act(self, frame, action):
        self.assert_foreground()
        validate_action(action)
        if action["action"] != "tap":
            raise SafeStop("unsupported input")
        self.dispatches += 1
        self.page.mouse.click(round(action["x"] * (frame.width - 1) / 999),
                              round(action["y"] * (frame.height - 1) / 999))


def run(context, case, model_actions=False):
    catalog = case["id"].startswith("UI")
    if catalog:
        html = (FIXTURE / "catalog.html").read_text()
        query = {k: case[k] for k in ("lang", "layout", "fault") if k in case}
        lang = case.get("lang", "eng")
        end = "结果" if lang == "chi_sim" else "results"
    else:
        html = (FIXTURE / "options.html").read_text().replace("LAYOUTS", (FIXTURE / "choices.json").read_text())
        # Give negatives a real, populated screen. They must stop before
        # even taking a screenshot, independent of available controls.
        query = {"variant": case["id"] if case["expected"] else
                 ("S05" if case["lang"] == "zh" else "S01")}
        lang = "chi_sim+eng" if case["lang"] == "zh" else "eng"
        end = case["terminal"]
    url = ORIGIN + ("?" + urlencode(query) if query else "")

    def serve(route):
        if route.request.url == url:
            route.fulfill(content_type="text/html; charset=utf-8", body=html)
        else:
            route.abort()

    context.route("**/*", serve)
    page = context.new_page()
    page.goto(url)
    screen = BrowserScreen(page, url)
    planner = LocalPlanner("http://127.0.0.1:8080/v1", "local-qwen", max_calls=10 if model_actions else 4,
                           model_actions=model_actions,
                           require_model_plan=case.get("require_model", False),
                           goal_profile="vehicle-filters" if catalog else None)
    observed = {}

    def reopen(deadline):
        if observed:
            raise RuntimeError("second request for persistence")
        observed.update(page.evaluate("({clicks:trail,writes})"))
        page.close()
        other = context.new_page()
        other.goto(url)
        observed.update(other.evaluate("({data:saved(),title:main.firstElementChild.textContent})"))
        return observed["data"] or {}

    started = time.monotonic()
    try:
        result = run_goal(screen, NativeSource(screen), planner, case["goal"], lang, 6, 150,
                          authorize=True, require_final_values=True, read_persisted=reopen,
                          emit=lambda _: None)
    except SafeStop as exc:
        result = {"completed": False, "reason": str(exc)}
        if model_actions:
            result.update(model_steps=len(planner.actions.steps), model_trace=planner.actions.steps)
    requested = bool(observed)
    if not requested:
        reopen(None)
    want = case.get("want") if catalog else case["expected"]
    actual = {label_key(k): label_key(v) for k,v in (observed["data"] or {}).items()}
    matches = bool(want and actual == {label_key(k): label_key(v) for k,v in want.items()}
                   and label_key(observed["title"]) == end)
    expected_clicks = ["Electric", "Price"]
    if case.get("fault") == "dropped-write":
        passed = (requested and not result["completed"] and result.get("persistence_verified") is False
                  and result.get("reason") == "persistence readback mismatch"
                  and observed["clicks"] == expected_clicks and observed["data"] is None
                  and observed["writes"] == 0)
    elif case.get("fault") == "wrong-visible":
        passed = (not requested and not result["completed"] and result.get("reason") == "terminal readback does not independently confirm every requested value"
                  and observed["clicks"] == expected_clicks and actual == {"fuel":"electric", "sort":"year"})
    elif want is None or case.get("layout") == "duplicate":
        passed = (not requested and not result["completed"] and not screen.dispatches and not planner.calls
                  and not observed["writes"] and observed["data"] is None
                  and (screen.captures == 0 if want is None else
                       result.get("reason") == ("ambiguous or missing setting value; no gesture" if model_actions
                                               else "ambiguous duplicate setting value; no gesture")))
    else:
        entry = case.get("layout") == "entry"
        passed = (requested and result["completed"] and result.get("persistence_verified") is True
                  and matches and observed["writes"] == 1
                  and screen.dispatches == len(observed["clicks"]) == len(want) + int(entry)
                  and (not entry or observed["clicks"][0] in ("Filters", "筛选")))
    if model_actions:
        passed = (passed and planner.vision_calls == 0
                  and len(planner.actions.steps) == screen.dispatches == len(observed["clicks"])
                  and planner.calls >= screen.dispatches
                  and [s["label"] for s in planner.actions.steps] == [label_key(t) for t in observed["clicks"]])
    return dict(id=case["id"], success=passed, persisted=matches, model_calls=planner.calls,
                clicks=observed["clicks"], captures=screen.captures, writes=observed["writes"], reopened=observed["data"],
                seconds=round(time.monotonic()-started, 2), result=result)


def main():
    from playwright.sync_api import sync_playwright, Error
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--case", action="append")
    parser.add_argument("--model-actions", action="store_true")
    args = parser.parse_args()
    cases = [row for name in ("vehicles-v1.json", "scenarios.json")
             for row in json.loads((FIXTURE / name).read_text())]
    if args.case:
        if set(args.case) - {c["id"] for c in cases}:
            parser.error("unknown case")
        cases = [c for c in cases if c["id"] in args.case]
    failures = []
    with sync_playwright() as pw:
        browser = pw.chromium.launch(executable_path=os.environ.get("CHROME_BIN"), headless=True)
        for case in cases:
            context = browser.new_context(viewport={"width":720, "height":1280}, device_scale_factor=1,
                                          service_workers="block")
            try:
                try:
                    record = run(context, case, args.model_actions)
                except (Error, OSError, ValueError, RuntimeError, subprocess.SubprocessError) as exc:
                    record = dict(id=case["id"], success=False, error=type(exc).__name__, detail=str(exc)[:240])
                print(json.dumps(record, ensure_ascii=False), flush=True)
                if not record["success"]:
                    failures.append(case["id"])
            finally:
                context.close()
        browser.close()
    print(json.dumps({"total":len(cases), "failed":failures}))
    return int(bool(failures))


if __name__ == "__main__":
    sys.exit(main())
