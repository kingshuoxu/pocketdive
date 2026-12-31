#!/usr/bin/env bash
# Isolated, unprovisioned Settings. No clicks, writes or user accounts.
set -euo pipefail
[[ "${GITHUB_ACTIONS:-}" == true ]]
mkdir frames
id=$(xcrun simctl create "Observation-$(uuidgen)" com.apple.CoreSimulator.SimDeviceType.iPhone-16-Pro-Max com.apple.CoreSimulator.SimRuntime.iOS-18-5)
trap 'xcrun simctl shutdown "$id" || true; xcrun simctl delete "$id"' EXIT
xcrun simctl bootstatus "$id" -b
xcrun simctl launch "$id" com.apple.Preferences
sleep 10
for n in 1 2; do
  xcrun simctl io "$id" screenshot "frames/settings-$n.png"
  sleep 2
done
