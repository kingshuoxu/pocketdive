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
    --planner-model local-qwen --goal 'Set Theme to Solar and finish on SUMMARY' \
    --authorize-sandbox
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
success predicate, and observed again on native capture. This proves the
visible predicate, not arbitrary semantic truth; simulator fixtures also
independently check all selected settings.

The default Android video backend uses successive limited screenrecord
segments, restarted at safe boundaries when needed. iOS uses the same
length-delimited WDA multipart MJPEG transport tested earlier. The loop only
consumes the latest frame; it does not save the recording. A stream error stops
the task. The public CI only uses local inference. The benchmark uses the
official pinned Qwen2.5-1.5B-Instruct Q4_K_M GGUF and llama.cpp b7048 on public
CI (upstream assets verified by SHA-256, not included in the repo).

## Goal-contract revision

The first local-model holdout exposed premature completion and ineffective
taps. The runtime now extracts unordered, user-grounded preference criteria
once. Exact OCR matches of the currently visible criterion and its requested
value do not need another planner call. Terminal success can only use the
operator's explicit terminal predicate, and all extracted criteria must be
verified. If the model proposes completion on an intermediate screen, stop.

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
    --planner-model YOUR_TEXT_MODEL --goal 'Set Theme to Solar and finish on SUMMARY' \
    --authorize-sandbox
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
in the goal; route/coordinate fields or a mismatched goal are rejected. The
executor will not contact a model and stops if OCR cannot uniquely resolve the
current criterion. This is appropriate for portable bounded configuration
plans, not arbitrary visual navigation. The private DeepSeek plan experiment
and frozen artifacts are described in [the synthetic trial](../tests/long/deepseek-v2/README.md).
