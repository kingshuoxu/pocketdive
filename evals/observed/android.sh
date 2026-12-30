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
  phone shell dumpsys window windows | grep -F 'mCurrentFocus=' | grep -F "$2/"
  phone exec-out screencap -p > "frames/$1-1.png"
  phone shell uiautomator dump /sdcard/pd-ui.xml
  phone exec-out cat /sdcard/pd-ui.xml > "frames/$1.xml"
  phone exec-out screencap -p > "frames/$1-2.png"
  phone shell dumpsys window windows | grep -F 'mCurrentFocus=' | grep -F "$2/"
}
phone shell pm path com.android.settings
phone shell pm list packages -d | head -30
apk="$RUNNER_TEMP/clock.apk"
curl -fsSL --retry 2 --max-time 120 https://github.com/FossifyOrg/Clock/releases/download/1.6.0/clock-10-foss-release.apk -o "$apk"
echo "43cf9f0ec45f1f1ff2df47286622e5b8f3acedaeb07b7f7641b5243dbedca079  $apk" | sha256sum -c -
phone install --no-streaming "$apk"
phone shell am start -W -a android.intent.action.MAIN -c android.intent.category.LAUNCHER -p org.fossify.clock
snapshot clock org.fossify.clock

phone shell am start -W -n com.android.settings/.Settings
snapshot SETTINGS com.android.settings
for page in DISPLAY_SETTINGS SOUND_SETTINGS ACCESSIBILITY_SETTINGS; do
  phone shell am start -W -a "android.settings.$page"
  snapshot "$page" com.android.settings
done
