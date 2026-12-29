"""Cloud simulator harness for the allowlisted menu fixture.

The agent gets only a natural-language goal, language, and screenshot/gesture device.
The XCTest launch, journal and app storage belong exclusively to this harness.
"""
import argparse
import base64
import hashlib
import json
import os
from pathlib import Path
import plistlib
import re
import secrets
import subprocess
import tempfile
import time
import xml.etree.ElementTree as ET

from tools.ios_acceptance import BUNDLE, SERVER, request
from tools.long_task_acceptance import (
    configure_ios_wda, connect_ios_wda, prebuild_wda, wda_project,
)
from evals.mobile_v2.mobile_proof import POSITIVE, load_cases, run_trial

DATA = Path(__file__).resolve().parents[1] / "planning_v2" / "data"


def ordered_menu(name, node):
    # JSON object order is not preserved by Swift's keyed decoding containers.
    fields, children = [], []
    if "fields" in node:
        fields = [dict(name=k, options=v) for k, v in node["fields"].items()]
    else:
        children = [ordered_menu(k, v) for k, v in node.items()]
    return dict(name=name, fields=fields, children=children)


def catalog(app, kind):
    data = dict(root=ordered_menu(app["title"], app["menu"]), summary=app["summary"],
                chinese=app["lang"] == "chi_sim", mirror=app["mirror"],
                fault=kind if kind in ("recover", "dropped", "corrupt") else "")
    return base64.b64encode(json.dumps(data, ensure_ascii=False).encode()).decode()


def simulator_check(udid, fixture):
    devices = json.loads(subprocess.check_output(
        ["xcrun", "simctl", "list", "devices", "booted", "-j"], timeout=180))["devices"]
    if not any("iOS-" in version and d["udid"] == udid and d["state"] == "Booted"
               and re.fullmatch(r"PocketDive-[0-9a-fA-F-]{36}", d.get("name", ""))
               for version, group in devices.items() for d in group):
        raise RuntimeError("a booted disposable iOS simulator is required")
    info = plistlib.loads((fixture / "Info.plist").read_bytes())
    if (info.get("CFBundleIdentifier") != BUNDLE or info.get("CFBundleExecutable") != "PocketDiveFixture"
            or info.get("PDPlanningFixture") != "v2"):
        raise ValueError("fixture plist mismatch")


def session_check(sid, udid):
    response = request("/session/" + sid + "/appium/capabilities", timeout=30)
    caps = response.get("capabilities", response)
    if (caps.get("udid") or caps.get("appium:udid")) != udid:
        raise RuntimeError("Appium session on another device")


def unique(items):
    if len(items) != len(dict(items)):
        raise ValueError("duplicate key in native record")
    return dict(items)


def receipt(path, trial):
    if path.is_symlink() or not path.is_file() or path.stat().st_size > 65536:
        raise ValueError("missing or oversized native record")
    value = json.loads(path.read_bytes(), object_pairs_hook=unique)
    if not isinstance(value, dict) or value.get("trial") != trial:
        raise ValueError("cross-trial native record")
    return value


def check_heading(xml, trial, instance, title):
    if not isinstance(instance, str) or not re.fullmatch(r"[a-fA-F0-9-]{36}", instance):
        raise ValueError("missing launch identity")
    matches = [n for n in ET.fromstring(xml).iter()
               if n.attrib.get("name", "").startswith("pd-v2-")]
    if (len(matches) != 1 or matches[0].get("name") != f"pd-v2-{trial}-{instance}"
            or matches[0].get("label") != title or matches[0].get("visible") != "true"):
        raise RuntimeError("native heading or launch identity mismatch")


class IOSFixture:
    def __init__(self, sid, udid, trial):
        self.session = "/session/" + sid
        self.trial = trial
        self.reopened = False
        data = subprocess.check_output(
            ["xcrun", "simctl", "get_app_container", udid, BUNDLE, "data"],
            text=True, timeout=90).strip()
        if not Path(data).is_absolute() or not re.fullmatch("[a-f0-9]{32}", trial):
            raise ValueError("invalid container or trial")
        self.folder = Path(data) / "Documents" / trial

    def command(self, name, args=None, timeout=20):
        return request(self.session + "/execute/sync", {"script": "mobile: " + name,
                       "args": [args] if args else []}, timeout=timeout)

    def stop(self):
        target = {"bundleId": BUNDLE}
        state = self.command("queryAppState", target)
        if type(state) is not int or state not in (1, 2, 3, 4):
            raise RuntimeError("unknown app state")
        if state != 1:
            self.command("terminateApp", target)
            state = self.command("queryAppState", target)
            if type(state) is not int or state != 1:
                raise RuntimeError("app did not stop")

    def foreground(self):
        if self.command("activeAppInfo").get("bundleId") != BUNDLE:
            raise RuntimeError("wrong foreground bundle")

    def launch(self, flags):
        try:
            self.command("launchApp", {"bundleId": BUNDLE, "arguments": ["--trial", self.trial, *flags]},
                         timeout=45 if self.reopened else 180)
        except RuntimeError as error:
            # As in long_task_acceptance, an explicit XCTest timeout can follow
            # a successful launch. Never resend a launch or a gesture. Require
            # all foreground, fresh identity and storage checks to still pass.
            if not (str(error).startswith("Appium reported HTTP 400:")
                    and "XCTDaemonErrorDomain" in str(error)
                    and "Timed out attempting to launch app" in str(error)
                    and self.command("queryAppState", {"bundleId": BUNDLE}) == 4):
                raise
        self.foreground()

    def journal(self):
        record = receipt(self.folder / "journal.json", self.trial)
        check_heading(request(self.session + "/source", timeout=20), self.trial,
                      record["instance"], record["title"])
        return record

    def start(self, app, kind):
        self.stop()
        if self.folder.exists() or self.folder.is_symlink():
            raise RuntimeError("reused trial")
        self.launch(["--catalog", catalog(app, kind)])
        initial = self.journal()
        if ({f.name for f in self.folder.iterdir()} != {"journal.json"}
                or any(initial[k] != [] for k in ("events", "attempts", "writes"))):
            raise RuntimeError("not an empty fixture")
        self.instance, self.pid = initial["instance"], initial["pid"]
        self.summary = app["summary"]

    def reopen(self):
        if self.reopened:
            raise RuntimeError("repeated reopen")
        self.reopened = True
        self.foreground()
        entry = self.journal()
        if entry["instance"] != self.instance or entry["pid"] != self.pid:
            raise RuntimeError("original app process changed")
        if entry["attempts"] and entry["title"] != self.summary:
            raise RuntimeError("write without native terminal")
        self.stop()
        # Read the panel while the original process is stopped, then have an
        # independent fresh process load that same file without a menu or goal.
        panel_file = self.folder / "panel.json"
        stored = receipt(panel_file, self.trial) if panel_file.exists() else {}
        before = {"journal.json", "panel.json"} if stored else {"journal.json"}
        if {f.name for f in self.folder.iterdir()} != before:
            raise RuntimeError("unexpected entries in private trial directory")
        self.launch(["--reopen"])
        proof = receipt(self.folder / "reopened.json", self.trial)
        if (proof["instance"] == self.instance or proof["pid"] == self.pid or proof.get("panel", {}) != stored
                or receipt(self.folder / "journal.json", self.trial) != entry
                or {f.name for f in self.folder.iterdir()} != before | {"reopened.json"}
                or (stored and receipt(panel_file, self.trial) != stored)):
            raise RuntimeError("fresh process disagrees with native state")
        check_heading(request(self.session + "/source", timeout=20), self.trial,
                      proof["instance"], stored.get("summary", "Empty"))
        self.foreground()
        return dict(events=entry["events"], attempts=entry["attempts"], writes=entry["writes"],
                    reopened=stored, initial_keys=0, reopened_keys=int(bool(stored)),
                    first_pid=self.pid, reopened_pid=proof["pid"],
                    shown=[entry["title"]] if entry["attempts"] else [],
                    instance=self.instance, reopened_instance=proof["instance"])


def run_cases(args, sid, cases, out):
    def emit(record):
        text = json.dumps(record, ensure_ascii=False)
        print(text, file=out, flush=True)
        print(text, flush=True)

    device_args = ["--ios-session", sid, "--ios-appium", SERVER, "--package", BUNDLE]
    header = dict(platform="ios", cases=[c["id"] for c, _ in cases],
                  manifest=hashlib.sha256((DATA / "SHA256SUMS").read_bytes()).hexdigest())
    emit(header)
    passed = completed = 0
    for case, app in cases:
        trial = secrets.token_hex(16)
        start = time.monotonic()
        try:
            fixture = IOSFixture(sid, args.simulator, trial)
            fixture.start(app, case["kind"])
            row = run_trial(case, app, trial, device_args, fixture.reopen)
            if not fixture.reopened:
                raise RuntimeError("missing persistence or forensic readback")
        except Exception as exc:
            row = dict(id=case["id"], trial=trial, kind=case["kind"], success=False,
                       completed=False, error=type(exc).__name__,
                       detail=str(exc)[:220] if isinstance(exc, (ValueError, RuntimeError)) else None)
        row.update(platform="ios", elapsed=round(time.monotonic() - start, 3))
        emit(row)
        passed += int(row.get("success") is True)
        completed += int(row.get("completed") is True)
    summary = dict(platform="ios", total=len(cases), passed=passed,
                   positive=sum(c["kind"] in POSITIVE for c, _ in cases), completed=completed)
    emit(summary)
    return int(not cases or passed != len(cases))


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--simulator", required=True)
    cli.add_argument("--fixture", type=Path, required=True)
    cli.add_argument("--out", type=Path, required=True)
    cli.add_argument("--full", action="store_true")
    args = cli.parse_args()
    cases = load_cases(DATA, full=args.full)
    print("Verifying disposable simulator identity and fixture", flush=True)
    simulator_check(args.simulator, args.fixture)
    with args.out.open("x", encoding="utf-8") as out, tempfile.TemporaryDirectory(prefix="pd-wda-") as d:
        subprocess.run(["xcrun", "simctl", "install", args.simulator, str(args.fixture.resolve())],
                       check=True, timeout=240)
        prebuild_wda(args.simulator, wda_project(os.environ["APPIUM_HOME"]), Path(d))
        sid = connect_ios_wda(args.simulator, Path(d))
        try:
            session_check(sid, args.simulator)
            configure_ios_wda(sid)
            return run_cases(args, sid, cases, out)
        finally:
            request("/session/" + sid, method="DELETE", timeout=60)


if __name__ == "__main__":
    raise SystemExit(main())
