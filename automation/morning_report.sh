#!/usr/bin/env bash
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"

export TZ="Asia/Kolkata"

mkdir -p reports/morning

DATE="$(date '+%Y-%m-%d')"
REPORT="reports/morning/${DATE}.md"

{
    echo "# Venus-RT Morning Report — ${DATE}"
    echo
    echo "Generated: $(date --iso-8601=seconds)"
    echo
    echo "## Git"
    echo
    echo '```text'
    git status --short
    echo '```'
    echo
    echo "Latest commit:"
    echo
    echo '```text'
    git log -1 --oneline
    echo '```'
    echo
    echo "## Current project state"
    echo
    cat AGENT_STATE.md
    echo
    echo "## Recent autonomous logs"
    echo
    find logs/autonomous -type f -mtime -1 -printf '%TY-%Tm-%Td %TH:%TM %p\n' 2>/dev/null | sort || true
    echo
    echo "## Raw-data integrity"
    echo
} > "$REPORT"

if [[ -f data/RAW_MANIFEST.sha256 ]]; then
    if sha256sum -c data/RAW_MANIFEST.sha256 >> "$REPORT" 2>&1; then
        echo >> "$REPORT"
        echo "RAW DATA CHECK: PASS" >> "$REPORT"
    else
        echo >> "$REPORT"
        echo "RAW DATA CHECK: FAIL — HUMAN REVIEW REQUIRED" >> "$REPORT"
    fi
else
    echo "No RAW_MANIFEST.sha256 currently registered." >> "$REPORT"
fi

echo "Morning report written to $REPORT"
