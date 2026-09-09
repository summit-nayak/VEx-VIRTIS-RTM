# Project State

Last updated: 2026-09-09

Current git commit: (see `git log -1 --oneline`)

Current branch: master

Last autonomous run: none — project scaffold only, autonomy not yet enabled

## Current scientific phase

Phase: 1 — Numerical foundation (Phase 0 infrastructure complete, D002/D003/D007; T010 physical-invariant test framework complete, see D008 — T020, first analytic RT case, not yet started)

Objective: Establish reproducible repository scaffold, environment and autonomy guardrails before any scientific implementation begins.

Trusted solver level: none

Highest validation level passed: none — no validation level has PASSED (no RT calculation exists yet; nothing here is a solver). V0.1/V0.2 are IMPLEMENTED (invariant-checking framework built and tested against synthetic data, not yet exercised against any RT output); V0.3/V0.4 are PARTIAL (generic convergence machinery only). See VALIDATION_MATRIX.md.

## Last completed milestone

Task ID: T010 — Implement physical invariant test skeleton

Milestone: T010 implemented and documented (2026-09-09, DECISIONS.md D008). Built generic, solver-agnostic invariant/convergence utilities in `src/venus_rt/validation/` (`invariants.py`: non-negative/finite/deterministic checks; `convergence.py`: relative-difference, Richardson-order, convergent-sequence utilities; `optical_depth.py`: the elementary Beer-Lambert `exp(-tau)` kernel) — plain functions on NumPy arrays/callables, deliberately no formal solver protocol/ABC (would have meant inventing not-yet-designed solver architecture). Tested exclusively against synthetic/mathematical data (never RT solver output — none exists) in `tests/invariants/`: non-negative, finiteness, zero-optical-depth-limit, generic-convergence-utility, and deterministic-repeatability tests all pass. Invariants that inherently require a real solver (black-surface limit, conservative-scattering energy conservation, and the solver-refinement application of layer/angular/spectral convergence) were left as explicit, visible `pytest.mark.skip` stubs rather than implemented with invented physics or silently omitted (`test_solver_dependent_invariants_deferred.py`). All tolerances are exact (0.0), machine-precision-derived (`numpy.finfo`), or explicitly marked provisional with their numerical justification stated inline — none literature-derived. One test-parameter bug (a geometric-series convergence test's `rtol` was an order of magnitude too tight for the sequence's actual computed final relative difference) was found and fixed during implementation — a mistake in the test's own chosen value, not a weakening of the underlying utility. Full suite: **24 passed, 5 skipped, 0 failed**. VALIDATION_MATRIX.md V0.1/V0.2 → IMPLEMENTED, V0.3/V0.4 → PARTIAL (not PASS — the framework exists and is validated against synthetic math; no actual RT calculation has been checked against it yet, since none exists). TASK_QUEUE.md T010 → DONE.

Prior milestone: T000 frozen and documented (DECISIONS.md D007) — `conda-linux-64.lock` (renamed from `requirements.lock`, operator's explicit choice), `environment.yml`, `pyproject.toml` numpy/scipy deps, `REPRODUCIBILITY.md` environment section. Before that: D006 (guardrail carve-out for the local editable install) and the install itself; Miniforge3 26.7.2-0 + `venus-rt` conda env built (`python=3.11.16`, `numpy=2.4.6`, `scipy=1.17.1`, `pytest=9.1.1`); D005 (D: drive storage symlinks + `core.symlinks` fix), D004, D002/D003 (WSL2 migration, safety architecture). `--max-turns` still unsupported in the installed CLI; `automation/autonomous_run.sh` still needs correction (B005, unresolved, unrelated to T000/T010).

Validation: V0 framework-level only (see above) — not a scientific/RT validation result

Key numerical result: none (no RT physics implemented)

Associated run ID: none (test-infrastructure task; no `results/runs/` artifact applicable)

## Current task

Task ID: none — awaiting next supervised task. TASK_QUEUE.md's T010 status is now `DONE`. T020 (first analytic scalar RT case) has explicitly NOT started.

Objective (immediate): human operator authorizes the next supervised step — most likely T020 (TASK_QUEUE.md, prerequisite T010 now satisfied), and separately, whether/when to address B005 (`automation/autonomous_run.sh`'s unsupported `--max-turns`, unrelated to T000/T010).

Status: idle, awaiting operator instruction; nothing blocking.

Expected validation: none pending for T010 — full test suite passing (24 passed, 5 honestly skipped, 0 failed) as recorded above.

Files/modules involved this task: `src/venus_rt/validation/{__init__.py,invariants.py,convergence.py,optical_depth.py}` (new), `tests/invariants/{conftest.py,test_non_negative.py,test_finite.py,test_zero_optical_depth_limit.py,test_convergence_utilities.py,test_deterministic_repeatability.py,test_solver_dependent_invariants_deferred.py}` (new), `tests/invariants/README.md`, `TASK_QUEUE.md`, `VALIDATION_MATRIX.md`, `DECISIONS.md` (D008), this file. No RT physics, no scattering/thermal/discrete-ordinates/Venus/spectroscopy/clouds/retrieval code; no dependency or environment changes.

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
