# iOS test-device backend (preview)

PocketDive remains a host CLI. This backend attaches to a local Appium
XCUITest session for an app/device you own or are explicitly authorized to test.
It does not install WebDriverAgent, provision signing, choose a device,
launch an app, or work around iOS permissions or app sandboxing.

- [Appium XCUITest device setup](https://appium.github.io/appium-xcuitest-driver/v12/getting-started/device-setup/)
  covers simulators and signed real-device WDA. Developer Mode and the normal
  Xcode pairing/signing steps apply to physical phones.
- Bind Appium to `127.0.0.1`. Open an XCUITest session for the intended bundle
  and set `screenshotQuality` to `0` with [Appium settings](https://appium.github.io/appium-xcuitest-driver/latest/reference/settings/)
  so screenshot responses are PNG. Do not expose the test server to the network.
- This first backend samples Appium screenshots, not a continuous H.264/MJPEG
  recording. It does not require an independently installed PocketDive iOS app.

Read-only OCR proposal:

```sh
python3 pocket_dive.py --ios-session "$SESSION" --ios-appium http://127.0.0.1:4723 \
  --package com.example.pocketdive.iosfixture --target-text ENABLE
```

To exercise a single click in the disposable fixture, add
`--apply --expect-text DONE`. The program confirms the active bundle, rejects
ambiguous or changing screens, checks that full-screen portrait points match
screenshot proportions, and waits for an explicit confirmation in a terminal.
Only explicit OCR targets can drive actions in this mode. A delayed or
uncertain input is never retried automatically. The proof is limited to the
simulator or hardware actually tested; it does not imply App Store or
general-purpose iOS automation support.
