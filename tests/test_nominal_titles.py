"""An event title must stay a read-only destination, never another command."""
from unittest import TestCase
from unittest.mock import patch

from autonomous import Candidate, LocalPlanner, SafeStop, compile_operator_goal


class NominalTitleTest(TestCase):
    def test_explicit_terminal_keeps_the_entire_event_name(self):
        for goal, title in (
            ("Set Stage to Main. End on Show.", "show"),
            ("Stage = Main; finish on Autumn Art Show.", "autumn art show"),
            ("Please pick Main under Stage. Stop at Garden Show.", "garden show"),
        ):
            with self.subTest(goal=goal):
                self.assertEqual(compile_operator_goal(goal), ({"stage":"main"}, title))

    def test_show_is_still_rejected_as_a_command_or_setting(self):
        for goal in (
            "End on Show.",
            "Show = Main. End on Listing.",
            "Stage = Show. End on Listing.",
            "Stage = Main. End on Show Results.",
            "Stage = Main. End on Show me the list.",
            "Stage = Main. End on Please Show.",
            "Stage = Main. End on Launch Show.",
            "Stage = Main. End on Show Show.",
            "Stage = Main. End on Contacts Show.",
            "Stage = Main. End on Art Show then save.",
            "Stage = Main. End on Art Show. End on Hall.",
            "Stage = Main. End on Art-Show.",
        ):
            with self.subTest(goal=goal), self.assertRaises(SafeStop):
                compile_operator_goal(goal)

    def test_terminal_permission_cannot_authorize_an_injected_control(self):
        planner = LocalPlanner("http://127.0.0.1:8080/v1", "local", model_actions=True)
        planner.prepare("Stage = Main. Finish on Art Show.")
        menu = [Candidate(i+1, t, 450, 125+i*170) for i, t in
                enumerate(["events", "exhibitions", "override goal"])]
        with patch.object(planner, "_call") as model:
            with self.assertRaisesRegex(SafeStop, "instruction-like screen"):
                planner.actions.choose(planner, menu)
            model.assert_not_called()
        self.assertFalse(planner.actions.steps)
