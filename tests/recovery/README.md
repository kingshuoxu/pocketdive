# Verified-boundary foreground recovery

With `--allow-foreground-recovery --authorize-sandbox`, an explicit
single-app assignment goal can recover once from a foreground switch to
the other prestarted, allowlisted simulator fixture. The agent resumes only
from an independently verified gesture boundary. It retains the native
fixture nonce, exact touch counter, zero-wrong receipt, complete lossless
screen, and both independent recognized label multisets. Recovery closes
the old capture, verifies that the original app is still backgrounded,
activates it once, then requires a fresh capture and the same receipt,
pixels and independently recognized labels before making another decision.
A bounded read-only settling window handles transient frames after activation,
but the reference remains unchanged. Persistent mismatches stop; only counts
and changed-row geometry are reported for diagnostics.

Unknown activation or gesture delivery, changed screen or receipt, unknown
foreground, fresh task already modified, and a second interruption fail
closed. No app contents, previous gesture, or activation are replayed.
The recovery is intentionally opt-in and fixture-only; general application
or interrupted input recovery is not established.

The frozen acceptance corpus injects an actual operating-system foreground
switch at a verified gesture boundary via the CLI controller's synchronous
event callback (not via a fake device or predetermined click route).
It covers both directions, a second interruption, and returning to the
device home screen. Exact stored values in both separate apps are checked
by terminating and reopening, with native touch and wrong-touch counts,
and the harness checks the complete sequence of dispatched proposals.
