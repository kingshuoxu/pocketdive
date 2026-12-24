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

## Fifth run: strict 26-step iOS pass; profile and consolidate guards

[Job 158258981300](https://github.com/kingshuoxu/pocketdive/actions/runs/51235506819/job/158258981300)
passed all 26 iOS steps (zero wrong touches and independent terminal
confirmation) in 507.8 s. The existing per-transition timers total 228.70 s
(mean 8.80 s, median 7.565 s; range 5.78–17.11 s) with no rejected observations.
The remaining 279.10 s includes input, pre-input checks, final confirmation
and overhead. Android passed all four cases. In the parallel 14-step iOS job,
WDA returned a session after 355.93 s, but the subsequent composite settings
request exceeded the normal 12-second HTTP timeout before fixture launch.
Two selective follow-ups were canceled without acquiring a hosted macOS
runner; the previous revision's separate 14-step success remains valid.

The next revision allows 90 s for the composite WDA settings update and
requires readback of all three exact settings before fixture launch (60 s
bounded read; no replay of a timed-out write). The
[Appium Settings API](https://appium.io/docs/en/latest/guides/settings/)
supports this readback. No fixture input starts on unknown settings.

For iOS, the autonomously selected native target is still anchored by OCR
and the duplicate guard, and the adapter still captures a new lossless
foreground-bracketed image after reading viewport geometry. An exact
RGB mismatch there causes a bounded re-observation before any tap is sent.
The redundant earlier full capture and adjacent foreground lookups are
consolidated into that final guard. Verification still requires two
independent images, and no dispatched input is ever replayed.
The ordinary no-retry path drops from four to three native captures and
from 18 to 12 Appium RPCs per step (source-path count, not measured speedup);
Android retains its capture/foreground checks. The CLI emits aggregate
`ios_profile` timing counters for frame acquisition (including nested MJPEG wait/decode), OCR/duplicate detection,
foreground/geometry/screenshot/tap RPCs and screenshot decoding before its
final JSON result. The same frozen inputs and strict receipt checks remain
unchanged. Compare the new simulator timings against the measured baseline;
do not claim a wall-clock improvement from call counts alone.

## Sixth run: both iOS tasks pass; exact same-source OCR reuse experiment

[Run 51270709200](https://github.com/kingshuoxu/pocketdive/actions/runs/51270709200)
completed all six tasks with 119 independently verified correct taps and
zero wrong taps. The 14-step iOS run took 227.58 s (16.26 s/step; previous
253.22 s on an older revision). The 26-step run took 452.11 s (17.39 s/step,
10.97% less elapsed time than 507.8 s). Both WDA launches returned within
47 s and settings readback completed within 0.15 s. The first-attempt
settings timeout did not recur on these two allocated runners; this is not
a universal startup reliability guarantee.

Profiling the 26-step success identified 394.83 s in decision OCR, native
target OCR plus duplicate guard, video/native verification OCR and terminal
OCR, about 87% of elapsed time. PNG decoding was only 10.48 s and MJPEG
decoding 6.74 s. The next experiment therefore changes neither resolution
nor OCR model or confidence threshold. It stores only the immediately
prior *verified*, independently recognized video and native observations.
On the subsequent fresh video/native captures, the corresponding OCR
result can be reused only on exactly identical RGB pixels and dimensions
(and the same recognition language). Video results are never substituted
for native OCR results or vice versa. The native uniqueness, location,
sparse fallback and visual duplicate guards still execute. Changed pixels
or retries require fresh OCR; an observation is consumed once, and post-tap
verification and final terminal confirmation each still independently OCR
both sources. Android and iOS native-source mode are unchanged. Logs emit
`ocr_reuse` per hit to measure actual savings. No data outside the current
task is retained.

The loopback tests use actual OCR across fresh frames: independent cache
hits, one-pixel video and native changes, duplicate-label refusal, and
independent terminal verification. Final acceptance remains the unchanged
frozen simulator contracts. Do not infer the real-world benefit from
the loopback test alone.

## Goal coverage regression

The next revision independently compiles every explicit assignment before
input and rejects missing or extra criteria in these unchanged contracts.
The earlier timing and click-receipt results remain transition evidence,
not proof of persisted setting state. This rerun verifies coverage checks
do not regress the same frozen mobile executor tasks.
