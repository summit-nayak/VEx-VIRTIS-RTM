# Project State

Last updated: 2026-09-09

Current git commit: (see `git log -1 --oneline`)

Current branch: master

Last autonomous run: none — project scaffold only, autonomy not yet enabled

## Current scientific phase

Phase: 1 — Numerical foundation (Phase 0 infrastructure complete, D002/D003/D007; T010 invariant framework complete, D008; T020 first analytic RT case complete, D009; Korkin literature/benchmark ingestion complete, D010, B003 resolved — T030, Korkin GSIT, not yet started but no longer blocked)

Objective: Establish reproducible repository scaffold, environment and autonomy guardrails before any scientific implementation begins.

Trusted solver level: `absorbing_slab_intensity` (pure absorption, single upward beam, no scattering/emission/surface/multilayer) — validated against an independent analytic reference (V1 PASS). Nothing beyond this narrow scope is trusted.

Highest validation level passed: **V1 (Analytic scalar RT) — PASS**, first genuine RT validation in the project (T020, DECISIONS.md D009, run `T020_absorbing_slab_analytic_20260909T143153Z`). V0.1 (zero-optical-depth limit) and V0.2 (non-negative radiance) also promoted IMPLEMENTED→PASS, now exercised against this real calculation's output. V0.3/V0.4 remain PARTIAL (generic convergence machinery only — `absorbing_slab_intensity` is an exact closed form with no discretisation, so there is nothing to converge; no fake convergence study was invented). See VALIDATION_MATRIX.md.

## Last completed milestone

Task ID: none (supervised literature/benchmark ingestion, not a TASK_QUEUE item — resolves B003, prerequisite for T030)

Milestone: Korkin GSIT literature and benchmark ingestion complete (2026-09-09, DECISIONS.md D010). Independently verified the operator-supplied candidate identifiers rather than trusting them: paper (Korkin, Sayer, Ibrahim, Lyapustin, CPC 271:108198, 2022, doi:10.1016/j.cpc.2021.108198) confirmed VERIFIED_PRIMARY via DOI resolution + NASA NTRS record 20220003592 (independently matching title/authors/affiliations/DOI/ISSN, and listing "GSIT" as a subject keyword) + dblp; archived from NTRS (not the unlicensed GitHub repos) to `literature/files/`. `korkins/gsit` (commit `f375e83fdb982b4ff0b23053e76ace2887cc0c14`) and `korkins/gsit_multilayer` (commit `6f24ca35e1c139c394108e91f69d5b9a42951d66`, T040-relevant) confirmed to genuinely correspond to the paper/author via content-based evidence (repo hosts the paper PDF, first-person errata addressing the paper's exact equations/figures, NASA NTRS subject-keyword linkage) — GitHub-account first-party identity was **not** independently confirmed (checked the NASA GSFC bio page specifically; no GitHub link found there), noted as a residual, minor, flagged uncertainty. **Neither repository carries an explicit license** (verified two independent ways for each: GitHub API `license` field and direct root-directory listing) — no source code was copied, translated, or executed from either, per CLAUDE.md §5 and this task's explicit instruction; only `korkins/gsit`'s own benchmark reference-output data table was archived (`data/benchmark/korkin_gsit/test_gsit_Rayleigh_Aerosol_srf.txt`, full provenance recorded) as numerical reference material, never as licensed code. Repository README documents 11 post-publication errata/notes, explicitly stating the journal-published files do not reflect them — 10 are documentation-only corrections; one (phase-function-moment truncation for efficiency) changes code behaviour, described by the author as "numerically harmless," flagged for T030 to resolve which code state's benchmark numbers it targets. One AI-generated web-search summary's claim ("C language") was checked against primary sources and found wrong (actual: Python-Numba) — recorded as a concrete instance of why claims are verified against primary sources rather than trusted from a search summary. `korkins/gsit_multilayer`'s `bmrk_data/` was identified but not inspected in detail or archived — deferred entirely to T040, not blocking T030. **No source/test/validation-status files were touched** (VALIDATION_MATRIX.md untouched, per instruction). Updated: `REFERENCES.md` (Korkin2022CPC, VERIFIED_PRIMARY), `references.bib`, `THIRD_PARTY_NOTICES.md` (both repositories, license-status and reuse-basis explicit), `DATASET_REGISTRY.md` (KORKIN_GSIT_BENCHMARK_2022, role BENCHMARK), `DECISIONS.md` (D010). **Blocker B003 resolved.**

Prior milestone: T020 implemented and documented (DECISIONS.md D009) — first genuine RT-solver validation (V1 PASS), see git history for full detail. Before that: T010 (invariant framework, D008), T000 (environment freeze, D007), and the WSL2/safety-architecture work (D002–D006).

Validation: V1 PASS remains the highest validation level (unchanged by this task, per instruction 16 — no validation status was altered merely because benchmark files now exist)

Key numerical result: none from this task (literature/provenance ingestion only, no calculation performed)

Associated run ID: none (not a numerical experiment; see `data/benchmark/korkin_gsit/PROVENANCE.md` and `literature/files/PROVENANCE_korkin_2022_cpc.md` for this task's own provenance records)

## Current task

Task ID: none — awaiting next supervised task. B003 is resolved; T030 (Korkin GSIT benchmark reproduction) has explicitly NOT started and was not implemented by this task (literature/benchmark ingestion only, per instruction).

Objective (immediate): human operator authorizes T030 (now unblocked) or another supervised step. Before T030 actually reproduces the benchmark, it should resolve which `korkins/gsit` code state (as-published vs. current HEAD's phase-function-moment-truncation change) its target tolerances correspond to (THIRD_PARTY_NOTICES.md). Separately, B005 (`automation/autonomous_run.sh`'s unsupported `--max-turns`) remains unresolved and unrelated.

Status: idle, awaiting operator instruction; nothing blocking T030 at the literature/benchmark level.

Expected validation: none pending for this task — it is documentation/archival, not a scientific validation step.

Files/modules involved this task: `REFERENCES.md`, `references.bib`, `THIRD_PARTY_NOTICES.md`, `DATASET_REGISTRY.md`, `DECISIONS.md` (D010), this file; new `literature/files/korkin_sayer_ibrahim_lyapustin_2022_cpc_271_108198_ntrs_manuscript.pdf` + `literature/files/PROVENANCE_korkin_2022_cpc.md`; new `data/benchmark/korkin_gsit/test_gsit_Rayleigh_Aerosol_srf.txt` + `data/benchmark/korkin_gsit/PROVENANCE.md` (all four new files on the D: drive via existing symlinks, per D005 — the two `.md` provenance files are plain text and small, so also readable/diffable directly). No `src/`, tests, VALIDATION_MATRIX.md, T030 implementation, GSIT reproduction, or Korkin source code copied/executed.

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
