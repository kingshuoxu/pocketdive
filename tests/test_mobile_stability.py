"""Prove the 20 consecutive trials cannot be replaced by a passing subtotal."""

import json
import unittest
from unittest.mock import patch
from types import SimpleNamespace
from contextlib import redirect_stdout
import io

from tools import long_task_acceptance as runner
from tools.check_mobile_results import verify


def series(platform):
    android = platform == "android"
    events = []
    for i in range(1, 21):
        row = dict(iteration=i, trial=f"{i:032x}", success=True)
        if android:
            row.update(case="two-app-multi-setting", completed=True, secondary_trial=f"{i+20:032x}",
                       switches=1, switch_attempts=1, apps=["atlas", "beacon"],
                       native_counts={"atlas": [2, 0, True], "beacon": [2, 0, True]},
                       reopened={"atlas": {"Density": "Compact", "Theme": "Dark", "Language": "English"},
                                 "beacon": {"Theme": "Light", "Sort": "Recent", "Language": "English"}})
            events.append({"cross_app_result": row})
        else:
            row.update(case="multi-field-reordered", agent_completed=True, steps=5, inputs=2,
                       input_attempts=2, saves=1, save_attempts=1, writes=1, focuses=2,
                       read_diagnostics={"ios-focus-dispatch": 2, "ios-focus-confirmed": 2},
                       reopened={"Code": "Q7", "Note": "North Loop"})
            events.append({"text_agent_result": row})
    return events + [dict(stability_passed=True, platform=platform, rounds=20)]


class StabilityTest(unittest.TestCase):
    def test_require_twenty_real_receipts_and_end_marker(self):
        for platform in ("ios", "android"):
            def check(events):
                return verify(map(json.dumps, events), platform, "stability", 0, False)
            logs = series(platform)
            self.assertEqual(check(logs), 20)
            for wrong in ([], logs[1:], logs[:-1], logs[:-1]+logs[-2:], logs[::-1], logs*2):
                with self.assertRaises(ValueError):
                    check(wrong)
            for key, value in (("iteration", 8), ("case", "unrelated"), ("success", False),
                               ("reopened", {}), ("trial", f"{1:032x}"),
                               ("switch_attempts", 2) if platform=="android" else ("focuses", 1),
                               ("secondary_trial", f"{1:032x}") if platform=="android" else ("save_attempts", 2)):
                changed = series(platform)
                next(iter(changed[8].values()))[key] = value
                with self.assertRaises(ValueError):
                    check(changed)

    def test_failed_attempt_is_kept_and_never_replaced(self):
        for platform in ("android", "ios"):
            android = platform == "android"
            args = SimpleNamespace(serial="emulator-5554" if android else None)
            test = runner.cross_app_acceptance if android else runner.text_agent_acceptance
            launch = "cross_fixture_launch" if android else "text_launch"
            output = io.StringIO()
            with patch.object(runner, "install_secondary_fixture"), \
                 patch.object(runner, launch, side_effect=RuntimeError("test failure")) as calls, \
                 redirect_stdout(output):
                self.assertFalse(test(args, None, stability=True))
            self.assertEqual(calls.call_count, 20)
            rows = [next(iter(json.loads(line).values())) for line in output.getvalue().splitlines()]
            self.assertEqual([r["iteration"] for r in rows], list(range(1, 21)))
            self.assertEqual(len({r["trial"] for r in rows}), 20)
            self.assertTrue(all(r["success"] is False for r in rows))

    def test_missing_or_ambiguous_target_is_an_error(self):
        for raw in (b'[]', b'[{"id":"x"},{"id":"x"}]'):
            with self.assertRaises(RuntimeError):
                runner.selected_trials(raw, "x")
