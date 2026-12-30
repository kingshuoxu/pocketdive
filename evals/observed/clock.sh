#!/usr/bin/env bash
# Sourced only after installing the verified Clock release on our new emulator.
set -euo pipefail
dir="$RUNNER_TEMP/tab-witness"
mkdir "$dir"
cp tests/android/build.sh evals/observed/witness/* "$dir/"
bash "$dir/build.sh" "$dir/app"
phone install --no-streaming "$dir/app/fixture.apk"
phone shell am start -W -n org.fossify.clock/.activities.SplashActivity
sleep 4
mkdir live-setup
phone shell am instrument -w com.example.pocketdive/.TabWitness | tee live-setup/initial.txt
phone exec-out screencap -p > live-setup/initial.png
grep -F 'INSTRUMENTATION_RESULT: containers=1' live-setup/initial.txt
python3 - <<'PY'
import socket
with socket.socket() as s:
    s.bind(("127.0.0.1",8080))
PY
export PD_FIELD4_TEST=1 OPENBLAS_NUM_THREADS=1 OMP_THREAD_LIMIT=1
bash tools/start_local_planner.sh >"$RUNNER_TEMP/observed-model.log" 2>&1 &
planner=$!
trap 'kill "$planner" "$pid" 2>/dev/null || true' EXIT
for _ in {1..240}; do
  kill -0 "$planner" || { tail -c 1300 "$RUNNER_TEMP/observed-model.log"; exit 1; }
  if curl -fsS --max-time 3 http://127.0.0.1:8080/health >/dev/null 2>&1; then break; fi
  sleep 2
done
curl -fsS --max-time 3 http://127.0.0.1:8080/health >/dev/null
python3 -B -u -m evals.observed.live
