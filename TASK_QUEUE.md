# Task Queue

WIP LIMIT: 1

Valid statuses:

BACKLOG
READY
ACTIVE
PARTIAL
BLOCKED
HUMAN_REVIEW
DONE

Valid autonomy classes:

AUTO
SUPERVISED
HUMAN_ONLY

Valid cost classes:

SMALL
MEDIUM
LARGE

---

## Task template

### TXXX — Short title

Status: READY

Priority: P0 / P1 / P2 / P3

Autonomy: AUTO / SUPERVISED / HUMAN_ONLY

Cost: SMALL / MEDIUM / LARGE

Scientific phase:

Objective:

Prerequisites:

*

Allowed modules/files:

*

Required scientific evidence:

*

Implementation requirements:

*

Acceptance tests:

*

Independent validation:

*

Artifacts expected:

*

Human-review triggers:

*

Definition of done:

*

---

# Initial queue

### T000 — Freeze project environment

Status: DONE

Priority: P0

Autonomy: AUTO

Cost: SMALL

Scientific phase: Infrastructure

Objective:

Establish a reproducible Python project environment and verify the existing repository state without changing scientific dependencies unnecessarily.

Prerequisites:

* repository exists;
* current Python environment is accessible.

Acceptance tests:

* package imports;
* baseline tests execute;
* dependency versions recorded.

Independent validation:

Not applicable.

Definition of done:

Environment information is reproducibly recorded and no unexplained dependency errors remain.

---

### T010 — Implement physical invariant test skeleton

Status: DONE

Priority: P0

Autonomy: AUTO

Cost: SMALL

Scientific phase: Numerical foundation

Objective:

Create the invariant-test framework required before RT solver development.

Required tests eventually include:

* non-negative radiance;
* zero-optical-depth limit;
* layer convergence;
* angular convergence;
* conservation tests where relevant.

Prerequisite:

T000.

Definition of done (DECISIONS.md D008, VALIDATION_MATRIX.md V0.1–V0.4):

Generic, solver-agnostic invariant/convergence utilities implemented and tested against purely synthetic/mathematical data (no RT physics invented): non-negative-radiance and finiteness checks, deterministic-repeatability check, the elementary Beer-Lambert zero-optical-depth kernel, and generic convergence-order/sequence utilities. Invariants that inherently require a real solver (black-surface limit, conservative-scattering energy conservation, and layer/angular/spectral convergence *as applied to* a solver's refinement) are left as explicit, visible `skip` stubs rather than implemented or omitted. Full test suite passes (24 passed, 5 honestly skipped, 0 failed). Framework is designed so a future solver plugs in by producing plain arrays/callables — no rewrite of this module or its tests required.

---

### T020 — Reproduce first analytic scalar RT case

Status: DONE

Priority: P0

Autonomy: AUTO

Cost: MEDIUM

Scientific phase: Numerical foundation

Prerequisite:

T010.

Objective:

Implement and reproduce a simple independently calculable radiative-transfer limiting case.

Independent validation:

Analytic solution.

Definition of done (DECISIONS.md D009, VALIDATION_MATRIX.md V1/V0.1/V0.2):

Exact formal solution for a purely absorbing, non-scattering, non-emitting plane-parallel slab (`src/venus_rt/rt/absorbing_slab.py`) implemented from a governing-equation derivation documented before coding, validated against an independently hand-derived analytic reference (stdlib `math.exp`, a separate code path from the numpy-based implementation) across a pre-registered 10-case matrix (tau=0/thin/~1/thick, multiple positive mu, scalar and array inputs) — all passing, max relative error 0.0 against a pre-registered rtol=1e-12. Invalid inputs (mu<=0, negative tau, non-finite values) explicitly rejected, never silently clipped. No scattering, thermal emission, surface source, Korkin GSIT, multilayer coupling, Venus profiles, spectroscopy, clouds or retrieval implemented. Reproducible run artifact saved (`results/runs/T020_absorbing_slab_analytic_20260909T143153Z/`). Full test suite passing.

---

### T030A — Korkin single-layer benchmark specification freeze

Status: DONE

Priority: P0

Autonomy: SUPERVISED

Cost: SMALL

Scientific phase: GSIT validation (pre-implementation)

Objective:

Establish an immutable, independently-derived (from the verified paper, not the repository's code structure) benchmark specification for T030, before any solver implementation begins.

Prerequisites:

B003 resolved (verified Korkin publication and archived benchmark reference data — see prior literature/benchmark ingestion task, DECISIONS.md D010).

Allowed modules/files:

`experiments/configs/t030_korkin_single_layer_benchmark.yaml`, `tests/korkin/BENCHMARK_SPEC.md`, `tests/korkin/README.md`, REFERENCES.md, references.bib, THIRD_PARTY_NOTICES.md, DECISIONS.md, VALIDATION_MATRIX.md, AGENT_STATE.md. No `src/` code.

Required scientific evidence:

Governing equations and both benchmark cases' parameters independently derived from the archived NTRS manuscript text (not the GitHub repository's code layout); publication-vs-repository-state question investigated without executing third-party code.

Definition of done (DECISIONS.md D011):

Machine-readable (`t030_korkin_single_layer_benchmark.yaml`) and human-readable (`BENCHMARK_SPEC.md`) benchmark specifications frozen, containing only verified parameters and provenance identifiers; unresolved parameters explicitly marked `BENCHMARK PARAMETER UNRESOLVED` rather than inferred; AUTHOR-REPORTED BENCHMARK TOLERANCE pre-registered and kept explicitly distinct from an (as-yet-undefined) OUR NUMERICAL SELF-CONSISTENCY TOLERANCE; publication-vs-repository-state question resolved to the extent evidence permits (PARTIALLY RESOLVED — see D011) without silently choosing one state; implementation-independence policy recorded in DECISIONS.md; archived benchmark file checksum re-verified unchanged; VALIDATION_MATRIX.md V2 status not advanced beyond `NOT_STARTED` (no solver exists). A new, unrelated finding (the paper's own "License: MIT" statement, differing from the live repository's no-license state) was flagged HUMAN REVIEW REQUIRED rather than acted on.

Human-review triggers:

MIT-license discrepancy between the paper's Program Summary and the live GitHub repository (THIRD_PARTY_NOTICES.md, DECISIONS.md D011) — flagged, not resolved, by this task.

---

### T030 — Reproduce original Korkin GSIT benchmark

Status: BACKLOG (unblocked — benchmark specification frozen, T030A/D011; not yet implemented)

Priority: P0

Autonomy: AUTO only after required Korkin benchmark inputs are locally verified.

Cost: MEDIUM

Scientific phase: GSIT validation

Prerequisites:

T020. T030A (specification freeze, DONE).

Required evidence:

Verified Korkin publication and benchmark definition — satisfied, see `tests/korkin/BENCHMARK_SPEC.md` and `experiments/configs/t030_korkin_single_layer_benchmark.yaml` (DECISIONS.md D011).

Definition of done:

Calculated quantities satisfy a pre-defined, literature-supported numerical tolerance without modifying the benchmark definition. Implementation must be independent of the unlicensed upstream source code (reference-only; DECISIONS.md D011) — no copying, line-by-line translation, or structural mirroring of `korkins/gsit`.

---

### T040 — Korkin multilayer benchmark

Status: BACKLOG

Priority: P0

Autonomy: AUTO after T030.

Cost: MEDIUM

Scientific phase: Multilayer validation

Objective:

Reproduce a documented multilayer benchmark before introducing Venus-specific physics.

---

### T100 — Thermal absorption-only solver

Status: BACKLOG

Priority: P1

Autonomy: AUTO after Korkin baseline validation.

Cost: MEDIUM

Scientific phase: Thermal RT

Independent validation:

Analytic formal solution.

---

### T110 — Thermal surface boundary

Status: BACKLOG

Priority: P1

Autonomy: AUTO after T100.

Cost: MEDIUM

Scientific phase: Thermal RT

Independent validation:

Vacuum, black-surface and isothermal limiting cases.

---

### T200 — Venus nominal atmosphere interface

Status: BACKLOG

Priority: P1

Autonomy: SUPERVISED until authoritative atmospheric sources have been selected.

Cost: MEDIUM

Scientific phase: Venus physics

---

Do not automatically activate later Venus tasks until preceding validation gates pass.
