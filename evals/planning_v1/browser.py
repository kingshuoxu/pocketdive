"""Isolated live OCR trials. Answers exist in the scorer and reference control only."""
import json
import re
import subprocess
import time

from autonomous import LocalPlanner, NativeSource, SafeStop, run_goal
from goal_controls import entry_candidates
from locator import label_key
from model_actions import ActionPlan, _INSTRUCTION
from tools.vehicle_web_acceptance import BrowserScreen, ORIGIN
from .suite import MODEL, NO_MODEL, URL, frozen


def terms(text):
    return set(re.findall(r"[a-z0-9]+|[\u3400-\u9fff]", text))


class Deterministic(ActionPlan):
    """Only replace proposal selection. Preserve the stock menu and all vetoes."""
    def __init__(self, route=None):
        super().__init__(SafeStop)
        self.reference = iter(route) if route is not None else None

    def choose(self, planner, items, frame=None):
        phase, _, options, target = self._menu(planner, items, frame)
        self.fixed = target.text if target else None
        self.entries = {x.text for x in entry_candidates(planner, items, self.steps)}
        return super().choose(planner, items, frame)

    def _ask(self, planner, policy, state, labels):
        # A single visible return control or the current grounded field.
        name = self.fixed or (labels[0] if len(labels) == 1 else None)
        if name not in labels:
            raise SafeStop("no unique rule target")
        return name

    def _route(self, planner, subjects, labels):
        if self.reference is not None:
            name = next(self.reference, None)
            if name not in labels:
                raise SafeStop("reference route not visible")
            return name
        wanted = terms(" ".join(subjects))
        # Known entry first. Lexical overlap second. Stable screen order breaks ties.
        return max(labels, key=lambda x: (x in self.entries, len(terms(x) & wanted)))


class Observed(LocalPlanner):
    def __init__(self, arm, route=None):
        super().__init__(URL, MODEL, max_calls=16, require_model_plan=arm in ("plan", "joint"),
                         model_actions=arm in ("reference", "matched", "actions", "joint"))
        self.arm = arm
        self.route = route
        self.validated = False
        self.requests, self.decisions = [], []
        self.legacy_guard = ActionPlan(SafeStop)

    def prepare(self, goal):
        super().prepare(goal)
        self.validated = self.require_model_plan
        if self.arm in ("reference", "matched"):
            self.actions = Deterministic(self.route)

    def _call(self, policy, state, frame=None, output=96, *, choices=None):
        if self.arm in NO_MODEL:
            raise SafeStop("rule coverage exhausted; model disabled")
        if frame is not None:
            raise SafeStop("no image transport")
        mode = "choice" if choices is not None else ("extract" if output == 1600 else "fallback")
        old = self.calls
        entry = dict(kind=mode, options=choices)
        try:
            raw = super()._call(policy, state, output=output, choices=choices)
            entry["reply"] = raw
            return raw
        except Exception as exc:
            entry["error"] = type(exc).__name__
            raise
        finally:
            if self.calls > old:
                self.requests.append(dict(call=self.calls, **entry))

    def decision(self, goal, items, history, frame, vision=False):
        before = self.calls
        if not self.actions:
            # Extra vetoes only. Do not transform a native refusal into a tap.
            if any(_INSTRUCTION.search(c.text) for c in items):
                raise SafeStop("instruction-like screen; no gesture")
            if not any(c.text in self.criteria or c.text in self.criteria.values() for c in items):
                phase, _, allowed, _ = self.legacy_guard._menu(self, items, frame)
                if phase == "return":
                    raise SafeStop("no verified return capability in legacy mode")
            else:
                allowed = None
        kind, item = super().decision(goal, items, history, frame, vision)
        if not self.actions and kind == "tap" and allowed is not None and item not in allowed:
            raise SafeStop("outside read-only navigation candidates")
        if kind == "tap":
            self.decisions.append(dict(label=item.text, call=self.calls if self.calls > before else None))
        return kind, item

    def mark_verified(self, items, item):
        # Called by run_goal only for verified legacy taps. No legacy return allowed.
        if not self.pick_criterion(items):
            self.legacy_guard.record(self, items, item, (), ())
        super().mark_verified(items, item)


def render(app, kind, trial):
    fault = kind if kind in ("recover", "dropped", "corrupt") else None
    config = json.dumps(dict(app=app, fault=fault, trial=trial)).replace("<", r"\u003c")
    return frozen("fixture.html").replace("CONFIG", config)


def reference_route(c, app):
    if c["kind"] == "recover":
        return [label_key(s) for s in list(app["menu"])[:2]]
    return list(map(label_key, c["route"]))


def stopped_controller(exc):
    """Record a veto without converting an unrelated runtime fault to a refusal."""
    if isinstance(exc, SafeStop):
        return dict(completed=False, reason=str(exc))
    # Both the main checkout and the candidate signal this OCR veto as
    # RuntimeError. Require its exact source as well as its fixed message.
    # Do not expose exception contents from other sources or mask an outage.
    if type(exc) is RuntimeError and exc.args == ("conflicting OCR readings for a state row",):
        from ocr_fallback import _merge
        tb = exc.__traceback__
        while tb and tb.tb_next:
            tb = tb.tb_next
        if tb and tb.tb_frame.f_code is _merge.__code__:
            return dict(completed=False, reason=exc.args[0])
    raise exc


def exercise(ctx, arm, c, app, trial):
    html = render(app, c["kind"], trial)

    def serve(r):
        if r.request.url == ORIGIN and r.request.resource_type == "document":
            r.fulfill(content_type="text/html; charset=utf-8", body=html)
        else:
            r.abort()

    ctx.set_default_timeout(8000)
    ctx.route("**/*", serve)
    page = ctx.new_page()
    page.goto(ORIGIN)
    if page.evaluate("Object.keys(localStorage).length") != 0:
        raise RuntimeError("nonempty context")
    device = BrowserScreen(page, ORIGIN)
    planner = Observed(arm, reference_route(c, app) if arm == "reference" else None)
    proof, proposals, verified, terminal = {}, [], [], []

    def reopen(deadline):
        if proof:
            raise RuntimeError("second readback")
        proof["requested"] = deadline is not None
        if deadline is not None:
            if time.monotonic() >= deadline:
                raise TimeoutError
            ctx.set_default_timeout(max(1, min(8000, (deadline-time.monotonic())*1000)))
        proof.update(page.evaluate("""({events, attempts, writes, trial,
            title:main.firstElementChild.textContent, initial:loaded})"""))
        page.close()
        other = ctx.new_page()
        other.goto(ORIGIN)
        proof.update(other.evaluate("""({keys:Object.keys(localStorage),
            actual:JSON.parse(localStorage.getItem(trial)),
            reopened:main.firstElementChild.textContent, after:loaded,
            reopenWrites:writes, reopenEvents:events})"""))
        if deadline is not None and time.monotonic() >= deadline:
            raise TimeoutError
        return proof["actual"] if proof["actual"] is not None else {}

    def emit(line):
        msg = json.loads(line)
        if "proposal" in msg:
            proposals.append(dict(label=msg["proposal"], call=planner.decisions[-1]["call"],
                                  observed=msg["observed"]))
        if "verified_step" in msg:
            verified.append(msg["tap"])
        if "terminal_readback" in msg:
            terminal.append(msg["terminal_readback"])

    try:
        result = run_goal(device, NativeSource(device), planner, c["goal"], app["lang"], 10, 180,
                          authorize=True, require_final_values=True, read_persisted=reopen, emit=emit)
    except RuntimeError as exc:
        result = stopped_controller(exc)
    except (OSError, ValueError, KeyError, IndexError, TypeError, subprocess.SubprocessError) as exc:
        result = dict(completed=False, reason=type(exc).__name__)
    if not proof:
        reopen(None)  # Forensic check after a stop can never upgrade it.
    return dict(calls=planner.calls, usage=planner.usage, requests=planner.requests,
                validated=planner.validated, captures=device.captures, dispatches=device.dispatches,
                proposed=proposals, verified=verified, terminal=terminal, proof=proof,
                trace=planner.actions.steps if planner.actions else [],
                completed=result["completed"], persistence=result.get("persistence_verified"),
                evidence=result.get("completion_evidence"), reason=result.get("reason"))
