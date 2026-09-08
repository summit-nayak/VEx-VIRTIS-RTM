#!/usr/bin/env bash
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"

source automation/autonomy.env

export TZ="Asia/Kolkata"
export VENUS_RT_AUTONOMOUS=1

mkdir -p logs/autonomous
mkdir -p reports/morning

LOCKFILE="$ROOT/.autonomy.lock"

exec 9>"$LOCKFILE"

if ! flock -n 9; then
    echo "Another autonomous Venus-RT worker is already running."
    exit 0
fi

if [[ -f PAUSE_AUTOMATION ]]; then
    echo "PAUSE_AUTOMATION exists. Exiting."
    exit 0
fi

current_hhmm() {
    date '+%H:%M'
}

before_feature_freeze() {
    [[ "$(current_hhmm)" < "$FEATURE_FREEZE" ]]
}

RUN_STAMP="$(date '+%Y%m%d_%H%M%S')"

echo "Autonomous Venus-RT session started: $(date --iso-8601=seconds)"

while before_feature_freeze; do

    if [[ -f PAUSE_AUTOMATION ]]; then
        echo "Pause requested. Exiting supervisor."
        break
    fi

    STAMP="$(date '+%Y%m%d_%H%M%S')"
    OUT="logs/autonomous/claude_${STAMP}.json"
    ERR="logs/autonomous/claude_${STAMP}.stderr.log"

    echo "Starting one-task Claude invocation at $(date --iso-8601=seconds)"

    set +e

    claude -p "$(cat automation/NIGHTLY_AGENT_PROMPT.md)" \
      --model "$CLAUDE_MODEL" \
      --effort "$CLAUDE_EFFORT" \
      --permission-mode acceptEdits \
      --permission-prompts none \
      --tools "Read,Edit,Write,Bash,Glob,Grep" \
      --allowedTools \
        "Bash(python *)" \
        "Bash(python -m pytest *)" \
        "Bash(pytest *)" \
        "Bash(git status)" \
        "Bash(git status *)" \
        "Bash(git diff *)" \
        "Bash(git log *)" \
        "Bash(git show *)" \
        "Bash(git rev-parse *)" \
        "Bash(git ls-files *)" \
        "Bash(sha256sum *)" \
        "Bash(automation/safe_checkpoint.sh *)" \
      --disallowedTools \
        "Bash(git push *)" \
        "Bash(git reset *)" \
        "Bash(git clean *)" \
        "Bash(sudo *)" \
        "Bash(rm -rf *)" \
        "Bash(pip install *)" \
        "Bash(conda install *)" \
        "Bash(curl *)" \
        "Bash(wget *)" \
        "Bash(ssh *)" \
        "Bash(scp *)" \
        "mcp__*" \
      --max-turns "$MAX_TURNS_PER_TASK" \
      --output-format json \
      >"$OUT" 2>"$ERR"

    RC=$?

    set -e

    if [[ "$RC" -ne 0 ]]; then
        echo "Claude invocation ended with code $RC."

        {
            echo
            echo "## Autonomous runner event $(date --iso-8601=seconds)"
            echo
            echo "Claude invocation exited non-zero."
            echo
            echo "Inspect:"
            echo "- $OUT"
            echo "- $ERR"
        } >> AGENT_STATE.md

        # Do not repeatedly retry and waste quota.
        break
    fi

    echo "One-task invocation completed."

    # Brief spacing between fresh invocations.
    sleep 5
done

echo "Autonomous implementation phase ended: $(date --iso-8601=seconds)"
