"""A word with two grammatical roles must never consume a second instruction."""
from unittest import TestCase

from autonomous import SafeStop, compile_operator_goal, validate_contract


class NominalFieldTest(TestCase):
    def test_keep_complete_field_and_explicit_terminal(self):
        for goal in ("Set Wood finish to Satin, Size to Small, then finish on Review.",
                     "Use Satin for Wood finish. Use Small for Size. End on Review.",
                     "I'd like Satin for Wood finish and Small for Size. Please finish on Review."):
            with self.subTest(goal=goal):
                self.assertEqual(compile_operator_goal(goal),
                                 ({"wood finish":"satin","size":"small"}, "review"))
                with self.assertRaises(SafeStop):
                    validate_contract({"criteria":[{"subject":"Wood","value":"Satin"},
                                                   {"subject":"Size","value":"Small"}]},goal)

    def test_commands_in_other_positions_still_stop(self):
        for goal in ("Finish = Dark. Finish on Review.",
                     "Wood = Satin finish. Finish on Review.",
                     "Wood finish = Satin. Finish on Catalog finish.",
                     "Click finish = Dark. Finish on Review.",
                     "Wood then finish = Satin. Finish on Review.",
                     "Wood finish finish = Satin. Finish on Review.",
                     "Set Wood finish on Home to Matte. Finish on Review.",
                     "Use Black for Wood finish and send. Finish on Review.",
                     "Set Wood finish to Matte. Finish on A. Finish on B.",
                     "Wood finish = Matte. Wood finish = Gloss. End on Review."):
            with self.subTest(goal=goal), self.assertRaises(SafeStop):
                compile_operator_goal(goal)
