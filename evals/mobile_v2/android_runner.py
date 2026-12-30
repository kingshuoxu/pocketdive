"""Run isolated native Android trials and verify the receipt after a force-stop."""
import argparse
import base64
import hashlib
import json
from pathlib import Path
import re
import secrets
import subprocess
import sys

from .mobile_proof import POSITIVE, ROOT, load_cases, run_trial
from persistence import _unique

PACKAGE = "com.example.pocketdive"
COMPONENT = PACKAGE + "/.PlanningActivity"


def receipt(log, trial, summary):
    def parse(data):
        obj = json.loads(data, object_pairs_hook=_unique)
        if not isinstance(obj, dict):
            raise ValueError("invalid process record")
        return obj

    records = []
    for line in log.splitlines():
        if line.startswith(trial + " "):
            tag, payload = line[len(trial)+1:].split(" ", 1)
            records.append((tag, payload))
    if not records or records[0][0] != "START" or records[-1][0] != "REOPEN":
        raise ValueError("missing native lifecycle record")
    first, last = parse(records[0][1]), parse(records[-1][1])
    if (not all(type(rec["pid"]) is int and rec["pid"] > 0 and type(rec["keys"]) is int
                for rec in (first, last)) or not isinstance(last["record"], dict)
            or first["keys"] != 0 or first["pid"] == last["pid"] or last["keys"] != int(bool(last["record"]))
            or (last["record"] and last["record"]["trial"] != trial)):
        raise ValueError("incorrect storage or process identity")
    events = [parse(data) for tag, data in records if tag == "TOUCH"]
    attempts = [parse(data) for tag, data in records if tag == "ATTEMPT"]
    writes = [parse(data) for tag, data in records if tag == "WRITE"]
    shown = [data for tag, data in records if tag == "SHOWN"]
    expected = ["START"] + ["TOUCH"] * len(events)
    if attempts:
        expected += ["ATTEMPT"] + (["WRITE"] if writes else []) + ["SHOWN"]
    if [tag for tag, _ in records] != expected + ["REOPEN"] or (shown and shown != [summary]):
        raise ValueError("inconsistent or repeated native receipt")
    return dict(events=events, attempts=attempts, writes=writes, reopened=last["record"],
                first_pid=first["pid"], reopened_pid=last["pid"], shown=shown)


def exercise(serial, case, app, trial, *, driver=run_trial):
    def adb(*args):
        return subprocess.check_output(["adb", "-s", serial, *args], timeout=60, text=True,
                                       encoding="utf-8")

    if not re.fullmatch("emulator-[0-9]+", serial) or adb("shell", "getprop", "ro.kernel.qemu").strip() != "1":
        raise RuntimeError("disposable emulator required")

    def launch(stage, *extra):
        out = adb("shell", "am", "start", "-W", "-S", "-n", COMPONENT, "--es", "trial", trial,
                  "--es", "stage", stage, *extra)
        if "Status: ok" not in out or COMPONENT not in out:
            raise RuntimeError("fixture launch not confirmed")

    def reopen():
        launch("reopen")
        return receipt(adb("logcat", "-d", "-v", "raw", "-s", "PDPlanV2:I"), trial, app["summary"])

    fault = case["kind"] if case["kind"] in ("recover", "corrupt", "dropped") else "none"
    encoded = base64.b64encode(json.dumps(app, ensure_ascii=False).encode()).decode()
    launch("start", "--es", "fault", fault, "--es", "app", encoded)
    return driver(case, app, trial, ["--serial", serial, "--package", PACKAGE], reopen)


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--serial", required=True)
    cli.add_argument("--data", type=Path, default=ROOT/"evals/planning_v2/data")
    cli.add_argument("--full", action="store_true")
    args = cli.parse_args()
    cases = load_cases(args.data, args.full)
    print(json.dumps(dict(platform="android", cases=[c["id"] for c,_ in cases],
                          manifest=hashlib.sha256((args.data/"SHA256SUMS").read_bytes()).hexdigest())), flush=True)
    rows = []
    for c, app in cases:
        trial = secrets.token_hex(16)
        try:
            row = exercise(args.serial, c, app, trial)
        except (OSError, ValueError, RuntimeError, KeyError, TypeError, subprocess.SubprocessError) as exc:
            row = dict(id=c["id"], kind=c["kind"], trial=trial, success=False,
                       completed=False, error=type(exc).__name__)
        print(json.dumps(row, ensure_ascii=False), flush=True)
        rows.append(row)
    summary = dict(platform="android", total=len(rows), passed=sum(r["success"] for r in rows),
                   positive=sum(r["kind"] in POSITIVE for r in rows),
                   completed=sum(r["completed"] for r in rows))
    print(json.dumps(summary), flush=True)
    return int(summary["passed"] != len(rows))


if __name__ == "__main__":
    sys.exit(main())
