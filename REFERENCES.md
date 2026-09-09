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

Used by module/config: none yet (T030 not started). Planned: `tests/korkin/`, `data/benchmark/korkin_gsit/`.

Notes: Companion open-source (Python) code at https://github.com/korkins/gsit (commit `f375e83fdb982b4ff0b23053e76ace2887cc0c14` at verification) and a multilayer companion at https://github.com/korkins/gsit_multilayer (commit `6f24ca35e1c139c394108e91f69d5b9a42951d66` at verification, relevant to T040 not T030). **Neither repository carries an explicit license** (verified via GitHub API and direct root-directory listing — no LICENSE file present in either). See THIRD_PARTY_NOTICES.md for the full repository/license/reuse-basis record and DECISIONS.md D010 for the complete verification trail, including the repository-documented distinction between the code as published alongside the journal article and later author-documented corrections (README section "Errata, Modifications, and Notes").
