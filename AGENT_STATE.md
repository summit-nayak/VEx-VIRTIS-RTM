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

Task ID: T000 (in progress; environment build under way, package not yet installed)

Milestone: Fixed a guardrail false-positive blocking T000's own local editable install (2026-09-09, DECISIONS.md D006). `guardrails.sh`'s destructive-command regex correctly blocks `pip install`/`pip3 install` anywhere in a Bash command, but that also caught the one explicitly authorised, safe form: `$HOME/miniforge3/envs/venus-rt/bin/python -m pip install --no-deps -e .`. Added a single, fully-anchored (`^...$`) carve-out regex that matches *only* that exact command shape (the `venus-rt` env's own python; `-m pip install --no-deps`; editable target literally `.`) and *only* when not autonomous — every other pip/conda/mamba/apt/sudo/ssh/git-destructive/`rm -rf` case, and the same command under `VENUS_RT_AUTONOMOUS=1`, is unaffected. 15-scenario test suite (required 6-case matrix + 9 adversarial cases: `&&`-chained bypass attempt, injected extra flag, wrong environment, wheel-file target, missing `--no-deps`, semicolon-prefixed sneak attempt, etc.) all passed; full prior D003 (30-scenario) and D004 (9-scenario) regression suites re-run and unchanged. The editable install itself was **not** performed this task, per instruction — deferred to the next step.

T000 progress so far (this and preceding tasks, not yet complete): T000 environment proposal (Miniforge3 + mamba, Python 3.11, numpy/scipy/pytest, PyARTS deferred to V5) approved in principle by the operator. Miniforge3 26.7.2-0 installed at `$HOME/miniforge3` (checksum-verified against the official conda-forge release — one download attempt was silently truncated by a race in this session's own background-download monitoring and correctly failed checksum verification before being discarded and re-downloaded cleanly; not a real supply-chain issue). `conda 26.7.2` / `mamba 2.9.0` confirmed. `venus-rt` conda environment created (`python=3.11.16`, `numpy=2.4.6`, `scipy=1.17.1`, `pytest=9.1.1`, clean solve, no conflicts). `pytest tests/ -q` run and failed with `ModuleNotFoundError: No module named 'venus_rt'` (expected — `src/venus_rt` was never installed into any environment); `pyproject.toml` inspected and found sufficient for an editable install without modification (setuptools>=68/wheel build-system, `where=["src"]` matches the real layout, empty `dependencies`). The attempted `pip install --no-deps -e .` was then blocked by the guardrail described above — now fixed, but not yet re-attempted.

Prior milestone: Adopted the operator-configured D: drive storage symlinks and committed the storage-layout migration (DECISIONS.md D005) — see git history / DECISIONS.md for full detail. Before that: D004 (D: raw-data protection ahead of the symlink), D002/D003 (WSL2 migration preflight, native `permissions.deny` + `guardrails.sh` hardening). `--max-turns` still unsupported in the installed CLI; `automation/autonomous_run.sh` still needs correction (B005, unresolved, unrelated to T000).

Validation: not applicable (infrastructure, not scientific)

Key numerical result: none

Associated run ID: none

## Current task

Task ID: T000 — Freeze project environment. Status: IN PROGRESS (environment built and verified; local package not yet installed; `pyproject.toml`/`requirements.lock` not yet frozen).

Objective (immediate): perform the now-unblocked editable install (`$HOME/miniforge3/envs/venus-rt/bin/python -m pip install --no-deps -e .`), verify `import venus_rt` and `pytest tests/ -q` pass, then freeze `pyproject.toml`/`requirements.lock` to close out T000's definition of done (CLAUDE.md §42): environment info reproducibly recorded, no unexplained dependency errors.

Status: unblocked, awaiting the next authorized step (this session was explicitly told not to perform the install yet).

Expected validation: `import venus_rt` succeeds; `pytest tests/ -q` collects and runs (the placeholder test) without the `ModuleNotFoundError`; dependency versions recorded in `requirements.lock`.

Files/modules involved so far this task: `.claude/hooks/guardrails.sh` (D006 carve-out), `DECISIONS.md` (D006). No `src/`, `pyproject.toml`, `requirements.lock`, or T010 work touched. `.claude/settings.json` (native `permissions.deny`) was reasoned about but not modified or empirically live-tested for this specific command — worth confirming at actual install time.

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
