"""Host-side receipt and harness tests. Does not require Appium or a simulator."""
import base64
from contextlib import redirect_stdout
import io
import json
from pathlib import Path
import plistlib
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch
from uuid import uuid4

from evals.mobile_v2 import ios_runner as ios


TRIAL = "b" * 32
SAMPLE = dict(title="Example", menu={"Z": {"fields": {"T": ["x", "y"], "A": ["o", "p"]}},
                                    "A": {"fields": {"B": ["a", "b"]}}},
              summary="Done", lang="eng", mirror=False, want="secret", route=["secret"])


class IOSProtocolTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory(dir=Path(__file__).resolve().parent)
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)

    def test_fixture_catalog_contains_only_ordered_ui_and_fault(self):
        raw = base64.b64decode(ios.catalog(SAMPLE, "explore"))
        data = json.loads(raw)
        self.assertNotIn(b"secret", raw)
        self.assertEqual(data["fault"], "")
        self.assertEqual([n["name"] for n in data["root"]["children"]], ["Z", "A"])
        self.assertEqual([f["name"] for f in data["root"]["children"][0]["fields"]], ["T", "A"])
        self.assertEqual(json.loads(base64.b64decode(ios.catalog(SAMPLE, "recover")))["fault"], "recover")

    def test_bundle_and_session_before_launch(self):
        device = {"udid": "test", "state": "Booted", "name": "PocketDive-" + str(uuid4())}
        devices = {"devices": {"iOS-26": [device]}}
        plist = self.root / "Info.plist"
        info = dict(CFBundleIdentifier=ios.BUNDLE, CFBundleExecutable="PocketDiveFixture")
        with patch.object(ios.subprocess, "check_output", return_value=json.dumps(devices)):
            plist.write_bytes(plistlib.dumps(info))
            with self.assertRaises(ValueError):
                ios.simulator_check("test", self.root)
            plist.write_bytes(plistlib.dumps(dict(info, PDPlanningFixture="v2")))
            ios.simulator_check("test", self.root)
            with self.assertRaises(RuntimeError):
                ios.simulator_check("other", self.root)
        with patch.object(ios, "request", return_value={"capabilities": {"appium:udid": "test"}}):
            ios.session_check("s", "test")
            with self.assertRaises(RuntimeError):
                ios.session_check("s", "other")

    def test_bad_record_and_heading(self):
        path = self.root / "journal.json"
        path.write_text('{"trial":"stale","trial":"' + TRIAL + '"}')
        with self.assertRaises(ValueError):
            ios.receipt(path, TRIAL)
        path.write_text('{"trial":"stale"}')
        with self.assertRaises(ValueError):
            ios.receipt(path, TRIAL)
        with self.assertRaises(RuntimeError):
            ios.check_heading('<heading name="pd-v2-old" label="Done" visible="true" />',
                              TRIAL, str(uuid4()), "Done")

    def reopen(self, saved, *, stale=False, tamper=False):
        with patch.object(ios.subprocess, "check_output", return_value=str(self.root)):
            fixture = ios.IOSFixture("s", "device", TRIAL)
        fixture.folder.mkdir(parents=True)
        fixture.foreground = Mock()
        fixture.stop = Mock()
        fixture.instance = str(uuid4())
        fixture.pid = 123
        fixture.summary = SAMPLE["summary"]
        first = dict(trial=TRIAL, instance=fixture.instance, pid=fixture.pid, title=fixture.summary,
                     events=[dict(number=1, phase="field", heading="A", label="x")],
                     attempts=[{"A": "x"}], writes=[{"A": "x"}] if saved else [])
        journal = fixture.folder / "journal.json"
        journal.write_text(json.dumps(first))
        panel = dict(trial=TRIAL, fields={"A": "x"}, touches=1, summary=fixture.summary)
        if saved:
            (fixture.folder / "panel.json").write_text(json.dumps(panel))
        proof = dict(trial=TRIAL, instance=str(uuid4()), pid=123 if stale else 456)
        if saved:
            proof["panel"] = panel

        def launch(args):
            fixture.stop.assert_called_once_with()
            self.assertEqual(args, ["--reopen"])
            if tamper:
                journal.write_text(json.dumps(dict(first, writes=[])))
            (fixture.folder / "reopened.json").write_text(json.dumps(proof))

        fixture.launch = launch

        def heading(source, title):
            return (f'<heading name="pd-v2-{TRIAL}-{source["instance"]}" '
                    f'label="{title}" visible="true" />')

        with patch.object(ios, "request", side_effect=[heading(first, fixture.summary),
                          heading(proof, fixture.summary if saved else "Empty")]):
            result = fixture.reopen()
            with self.assertRaises(RuntimeError):
                fixture.reopen()
        self.assertEqual(result["attempts"], first["attempts"])
        self.assertEqual(result["reopened"], panel if saved else {})

    def test_persisted(self):
        self.reopen(True)

    def test_ui_success_cannot_restore_dropped_write(self):
        self.reopen(False)

    def test_same_process_fails(self):
        with self.assertRaisesRegex(RuntimeError, "fresh process"):
            self.reopen(True, stale=True)

    def test_journal_rewrite_fails(self):
        with self.assertRaisesRegex(RuntimeError, "fresh process"):
            self.reopen(True, tamper=True)

    def test_failed_trial_is_reported_and_sets_nonzero_exit(self):
        out, stdout = io.StringIO(), io.StringIO()
        cases = [(dict(id="a", kind="direct"), SAMPLE)]
        with patch.object(ios, "IOSFixture", side_effect=RuntimeError), redirect_stdout(stdout):
            code = ios.run_cases(SimpleNamespace(simulator="test"), "s", cases, out)
        self.assertEqual(code, 1)
        self.assertEqual(stdout.getvalue(), out.getvalue())
        header, row, summary = map(json.loads, out.getvalue().splitlines())
        self.assertEqual(header["cases"], ["a"])
        self.assertFalse(row["success"])
        self.assertEqual(summary["passed"], 0)
        self.assertEqual(summary["completed"], 0)


if __name__ == "__main__":
    unittest.main()
