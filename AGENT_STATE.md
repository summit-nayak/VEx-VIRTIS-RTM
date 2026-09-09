# Project State

Last updated: 2026-09-09

Current git commit: (see `git log -1 --oneline`)

Current branch: master

Last autonomous run: none — project scaffold only, autonomy not yet enabled

## Current scientific phase

Phase: 1 — Numerical foundation (Phase 0 infrastructure complete, D002/D003/D007; T010 invariant framework complete, D008; T020 first analytic RT case complete, D009; Korkin literature/benchmark ingestion complete, D010, B003 resolved; T030A benchmark specification frozen, D011 — T030, Korkin GSIT implementation, not yet started, unblocked)

Objective: Establish reproducible repository scaffold, environment and autonomy guardrails before any scientific implementation begins.

Trusted solver level: `absorbing_slab_intensity` (pure absorption, single upward beam, no scattering/emission/surface/multilayer) — validated against an independent analytic reference (V1 PASS). Nothing beyond this narrow scope is trusted.

Highest validation level passed: **V1 (Analytic scalar RT) — PASS**, first genuine RT validation in the project (T020, DECISIONS.md D009, run `T020_absorbing_slab_analytic_20260909T143153Z`). V0.1 (zero-optical-depth limit) and V0.2 (non-negative radiance) also promoted IMPLEMENTED→PASS, now exercised against this real calculation's output. V0.3/V0.4 remain PARTIAL (generic convergence machinery only — `absorbing_slab_intensity` is an exact closed form with no discretisation, so there is nothing to converge; no fake convergence study was invented). See VALIDATION_MATRIX.md.

## Last completed milestone

Task ID: T030A — Korkin single-layer benchmark specification freeze

Milestone: T030A complete (2026-09-09, DECISIONS.md D011). Derived the benchmark specification **from the verified paper itself**, not the GitHub repository's code structure: no local PDF text-extraction tool was available (`pdftotext`/poppler not installed, none authorised), so a minimal stdlib-only (Python `zlib`) PDF text extractor was written for this task and used to read the archived NTRS manuscript directly — recovered ~1.38M characters of narrative text (equation *symbols* were lost to font-encoding limits and are described narratively from surrounding prose instead, not fabricated). Extracted the paper's own `gsit.py` driver-code listing giving the complete, verified parameter set for both benchmark cases (Rayleigh: black surface, 3 phase-function moments `[1.0,0.0,0.5]`; Aerosol: Lambertian albedo 0.3, 36 moments from paper ref [99], asymmetry g≈0.695), common parameters (tau0=1.0, ssa=0.99999999, SZA=45°, 8 Gauss nodes/hemisphere, 5-azimuth × 8-mu grid), and the sign/coordinate convention (tau anchored at TOA, mu<0=ascending/TOA, mu>0=descending/BOA — **opposite mu-sign meaning from T020's own convention, D009**, explicitly flagged so the two are never conflated). Found strong cross-validation: the paper's stated benchmark-file column indices (`icol=3` Rayleigh, `icol=4` Aerosol) match *exactly* the archived reference file's 0-indexed columns. Identified the paper's own external validation code as **IPOL** (S. Korkin & A. Lyapustin, JQSRT 227:106110, 2019 — UNVERIFIED, paper's own ref [41]), resolving an open D010 question. Publication-vs-repository-state (the phase-function-moment-truncation erratum): **PARTIALLY RESOLVED** — provably a no-op for Rayleigh (3 moments < 16), genuinely ambiguous for Aerosol (36 moments, would truncate to 16) without executing either code version, which this task was instructed not to do; specification targets the as-published parameters for both cases regardless. **New finding, flagged HUMAN REVIEW REQUIRED, not acted on:** the paper's own "Program summary" states *"License: MIT"* for the CPC Program Library deposit — differing from D010's finding of no license file on the live GitHub repository; does not change the source-code reuse policy (still reference-only) pending human review. Recorded in DECISIONS.md, implementation-independence policy stated explicitly: T030 will be an independent implementation from the published spec, never copying/translating/mirroring the unlicensed upstream source; the upstream *output table* remains usable as a numerical benchmark. Froze `experiments/configs/t030_korkin_single_layer_benchmark.yaml` + `tests/korkin/BENCHMARK_SPEC.md`; unresolved parameters (zero-reference-value handling, our own self-consistency tolerance) marked `BENCHMARK PARAMETER UNRESOLVED`, not fabricated. Re-verified the archived benchmark file's SHA-256 unchanged. **VALIDATION_MATRIX.md V2 status remains `NOT_STARTED`** (no solver exists; the schema has no "READY"/"PRE-REGISTERED" value and none was invented) — only its Notes column records the specification freeze. Updated: `REFERENCES.md` (Korkin2022CPC notes + two new UNVERIFIED stub entries for IPOL and the aerosol phase-function source), `THIRD_PARTY_NOTICES.md` (MIT discrepancy), `TASK_QUEUE.md` (new T030A entry, DONE; T030 unblocked), `VALIDATION_MATRIX.md`, `DECISIONS.md` (D011), this file.

Prior milestone: Korkin GSIT literature/benchmark ingestion (DECISIONS.md D010, B003 resolved) — see git history. Before that: T020 (first analytic RT case, D009, V1 PASS), T010 (invariant framework, D008), T000 (environment freeze, D007), WSL2/safety-architecture work (D002–D006).

Validation: V1 PASS remains the highest validation level (unchanged by this task, per instruction 16 — V2 explicitly NOT marked PASS, no solver exists)

Key numerical result: none from this task (specification derivation only, no calculation performed)

Associated run ID: none (not a numerical experiment — a specification-freeze task; see `experiments/configs/t030_korkin_single_layer_benchmark.yaml` and `tests/korkin/BENCHMARK_SPEC.md` for this task's own artifacts)

## Current task

Task ID: none — awaiting next supervised task. T030A is DONE; T030 (Korkin GSIT implementation) is now unblocked but has explicitly NOT started (specification freeze only, per instruction — no GSIT code was written).

Objective (immediate): human operator authorizes T030 (implementation) or another supervised step. Before T030 begins, note two things it should account for (both recorded in DECISIONS.md D011, not blocking): (1) the Case B (Aerosol) publication-vs-repository ambiguity — if T030's Aerosol results mismatch the author-reported tolerance, this is a documented *alternative* explanation to consider during failure classification, not a licence to loosen tolerances; (2) T030 must adopt and explicitly document its own sign/coordinate convention (likely the paper's TOA-anchored, mu<0=upward one) rather than assume T020's carries over. Separately, the MIT-license discrepancy (THIRD_PARTY_NOTICES.md) remains open for human review; B005 (`automation/autonomous_run.sh`'s unsupported `--max-turns`) remains unresolved and unrelated.

Status: idle, awaiting operator instruction; nothing blocking T030 at the specification level.

Expected validation: none pending for this task — it is a specification-freeze/documentation step, not a scientific validation step.

Files/modules involved this task: `REFERENCES.md`, `THIRD_PARTY_NOTICES.md`, `TASK_QUEUE.md`, `VALIDATION_MATRIX.md`, `DECISIONS.md` (D011), this file; new `tests/korkin/BENCHMARK_SPEC.md`, `tests/korkin/README.md` (updated), `experiments/configs/t030_korkin_single_layer_benchmark.yaml`. No `src/` code, no GSIT implementation, no Korkin source code copied/executed, no third-party package installed (PDF extraction used Python's stdlib `zlib` only).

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
