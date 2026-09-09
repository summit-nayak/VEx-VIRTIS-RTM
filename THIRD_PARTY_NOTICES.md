# Third-Party Notices

Per CLAUDE.md §5 (Korkin implementation policy), before incorporating any third-party code this project must:

1. identify its license;
2. determine whether reuse is permitted;
3. record it here;
4. preserve required attribution.

Algorithms should be implemented independently from published equations where feasible; published implementations (e.g. Korkin et al. code, ARTS) are to be used as numerical benchmarks, not copied. Each entry below must state clearly whether the component is:

* independent implementation;
* adapted implementation;
* copied/reused component;
* numerical benchmark only (no code reuse).

## Notices

No third-party *code* has been incorporated into this repository. The two rows below record repositories inspected/referenced for the T030/T040 Korkin GSIT benchmarks (DECISIONS.md D010); source code from neither has been copied, translated, or executed.

| Component | Source | License | Reuse basis | Attribution required | Notes |
| --------- | ------ | ------- | ------------ | --------------------- | ----- |
| `korkins/gsit` (GSIT single-layer benchmark) | https://github.com/korkins/gsit @ commit `f375e83fdb982b4ff0b23053e76ace2887cc0c14` (branch `master`, 2026-05-02) | **NONE VERIFIED** — no LICENSE/LICENSE.md/COPYING file in the repository root; GitHub API `license` field is `null`. Verified by two independent means (API + direct file listing). HUMAN REVIEW REQUIRED before any reuse beyond what is recorded here. | Numerical benchmark reference data only, cited/used per standard research practice — never source code. Only `test_gsit_R&A_srf.txt` (the GSIT authors' own published reference-output table) was archived, at `data/benchmark/korkin_gsit/test_gsit_Rayleigh_Aerosol_srf.txt` (see that directory's `PROVENANCE.md`). The `.py` source files were inspected read-only (via GitHub's web/API interface) for identity/correspondence verification only — never downloaded, copied, translated, or executed, per this task's explicit instruction and CLAUDE.md §5. | README documents a distinction this project must respect: "Files uploaded to the journal repository at the time of publication do NOT reflect the changes below" — 11 post-publication errata/notes are listed, most correcting the *paper's* typesetting (not the code), except one (phase-function expansion-moment truncation for efficiency) that the author describes as changing code behaviour, calling it "numerically harmless." T030 must account for this when deciding which code state's benchmark numbers it is reproducing. Benchmark tolerances stated by the author: Rayleigh case TOA/BOA errors ≤0.02%; Aerosol-over-Lambertian-surface TOA/BOA errors ≤0.12% (relative to an unspecified external "benchmark" — likely the same MYSTIC Monte Carlo reference the multilayer repository documents, but this was not independently confirmed for the single-layer repository within this ingestion task). |
| `korkins/gsit_multilayer` (deferred to T040) | https://github.com/korkins/gsit_multilayer @ commit `6f24ca35e1c139c394108e91f69d5b9a42951d66` (branch `main`, 2026-06-04) | **NONE VERIFIED** — same verification method and result as above. | Not yet used. Inspected (repository structure, README, top-level `bmrk_data/` directory listing only) for T040 planning purposes. | Yes, if/when used | README states benchmark errors are computed against the Monte Carlo model **MYSTIC** (part of libRadtran, https://www.libradtran.org), and that Cases 1–3 correspond to benchmark cases B1–B3 of the **IPRT intercomparison** (https://www.meteo.physik.uni-muenchen.de/~iprt/doku.php?id=intercomparisons:intercomparisons) — an external, community-standard benchmark suite, not Korkin-specific. Case 4 adds a Lambertian surface with new (author-run) Monte Carlo results. Contains `bmrk_data/{iprt_b1,iprt_b2,iprt_b3,iprt_b3_lambert}/` — not inspected in detail or archived by this task; full verification and any archival decision is deferred to T040. |

The paper itself (Korkin et al. 2022, CPC) is tracked in REFERENCES.md; an archived copy (from NASA NTRS, not from either unlicensed repository) is at `literature/files/korkin_sayer_ibrahim_lyapustin_2022_cpc_271_108198_ntrs_manuscript.pdf`.
