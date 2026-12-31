#!/usr/bin/env bash
# Build an isolated variant of the original synthetic APK, never modify the source fixture.
set -euo pipefail
here="$(cd "$(dirname "$0")" && pwd)"
fixture="$here/../../../tests/android"
tmp="$(mktemp -d)"
trap 'rm -rf "$tmp"' EXIT
cp "$fixture"/*.java "$fixture/build.sh" "$here/PlanningActivity.java" "$tmp/"
sed '/<\/application>/i\    <activity android:name=".PlanningActivity" android:exported="true" android:screenOrientation="portrait" />' \
  "$fixture/AndroidManifest.xml" > "$tmp/AndroidManifest.xml"
bash "$tmp/build.sh" "${1:?Pass a new output directory}"
