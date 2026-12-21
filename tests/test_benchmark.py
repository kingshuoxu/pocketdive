import sys
from pathlib import Path
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
from benchmark_cases import Step, routes, singles
from android_benchmark import grade


class BenchmarkTest(unittest.TestCase):
    def test_corpus_boundaries(self):
        single = list(singles())
        route = list(routes())
        self.assertEqual((len(single), len(route)), (30, 5))
        self.assertEqual(sum(c[-1][0].expected_slot is not None for c in single), 18)
        self.assertEqual(sum(len(c[-1]) for c in route), 26)
        self.assertEqual(len({c[0] for c in single+route}), 35)
        for name, _, pages, steps in single+route:
            for i, step in enumerate(steps):
                if step.expected_slot is not None:
                    slot = pages[i]["buttons"][step.expected_slot]
                    self.assertEqual(slot["text"], step.target, name)
                    self.assertTrue(slot["advance"], name)

    def test_wrong_or_ambiguous_not_counted_as_correct(self):
        start = "rendered page=0\n"
        done = start + "down page=0\nclicked page=0 slot=2\n"
        wrong = start + "down page=0\nclicked page=0 slot=1\n"
        stop = '{"action": "stop"}'
        good = '{"verified": true}'
        self.assertEqual(grade(Step("OPEN", 2), 0, start, done, 0, good, True), "correct_tap_verified")
        self.assertEqual(grade(Step("OPEN", 2), 0, start, done, 0, good, False), "correct_tap_unverified")
        self.assertEqual(grade(Step("OPEN", 2), 0, start, wrong, 0, good, True), "wrong_tap")
        self.assertEqual(grade(Step("OPEN", 2), 0, start, start, 0, stop, True), "missed_target")
        self.assertEqual(grade(Step("OPEN", None), 0, start, start, 0, stop, True), "correct_abstention")
        self.assertEqual(grade(Step("OPEN", None), 0, start, start, 1, "", True), "unverified")
        self.assertEqual(grade(Step("OPEN", None), 0, start, done, 0, stop, True), "wrong_tap")
