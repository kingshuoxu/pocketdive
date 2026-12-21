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

## Independent follow-up (v2)

V1 was opened after the first candidate ran. Before engineering a distinct
redundant duplicate detector, freeze a new corpus v2 of 40 singles (28 taps and
12 abstentions) and five scripted flows. It uses the same 36/40, 26/28 and
zero-wrong-touch gates. V1 can be retained as regression evidence but is no
longer the headline test for the next candidate.

V1 first candidate: 37/40 overall versus 30/40 for its baseline, with 26/28
eligible taps verified. It did **not** pass the gate because one duplicated
label produced a wrong touch. The follow-up checks for a second instance of the
lossless glyph shape even when OCR recognizes only one instance. It can veto
but never supplies coordinates for a click. It is not a guarantee for buttons
with different rendering or for third-party apps.

[V1 benchmark](https://github.com/kingshuoxu/pocketdive/actions/runs/50795374341)

## Independent recovery test (v3)

V2: the duplicate-veto candidate scored 37/40, 25/28 eligible and zero wrong
taps. Its comparison engine scored 39/40 and 27/28 with zero wrong taps on v2.
The candidate still missed the predefined eligible-tap bar. V3 is frozen
before adding a generic multi-scale/script-aware fallback, with the same 40
single-step and five-route quotas and unchanged pass rule. V2 is historical
evidence, not a tuning or acceptance set for the next change.

[V2 benchmark](https://github.com/kingshuoxu/pocketdive/actions/runs/50796965639)

V3 result: the zoom candidate scored 37/40 and 25/28 eligible with zero
wrong taps. The complete-label + duplicate-veto comparison engine scored 38/40
and 26/28 eligible with zero wrong taps on the same corpus. Both finished all
five scripted routes. The zoom candidate was slower (2.65 s median versus
1.74 s), so it is not the default. The retained engine met the gate on v3 but
not on v2; do not claim it consistently reaches the gate.

[V3 benchmark](https://github.com/kingshuoxu/pocketdive/actions/runs/50798405958)
