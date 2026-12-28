# Experimental goal agent

This is an opt-in host CLI prototype, not a general-purpose phone agent.
Autonomous input is limited to the disposable Android emulator or booted local
iOS Simulator fixture. An explicit package, goal and authorization are required
for dispatch; no external app, account, physical phone or sensitive task is
supported. Ctrl-C exits. Limitations include **tap-only** actions, no keyboard,
scrolling, recovery through arbitrary navigation or automatic sensitive
actions. It is not safe to broaden the package allowlist just for convenience.

With a local OpenAI-compatible planner:

```sh
python autonomous.py --serial emulator-5554 --package com.example.pocketdive \
    --planner-model local-qwen --goal 'Set Theme to Solar; finish on SUMMARY' \
    --authorize-sandbox --transition-only
```

On iOS, specify an existing authorized local Appium session using
`--ios-session`, with package `com.example.pocketdive.iosfixture`. Use the
normal independently captured PNG setting (screenshotQuality: 0), and MJPEG on
loopback with matching geometry. Without `--authorize-sandbox` the CLI returns
a first proposal instead of sending input. `--capture native` is a diagnostic
alternative; it is not continuous stream mode.

The planner receives OCR labels, their coarse positions, the user goal and
bounded verified history; it returns only a label ID. A local text model is
used by default; an optionally configured VLM sees a picture only on explicit
OCR uncertainty. It still cannot issue an unanchored coordinate or icon tap.
The existing single-gesture OmniParser path is separate and not enabled for
automatic actions in this version. Each gesture checks the stream against a
lossless native screenshot, resolves one target with independent duplicate
checks, checks that screen again, then dispatches once. The next state must be
different, the prior target must disappear, and the stream and PNG must agree.
Pre-gesture races re-observe within a small bound; unknown dispatch never
retries. A terminal label must be stated in the goal or supplied as an explicit
success predicate, and observed again on native capture. The standard CLI
also requires the terminal screen to show each requested literal field/value
once, on both fresh sources at agreeing locations. An already-correct
terminal state can complete with zero gestures. A navigation transition or
successful tap alone is not proof of a write. This is visible read-back, not
proof of arbitrary semantic truth or durability. The examples explicitly use
`--transition-only` for the original synthetic click/performance benchmark
whose summary exposes touch receipts but not field values; do not use that
mode as evidence of persisted state.

The default Android video backend uses successive limited screenrecord
segments, restarted at safe boundaries when needed. iOS uses the same
length-delimited WDA multipart MJPEG transport tested earlier. The loop only
consumes the latest frame; it does not save the recording. A stream error stops
the task. The public CI only uses local inference. The benchmark uses the
official pinned Qwen2.5-1.5B-Instruct Q4_K_M GGUF and llama.cpp b7048 on public
CI (upstream assets verified by SHA-256, not included in the repo).

For spoken English and Chinese requests, multi-field screens and the
independent storage check, see [verified goals](verified-goals.md).
Use `--verify-persistence` with a trusted test harness when the acceptance
criterion includes durable values.

For per-tap local model decisions, the bounded return path and the separate
browser and native suites, see [model-selected actions](model-actions.md).
The exact-match fast path below describes the default mode.

## Goal-contract revision

The first local-model holdout exposed premature completion and ineffective
taps. Explicit setting assignments now go through an independent,
total-consumption compiler before a gesture is possible. It recognizes
literal relations such as `Theme = Dark`, `Set Theme to Dark`,
`Dark for Theme`, or `将主题设为深色`, separated by commas or semicolons.
Unknown clauses, contradictory assignments and ambiguous conjunctions stop
the entire task rather than silently discarding part of the goal. This is
a bounded grammar, not general natural-language understanding. An explicit
terminal label remains required for execution.

Exact OCR matches of the currently visible criterion and its requested value
do not need a model call. The model is available for navigation when applicable.
Use `--require-model-plan` to exercise model extraction itself; its unordered
subject/value set must match the independent compiler exactly (no missing,
extra, reversed or duplicate entries). There is no automatic retry or
fallback that hides a wrong model proposal. Precompiled contracts are held to
the same full coverage requirement.

To evaluate planning without a simulator or API credential, start the
pinned local model server and run `python tools/planner_benchmark.py`.
Use `--compiler-only` to test just deterministic coverage. Before the bilingual
prompt and terminal preprocessing revision, on one cloud CPU run, the frozen 32-goal text corpus gave 15/15 supported exact sets and
17/17 expected refusals for the compiler. Raw Qwen2.5-1.5B-Instruct Q4_K_M
extraction matched 2/15 supported sets (median 0.71 s; no model timeouts).
The model failures included omissions, reversals, malformed criteria and
extra terminal-navigation criteria. These are planning-only numbers, not
mobile E2E accuracy. Unsupported positive user goals are not counted as
successful mobile tasks.

The existing frozen mobile suite checks selected options and terminal
transitions through independent fixture receipts. It does not establish
persisted writes, arbitrary navigation, cross-app handoffs or success of
general natural-language tasks. For subsequent E2E acceptance, require both
agent completion and independent final state, count false completion and
unexpected side effects separately, and report unsupported tasks as explicit
failures in a fixed positive-task denominator. Keep whole app/state families
held out (settings/ambiguity, scrolling, text entry, cross-app handoff,
interruption/recovery), and do not reveal expected routes or oracle data to
the agent.

DeepSeek is an optional explicit `--provider deepseek --planner-model
deepseek-flash` mode. Read the credential from the private process environment
`POCKETDIVE_DEEPSEEK_KEY`; never put it in source, CLI arguments, fixtures or
logs. The only remote endpoint is DeepSeek's official HTTPS chat completions
endpoint. It receives text-only synthetic goals/OCR, never screenshot pixels,
and the CLI caps external calls at 12 with a cumulative input and generated-token budget. The external model is not reached by
the default local mode. Public CI runs local models only and never receives a DeepSeek credential. External API tests are restricted to private execution environments with explicitly configured temporary process credentials; do not add a repository secret for this purpose.


## Bring your own model (OpenAI-compatible)

Remote mode is opt-in, uses a user-selected HTTPS Chat Completions base URL,
expects Bearer authentication from the temporary `POCKETDIVE_MODEL_API_KEY`
environment variable (or choose an existing environment variable by name via
`--api-key-env OPENAI_API_KEY`), refuses URLs containing credentials, queries, fragments
or insecure schemes, and does not follow redirects. A full
`/chat/completions` URL also works. The Key is removed from the child-process
environment as soon as the client has read it. Do not store it in a GitHub
secret for this project, command-line argument, checked-in file, or CI log;
public CI does not read it. Only network requests to the configured provider
receive the Authorization header.

```sh
# Bash: no terminal echo, no key in shell history or command-line arguments.
read -r -s -p 'API Key: ' POCKETDIVE_MODEL_API_KEY; echo
export POCKETDIVE_MODEL_API_KEY
python autonomous.py --serial emulator-5554 --package com.example.pocketdive \
    --provider openai-compatible --planner-url https://YOUR_PROVIDER/v1 \
    --planner-model YOUR_TEXT_MODEL --goal 'Set Theme to Solar; finish on SUMMARY' \
    --authorize-sandbox --transition-only
unset POCKETDIVE_MODEL_API_KEY
```

Local OpenAI-compatible model servers still use `--provider local
--planner-url http://127.0.0.1:11434/v1` with the chosen model ID and no API key.
The built-in text-only DeepSeek preset remains available. Generic model
providers must support Chat Completions and return a JSON object fitting the
agent's schema; use `--json-mode prompt-only` if they do not implement
`response_format: json_object`. This is not a guarantee about every vendor,
model, authentication scheme or reasoning-specific API parameter.

If the chosen HTTPS service supports both text and vision models, set
`--vision-model YOUR_VLM --allow-remote-vision` explicitly. The text model
gets OCR text and goal/history first, then the agent may call the configured
vision model on ambiguity; images are not sent in the default text-only path.
Remote fallback has a separate two-image and per-image size bound, and actions
still need lossless OCR anchors. Additional external calls have attempt/input
and output bounds, and malformed responses stop; no automatic retry.

The original reviewed VLM CLI supports external providers as an opt-in
fallback too:

```sh
python pocket_dive.py --video synthetic-fixture.mp4 --steps 1 \
    --model-provider openai-compatible --endpoint https://YOUR_PROVIDER/v1 \
    --model YOUR_VLM --allow-remote-vision --task 'Inspect the test screen'
```

Set the same private environment variable before that command. A unique OCR
or template match bypasses the VLM. User authorization is still required for
sending a gesture; replay cannot send input, and actual iOS inputs remain
OCR-only in the original reviewed CLI. Only send synthetic or knowingly
authorized content to user-selected external services.

### Precompiled goal contracts

To separate a private planner credential from a public/emulator executor, pass
`--goal-contract path/to/contract.json` instead of a model. A version-1
contract contains only `{"schema":1,"goal_sha256":"...","criteria":[{"subject":"...","value":"..."}]}`,
with SHA-256 of the exact UTF-8 user goal. Criteria are unordered and grounded
in the goal and must cover every explicit assignment; route/coordinate fields or a mismatched goal are rejected. The
executor will not contact a model and stops if OCR cannot uniquely resolve the
current criterion. This is appropriate for portable bounded configuration
plans, not arbitrary visual navigation. The private DeepSeek plan experiment
and frozen artifacts are described in [the synthetic trial](../tests/long/deepseek-v2/README.md).

### Stateful read-back acceptance

A separate frozen three-case fixture mode uses actual Android SharedPreferences
or iOS UserDefaults with a unique nonce. It tests successful write and reopen,
a correct tap whose write is deliberately suppressed, and an already-satisfied
goal with zero touches. UI read-back reports stored fields; the harness checks
the same nonce, touch receipt and exact expected value map (including an
unrelated Language field) after terminating and reopening the app. The
fixture-only expected outcomes are never supplied to the planner. Test
controls are included separately from the old timing suite, and the expected
refusal is not a completed positive task. Local OCR/loopback tests are not
device acceptance; real simulator run results must be inspected separately.


### Bounded list search (scroll prototype)

`--allow-scroll` enables a bounded downward list search in the same disposable
simulator fixture only, with normal strict final-state readback. It is not
an arbitrary-app swipe capability and is not enabled for transition-only
performance tests. A unique requested section must be visible near the top
and its requested value must be absent from both independently inspected
screens; the body must have visible content. The agent uses one fixed
interior vertical gesture, never model-supplied coordinates. It requires
independent new content at matching locations, a retained row moving upward, and the same section after
each scroll; unchanged or uncertain delivery is not retried. Scrolling
counts toward both the six-scroll and existing task gesture/deadline bounds.
A visible exact match takes precedence; visible duplicates refuse rather
than hiding them with a scroll. This does not establish global uniqueness of
offscreen duplicate labels or support reverse search.

The separate frozen scroll corpus checks two offscreen targets, one visible
target (zero scrolls), and a visible duplicate negative control. The
independent harness compares persisted values and touch receipt after app
reopen; scroll counts come from agent-verified transitions, and an independent native
fixture max-offset receipt must survive reopening (nonzero only for offscreen tasks). No historical performance or stateful cases change.
### Explicit text entry (local-only prototype)

For the disposable two-field test form, `--allow-text` accepts a bounded
explicit goal such as `Type "Ridge9" into Alias; save` or several semicolon-
separated assignments followed by `save`. Literal case is preserved; only
ASCII letters, digits and single inter-word spaces are supported. All target
fields must be uniquely visible and empty before the first gesture. The
controller confirms the label in both continuous video and a fresh lossless
screenshot, corroborates its native field and focus, checks exact values and
unrelated fields after every input, then permits one explicit SAVE. It fails
closed on uncertain dispatch, conflicting labels, occupied fields or unknown
targets. No remote model configuration or native-only capture is accepted.
The executor does not emit the literal or OCR/field contents to its logs.
The independent synthetic harness verifies persisted values and focus/save
counts after restarting the fixture; it is separate from click, scroll and
native-input mechanism benchmarks. The form uses fixture-specific native
metadata guards and is not general-purpose text entry, Chinese IME, or
arbitrary application automation. Arbitrary cross-app handoffs and
interruption recovery remain unfinished task families.
