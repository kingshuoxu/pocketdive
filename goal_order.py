"""Bounded prerequisites from visible labels in a trusted settings picker.

Only reorder an explicit operator contract. A page cannot add a goal, supply
a missing value, or authorize any gesture. No UI or model dependencies here.
"""
from dataclasses import dataclass
import re

from goal_language import unsafe_navigation
from locator import label_key

_DEP = re.compile(r"(.+?)(?: requires | depends on |依赖于|依赖|需要)(.+?)[.。]?")
_STATE = re.compile(r"([^:=]+?)\s*[:=]\s*([^:=]+)")


@dataclass(frozen=True)
class Schedule:
    edges: frozenset
    done: frozenset
    ready: tuple
    order: tuple


def schedule(criteria, lines):
    """Parse exact, visible binary relations and observed values, then stable Kahn sort."""
    if not 1 <= len(criteria) <= 24 or len(lines) > 48:
        raise ValueError("invalid schedule size")
    edges, done = set(), set()
    for raw in lines:
        line = label_key(raw)
        pair = _STATE.fullmatch(line)
        if pair:
            key, value = map(label_key, pair.groups())
            if key not in criteria or key in done or criteria[key] != value:
                raise ValueError("unexpected or unconfirmed value")
            done.add(key)
            continue
        dep = _DEP.fullmatch(line)
        if not dep:
            raise ValueError("unsupported dependency")
        child, parent = map(label_key, dep.groups())
        if (parent not in criteria or child not in criteria or child == parent
                or (parent, child) in edges or unsafe_navigation(parent) or unsafe_navigation(child)):
            raise ValueError("unbound or duplicate dependency")
        edges.add((parent, child))
    if not edges or any(child in done and parent not in done for parent, child in edges):
        raise ValueError("missing or violated prerequisite")
    # Check the whole graph, including a purportedly complete subcycle.
    remaining = set(criteria)
    while remaining:
        roots = remaining - {c for p, c in edges if p in remaining}
        if not roots:
            raise ValueError("cyclic dependency")
        remaining -= roots
    seen = set(done)
    ready, order = (), []
    while len(seen) < len(criteria):
        available = tuple(k for k in criteria if k not in seen
                          and all(p in seen for p, child in edges if child == k))
        if not available:
            raise ValueError("cyclic dependency")
        if not order:
            ready = available
        order.extend(available)
        seen.update(available)
    return Schedule(frozenset(edges), frozenset(done), ready, tuple(order))


def parse_board(criteria, items):
    """A trusted board has a distinct heading, dependency/status rows and field buttons."""
    rows = sorted(items, key=lambda c: (c.y, c.x))
    if (not 4 <= len(rows) <= 32 or len({c.text for c in rows}) != len(rows)
            or any(b.y-a.y < 22 for a, b in zip(rows, rows[1:]))
            or rows[0].text in criteria or not 60 <= rows[0].y <= 300):
        raise ValueError("unverified board geometry")
    labels, lines = [], []
    for item in rows[1:]:
        if _DEP.fullmatch(item.text) or _STATE.fullmatch(item.text):
            if labels:
                raise ValueError("mixed board rows")
            lines.append(item.text)
        else:
            if (item.y < 120 or item.y > 930 or unsafe_navigation(item.text)
                    or not re.fullmatch(r"[\w-]+(?: [\w-]+){0,5}", item.text)):
                raise ValueError("invalid board control")
            labels.append(item.text)
    plan = schedule(criteria, lines)
    if not plan.ready or any(k not in labels for k in criteria):
        raise ValueError("incomplete board controls")
    return (rows[0].text, tuple(labels), plan)
