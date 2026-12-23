# Private-model, real-simulator evaluation

The input dataset `holdout-v2.json` was frozen before this run. The four
previously unexecuted cases 3–6 (14, 18, 21, 26 steps) each received exactly
one private DeepSeek Flash text-only planning request on 2026-12-22.
The planner saw only the public synthetic natural-language goal, not the
fixture's page order, target coordinates, expected answer JSON or native tree.
No response was manually corrected or retried. The validated output is stored
here as unordered, goal-hash-bound setting criteria (not a sequence of taps).
Only the synthetic criteria and aggregate usage are saved. No API key,
request headers or raw model response is included.

The precompiled workflow tests these criteria on actual Android and iOS
simulators using the live stream, OCR, native lossless screenshot agreement,
and independent nonce-bound terminal/touch count receipt. It does **not**
call the model provider or use a credential. If an observed screen is
ambiguous or a criterion cannot be resolved, the agent stops. No online model
fallback is available in that workflow. This tests a genuine hybrid
plan-and-execute pipeline for bounded configuration tasks, not arbitrary
cross-app tasks or live multimodal model reasoning.

## First run and follow-up

[Run 50999293604](https://github.com/kingshuoxu/pocketdive/actions/runs/50999293604):
Android completed all four cases (79 verified taps, no wrong taps). On iOS,
one fixture launch timed out before execution; the other case stopped after
one independently recorded correct tap whose visual transition could not be
verified. Neither iOS task completed. The follow-up gives WDA a bounded longer
observation window and logs rejection categories, but still never retries a
dispatched tap and refuses empty OCR as completion evidence. Re-run the same
frozen contracts without altering the model output or using a provider key.

## Second run and semantic recovery

[Run 51004362119](https://github.com/kingshuoxu/pocketdive/actions/runs/51004362119)
again passed 4/4 Android tasks (79 real touches, zero wrong). iOS launch and
terminate both timed out on one runner; the other reached one correct tap,
then failed on five OCR-signature mismatches despite pixel scene agreement.

The next revision launches the fixture through an established XCUITest session
and checks the independent, fresh nonce with zero touches before starting the
agent. It retains both continuous video and lossless native-image evidence.
When unrelated text differs, a structured goal may proceed only if both
images independently recognize the same unique next goal subject and value
(at matching locations), or the explicit terminal anchor. The previous state
and tapped label must be absent, and scene pixels must still corroborate.
Unstructured navigation retains exact OCR agreement; uncertain taps are never
replayed. Frozen goal data and model output are unchanged.

## Third run: verified semantic recovery; isolate WDA startup

[Run 51010144810, attempt 2](https://github.com/kingshuoxu/pocketdive/actions/runs/51010144810/attempts/2)
completed the 14-step iOS task (14 independent taps, zero wrong, 253.22 s).
Two transitions used the new dual-source goal-anchor evidence, rather than
full OCR-signature equality. The 26-step case did not reach input: WDA's
HTTP port was unavailable while session creation timed out. Android's four
cases passed and the 70 regular tests passed on this revision.

The next run separates the pinned WDA Xcode compilation from session startup,
using a fresh DerivedData directory on the exact simulator and Appium's
prebuilt-WDA capability (see the [XCUITest driver 10.43 guide](https://appium.github.io/appium-xcuitest-driver/10.43/guides/run-prebuilt-wda/)).
It logs timed fixture install, WDA build, WDA launch, session readiness, and
fresh fixture receipt stages. The agent still cannot act before all readiness
checks, and the original frozen model criteria remain unchanged. No API key
is used. The longer launch limit is a bounded infrastructure allowance only.

## Fourth run: 26 correct touches, terminal OCR timeout

[Run 51019399916, job 158246874582](https://github.com/kingshuoxu/pocketdive/actions/runs/51019399916/job/158246874582)
confirmed WDA build (174.52s), session readiness (37.48s) and fresh fixture
receipt (10.1s). The iOS agent dispatched 26 taps; the independent native
receipt confirmed 26 correct, zero wrong, and the terminal screen. The
controller verified 25 transitions and then stopped because the Tesseract
read timed out after the 26th tap. Strict agent acceptance therefore failed
(554.29s overall); the native receipt alone was not used to claim success.

The next revision allows bounded recovery of read-only OCR subprocess
timeouts by capturing a fresh observation. This applies before input,
after input, and during terminal confirmation; it never resends an already
dispatched action or accepts missing evidence. Other subprocess timeouts
remain errors. The same dual-source checks and frozen criteria are retained.
