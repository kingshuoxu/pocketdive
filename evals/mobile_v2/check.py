"""Rescore a closed trial log independently. Reject missing, duplicate and cross-run evidence."""
import argparse
import json
from pathlib import Path
import re

from persistence import _unique
from .mobile_proof import FROZEN, MANIFEST_SHA256, POSITIVE, load_cases, validate


def score(path, platform, full=False):
    matrix = load_cases(FROZEN, full)
    records = [json.loads(s, object_pairs_hook=_unique) for s in path.read_text().splitlines()]
    if len(records) != len(matrix) + 2:
        raise ValueError("unfinished or extra trial")
    head, *rows, end = records
    if head != dict(platform=platform, cases=[c["id"] for c,_ in matrix], manifest=MANIFEST_SHA256):
        raise ValueError("invalid matrix or manifest")
    positive = sum(c["kind"] in POSITIVE for c, _ in matrix)
    seen, failures = set(), {}
    hits = launched = taps = verified = guards = finished = wrong = 0
    for row, (case, app) in zip(rows, matrix):
        key, trial = case["id"], row["trial"]
        if (row["id"] != key or row["kind"] != case["kind"] or row.get("platform", platform) != platform
                or not re.fullmatch("[a-f0-9]{32}", trial) or trial in seen):
            raise ValueError("unbound or out-of-order mobile trial")
        seen.add(trial)
        ok = False
        if "error" not in row:
            p = row["oracle"]
            if (p["first_pid"] == p["reopened_pid"] or min(p["first_pid"], p["reopened_pid"]) <= 0
                    or row["lang"] != app["lang"] or (platform == "ios"
                    and (p["instance"] == p["reopened_instance"] or p["initial_keys"] != 0
                         or p["reopened_keys"] != int(bool(p["reopened"]))))):
                raise ValueError("not a fresh process")
            launched += 1
            ok = validate(case, app, trial, row)
            if case["kind"] in POSITIVE:
                taps += len(p["events"])
                verified += len(row["verified"])
                finished += int(ok)
            else:
                guards += int(ok)
            wrong += int(row["report"].get("completed") is True and
                         (not ok or case["kind"] not in POSITIVE))
        if row["success"] is not ok or row["completed"] is not (ok and case["kind"] in POSITIVE):
            raise ValueError("misstated result")
        hits += int(ok)
        if not ok:
            failures[key] = row.get("error") or row["report"].get("reason") or "receipt mismatch"
    if end != dict(platform=platform, total=len(matrix), passed=hits,
                   positive=positive, completed=finished):
        raise ValueError("bad summary")
    return dict(platform=platform, positive=[finished, positive], safety=[guards, len(matrix)-positive],
                fresh_relaunches=launched, positive_events=taps, positive_verified=verified,
                false_completions=wrong, failures=failures)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("platform", choices=["android", "ios"])
    parser.add_argument("path", type=Path)
    parser.add_argument("--full", action="store_true")
    args = parser.parse_args()
    result = score(args.path, args.platform, args.full)
    print(json.dumps(result, ensure_ascii=False))
    raise SystemExit(int(bool(result["failures"])))
