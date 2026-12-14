#!/usr/bin/env bash
# Rebuilds the fixture DARs. Package IDs change only when the sources or the SDK change.
set -euo pipefail
cd "$(dirname "$0")"
for p in example-lib example-app; do
  (cd "daml/$p" && rm -rf .daml && dpm build -o "../../dars/$p-1.0.0.dar")
done
