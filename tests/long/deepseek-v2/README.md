# Private-model, real-simulator evaluation

The input dataset `holdout-v2.json` was frozen before this run. The four
previously unexecuted cases 3–6 (14, 18, 21, 26 steps) each received exactly
one private DeepSeek Flash text-only planning request on 2026-12-22.
The planner saw only the public synthetic natural-language goal, not the
fixture's page order, target coordinates, expected answer JSON or native tree.
No response was manually corrected or retried. The validated output is stored
here as unordered, goal-hash-bound setting criteria (not a sequence of taps).
Only the synthetic criteria and aggregate usage are saved. No API key,
request headers or raw model response is included.

The precompiled workflow tests these criteria on actual Android and iOS
simulators using the live stream, OCR, native lossless screenshot agreement,
and independent nonce-bound terminal/touch count receipt. It does **not**
call the model provider or use a credential. If an observed screen is
ambiguous or a criterion cannot be resolved, the agent stops. No online model
fallback is available in that workflow. This tests a genuine hybrid
plan-and-execute pipeline for bounded configuration tasks, not arbitrary
cross-app tasks or live multimodal model reasoning.
