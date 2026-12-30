import unittest
from unittest.mock import patch

from evals.field4 import mobile


class ExtensionTests(unittest.TestCase):
    def test_disjoint_and_paired(self):
        old = mobile.panel(False)
        extra = mobile.panel(True)
        self.assertEqual(len(extra), 16)
        for key in ("id", "goal"):
            values = {c[key] for c, _ in extra}
            self.assertEqual(len(values), 8)
            self.assertFalse(values.intersection(c[key] for c, _ in old))
        for (a, app), (b, other) in zip(extra[::2], extra[1::2]):
            self.assertEqual({a["arm"], b["arm"]}, {"rules", "gated"})
            self.assertEqual(a, dict(b, arm=a["arm"]))
            self.assertEqual(app, other)
            self.assertNotIn("want", app)
            self.assertNotIn("goal", app)
        for lang in ("eng", "chi_sim"):
            kinds = sorted(c["kind"] for c, app in extra[::2] if app["lang"] == lang)
            self.assertEqual(kinds, ["direct", "explore", "intent", "intent"])

    def test_cannot_hide_a_missing_panel_or_failure(self):
        with self.assertRaises(ValueError):
            mobile.score_all("ios", [mobile.header("ios")], True)
        for codes in ([1, 0], [0, 1], [1, 1], [0, 0]):
            with patch.object(mobile, "score", side_effect=codes) as score:
                self.assertEqual(mobile.score_all("ios", [None]*44, True), int(any(codes)))
                first, second = score.call_args_list
                self.assertIs(first.kwargs["trials"], second.kwargs["trials"])
                self.assertEqual(len(first.args[1]), 26)
                self.assertEqual(len(second.args[1]), 18)
                self.assertTrue(second.kwargs["extra"])

    def test_changed_manifest(self):
        with patch.object(mobile.extension, "seal", return_value="bad"):
            self.assertEqual(len(mobile.header("android")["rows"]), 24)
            with self.assertRaises(ValueError):
                mobile.header("android", True)
