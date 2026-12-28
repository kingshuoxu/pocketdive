"""End-to-end, isolated Android test of the public persistence protocol.

The app never receives the expected selections. Each case has its own storage
and is stopped before the readback activity is started. Do not replay input.
"""
import argparse
import json
import re
import secrets
import subprocess
import sys
import threading
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PACKAGE = "com.example.pocketdive"
COMPONENT = PACKAGE + "/.CarMarketActivity"
EXPLICIT = "Set Fuel to Electric, Sort to Price, then finish on Results."
SPOKEN = "Show me electric cars sorted by price and leave the results open."
MODES = ("normal", "drop", "wrong", "entry", "free")


def observations(log, trial):
    # Only the newly launched fixture's receipt can count. Never log the
    # unfiltered device log or use any planner-provided field values.
    messages = [line.split("MarketCheck: " + trial + " ", 1)[1].strip()
                for line in log.splitlines() if "MarketCheck: " + trial + " " in line]
    receipts = [msg for msg in messages if msg.startswith("REOPEN ")]
    if len(receipts) != 1:
        raise ValueError("missing or ambiguous relaunch receipt")
    match = re.fullmatch(r"REOPEN fuel=(\w+) sort=(\w+)", receipts[0])
    if not match:
        raise ValueError("invalid relaunch receipt")
    return dict(zip(("fuel", "sort"), match.groups())), messages


def run(serial, mode, model_actions=False):
    def adb(*args):
        return subprocess.check_output(["adb", "-s", serial, *args], text=True, timeout=60)

    if not re.fullmatch(r"emulator-\d+", serial) or adb("shell", "getprop", "ro.kernel.qemu").strip() != "1":
        raise RuntimeError("requires the disposable emulator")
    trial = secrets.token_hex(8)

    def launch(stage):
        out = adb("shell", "am", "start", "-W", "-S", "-n", COMPONENT,
                  "--es", "trial", trial, "--es", "mode", stage)
        if "Status: ok" not in out or COMPONENT not in out:
            raise RuntimeError("fixture launch not confirmed")

    def reopen():
        launch("reopen")
        return observations(adb("logcat", "-d", "-s", "MarketCheck:I"), trial)

    launch(mode)
    command = [sys.executable, "-u", "autonomous.py", "--serial", serial,
               "--package", PACKAGE, "--capture", "native", "--authorize-sandbox",
               "--planner-model", "local-qwen", "--verify-persistence", "--seconds", "180",
               "--max-steps", "5", "--goal", SPOKEN if mode == "free" else EXPLICIT]
    if model_actions:
        command.append("--model-actions")
    if mode == "free":
        command.extend(["--goal-profile", "vehicle-filters"])
    fields, audit, result = None, None, {}
    with subprocess.Popen(command, cwd=ROOT, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                          text=True, encoding="utf-8") as proc:
        timer = threading.Timer(250, proc.kill)
        timer.start()
        try:
            for line in proc.stdout:
                event = json.loads(line)
                if "persistence_request" in event:
                    if fields is not None:
                        raise RuntimeError("second readback request")
                    fields, audit = reopen()
                    response = {"challenge": event["persistence_request"], "fields": fields}
                    print(json.dumps(response), file=proc.stdin, flush=True)
                elif "completed" in event:
                    result = event
            code = proc.wait(timeout=10)
        finally:
            timer.cancel()
            if proc.poll() is None:
                proc.kill()
    requested = fields is not None
    if not requested:
        fields, audit = reopen()
    expected_taps = (["Filters"] if mode == "entry" else []) + ["Electric", "Price"]
    expected_audit = [f"CHOICE {i} {label}" for i, label in enumerate(expected_taps, 1)]
    expected_audit.append("WRITE false" if mode == "drop" else "WRITE true")
    fuel = "EMPTY" if mode == "drop" else "Electric"
    sort = {"drop": "EMPTY", "wrong": "Year"}.get(mode, "Price")
    expected_audit.append(f"REOPEN fuel={fuel} sort={sort}")
    if mode == "wrong":
        passed = (not requested and result.get("reason") == "terminal readback does not independently confirm every requested value"
                  and result.get("completed") is False and code == 1)
    elif mode == "drop":
        passed = (requested and result.get("completed") is False and code == 1
                  and result.get("reason") == "persistence readback mismatch"
                  and result.get("persistence_verified") is False)
    else:
        passed = (requested and result.get("completed") is True and code == 0
                  and result.get("persistence_verified") is True
                  and result.get("completion_evidence") == "persisted-state-readback")
    if model_actions:
        passed = (passed and result.get("plan_source") == "model-actions"
                  and result.get("model_calls", 0) >= len(expected_taps)
                  and result.get("model_steps") == len(expected_taps)
                  and result.get("vision_calls") == 0
                  and [s["label"] for s in result.get("model_trace", [])] ==
                      [label.casefold() for label in expected_taps])
    return dict(case=mode, success=passed and audit == expected_audit, audit=audit, result=result)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--serial", required=True)
    parser.add_argument("--case", choices=MODES, action="append")
    parser.add_argument("--model-actions", action="store_true")
    args = parser.parse_args()
    ok = True
    for mode in args.case or MODES:
        try:
            record = run(args.serial, mode, args.model_actions)
        except (OSError, RuntimeError, ValueError, subprocess.SubprocessError) as exc:
            record = dict(case=mode, success=False, error=type(exc).__name__)
        print(json.dumps(record, ensure_ascii=False), flush=True)
        ok &= record["success"]
    sys.exit(0 if ok else 1)
