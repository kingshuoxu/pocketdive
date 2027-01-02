#!/usr/bin/env bash
set -euo pipefail
[[ "${GITHUB_ACTIONS:-}" == true && "$GITHUB_REF" == refs/heads/codex/readonly-explore-cli ]]
[[ "$ANDROID_AVD_HOME" == "$RUNNER_TEMP/pocket-avd" ]]
"$ANDROID_SDK_ROOT/emulator/emulator" -avd pocket-test -accel on -no-window -no-snapshot -no-audio \
  -no-boot-anim -gpu swiftshader -port 5554 > "$RUNNER_TEMP/cli-emulator.log" 2>&1 &
pid=$!
planner=''
cleanup() { kill "$pid" ${planner:+"$planner"} 2>/dev/null || true; }
trap cleanup EXIT
timeout 120 adb -s emulator-5554 wait-for-device
for _ in {1..100}; do
  if [[ "$(adb -s emulator-5554 shell getprop sys.boot_completed | tr -d '\r')" == 1 ]]; then break; fi
  sleep 2
done
kill -0 "$pid"
[[ "$(adb -s emulator-5554 shell getprop sys.boot_completed | tr -d '\r')" == 1 ]]
adb -s emulator-5554 shell wm dismiss-keyguard
# The reviewed Settings observer uses MenuWitness when UIAutomator cannot
# reach idle (including animated pages). Install the existing witness unchanged.
dir="$RUNNER_TEMP/menu-witness"
mkdir "$dir"
cp tests/android/build.sh evals/explore/witness/* "$dir/"
bash "$dir/build.sh" "$dir/app"
adb -s emulator-5554 install --no-streaming "$dir/app/fixture.apk"
# Only source the existing model launcher, never the frozen test runner.
source evals/explore/planner.sh
trap cleanup EXIT
python3 -B -u -m tools.explore_cli_acceptance android
