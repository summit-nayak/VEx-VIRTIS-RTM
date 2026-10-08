# CO2 Line-by-Line Spectroscopy Specification — T130 conventions + T140 validated kernel

Frozen specification (T130, DECISIONS.md D052) for the CO2 line-by-line
absorption that later tasks (T140 onward) will implement. It plays the
same role for spectroscopy that THERMAL_RT_SPEC.md plays for thermal RT.

**Update (T140/D053):** the kernel specified here now exists and is validated for synthetic lines; see §15. The paragraph below describes T130 as it was.

**Scope of T130: specification and provenance only.** No production
absorption coefficient, opacity spectrum, line profile or `S(T)` code
exists yet, and nothing is wired into T100. The only executable pieces
are small helpers, each tested in `tests/spectroscopy/test_spectroscopy_spec_helpers.py`:
- unit conversions (`src/venus_rt/spectroscopy/units.py`);
- the isotopologue table and abundance algebra (`co2_isotopologues.py`);
- the 160-character record parser (`hitran_par.py`).

Web provenance (page hashes and verbatim excerpts, accessed 2026-09-23):
`literature/files/PROVENANCE_spectroscopy_web_sources_2026-09-23.md`.

Status markers follow CLAUDE.md §7: **EVIDENCE REQUIRED**, **SENSITIVITY
TEST REQUIRED**, **DATA_PENDING**.

---

## 1. Source databases

| Role | Database | Version / file | Coverage | Reference | Status |
| --- | --- | --- | --- | --- | --- |
| **PRIMARY line list** | HITEMP, CO2 (molecule 2) | HITEMP2024 CO2, single file `02_HITEMP2024.par.bz2` (6.0 GB) | 12 isotopologues, 326,260,084 transitions, 0–17,697 cm^-1 | Hargreaves, Gordon, Huang, Toon, Rothman, "Updating the carbon dioxide line list in HITEMP", JQSRT 333, 109324 (2025), doi:10.1016/j.jqsrt.2024.109324 | Metadata confirmed on https://hitran.org/hitemp/; paper text not accessed (HTTP 403) |
| Secondary comparison only | HITRAN (line-by-line) | HITRAN2024 | terrestrial-atmosphere line list | Gordon, Rothman, Hargreaves et al., "The HITRAN2024 molecular spectroscopic database", JQSRT 353, 109807 (2026), doi:10.1016/j.jqsrt.2026.109807 | Citation confirmed on https://hitran.org/docs/hitran-papers/ |
| Partition functions | TIPS2025 (HITRANonline files `q<global_id>.txt`, v3 per HITRANonline) | — | per isotopologue | Gamache, Vispoel, Tennyson, Yurchenko, Polyansky, Gordon et al., "Partition sums for molecules and their isotopologues for HITRAN2024", JQSRT 345, 109568 (2025), doi:10.1016/j.jqsrt.2025.109568 | Confirmed on https://hitran.org/supplementary/ |
| CIA (separate, later task) | HITRAN CIA | `CO2-CO2_2024.cia` (37 sets) | 1–4,500 cm^-1 (whole-file limits, as listed) | Terragni, Gordon, Adkins, Boulet, Campargue, Chistikov et al., "Collision induced absorption in HITRAN2024…", JQSRT 347, 109631 (2025), doi:10.1016/j.jqsrt.2025.109631 | Confirmed on https://hitran.org/cia/; **not used** (§11) |

**HITEMP2010 is NOT the production baseline.** HITEMP2024 and HITRAN2024
are never merged. HITRAN2024 is used only for secondary comparisons
under otherwise identical conditions (CLAUDE.md §10).

Why HITEMP is primary: HITEMP is designed for high temperatures and
contains many more weak and hot-band transitions than HITRAN, which is
tuned for the terrestrial atmosphere. The Venus lower atmosphere
(~700 K) populates such states. That HITEMP is materially more complete
*in the 8000–10500 cm^-1 window at Venus temperatures* is an
expectation, not yet demonstrated — **EVIDENCE REQUIRED** by a later
HITEMP-vs-HITRAN comparison.

## 2. Spectral region

| Item | Frozen value |
| --- | --- |
| Native coordinate | spectroscopic (vacuum) wavenumber `nu`, **cm^-1** |
| Initial implementation/validation window | **8000–10500 cm^-1** (= 1.25–0.952 µm) |
| Reference points | 1.0 µm = 10000 cm^-1; 1.02 µm = 9803.92 cm^-1; 1.10 µm = 9090.91 cm^-1; 1.18 µm = 8474.58 cm^-1; 1.2 µm = 8333.33 cm^-1 |
| Conversion | `lambda_um = 1e4 / nu_cm` (`units.wavenumber_cm_inv_to_wavelength_um`); vacuum wavelengths only |
| Line inclusion | every line whose centre lies within `[nu_min − W, nu_max + W]`, where `W` is the computational wing cutoff (§10). Lines just outside the window still contribute wings inside it. |
| Initial reference miniset (DATA_PENDING, §12) | extraction interval 9700–9900 cm^-1, around the 9790–9820 cm^-1 evaluation interval that contains 1.02 µm |

The full 6 GB file is not downloaded or processed for the initial
validation; only range extractions are.

## 3. Isotopologues

All 12 HITEMP2024 CO2 isotopologues are carried in the architecture
(`co2_isotopologues.CO2_ISOTOPOLOGUES`), transcribed from
https://hitran.org/docs/iso-meta/. Isotopologue identity is never
discarded: every parsed record keeps `iso_char` and `local_iso_id`.

| Local ID | `.par` char | AFGL | Formula | Global ID | I_a (terrestrial) | M (g/mol) | Q(296 K) listed | TIPS file |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 1 | `1` | 626 | 12C16O2 | 7 | 9.84204e-1 | 43.989830 | 2.8609e2 | q7.txt |
| 2 | `2` | 636 | 13C16O2 | 8 | 1.10574e-2 | 44.993185 | 5.7664e2 | q8.txt |
| 3 | `3` | 628 | 16O12C18O | 9 | 3.94707e-3 | 45.994076 | 6.0781e2 | q9.txt |
| 4 | `4` | 627 | 16O12C17O | 10 | 7.33989e-4 | 44.994045 | 3.5426e3 | q10.txt |
| 5 | `5` | 638 | 16O13C18O | 11 | 4.43446e-5 | 46.997431 | 1.2255e3 | q11.txt |
| 6 | `6` | 637 | 16O13C17O | 12 | 8.24623e-6 | 45.997400 | 7.1413e3 | q12.txt |
| 7 | `7` | 828 | 12C18O2 | 13 | 3.95734e-6 | 47.998320 | 3.2342e2 | q13.txt |
| 8 | `8` | 827 | 17O12C18O | 14 | 1.47180e-6 | 46.998291 | 3.7666e3 | q14.txt |
| 9 | `9` | 727 | 12C17O2 | 121 | 1.36847e-7 | 45.998262 | 1.0972e4 | q121.txt |
| 10 | `0` | 838 | 13C18O2 | 15 | 4.44600e-8 | 49.001675 | 6.5224e2 | q15.txt |
| 11 | `A` | 837 | 18O13C17O | 120 | 1.65354e-8 | 48.001646 | 7.5950e3 | q120.txt |
| 12 | `B` | 737 | 13C17O2 | 122 | 1.53745e-9 | 47.001618 | 2.2120e4 | q122.txt |

Notes:
- **Isotopologue codes — VERIFIED 2026-09-24 (D055).** The one-character codes `0`/`A`/`B` for local IDs 10/11/12 (not hexadecimal), i.e. `0`→838, `A`→837, `B`→737, are confirmed by HITRAN-team sources (accessed 2026-09-24; hashes in `literature/files/PROVENANCE_spectroscopy_web_sources_2026-09-23.md`). HITRANonline iso-meta (`HITRANonlineIsoMeta`) lists local ID "0" for 838 and 11/12 for 837/737. HAPI v1.3.0.0's `.par` reader (`HAPI_v1.3.0.0`) decodes `'0'`→10 and `'A'`/`'B'`→11/12. The secondary RFM notes agree and are now corroboration only. All twelve codes occur in the real HITEMP2024 extract (§17.2). *History: until D055 this row read "secondary documentation (RFM) — EVIDENCE REQUIRED".* Verification of the mapping authorizes nothing by itself: using 838/837/737 in a production calculation remains a separate task decision (T160).
- **Abundances are not renormalized.** The listed abundances (6 significant figures) sum to 1.00000068, which is within the rounding of the leading entry.
- **Q(296 K) above is for identification only.** `S(T)` scaling must take Q(296 K) from the TIPS file, never from this rounded column.
- **First validation isotopologue: 626** (`PRIMARY_VALIDATION_ISOTOPOLOGUE_AFGL = "626"`), a single-isotopologue case that keeps the T140 oracle tests simple. The production path must handle all 12.

## 4. Native `.par` fields and units

HITRAN2004+ 160-character record. Positions come from HAPI's
`HITRAN_FORMAT_160` (a reference only, no code copied); units come from
https://hitran.org/docs/definitions-and-units/. Parser:
`src/venus_rt/spectroscopy/hitran_par.py`, which never rescales or reinterprets a unit.

| Cols | Fortran | Field | Symbol | Native unit | Used by first kernel |
| --- | --- | --- | --- | --- | --- |
| 1–2 | I2 | molecule ID | — | — (CO2 = 2) | yes (must be 2) |
| 3 | A1 | isotopologue | — | char (§3) | yes |
| 4–15 | F12.6 | line position | `nu0` | cm^-1 (vacuum) | yes |
| 16–25 | E10.3 | intensity at 296 K | `S_ref` | cm^-1/(molecule cm^-2) = cm molecule^-1; **abundance-weighted** | yes |
| 26–35 | E10.3 | Einstein A | `A` | s^-1 | parsed; not needed for S(T) |
| 36–40 | F5.4 | air-broadened HWHM | `gamma_air` | cm^-1 atm^-1 at 296 K | only for non-CO2 background (§8) |
| 41–45 | F5.3 | self-broadened HWHM | `gamma_self` | cm^-1 atm^-1 at 296 K | yes |
| 46–55 | F10.4 | lower-state energy | `E''` | cm^-1 | yes |
| 56–59 | F4.2 | T exponent of `gamma_air` | `n_air` | dimensionless | yes (§8 baseline approximation) |
| 60–67 | F8.6 | air pressure shift | `delta_air` | cm^-1 atm^-1 at 296 K | **not applied** in baseline (§9) |
| 68–127 | 4×A15 | global/local quanta | — | text | kept, not interpreted |
| 128–133 | 6I1 | uncertainty indices | — | text | kept |
| 134–145 | 6I2 | reference indices | — | text | kept |
| 146 | A1 | line-mixing flag | — | text | kept; line mixing not modelled (§13) |
| 147–153 | F7.1 | upper-state weight | `g'` | — | parsed |
| 154–160 | F7.1 | lower-state weight | `g''` | — | parsed |

The 160-character record has **no `n_self` and no `delta_self`**.

**`E'' = -1` flag.** HITRAN documents that HITRAN2012 and earlier used
`E'' = -1` to flag unknown lower-state energies. Policy: any line with
`E'' < 0` is REJECTED at temperature-scaling time with an explicit
error. Such lines are never scaled silently or dropped silently.
Whether HITEMP2024 CO2 contains any: **EVIDENCE REQUIRED** on
acquisition.

**No line-intensity pruning in reference mode.** Every line in the
extraction interval is used (CLAUDE.md §4). Any threshold is a later,
benchmarked acceleration.

## 5. Constants and unit conventions

| Quantity | Value | Source / derivation |
| --- | --- | --- |
| h, c, k_B | 6.62607015e-34 J s, 299792458 m s^-1, 1.380649e-23 J K^-1 | exact SI (`venus_rt.physics.constants`; BIPM-verified 2026-09-23) |
| N_A | 6.02214076e23 mol^-1 | exact SI (added by T130; BIPM-verified) |
| `c2 = h c / k_B` | **1.4387768775039337 cm K** (= 0.014387768775039337 m K) | `units.SECOND_RADIATION_CONSTANT_CM_K`, derived from exact constants, identical to T120's `planck._HC_OVER_K` × 100 |
| HITRAN-page c2 | 1.4387769 cm K | rounded; relative difference 1.6e-8; recorded as `HITRAN_DOCUMENTED_C2_CM_K`, **never used** |
| HITRAN-page N_A | 6.02214129e23 | superseded CODATA-2010 value; **not used** (8.8e-8 mass difference) |
| 1 atm | 101325 Pa exactly | `units.PASCAL_PER_ATMOSPHERE`; **1 bar = 1e5 Pa is a different unit** and is never treated as atm |
| T_ref, p_ref | 296 K, 1 atm | HITRAN reference conditions |
| Molecular mass | `m = M[g/mol] × 1e-3 / N_A` kg | `units.molecular_mass_kg`. The molar-mass constant is no longer exactly 1e-3 kg/mol after the 2019 SI revision; the tiny deviation is neglected. |

Using the exact `c2` instead of HITRAN's rounded value changes
`exp[-c2 E'' (1/T - 1/T_ref)]` by a relative
`1.6e-8 × c2 E'' |1/T - 1/T_ref|`. For `E'' = 1e4 cm^-1` and T = 735 K
this is ~5e-7: negligible, but the exact value is used for consistency
with T120.

## 6. Line intensity: temperature scaling and isotopic abundance

### 6.1 Temperature scaling (HITRAN expression, frozen)

    S(T) = S_ref · [Q(T_ref)/Q(T)] · exp[-c2 E'' (1/T - 1/T_ref)]
                 · [1 - exp(-c2 nu0 / T)] / [1 - exp(-c2 nu0 / T_ref)]

with `T_ref = 296 K`, `nu0` and `E''` in cm^-1, T in K, and `c2` as in
§5. `Q` is the isotopologue-specific TIPS2025 partition sum. The
stimulated-emission factors must be evaluated with `expm1`
(`-expm1(-c2 nu0/T)`) as in T120. Implemented and validated in **T140,
not T130**.

### 6.2 Partition functions (TIPS2025)

| Item | Frozen policy |
| --- | --- |
| Source/version | TIPS2025 (v3) files `q<global_id>.txt` from HITRANonline (§1) |
| Isotopologue-specific | yes: `Q_iso(T)`, one file per isotopologue (§3 table) |
| Independent approximate Q | **forbidden** in production (no rigid-rotor/harmonic approximations) |
| Tabulation (verified for 626 only) | `q7.txt`: T = 1…5000 K, 1 K steps, 5000 rows, Q(296) = 286.094. SHA-256 `ad1c625e…c0d480` (provenance file). Other isotopologues: range **EVIDENCE REQUIRED** on acquisition. |
| Interpolation | baseline: linear in T between adjacent 1 K nodes. T140 must quantify the interpolation error against a higher-order interpolant (**SENSITIVITY TEST REQUIRED**). |
| Outside tabulated range | **error**, never extrapolated |
| Q(T_ref) | taken from the same TIPS file at 296 K (a tabulated node), never from the rounded metadata column |
| Consistency with HITEMP2024 `S_ref` | whether HITEMP2024 CO2 intensities were generated with Q(296) values consistent with TIPS2025 is **EVIDENCE REQUIRED** (paper not accessed) |

### 6.3 Isotopic-abundance semantics (critical)

HITRAN/HITEMP `S_ref` is weighted by the **terrestrial** isotopic
abundance `I_a` of its isotopologue. HITRAN's own documentation says:
"For applications that do not assume this isotope mixture, for example
studies of other planetary atmospheres, this weighting should be
renormalized by the user."

| Mode | Definition | Number density to pair with |
| --- | --- | --- |
| **A. database-native** | `S_ref` used unchanged | `n_CO2`, the TOTAL CO2 number density (all isotopologues) |
| **B. planetary-renormalized** | `S_planet = S_ref × a_planet / I_a` (`co2_isotopologues.renormalized_line_intensity`, no defaults) | still `n_CO2` total; `a_planet` = isotopologue fraction of all CO2 molecules, explicitly supplied |

Equivalently, in mode B `alpha = Σ_iso n_iso Σ_lines (S_ref / I_a) φ`
with `n_iso = a_planet n_CO2`.

- **No Venus isotope ratios are applied** anywhere yet, and terrestrial abundances are never assumed to be Venus abundances.
- Until a later task supplies sourced Venus values, mode A is the only mode used, and every run must record which mode it used.

## 7. Doppler (Gaussian) broadening

| Item | Frozen convention |
| --- | --- |
| **Stored width parameter** | Gaussian **standard deviation** `sigma_G` (cm^-1) |
| Definition | `sigma_G = (nu0 / c) · sqrt(k_B T / m)`, `m = M_iso × 1e-3 / N_A` (§5), with `c` in m/s and `sqrt(k_B T/m)` in m/s, so `sigma_G` is in the unit of `nu0` (cm^-1) |
| HWHM (derived, reporting only) | `alpha_D = sigma_G · sqrt(2 ln 2)` ≈ 1.1774 sigma_G; equals HITRAN's `(nu/c) sqrt(2 N_A k T ln2 / M)` with M in **kg/mol** |
| FWHM | `2 alpha_D` |
| Mass | isotopologue-specific `M_iso` from §3; never a mean CO2 mass |
| Line centre used | `nu0` (the pressure shift is omitted, §9) |

`sigma_G` and `alpha_D` must never be mixed. Only `sigma_G` enters the
Voigt formula (§10). HITRAN writes "M molar mass in grams"; SI
consistency requires kg/mol in the square root, which is why the
convention above uses the per-molecule mass `m`.

## 8. Pressure (Lorentz) broadening — BASELINE only

HITRAN (definitions page), with p and p_self in atm:

    gamma_L(T, p) = (T_ref/T)^{n_air} · [ gamma_air · (p − p_CO2) + gamma_self · p_CO2 ]

- **Stored width parameter:** Lorentz **HWHM** `gamma_L` (cm^-1).
- **Pure CO2:** `p_CO2 = p` gives `gamma_L = (T_ref/T)^{n_air} · gamma_self · p`.
- **Non-CO2 background:** `gamma_air` is used ONLY for the non-CO2 partial pressure `p − p_CO2`, if present. "Air" (N2/O2) broadening is **not** Venus N2 broadening (**EVIDENCE REQUIRED** before use).
- **Pressure units:** convert with `units.pressure_pa_to_atm` (101325 Pa/atm). **Never bar.**
- **BASELINE LIMITATION (explicit):** HITEMP's 160-character format has no `n_self`. The baseline therefore applies `n_air` to the self width, following HITRAN's stated default ("In the absence of other data, the coefficient of temperature dependence of the self-broadened half width has been assumed to be equal to that of the air-broadened half width"). This is a documented approximation, **not** validated Venus high-pressure CO2 self-broadening (**SENSITIVITY TEST REQUIRED**).
- **Linear pressure scaling** of `gamma_L` up to Venus surface pressures is itself part of the independent-line baseline (§13).

## 9. Pressure shift — frozen policy

HITRAN: `nu* = nu0 + delta(p_ref) · p`. HITEMP's 160-character record
provides only `delta_air`; no CO2-self shift is available.

**Frozen baseline: `nu_center = nu0` (NO pressure shift).**
- `delta_air` is NOT applied to CO2-self broadened lines.
- In the baseline it is also not applied to any non-CO2 background fraction.
- T140 validation uses `nu_center = nu0`.
- Applying `delta_air × (p − p_CO2)` to a foreign-gas fraction would be a later, explicitly flagged option, disabled by default, and applicable only with evidence that "air" shifts represent the actual background gas.
- The omitted CO2-self shift is a known model-form limitation (**SENSITIVITY TEST REQUIRED**).

## 10. Line shape, cross section, absorption coefficient, optical depth

### 10.1 Normalized Voigt profile (frozen)

    phi_V(nu) = Re[ w(z) ] / ( sigma_G · sqrt(2π) ),
    z = [ (nu − nu_center) + i · gamma_L ] / ( sigma_G · sqrt(2) ),

where `w` is the Faddeeva function, implemented with
`scipy.special.wofz`. `sigma_G` is the Gaussian standard deviation (§7)
and `gamma_L` the Lorentz HWHM (§8), both in cm^-1, so `phi_V` is in cm
(per cm^-1).

- **Normalization:** `∫ phi_V dnu = 1` over (−∞, ∞).
- **Limits (T140 oracles):** `gamma_L → 0` gives `exp(−x²/(2 sigma_G²)) / (sigma_G sqrt(2π))`; `sigma_G → 0` gives `gamma_L / (π (x² + gamma_L²))`.
- **No pseudo-Voigt approximation** in the reference kernel. T130 does not implement the profile.

### 10.2 Units chain (native cm^-1 representation)

| Quantity | Formula | Unit | Dimensional derivation |
| --- | --- | --- | --- |
| `S(T)` | §6 | cm^-1/(molecule cm^-2) | = cm molecule^-1 |
| `phi_V` | §10.1 | cm | (cm^-1)^-1 |
| line cross section | `sigma_line(nu) = S(T) · phi_V(nu)` | **cm^2 molecule^-1** | (cm molecule^-1)(cm) |
| total cross section | `sigma(nu) = Σ_lines sigma_line(nu)` | cm^2 molecule^-1 | |
| number density | `n_CO2 = p_CO2 / (k_B T) × 1e-6` (ideal gas, Pa, K) | molecule cm^-3 | `units.ideal_gas_number_density_per_cm3` |
| absorption coefficient | `alpha(nu) = n_CO2 · sigma(nu)` | **cm^-1** | (molecule cm^-3)(cm^2 molecule^-1) |
| SI boundary for T100 | `alpha_m_inv = 100 × alpha_cm_inv` | m^-1 | `units.absorption_coefficient_cm_inv_to_m_inv` |
| layer optical depth | `delta_tau(nu) = ∫_layer alpha(nu, s) ds`; homogeneous: `alpha_m_inv × path_m` (= `alpha_cm_inv × path_cm`) | dimensionless | |

**Primary future invariant (T140):** `∫ sigma_line dnu = S(T)` (the
integrated line cross section equals the line intensity), up to the
wing truncation quantified in §10.3.

SI metres enter only at the single explicit boundary
(`alpha_cm → alpha_m`, or `sigma_cm2 → sigma_m2` via
`units.cross_section_cm2_to_m2`). No formula mixes cm and m internally.
Layer thicknesses for Venus are NOT chosen here.

Ideal-gas number density is a baseline assumption. Its adequacy at
near-surface Venus conditions is **EVIDENCE REQUIRED**.

### 10.3 Line-wing cutoff policy (frozen)

Three distinct concepts, never conflated:

| | Concept | T130/T140 status |
| --- | --- | --- |
| A | **Mathematical Voigt profile**, with unbounded Lorentzian `~1/x²` wings | the definition in §10.1 |
| B | **Computational evaluation window**: `phi_V` evaluated only for `|nu − nu_center| <= W`, zero outside; no renormalization, no pedestal subtraction | `W` = `wing_cutoff_cm_inv`, a **mandatory, explicitly configured** parameter with no default value |
| C | **Physical far-wing model** (sub-/super-Lorentzian chi factors, line mixing, continuum) | **not implemented; not implied by B** |

- **Truncation is not a far-wing model.** A finite `W` is a numerical truncation of A, never a statement about Venus far-wing physics.
- **No Venus value is frozen.** No specific `W` (25, 100, 500 cm^-1, …) is designated "the Venus value".
- **Convergence (T140):** integrated area and band-integrated `alpha` must be shown to converge as `W` increases over several sufficiently wide values. For a pure Lorentzian the retained fraction is exactly `(2/π) arctan(W / gamma_L)`, an analytic oracle for the truncation error.
- Every run records `W`.

## 11. CIA / continuum separation

- Collision-induced absorption (CIA) and any far-wing or dimer continuum are **separate physics**, kept outside the discrete line list.
- They are never folded into line wings, and never obtained by extending the §10.3-B cutoff.
- HITRAN provides a separate `CO2-CO2_2024.cia` dataset (Terragni et al. 2025). Its HITRANonline listing gives whole-file limits of 1–4500 cm^-1, which do **not** include the 8000–10500 cm^-1 window.
- Whether any CO2-CO2 CIA or continuum data are relevant to the Venus 1 µm windows is left to the dedicated continuum task (CLAUDE.md §3 stage 9, **EXTERNAL RESEARCH REQUIRED**). T130 makes no claim either way.

## 12. Reference data acquisition status

| Item | Status | Details |
| --- | --- | --- |
| HITEMP2024 CO2 miniset | **RESOLVED by T150 (§17): LOCAL_DATA_AVAILABLE / REDISTRIBUTION_NOT_CLEARED** (row text below kept as the historical T130 request) | HITEMP downloads require a signed-in HITRANonline account, which is not available to autonomous work (CLAUDE.md §33, credentials). Frozen request: download `02_HITEMP2024.par.bz2` from https://hitran.org/hitemp/, then run HITEMP's documented tool `python hitemp_bz2_extract.py 02_HITEMP2024.par.bz2 9700 9900`. Target location `data/raw/spectroscopy/hitemp2024_co2/`, placed under supervision (guardrail: `data/raw/` is write-protected for the agent). Record: source URL, original filename, exact command/range, SHA-256 of both the `.bz2` and the extract (in `data/RAW_MANIFEST.sha256`), access date, database version, and a DATASET_REGISTRY.md row. Confirm the `0`/`A`/`B` isotopologue codes and any `E'' < 0` lines. No undocumented substitute source is used. |
| TIPS2025 q7.txt (626) | fetched to scratch, **not committed**; **superseded by T150 (§17):** the TIPS 2026 v1p0 Python package is held locally (LOCAL_DATA_AVAILABLE / REDISTRIBUTION_NOT_CLEARED); its 626 Q(296) = 286.093949 agrees with the q7.txt value 286.094 recorded here | SHA-256 `ad1c625eea7377331b829fcf51e1aa68dfa4a84f0c7c8f7b324b516535c0d480`, 1–5000 K. Awaiting supervised placement at `data/raw/spectroscopy/tips2025/` plus review of HITRANonline data-redistribution terms (THIRD_PARTY_NOTICES.md). The other 11 files have not been fetched. |
| Parser fixture | done | `tests/spectroscopy/fixtures/synthetic_co2_hitran160.par`: 5 SYNTHETIC records, SHA-256 `7a5290e4…83c9c`, no database content |

## 13. Known Venus limitations of the baseline (prominent)

**A simple independent-line Voigt model is NOT expected to be
sufficient for the Venus lower atmosphere.** T130/T140 establish only
line-by-line numerical machinery. A Voigt result is never evidence of
Venus spectroscopic fidelity.

| Limitation | Consequence | Later work |
| --- | --- | --- |
| No line mixing (the line-mixing flag is parsed but ignored) | wrong band shapes at high pressure where lines overlap | CO2 line-mixing treatment (e.g. the separately distributed CO2 line-mixing database listed on HITRANonline's supplementary page), a later task |
| Voigt only (no speed dependence or Dicke narrowing) | profile-shape error | non-Voigt profiles if evidence requires |
| Lorentzian far wings | expected to misrepresent CO2 far wings (literature evidence to be recorded: **EVIDENCE REQUIRED**) | sub-/super-Lorentzian far-wing (chi-factor) model, a separate task |
| No continuum/dimer, no CIA | missing absorption in windows | CLAUDE.md §3 stage 9 |
| `n_air` used for self-broadening T-dependence; `gamma_self` from a 296 K, 1 atm reference, scaled linearly in p | width error at Venus lower-atmosphere T and p (magnitude unquantified) | SENSITIVITY TEST REQUIRED |
| No CO2-self pressure shift | line-centre error growing with p | SENSITIVITY TEST REQUIRED |
| Ideal-gas number density | density error near the surface | EVIDENCE REQUIRED |
| Terrestrial isotope ratios (mode A) | isotopologue band strengths not Venus-specific | mode B with sourced Venus ratios, a later task |
| LTE assumed | — | tracked in CLAUDE.md §7 |

## 14. Next task after T130 — DONE as T140

T140 (DECISIONS.md D053) implemented and validated the kernel specified
here; see §15. No T130 convention was changed.

## 15. T140 — validated independent-line Voigt kernel (DECISIONS.md D053)

### 15.1 Modules (`src/venus_rt/spectroscopy/`)

| Module | Public API | Implements |
| --- | --- | --- |
| `partition_function.py` | `PartitionFunctionTable(temperature_grid_k, q_values)`, `.q(T)` | §6.2: immutable table; strictly increasing T > 0, Q > 0; linear interpolation; out-of-range raises `ValueError` (never extrapolated) |
| `line_intensity.py` | `line_intensity_ratio`, `line_intensity_at_temperature`, `abundance_scale`, mode constants | §6.1 in the log domain for r = S/S_ref, with `L(x) = ln(1−e^−x)` via `log(−expm1(−x))` (x ≤ ln 2) or `log1p(−e^−x)`; underflow gives exactly 0.0, never NaN; `E'' < 0` rejected. §6.3 modes: native = 1, renormalized = a_planet/I_a (required, no default) |
| `broadening.py` | `doppler_sigma_cm_inv`, `doppler_hwhm_from_sigma`, `lorentz_hwhm_cm_inv`, `GAUSSIAN_HWHM_PER_SIGMA` | §7 (sigma_G stored; isotopologue mass; exact N_A) and §8 (baseline, n_air on both terms, Pa → atm explicit, `0 <= p_co2 <= p_total`) |
| `voigt.py` | `voigt_profile(nu, nu_center, sigma_G, gamma_L)` | §10.1 via `scipy.special.wofz`; untruncated; never clipped (negative or non-finite raises) |
| `absorption.py` | `SpectralLine`, `spectral_line_from_par_record`, `LineState`, `line_state`, `validate_wavenumber_grid`, `line_cross_section`, `line_set_cross_section`, `absorption_coefficient_cm_inv`, `optical_depth_from_alpha_cm_inv`, `optical_depth_from_alpha_m_inv`, `PRESSURE_SHIFT_POLICY` | §9 (nu_center = nu0, `pressure_shift_applied=False`), §10.2-§10.3 (mandatory keyword-only W, no renormalization, per-line cutoff slices so no (n_lines, n_grid) array); independent-line superposition, **no line mixing** |

The number density uses the existing T130 helper
`units.ideal_gas_number_density_per_cm3`. Grids must be 1-D, finite,
> 0 and strictly increasing; they are never sorted implicitly. The
modules import nothing from Venus profiles, T100/T110/T120, the Korkin
stack or ARTS (AST-tested).

**Oracles:** `src/venus_rt/validation/spectroscopy_oracle.py`, which
imports no `venus_rt` code:
- 50-digit `decimal` routines for linear Q interpolation, S(T)/S_ref (direct, not log-domain), sigma_G, gamma_L and n;
- a numerical Gaussian⊗Lorentzian convolution (`scipy.integrate.quad`) for the Voigt profile, independent of `wofz`.

### 15.2 Validation record

Run: `results/runs/T140_co2_voigt_kernel_validation_20260923T122023Z/`
(PASS). Tests: `tests/spectroscopy/test_co2_voigt_kernel.py` (102 tests).
Inputs are synthetic only: the T130 fixture lines plus hand-specified
626 lines, and a synthetic Q(T) = 1 + 0.9T + 2e-4T² + 5√T that is NOT a
real partition function. **No HITEMP or TIPS data was used or required.**

| Check | Result (tolerance) |
| --- | --- |
| Q interpolation: nodes, midpoints, linear-Q exactness, out-of-range | exact; rejected |
| Q interpolation error, nonlinear synthetic Q, max rel at midpoints for h = 1/2/5/10/25 K | 7.3e-7 / 2.9e-6 / 1.7e-5 / 6.4e-5 / 3.2e-4 (a numerical-interpolation error, reported separately; within the rigorous `h²/8·max|Q''|` bound; exactly `c h²/4` for a quadratic Q) |
| S(T)/S_ref vs 50-digit oracle, 504 points (T 100–3000 K, nu0 500–10500 cm^-1, E'' 0–10000 cm^-1) | max rel 1.5e-14; max rel/(1+|a|+|ln r|) = 1.8e-16 (≤ 1e-14·cond) |
| S(T_ref) = S_ref | exact (0.0) |
| sigma_G vs oracle (626, 838; 100–3000 K) | 2.2e-16 (≤ 1e-14); sigma_G(626, 9803.92 cm^-1, 735 K) = 0.0121888784 cm^-1; 838/626 = sqrt(M626/M838) |
| gamma_L vs oracle; limits A–E (zero p, pure CO2, no CO2, doubling, (296/T)^n_air) | 2.2e-16; all exact |
| Voigt vs convolution oracle (Gaussian-dominated, comparable, Lorentz-dominated; centre to 100 widths) | max rel 1.6e-15, max abs 2.1e-14 cm (≤ 1e-9) |
| Gaussian limit (gamma_L = 0) | 2.2e-14 (≤ 1e-13) |
| Lorentz-dominated diagnostic (sigma/gamma = 1e-3) | deviation from the pure Lorentzian ≤ 1.0e-6, the expected O((sigma/gamma)²) |
| Untruncated area − 1 (3 regimes, centred at 0) | ≤ 4.4e-16 |
| ∫sigma_line dnu / S(T) − 1 (5 T/p cases, line at 9803.92 cm^-1) | ≤ 7.3e-11 (≤ 1e-10); see precision note below |
| Wing-cutoff convergence (W = 1…1000 × (sigma_G + gamma_L)) | missing area decreases monotonically (e.g. 735 K, 1 atm: 0.44 → 5.1e-4), matching the Lorentzian tail 2γ/(πW) to within 1% at W = 1000 widths; never renormalized |
| Grid convergence (fixed W = 50 widths; trapezoid vs quadrature of the same truncated line) | second order (observed 2.00–2.02 once the core is resolved; 4.0e-10 at 4097 points); the cutoff error (1.0e-2) is reported separately |
| Number density vs oracle | 3.3e-16 |
| alpha SI boundary | exact factor 100 |
| tau cm-route vs m-route | 1.7e-16 (≤ 1e-15) |
| Abundance double-count negative control | wrong/correct = a_planet = 0.9 exactly (detected) |
| Single-line end-to-end oracle (Q, S, sigma_G, gamma_L, n, sigma_line, tau) | ≤ 8.9e-16 |
| Line set (8 lines): superposition / permutation / duplicate / 4 lines outside every cutoff | 0.0 / 1.2e-16 / 5.9e-17 / exactly 0 |
| T100 bridge (3 synthetic layers, `delta_tau[layer, spectral]`, T120 Planck source in cm^-1) | shapes correct, finite, non-negative. Software bridge only. |
| Mutation check (not part of the suite): HWHM stored as sigma, n_air on the air term only, bar as atm, wrong Voigt normalization, FWHM as HWHM, dropped stimulated-emission denominator, HITRAN-rounded c2, asymmetric cutoff, spurious shift | each detected (1–25 failing tests) |

**Precision note (a numerical finding, not a defect).** The −7.3e-11
area error of the pure-Doppler case comes from evaluating a very narrow
line (sigma_G ≈ 7e-3 cm^-1) on an ABSOLUTE wavenumber coordinate near
9804 cm^-1. Double-precision rounding of nu (≈ eps·nu ≈ 2e-12 cm^-1)
is ~3e-10 of sigma_G. The same line centred at 0 integrates to
2.2e-16. This floor applies to any float64 evaluation on absolute cm^-1
grids and is far below every physical uncertainty. It is recorded here,
not hidden.

### 15.3 Scope (repeated prominently)

**Passing T140 does NOT mean the independent-line Voigt profile is
sufficient for Venus.** T140 validates spectroscopy NUMERICS for
synthetic lines only. It does not validate:
- line mixing (absent);
- high-pressure non-Voigt behaviour;
- CO2 far-wing physics;
- continuum;
- CIA;
- dense-gas (non-ideal) corrections;
- any HITEMP2024 content;
- Venus isotope ratios.

Permitted claim (verbatim): "The independent-line CO2 spectroscopy
kernel reproduces the specified temperature-scaled line intensity,
Doppler/Lorentz widths, normalized Voigt profile, integrated line
strength, absorption coefficient, and homogeneous-path optical depth for
synthetic/frozen test cases to numerical precision."

## 16. Next spectroscopy task after T140 — DONE as T150 (§17, D054)

**T150 — HITEMP2024/TIPS2025 miniset ingestion and narrow-window
cross-section.** This is blocked on the T130 DATA_PENDING items (§12:
supervised HITEMP extraction with a HITRANonline login, placement of the
TIPS2025 files, and review of HITRAN redistribution terms). Once those
are resolved, T150 would:
- parse the 9700–9900 cm^-1 extract with `hitran_par`;
- confirm the `0`/`A`/`B` codes and whether any `E'' < 0` lines exist;
- build TIPS2025 `PartitionFunctionTable`s;
- compute 626 and all-isotopologue cross sections in the 9790–9820 cm^-1 interval with documented W convergence;
- test the linear-interpolation error on the real 1 K TIPS grid.

## 17. T150 — real HITEMP2024 + TIPS CO2-626 ingestion (DECISIONS.md D054)

**Data status: LOCAL_DATA_AVAILABLE / REDISTRIBUTION_NOT_CLEARED.** **Location corrected
2026-09-24 (D055):** the raw vendor archives now live in the protected raw store
`data/raw/spectroscopy/{hitemp2024_co2,tips2025}/` (→ `/mnt/d/venus-rt/raw-data/…`) and are
covered by `data/RAW_MANIFEST.sha256`. **Processed location canonicalized 2026-09-24 (D056):** the
miniset and TIPS extracts are at `data/processed/spectroscopy/{hitemp2024_co2,tips2025}/`
(→ `/mnt/d/venus-rt/processed-data/…`). The retired tree `/mnt/d/venus-rt/data/processed/…` was
deleted after verification. The original T150 wording follows (historical; its paths are retired): the vendor
files live outside the repository (`/mnt/d/venus-rt/data/{raw,processed}/spectroscopy/`);
nothing from them (records, pickles, Q tables) is committed. Hashes: DATASET_REGISTRY.md.
This supersedes the §12 DATA_PENDING rows for the HITEMP miniset and for TIPS (now the
`TIPS_2026_v1p0_py.zip` Version-v3 supplementary Python package, not individual `q*.txt`
files; scientific reference unchanged, Gamache et al. 2025).

### 17.1 New modules

| Module | API | Notes |
| --- | --- | --- |
| `tips_loader.py` | `restricted_tips_unpickle`, `load_tips_molecule_metadata`, `load_tips_partition_table`, `tips_partition_table_from_mapping`, `TIPS_ALLOWED_PICKLE_GLOBALS` | Restricted unpickler: only `numpy._core.multiarray.scalar` and `numpy.dtype` (the only globals in the vendor pickles). Validates root dict, key present, numeric T/Q, finite, T > 0, Q > 0, no duplicate T; orders T ascending; returns the T140 `PartitionFunctionTable` (no extrapolation). The vendor `TIPS_2026_v1p0.py` is never executed or copied. |
| `hitemp_ingest.py` | `iter_raw_records`, `stream_par_records`, `stream_spectral_lines`, `audit_par_file`, `cross_section_from_lines` | Streaming around the frozen T130 parser (pre-filter slices use `HITRAN_160_FIELDS`; every selected record is parsed by `parse_par_record`). Anomalies are counted or raised, never skipped; no intensity threshold. `cross_section_from_lines` materializes `LineState`s per chunk and adds lines in iteration order (bitwise chunk-invariant). |
| `absorption.py` (addition only) | `accumulate_line_set_cross_section` | In-place accumulation with the unchanged T140 per-line truncation; no renormalization. No T140 function or convention changed. |

### 17.2 Real-data findings

- **Miniset audit:** 1,961,360 records, all molecule 2, ν 9700.0–9900.0 cm^-1 nondecreasing; **zero** record-length anomalies, parser failures, non-finite fields, S_ref ≤ 0, E'' < 0 (so the §4 `E'' = -1` policy is never triggered here), negative widths, non-finite n_air, or T140-domain violations. Therefore no exclusion policy was needed.
- **Isotopologue codes present:** `1` 542,434; `2` 453,417; `3` 482,995; `4` 475,295; `5` 1,203; `6` 1,028; `7` 464; `8` 1,192; `9` 1,119; `0` 381; `A` 762; `B` 1,070 — twelve codes, exactly the T130 set.
- **`0`/`A`/`B`:** observed. **[Superseded 2026-09-24 by D055: the mapping is now VERIFIED from HITRAN-team sources, §3. The original T150 text follows.]** The mapping 0→838, A→837, B→737 is still the §3 secondary-source (RFM) mapping. A diagnostic (max S_ref per code ordered like the T130-mapped abundances) is consistent with it, but no local authoritative metadata confirms it: **EVIDENCE REQUIRED** before any use. T150 uses only code `1` (626).
- **TIPS 13 vs HITEMP 12:** the TIPS package has 13 CO2 entries (keys 1–13; key k's tag equals the T130 local-ID-k AFGL code for k = 1–12, and key 13 = `646`). The HITEMP miniset contains no 13th code, so 646 is simply absent from this line list. That is not an error.
- **TIPS 626:** mol_id 2, key `1`, Tmax 5000 K; 5000 nodes at T = 1…5000 K, spacing exactly 1 K; finite, positive, strictly increasing. Q(1) = 1.17230257, Q(296) = 286.093949, Q(735) = 1342.14426, Q(5000) = 887490.742, all exact at nodes. Q(735.5) equals manual interpolation exactly. Linear vs natural-cubic-spline interpolation at midpoints, 100–3000 K: max rel 1.5e-6 (9.4e-7 at 735.5 K). This is the §6.2 interpolation sensitivity; it is reported, not corrected.
- **626 parameter ranges (9700–9900 cm^-1):** S_ref 1.6e-89 … 2.445e-29 cm molecule^-1; E'' 0 … 30287.175 cm^-1; gamma_air 0.0505–0.095, gamma_self 0.055–0.127 cm^-1 atm^-1 (none zero); n_air 0.65–0.76.

### 17.3 Validation and first real spectra

See D054 for the run ID and the full numbers. Frozen demo window: 9803.5–9804.5 cm^-1
(contains 1.02 µm = 9803.921569 cm^-1), dnu = 0.002 cm^-1 inclusive (501 points). This
spacing resolves the 1 atm lines (Voigt HWHM ≳ 0.06 cm^-1). The Doppler-only diagnostic
(sigma_G ≈ 0.012 cm^-1 at 735 K) is only marginally resolved and is diagnostic only.
Wing cutoffs W = 0.5, 1, 2, 5, 10 cm^-1 give a **computational Voigt cutoff
sensitivity**, not a physical far-wing model. Database-native abundance mode: S_ref is
unchanged, and n is the total CO2 density.

**Scope:** this validates ingestion plus the T140 kernel on real data for narrow
1 atm windows. It does NOT establish Venus spectroscopic fidelity, high-pressure CO2
far wings, line mixing, continuum/CIA, ARTS agreement or anything about VIRTIS.

## 18. T160 — Real multi-isotopologue CO2 spectroscopy (9790–9820 cm^-1) (DECISIONS.md D057)

**Data status: LOCAL_DATA_AVAILABLE / REDISTRIBUTION_NOT_CLEARED.** Validated in run
`T160_multiisotope_co2_20261008T113831Z` (PASS; 18/18 gates) with full-window architecture
study in `T160_architecture_study_20261008T131637Z` and line census `T160_full_window_census_20260925T075309Z`.

### 18.1 Isotopologue mapping and partition functions

- **12 HITEMP2024 isotopologues:** All 12 CO2 species present in HITEMP2024 (local IDs 1–12,
  HITRAN characters `1`–`9`, `0`, `A`, `B`) map uniquely to TIPS 2026 keys 1–12 (AFGL codes:
  626, 636, 628, 627, 638, 637, 828, 827, 727, 838, 837, 737) via `map_hitemp_co2_to_tips`.
- **TIPS 646 unmapped diagnostic:** TIPS key 13 (AFGL 646) has no entries in the HITEMP line list
  and is recorded in `unmatched_tips_tags == ("646",)`. No line-list species remains unmapped.
- **Molar masses:** Evaluated from TIPS `molecular_data.QTmol` and validated against independent
  NIST atomic weights. Maximum relative error is $4.112\times 10^{-8}$ (due to TIPS 5-digit rounding).
  Stoichiometric formulas confirmed by Decimal molar mass oracle in `spectroscopy_oracle.py`.

### 18.2 Science window and numerical convergence

- **Primary grid:** 9790.0–9820.0 cm^-1 at $d\nu = 0.002\text{ cm}^{-1}$ (15,001 points), covering the
  1.02 µm nightside atmospheric transparency feature ($\nu_{\text{ref}} = 9803.9215686\text{ cm}^{-1}$).
- **Computational cutoff:** Primary $W = 10\text{ cm}^{-1}$; sensitivity tested at $W = 2, 5, 10, 20\text{ cm}^{-1}$
  (491,205 active lines at $W = 10\text{ cm}^{-1}$; 687,109 at $W = 20\text{ cm}^{-1}$).
- **Spectral grid convergence:** Verified on high-information sub-windows (1.02 µm feature 9803.0–9805.0 cm^-1
  and control 9813.0–9814.0 cm^-1) across $d\nu = 0.01, 0.005, 0.002, 0.001\text{ cm}^{-1}$.
  Common grid nodes are bitwise equal to $d\nu = 0.001\text{ cm}^{-1}$. Trapezoidal integral step-halving
  convergence ratio is ~22.3–24.9 (matching theoretical $O(d\nu^2)$ convergence ratio 25.0).
- **Two-route total spectrum invariance:** Route A (sum of 12 per-isotopologue spectra) and Route B
  (fresh file-order mixed stream) agree to $\le 2.07\times 10^{-13}$ (within $0.0048$ of the Wilkinson
  floating-point summation bound).
- **Chunk invariance:** Evaluated across chunk sizes 7, 4096, 65536 on 491,205 lines at 735 K; cross sections
  are bitwise equal to Route B.
- **626 regression against frozen T150:** Matches frozen T150 arrays bitwise ($0.0$ relative difference)
  across all cutoffs $W = 2, 5, 10\text{ cm}^{-1}$ at both 296 K and 735 K.

### 18.3 Abundance modes and synthetic optical depth

- **Database-native mode:** HITEMP line intensities $S_{\text{ref}}$ incorporate terrestrial abundance
  fractions $I_{a,i}$. Total cross section is per CO2 molecule; total absorption coefficient is
  $\alpha = n_{\text{CO2}} \sigma_{\text{total}}$. Re-multiplying by $I_{a,i}$ produces an erroneous
  underestimation of total opacity by ~7.3% to ~7.8% (verified by abundance double-count diagnostic).
- **Optical depth checks:** Absorption coefficient conversion between cm^-1 and m^-1 matches direct SI
  within $4.44\times 10^{-16}$. Controlled synthetic optical depth check verifies Beer-Lambert transmission
  and the optically thin Taylor limit $|e^{-\tau} - (1-\tau)| \le \tau^2/2$.
- **T100 thermal RT bridge:** Emerging radiance across isothermal single-layer and two-layer slabs
  satisfies analytical recurrence relations with max relative error $\le 5.55\times 10^{-16}$.

### 18.4 Performance model and T170 architecture recommendation

- **Measured reference kernel scaling:** Accumulation time follows $t \approx a N_{\text{lines}} + b N_{\text{evals}}$
  with $a = 2.911\times 10^{-5}\text{ s/line}$ and $b = 7.573\times 10^{-8}\text{ s/eval}$. Single-line state
  evaluation takes $198–222\ \mu\text{s/line}$.
- **Full-window census (8000–10500 cm^-1):** 25,332,614 active lines at $W = 10\text{ cm}^{-1}$ across
  1,250,001 points. Full-window evaluation with the unvectorized reference kernel requires ~7.1 CPU hours
  per atmospheric condition at $W=10\text{ cm}^{-1}$ (~12.5 h at $W=20\text{ cm}^{-1}$).
- **Formal recommendation for T170:** **Option C (Sorted Block Cache)**. Pre-parse lines into wavenumber-sorted
  columnar blocks (e.g., 1 cm^-1 blocks) with a SHA-256-verified index. This bounds memory to $O(\text{tile} + 2W)$,
  eliminates repeated text parsing across atmospheric layers, maintains deterministic line summation order,
  and establishes the natural architectural foundation for block-vectorized line-state evaluations in T170.

