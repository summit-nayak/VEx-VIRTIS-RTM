#!/usr/bin/env bash
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"

rm -f "$ROOT/PAUSE_AUTOMATION"

printf 'Autonomous work enabled at %s\n' "$(date --iso-8601=seconds)"
