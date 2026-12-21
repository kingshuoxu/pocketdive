# Android OCR benchmark

The standard GitHub-hosted KVM runner tests a disposable Android emulator and
our own synthetic test APK. It opens real H.264 streams and invokes the public
PocketDive CLI. Vision model endpoints and icon templates are not set.

- **30 single-step scenarios:** 18 have an intended button (including nearby labels,
  quadrant restrictions and Simplified Chinese); six have duplicate names and six
  lack the target. The latter twelve should explicitly stop with zero touch events.
- **Five scripted routes:** 4–6 screens each (26 prescribed taps). A fresh screen is
  observed after each reviewed tap. The harness supplies each next label, not a
  natural-language goal. This measures execution, not planning or recovery.
- **Independent check:** the fixture logs physical touch-down and button ID, and
  UIAutomator checks the final on-screen state. Automatic confirmation is used
  only against this isolated fixture. Wrong or repeated touches, correct stops,
  misses, guard stops and unverified cases are reported separately.
- **Latency:** per-step CLI time includes stream startup and OCR. This is not
  real-device latency, or OCR kernel time. Neither success nor failure rates
  should be extrapolated to third-party apps.

To rerun, dispatch **Android OCR benchmark** on a standard Linux runner.
Per-case records and the summary are in the run log. A benchmark records
outcomes rather than enforcing an accuracy threshold; a green job alone does
not imply all scenarios succeeded.

The evaluation workflow now runs the original development set and an independent
[frozen holdout](ocr-holdout-v1.md). On the holdout it compares the previous CLI
and candidate on the same fixture specs in separate standard KVM jobs. Raw
holdout cases must not be edited in response to the result; persist a new
holdout for future iterations if the v1 results are used to guide tuning.
