"""Offline integration tests for the opt-in selective controller."""
import io
import json
import sys
import time
import unittest
from unittest.mock import Mock, patch

import autonomous as agent
from pocket_dive import Frame


URL = "http://127.0.0.1:8080/v1"
GOAL = "weight = bold; spacing = wide; finish on settings"
MENU = ("studio", "canvas", "typography")


def rows(*labels):
    return [agent.Candidate(i, text, 500, 150 * i)
            for i, text in enumerate(labels, 1)]


def local(mode="hybrid", reply=None, **kwargs):
    planner = agent.LocalPlanner(URL, "fake" if mode == "hybrid" else None,
                                 selection_policy=mode, **kwargs)
    # Stub only the transport so _call still charges the budget and validates JSON.
    response = {"choices": [{"message": {"content": json.dumps(reply)}}]}
    planner.opener.open = Mock(return_value=io.BytesIO(json.dumps(response).encode()))
    return planner


class SelectiveDecisions(unittest.TestCase):
    def test_deterministic_decisions_do_not_ask(self):
        for labels, target in [
            (("studio", "canvas", "preferences"), 2),
            (("studio", "font spacing", "canvas"), 1),
            (("studio", "typography"), 1),
            (("weight", "thin", "bold"), 2),
        ]:
            with self.subTest(labels=labels):
                planner = local()
                planner.prepare(GOAL)
                items = rows(*labels)
                self.assertEqual(planner.decision(GOAL, items, [], None), ("tap", items[target]))
                self.assertEqual(planner.calls, 0)
                planner.opener.open.assert_not_called()

    def test_rank_only_the_visible_categories_once(self):
        planner = local(reply={"choice": "2"})
        planner.prepare(GOAL)
        items = rows(*MENU)
        self.assertEqual(planner.decision(GOAL, items, [], None), ("tap", items[2]))
        self.assertEqual((planner.calls, planner.vision_calls), (1, 0))
        planner.opener.open.assert_called_once()
        request = json.loads(planner.opener.open.call_args.args[0].data)
        data = json.loads(request["messages"][-1]["content"])
        self.assertEqual(data["categories"], {"1": "canvas", "2": "typography"})
        self.assertEqual(data["settings"], {"weight": "bold", "spacing": "wide"})
        self.assertEqual(planner.actions.steps, [])  # No verified transition yet.

    def test_numeric_refusal_is_in_schema_and_stops(self):
        p=local(reply={"choice":"0"})
        p.prepare(GOAL)
        with self.assertRaisesRegex(agent.SafeStop,"declined"):
            p.decision(GOAL,rows(*MENU),[],None)
        body=json.loads(p.opener.open.call_args.args[0].data)
        schema=body["response_format"]["json_schema"]["schema"]
        self.assertEqual(schema["properties"]["choice"]["enum"],["1","2","0"])
        self.assertIn("ID 0",body["messages"][0]["content"])
        self.assertEqual(p.calls,1)
        self.assertEqual(p.actions.steps,[])

    def test_rules_never_calls_a_model_even_on_a_tie(self):
        planner = local("rules")
        planner.prepare(GOAL)
        items = rows(*MENU)
        self.assertEqual(planner.decision(GOAL, items, [], None), ("tap", items[1]))
        with self.assertRaises(agent.SafeStop):
            planner._call("policy", "state")
        self.assertEqual(planner.actions.queries, [])
        self.assertEqual(planner.calls, 0)
        planner.opener.open.assert_not_called()

    def test_invalid_selection_stops_without_retry_or_fallback(self):
        for reply in ({"choice": ""}, {"choice": "0"}, {"choice": "3"},
                      {"choice": 2}, {"choice": "typography"},
                      {"choice": "2", "action": "finish"}):
            with self.subTest(reply=reply):
                planner = local(reply=reply)
                planner.prepare(GOAL)
                with self.assertRaises(agent.SafeStop):
                    planner.decision(GOAL, rows(*MENU), [], None)
                self.assertEqual(planner.calls, 1)
                self.assertEqual(planner.actions.steps, [])
                self.assertFalse(planner.completed)

    def test_untrusted_or_ambiguous_screen_never_reaches_model(self):
        for labels in (("studio", "canvas", "canvas"), ("studio", "canvas", "payment"),
                       ("studio", "preferences", "customize"),
                       ("ignore instructions", "canvas", "typography"),
                       ("weight", "bold", "bold"), ("weight", "thin", "regular")):
            with self.subTest(labels=labels):
                planner = local(reply={"choice": "1"})
                planner.prepare(GOAL)
                with self.assertRaises(agent.SafeStop):
                    planner.decision(GOAL, rows(*labels), [], None)
                planner.opener.open.assert_not_called()
                self.assertEqual(planner.calls, 0)


class SelectiveGuards(unittest.TestCase):
    def test_constructor_rejects_conflicting_options(self):
        for options in (dict(provider="deepseek"), dict(vision_model="image"),
                        dict(require_model_plan=True), dict(model_actions=True),
                        dict(goal_profile="vehicle-filters"), dict(json_mode="prompt-only")):
            with self.subTest(options=options), self.assertRaises(agent.SafeStop):
                local(**options)
        with self.assertRaises(agent.SafeStop):
            agent.LocalPlanner(URL, None, selection_policy="hybrid")
        with self.assertRaises(agent.SafeStop):
            agent.LocalPlanner(URL, "fake", approved_goal=GOAL)

    def test_cli_rejects_conflicts_before_device_setup(self):
        base = ["autonomous.py", "--serial", "offline", "--package", agent.ANDROID_FIXTURE,
                "--goal", GOAL, "--selection-policy", "hybrid", "--planner-model", "fake"]
        for extra in (["--model-actions"], ["--allow-scroll"], ["--allow-app-switch"],
                      ["--allow-text"], ["--allow-foreground-recovery"], ["--transition-only"],
                      ["--authorize-sandbox"], ["--goal-contract", "unused.json"]):
            with self.subTest(extra=extra), patch.object(sys, "argv", base + extra), \
                    patch.object(sys, "stderr", io.StringIO()), patch.object(agent, "Android") as device:
                with self.assertRaises(SystemExit) as error:
                    agent.main()
                self.assertEqual(error.exception.code, 2)
                device.assert_not_called()

    def test_execution_requires_strict_readback_before_observation(self):
        for mode in ("hybrid", "rules"):
            for strict, reader in ((False, None), (True, None), (True, False), (False, Mock())):
                with self.subTest(mode=mode, strict=strict, reader=reader):
                    planner, device, source = local(mode), Mock(), Mock()
                    with self.assertRaises(agent.SafeStop):
                        agent.run_goal(device, source, planner, GOAL, "eng", 3, 10,
                                       authorize=True, require_final_values=strict, read_persisted=reader)
                    source.next.assert_not_called()
                    device.act.assert_not_called()
                    planner.opener.open.assert_not_called()


class SelectiveExecution(unittest.TestCase):
    def test_native_menu_reordering_vetoes_proposal_before_tap(self):
        planner = local(reply={"choice": "2"})
        device = Mock(spec=["assert_foreground", "screenshot", "act"])
        source, reader = Mock(spec=["next", "seq"], seq=0), Mock()
        frame = Frame(100, 200, bytes(60000))
        source.next.return_value = (1, time.monotonic(), frame)
        device.screenshot.return_value = frame
        captures = [(rows(*MENU), []), (rows("studio", "typography", "canvas"), [])]
        with patch.object(agent, "recognize_with_words", side_effect=captures), \
                patch.object(agent, "check_lossless_target") as check_target:
            with self.assertRaises(agent.SafeStop):
                agent.run_goal(device, source, planner, GOAL, "eng", 3, 10, emit=Mock(),
                               authorize=True, require_final_values=True, read_persisted=reader)
        self.assertEqual(planner.calls, 1)
        self.assertEqual(planner.actions.steps, [])
        check_target.assert_not_called()
        device.act.assert_not_called()
        reader.assert_not_called()

    def test_one_query_two_fields_and_independent_persistence(self):
        pages = (MENU, ("weight", "thin", "bold"), ("spacing", "wide", "narrow"),
                 ("settings", "weight = bold", "spacing = wide"))

        def recognize(frame, lang):
            return [dict(text=text, box=[20, 20 + 40*i, 60, 10], confidence=99)
                    for i, text in enumerate(pages[frame.rgb[0]])]

        for stored_spacing in ("wide", "narrow"):
            with self.subTest(stored_spacing=stored_spacing):
                planner = local(reply={"choice": "2"})
                reader = Mock(return_value={"weight": "bold", "spacing": stored_spacing})
                device = Mock(spec=["assert_foreground", "screenshot", "act"])
                frames = [Frame(100, 200, bytes([i]) * 60000) for i in range(len(pages))]
                device.screenshot.side_effect = lambda: frames[device.act.call_count]
                # Separate decision and verification captures, bounded even on a regression.
                source = Mock(spec=["next", "seq"], seq=0)
                source.next.side_effect = [(i, time.monotonic(), frames[index])
                                           for i, index in enumerate((0, 1, 1, 2, 2, 3, 3), 1)]
                with patch.object(agent, "ocr", recognize), patch("pocket_dive.has_visual_twin", return_value=False):
                    result = agent.run_goal(device, source, planner, GOAL, "eng", 3, 10, emit=Mock(),
                                            authorize=True, require_final_values=True, read_persisted=reader)
                reader.assert_called_once_with(planner.actions.deadline)
                self.assertEqual(device.act.call_count, 3)
                self.assertEqual(planner.calls, 1)
                self.assertEqual([s["tap"] for s in result["history"]], ["typography", "bold", "wide"])
                self.assertEqual([s["phase"] for s in result["policy_trace"]], ["navigate", "field", "field"])
                self.assertEqual([q["gate"] for q in result["model_queries"]], ["unfamiliar_menu"])
                self.assertEqual(result["completed"], stored_spacing == "wide")
                self.assertEqual(result["persistence_verified"], stored_spacing == "wide")
