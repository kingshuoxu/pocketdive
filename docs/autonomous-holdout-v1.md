# Frozen autonomous holdout v1

This tests bounded autonomous UI configuration tasks, not unrestricted phone use.
Six tasks with 10, 10, 14, 16, 20 and 24 choices; the requested values, page
order and button order are frozen before the runtime change. The page order
differs from the order of preferences in the single sentence supplied to the
agent. No next action, target coordinates, case ID, expected route or access to
fixture JSON is supplied to the planner. Only the user goal and observations
from the screen are supplied.

Independent fixture receipts must report the exact expected number of taps and
zero wrong choices. Success also requires the agent to finish at the requested
screen, rather than exhausting a step budget. Count each task once, including
errors and abstentions; do not rerun failures and selectively report successes.
Report fraction and duration by platform. A 90% gate with six cases means all
six, but even that is not a generalization claim. A larger, separately frozen
suite with app types, alternate states, independently authored tasks, and
unexpected navigation will still be required. Test both actual simulators;
a mocked planner or replay is not simulator acceptance.

All actions are confined to disposable fixture packages. Use no paid API, no
private data, and no case-specific runtime branches.

## First result and fresh holdout

The first local-model Android run (50991805138) failed all six cases: three
dispatches had no independently confirmed fixture touch, two tasks stopped
at planning, and one incorrectly reported an intermediate label as completion.
The independent fixture rejected all six. This is evidence of insufficient
planning and weak terminal validation, not 0/6 OCR recognition.

The next runtime takes a terminal predicate directly from the user and
compiles unordered stated criteria before execution. It does not let the
model decide what counts as completion. A new frozen v2 suite uses different
subjects/values, sentence formulations and shuffled navigation order; v1 is
now a diagnostic/regression set, not independent evidence for the revised
runtime. No previous results are discarded.
