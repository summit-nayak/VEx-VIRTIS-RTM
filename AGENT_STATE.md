# Project State

Last updated: 2026-09-09

Current git commit: (see `git log -1 --oneline`)

Current branch: master

Last autonomous run: none — project scaffold only, autonomy not yet enabled

## Current scientific phase

Phase: 1 — Numerical foundation (Phase 0 infrastructure complete, D002/D003/D007; T010 invariant framework complete, D008; T020 first analytic RT case complete, D009 — T030, Korkin GSIT, not yet started and BLOCKED on B003, unverified Korkin reference)

Objective: Establish reproducible repository scaffold, environment and autonomy guardrails before any scientific implementation begins.

Trusted solver level: `absorbing_slab_intensity` (pure absorption, single upward beam, no scattering/emission/surface/multilayer) — validated against an independent analytic reference (V1 PASS). Nothing beyond this narrow scope is trusted.

Highest validation level passed: **V1 (Analytic scalar RT) — PASS**, first genuine RT validation in the project (T020, DECISIONS.md D009, run `T020_absorbing_slab_analytic_20260909T143153Z`). V0.1 (zero-optical-depth limit) and V0.2 (non-negative radiance) also promoted IMPLEMENTED→PASS, now exercised against this real calculation's output. V0.3/V0.4 remain PARTIAL (generic convergence machinery only — `absorbing_slab_intensity` is an exact closed form with no discretisation, so there is nothing to converge; no fake convergence study was invented). See VALIDATION_MATRIX.md.

## Last completed milestone

Task ID: T020 — Reproduce first analytic scalar RT case

Milestone: T020 implemented and documented (2026-09-09, DECISIONS.md D009). Derived the governing equation *before* implementation: for a purely absorbing, non-scattering, non-emitting slab with tau anchored at the boundary where the specified incident intensity enters (increasing in the direction of propagation — explicitly *not* the general TOA-anchored convention a future multilayer solver will need), `mu * dI/dtau = -I` for mu>0, S=0, solving to the target `I(tau,mu) = I0*exp(-tau/mu)`. Implemented `absorbing_slab_intensity` (`src/venus_rt/rt/absorbing_slab.py`), reusing the T010 `beer_lambert_transmittance` kernel internally; explicitly rejects (never silently clips) mu<=0, negative tau, and non-finite inputs. Validated against an **independent** reference — Python stdlib `math.exp` written directly in the test/script, a separate code path from the numpy-based implementation — across a pre-registered 10-case matrix (tau=0/thin/~1/thick, multiple positive mu, scalar+array+broadcasting): `tests/analytic/test_absorbing_slab.py`, 26 tests, all passing, max relative error **0.0** against a pre-registered rtol=1e-12 (VALIDATION_MATRIX.md pre-registered before the comparison was run, per `tests/analytic/README.md`'s rule). Also tested physical limits (tau→0 gives I→I0 exactly; increasing tau never increases I; decreasing mu at fixed tau increases attenuation; tau→∞ underflows to exact 0.0, finite and non-negative) and reused T010 utilities (`assert_non_negative`, `assert_finite`, `assert_deterministic`). No numerical discretisation exists in this implementation, so no convergence study was added (would have been fake). Saved a full CLAUDE.md §23 provenance run: `experiments/configs/t020_absorbing_slab.yaml` (frozen case matrix) + `experiments/scripts/run_t020_absorbing_slab_validation.py` → `results/runs/T020_absorbing_slab_analytic_20260909T143153Z/` (manifest.json, config.yaml, metrics.json, stdout.log; config.yaml is JSON text — valid YAML 1.2 — since no YAML library is installed and none was authorised for this task). Full repo test suite: **50 passed, 5 skipped, 0 failed**. VALIDATION_MATRIX.md V1→PASS, V0.1/V0.2→PASS (from IMPLEMENTED), V0.3/V0.4 unchanged (PARTIAL). TASK_QUEUE.md T020→DONE.

Prior milestone: T010 implemented and documented (DECISIONS.md D008) — generic, solver-agnostic invariant/convergence utilities in `src/venus_rt/validation/`, tested against synthetic/mathematical data only (24 passed, 5 skipped at the time). Before that: T000 frozen (D007) — `conda-linux-64.lock`, `environment.yml`, `pyproject.toml` numpy/scipy deps; D006 (guardrail carve-out) and the editable install; Miniforge3 26.7.2-0 + `venus-rt` conda env built; D005 (D: drive storage symlinks + `core.symlinks` fix), D004, D002/D003 (WSL2 migration, safety architecture). `--max-turns` still unsupported in the installed CLI; `automation/autonomous_run.sh` still needs correction (B005, unresolved, unrelated to T000/T010/T020).

Validation: V1 PASS (first RT-scientific validation result in the project) — see VALIDATION_MATRIX.md and DECISIONS.md D009 for full evidence

Key numerical result: `absorbing_slab_intensity` matches the independent analytic Beer-Lambert reference exactly (max relative error 0.0) across the 10-case validation matrix

Associated run ID: `T020_absorbing_slab_analytic_20260909T143153Z` (`results/runs/T020_absorbing_slab_analytic_20260909T143153Z/`)

## Current task

Task ID: none — awaiting next supervised task. TASK_QUEUE.md's T020 status is now `DONE`. T030 (Korkin GSIT benchmark) has explicitly NOT started, and remains BLOCKED on B003 (no verified Korkin et al. publication/benchmark definition located yet) regardless of who authorizes the next step.

Objective (immediate): human operator decides the next supervised step. T030 cannot proceed (autonomy class itself: "AUTO only after required Korkin benchmark inputs are locally verified") until B003 is resolved — locating and verifying the Korkin et al. GSIT/multilayer publication(s). Separately, B005 (`automation/autonomous_run.sh`'s unsupported `--max-turns`) remains unresolved and unrelated to T000/T010/T020.

Status: idle, awaiting operator instruction; T030 specifically blocked on B003 (not an infrastructure/safety-architecture issue).

Expected validation: none pending for T020 — full test suite passing (50 passed, 5 honestly skipped, 0 failed) as recorded above.

Files/modules involved this task: `src/venus_rt/rt/{__init__.py,absorbing_slab.py}`, `tests/analytic/{README.md,test_absorbing_slab.py}` (new), `experiments/configs/t020_absorbing_slab.yaml` (new), `experiments/scripts/run_t020_absorbing_slab_validation.py` (new), `experiments/{scripts,configs}/README.md`, `TASK_QUEUE.md`, `VALIDATION_MATRIX.md`, `DECISIONS.md` (D009), this file. `results/runs/T020_absorbing_slab_analytic_20260909T143153Z/` written to the D: drive (not tracked by git, per D005). No scattering, thermal emission, surface source, Korkin GSIT, multilayer coupling, Venus profiles, spectroscopy, clouds, retrieval, or dependency/environment changes.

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
