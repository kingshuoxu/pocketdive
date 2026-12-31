#!/usr/bin/env bash
# Start one isolated CI device.
set -euo pipefail
[[ "${GITHUB_ACTIONS:-}" == true && "$ANDROID_AVD_HOME" == "$RUNNER_TEMP/pocket-avd" ]]
bin="$ANDROID_SDK_ROOT/emulator/emulator"
"$bin" -avd pocket-test -accel on -no-window -no-snapshot -no-audio -no-boot-anim \
   -gpu swiftshader -port 5554 > "$RUNNER_TEMP/emulator.log" 2>&1 &
pid=$!
trap 'kill "$pid" 2>/dev/null || true' EXIT
phone() { adb -s emulator-5554 "$@"; }
timeout 120 adb -s emulator-5554 wait-for-device
for _ in {1..100}; do
  if [[ "$(phone shell getprop sys.boot_completed | tr -d '\r')" == 1 ]]; then break; fi
  sleep 2
done
kill -0 "$pid"
[[ "$(phone shell getprop ro.kernel.qemu | tr -d '\r')" == 1 ]]
phone shell wm dismiss-keyguard
apk="$RUNNER_TEMP/clock.apk"
curl -fsSL --retry 2 --max-time 120 https://github.com/FossifyOrg/Clock/releases/download/1.6.0/clock-10-foss-release.apk -o "$apk"
echo "43cf9f0ec45f1f1ff2df47286622e5b8f3acedaeb07b7f7641b5243dbedca079  $apk" | sha256sum -c -
phone install --no-streaming "$apk"
phone shell pm path org.fossify.clock
dir="$RUNNER_TEMP/menu-witness"
mkdir "$dir"
cp tests/android/build.sh evals/explore/witness/* "$dir/"
bash "$dir/build.sh" "$dir/app"
phone install --no-streaming "$dir/app/fixture.apk"
mkdir expedition
if [[ "$PD_EXPLORE_PROBE" == 1 ]]; then
  python3 -B -u -m evals.explore.calibrate
else
  source evals/explore/planner.sh
  if [[ "$PD_SEARCH_TEST" == 1 ]]; then
    python3 -B -u -m evals.explore.challenge
  else
    python3 -B -u -m evals.explore.run android
  fi
fi
