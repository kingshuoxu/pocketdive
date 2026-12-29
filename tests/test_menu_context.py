"""Navigation can disambiguate fields with known values, never by auto-selecting a route."""
import json
from unittest import TestCase
from unittest.mock import patch

from autonomous import Candidate, LocalPlanner, SafeStop


class MenuContextTest(TestCase):
    def test_disagreement_uses_full_goal_only_within_the_two_proposals(self):
        planner = LocalPlanner("http://127.0.0.1:8080/v1","local",model_actions=True)
        goal = "Pitch = Sharp; Scale = Major; finish on Sheet"
        planner.prepare(goal)
        rows = [Candidate(i+1,t,450,125+i*170) for i,t in enumerate(["subjects","maps","music","design"])]
        for last in ("music", "", "design"):
            replies = [{"choice":"maps"},{"choice":"music"},{"choice":last}]
            with patch.object(planner, "_call", side_effect=replies) as model:
                if last=="music":
                    self.assertEqual(planner.actions.choose(planner,rows),("tap",rows[2]))
                else:
                    with self.assertRaises(SafeStop):
                        planner.actions.choose(planner,rows)
                self.assertEqual(model.call_count,3)
                self.assertEqual(model.call_args_list[-1].kwargs["choices"], ["maps","music"])
                for call in model.call_args_list[1:]:
                    self.assertIn("pitch = sharp",call.args[1])
                    self.assertIn("scale = major",call.args[1])
                self.assertEqual(planner.actions.steps,[])

    def test_refusal_prevents_any_further_comparison(self):
        planner = LocalPlanner("http://127.0.0.1:8080/v1","local",model_actions=True)
        planner.prepare("节奏选慢速，调式选大调，最后停在曲谱。")
        rows = [Candidate(i+1,t,450,125+i*170) for i,t in enumerate(["分类","地图","音乐"])]
        with patch.object(planner,"_call",side_effect=[{"choice":"音乐"},{"choice":""}]) as model:
            with self.assertRaises(SafeStop):
                planner.actions.choose(planner,rows)
            self.assertEqual(model.call_count,2)
            self.assertIn("调式 = 大调",model.call_args.args[1])
            self.assertFalse(planner.actions.steps)

    def test_editor_first_without_deleting_an_assignment_or_a_distractor(self):
        planner = LocalPlanner("http://127.0.0.1:8080/v1","local",model_actions=True)
        planner.prepare("Pitch = Sharp; Scale = Major; finish on Sheet")
        rows = [Candidate(i+1,t,450,125+i*170) for i,t in enumerate(["scale","minor","major"])]
        with patch.object(planner,"_call",return_value={"choice":"minor"}) as model:
            with self.assertRaises(SafeStop):
                planner.actions.choose(planner,rows)
            state = json.loads(model.call_args.args[1])
            self.assertEqual(list(state["pending"].items()), [("scale","major"),("pitch","sharp")])
            self.assertEqual(state["menu"], ["minor","major"])
            self.assertEqual(list(planner.criteria), ["pitch","scale"])
