#!/usr/bin/env bash
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"

touch "$ROOT/PAUSE_AUTOMATION"

printf 'Autonomous work paused at %s\n' "$(date --iso-8601=seconds)"
printf 'Claude will be prevented from making further autonomous source/data changes at the next protected tool call.\n'
