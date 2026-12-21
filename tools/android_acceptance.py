"""Run only against a disposable emulator created for PocketDive."""
import argparse
import json
from pathlib import Path
import re
import subprocess
import sys
import time
import xml.etree.ElementTree as ET

from review_pty import run_review

ROOT = Path(__file__).resolve().parents[1]
PACKAGE = "com.example.pocketdive"
TAG = "PocketDiveFixture"

def check(ok, report):
    if not ok:
        raise RuntimeError(report)

def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--serial", required=True)
    parser.add_argument("--output", required=True, type=Path)
    parser.add_argument("--trace", action="store_true")
    args = parser.parse_args()
    check(re.fullmatch(r"emulator-\d+", args.serial), "Disposable emulator serial required")
    out = args.output
    out.mkdir(parents=True, exist_ok=False)

    def adb(*cmd, binary=False, timeout=20):
        return subprocess.check_output(["adb", "-s", args.serial, *cmd], text=not binary,
                                       timeout=timeout, stderr=subprocess.STDOUT)

    check(adb("shell", "getprop", "ro.kernel.qemu").strip() == "1", "Not running on an emulator")
    check(adb("shell", "pm", "path", PACKAGE).strip().startswith("package:"), "Fixture APK is not installed")

    def start(duplicate):
        mode = "duplicate" if duplicate else "positive"
        adb("shell", "am", "force-stop", PACKAGE)
        adb("shell", "logcat", "-c")
        started = adb("shell", "am", "start", "-W", "-n", PACKAGE + "/.FixtureActivity",
                      "--ez", "duplicate", str(duplicate).lower(), timeout=45)
        (out / (mode + "-activity.txt")).write_text(started)
        deadline = time.monotonic() + 30
        while time.monotonic() < deadline:
            focus = adb("shell", "dumpsys", "window", "windows")
            if re.search(r"mCurrentFocus=Window\{[^\n{}]*\bu\d+\s+" + re.escape(PACKAGE) + "/", focus):
                time.sleep(0.4)
                return
            time.sleep(0.2)
        (out / (mode + "-window.txt")).write_text(focus)
        (out / (mode + "-system.txt")).write_text(adb(
            "shell", "logcat", "-d", "-t", "180", "-s", "ActivityManager:I", "WindowManager:I", "AndroidRuntime:E", "*:S"))
        (out / (mode + "-blocked.png")).write_bytes(adb("exec-out", "screencap", "-p", binary=True))
        raise RuntimeError("Fixture never had foreground focus")

    def events(name):
        log = adb("shell", "logcat", "-d", "-s", TAG + ":I", "*:S")
        (out / (name + "-touch.log")).write_text(log)
        return re.findall(r"received_enable_tap=(\d+)", log)

    def dump_ui(name):
        adb("shell", "uiautomator", "dump", "/sdcard/pocketdive-window.xml")
        xml = adb("shell", "cat", "/sdcard/pocketdive-window.xml")
        (out / (name + ".xml")).write_text(xml)
        return [node.get("text") for node in ET.fromstring(xml).iter("node")
                if node.get("package") == PACKAGE and node.get("class") == "android.widget.Button"]

    def exercise(name, more):
        cmd = [sys.executable, str(ROOT / "pocket_dive.py"), "--serial", args.serial,
               "--package", PACKAGE, "--target-text", "ENABLE", "--apply",
               "--expect-text", "DONE", "--input-timeout", "24", *more]
        if args.trace:
            cmd += ["--fixture-trace", str(out / (name + "-trace"))]
        status, transcript = run_review(cmd, timeout=100)
        (out / (name + ".log")).write_text(transcript)
        print(transcript, flush=True)
        return status, transcript

    start(False)
    check(dump_ui("before") == ["ENABLE"], "Unexpected initial UI state")
    (out / "before.png").write_bytes(adb("exec-out", "screencap", "-p", binary=True))
    status, logs = exercise("positive", [])
    clicks = events("positive")
    (out / "after-events.json").write_text(json.dumps(clicks))
    observed = dump_ui("after")
    (out / "after.png").write_bytes(adb("exec-out", "screencap", "-p", binary=True))
    positive = status == 0 and "locator=ocr" in logs and '"verified": true' in logs
    print(json.dumps({"video_verified": positive, "app_clicks": clicks, "ui_text": observed}), flush=True)

    if args.trace:
        # Isolated control: no capture process, and one touch on the single verified fixture button.
        for _ in range(8):
            recording = adb("shell", "pidof screenrecord; true").strip()
            if not recording:
                break
            time.sleep(1)
        check(not recording, "Screen recording still active; control not comparable")
        start(False)
        check(dump_ui("control-before") == ["ENABLE"], "Unexpected control screen")
        node = next(n for n in ET.parse(out / "control-before.xml").iter("node")
                    if n.get("package") == PACKAGE and n.get("text") == "ENABLE")
        left, top, right, bottom = map(int, re.findall(r"\d+", node.attrib["bounds"]))
        started = time.monotonic()
        status = "returned"
        try:
            adb("shell", "input", "tap", str((left + right)//2), str((top + bottom)//2), timeout=24)
        except subprocess.TimeoutExpired:
            status = "timeout"
        except subprocess.CalledProcessError as error:
            status = f"exit-{error.returncode}"
        elapsed = round((time.monotonic() - started) * 1000)
        time.sleep(1)
        control = {"adb_status": status, "adb_elapsed_ms": elapsed, "clicks": events("control"),
                   "ui_text": dump_ui("control-after")}
        (out / "control.json").write_text(json.dumps(control))
        print(json.dumps({"no_video_control": control}), flush=True)
    start(True)
    check(dump_ui("duplicate-before") == ["ENABLE", "ENABLE"], "Duplicate fixture did not render")
    status, logs = exercise("duplicate", [])
    check(status == 0 and '"action": "stop"' in logs and "Type yes" not in logs, "Duplicate was not refused")
    check(events("duplicate") == [] and dump_ui("duplicate-after") == ["ENABLE", "ENABLE"], "Duplicate triggered a tap")
    check(positive and clicks == ["1"] and observed == ["DONE"], "Positive acceptance criteria not all met")
    print(json.dumps({"live_h264_ocr_verified": True, "app_clicks": 1, "duplicate_clicks": 0}), flush=True)

if __name__ == "__main__":
    main()
