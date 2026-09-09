# Project State

Last updated: 2026-09-09

Current git commit: (see `git log -1 --oneline`)

Current branch: master

Last autonomous run: none — project scaffold only, autonomy not yet enabled

## Current scientific phase

Phase: 0 — Infrastructure (WSL2 migration preflight complete, see DECISIONS.md D002/D003; T000 environment freeze complete and documented, see D007 — T010 not yet started)

Objective: Establish reproducible repository scaffold, environment and autonomy guardrails before any scientific implementation begins.

Trusted solver level: none

Highest validation level passed: none (VALIDATION_MATRIX.md all NOT_STARTED)

## Last completed milestone

Task ID: T000 — Freeze project environment

Milestone: T000 frozen and documented (2026-09-09, DECISIONS.md D007). `requirements.lock` renamed to `conda-linux-64.lock` (operator's explicit choice among 4 presented options, after this session flagged the old name/content as misleading for a conda explicit-spec lock and stopped for a decision rather than silently repurposing it) and populated with the real, freshly-captured `conda list -n venus-rt --explicit --md5` output (45 packages, linux-64, byte-diffed against a fresh live capture — no transcription error). Added `environment.yml` (human-readable intentional package list: `python=3.11, numpy, scipy, pytest, pip`, channel `conda-forge`). Updated `pyproject.toml` (`numpy>=2.4.6`, `scipy>=1.17.1` added to `dependencies`; `pytest` unchanged under `dev` extras). Updated `REPRODUCIBILITY.md`'s Environment section (Miniforge location convention, `environment.yml` creation, `conda-linux-64.lock` exact recreation + regeneration command, separate editable-install step, test command, explicit PyARTS-deferred note). The local `venus-rt` package install stays a separate, explicit step everywhere it's documented, not folded into the conda spec/lock.

T000 definition of done (CLAUDE.md §42 / TASK_QUEUE.md acceptance tests) now satisfied: package imports (`venus_rt`, `numpy`, `scipy`, `pytest` all verified), baseline tests execute (`pytest tests/ -q` → 1 passed), dependency versions recorded (`environment.yml` + `conda-linux-64.lock` + `pyproject.toml`). `TASK_QUEUE.md`'s own status field for T000 was not touched by this session (not in this task's file list) — recommend the operator update it to DONE.

Prior milestone: fixed a guardrail false-positive blocking T000's editable install (D006) — narrowly-scoped, fully-anchored carve-out in `guardrails.sh`, supervised-only, 15-scenario tested plus full D003/D004 regression re-run. Then performed the editable install itself (`$HOME/miniforge3/envs/venus-rt/bin/python -m pip install --no-deps -e .`) — the first real attempt was blocked because it was issued as a wrapped/quoted multi-line command that didn't match the intentionally narrow carve-out (not a bug in D006, not the native permission layer — diagnosed via direct hook invocation before retrying); reissued exactly as authorized (bare, unquoted, single line) and it succeeded cleanly, `venus_rt` importable, tests passing, `git status` clean throughout (pip installs into the conda env's site-packages, not into tracked files).

Earlier: Miniforge3 26.7.2-0 installed at `$HOME/miniforge3` (checksum-verified; one truncated download attempt correctly failed verification and was discarded, not a supply-chain issue). `venus-rt` conda env created (`python=3.11.16`, `numpy=2.4.6`, `scipy=1.17.1`, `pytest=9.1.1`, clean solve). D005 (D: drive storage symlinks + `core.symlinks` fix), D004 (D: raw-data protection ahead of the symlink), D002/D003 (WSL2 migration preflight, native `permissions.deny` + `guardrails.sh` hardening). `--max-turns` still unsupported in the installed CLI; `automation/autonomous_run.sh` still needs correction (B005, unresolved, unrelated to T000).

Validation: not applicable (infrastructure, not scientific)

Key numerical result: none

Associated run ID: none

## Current task

Task ID: none — T000 is complete per its definition of done (pending only the operator marking TASK_QUEUE.md's status field, not done by this session). T010 has explicitly NOT started.

Objective (immediate): human operator decides whether to mark T000 DONE in TASK_QUEUE.md and authorize T010 (physical invariant test skeleton), and separately whether/when to address B005 (`automation/autonomous_run.sh`'s unsupported `--max-turns`, unrelated to T000).

Status: T000 substantively complete; nothing blocking.

Expected validation: none pending for T000 — `import venus_rt`/`numpy`/`scipy`/`pytest` all verified, `pytest tests/ -q` passing, `environment.yml`/`conda-linux-64.lock` cross-checked against the live environment (python 3.11.16 matches `python=3.11`; all five `environment.yml` entries present and versioned in the lock).

Files/modules involved this task: `conda-linux-64.lock` (renamed from `requirements.lock`, content replaced), `environment.yml` (new), `pyproject.toml`, `REPRODUCIBILITY.md`, `DECISIONS.md` (D007), this file. No `src/`, tests, or T010 work touched; no packages installed/upgraded (the environment was already built in prior tasks — this task only recorded/pinned it).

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
