#!/usr/bin/env bash
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"

MESSAGE="${1:-autonomous scientific checkpoint}"

if git diff -- data/raw | grep -q .; then
    echo "ERROR: data/raw has changed."
    exit 20
fi

if [[ -f data/RAW_MANIFEST.sha256 ]]; then
    if ! sha256sum -c data/RAW_MANIFEST.sha256 >/dev/null; then
        echo "ERROR: raw data checksum verification failed."
        exit 21
    fi
fi

git diff --check

git add \
    src \
    tests \
    config \
    experiments \
    results \
    AGENT_STATE.md \
    TASK_QUEUE.md \
    VALIDATION_MATRIX.md \
    DECISIONS.md \
    REFERENCES.md \
    DATASET_REGISTRY.md \
    CLAIMS_LEDGER.md \
    KNOWN_LIMITATIONS.md \
    REPRODUCIBILITY.md

if git diff --cached --quiet; then
    echo "No checkpoint changes."
    exit 0
fi

git commit -m "$MESSAGE"
