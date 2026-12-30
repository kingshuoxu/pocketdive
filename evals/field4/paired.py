"""Adjacent A/B runs on the same simulator. No fallback or score substitution."""
import json
import secrets
import time

# Balance order within language. These are fixed old tasks, never a holdout.
CONTROL_FIRST = frozenset(("R-en","D-zh","X4-zh","X5-en"))
WORKER_FIRST = frozenset(("D-en","R-zh","X3-en","X8-zh"))
PAIRS = CONTROL_FIRST | WORKER_FIRST


def compare(path, out, execute, run):
    recorded = set()
    failed = False
    with path.with_suffix(".control.jsonl").open("x", encoding="utf8") as side:
        def attempt(case, app, nonce):
            nonlocal failed
            key = case["id"]
            if case["arm"]!="gated" or key not in PAIRS:
                return execute(case,app,nonce,True)
            if key in recorded:
                raise ValueError("duplicate timing control")
            recorded.add(key)
            first = key in CONTROL_FIRST

            def control():
                nonlocal failed
                start = time.monotonic()
                trial = secrets.token_hex(16)
                try:
                    row = execute(case,app,trial,False)
                except Exception as exc:
                    row = dict(id=key,trial=trial,success=False,error=type(exc).__name__)
                row.update(arm="gated",control_first=first,paired_trial=nonce,
                           elapsed=round(time.monotonic()-start,3))
                print(json.dumps(row,ensure_ascii=False),file=side,flush=True)
                failed |= not row["success"]

            if first:
                control()
            try:
                return execute(case,app,nonce,True)
            finally:
                if not first:
                    control()

        status = run("ios",out,attempt)
    return int(bool(status or failed or recorded!=PAIRS))
