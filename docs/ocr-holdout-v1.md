# OCR evaluation v1 (frozen before locator changes)

This synthetic corpus is committed before changing the OCR engine. Its results
are used to evaluate, not to select strings, score thresholds, or case exceptions.

Acceptance: at least 36/40 single-step cases pass (correct tap with verified
outcome or justified stop), at least 26/28 of the eligible taps pass their full
verification, and zero wrong taps anywhere in the holdout. Separately report
five scripted routes and step counts. Report old and new scores on each corpus
separately. Latency includes capture and verification.

The fixed 40 examples cover plain labels, visually nearby labels with shared
prefixes/suffixes, explicit quadrants, typography, numbers, Chinese, missing and
duplicate labels, and result markers containing the previous button name. The
evaluation is for this fixture only, not a general estimate for external apps.
