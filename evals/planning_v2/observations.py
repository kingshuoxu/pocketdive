"""Bridge unmodified v1 in-memory simulators to real local decision requests."""
import json

from autonomous import LocalPlanner
from visible_decision import propose
from evals.planning_v1.suite import MODEL, URL


class Recorder(LocalPlanner):
    def __init__(self):
        super().__init__(URL, MODEL, max_calls=11)
        self.requests = []

    def _call(self, policy, state, *, choices, output):
        reply = super()._call(policy, state, choices=choices, output=output)
        self.requests.append(dict(call=self.calls, options=choices, reply=reply))
        return reply


class DecisionAdapter:
    provider = "local"

    def __init__(self, arm):
        self.model = Recorder()
        self.arm = arm
        self.requests = self.model.requests
        self.usage = self.model.usage

    @property
    def calls(self):
        return self.model.calls

    def _call(self, policy, state, *, output, choices):
        return propose(self.model, json.loads(state), enforce_order=self.arm == "ordered")
