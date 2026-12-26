# Spoken goals and durable outcome checks

These experiments use the same disposable simulator allowlist as the [goal agent](autonomous-agent.md). No production apps or accounts are involved. Stop on an ambiguous request or uncertain input delivery. A task may have touched a control before a later check failed. Do not blindly replay it.

## State the success condition

| Mode | Required evidence | May the caller report that the values persisted? |
|---|---|---|
| `--transition-only` | Verified transitions and a terminal label | No |
| Default strict goal | Terminal label and every requested field/value in two fresh observations | No |
| `--verify-persistence` | Strict goal plus an independent, current storage readback | Only on `completed: true` and `persistence_verified: true` |

The first two modes return `persistence_verified: null` on completion. A failed storage check returns a nonzero exit code, `completed: false`, `persistence_verified: false` and a reason. The evidence field still records how far verification got. The controller sends no further gestures and cannot repair a failed save. A matching readback proves the requested stored values. It makes no claim about unrelated fields or whether a write was necessary.

### Connect a trusted test harness

Use `--authorize-sandbox --verify-persistence` with a dedicated empty stdin pipe from the test harness. This interface supports strict single-app goals with at least one field. It excludes transition-only, cross-app, recovery and text-entry modes. Use a trusted local harness on Linux or macOS.

1. Create fresh isolated state per trial. Keep the session identifier and the expected results outside the planner.
2. Read each JSON line from stdout. When the controller emits `{"persistence_request":"<random challenge>"}`, independently read the stored values for the same trial. For the Android example, force-stop and reopen the fixture, then read its newly emitted storage receipt. For a browser test, close the tab and open another within the same isolated context.
3. Send one UTF-8 JSON line on stdin and flush. For example, `{"challenge":"<same challenge>","fields":{"Fuel":"Electric","Sort":"Price"}}`. Only send values actually read, never an echo of the goal. Do not use the pre-restart UI or a model prediction as the oracle. Close the pipe on errors.
4. A response must arrive within the remaining task deadline and 120 seconds, with at most 64 KiB including the newline. Duplicate JSON keys, colliding normalized labels, stale challenges, missing fields and incorrect values fail. Extra, unrelated fields are allowed. The challenge binds a response to a request. The harness must bind its storage source to the current session and protect its input channel.

For direct Python integration, pass a trusted `read_persisted(deadline)` callback to `run_goal` with `authorize=True` and `require_final_values=True`. It returns a dictionary of field names and string values. The callback must enforce the monotonic deadline for its own I/O. The controller checks the deadline again when the callback returns. No expected values are passed to the reader.

## Supported language and screen layouts

The compiler accepts a bounded set of spoken patterns, including “Please pick Solar White under Tile color and Wide under Page size, then finish at Preview.” and “麻烦把字体调到大号，页面间距调为宽松，最后停在详情。” Use literal UI names and state the terminal screen. Some English forms depend on capitalization to distinguish values from multiword names. Requests with alternatives, contradictory assignments, unsupported side effects or unconsumed clauses stop before any gesture. The compiler can reject legitimate labels that resemble commands.

When the goal omits field names, only an explicit vocabulary profile can supply them. For the paired filter fixture, `--goal-profile vehicle-filters` accepts “Show me electric cars sorted by price and leave the results open.” and “帮我找一下纯电车，按价格排序，停在结果页。” The English vocabulary uses Fuel, Sort and Results. The Chinese vocabulary uses 能源、排序、结果. Fuel options are electric, hybrid and petrol, with limited synonyms. Sort keys are price, mileage and year. No sort direction, further actions or cross-language translations are inferred.

For known results and settings destinations, a single visible matching entry control can open the first page. The agent can also resolve vertically stacked setting groups if headings and requested values have a unique, consistent layout on both captures. Ties, crossed values or missing anchors stop input. This does not provide arbitrary navigation. The planner only sees visible labels and the goal. The controller validates a model proposal against the entire independently compiled goal when `--require-model-plan` is selected. Text extraction normalizes full-width punctuation and removes an explicit final navigation clause from the model input. The controller retains that clause for completion.

For short Chinese labels on light backgrounds, install Tesseract's Simplified Chinese language data and the OpenCV dependency in `requirements-icon.txt`. Select `--lang chi_sim+eng` or `--lang chi_sim`. Additional bounded row recognition uses pixels only, maps coordinates back to the original screen and retains confidence and duplicate guards. English-only OCR does not invoke it.

## Reproduce the acceptance tests

The frozen 22 instructions include 16 positives and six expected refusals. The 12 separate catalog scenarios cover layout changes, bilingual filters, forced model planning, duplicate controls, ambiguous input, wrong visible data and silently dropped writes. Report these groups separately. The inputs are regression cases, so use additional unseen tasks when estimating generalization.

For browser acceptance, install FFmpeg, Tesseract with English and Simplified Chinese data, Noto Sans CJK and Liberation Sans. Use Python 3.12, the pinned local planner from `tools/start_local_planner.sh` on loopback for UI08, and an isolated Chromium installation. Set `CHROME_BIN` to an existing cloud test binary to skip the browser download. All browser requests are intercepted in memory. No live business site is accessed.

```sh
python3 -m pip install -r requirements-icon.txt playwright==1.66.1
python3 -m playwright install chromium
python3 tools/vehicle_web_acceptance.py
python3 tools/vehicle_web_acceptance.py --case UI09 --case UI10
```

On the Android emulator configured by `tools/bootstrap_ci_android.sh`, build and install a fresh, disposable primary fixture with the normal test tooling. The following runner starts each case with its own storage ID. It checks the click count, exact choices, write receipt, reopened values and controller exit status. Expected refusals count as passed safety checks, never as completed positive tasks.

```sh
bash tests/android/build.sh "$RUNNER_TEMP/pocket-fixture"
adb -s emulator-5554 install --no-streaming "$RUNNER_TEMP/pocket-fixture/fixture.apk"
python3 tools/vehicle_acceptance.py --serial emulator-5554
```

The Android local v2 shard 0 acceptance run also executes these five cases separately from timing scores. The new examples use native PNG captures. This suite does not cover iOS, screenrecord performance or real devices.
