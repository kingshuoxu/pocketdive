"""Distinguish an explicit OCR stop from an infrastructure failure."""
from unittest import TestCase
from unittest.mock import MagicMock, patch

from autonomous import SafeStop
from evals.planning_v1.browser import exercise, stopped_controller
from evals.planning_v2.board import run_board
from ocr_fallback import _merge
from pocket_dive import Frame, norm


def conflict(*args, **kwargs):
    _merge(Frame(160, 110, b""), [], [(30, 30, 80, 20)],
           [{0: ("色调=冷", 96)}, {0: ("色调=暖", 95)}], norm)


class BrowserVetoTest(TestCase):
    def test_forensics_do_not_turn_a_veto_into_completion(self):
        trial = "a" * 32
        ctx = MagicMock()
        page, fresh = MagicMock(), MagicMock()
        ctx.new_page.side_effect = [page, fresh]
        page.evaluate.side_effect = [0, {"trial": trial}]
        fresh.evaluate.return_value = {"actual": {"色调":"暖"}}
        case = {"goal":"色调选暖，最后停在画册。", "kind":"direct"}
        with patch("evals.planning_v1.browser.run_goal", side_effect=conflict):
            result = exercise(ctx, "matched", case, {"lang":"chi_sim"}, trial)
        page.close.assert_called_once()
        fresh.evaluate.assert_called_once()
        self.assertEqual(result["proof"]["actual"], {"色调":"暖"})
        self.assertFalse(result["proof"]["requested"])
        self.assertEqual(result["reason"], "conflicting OCR readings for a state row")
        self.assertFalse(result["completed"])
        self.assertIsNone(result["persistence"])

    def test_unrelated_failures_stay_errors(self):
        self.assertEqual(stopped_controller(SafeStop("abstain")),
                         {"completed":False, "reason":"abstain"})
        for reason in ("conflicting OCR readings for a state row", "service unavailable"):
            with self.subTest(reason=reason), self.assertRaises(RuntimeError):
                try:
                    raise RuntimeError(reason)
                except RuntimeError as exc:
                    stopped_controller(exc)

    def test_board_runtime_error_is_not_a_refusal(self):
        browser = MagicMock()
        ctx = browser.new_context.return_value.__enter__.return_value
        ctx.new_page.return_value.evaluate.return_value = 0
        case = {"goal":"Size = Big; Ink = Dark; finish on Book", "board":"Book",
                "needs":["Size","Ink"], "options":{"Size":["Big"], "Ink":["Dark"]}}
        with patch("evals.planning_v2.board.run_goal", side_effect=RuntimeError("transport")), \
                self.assertRaisesRegex(RuntimeError, "transport"):
            run_board(browser, case, "b" * 32, rules=True)
