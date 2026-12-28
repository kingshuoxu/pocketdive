"""Independent CI check for the local mobile acceptance runner's stdout."""

import argparse
import json
import re
from pathlib import Path

TESTS = Path(__file__).resolve().parents[1] / "tests"
MODEL_CASES = ("write-reopen", "write-fails")
VEHICLE_CASES = ("normal", "drop", "wrong", "entry", "free")
SUITES = (
    ("stateful", "stateful", "stateful_suite_passed"),
    ("model_actions", None, "model_actions_passed"),
    ("scroll", "scroll", "scroll_suite_passed"),
    ("text_smoke", "text", "text_smoke_passed"),
    ("text_agent", "text-agent", "text_agent_passed"),
    ("cross_app", "cross-app", "cross_app_passed"),
    ("foreground_recovery", "recovery", "foreground_recovery_passed"),
)


def case_ids(folder, suite="v1"):
    corpus = json.loads((TESTS / folder / f"holdout-{suite}.json").read_bytes())
    return [row["id"] for row in corpus]


def expected(platform, suite, shard, smoke):
    if smoke:
        if (suite, shard) != ("v2", 0):
            raise ValueError("model-only runs require v2 shard 0")
    else:
        frozen = case_ids("long", suite)[2 * shard:2 * shard + 2]
        if len(frozen) != 2:
            raise ValueError("invalid frozen shard")
        yield from (("frozen_result", case) for case in frozen)
    if (suite, shard) == ("v2", 0):
        for group, folder, flag in SUITES:
            if smoke and group != "model_actions":
                continue
            cases = case_ids(folder) if folder else MODEL_CASES
            yield from ((group + "_result", case) for case in cases)
            yield flag, None
        if platform == "android" and not smoke:
            yield from (("vehicle", case) for case in VEHICLE_CASES)
            yield "vehicle_persistence_passed", None
    if not smoke:
        yield "summary", None


def receipts(lines):
    for line in lines:
        if not line.lstrip().startswith("{"):
            continue
        event = json.loads(line)
        # Vehicle cases are top-level objects. Other cases use named envelopes.
        if "case" in event:
            yield "vehicle", event
        elif "shard" in event:
            yield "summary", event
        else:
            for key in event:
                if key.endswith("_result"):
                    yield key, event[key]
                elif key.endswith("_passed"):
                    yield key, event


def verify_stability(stream, platform):
    """Validate the 20 original attempts, including independent restart receipts."""
    android = platform == "android"
    group = "cross_app_result" if android else "text_agent_result"
    case = "two-app-multi-setting" if android else "multi-field-reordered"
    folder = "cross-app" if android else "text-agent"
    corpus = json.loads((TESTS / folder / "holdout-v1.json").read_bytes())
    target, = (c for c in corpus if c["id"] == case)
    seen = set()
    for i in range(1, 21):
        key, row = next(stream, (None, None))
        if (key != group or not isinstance(row, dict) or row.get("case") != case
                or type(row.get("iteration")) is not int or row["iteration"] != i
                or row.get("success") is not True):
            raise ValueError(f"missing or failed {case} attempt {i}")
        for field in (("trial", "secondary_trial") if android else ("trial",)):
            trial = row.get(field)
            if not isinstance(trial, str) or not re.fullmatch("[0-9a-f]{32}", trial) or trial in seen:
                raise ValueError(f"missing or reused fixture identity at attempt {i}")
            seen.add(trial)
        if android:
            apps = target["apps"]
            valid = (row.get("completed") is True and row.get("apps") == target["order"]
                     and row.get("switches") == row.get("switch_attempts") == 1
                     and row.get("native_counts") == {k: [v["touches"], 0, True] for k, v in apps.items()}
                     and row.get("reopened") == {k: v["expected"] for k, v in apps.items()})
        else:
            diag = row.get("read_diagnostics", {})
            valid = (row.get("agent_completed") is True and row.get("steps") == 5
                     and diag.get("ios-focus-dispatch") == diag.get("ios-focus-confirmed") == 2
                     and row.get("focuses") == row.get("inputs") == row.get("input_attempts") == 2
                     and row.get("writes") == row.get("saves") == row.get("save_attempts") == 1
                     and row.get("reopened") == target["expected"])
        if not valid:
            raise ValueError(f"native state or operation counters disagree at attempt {i}")
    key, row = next(stream, (None, None))
    if (key != "stability_passed" or row.get("platform") != platform or row.get("rounds") != 20
            or row.get("stability_passed") is not True or next(stream, None) is not None):
        raise ValueError("missing, invalid or extra stability receipts")
    return 20


def verify(lines, platform, suite, shard, smoke):
    """Check each case exactly once, then match the terminal receipt."""
    stream = receipts(lines)
    if suite == "stability":
        if smoke or shard != 0:
            raise ValueError("stability requires shard 0 and no smoke flag")
        return verify_stability(stream, platform)
    frozen = []
    count = 0
    for key, case in expected(platform, suite, shard, smoke):
        actual, row = next(stream, (None, None))
        if actual != key or not isinstance(row, dict):
            raise ValueError(f"missing or out-of-order {key} receipt")
        if case is not None:
            if row.get("case") != case or row.get("success") is not True:
                raise ValueError(f"required a passing {key} receipt for {case}")
            if key == "frozen_result":
                frozen.append(row)
            count += 1
        elif key == "summary":
            if (row.get("platform") != platform or type(row.get("shard")) is not int
                    or row["shard"] != shard or row.get("case_index", -1) is not None
                    or row.get("total") != 2 or row.get("success") != 2
                    or row.get("rows") != frozen):
                raise ValueError("wrong platform, shard or frozen result summary")
        elif row[key] is not True or (key == "model_actions_passed" and row.get("platform") != platform):
            raise ValueError(f"invalid {key} receipt")
    if next(stream, None) is not None:
        raise ValueError("unexpected or duplicate receipt")
    return count


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("log", type=Path)
    parser.add_argument("--platform", choices=("ios", "android"), required=True)
    parser.add_argument("--suite", choices=("v1", "v2", "stability"), required=True)
    parser.add_argument("--shard", type=int, choices=range(3), required=True)
    parser.add_argument("--smoke", choices=("true", "false"), required=True)
    args = parser.parse_args()
    with args.log.open(encoding="utf-8") as log:
        total = verify(log, args.platform, args.suite, args.shard, args.smoke == "true")
    print(f"Verified {total} {args.platform} case receipts for {args.suite} shard {args.shard}")
