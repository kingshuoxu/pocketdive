#!/usr/bin/env bash
set -euo pipefail
[[ "$GITHUB_ACTIONS" == true && "$(uname -s)" == Darwin && "$GITHUB_REF" == refs/heads/codex/field4-ci-20261230 ]]
export NO_PROXY=localhost,127.0.0.1 no_proxy=localhost,127.0.0.1
export APPIUM_HOME="$RUNNER_TEMP/appium-home" OPENCV_FOR_THREADS_NUM=1 VECLIB_MAXIMUM_THREADS=1
python3 -m pip install --only-binary=:all: -r requirements-icon.txt
export TESSDATA_PREFIX="$RUNNER_TEMP/navdata"
mkdir -p "$TESSDATA_PREFIX/configs"
curl -fsSL --retry 2 --max-time 150 https://raw.githubusercontent.com/tesseract-ocr/tessdata_fast/main/eng.traineddata -o "$TESSDATA_PREFIX/eng.traineddata"
echo "7d4322bd2a7749724879683fc3912cb542f19906c83bcc1a52132556427170b2  $TESSDATA_PREFIX/eng.traineddata" | shasum -a 256 -c -
printf 'tessedit_create_tsv 1\n' > "$TESSDATA_PREFIX/configs/tsv"
npm install --prefix "$RUNNER_TEMP/test-appium" appium@3.2.0
appium="$RUNNER_TEMP/test-appium/node_modules/.bin/appium"
"$appium" driver install xcuitest@10.43.1
python3 - <<'PY'
import socket
for port in (4723,8100,9100):
    with socket.socket() as sock:sock.bind(('127.0.0.1',port))
PY
udid=$(xcrun simctl create "PDExplore-$(uuidgen)" com.apple.CoreSimulator.SimDeviceType.iPhone-SE-3rd-generation com.apple.CoreSimulator.SimRuntime.iOS-18-5)
[[ "$udid" =~ ^[[:xdigit:]-]{36}$ ]]
planner=''
server=''
cleanup() {
  status=$?
  if [[ -n "$planner" ]]; then kill "$planner" 2>/dev/null || true;fi
  if [[ -n "$server" ]]; then kill "$server" 2>/dev/null || true;fi
  xcrun simctl shutdown "$udid" || true
  xcrun simctl delete "$udid" || true
  exit "$status"
}
trap cleanup EXIT
mkdir expedition
xcrun simctl bootstatus "$udid" -b
xcrun simctl status_bar "$udid" override --time "9:41"
"$appium" --address 127.0.0.1 --port 4723 >"$RUNNER_TEMP/ios-appium.log" 2>&1 &
server=$!
source evals/explore/planner.sh
curl -fsS --max-time 8 http://127.0.0.1:4723/status >/dev/null
export PD_NAV_SIM="$udid"
python3 -B -u -m evals.explore.run ios
