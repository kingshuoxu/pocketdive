"""Optional trusted policy for disposable single-app settings menus.

The caller owns the app/build identity and reviewed declarations. Never construct
a declaration from OCR, a model suggestion, UI text or an untrusted task bundle.
"""
from __future__ import annotations

from copy import copy
from dataclasses import dataclass

from autonomous import LocalPlanner, SafeStop
from locator import label_key
from selective import SelectivePlan


def identity(items):
    return tuple(c.text for c in sorted(items, key=lambda c: (c.y, c.x)))


@dataclass(frozen=True)
class ReadOnlyPeers:
    """The host has established that every root option opens the same editor."""
    app: str
    build: str
    heading: str
    options: tuple[str, ...]
    interchangeable_read_only: bool

    def __post_init__(self):
        if self.interchangeable_read_only is not True:
            raise ValueError("explicit read-only peer declaration required")
        if not all(type(v) is str and v.strip() for v in (self.app, self.build)):
            raise ValueError("missing application or build")
        if type(self.options) is not tuple or not 2 <= len(self.options) <= 24:
            raise ValueError("invalid options")
        labels = (self.heading,) + self.options
        if any(type(v) is not str or not v.strip() or len(v) > 60 or
               not label_key(v) or label_key(v) in ('0','?') for v in labels):
            raise ValueError("invalid label")
        if len(set(self.key)) != len(labels):
            raise ValueError("duplicate label")

    @property
    def key(self):
        return tuple(map(label_key, (self.heading, *self.options)))


@dataclass(frozen=True)
class HostContext:
    app: str
    build: str
    peers: tuple[ReadOnlyPeers, ...]

    def __post_init__(self):
        if (type(self.peers) is not tuple or
                any(type(p) is not ReadOnlyPeers for p in self.peers) or
                not all(type(v) is str and v.strip() for v in (self.app, self.build))):
            raise ValueError("trusted app, build and immutable declarations required")

    def matches(self, key):
        return sum((p.app, p.build, p.key) == (self.app, self.build, key)
                   for p in self.peers) == 1


class PeerRouting:
    """Only specialize the first menu decision. No new action types or dispatch."""
    trusted_host = None

    def prepare(self, *args, **kwargs):
        self.peer_observations = []
        self._initial_key = None
        return super().prepare(*args, **kwargs)

    def decision(self, goal, items, history, frame, vision=False):
        plan = self.actions
        eligible = (
            type(self.trusted_host) is HostContext and self.selection_policy == "advisory"
            and isinstance(plan, SelectivePlan) and plan.mode == "advisory"
            and not self.dependency_board and not self.completed and not plan.steps
            and not history and not vision and not plan.parents and plan.restored is None
            and not plan.ranked and not plan.queries and bool(self.criteria)
        )
        if eligible:
            key = identity(items)
            if self._initial_key is None:
                self._initial_key = key
            if self._initial_key == key and self.trusted_host.matches(key):
                # Reuse the unchanged controller's menu eligibility, label and
                # mutation guards. Every live tap still requires corroboration.
                phase, _, options, _ = plan._menu(self, items, frame)
                if phase == "navigate" and tuple(x.text for x in options) == key[1:]:
                    offline = copy(plan)
                    offline.mode = "rules"
                    result = offline.choose(self, items, frame)
                    if result[0] != "tap" or result[1] not in options:
                        raise SafeStop("invalid peer choice")
                    plan.reason = offline.reason
                    self.peer_observations.append({
                        "step": len(plan.steps), "reason": "declared_root_peers",
                        "options": len(options), "selected": options.index(result[1])+1
                    })
                    return result
        return super().decision(goal, items, history, frame, vision)


class TrustedEntryPlanner(PeerRouting, LocalPlanner):
    """Python entry point for a trusted host; no inferred equivalence by default."""
    def __init__(self, *args, trusted_host=None, **kwargs):
        if trusted_host is not None and type(trusted_host) is not HostContext:
            raise ValueError("untrusted peer configuration")
        self.trusted_host = trusted_host
        super().__init__(*args, **kwargs)
        if self.selection_policy != "advisory":
            raise ValueError("requires advisory policy")
