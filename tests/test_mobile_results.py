"""The CI log must prove that the requested mobile suites actually ran."""

import json
import unittest

from tools.check_mobile_results import case_ids, verify


def result(group, case):
    return {group + "_result": {"case": case, "success": True}}


def smoke(platform):
    return [result("model_actions", "write-reopen"), result("model_actions", "write-fails"),
            {"platform": platform, "model_actions_passed": True}]


def full(platform="ios", suite="v2", shard=0):
    logs = [{"ios_startup": "fixture_installed"}] if platform == "ios" else []
    prefix = "v2-" if suite == "v2" else ""
    frozen = [result("frozen", f"{prefix}task-{2 * shard + i}") for i in (1, 2)]
    logs.extend(frozen)

    def add(group, corpus, flag):
        logs.extend(result(group, case) for case in case_ids(corpus))
        logs.append({flag: True})

    if (suite, shard) == ("v2", 0):
        add("stateful", "stateful", "stateful_suite_passed")
        logs.extend(smoke(platform))
        add("scroll", "scroll", "scroll_suite_passed")
        add("text_smoke", "text", "text_smoke_passed")
        add("text_agent", "text-agent", "text_agent_passed")
        add("cross_app", "cross-app", "cross_app_passed")
        add("foreground_recovery", "recovery", "foreground_recovery_passed")
        if platform == "android":
            logs.extend({"case": case, "success": True} for case in ("normal", "drop", "wrong", "entry", "free"))
            logs.append({"vehicle_persistence_passed": True})
    logs.append({"platform": platform, "shard": shard, "case_index": None, "success": 2,
                 "total": 2, "rows": [entry["frozen_result"] for entry in frozen]})
    return logs


def check(rows, platform="ios", suite="v2", shard=0, short=False):
    return verify(map(json.dumps, rows), platform, suite, shard, short)


class MobileReceiptsTest(unittest.TestCase):
    def test_supported_modes_and_shards(self):
        for platform, count in (("ios", 26), ("android", 31)):
            self.assertEqual(check(smoke(platform), platform, short=True), 2)
            for suite in ("v1", "v2"):
                for shard in range(3):
                    rows = full(platform, suite, shard)
                    self.assertEqual(check(rows, platform, suite, shard),
                                     count if (suite, shard) == ("v2", 0) else 2)

    def test_no_tests_or_wrong_flavor_cannot_pass(self):
        for rows in ([], [{"status": "ok"}], [full()[-1]], smoke("ios"), full("android"),
                     full(suite="v1"), full(shard=2)):
            with self.assertRaises(ValueError):
                check(rows)
        for rows in ([], [smoke("ios")[2]], smoke("android"), full()):
            with self.assertRaises(ValueError):
                check(rows, short=True)
        with self.assertRaises(ValueError):
            check(smoke("ios"), shard=2, short=True)
        with self.assertRaises(ValueError):
            verify(['{"model_actions_result": '], "ios", "v2", 0, True)

    def test_every_result_flag_and_summary_required_exactly_once(self):
        for platform in ("ios", "android"):
            rows = full(platform)
            for i, row in enumerate(rows):
                if "ios_startup" in row:
                    continue
                with self.subTest(platform=platform, index=i):
                    with self.assertRaises(ValueError):
                        check(rows[:i] + rows[i+1:], platform)
                    with self.assertRaises(ValueError):
                        check(rows[:i] + [row] + rows[i:], platform)

    def test_count_alone_does_not_prove_the_right_cases_passed(self):
        rows = full("android")
        for change in ({"case": "wrong"}, {"case": "unexpected"}, {"success": False}, {"success": 1}):
            modified = rows.copy()
            modified[-3] = {**rows[-3], **change}
            with self.assertRaises(ValueError):
                check(modified, "android")
        rows = smoke("ios")
        rows[1] = rows[0]
        with self.assertRaises(ValueError):
            check(rows, short=True)
        rows = full()
        next(x for x in rows if "cross_app_passed" in x)["cross_app_passed"] = False
        with self.assertRaises(ValueError):
            check(rows)

    def test_frozen_summary_must_match_receipts_and_requested_target(self):
        rows = full()
        for change in ({"platform": "android"}, {"shard": 1}, {"shard": False}, {"case_index": 0},
                       {"success": 1}, {"total": 1}, {"rows": rows[-1]["rows"][::-1]}):
            with self.subTest(change=change), self.assertRaises(ValueError):
                check(rows[:-1] + [{**rows[-1], **change}])


if __name__ == "__main__":
    unittest.main()
