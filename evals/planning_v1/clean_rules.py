"""Post-hoc control for the clean visible-text probe. No server and no answer key."""
import json
from autonomous import Candidate, compile_operator_goal
from goal_controls import entry_candidates
from locator import label_key
from model_actions import _BACK
from .blind import FINISH, probe
from .browser import terms
from .evidence import normalized


class VisibleRule:
    provider = "local"

    def _call(self, policy, state, *, output, choices):
        s = json.loads(state)
        criteria, self.terminal = compile_operator_goal(s["goal"])
        title = label_key(s["heading"])
        self.criteria, self.completed = criteria, set()
        buttons = s["buttons"]
        keyed = {label_key(b): b for b in buttons}
        name = ""
        if title == self.terminal:
            rows = [r.replace(" = ", ": ").split(": ", 1) for r in s["text"]]
            if len(rows) == len(criteria) and normalized(dict(rows)) == criteria:
                name = FINISH
        elif title in criteria:
            name = keyed.get(criteria[title], "")
        elif len(buttons) == 1 and label_key(buttons[0]) in _BACK:
            name = buttons[0]
        elif not s["recent"] or s["recent"][-1]["heading"] == s["heading"] or (
                label_key(s["recent"][-1]["choice"]) in _BACK):
            seen = {h["choice"] for h in s["recent"] if h["heading"] == s["heading"]}
            candidates = [Candidate(i, k, 400, 200+i*100) for i, k in enumerate(keyed, 1)]
            entries = {c.text for c in entry_candidates(self, candidates, s["recent"])}
            allowed = [k for k in keyed if k not in _BACK and keyed[k] not in seen]
            wanted = terms(" ".join(criteria))
            if allowed:
                best = max(allowed, key=lambda k: (k in entries, len(terms(k) & wanted)))
                name = keyed[best]
        return {"choice": name}


def control(case, app):
    data = probe(VisibleRule(), case["goal"], app, case["kind"])
    # One decision per recorded observation, zero inference calls.
    return dict(**data, calls=0)
