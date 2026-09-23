# Verified Reference Registry

Verification status:

UNVERIFIED
LOCATED
VERIFIED_PRIMARY
VERIFIED_TECHNICAL

## Reference template

Citation key:

Full citation:

DOI / identifier:

Status:

Local file:

Primary claim supported:

Relevant equation/section/table/figure/page:

Used by module/config:

Notes:

A citation generated from memory alone is UNVERIFIED until checked against an authoritative source.

---

## Korkin2022CPC

Citation key: Korkin2022CPC

Full citation: S. Korkin, A.M. Sayer, A. Ibrahim, A. Lyapustin, "A practical guide to writing a radiative transfer code," Computer Physics Communications, vol. 271, article 108198, 2022.

DOI / identifier: 10.1016/j.cpc.2021.108198 (also: NASA NTRS document ID 20220003592; ISSN 0010-4655)

Status: VERIFIED_PRIMARY — cross-confirmed via independent authoritative sources: DOI resolution (doi.org → Elsevier/ScienceDirect, `linkinghub.elsevier.com/retrieve/pii/S0010465521003106`), NASA Technical Reports Server record (https://ntrs.nasa.gov/citations/20220003592, exact title/authors/institutional affiliations/journal/volume/DOI/ISSN match), dblp (https://dblp.org/rec/journals/cphysics/KorkinSIL22.html), and the `korkins/gsit` companion repository's own README, which cites this exact paper/DOI as "the RT guide" for its code. See DECISIONS.md D010 for the full verification methodology and a note on one AI-generated web-search summary (claiming "C language") that this verification process caught and rejected in favor of primary-source evidence (NTRS abstract explicitly states "Python-Numba"; GitHub API confirms `language: Python`).

Local file: `literature/files/korkin_sayer_ibrahim_lyapustin_2022_cpc_271_108198_ntrs_manuscript.pdf` (NASA NTRS-hosted author manuscript, "rev1" — not necessarily byte-identical to the Elsevier version of record; see `literature/files/PROVENANCE_korkin_2022_cpc.md`)

Primary claim supported: Defines the GSIT (Gauss-Seidel Iterative Technique) scalar radiative-transfer method and its reference Python implementation; the paper and its companion repository together define the T030 Korkin GSIT benchmark cases and tolerances.

Relevant equation/section/table/figure/page: Eq. (17) — the companion repository documents an erratum: the printed equation is missing a π/μ₀ factor on the direct-solar-beam-bouncing term, but the accompanying code correctly includes it (see the repository's Aerosol-over-Lambertian-surface test). Fig. 4 — repository-documented as missing an element relative to Fig. B of a related JQSRT (2022) paper (doi: 10.1016/j.jqsrt.2022.108194, UNVERIFIED — not independently checked by this ingestion task). Figs. 12–15 — GSIT code listings (repository documents several non-bold-font typesetting slips in these figures, code itself is unaffected). Sec. 4.2 — atmospheric-layer-splitting discussion. Full technical review of specific equations/tables needed for T030's numerical implementation is deferred to T030 itself; this entry records verification/provenance only.

Used by module/config: `experiments/configs/t030_korkin_single_layer_benchmark.yaml`, `tests/korkin/BENCHMARK_SPEC.md` (T030A specification freeze, DECISIONS.md D011; T030 implementation itself not started).

Notes: Companion open-source (Python) code at https://github.com/korkins/gsit (commit `f375e83fdb982b4ff0b23053e76ace2887cc0c14` at verification) and a multilayer companion at https://github.com/korkins/gsit_multilayer (commit `6f24ca35e1c139c394108e91f69d5b9a42951d66` at verification, relevant to T040 not T030). The live GitHub repositories carry **no explicit license** (verified via GitHub API and direct root-directory listing), but the paper's own "Program summary" block (extracted directly from the archived manuscript, T030A) states **"License: MIT"** for the CPC Program Library deposit — a discrepancy flagged HUMAN REVIEW REQUIRED (DECISIONS.md D011), not yet resolved, and not yet treated as changing the source-code reuse policy. See THIRD_PARTY_NOTICES.md for the full repository/license/reuse-basis record; DECISIONS.md D010 for the initial verification trail (including the repository-documented "Errata, Modifications, and Notes" distinguishing the code as published from later corrections) and D011 for the paper-derived benchmark specification, the IPOL external-validation reference, and the publication-vs-repository resolution for the Case A/B phase-function-moment-truncation question (PARTIALLY RESOLVED — provable no-op for Rayleigh, genuinely ambiguous for Aerosol).

---

## Korkin2019IPOL (stub — UNVERIFIED)

Citation key: Korkin2019IPOL

Full citation (as it appears in Korkin2022CPC's own bibliography, reference [41]): S. Korkin, A. Lyapustin, *Journal of Quantitative Spectroscopy and Radiative Transfer*, 227 (2019) 106110.

DOI / identifier: not independently located by this task.

Status: UNVERIFIED — recorded only because Korkin2022CPC's own text (extracted directly from the archived manuscript, T030A) names this as the external validation code ("IPOL") against which the GSIT single-layer benchmark's Table 3 accuracy figures are computed. Not independently checked against a publisher/DOI/NTRS record.

Local file: none.

Primary claim supported: identifies the external reference code (IPOL) the Korkin GSIT single-layer benchmark's author-reported tolerances (REFERENCES.md `Korkin2022CPC`, DECISIONS.md D011) are computed against. IPOL's own code/output is not available to this project — T030 compares against the archived `test_gsit_R&A_srf.txt` table, which the paper states matches IPOL to within the stated tolerances.

Used by module/config: `experiments/configs/t030_korkin_single_layer_benchmark.yaml` (`provenance.external_validation_code_cited_by_paper`).

Notes: Verify independently (DOI resolution, NTRS, publisher record) before treating as more than a bibliographic pointer.

## Kuik1992AerosolPhaseFunction (stub — UNVERIFIED)

Citation key: Kuik1992AerosolPhaseFunction

Full citation (as it appears in Korkin2022CPC's own bibliography, reference [99]): F. Kuik, J.F. de Haan, J.W. Hovenier, *Journal of Quantitative Spectroscopy and Radiative Transfer*, 47 (1992) 477–489.

DOI / identifier: not independently located by this task.

Status: UNVERIFIED — recorded only because Korkin2022CPC's own text (extracted directly from the archived manuscript, T030A) names this as the source of the "volcanic Model 3" phase function used for the GSIT Aerosol+Lambertian-surface benchmark case. Not independently checked against a publisher/DOI/NTRS record.

Local file: none.

Primary claim supported: source of the 36-moment aerosol phase-function expansion (`experiments/configs/t030_korkin_single_layer_benchmark.yaml`, `case_B_aerosol_lambertian_surface.phase_function_moments_xk`) used in the T030 Aerosol benchmark case.

Used by module/config: `experiments/configs/t030_korkin_single_layer_benchmark.yaml` (`case_B_aerosol_lambertian_surface.phase_function_source`).

Notes: Verify independently before treating the aerosol optical properties as more than a bibliographic pointer inherited from Korkin2022CPC.

---

## IPRT_Intercomparison (stub — LOCATED, partially verified)

Citation key: IPRT_Intercomparison

Full citation: not fully resolved by this task. The IPRT (International Polarized Radiative Transfer) intercomparison project's own hosted page (`https://www.libradtran.org/iprt/doku.php?id=intercomparisons:intercomparisons`, canonical redirect target of `korkins/gsit_multilayer`'s README-cited URL) references a publication by "Emde et al. (2015)" describing the intercomparison project — full journal/DOI details not retrieved by this task (T040A). Likely candidate: C. Emde et al., "IPRT polarized radiative transfer model intercomparison project – Phase A," JQSRT 164 (2015) — NOT independently confirmed against a DOI/publisher record; do not cite the year/journal/volume above as verified.

DOI / identifier: not independently located by this task.

Status: LOCATED (the IPRT project page itself was fetched and independently confirmed to define benchmark cases "B1: Rayleigh scattering, standard atmosphere," "B2: Rayleigh scattering and molecular absorption, standard atmosphere," "B3: Aerosol profile" — matching `korkins/gsit_multilayer`'s README claim that its Cases 1-3 correspond to IPRT B1-B3 exactly). The underlying Emde et al. journal citation itself is UNVERIFIED (not resolved to a DOI/publisher record this task).

Local file: none.

Primary claim supported: establishes that T040's four multilayer benchmark cases (Cases 1-3) are not Korkin-specific inventions but instances of the external, community-standard IPRT B1-B3 intercomparison cases, with reference intensities computed by the independent Monte Carlo code MYSTIC (part of libRadtran) — an INDEPENDENT validation target in the CLAUDE.md §18 evidence hierarchy (independent atmospheric/instrument dataset), distinct from and stronger evidence than an author's own GSIT-vs-GSIT self-comparison.

Used by module/config: `tests/korkin/MULTILAYER_BENCHMARK_SPEC.md` (T040A); `data/benchmark/korkin_gsit_multilayer/` (T040A).

Notes: EXTERNAL RESEARCH REQUIRED before citing Emde et al.'s full bibliographic details (journal, volume, DOI) in any manuscript-facing text — this task verified only the IPRT project page's own case-label content, not the underlying journal article. The MYSTIC-is-part-of-libRadtran claim (`korkins/gsit_multilayer` README) was likewise not independently re-confirmed from a primary source this task (public/well-known but not re-verified here) — see THIRD_PARTY_NOTICES.md.

---

## BIPM2019SIBrochure (stub — UNVERIFIED)

Citation key: BIPM2019SIBrochure

Full citation: Bureau International des Poids et Mesures, *The International System of Units (SI)*, 9th edition (2019).

DOI / identifier: not independently located by this task.

Status: UNVERIFIED. The constant values used were supplied in the T120 human-operator instruction and are the post-2019 SI defining constants. The primary document has not been checked locally (no copy in `literature/`).

Local file: none.

Primary claim supported: exact defining values h = 6.62607015e-34 J s, c = 299792458 m s^-1, k_B = 1.380649e-23 J K^-1.

Relevant equation/section/table/figure/page: SI Brochure table of the seven defining constants (not verified against a local copy).

Used by module/config: `src/venus_rt/physics/constants.py`; `src/venus_rt/validation/planck_oracle.py` (independent decimal-string copies); T120/D051.

Notes: Verify against the BIPM-published PDF before citing in a manuscript. The Stefan-Boltzmann and Wien constants in T120 are DERIVED from these three values in-repo; no tabulated value is relied on.
