# Project State

Last updated: 2026-09-10

Current git commit: (see `git log -1 --oneline`)

Current branch: master

Last autonomous run: none — project scaffold only, autonomy not yet enabled

## Current scientific phase

Phase: 1 — Numerical foundation (Phase 0 infrastructure complete, D002/D003/D007; T010 invariant framework complete, D008; T020 first analytic RT case complete, D009; Korkin literature/benchmark ingestion complete, D010, B003 resolved; T030A benchmark specification frozen, D011; T030B decomposition + zero-reference resolution complete, D012; T030C double-Gauss quadrature complete, D013; T030D Legendre/Korkin-Q polynomials complete, D014, **corrected D015** (D014's normalization factor did not match Korkin's actual Eq. 14), **evidence-closed D016** (Korkin Table 2 primary-source values independently confirm the D015 convention; no longer a downstream blocker) — T030E and T030F, next implementation subtasks, both READY (no dependency between them); T030 GSIT implementation in progress, no scattering/source-function/iteration code yet)

Objective: Establish reproducible repository scaffold, environment and autonomy guardrails before any scientific implementation begins.

Trusted solver level: `absorbing_slab_intensity` (pure absorption, single upward beam, no scattering/emission/surface/multilayer) — validated against an independent analytic reference (V1 PASS). Nothing beyond this narrow scope is trusted.

Highest validation level passed: **V1 (Analytic scalar RT) — PASS**, first genuine RT validation in the project (T020, DECISIONS.md D009, run `T020_absorbing_slab_analytic_20260909T143153Z`). V0.1 (zero-optical-depth limit) and V0.2 (non-negative radiance) also promoted IMPLEMENTED→PASS, now exercised against this real calculation's output. V0.3/V0.4 remain PARTIAL (generic convergence machinery only — `absorbing_slab_intensity` is an exact closed form with no discretisation, so there is nothing to converge; no fake convergence study was invented). See VALIDATION_MATRIX.md.

## Last completed milestone

Task ID: T030D EVIDENCE CLOSURE — Korkin Table 2 primary-source confirmation

Milestone: T030D evidence closure complete (2026-09-10, DECISIONS.md D016). Documentation/regression-test-only task — **no implementation code changed**. The human operator supplied a second, independent piece of primary-source evidence: three literal low-order `Q_k^m(x)` expressions transcribed from Korkin et al. (2022) Table 2 (`Q_1^1=sqrt((1-x^2)/2)`, `Q_2^1=3x*sqrt((1-x^2)/6)`, `Q_2^2=3(1-x^2)/sqrt(24)`). Checked against the unmodified D015 implementation: matches to `1.11e-16` (machine-epsilon level) at 8 representative `x` in `[-0.9,0.9]`; independently cross-checked by hand against Eq. 14 applied to the standard closed form `P_1^1(x)=-sqrt(1-x^2)` — exact term-for-term agreement. New explicitly-labelled regression test added, `tests/korkin/test_legendre.py::test_korkin_q_matches_table2_primary_source` (written independently of the pre-existing Eq.-14-derived closed-form test, so the two are not merely duplicate assertions), 9 parametrized cases, all PASS, `atol=1e-12`. T030D module: 616 passed (was 607), 9 self-skipped (unchanged). Full repository pytest suite: **749 passed, 36 skipped, 0 failed**. **D015's residual "future PDF confirmation required" framing is retired as a downstream blocker**: two independent primary-source-derived checks (Eq. 14/15 analytical consistency, D015; Table 2 numeric agreement, D016) now corroborate the convention from two different angles within the same paper. Stated precisely, per this task's own explicit instruction: this project's own tooling has **still not** machine-read or visually rendered the literal typeset PDF (no poppler/PDF-text library available in this environment) — both Eq. 14/15 and the Table 2 values remain **human-operator primary-source transcriptions**, not machine reads, and are documented as such; a literal PDF confirmation remains a nice-to-have for full completeness, not a prerequisite for T030G/T030E/T030F. VALIDATION_MATRIX.md V2 not advanced (still `NOT_STARTED`; unaffected, no implementation change). T030E/T030F/later tasks were not begun (in scope per this task's explicit restriction).

Prior milestone: T030D CORRECTION — Korkin Eq. 14 normalization factor corrected

Milestone: T030D correction complete (2026-09-10, DECISIONS.md D015, supersedes D014). D014's `schmidt_normalization_factor`/`schmidt_seminormalized_assoc_legendre` implemented a *generic* textbook Schmidt semi-normalization (`sqrt[(2-delta_m0)(l-m)!/(l+m)!]`), adopted only because this project's PDF copy of the Korkin paper could not be read for its literal Eq. 12–15. The human operator supplied a primary-source transcription of the paper's actual Eq. 14/15: `Q_l^m(x) = (-1)^m * sqrt[(l-m)!/(l+m)!] * P_l^m(x)` (**no** `(2-delta_m0)` factor), with orthogonality `integral [Q_l^m]^2 dx = 2/(2l+1)` uniformly for *every* m (not `4/(2l+1)` for m>0 as D014 assumed). **This session re-confirmed no PDF-rendering tool is available** (harness PDF-page-render, and a check for pypdf/PyPDF2/fitz/pdfminer/pdfplumber/pdftoppm/pdftotext, all absent) — the correction rests on the operator's primary-source transcription, corroborated by an independent analytic proof that the transcribed Eq. 14 exactly produces the transcribed Eq. 15 (worked out from the standard unnormalized associated-Legendre orthogonality integral), plus full numerical re-validation. D014's two functions were **removed, not renamed/aliased** (explicit correction-task instruction), replaced by `korkin_normalization_factor(l, m) = sqrt[(l-m)!/(l+m)!]` and `korkin_normalized_assoc_legendre(x, lmax, m)` = Eq. 14's `Q_l^m`. SciPy's Condon-Shortley phase (built into `scipy.special.lpmv`, unchanged/still used for the raw `P_l^m`) is handled explicitly: Eq. 14's own `(-1)^m`, applied on top, cancels it — verified against an independent phase-free reference computed via `numpy.polynomial.legendre.legder`/`legval` (never calls `scipy.special.lpmv`), plus explicit odd-m-sign-differs / even-m-sign-matches checks, matching correction-task instruction 7 exactly. `tests/korkin/test_legendre.py` rewritten: Eq. 15 identity now tested across all 315 frozen-Aerosol `(l,m)` pairs plus 6 cross-orthogonality cases at the corrected uniform `2/(2l+1)`; new Eq. 14 closed-form checks (hand-derived from standard `P_l^m` tables — Korkin's own Table 2 numeric values remain inaccessible without PDF rendering, not fabricated, stated honestly per correction-task instruction 6); new construction-consistency and Condon-Shortley-cancellation tests — 607 passed, 9 self-skipped (out-of-range `l`, by design). T030C regression re-run, unaffected (`quadrature.py` untouched): 83 passed, 22 skipped. **Full repository pytest suite: 740 passed, 36 skipped, 0 failed.** New validation artifact `results/runs/T030D_correction_legendre_korkin_eq14_validation_20260910T082329Z/` (max observed error `6.42e-15`); the superseded D014 artifact `results/runs/T030D_legendre_schmidt_validation_20260910T080905Z/` is **retained unmodified on disk**, per correction-task instruction 11, as historical evidence of the error. No Korkin benchmark reference data or tolerances were altered. VALIDATION_MATRIX.md V2 not advanced (still `NOT_STARTED`). D014's `EVIDENCE REQUIRED` flag is **substantially addressed but not fully closed** — a direct character-for-character PDF confirmation remains a recommended future follow-up (see D015 "Reversible?"), not a blocker for T030E/T030F.

Prior milestone: T030D (original) — Legendre and Schmidt semi-normalized associated-Legendre polynomials

Milestone: T030D complete (2026-09-10, DECISIONS.md D014, **later corrected by D015 above**). Implemented `ordinary_legendre(x, lmax)`, `schmidt_normalization_factor(l, m)`, `assoc_legendre_condon_shortley(x, lmax, m)`, `schmidt_seminormalized_assoc_legendre(x, lmax, m)` in `src/venus_rt/rt/korkin_single_layer/legendre.py`. **Convention**: ordinary Legendre via `numpy.polynomial.legendre.legvander` (standard physicists' convention, already-used NumPy dependency); associated Legendre via `scipy.special.lpmv` (Condon-Shortley phase INCLUDED, per SciPy's own documented convention, quoted directly — SciPy already an authorised T000 dependency, no new dependency added); Schmidt semi-normalization `S_l^m(x)=sqrt[(2-delta_m0)(l-m)!/(l+m)!]*P_l^m(x)`, the standard public/textbook convention (Winch et al. 2005, Wikipedia), not the upstream `korkins/gsit` code structure. **EVIDENCE REQUIRED flag recorded and still open** (module docstring + D014): this task re-attempted reading the archived Korkin PDF's literal Eq. 12–15 directly (both via the harness's PDF-page-rendering tool and via a stdlib PDF-library check) and confirmed, again, that no poppler/PDF-text tool is available in this environment and none is authorised to install autonomously (CLAUDE.md §25) — so the convention above is adopted on the strength of the paper's own narrative naming ("Schmidt semi-normalized associated Legendre polynomials", already established in BENCHMARK_SPEC.md/D011), its standard/textbook status, and a structural match to the paper's already-documented `deltm0` Fourier-weighting convention, **not** a character-for-character check against the paper's printed symbols. A human reviewer with PDF-rendering access should confirm this before T030G ("TOA-flux normalization and phase-function-moment scaling convention") or later subtasks rely on it for a scientifically load-bearing result. `tests/korkin/test_legendre.py`: 334 tests (closed-form low-degree values incl. associated-Legendre Condon-Shortley-phase forms, `P_l(1)=1` for l=0..35, parity, ordinary-Legendre orthogonality at low degree via T030C's `ng1=8` quadrature reused and at high degree via a dedicated 40-node quadrature constructed explicitly per instruction 5, Schmidt-normalization diagonal identity tested across **all 315 `(l,m)` pairs** in the frozen Aerosol range plus 6 cross-orthogonality cases, deterministic repeatability, finiteness over the exact Rayleigh/Aerosol benchmark ranges) — all passing. Tolerance `tol=30*(max_degree+N+max_l)*eps` derived a priori from floating-point/quadrature/recurrence-stability bounds (not fitted to the run); max observed error `6.42e-15`, 2-4 orders of magnitude below tolerance. A real shape bug (scalar-input handling in `ordinary_legendre`, from `legvander`'s internal scalar-to-1D coercion leaking an extra axis) was caught by the validation script and fixed, with a regression test added — not silently patched. Validation artifact: `results/runs/T030D_legendre_schmidt_validation_20260910T080905Z/`. Full repository pytest suite: 467 passed, 27 skipped, 0 failed. VALIDATION_MATRIX.md V2 **not** advanced (still `NOT_STARTED`; no scattering/phase-function/GSIT code exists yet). T030E (optical-depth grid) and T030F (scattering-angle geometry/phase-function reconstruction, depends on T030D) are both next but not started.

Prior milestone: T030C — Double-Gauss hemisphere angular quadrature

Milestone: T030C complete (2026-09-09, DECISIONS.md D013). Implemented `double_gauss_hemisphere_quadrature(ng1)` in new module `src/venus_rt/rt/korkin_single_layer/quadrature.py` (new subpackage `korkin_single_layer/`, distinct from `absorbing_slab.py`, restating the T030 sign convention `mu<0`=ascending/TOA, `mu>0`=descending/BOA per D011/D012). Uses `numpy.polynomial.legendre.leggauss` (standard library, not a hand-rolled root-finder, not upstream `korkins/gsit` code) mapped to the (0,1) hemisphere by the standard affine transform, mirrored to the signed `2*ng1` full set. Node ordering (deterministic, strictly increasing across the full signed set) and the hemisphere-weight-carried-onto-both-signs convention were design choices made independently of upstream code and are recorded in D013. `tests/korkin/test_quadrature.py`: 105 parametrized cases — invalid-`ng1` rejection (never silent clipping; even integral-valued floats like `8.0` rejected), node/weight positivity and mirror symmetry, hemisphere/full weight-sum identities, deterministic repeatability (reusing T010's `assert_deterministic`), polynomial-integration exactness up to the theoretical degree `2*ng1-1` limit for `ng1 in {1,2,3,4,8}` against closed-form monomial integrals, odd-degree zero-integral property, low-order angular moments, explicit `ng1=8` (frozen benchmark value) verification, and a degree-`2*ng1` exactness-boundary demonstration (not a required-failure gate, per instruction 6) — all passing. **Exactness tolerance derived a priori from floating-point/algorithmic error bounds** (eigensolver backward-stability + repeated-multiplication + summation error, `tol = 20*(2*ng1-1+2*ng1)*eps ≈ 1.38e-13` for `ng1=8`), not fitted to one observed run (this task's explicit instruction 4); the actual observed `ng1=8` errors (`~3-6e-16` for degree ≤15, `~7.1e-10` for degree 16) were used only as a sanity check confirming real headroom and confirming the theoretical exactness boundary. A test-writing error (an over-strong bit-exact-zero claim for odd-degree integrals, which does not hold under `numpy.sum`'s actual, non-paired reduction order) was caught and corrected in-task rather than weakened silently — see D013 for detail. Validation artifact: `results/runs/T030C_double_gauss_quadrature_20260909T204245Z/` (ng1=8 nodes/weights, all exactness/symmetry results, max observed error, git commit `fee3c22` at run time). Full repository pytest suite: 133 passed, 27 skipped, 0 failed. VALIDATION_MATRIX.md V2 **not** advanced — remains `NOT_STARTED` (quadrature is one pre-benchmark building block of twelve; no scattering/source-function/Gauss-Seidel/surface code exists yet). T030D (Legendre/Schmidt polynomials) is next but not started.

Prior milestone: T030B — Implementation decomposition and final benchmark check

Milestone: T030B complete (2026-09-09, DECISIONS.md D012). **Zero-reference question RESOLVED**: full numerical inspection (NumPy, read-only) of all 80 rows of `data/benchmark/korkin_gsit/test_gsit_Rayleigh_Aerosol_srf.txt` found no zero, negative, or non-finite values in either the Rayleigh or Aerosol+Surface column; global minimum absolute reference intensity `0.046025` (nowhere near machine-precision noise) — the plain relative-error metric is valid unmodified for every benchmark row, no hybrid absolute/relative rule needed. This determination was made from the reference data alone, before any T030 code exists. **T030 decomposed into twelve subtasks, T030C–T030N** (TASK_QUEUE.md, full objective/prerequisites/mathematical-source/tests/DoD/autonomy for each), following the paper's own Section 3 narrative order (which the paper itself calls "natural for code development") — explicitly *not* the upstream repository's file/function layout, per instruction 7. Several subtasks admit genuine exact-mathematics validation independent of the Korkin benchmark: Gauss-Legendre quadrature exactness (T030C, via `numpy.polynomial.legendre.leggauss` — standard library, not upstream code); Legendre/Schmidt polynomial closed forms and orthogonality (T030D); a **Rayleigh phase-function cross-check against the textbook analytic formula `p(Θ)=3/4(1+cos²Θ)`** — independent of Korkin entirely (T030F); single-scattering's zero-optical-depth limit and branch-consistency (T030H, reusing T010 utilities); element-layer accumulation's convergence to the closed-form solution as layer count increases — **the first genuine (non-fake) application of T010's convergence utilities**, since a real discretisation exists here unlike T020 (T030I); Fourier-series reconstruction exactness (T030K). The Gauss-Seidel iteration itself (T030L) and the final benchmark comparison (T030N) are correctly *not* claimed exactly-testable in isolation — by nature an iterative method's full correctness is what the benchmark exists to check. **Sign-convention boundary with T020 (D009) explicitly documented**: T030 code will live in new, distinctly-named module(s), never importing/extending/rewriting `absorbing_slab_intensity`; every T030 function's docstring will restate the TOA-anchored, mu<0=ascending convention. **T030C (Gauss-Legendre quadrature) identified as the next subtask** — simplest, no prerequisites beyond T030B, purely exact-mathematics-testable. VALIDATION_MATRIX.md V2 status **remains `NOT_STARTED`** (planning only, no code written). Updated: `tests/korkin/BENCHMARK_SPEC.md` (zero-reference resolution), `t030_korkin_single_layer_benchmark.yaml` (same), `TASK_QUEUE.md` (T030B + T030C–N entries, T030 parent updated), `DECISIONS.md` (D012), this file.

Prior milestone: T030A (benchmark specification freeze, D011) — see git history. Before that: Korkin literature/benchmark ingestion (D010, B003 resolved), T020 (first analytic RT case, D009, V1 PASS), T010 (invariant framework, D008), T000 (environment freeze, D007), WSL2/safety-architecture work (D002–D006).

Validation: V1 PASS remains the highest validation level; T030C's exact-mathematics identities all pass but are pre-benchmark unit/invariant validation, not a new V-ladder rung — V2 explicitly not advanced, no GSIT solver exists.

Key numerical result: `ng1=8` double-Gauss quadrature exact to ~3-6e-16 for polynomial degree ≤15 (theoretical limit), ~7.1e-10 one degree beyond (confirms the boundary is real) — see D013. T030D (corrected, D015): Korkin Eq. 14/15 `Q_l^m` closed-form/parity/orthogonality identities, tested across the full frozen Aerosol `(l,m)` range (l=0..35, m=0..9, 315 pairs) at the corrected uniform `2/(2l+1)` target, max observed error `6.42e-15`; Condon-Shortley-cancellation vs. an independent `legder`/`legval`-based reference, max error `2.97e-15`. T030D evidence closure (D016): Korkin Table 2 low-order `Q_k^m` values match the implementation to `1.11e-16` (machine-epsilon level) — second independent primary-source confirmation.

Associated run IDs: `T030C_double_gauss_quadrature_20260909T204245Z`, `T030D_correction_legendre_korkin_eq14_validation_20260910T082329Z` (current/correct convention, `results/runs/`); `T030D_legendre_schmidt_validation_20260910T080905Z` (superseded D014 convention, retained as historical evidence only — do not treat as current). D016 (Table 2 evidence closure) generated no new `results/runs/` artifact — a documentation/regression-test-only task; the D015 artifact above remains authoritative for the (unchanged) implementation's numerical validation, now further corroborated by the Table 2 regression test in `tests/korkin/test_legendre.py`.

## Current task

Task ID: none — awaiting next supervised task. T030D is DONE (correct convention as of D015, evidence-closed as of D016). T030E (optical-depth grid) and T030F (scattering-angle geometry/phase-function reconstruction) are both READY (T030F depends on T030D, now satisfied and no longer carrying an open evidence caveat); T030G–N remain BACKLOG pending their prerequisites.

Objective (immediate): human operator authorizes T030E, T030F, or another supervised step. T030G ("TOA-flux normalization and phase-function-moment scaling convention") — the first subtask that will actually consume `korkin_normalized_assoc_legendre`'s normalization factor — is **no longer blocked** by an open evidence item: D016 closed the residual "future PDF confirmation required" caveat via a second independent primary-source check (Korkin's own Table 2 values, matching the implementation to machine precision and matching an independent hand-derivation). Residual, non-blocking, precisely-stated fact (not overclaimed): this project's own tooling has still not machine-read/rendered the literal typeset PDF — both Eq. 14/15 (D015) and Table 2 (D016) are human-operator transcriptions, not machine reads; a literal PDF confirmation remains a nice-to-have for completeness only. Separately: the Case B (Aerosol) publication-vs-repository ambiguity (D011) and the MIT-license discrepancy (THIRD_PARTY_NOTICES.md) remain open for human review, not blocking; B005 (`automation/autonomous_run.sh`'s unsupported `--max-turns`) remains unresolved and unrelated.

Status: idle, awaiting operator instruction; nothing blocking T030E/T030F/T030G.

Expected validation: none pending — T030D's own validation (exact-mathematics closed forms, parity, orthogonality/normalization identities, now doubly corroborated by Table 2) is complete and recorded above.

Files/modules involved this evidence-closure task: `tests/korkin/test_legendre.py` (edited — new `test_korkin_q_matches_table2_primary_source` regression test added), `TASK_QUEUE.md` (T030D evidence-closure note), `AGENT_STATE.md` (this file), `DECISIONS.md` (D016). **No implementation code changed** (`src/venus_rt/rt/korkin_single_layer/legendre.py` untouched by this task — only read/verified). No new `results/runs/` artifact (documentation/test-only task, per its own explicit scope restriction); the existing D015 artifact `results/runs/T030D_correction_legendre_korkin_eq14_validation_20260910T082329Z/` remains authoritative for numerical validation. No Korkin benchmark data/tolerances altered, no third-party package installed.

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
Evidence: RESOLVED 2026-09-09 (DECISIONS.md D010) — Korkin et al. (2022) CPC paper verified VERIFIED_PRIMARY via DOI resolution + independent NASA NTRS record (20220003592) + dblp; archived from NTRS at `literature/files/korkin_sayer_ibrahim_lyapustin_2022_cpc_271_108198_ntrs_manuscript.pdf`. Companion repository `korkins/gsit` verified as genuinely corresponding to the paper/author (content-based cross-verification; GitHub-account first-party identity not independently confirmed, noted as a residual minor uncertainty for human review if ever material) at commit `f375e83fdb982b4ff0b23053e76ace2887cc0c14` — no explicit license (verified two ways), so no source code was copied; its benchmark reference-output data was archived at `data/benchmark/korkin_gsit/test_gsit_Rayleigh_Aerosol_srf.txt` with full provenance. `korkins/gsit_multilayer` (T040) identified and lightly reconnoitred (commit `6f24ca35e1c139c394108e91f69d5b9a42951d66`, also unlicensed, benchmarks against MYSTIC/IPRT) but not fully verified in detail — deferred to T040, not blocking T030.
Human action required: none for T030 to proceed with implementation planning. Before T030 actually reproduces the benchmark, resolve which `korkins/gsit` code state (as originally published vs. current HEAD's phase-function-moment-truncation change, described by the author as "numerically harmless") the target tolerances correspond to (THIRD_PARTY_NOTICES.md).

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
