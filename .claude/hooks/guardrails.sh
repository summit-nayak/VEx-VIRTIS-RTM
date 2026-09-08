#!/usr/bin/env bash
set -euo pipefail

INPUT="$(cat)"
ROOT="${CLAUDE_PROJECT_DIR:-$(pwd)}"

TOOL="$(printf '%s' "$INPUT" | jq -r '.tool_name // ""')"
FILE="$(printf '%s' "$INPUT" | jq -r '.tool_input.file_path // ""')"
COMMAND="$(printf '%s' "$INPUT" | jq -r '.tool_input.command // ""')"

deny() {
  local reason="$1"

  jq -n --arg reason "$reason" '{
    hookSpecificOutput: {
      hookEventName: "PreToolUse",
      permissionDecision: "deny",
      permissionDecisionReason: $reason
    }
  }'

  exit 0
}

# -----------------------------------------------------
# UNIVERSAL RAW-DATA PROTECTION
# -----------------------------------------------------

if [[ "$TOOL" == "Edit" || "$TOOL" == "Write" ]]; then
  case "$FILE" in
    "$ROOT/data/raw/"*|data/raw/*)
      deny "data/raw is immutable. Create derived products in data/processed instead."
      ;;
  esac
fi

# -----------------------------------------------------
# AUTONOMOUS PAUSE
# -----------------------------------------------------

if [[ "${VENUS_RT_AUTONOMOUS:-0}" == "1" && -f "$ROOT/PAUSE_AUTOMATION" ]]; then

  if [[ "$TOOL" == "Bash" ]]; then
    deny "PAUSE_AUTOMATION is active. Stop autonomous work and preserve project state."
  fi

  if [[ "$TOOL" == "Edit" || "$TOOL" == "Write" ]]; then

    # State/report updates remain possible during graceful shutdown.
    case "$FILE" in
      "$ROOT/AGENT_STATE.md"|AGENT_STATE.md|"$ROOT/reports/morning/"*|reports/morning/*)
        exit 0
        ;;
      *)
        deny "PAUSE_AUTOMATION is active. Source/data modifications are paused. Update AGENT_STATE.md and stop."
        ;;
    esac
  fi
fi

# -----------------------------------------------------
# PROTECT THE AUTONOMOUS CONTROL SYSTEM FROM ITSELF
# -----------------------------------------------------

if [[ "${VENUS_RT_AUTONOMOUS:-0}" == "1" && ( "$TOOL" == "Edit" || "$TOOL" == "Write" ) ]]; then
  case "$FILE" in
    "$ROOT/CLAUDE.md"|CLAUDE.md|\
    "$ROOT/.claude/"*|.claude/*|\
    "$ROOT/automation/"*|automation/*)
      deny "Autonomous sessions may not modify their own instructions, hooks or automation controls."
      ;;
  esac
fi

# -----------------------------------------------------
# BLOCK DESTRUCTIVE / REMOTE / ENVIRONMENT-CHANGING BASH
# -----------------------------------------------------

if [[ "$TOOL" == "Bash" ]]; then

  if printf '%s' "$COMMAND" | grep -Eqi \
    '(^|[;&|[:space:]])(sudo|su|ssh|scp)[[:space:]]|rm[[:space:]]+-[^[:space:]]*r[^[:space:]]*f|git[[:space:]]+reset[[:space:]]+--hard|git[[:space:]]+clean[[:space:]]+-|git[[:space:]]+push|pip[[:space:]]+install|conda[[:space:]]+install|apt(-get)?[[:space:]]+|dnf[[:space:]]+|yum[[:space:]]+|pacman[[:space:]]+|curl[^|;]*\|[[:space:]]*(sh|bash)|wget[^|;]*\|[[:space:]]*(sh|bash)'
  then
    deny "Command blocked by Venus-RT autonomous safety policy."
  fi
fi

exit 0
