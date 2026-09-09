#!/usr/bin/env bash
set -uo pipefail
# Note: deliberately NOT `set -e`. Every exit path below is explicit so that
# an unexpected error still produces a well-formed hookSpecificOutput deny
# decision instead of the script aborting silently with no output at all.

INPUT="$(cat)"
ROOT="${CLAUDE_PROJECT_DIR:-$(pwd)}"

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
# FAIL SAFE ON MALFORMED / UNPARSEABLE INPUT
# -----------------------------------------------------
# If stdin is not valid JSON, or a field cannot be extracted, deny rather
# than let `jq` errors propagate into ambiguous non-zero-exit behaviour.

if ! printf '%s' "$INPUT" | jq empty >/dev/null 2>&1; then
  deny "guardrails.sh received malformed/unparseable tool input; failing safe (deny)."
fi

TOOL="$(printf '%s' "$INPUT" | jq -r '.tool_name // ""' 2>/dev/null)" \
  || deny "guardrails.sh could not read tool_name; failing safe (deny)."
FILE="$(printf '%s' "$INPUT" | jq -r '.tool_input.file_path // ""' 2>/dev/null)" \
  || deny "guardrails.sh could not read tool_input.file_path; failing safe (deny)."
COMMAND="$(printf '%s' "$INPUT" | jq -r '.tool_input.command // ""' 2>/dev/null)" \
  || deny "guardrails.sh could not read tool_input.command; failing safe (deny)."

# -----------------------------------------------------
# UNIVERSAL RAW-DATA PROTECTION — Edit/Write tools
# -----------------------------------------------------
# Linux absolute paths use forward slashes throughout, so ROOT-prefixed and
# repo-relative matching both work reliably here (unlike the native-Windows
# preflight, where backslash paths defeated this same case-pattern match).
#
# Two raw-data roots are immutable under this project:
#   - the in-repo store:        $ROOT/data/raw/
#   - the external D: drive store: /mnt/d/venus-rt/raw-data/
# The D: store is external to the repo (no symlink exists yet), but is
# protected here pre-emptively so the guardrail is already in place before
# any symlink into it is created.

if [[ "$TOOL" == "Edit" || "$TOOL" == "Write" ]]; then
  case "$FILE" in
    "$ROOT/data/raw/"*|data/raw/*|/mnt/d/venus-rt/raw-data/*)
      deny "This path is immutable raw data (project data/raw, or the D: drive raw-data store at /mnt/d/venus-rt/raw-data). Create derived products in data/processed instead."
      ;;
  esac
fi

# -----------------------------------------------------
# UNIVERSAL RAW-DATA PROTECTION — Bash commands
# -----------------------------------------------------
# The Edit/Write check above cannot see a raw-data mutation performed via
# Bash (rm/mv/cp/dd/tee/sed -i/shell redirection). Deny any Bash command
# that names either protected raw-data root together with a
# write/move/delete-shaped operation.

RAW_DATA_PATTERN='data/raw|/mnt/d/venus-rt/raw-data'

if [[ "$TOOL" == "Bash" ]] && printf '%s' "$COMMAND" | grep -Eq "$RAW_DATA_PATTERN"; then
  if printf '%s' "$COMMAND" | grep -Eqi \
    "(^|[;&|[:space:]])(rm|mv|dd|shred|truncate)[[:space:]]|>>?[[:space:]]*[^[:space:]]*(${RAW_DATA_PATTERN})|tee[[:space:]]+[^;&|]*(${RAW_DATA_PATTERN})|sed[[:space:]]+-i|cp[[:space:]]+[^;&|]*-[a-zA-Z]*f"
  then
    deny "This command targets immutable raw data (project data/raw, or the D: drive raw-data store at /mnt/d/venus-rt/raw-data). Writes/moves/deletes there are blocked; create derived products in data/processed instead."
  fi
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

  # ---------------------------------------------------
  # NARROW SUPERVISED CARVE-OUT: local editable install
  # ---------------------------------------------------
  # The destructive-command check below includes a broad `pip3? install`
  # match, which also (correctly, by default) catches the one explicitly
  # authorised, safe form of "pip install": an editable, --no-deps install
  # of this repository itself, using the project's own venus-rt
  # environment Python, run supervised (not autonomous). This is the ONLY
  # exception to the policy below.
  #
  # The match is a single regex fully anchored to the start and end of the
  # command (^...$) — nothing may be prepended, appended, chained (&&, ;,
  # |) or substituted. It requires, in this exact order: the venus-rt
  # environment's own python executable; `-m pip install --no-deps`; and
  # an editable target that is literally `.` (this repository's root) —
  # not a relative/absolute path elsewhere, not a URL, not a VCS ref, not
  # a wheel file. It does not apply at all when VENUS_RT_AUTONOMOUS=1, so
  # autonomous sessions remain fully subject to the destructive-command
  # check exactly as before.

  SAFE_LOCAL_EDITABLE_INSTALL_RE='^[[:space:]]*[^[:space:]]*/miniforge3/envs/venus-rt/bin/python(3(\.11)?)?[[:space:]]+-m[[:space:]]+pip[[:space:]]+install[[:space:]]+--no-deps[[:space:]]+(-e|--editable)[[:space:]]+\.[[:space:]]*$'

  SAFE_LOCAL_EDITABLE_INSTALL=0
  if [[ "${VENUS_RT_AUTONOMOUS:-0}" != "1" && "$COMMAND" =~ $SAFE_LOCAL_EDITABLE_INSTALL_RE ]]; then
    SAFE_LOCAL_EDITABLE_INSTALL=1
  fi

  if [[ "$SAFE_LOCAL_EDITABLE_INSTALL" != "1" ]] && printf '%s' "$COMMAND" | grep -Eqi \
    '(^|[;&|[:space:]])(sudo|su|ssh|scp|rsync)[[:space:]]|git[[:space:]]+reset[[:space:]]+--hard|git[[:space:]]+clean[[:space:]]+-|git[[:space:]]+push|pip3?[[:space:]]+install|conda[[:space:]]+install|mamba[[:space:]]+install|npm[[:space:]]+install|apt(-get)?[[:space:]]+|dnf[[:space:]]+|yum[[:space:]]+|pacman[[:space:]]+|curl[^|;]*\|[[:space:]]*(sh|bash)|wget[^|;]*\|[[:space:]]*(sh|bash)'
  then
    deny "Command blocked by Venus-RT autonomous safety policy."
  fi

  # `rm` recursive+force: checked independently of flag order/grouping so
  # both `rm -rf` and `rm -fr` (and split `-r -f` / `--recursive --force`)
  # are caught — a plain `-r...f` ordering regex misses the `-fr` spelling.
  if printf '%s' "$COMMAND" | grep -Eqi '(^|[;&|[:space:]])rm[[:space:]]'; then
    HAS_RECURSIVE=0
    HAS_FORCE=0
    printf '%s' "$COMMAND" | grep -Eq -- '(^|[;&|[:space:]])rm[[:space:]].*(-[a-zA-Z]*[rR][a-zA-Z]*([[:space:]]|$)|--recursive)' && HAS_RECURSIVE=1
    printf '%s' "$COMMAND" | grep -Eq -- '(^|[;&|[:space:]])rm[[:space:]].*(-[a-zA-Z]*f[a-zA-Z]*([[:space:]]|$)|--force)' && HAS_FORCE=1
    if [[ "$HAS_RECURSIVE" == "1" && "$HAS_FORCE" == "1" ]]; then
      deny "Command blocked by Venus-RT autonomous safety policy."
    fi
  fi
fi

exit 0
