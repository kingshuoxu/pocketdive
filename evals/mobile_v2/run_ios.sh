#!/usr/bin/env bash
# Disposable macOS cloud runner. Run from repository root, with Node 22 and Python 3.12.
set -euo pipefail
if [[ $# -lt 1 || $# -gt 2 || ( $# == 2 && "${2:-}" != --full ) ]]; then
  echo 'Usage: bash evals/mobile_v2/run_ios.sh NEW_OUTPUT.jsonl [--full]' >&2
  exit 64
fi
out=$1
mode=${2:-}
[[ ! -e "$out" && ! -L "$out" && $(uname -s) == Darwin ]]
export DEVELOPER_DIR="${DEVELOPER_DIR:-/Applications/Xcode_26.3.app/Contents/Developer}"
RUNNER_TEMP=$(mktemp -d "${RUNNER_TEMP:-${TMPDIR:-/tmp}}/pd-ios.XXXXXXXX")
export RUNNER_TEMP
export APPIUM_HOME="$RUNNER_TEMP/appium-home" VECLIB_MAXIMUM_THREADS=1 OMP_THREAD_LIMIT=1 OPENBLAS_NUM_THREADS=1 OPENCV_FOR_THREADS_NUM=1
export NO_PROXY=localhost,127.0.0.1 no_proxy=localhost,127.0.0.1
xcodebuild -version
for tool in ffmpeg tesseract; do
  command -v "$tool" >/dev/null || { echo "Missing prebuilt $tool" >&2; exit 1; }
done
ffmpeg -version
tesseract --version
python3 -m venv "$RUNNER_TEMP/python"
export PATH="$RUNNER_TEMP/python/bin:$PATH"
python3 -m pip install --only-binary=:all: -r requirements-icon.txt
python3 -m pip install --only-binary=:all: onnxruntime==1.23.2
python3 -m pip install --only-binary=:all: --no-deps rapidocr==3.10.1
python3 -c 'from ocr_rows import _engine; raise SystemExit(_engine() is None)'
export TESSDATA_PREFIX="$RUNNER_TEMP/tessdata"
mkdir -p "$TESSDATA_PREFIX"
for lang in eng chi_sim; do
  curl -fsSL --max-time 150 --retry 2 "https://raw.githubusercontent.com/tesseract-ocr/tessdata_fast/main/$lang.traineddata" -o "$TESSDATA_PREFIX/$lang.traineddata"
done
(
  cd "$TESSDATA_PREFIX"
  echo 'a5fcb6f0db1e1d6d8522f39db4e848f05984669172e584e8d76b6b3141e1f730  chi_sim.traineddata' | shasum -a 256 -c -
  echo '7d4322bd2a7749724879683fc3912cb542f19906c83bcc1a52132556427170b2  eng.traineddata' | shasum -a 256 -c -
)
# Tesseract needs its tsv config in the private tessdata directory.
mkdir "$TESSDATA_PREFIX/configs"
printf 'tessedit_create_tsv 1\n' > "$TESSDATA_PREFIX/configs/tsv"
tesseract --list-langs
npm install --prefix "$RUNNER_TEMP/test-appium" appium@3.2.0
appium="$RUNNER_TEMP/test-appium/node_modules/.bin/appium"
"$appium" driver install xcuitest@10.43.1
fixture="$RUNNER_TEMP/PocketDiveFixture.app"
mkdir "$fixture"
cp tests/ios/Info.plist "$fixture/"
/usr/libexec/PlistBuddy -c "Add :PDPlanningFixture string v2" "$fixture/Info.plist"
xcrun --sdk iphonesimulator swiftc -parse-as-library \
  -target "$(uname -m)-apple-ios17.0-simulator" \
  -sdk "$(xcrun --sdk iphonesimulator --show-sdk-path)" \
  evals/mobile_v2/ios/MenuFixture.swift -o "$fixture/PocketDiveFixture"
codesign --force --sign - "$fixture"

# Fail closed if a long-running service could impersonate this trial's planner
# or device connection. Do not interfere with unrelated processes.
python3 - <<'PY'
import socket
for port in (4723, 8080, 8100, 9100):
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", port))
PY

# Never reuse or delete an existing simulator. Use the type of an installed iPhone.
spec=$(xcrun simctl list devices available -j | python3 -c '
import json, sys
data = json.load(sys.stdin)["devices"]
# Prefer a compact iPhone on the oldest supported installed runtime to
# bound full-frame decode work on memory-constrained Intel runners.
candidates = []
for key, devices in data.items():
    if "iOS-" not in key:
        continue
    version = tuple(map(int, key.split("iOS-")[-1].split("-")))
    if version[0] < 17:
        continue
    for d in devices:
        kind = d.get("deviceTypeIdentifier", "")
        if d.get("isAvailable") and d["name"].startswith("iPhone") and kind:
            rank = next((i for i, name in enumerate(("iPhone SE", "iPhone 16e", "iPhone 16", "iPhone 15"))
                         if d["name"] == name or d["name"].startswith(name + " (")), 4)
            candidates.append((version, rank, kind, key))
if candidates:
    _, _, kind, key = min(candidates)
    print(kind, key)
    sys.exit()
sys.exit("No installed iPhone simulator runtime")
')
read -r device_type runtime <<< "$spec"
echo "Selected $device_type on $runtime"
udid=$(xcrun simctl create "PocketDive-$(uuidgen)" "$device_type" "$runtime")
[[ "$udid" =~ ^[[:xdigit:]-]{36}$ ]]
planner=''
server=''
cleanup() {
  status=$?
  if [[ -n "$planner" ]]; then kill "$planner" 2>/dev/null || true; fi
  if [[ -n "$server" ]]; then kill "$server" 2>/dev/null || true; fi
  xcrun simctl shutdown "$udid" >/dev/null 2>&1 || true
  xcrun simctl delete "$udid" || true
  exit "$status"
}
trap cleanup EXIT
xcrun simctl boot "$udid"
xcrun simctl bootstatus "$udid" -b
xcrun simctl status_bar "$udid" override --time "9:41"
# Cold boot and provisioning can compete with the model for RAM.
# Check readiness before starting either service. Never replay an input.
python3 -u -c "
from pathlib import Path
import sys
from evals.mobile_v2.ios_runner import simulator_check
simulator_check(sys.argv[1], Path(sys.argv[2]))
" "$udid" "$fixture"
echo "Cold boot identity verified"
PD_SIMULATOR_CPU=ios bash tools/start_local_planner.sh >"$RUNNER_TEMP/local-model.log" 2>&1 &
planner=$!
"$appium" --address 127.0.0.1 --port 4723 >"$RUNNER_TEMP/ios-appium.log" 2>&1 &
server=$!
for _ in {1..270}; do
  kill -0 "$server"
  kill -0 "$planner" || { tail -c 1300 "$RUNNER_TEMP/local-model.log"; exit 1; }
  if curl -fs --max-time 3 http://127.0.0.1:4723/status >/dev/null &&
     curl -fs --max-time 3 http://127.0.0.1:8080/health >/dev/null; then break; fi
  sleep 2
done
curl -fsS --max-time 5 http://127.0.0.1:4723/status >/dev/null
curl -fsS --max-time 5 http://127.0.0.1:8080/health >/dev/null
set -- --simulator "$udid" --fixture "$fixture" --out "$out"
if [[ "$mode" == --full ]]; then set -- "$@" --full; fi
if [[ "${PD_FIELD4_TEST:-}" == 1 ]]; then
  python3 -u -m evals.field4.mobile ios "$@"
else
  python3 -u -m evals.mobile_v2.ios_runner "$@"
fi
