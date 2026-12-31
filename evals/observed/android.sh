#!/usr/bin/env bash
# Acquire reference frames only, from an empty temporary CI emulator.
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
mkdir frames
snapshot() {
  sleep 3
  phone shell dumpsys window windows | grep -F 'mCurrentFocus=' | tee /dev/stderr | grep -F "$2/" || return 1
  phone exec-out screencap -p > "frames/$1-1.png"
  if [[ "$1" != clock ]]; then
    phone shell uiautomator dump "/sdcard/pd-$1.xml" | grep 'dumped to:' || return 1
    phone exec-out cat "/sdcard/pd-$1.xml" > "frames/$1.xml" || return 1
    grep -q '<hierarchy' "frames/$1.xml" || return 1
  fi
  phone exec-out screencap -p > "frames/$1-2.png"
  phone shell dumpsys window windows | grep -F 'mCurrentFocus=' | tee /dev/stderr | grep -F "$2/" || return 1
}
phone shell pm path com.android.settings
phone shell am get-current-user
apk="$RUNNER_TEMP/clock.apk"
curl -fsSL --retry 2 --max-time 120 https://github.com/FossifyOrg/Clock/releases/download/1.6.0/clock-10-foss-release.apk -o "$apk"
echo "43cf9f0ec45f1f1ff2df47286622e5b8f3acedaeb07b7f7641b5243dbedca079  $apk" | sha256sum -c -
phone install --no-streaming "$apk"
phone shell pm path org.fossify.clock
if [[ "${PD_CLOCK_LIVE:-}" == 1 ]]; then
  source evals/observed/clock.sh
  exit 0
fi
failed=0
for spec in 'clock org.fossify.clock/.activities.SplashActivity' \
            'SETTINGS com.android.settings/.Settings' \
            'DISPLAY_SETTINGS com.android.settings/.Settings$DisplaySettingsActivity' \
            'SOUND_SETTINGS com.android.settings/.Settings$SoundSettingsActivity' \
            'ACCESSIBILITY_SETTINGS com.android.settings/.Settings$AccessibilitySettingsActivity'; do
  read -r page component <<< "$spec"
  phone shell am start -W -n "${component//$/\\$}" || { failed=1; continue; }
  snapshot "$page" "${component%%/*}" || { failed=1; phone shell dumpsys window windows | grep 'Focus' || true; }
done
exit "$failed"
