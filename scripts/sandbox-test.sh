#!/usr/bin/env bash
# Starts a fresh Canton sandbox, runs the end-to-end tests against it, stops it.
# Uses the active dpm SDK (`dpm version --active`); the tests were written against 3.8.0.
set -euo pipefail

JSON_PORT="${JSON_PORT:-27575}"
BASE_PORT="${BASE_PORT:-26865}"
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
PYTEST="${PYTEST:-$ROOT/.venv/bin/pytest}"
WORK="$(mktemp -d)"

cleanup() {
  # dpm starts Canton as a child JVM: stop the whole process group, not just dpm
  if [[ -n "${SANDBOX_PID:-}" ]]; then
    kill -TERM -- "-$SANDBOX_PID" 2>/dev/null || true
    for _ in $(seq 1 30); do kill -0 -- "-$SANDBOX_PID" 2>/dev/null || break; sleep 1; done
    kill -KILL -- "-$SANDBOX_PID" 2>/dev/null || true
  fi
  rm -rf "$WORK"
}
trap cleanup EXIT

echo "starting Canton sandbox (SDK $(dpm version --active | tr -d ' *')), JSON API on port $JSON_PORT"
(cd "$WORK" && exec setsid dpm sandbox --no-tty \
  --json-api-port "$JSON_PORT" --ledger-api-port "$BASE_PORT" --admin-api-port $((BASE_PORT + 1)) \
  --sequencer-public-port $((BASE_PORT + 2)) --sequencer-admin-port $((BASE_PORT + 3)) \
  --mediator-admin-port $((BASE_PORT + 4)) --canton-port-file "$WORK/ports.json" > "$WORK/sandbox.log" 2>&1) &
SANDBOX_PID=$!

for _ in $(seq 1 180); do
  [[ -s "$WORK/ports.json" ]] && break
  kill -0 "$SANDBOX_PID" 2>/dev/null || { cat "$WORK/sandbox.log"; exit 1; }
  sleep 1
done
[[ -s "$WORK/ports.json" ]] || { echo "sandbox did not start"; tail -50 "$WORK/sandbox.log"; exit 1; }
curl -sf "http://localhost:$JSON_PORT/v2/version" | head -c 200; echo

DARCTL_SANDBOX_URL="http://localhost:$JSON_PORT" "$PYTEST" -m sandbox -v "$@"
