# Sourced only on a new runner. Do not claim an existing inference process.
python3 -B - <<'PY'
import socket
with socket.socket() as s:
    s.bind(('127.0.0.1',8080))
PY
bash tools/start_local_planner.sh >"$RUNNER_TEMP/nav-model.log" 2>&1 &
planner=$!
if [[ "$(uname -s)" == Linux ]]; then
  trap 'kill "$planner" "$pid" 2>/dev/null || true' EXIT
fi
for _ in {1..270};do
  kill -0 "$planner" || { tail -c 1200 "$RUNNER_TEMP/nav-model.log"; exit 1; }
  if curl -fs --max-time 3 http://127.0.0.1:8080/health >/dev/null; then break;fi
  sleep 2
done
curl -fsS --max-time 5 http://127.0.0.1:8080/health
grep 'Verified Qwen3-4B-Instruct-2507 Q4_K_M' "$RUNNER_TEMP/nav-model.log"
