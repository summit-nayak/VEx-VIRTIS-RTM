# Project State

Last updated: 2026-09-09

Current git commit: (see `git log -1 --oneline`)

Current branch: master

Last autonomous run: none — project scaffold only, autonomy not yet enabled

## Current scientific phase

Phase: 0 — Infrastructure (WSL2 migration preflight complete, see DECISIONS.md D002/D003; environment freeze T000 not yet started)

Objective: Establish reproducible repository scaffold, environment and autonomy guardrails before any scientific implementation begins.

Trusted solver level: none

Highest validation level passed: none (VALIDATION_MATRIX.md all NOT_STARTED)

## Last completed milestone

Task ID: none (infrastructure preflight, not a TASK_QUEUE item)

Milestone: WSL2 SUPERVISED INFRASTRUCTURE MIGRATION preflight completed (2026-09-09) in `/home/summit_nayak/venus-rt`. Confirmed: git history/HEAD preserved and identical to the Windows checkout (`5f47a4f`), Windows checkout at `/mnt/d/CLAUDE_CODE/venus-rt` unmodified; Claude Code 2.1.266 native/linux-x64 authenticated and `claude -p` works non-interactively; all required infra tools present (jq, flock, sha256sum, python3 3.12.3; `find` is `bfs`, verified compatible with `morning_report.sh`'s `-printf`/`-mtime` usage; pytest intentionally not yet installed, deferred to T000). Added native `permissions.deny` + `disableBypassPermissionsMode` to `.claude/settings.json` and hardened `.claude/hooks/guardrails.sh` (order-independent `rm -rf`/`rm -fr` detection, Bash-level `data/raw` mutation check, `mamba install` coverage, fail-safe malformed-JSON handling) after a 30-scenario test suite surfaced and fixed two real gaps in the inherited hook. Live end-to-end tests in this session (real `Write` to `data/raw/`, `sudo`, `pip install`, `git push`, `git reset --hard`, `git clean -fd`) all refused as expected; repo state unaffected. Full report: DECISIONS.md D003. `--max-turns` confirmed unsupported in this installed CLI (absent from `claude --help`); `automation/autonomous_run.sh` still passes it — needs correction (see Blockers, B005) before autonomy is enabled.

Validation: not applicable (infrastructure, not scientific)

Key numerical result: none

Associated run ID: none

## Current task

Task ID: none — T000 has explicitly NOT started; this was a supervised infrastructure preflight only.

Objective (immediate): Human operator reviews the WSL MIGRATION / INFRASTRUCTURE REPORT (this session, 2026-09-09), decides on the `--max-turns` correction for `automation/autonomous_run.sh` (B005), then authorizes starting T000.

Status: awaiting operator review; not blocked on environment/safety-architecture issues.

Expected validation: none pending — WSL migration report delivered (hook discovery/execution PASS, pause-switch PASS, raw-data protection PASS, protected-file protection PASS, destructive-git protection PASS, dependency-install protection PASS, `claude -p` non-interactive PASS).

Files/modules involved: `.claude/settings.json`, `.claude/hooks/guardrails.sh`, `DECISIONS.md` (D003). No `src/`, `tests/`, or scientific files touched.

## Blockers

Blocker ID: B005
Type: DEPENDENCY_ERROR
Evidence: `automation/autonomous_run.sh` invokes `claude -p ... --max-turns "$MAX_TURNS_PER_TASK"`, but `--max-turns` does not appear in `claude --help` for the installed native build (2.1.266, linux-x64) — confirmed by direct inspection, not memory/documentation (this matches D002's independent finding on native Windows that the same flag was absent there too).
Human action required: Decide the intended cost/turn-bounding mechanism before enabling autonomy — recommended alternative is wrapping the invocation in `timeout <N>s claude -p ...` (wall-clock bound) rather than inventing/assuming a turn-count flag; `MAX_TURNS_PER_TASK` in `automation/autonomy.env` is otherwise unused by the actual CLI. This is a runner correction, not a safety-architecture gap — the existing `--disallowedTools`/native `permissions.deny`/hook layers all function correctly independent of this flag.

Blocker ID: B004
Type: ENVIRONMENT_ERROR
Evidence: RESOLVED 2026-09-09 — Claude Code 2.1.266 is installed and authenticated inside WSL2 Ubuntu 24.04.3 (`claude doctor`: no installation issues found; `claude -p "Reply only with: WSL CLAUDE OK"` returns successfully). Kept here for history; no further action needed.
Human action required: none (resolved).

Blocker ID: B001
Type: ENVIRONMENT_ERROR
Evidence: No Python environment has been created or pinned yet; pyproject.toml/requirements.lock are placeholders. Native Windows `python`/`python3` are inert Microsoft Store app-execution-alias stubs — do not use them; WSL2 Ubuntu's `python3 3.12.3` is the intended target once migration completes.
Human action required: Confirm target Python version and initial dependency set (numpy, scipy, pytest, and eventually a PyARTS-compatible Miniforge environment) before T000 can close. T000 will run inside WSL2, not native Windows.

Blocker ID: B002
Type: INPUT_DATA_ERROR
Evidence: data/raw/ is empty; no VIRTIS, Magellan, Venus-GRAM/VIRA, or Korkin benchmark products have been placed in the repository, and data/RAW_MANIFEST.sha256 has no entries.
Human action required: Supply raw data products (supervised) and populate DATASET_REGISTRY.md roles before any BENCHMARK/VALIDATION/HELD_OUT work can begin.

Blocker ID: B003
Type: REFERENCE_AMBIGUITY
Evidence: No Korkin et al. publication(s) have been verified/located in literature/; REFERENCES.md is empty.
Human action required: Identify and verify the specific Korkin et al. paper(s) defining the GSIT and multilayer benchmarks (T030/T040 prerequisite).

## Validation snapshot

Passing:

* none

Failing:

* none

Pending:

* V0.1–V0.4, V1–V10 (see VALIDATION_MATRIX.md) — all NOT_STARTED

## Important current results

* none — scaffold-only state

## Scientific decisions requiring review

* Decision ID: D000 (not yet filed)
* Question: Confirm the recommended repository structure and governance documents as authoritative (this session created them from a fully specified template).
* Evidence: Template supplied directly by the project operator.
* Recommended action: Human operator reviews CLAUDE.md and automation/ scripts once before enabling `automation/autonomous_run.sh`.

## Next recommended tasks

1. (Operator) Review the WSL MIGRATION / INFRASTRUCTURE REPORT (2026-09-09) and this session's DECISIONS.md D003; decide the `--max-turns` correction for `automation/autonomous_run.sh` (B005).
2. T000 — Freeze project environment (confirm Python version + minimal dependency set, then pin in pyproject.toml/requirements.lock) — the safety-architecture preflight is no longer a blocker for this.
3. Populate literature/ with the verified Korkin et al. reference(s) and register them in REFERENCES.md.
4. Decide where raw VIRTIS/Magellan/Venus-GRAM products will be sourced from, then populate data/raw/ (supervised) and DATASET_REGISTRY.md.

## Context for next session

Read:

* CLAUDE.md
* AGENT_STATE.md
* TASK_QUEUE.md
* VALIDATION_MATRIX.md
* DATASET_REGISTRY.md
* DECISIONS.md

Relevant run IDs:

* none yet

Relevant references:

* none yet — REFERENCES.md is empty pending verification
