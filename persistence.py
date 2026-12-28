"""Independent completion evidence from a trusted test harness.

The controller never sends target values to the reader. A one-use challenge
binds its reply to this terminal observation. The harness is responsible for
reading the current session's durable state (never the currently drawn UI).
"""
import json
import os
import secrets
import select
import stat
import time

from locator import label_key


def _unique(items):
    data = {}
    for key, value in items:
        if key in data:
            raise ValueError("duplicate field")
        data[key] = value
    return data


def ready_pipe(stream):
    """Reject terminals, preloaded responses and absent readers before input."""
    try:
        fd = stream.fileno()
        return stat.S_ISFIFO(os.fstat(fd).st_mode) and not select.select([fd], [], [], 0)[0]
    except (AttributeError, ValueError, OSError):
        return False


def _line(fd, deadline):
    data = bytearray()
    while len(data) <= 65536:
        left = deadline - time.monotonic()
        if left <= 0 or not select.select([fd], [], [], left)[0]:
            raise TimeoutError
        block = os.read(fd, 4096)
        if not block:
            raise ValueError("missing persistence response")
        data.extend(block)
        if b"\n" in block:
            if len(data) > 65536 or not data.endswith(b"\n") or data.count(b"\n") != 1:
                raise ValueError("invalid response framing")
            # A single write may cross the 4096-byte read boundary just
            # after the newline. Reject any already queued second reply.
            if select.select([fd], [], [], 0)[0] and os.read(fd, 1):
                raise ValueError("multiple persistence responses")
            return data.decode("utf-8")
    raise ValueError("oversized response")


def pipe_reader(fd, emit):
    def read(deadline):
        challenge = secrets.token_hex(16)
        emit(json.dumps({"persistence_request": challenge}))
        reply = json.loads(_line(fd, min(time.monotonic() + 120, deadline)),
                           object_pairs_hook=_unique)
        if (not isinstance(reply, dict) or set(reply) != {"challenge", "fields"}
                or reply["challenge"] != challenge):
            raise ValueError("invalid persistence response")
        return reply["fields"]
    return read


def confirm(result, expected, read, deadline):
    """Only a full, independent readback can elevate a visible success."""
    failed = dict(result, completed=False, persistence_verified=False)
    try:
        if time.monotonic() >= deadline:
            raise TimeoutError
        fields = read(deadline)
        if time.monotonic() >= deadline:
            raise TimeoutError
        if not isinstance(fields, dict) or len(fields) > 100:
            raise ValueError
        actual = {}
        for key, value in fields.items():
            if not all(isinstance(x, str) and 0 < len(x) <= 120 and label_key(x)
                       for x in (key, value)):
                raise ValueError
            name = label_key(key)
            if name in actual:
                raise ValueError
            actual[name] = label_key(value)
    except (ValueError, RuntimeError, OSError, TypeError, RecursionError):
        # Never expose the oracle's raw response or exception to planner/logs.
        return dict(failed, reason="persistence readback unavailable or invalid")
    if not expected or any(actual.get(k) != v for k, v in expected.items()):
        return dict(failed, reason="persistence readback mismatch")
    return dict(result, persistence_verified=True, completion_evidence="persisted-state-readback")
