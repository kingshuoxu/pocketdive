# Model-selected actions

Use `--model-actions` to require a local text model to choose every tap in an
isolated simulator fixture. The usual goal agent can take exact matches
without calling a model. `--require-model-plan` separately checks whether the
model can extract the requested field/value pairs. These two options measure
different capabilities and may be combined.

## Run

Start the pinned llama.cpp server on loopback with a writable temporary
directory in `RUNNER_TEMP`. Use the isolated simulator and dependencies in
[verified goals](verified-goals.md). No remote model, credentials or image
uploads are needed.

```sh
bash tools/start_local_planner.sh
```

In another shell on the **same isolated host**, run the following suites.
The first two use intercepted Chromium pages. The third needs the disposable
Android emulator and installed test APK.

```sh
python tools/navigation_acceptance.py
python tools/vehicle_web_acceptance.py --model-actions
python tools/vehicle_acceptance.py --serial emulator-5554 --model-actions
```

For a first proposal without dispatch, open the matching test fixture and run

```sh
python autonomous.py --serial emulator-5554 --package com.example.pocketdive \
  --planner-model local-qwen --model-actions --capture native \
  --goal 'Theme = Dark; Volume = Quiet; finish on Summary'
```

Only the existing allowlisted sandbox apps are supported. Dispatch requires
`--authorize-sandbox`. Use `--verify-persistence` with a trusted test harness
when durable state matters. A verified transition alone proves no write.
A failed or incorrect write is reported and never replayed or rolled back.

## Action contract

1. Fully parse an explicit or supported spoken goal before taking input.
   Keep the terminal criterion and independent storage oracle outside the
   model. The planner sees only OCR-derived text and pending settings.
2. At a menu, compare the category for one outstanding field with the category
   for the group. If two valid choices differ, ask the model to disambiguate
   those two. A refusal, malformed choice or exhausted budget stops the task.
   At a field, the model must select a visible value, including when an exact
   rule match exists. A wrong choice stops without a rule-based replacement.
3. Check the selected text, position and page anchors on a fresh native
   capture before input. Recheck the screen immediately before a gesture.
   Count a step only after a distinct state is corroborated. If a value is
   repeated on the next page, strict mode requires the old field to disappear
   and both captures to show the same new requested field and target.
4. Return at most once from a dead end by a visible return control. Verify
   the restored menu and exclude the visited edge. After editing, a screen
   with no recognizable goal field or terminal stops further input.
5. Read `model_trace` for the verified actions and their originating call
   numbers. `model_steps` counts verified taps. `model_calls` can be greater
   due to disambiguation, stale observations or goal extraction. A timed-out
   call is never a successful action. Local action requests have a 120-second
   socket timeout capped by the remaining task budget. Other requests retain
   their 45-second timeout.

## Scope and evidence

The fixture must start on a trusted read-only menu or the requested
setting. Menu screens have a visible heading above the choices. Submenus
retain that heading and have a visible return link. A changed heading with a
return control permits only the return. OCR alone cannot certify that a
control is harmless. Do not run on production apps, accounts or real devices.
Only taps are supported. The model has no DOM, route table, hidden element
IDs, ADB tree or test answers. Screen layouts with duplicated text, unknown
navigation or unrecognized language can stop safely. For overlapping option
names across fields, an additional pixel check accepts only a single
heading over regular, visibly separate button cards on both captures.

The navigation regression suite contains nine positive tasks, four expected
refusals and two separate recovery/safety probes. Its first 13 tasks were
used during development. Keep fresh evaluation results separate from this
suite. A passing refusal is never a completed goal.

The GitHub workflow runs the browser suites and short Android and iOS video
checks on relevant pushes to `codex/grounded-planner`. The mobile checks use
two live OCR sources, native touch receipts and a matched restart to verify
successful and dropped writes. To reproduce just this mobile subset, append
`--model-actions-only` to the platform's existing local v2 shard 0 command
in `.github/workflows/autonomous-acceptance.yml`. The full local v2 shard 0
continues to report frozen long-task scores separately.
