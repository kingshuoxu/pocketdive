# Reproducing the mobile stability checks

Run **Autonomous frozen mobile tasks** with the **stability** suite. It uses
shard 0 and starts one disposable emulator and one simulator on separate
runners. A push to `codex/mobile-stability` also runs the normal v2 shard 0
and the browser suite alongside these two jobs. The two stability cases use
explicit operator goals, so the stability jobs need no model or secrets.

Each runner executes one pinned case 20 times in sequence. Every iteration
uses fresh app state, a new fixture ID, and a new CLI process. Each attempt
counts once, even if it fails. No stop-and-restart or replacement of failed
attempts is allowed within a series. The controller does not receive the
expected values or the native verification counters from the harness.

* Android runs `two-app-multi-setting`. It verifies Atlas, activates Beacon
  once, confirms the foreground twice, checks the native app receipt and
  starts a new video source. After reopening, each app must have both
  expected values, two touches, and zero mistakes.
* iOS runs `multi-field-reordered`. It focuses Note, then Code by unique
  native identity after confirming visibility, geometry and the current
  screen. Each field must independently enter editing. There must be two
  focus dispatches and confirmations, two inputs and one save. The original
  fixture checks the two values and native counters again on reopen.

With no active iOS responder, the first field receives one 140 ms native
press by element ID. Moving between fields uses a single element click.
Neither a successful WebDriver response nor a visible keyboard authorizes
typing. The expected editing event and unchanged form must be observed
again. Missing focus or uncertain delivery never triggers a fallback tap.

When the iOS guard rejects a frame before dispatch and a fresh video and
screenshot pair repeats an already known caret phase, the controller takes
up to two more pairs at unequal intervals. It checks the native form between
observations. A new phase must match the original anchor outside the active
caret and must not overlap the next target. Other changes require fresh OCR
from both sources. The rejected screenshot is never added as an alternate.
All five re-observation rounds get a subsequent exact full-screen check.

After one iOS save, no new target must be recognized. Confirm the same
form identity, exact values, and one native write before and after a fresh
video and screenshot pair. If a read-only operation exhausts its transport
retries, restart this proof once within the original deadline. A changed
form, value, write count or foreground fails immediately. No confirmation
path dispatches a second save. Reopening the fixture remains independent.

Only read-only checks can be retried after a transient observation failure.
An uncertain input or app switch is never replayed. Per-case diagnostics
report the failed stage, error class or bounded observation counts without
logging unsanitized controller exceptions or user input.

In the separate Android interruption tests, a proven status-bar reflow can
be followed by a clock tick during the final read. If the receipt and layout
are unchanged and the new pixels are confined to that inert system bar, the
controller may reacquire evidence once. It requires three identical full
screenshots including the bar, fresh video, both OCR results, the layout
and the original receipt. A second change or any content change stops the
recovery. The original checkpoint and single activation budget stay intact.

The CLI mode for an already prepared test device is
`--suite stability --shard 0 --provider local` on the normal simulator
command in the workflow. Use the workflow for provisioning and cleanup.
An independent step checks the log even when the runner exits early.
For example, verify a saved iOS stdout log with

```sh
python3 tools/check_mobile_results.py mobile-results.log --platform ios --suite stability --shard 0 --smoke false
```

A missing, duplicate, failed or out-of-order case, a reused fixture ID,
inconsistent native evidence or an absent final summary fails the job.
For v1, v2 and model-only runs the checker requires the exact cases and
summaries for the selected platform and shard. A correctly rejected negative
case counts as a passing test but never as a completed user goal.
