# Two-app simulator acceptance

This is a deliberately narrow local-only cross-app prototype, not arbitrary app
automation. Atlas and Beacon are separate installed fixture packages with
independent private stores. Both apps must already be running; the first must
be foregrounded. The goal specifies a complete assignment contract and terminal
for each app, for example:

```
In Atlas: set Theme to Dark; finish on SUMMARY; then in Beacon: set Sort to Recent; finish on SUMMARY
```

Use the existing `autonomous.py` entry point with the first fixture package,
`--allow-app-switch --authorize-sandbox`, and live video. The controller
compiles *both* goals before touching anything, never invokes a model, uses
fresh OCR and native screenshots for each phase, verifies the app identity and
native action receipt, closes the source before one explicitly requested app
activation, and creates a fresh source for the next app. Unknown app,
ambiguous goal, unverified phase, unexpected foreground, and unknown delivery
stop rather than guessing or repeating an activation.

The independent frozen holdout varies order, settings and labels. It checks
multi-assignment in both apps, reverse order with an already-satisfied phase,
a failed write before a switch, and refusal of an unapproved app before input.
The acceptance harness terminates/reopens each app and checks exact persisted
values, unrelated values, touch counts, zero wrong touches and activation count.
These synthetic simulator cases do not establish accuracy on general apps or
physical devices.
