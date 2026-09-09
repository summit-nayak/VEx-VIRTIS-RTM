# Project State

Last updated: 2026-09-09

Current git commit: (see `git log -1 --oneline`)

Current branch: main

Last autonomous run: none — project scaffold only, autonomy not yet enabled

## Current scientific phase

Phase: 0 — Infrastructure (runtime migration in progress: native Windows → WSL2 Ubuntu, see DECISIONS.md D002)

Objective: Establish reproducible repository scaffold, environment and autonomy guardrails before any scientific implementation begins.

Trusted solver level: none

Highest validation level passed: none (VALIDATION_MATRIX.md all NOT_STARTED)

## Last completed milestone

Task ID: none (infrastructure preflight, not a TASK_QUEUE item)

Milestone: SUPERVISED INFRASTRUCTURE PREFLIGHT completed on native Windows. Result: hook execution FAIL (jq missing), hook path-matching logic FAIL (Windows backslash paths not matched by `case` patterns), pause-switch PASS, destructive-command regex PASS, no invented scientific content found. Full report delivered to operator; operator decided to migrate the execution runtime to WSL2 Ubuntu (DECISIONS.md D002) rather than patch native Windows in place.

Validation: not applicable (infrastructure, not scientific)

Key numerical result: none

Associated run ID: none

## Current task

Task ID: none — WSL2 migration is a supervised infrastructure step, not yet a numbered TASK_QUEUE item. T000 has explicitly NOT started.

Objective (immediate): Operator manually installs Claude Code inside the existing WSL2 Ubuntu 24.04.3 distribution and completes interactive browser login; this session then runs a WSL SUPERVISED INFRASTRUCTURE MIGRATION preflight (repository copy to `~/venus-rt`, hook discovery, native `permissions.deny` design, tool availability) before T000 begins.

Status: BLOCKED on operator manual action (see B004)

Expected validation: WSL migration report (hook discovery PASS/FAIL, pause-switch PASS/FAIL, raw-data protection PASS/FAIL, `claude -p` non-interactive PASS/FAIL under normal OAuth login).

Files/modules involved: none yet (no repository files change until the WSL preflight; this Windows checkout is being kept as scaffold/backup, not the execution environment)

## Blockers

Blocker ID: B004
Type: ENVIRONMENT_ERROR
Evidence: Native-Windows preflight (2026-09-08) found `jq` and `flock` missing, hook path-matching broken for Windows-style paths, the `claude` CLI launcher broken/not on PATH (`claude doctor`: "missing or broken"), and no working native Python. Read-only inspection (2026-09-09) confirmed WSL2 Ubuntu 24.04.3 LTS is already installed on this machine (user `summit_nayak`) with a real `python3 3.12.3`, `flock`, and other GNU tools present; only `jq`, `pytest`, `node`, and the Claude Code CLI itself are missing there. Claude Code is not yet installed inside WSL and no WSL-side Claude Pro login has been established.
Human action required: Inside the existing Ubuntu WSL distro, run `curl -fsSL https://claude.ai/install.sh | bash`, then `claude` and complete browser login interactively (this session cannot perform browser OAuth login on the operator's behalf), then verify `claude -p "Reply only with: WSL CLAUDE OK"` works. Once done, hand the WSL MIGRATION prompt (already drafted by the operator) to a Claude Code session running inside WSL.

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

1. (Operator, manual) Install Claude Code inside WSL2 Ubuntu and complete interactive browser login; verify `claude -p` works non-interactively under normal OAuth (no `setup-token` unless that demonstrably fails).
2. (This session, inside WSL) Run the WSL SUPERVISED INFRASTRUCTURE MIGRATION: copy the repository to `~/venus-rt` preserving git history, run the WSL preflight, design (but do not yet apply) native `permissions.deny` rules, then report and STOP before T000.
3. T000 — Freeze project environment (confirm Python version + minimal dependency set, then pin in pyproject.toml/requirements.lock) — runs inside WSL2 once the migration preflight passes.
4. Populate literature/ with the verified Korkin et al. reference(s) and register them in REFERENCES.md.
5. Decide where raw VIRTIS/Magellan/Venus-GRAM products will be sourced from, then populate data/raw/ (supervised) and DATASET_REGISTRY.md.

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
