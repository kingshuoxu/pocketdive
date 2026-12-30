import json
from unittest import TestCase
from unittest.mock import patch
from autonomous import LocalPlanner, SafeStop
from pocketdive_routes.referent import DescriptionPlanner


class DescriptionTests(TestCase):
    def test_no_approval_in_question_and_no_retry(self):
        goal = 'For "Lake" and "Hill", give the mound "Oak" and the water "Reed". Finish on Map.'
        for answer in ("lake", "hill", "0", "map"):
            planner = DescriptionPlanner("http://127.0.0.1:8080/v1", "local-qwen",
                                         selection_policy="advisory",
                                         approved_goal="Lake = Reed; Hill = Oak; finish on Map")
            with patch.object(LocalPlanner, "_call", return_value={"choice":answer}) as call:
                if answer=="hill":
                    planner.prepare(goal)
                    self.assertEqual(planner.criteria, {"lake":"reed","hill":"oak"})
                else:
                    with self.assertRaises(SafeStop):
                        planner.prepare(goal)
                self.assertEqual(call.call_count,1)
                self.assertEqual(json.loads(call.call_args.args[1]), {
                    "descriptions":'give the mound "oak" and the water "reed". finish on map.',
                    "which_object_receives":"oak", "object_names":["lake","hill"]})

    def test_unbound_literals_rejected(self):
        with self.assertRaises(SafeStop):
            DescriptionPlanner.question(None, '"a" and "b" with "x" then "y"', ["b","a"], ["x","y"])
