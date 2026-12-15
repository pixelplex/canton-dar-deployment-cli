#!/usr/bin/env bash
# Starts a local Canton sandbox for the demo and keeps it in the foreground.
# Stop it with Ctrl+C; the next start is a fresh, empty sandbox.
#
#   ./example/demo/sandbox.sh
#
# The JSON Ledger API listens on JSON_PORT (default 7575); the other Canton ports
# are BASE_PORT .. BASE_PORT+4 (default 6865..6869). Change them if they are taken:
#
#   JSON_PORT=27575 BASE_PORT=26865 ./example/demo/sandbox.sh
set -euo pipefail

JSON_PORT="${JSON_PORT:-7575}"
BASE_PORT="${BASE_PORT:-6865}"

command -v dpm >/dev/null || { echo "dpm not found on PATH (the Daml package manager is needed to run a sandbox)" >&2; exit 1; }
command -v java >/dev/null || { echo "java not found on PATH (dpm runs Canton on a Java runtime)" >&2; exit 1; }

# Canton writes its log into the working directory: keep it out of the repository
WORK="$(mktemp -d "${TMPDIR:-/tmp}/darctl-sandbox.XXXXXX")"
cd "$WORK"

echo "SDK $(dpm version --active | tr -d ' *'), JSON Ledger API on http://localhost:$JSON_PORT"
echo "Canton log: $WORK/log/canton.log"
echo "starting; use the sandbox from another terminal once it reports that it is ready. Ctrl+C stops it"
echo

exec dpm sandbox \
  --json-api-port "$JSON_PORT" \
  --ledger-api-port "$BASE_PORT" \
  --admin-api-port $((BASE_PORT + 1)) \
  --sequencer-public-port $((BASE_PORT + 2)) \
  --sequencer-admin-port $((BASE_PORT + 3)) \
  --mediator-admin-port $((BASE_PORT + 4))
