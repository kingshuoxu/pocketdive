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
the task. No cloud or paid model endpoint is built in. The benchmark uses the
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
