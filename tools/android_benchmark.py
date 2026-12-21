"""Measure OCR actions on a clean, dedicated emulator and our own synthetic UI."""
import argparse
from base64 import urlsafe_b64encode
from collections import Counter
import json
from pathlib import Path
import re
from statistics import median, quantiles
import subprocess
import sys
import time
import xml.etree.ElementTree as ET

from benchmark_cases import singles, routes
from benchmark_holdout import unseen_singles, unseen_routes
from benchmark_holdout_v2 import unseen_singles_v2, unseen_routes_v2
from benchmark_holdout_v3 import unseen_singles_v3, unseen_routes_v3
from review_pty import run_review

ROOT = Path(__file__).resolve().parents[1]
PACKAGE = "com.example.pocketdive"
TAG = "PocketDiveBench"


def json_lines(text):
    for line in text.splitlines():
        if line.startswith("{"):
            try:
                obj = json.loads(line)
            except json.JSONDecodeError:
                continue
            if isinstance(obj, dict):
                yield obj


def grade(step, page, before, after, status, logs, marker_visible):
    observed = list(json_lines(logs))
    taps = re.findall(r"clicked page=(\d+) slot=(\d+)", after[len(before):])
    down = re.findall(r"down page=(\d+)", after[len(before):])
    if step.expected_slot is None:
        if taps or down:
            return "wrong_tap"
        if status == 0 and any(e.get("action") == "stop" for e in observed):
            return "correct_abstention"
        return "unverified"
    if taps and taps != [(str(page), str(step.expected_slot))]:
        return "wrong_tap"
    if len(down) > 1 or down and not taps:
        return "wrong_tap"
    if taps and down == [str(page)]:
        if status == 0 and marker_visible and any(e.get("verified") is True for e in observed):
            return "correct_tap_verified"
        return "correct_tap_unverified"
    if status == 0 and any(e.get("action") == "stop" for e in observed):
        return "missed_target"
    if "screen changed while reviewing" in logs or "lossless screen changed" in logs or "screen disagree" in logs:
        return "guard_stop"
    return "unverified"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--serial", required=True)
    parser.add_argument("--output", required=True, type=Path)
    parser.add_argument("--suite", choices=("development", "holdout", "holdout_v2", "holdout_v3"), default="development")
    parser.add_argument("--cli", type=Path, default=ROOT / "pocket_dive.py")
    args = parser.parse_args()
    if not re.fullmatch(r"emulator-\d+", args.serial):
        parser.error("Dedicated emulator required")
    args.output.mkdir(parents=True, exist_ok=False)

    def adb(*cmd, timeout=15):
        return subprocess.check_output(["adb", "-s", args.serial, *cmd], stderr=subprocess.STDOUT,
                                       text=True, timeout=timeout)
    if adb("shell", "getprop", "ro.kernel.qemu").strip() != "1":
        raise RuntimeError("Not an emulator")
    if not adb("shell", "pm", "path", PACKAGE).strip().startswith("package:"):
        raise RuntimeError("Install the fixture first")

    def log():
        result = adb("shell", "logcat", "-d", "-v", "raw", "-s", TAG + ":I", "*:S")
        return "\n".join(line for line in result.splitlines() if not line.startswith("---------")) + "\n"

    def visible(marker):
        response = adb("shell", "uiautomator", "dump", "/sdcard/pocket-bench.xml")
        if "dumped" not in response.lower():
            return False
        xml = adb("shell", "cat", "/sdcard/pocket-bench.xml")
        return any(n.get("package") == PACKAGE and n.get("text") == marker
                   for n in ET.fromstring(xml).iter("node"))

    def start(pages):
        adb("shell", "am", "force-stop", PACKAGE)
        adb("shell", "logcat", "-c")
        token = urlsafe_b64encode(json.dumps(pages, ensure_ascii=False).encode()).decode()
        launch = adb("shell", "am", "start", "-W", "-n", PACKAGE + "/.BenchmarkActivity",
                     "--es", "scenario", token, timeout=25)
        if "Status: ok" not in launch or "rendered page=0" not in log():
            raise RuntimeError("fixture failed to render")
        time.sleep(.4)

    def diagnose(language):
        # Development-only, synthetic app pixels. Never use this bypass to click.
        snap = subprocess.check_output(["adb","-s",args.serial,"exec-out","screencap","-p"], timeout=12)
        result = subprocess.check_output(["tesseract","stdin","stdout","-l",language,"--psm","11","tsv"],
                                         input=snap, stderr=subprocess.DEVNULL, timeout=12)
        words = []
        for line in result.decode("utf-8",errors="replace").splitlines():
            cols = line.split("\t",11)
            if len(cols) == 12 and cols[0] == "5" and cols[11].strip():
                words.append([cols[11][:50],cols[10]])
        return words[:20]

    def scenario(name, family, pages, steps):
        records = []
        overall_start = time.monotonic()
        try:
            start(pages)
        except (OSError, subprocess.SubprocessError, RuntimeError) as error:
            return {"id":name,"family":family,"steps":[],"planned":len(steps),
                    "complete":False,"error":str(error)}
        for idx, step in enumerate(steps):
            command = [sys.executable, str(args.cli.resolve()), "--serial", args.serial,
                       "--package", PACKAGE, "--target-text", step.target, "--apply", "--lang", step.language]
            if step.region:
                command += ["--target-region", step.region]
            if step.expected_slot is not None:
                command += ["--expect-text", pages[idx+1]["marker"]]
            try:
                baseline = log()
                began = time.monotonic()
                status, transcript = run_review(command, timeout=45)
                duration_ms = round((time.monotonic()-began)*1000)
                now = log()
                if not now.startswith(baseline):
                    raise RuntimeError("App event log changed unexpectedly")
                # UIAutomator is independent of OCR and app click logs. For routes, only
                # use it on the terminal step to limit its effect on inter-step timing.
                inspect = step.expected_slot is not None and (family != "scripted_route" or idx+1 == len(steps))
                marker_visible = visible(pages[idx+1]["marker"]) if inspect else True
                grade_name = grade(step, idx, baseline, now, status, transcript, marker_visible)
                (args.output / f"{name}-{idx+1}.log").write_text(transcript)
                records.append({"status":grade_name,"duration_ms":duration_ms,"expected_slot":step.expected_slot,
                                "target":step.target})
            except (OSError, subprocess.SubprocessError, RuntimeError, ET.ParseError) as error:
                records.append({"status":"unverified","error":str(error)})
                break
            if grade_name not in {"correct_tap_verified", "correct_abstention"}:
                if args.suite == "development":
                    records[-1]["cli_failure"] = next((s for s in reversed(transcript.splitlines())
                                                        if "Stopped:" in s or '"action": "stop"' in s), "")[-300:]
                    try:
                        records[-1]["diagnostic_words"] = diagnose(step.language)
                    except (OSError, subprocess.SubprocessError):
                        records[-1]["diagnostic_words"] = []
                break
        return {"id":name,"family":family,"steps":records,"planned":len(steps),
                "complete":len(records) == len(steps) and all(
                    r["status"] in {"correct_tap_verified", "correct_abstention"} for r in records),
                "elapsed_ms":round((time.monotonic()-overall_start)*1000)}

    results = []
    suites = {"development": (singles,routes), "holdout": (unseen_singles,unseen_routes),
              "holdout_v2": (unseen_singles_v2,unseen_routes_v2),
              "holdout_v3": (unseen_singles_v3,unseen_routes_v3)}
    single_cases, route_cases = suites[args.suite]
    corpus = [*single_cases(),*route_cases()]
    for case in corpus:
        result = scenario(*case)
        results.append(result)
        print("BENCH_CASE " + json.dumps(result, ensure_ascii=False), flush=True)
    single = [x for x in results if x["family"] != "scripted_route"]
    route = [x for x in results if x["family"] == "scripted_route"]
    counts = Counter(c["steps"][0]["status"] if c["steps"] else "unverified" for c in single)
    timing = [s["duration_ms"] for c in single for s in c["steps"] if s["status"] == "correct_tap_verified"]
    positive_ids = {x[0] for x in corpus if x[1] != "scripted_route" and x[3][0].expected_slot is not None}
    summary = {"suite":args.suite,"single_total":len(single),"single_counts":dict(counts),
               "single_correct":sum(c["complete"] for c in single),
               "eligible_total":len(positive_ids),
               "eligible_verified":sum(c["complete"] and c["id"] in positive_ids for c in single),
               "single_median_cli_ms":round(median(timing)) if timing else None,
               "single_p90_cli_ms":round(quantiles(timing,n=10,method="inclusive")[8]) if len(timing)>1 else None,
               "route_total":len(route),"route_complete":sum(c["complete"] for c in route),
               "route_verified_steps":sum(s["status"]=="correct_tap_verified" for c in route for s in c["steps"]),
               "route_planned_steps":sum(c["planned"] for c in route),
               "route_wrong_taps":sum(s["status"]=="wrong_tap" for c in route for s in c["steps"])}
    if args.suite.startswith("holdout"):
        summary["acceptance"] = (summary["single_correct"] >= 36 and summary["eligible_verified"] >= 26
                                 and counts["wrong_tap"] == 0 and summary["route_wrong_taps"] == 0)
    (args.output / "results.json").write_text(json.dumps({"summary":summary,"cases":results}, ensure_ascii=False, indent=2))
    print("BENCH_SUMMARY " + json.dumps(summary), flush=True)
    if not any(x["steps"] for x in results):
        raise RuntimeError("No benchmark cases ran")


if __name__ == "__main__":
    main()
