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

Milestone: Adopted the operator-configured D: drive storage symlinks and committed the storage-layout migration (2026-09-09, DECISIONS.md D005): `data/raw`→`/mnt/d/venus-rt/raw-data`, `data/processed`→`.../processed-data`, `data/benchmark`→`.../benchmarks`, `results/runs`→`.../results/runs`, `results/benchmark`→`.../results/benchmark`, `manuscript/figures`→`.../manuscript/figures`, `literature/files`→`.../literature/files`. All seven verified as real symlinks resolving correctly, all seven D: targets empty. **Found and fixed a real risk**: repo-local `core.symlinks` was `false` (inherited from the original Windows-scaffold `.git/config` carried over in D002's history-preserving copy) — this would have made every future checkout silently replace these symlinks with inert plain-text files instead of real symlinks. Fixed to `true`; verified after the fix that all seven staged as git symlink mode `120000` with correct target-string blob content (`git cat-file -p`), not dereferenced directory content. Live-tested raw-data immutability *through* the new `data/raw` symlink itself (real `Write` and Bash-redirect attempts both refused, nothing left on either side of the symlink) — not just the underlying D: path as in D004. Documented the storage split in DECISIONS.md, REPRODUCIBILITY.md, data/README.md, README.md, and cleaned up a now-stale `.gitignore` rule. Windows backup (`/mnt/d/CLAUDE_CODE/venus-rt`) re-confirmed unchanged.

Prior milestone: Extended raw-data immutability protection to the (then not-yet-symlinked) external D: drive store ahead of time (DECISIONS.md D004); before that, the WSL2 SUPERVISED INFRASTRUCTURE MIGRATION preflight (DECISIONS.md D002/D003) — git history preserved, native `permissions.deny` + `guardrails.sh` hardened and 30-scenario tested, `claude -p` verified working, `--max-turns` found unsupported (B005, unresolved). A T000 environment proposal (Miniforge3 + mamba, Python 3.11, numpy/scipy/pytest minimum, PyARTS deferred to V5) was presented to the operator and is still awaiting approval — nothing installed, no files changed for it yet.

Validation: not applicable (infrastructure, not scientific)

Key numerical result: none

Associated run ID: none

## Current task

Task ID: none — T000 has explicitly NOT started; all work so far has been supervised infrastructure preflight/hardening.

Objective (immediate): Human operator (a) reviews/approves the pending T000 environment proposal (Miniforge3/mamba, Python 3.11, numpy/scipy/pytest), (b) decides the `--max-turns` correction for `automation/autonomous_run.sh` (B005), (c) authorizes starting T000 now that the storage layout is committed and verified.

Status: awaiting operator review/approval; not blocked on environment/safety-architecture or storage-layout issues.

Expected validation: none pending — WSL migration report (D003) and D: raw-data extension (D004) both delivered previously; storage-migration commit (D005) verified live in this session (symlink correctness, git symlink-mode staging, raw-data immutability through the symlink, Windows backup unchanged, `git status` reviewed before commit).

Files/modules involved: `.claude/settings.json`, `.claude/hooks/guardrails.sh`, `DECISIONS.md` (D003, D004, D005), `REPRODUCIBILITY.md`, `data/README.md`, `README.md`, `.gitignore`, and the seven symlink paths themselves (`data/raw`, `data/processed`, `data/benchmark`, `results/runs`, `results/benchmark`, `manuscript/figures`, `literature/files`) plus the placeholder files/directories they replaced. No `src/`, dependency, reference, or validation-status files touched; symlinks were operator-created, not created by this session.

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
