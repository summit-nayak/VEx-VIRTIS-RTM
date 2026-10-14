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

## BIPM2019SIBrochure (VERIFIED_TECHNICAL — defining-constant values; brochure PDF not archived)

Citation key: BIPM2019SIBrochure

Full citation: Bureau International des Poids et Mesures, *The International System of Units (SI)* (SI Brochure, 2019 revision following the 2018 CGPM redefinition). Values checked on BIPM's "SI defining constants" page: https://www.bipm.org/en/measurement-units/si-defining-constants

DOI / identifier: none located; BIPM URL above.

Status: VERIFIED_TECHNICAL (T130/D052, 2026-09-23). The values below were confirmed by direct download of the BIPM page, grepping the raw HTML rather than relying on any summarizing model. The page SHA-256 and verbatim excerpts are in `literature/files/PROVENANCE_spectroscopy_web_sources_2026-09-23.md`. The page states the defining constants "have no uncertainty". **Remaining for full local archival:** the SI Brochure PDF itself has not been downloaded or archived in `literature/files/`, and its table/page numbers have not been checked.

Local file: provenance record only (see above).

Primary claim supported: exact defining values h = 6.62607015e-34 J s, c = 299792458 m s^-1, k_B = 1.380649e-23 J K^-1, N_A = 6.02214076e23 mol^-1. All four match `src/venus_rt/physics/constants.py` exactly; the numerical constants were not altered.

Relevant equation/section/table/figure/page: BIPM "SI defining constants" web page (brochure table not checked).

Used by module/config: `src/venus_rt/physics/constants.py`; `src/venus_rt/validation/planck_oracle.py` (independent decimal copies of h, c, k_B); T120/D051; T130/D052 (N_A, c2).

Notes: Was UNVERIFIED under T120/D051 (operator-supplied values); upgraded by T130/D052.

---

## Hargreaves2025HITEMPCO2 (LOCATED — citation/DOI confirmed on HITRANonline; paper text not accessed)

Citation key: Hargreaves2025HITEMPCO2

Full citation: R. J. Hargreaves, I. E. Gordon, X. Huang, G. C. Toon, L. S. Rothman, "Updating the carbon dioxide line list in HITEMP", *J. Quant. Spectrosc. Radiat. Transfer* 333, 109324 (2025).

DOI / identifier: 10.1016/j.jqsrt.2024.109324 (as linked from https://hitran.org/hitemp/; doi.org resolves to Elsevier PII S002240732400431X).

Status: LOCATED. The ScienceDirect page returned HTTP 403, so the paper text was not read. The database metadata below is VERIFIED_TECHNICAL from HITRANonline's own HITEMP page (accessed 2026-09-23, raw HTML, hash in the provenance file).

Local file: none in the repository. **T150 (D054):** `02_HITEMP2024.par.bz2` (SHA-256 `10dc7564…6ed6473`) and the 9700–9900 cm^-1 extract (SHA-256 `905666f6…f510c6`, 1,961,360 records) are held LOCALLY outside the repository — LOCAL_DATA_AVAILABLE / REDISTRIBUTION_NOT_CLEARED. The real file confirms 12 isotopologue codes (1–9, 0, A, B).

Primary claim supported: HITEMP2024 CO2 has 12 isotopologues, 326,260,084 transitions and covers 0–17,697 cm^-1; it ships as `02_HITEMP2024.par.bz2` (6.0 GB); download requires a HITRANonline login.

Relevant equation/section/table/figure/page: HITRANonline HITEMP table, CO2 row; reference [3] on that page.

Used by module/config: SPECTROSCOPY_SPEC.md §1-§4, §12, §17; T130/D052; T150/D054 (`hitemp_ingest.py`).

Notes: Any statement about how the line list was generated (e.g. Q(296) consistency with TIPS2025) is EVIDENCE REQUIRED until the paper is read.

---

## HITRANonlineHITEMP (VERIFIED_TECHNICAL)

Citation key: HITRANonlineHITEMP

Full citation: HITRANonline, "HITEMP" data page, https://hitran.org/hitemp/ (accessed 2026-09-23).

DOI / identifier: URL.

Status: VERIFIED_TECHNICAL (authoritative database documentation, raw HTML checked; hash in provenance file).

Local file: provenance record only.

Primary claim supported: HITEMP2024 CO2 metadata (see Hargreaves2025HITEMPCO2); the login requirement; the documented extraction tool `python hitemp_bz2_extract.py <filename.par.bz2> <numin> <numax>`.

Relevant equation/section/table/figure/page: HITEMP table; "Extracting HITEMP compressed data" section.

Used by module/config: SPECTROSCOPY_SPEC.md §1, §2, §12.

Notes: —

---

## HITRANonlineDefinitions (VERIFIED_TECHNICAL)

Citation key: HITRANonlineDefinitions

Full citation: HITRANonline, "Definitions and units", https://hitran.org/docs/definitions-and-units/ (accessed 2026-09-23).

DOI / identifier: URL.

Status: VERIFIED_TECHNICAL (raw HTML checked; hash and excerpts in provenance file).

Local file: provenance record only.

Primary claim supported:
- intensity units cm^-1/(molecule cm^-2) at T_ref = 296 K;
- the S(T) temperature-conversion expression;
- gamma_air/gamma_self as HWHM in cm^-1/atm at 296 K, 1 atm;
- the gamma(p,T) expression with n_air, and the stated default that the self T-exponent equals n_air "in the absence of other data";
- the pressure-shift expression;
- intensities weighted by terrestrial abundance I_a, "should be renormalized by the user" for other planetary atmospheres;
- the E'' = -1 flag in HITRAN2012 and earlier;
- the Doppler HWHM expression;
- the page's own rounded c2 = 1.4387769 cm K and N_A = 6.02214129e23, which are NOT used (exact SI values are used instead).

Relevant equation/section/table/figure/page: page sections for line intensity, broadening, shift, Doppler.

Used by module/config: SPECTROSCOPY_SPEC.md §4-§9; `src/venus_rt/spectroscopy/units.py` (`HITRAN_DOCUMENTED_C2_CM_K`, comparison only).

Notes: —

---

## HITRANonlineIsoMeta (VERIFIED_TECHNICAL)

Citation key: HITRANonlineIsoMeta

Full citation: HITRANonline, "Isotopologue metadata", https://hitran.org/docs/iso-meta/ (accessed 2026-09-23).

DOI / identifier: URL.

Status: VERIFIED_TECHNICAL (raw HTML checked for the 626, 838, 837 and 737 rows; all 12 CO2 rows transcribed).

Local file: provenance record only.

Primary claim supported: CO2 isotopologue global/local IDs, AFGL codes, terrestrial abundances, molar masses, Q(296 K), and TIPS file names.

Relevant equation/section/table/figure/page: molecule 2 (CO2) table.

Used by module/config: `src/venus_rt/spectroscopy/co2_isotopologues.py`; SPECTROSCOPY_SPEC.md §3.

Notes: Re-accessed 2026-09-24 (T150 closure, DECISIONS.md D055); the raw HTML hash is unchanged (`2bc1e9e7…f3549e`). The CO2 table's "local ID" column reads `0` for 838 (global ID 15; raw HTML `<td>15</td><td>0</td>`), `11` for 837 (global ID 120) and `12` for 737 (global ID 122). This supports the `.par` code `0` → 838 directly. For `A`/`B`, the letter→local-ID step comes from HAPI_v1.3.0.0 (below).

---

## Gamache2025TIPS (LOCATED — TIPS2025)

Citation key: Gamache2025TIPS

Full citation: R. R. Gamache, B. Vispoel, J. Tennyson, S. N. Yurchenko, O. L. Polyansky, I. E. Gordon, et al., "Partition sums for molecules and their isotopologues for HITRAN2024", *J. Quant. Spectrosc. Radiat. Transfer* 345, 109568 (2025).

DOI / identifier: 10.1016/j.jqsrt.2025.109568 (as linked from https://hitran.org/supplementary/).

Status: LOCATED (citation confirmed on HITRANonline; paper text not read). HITRANonline states that it serves TIPS2025 (v3, from Zenodo) via the isotopologue-metadata page.

Local file: none. `q7.txt` was fetched to scratch (SHA-256 in provenance file), not committed. **T150 (D054):** the TIPS supplementary Python package `TIPS_2026_v1p0_py.zip` (Version-v3 package; SHA-256 `44e8d955…4b962`) is held LOCALLY outside the repository, with extracted `2.QTpy` and `molecular_data.QTmol` (hashes in DATASET_REGISTRY.md). It is not committed (redistribution not cleared). CO2 626 range verified: 1–5000 K at 1 K, 5000 nodes; 13 CO2 entries including 646.

Primary claim supported: the TIPS2025 partition sums are the HITRAN2024-era partition-function source; q7.txt (CO2 626) is tabulated at 1–5000 K in 1 K steps.

Relevant equation/section/table/figure/page: HITRANonline supplementary page, TIPS section, Ref. [4].

Used by module/config: SPECTROSCOPY_SPEC.md §6.2, §17; `src/venus_rt/spectroscopy/tips_loader.py` (T150).

Notes: Per-isotopologue temperature ranges in the local package (T150): Tmax 5000 K for 626/636/828/727/838/737/646 and 3500 K for 628/627/638/637/827/837, all from 1 K (read through the restricted loader). The ranges of the HITRANonline `q*.txt` files for isotopologues other than 626 were not checked.

---

## Gordon2026HITRAN2024 (LOCATED)

Citation key: Gordon2026HITRAN2024

Full citation: I. E. Gordon, L. S. Rothman, R. J. Hargreaves, et al., "The HITRAN2024 molecular spectroscopic database", *J. Quant. Spectrosc. Radiat. Transfer* 353, 109807 (2026).

DOI / identifier: 10.1016/j.jqsrt.2026.109807 (as linked from https://hitran.org/docs/hitran-papers/).

Status: LOCATED (citation confirmed on HITRANonline; paper text not read).

Local file: none.

Primary claim supported: HITRAN2024 is the current HITRAN release. It is a secondary comparison source only.

Relevant equation/section/table/figure/page: —

Used by module/config: SPECTROSCOPY_SPEC.md §1.

Notes: —

---

## Terragni2025CIA (LOCATED)

Citation key: Terragni2025CIA

Full citation: J. Terragni, I. E. Gordon, A. M. Adkins, C. Boulet, A. Campargue, D. Chistikov, et al., "Collision induced absorption in HITRAN2024: Enhanced and improved data for atmospheric and planetary studies", *J. Quant. Spectrosc. Radiat. Transfer* 347, 109631 (2025).

DOI / identifier: 10.1016/j.jqsrt.2025.109631 (as linked from https://hitran.org/cia/).

Status: LOCATED.

Local file: none.

Primary claim supported: HITRAN's CIA section includes `CO2-CO2_2024.cia` (37 sets; listed whole-file limits 1–4500 cm^-1). Kept separate from line data.

Relevant equation/section/table/figure/page: HITRANonline CIA table.

Used by module/config: SPECTROSCOPY_SPEC.md §11 (not used computationally).

Notes: —

---

## RFMIsotopologueNotes (VERIFIED_TECHNICAL — secondary)

Citation key: RFMIsotopologueNotes

Full citation: RFM (Reference Forward Model) documentation, University of Oxford EODG, "RFM Handling of Isotopologues", https://eodg.atm.ox.ac.uk/RFM/rfm_iso.html (accessed 2026-09-23).

DOI / identifier: URL.

Status: VERIFIED_TECHNICAL as secondary documentation (raw HTML checked). Not HITRAN's own statement.

Local file: provenance record only.

Primary claim supported: in the 160-character record, CO2 isotopologues 10/11/12 (838/837/737) are coded '0'/'A'/'B' (not hexadecimal).

Relevant equation/section/table/figure/page: —

Used by module/config: `src/venus_rt/spectroscopy/hitran_par.py`, `co2_isotopologues.py`.

Notes: Confirm the codes against real HITEMP2024 records (SPECTROSCOPY_SPEC.md §12).

---

## HAPI_v1.3.0.0 (VERIFIED_TECHNICAL — format table only)

Citation key: HAPI_v1.3.0.0

Full citation: HITRAN team, HITRAN Application Programming Interface (HAPI) v1.3.0.0, `hapi.py`, https://github.com/hitranonline/hapi (MIT licence, "Copyright 2021 HITRAN team").

DOI / identifier: URL; file SHA-256 in provenance file.

Status: VERIFIED_TECHNICAL for the `HITRAN_FORMAT_160` field positions/widths (the HITRAN team's own machine-readable format). No code copied.

Local file: none (fetched to scratch only).

Primary claim supported: 160-character record field positions (SPECTROSCOPY_SPEC.md §4).

Relevant equation/section/table/figure/page: `HITRAN_FORMAT_160` dictionary.

Used by module/config: `src/venus_rt/spectroscopy/hitran_par.py` (positions only).

Second claim (added 2026-09-24, D055; VERIFIED_TECHNICAL): the `.par` isotopologue character decoding in HAPI's `.par` reader (same file, same SHA-256 `3b3a18a8…0cde0b20`, re-fetched 2026-09-24): `if line[start:end]=='0': return 10`, otherwise `int(...)`, and letters decode as `11+ord(c)-ord('A')` (comment: "convert letters to numbers: A->11, B->12"). Combined with HITRANonlineIsoMeta, this gives CO2 `0`→838, `A`→837, `B`→737. Read only; no code copied. Used by: `co2_isotopologues.PAR_ISOTOPOLOGUE_CHAR_TO_LOCAL_ID` (evidence only; the mapping itself is unchanged since T130).

Notes: The primary description of this format is the HITRAN 2004 database paper (https://hitran.org/media/refs/HITRAN-2004.pdf; per a search-result summary, its Table 2). It was downloaded but could not be read locally because no PDF renderer is installed, so it is UNVERIFIED here.

---

## Palmer1975H2SO4 (LOCATED)

Citation key: Palmer1975H2SO4

Full citation: K. F. Palmer and D. Williams, "Optical Constants of Sulfuric Acid; Application to the Clouds of Venus?", *Applied Optics*, Vol. 14, No. 1, pp. 208-219, 1975.

DOI / identifier: 10.1364/AO.14.000208

Status: LOCATED

Local file: none

Primary claim supported: Authoritative complex refractive index spectrum $\tilde{m}(\lambda) = n(\lambda) + i k(\lambda)$ for 75% (and 84.5%, 95.6%) by weight aqueous sulfuric acid solutions at 300 K across $0.36\ \mu\text{m} \le \lambda \le 25\ \mu\text{m}$ ($400\text{--}27,778\ \text{cm}^{-1}$).

Relevant equation/section/table/figure/page: Table 1 (75% H2SO4 optical constants $n, k$ vs wavenumber/wavelength).

Used by module/config: `src/venus_rt/aerosol/refractive_index.py`, `src/venus_rt/data/aerosol/` (DECISIONS.md D068, T260).

Notes: Nominal baseline optical constant spectrum adopted for Venus sulfuric acid aerosol and cloud droplets.

---

## Pollack1980VenusAerosols (LOCATED)

Citation key: Pollack1980VenusAerosols

Full citation: J. B. Pollack, O. B. Toon, R. C. Boese, et al., "Aerosol models of the clouds of Venus: A synthesis from Pioneer Venus data", *Journal of Geophysical Research: Space Physics*, Vol. 85, No. A13, pp. 8141-8150, 1980.

DOI / identifier: 10.1029/JA085iA13p08141

Status: LOCATED

Local file: none

Primary claim supported: Synthesis of Pioneer Venus particle size spectrometer (LCPS), nephelometer, and polarimeter observations into multimodal droplet distributions (Modes 1, 2, 3) and vertical cloud deck stratification.

Relevant equation/section/table/figure/page: Table 2 (modal size distribution parameters), Table 3 (vertical cloud deck boundaries and modal optical depths).

Used by module/config: `src/venus_rt/aerosol/size_distribution.py`, `stratification.py` (DECISIONS.md D068, T260).

Notes: Standard synthesis reference for Venus multimodal particle size distributions and deck boundaries.

---

## Esposito1983VenusClouds (LOCATED)

Citation key: Esposito1983VenusClouds

Full citation: L. W. Esposito, R. G. Knollenberg, M. Ya. Marov, O. B. Toon, and R. P. Turco, "The clouds and hazes of Venus", in *Venus*, D. M. Hunten, L. Colin, T. M. Donahue, and V. I. Moroz, Eds., University of Arizona Press, Tucson, AZ, 1983, pp. 484–564.

DOI / identifier: ISBN 0-8165-0788-0 (University of Arizona Press Space Science Series)

Status: LOCATED

Local file: none

Primary claim supported: Comprehensive review and standard reference for Venus cloud and haze microphysics, defining standard log-normal modal parameters for Mode 1 ($r_g=0.15\ \mu\text{m}, \sigma_g=1.45$), Mode 2 ($r_g=1.05\ \mu\text{m}, \sigma_g=1.21$), and Mode 3 ($r_g=3.65\ \mu\text{m}, \sigma_g=1.28$), along with 5-region vertical stratification (upper haze, upper cloud, middle cloud, lower cloud, sub-cloud haze).

Relevant equation/section/table/figure/page: Section 3, Table II (Modal particle characteristics), Figure 8 (Vertical optical depth and mode distribution).

Used by module/config: `src/venus_rt/aerosol/size_distribution.py`, `stratification.py` (DECISIONS.md D068, T260).

Notes: Canonical reference for Venus planetary atmosphere modeling and mission radiative transfer studies.

