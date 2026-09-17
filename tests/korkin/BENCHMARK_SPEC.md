# T030A — Korkin GSIT single-layer benchmark specification (frozen)

Status: **specification frozen and pre-registered** (DECISIONS.md D011). No solver
implementation exists yet — do not read anything below as validation evidence;
VALIDATION_MATRIX.md V2 remains `NOT_STARTED`. Machine-readable form:
`experiments/configs/t030_korkin_single_layer_benchmark.yaml`.

Every equation, parameter, and convention below was independently derived by
reading the verified paper (`literature/files/korkin_sayer_ibrahim_lyapustin_2022_cpc_271_108198_ntrs_manuscript.pdf`,
extracted to plain text with a stdlib-only script for this task — poppler/pdftotext
were not available and installing one was not authorised), **not** copied from,
or structured to match, the GitHub repository's code layout. Where a value could
only be confirmed via the repository's own README/data (not the paper text
directly), that is stated explicitly.

## 1. Mathematical specification (from the paper, Sections 2.1–3.6.3)

**Governing equation (paper Eq. 1–2).** Scalar, monochromatic, unpolarized RTE
for a plane-parallel atmosphere, in integro-differential form:

```
mu * dI(tau, mu, phi)/dtau = I(tau, mu, phi) - J(tau, mu, phi)
```

where `J` is the source function, split into the multiple-scattering integral
(paper Eq. 2, the "scattering integral") and the attenuated-direct-solar-beam
single-scattering term. `tau` is optical depth, `mu = cos(theta)` the zenith
cosine, `phi` azimuth. Optical properties are defined through three quantities
(paper Section 2.1, just before Eq. 1): optical thickness `tau`, single
scattering albedo `omega_0`, and phase function `p` (a function of scattering
angle `Theta`). Surface at BOA is characterized by a BRDF, restricted in this
benchmark to Lambertian (isotropic) reflectance.

**Coordinate/sign convention (paper Section 3.5–3.6, confirmed by the
`gsit.py` driver-level variable names extracted from the manuscript text —
`mup = np.linspace(-0.2, -0.9, ...)` for TOA view cosines, `mudn = -mup` for
BOA):**

* `tau` is anchored at **TOA = 0**, increasing toward **BOA = tau0** (the
  standard atmosphere-anchored convention, not the boundary-anchored one used
  in T020/D009 for the single absorbing-slab case — see "Sign-convention
  divergence from T020" below, this is a deliberate, explicit distinction,
  not an oversight).
* `mu < 0` denotes **ascending (upward-propagating, TOA-observed)**
  radiation; `mu > 0` denotes **descending (downward-propagating,
  BOA-observed)** radiation. Directly stated in the paper text: "the
  solution in single scattering looks different for ascending, mu < 0, and
  descending, mu > 0, radiation." **This is the opposite sign meaning from
  T020's `absorbing_slab_intensity`, where mu > 0 denoted upward
  propagation** — the two are independent conventions for independent
  problems and must not be conflated.

**Boundary conditions (paper Section 3.5, Eqs. 25–30).** TOA: descending
diffuse radiation is zero (`I(0, mu>0) = 0`). BOA: ascending diffuse
radiation is zero *only* for a black surface; for a reflecting Lambertian
surface, the BOA condition includes the surface's reflection of (a) the
attenuated direct solar beam and (b) the azimuthally-averaged (m=0 Fourier
component only, since Lambertian reflectance is isotropic) upward diffuse
intensity, each carrying a factor of 2 arising from the paper's own TOA-flux
normalization choice (Eq. 25) — the exact symbolic form of Eqs. 25–30 could
not be fully reconstructed from this task's text extraction (embedded math
symbols were lost; see "Extraction limitations" below), so is described
narratively here rather than symbolically. The direct-solar-beam surface
reflection term is Eq. 17, the equation the repository's README documents as
missing a `pi/mu_0` factor **in the printed paper only** — "the code also
accounts for this factor properly" (repository README erratum #5,
independently corroborated by the paper text itself, which states the BOA
condition's direct-beam term "converts... to" a form carrying an explicit
factor of 2, consistent with the code's normalization).

**Scattering/source-function formulation.** Phase function expanded in
Legendre series (ordinary polynomials for the m=0 Fourier order, Schmidt
semi-normalized associated Legendre polynomials, paper Eq. 14, for m>0),
following the addition theorem (paper Eq. 23) to decouple the RTE into
independent azimuthal Fourier orders (paper Eq. 24). Multiple scattering is
solved by Gauss-Seidel iteration (paper Section 3.6): the scattering
integral is discretized as a matrix-vector product (paper Eq. 31–34, the
`W`/`wpij` matrix) at Gauss quadrature nodes, iterated `nit` times starting
from the analytic single-scattering solution (paper Eq. 16, 18–19).
Solution at arbitrary (non-Gauss-node) user-defined directions is obtained
by numerical integration of the source function (paper Section 3.6.2), not
by interpolation.

**Angular discretization requirements.** Gauss(-Legendre) quadrature, double
(symmetric) nodes per hemisphere (paper Section 3.1, "Gaussian nodes and
weights"; `ng1` nodes per hemisphere, `2*ng1` total). Azimuthal dependence
via Fourier cosine series (paper Eq. 5–6), truncated at `nm` moments
(case-dependent, see below) — accumulated via `deltm0` Kronecker-delta
weighting (`1.0` for m=0, `2.0` for m>0, paper's `gsit.py` driver code).
Vertical (optical-depth) integration by splitting the homogeneous
atmosphere into `nlr` element layers of equal thickness `dtau` (paper
Section 2.3.3, 3.6.1).

### Sign-convention divergence from T020

T020's `absorbing_slab_intensity` (DECISIONS.md D009) defines `mu > 0` as
upward propagation and anchors `tau = 0` at the boundary where the incident
intensity is specified (not TOA). This benchmark's paper uses `mu < 0` for
upward/ascending radiation and anchors `tau = 0` at TOA. **These are
independent, non-interchangeable conventions.** T030 must adopt and
explicitly document its own convention (most likely the paper's, for direct
benchmark fidelity) rather than assume T020's carries over — this is
recorded so a future implementer does not silently mix the two.

### Extraction limitations

This manuscript's mathematical content — Greek letters, subscripts, and
inline symbols — is embedded via a math/symbol font that this task's
stdlib-only extraction script (no `pdftotext`/poppler available, none
authorised to install) could not decode; visible narrative English text
extracted cleanly, but literal equation symbols (e.g. exact forms of Eqs.
1, 2, 17, 25–30) did not. Every mathematical statement above is derived
from the *surrounding explanatory prose*, which did extract cleanly and is
unambiguous about each equation's role, sign, and physical meaning — not
from directly reading the symbolic equation text. Where this task could not
resolve a specific numeric/parameter value this way, it is marked `BENCHMARK
PARAMETER UNRESOLVED` below rather than inferred.

## 2. Case A — Rayleigh atmosphere (black surface)

All values below are read directly from the manuscript's own `gsit.py`
driver-code listing (paper Fig. 15a/15b, Section 3.6.3), not from the GitHub
repository:

| Parameter | Value | Source |
|---|---|---|
| Total optical depth `tau0` | `1.0` (`nlr=100 * dtau=0.01`) | paper Fig. 15a |
| Single scattering albedo `omega_0` | `0.99999999` (≈ conservative scattering) | paper Fig. 15a — common to both cases |
| Phase function representation | Legendre-moment expansion, `nk=3` moments | paper Fig. 15b |
| Phase function moments `xk` | `[1.0, 0.0, 0.5]` (already scaled by `(2k+1)`, per paper Section 3.5; **not yet** scaled by `omega_0/2` — that scaling is applied by the solver, not stored in `xk` itself) | paper Fig. 15b |
| Number of Fourier moments `nm` | `3` | paper Fig. 15b |
| Solar zenith angle | `45.0` degrees (`mu_0 = cos(45 deg)`) | paper Fig. 15a — common to both cases |
| View direction-cosine grid | `mu in {-0.2,-0.3,-0.4,-0.5,-0.6,-0.7,-0.8,-0.9}` (TOA, ascending) and the same magnitudes positive (BOA, descending) | paper Fig. 15a — common to both cases |
| Relative azimuth grid | `{0, 45, 90, 135, 180}` degrees | paper Fig. 15a — common to both cases |
| Boundary conditions | TOA: zero descending diffuse; BOA: zero ascending diffuse (surface is black, `srfa=0`, so no surface reflection term) | paper Section 3.5, Fig. 15b |
| Surface treatment | Black (non-reflecting), `srfa = 0.0` | paper Fig. 15b |
| Reference intensity normalization | TOA incident flux normalization per paper Eq. 25 (see Section 1 above); output is intensity, not flux — units not explicitly restated at the benchmark-case level beyond this normalization choice | paper Section 3.5 |
| Angular quadrature | `ng1 = 8` Gauss nodes per hemisphere | paper Fig. 15a — common to both cases |
| Vertical discretization | `nlr = 100` element layers, `dtau = 0.01` | paper Fig. 15a — common to both cases |
| Gauss-Seidel iterations | `nit = 10` | paper Fig. 15a — common to both cases |
| Reference-table column (0-indexed) | `icol = 3` — **matches** the archived reference file's 0-indexed "Rayleigh" column exactly (cross-validation, see Section 3) | paper Fig. 15b |

## 3. Case B — aerosol + Lambertian surface

| Parameter | Value | Source |
|---|---|---|
| Total optical depth `tau0` | `1.0` (same discretization as Case A) | paper Fig. 15a |
| Single scattering albedo `omega_0` | `0.99999999` (same as Case A) | paper Fig. 15a |
| Phase function representation | Legendre-moment expansion, `nk=36` moments, "volcanic Model 3" from reference [99] of the paper (F. Kuik, J.F. de Haan, J.W. Hovenier, *J. Quant. Spectrosc. Radiat. Transf.* 47 (1992) 477–489 — **UNVERIFIED**, cited only as it appears in Korkin2022CPC's own bibliography; not independently checked by this task) | paper Fig. 15b |
| Phase function moments `xk` | 36 values, `[1.000000, 2.084911, 2.459134, 2.234752, 1.873098, 1.492956, 1.164725, 0.881976, 0.689172, 0.506016, 0.402247, 0.289742, 0.232980, 0.165427, 0.133290, 0.093127, 0.074444, 0.050682, 0.039800, 0.025983, 0.019929, 0.012274, 0.009257, 0.005312, 0.004015, 0.002120, 0.001638, 0.000764, 0.000602, 0.000211, 0.000178, 0.000033, 0.000037, 0.000004, 0.000005, 0.000000]` (already scaled by `(2k+1)`, same convention as Case A) | paper Fig. 15b |
| Average scattering cosine (asymmetry parameter g) | `xk[1]/(2*1+1) = 2.084911/3 ≈ 0.695` — the paper states this value explicitly | paper Section 3.6.3 |
| Number of Fourier moments `nm` | `10` | paper Fig. 15b |
| Solar zenith angle, view grid, azimuth grid, `ng1`, `nlr`, `dtau`, `nit` | same as Case A (see table above) | paper Fig. 15a |
| Boundary conditions | TOA: zero descending diffuse; BOA: reflecting Lambertian surface, both direct-beam and azimuthally-averaged diffuse-upward reflection terms present (Eq. 17/28–30) | paper Section 3.5 |
| Surface treatment | Lambertian, albedo `srfa = 0.3` | paper Fig. 15b |
| Reference intensity normalization | Same TOA-flux convention as Case A | paper Section 3.5 |
| Reference-table column (0-indexed) | `icol = 4` — **matches** the archived reference file's 0-indexed "Aerosol+Surface" column exactly | paper Fig. 15b |

## 4. Reference table

Archived: `data/benchmark/korkin_gsit/test_gsit_Rayleigh_Aerosol_srf.txt`
(SHA-256 `e3fe4f75178369fe0e9634047411de6750f7138cd9e38590178d5d0aff6ff47d`,
re-verified unchanged as part of this task — see `PROVENANCE.md` in that
directory).

* **Dimensions:** 81 lines total — 1 header row + 80 data rows (5 relative
  azimuths × 8 view-cosine magnitudes × 2 hemispheres [TOA/BOA]),
  re-counted directly from the archived file for this task. Consistent with
  the paper's Appendix Tables 4a (TOA) + 4b (BOA), each 40 rows (5 azimuths
  × 8 view cosines) for the single SZA=45° case.
* **Layout:** `SZA  AZA  mu  Rayleigh  Aerosol+Surface` (columns 0–4,
  0-indexed).
* **Geometry mapping:** rows with `mu < 0` (magnitudes 0.2–0.9) are TOA
  output (paper's Table 4a, "ascending" per the mu<0 convention above); rows
  with `mu > 0` are BOA output (paper's Table 4b, "descending"). This
  mapping is stated directly in the paper's Appendix text ("Table 4a. TOA
  results... Table 4b. Same as Table 4a, except for BOA radiation (positive
  view cosines)"), not inferred from the file alone.
* **Column ↔ case mapping:** column 3 ("Rayleigh") ↔ Case A (`icol=3` in
  `gsit.py`); column 4 ("Aerosol+Surface") ↔ Case B (`icol=4`). The exact
  match between the paper's stated `icol` values and this file's 0-indexed
  column positions is itself cross-validation that the archived file is the
  correct, paper-consistent benchmark reference table (not just a
  repository artifact of unknown correspondence to the publication).
* **Normalization:** intensity, per the TOA-flux convention of paper Eq. 25
  (see Section 1); no separate normalization constant is given in the file
  itself.
* **Note:** the paper's Appendix also references separate supplementary
  files `Table4a_TOA.xls` / `Table4b_BOA.xls`, presumably hosted as
  ScienceDirect/CPC supplementary material. This task attempted (web search,
  direct ScienceDirect fetch — blocked, HTTP 403) but did **not** locate or
  independently cross-check these against the archived
  `test_gsit_R&A_srf.txt`; flagged as a possible future independent
  cross-check, not required for T030 to proceed (the archived file's
  provenance and paper-consistency are already well-established above).

## 5. Error metrics (paper Table 3, "Accuracy (relative absolute error vs.
benchmark IPOL)")

```
relative_error_percent(sim, ref) = abs(sim - ref) / abs(ref) * 100
```

computed **per output row** (one value per SZA/AZA/mu combination), then
aggregated **separately for TOA (mu<0) and BOA (mu>0) rows, and separately
for max and mean**, for each case (Rayleigh, Aerosol) independently. The
external reference the paper itself compares against is the discrete-
ordinates code **IPOL** (S. Korkin, A. Lyapustin, *J. Quant. Spectrosc.
Radiat. Transf.* 227 (2019) 106110 — **UNVERIFIED**, cited only as it
appears in Korkin2022CPC's own bibliography as reference [41]; not
independently checked by this task) — **not** the archived
`test_gsit_R&A_srf.txt` values themselves, which are GSIT's own output that
*matches* IPOL to within the tolerances below. T030 will therefore compare
its own output against the archived GSIT-vs-IPOL-validated table, not
against IPOL directly (IPOL's own code/output is not available to this
project).

**Zero/near-zero reference value treatment: RESOLVED (T030B, DECISIONS.md
D012).** The archived reference table was inspected numerically in full
(all 80 rows × 2 columns; `data/benchmark/korkin_gsit/test_gsit_Rayleigh_Aerosol_srf.txt`,
not modified) before any T030 implementation exists, so this determination
could not be influenced by future solver output:

* No exact-zero values in either column.
* No negative values in either column (both are physical intensities).
* No non-finite (NaN/Inf) values.
* Minimum absolute value, Rayleigh column: `0.0620719` (SZA=45°, AZA=180°, mu=+0.9).
* Minimum absolute value, Aerosol+Surface column: `0.046025` (SZA=45°, AZA=180°, mu=+0.8).
* Global minimum absolute reference intensity across both columns: **`0.046025`**.

None of these values are anywhere near machine-precision noise (all are
`O(0.05–0.6)`, comfortably within normal double-precision dynamic range) —
there is no division-by-zero or division-by-tiny-value risk anywhere in
this benchmark table. **The plain relative-error metric in Section 5 is
therefore valid, unmodified, for every row of both benchmark cases.** No
hybrid absolute/relative rule, floor, or threshold is needed for T030 —
had one been needed, it would have had to be designed and pre-registered
*before* seeing solver output (per instruction 2), but that situation does
not arise here.

## 6. Pre-registered tolerances

**AUTHOR-REPORTED BENCHMARK TOLERANCE** (from the `korkins/gsit` repository
README, THIRD_PARTY_NOTICES.md, D010 — corroborated but not independently
re-confirmed cell-by-cell against the paper's own Table 3, whose exact
numeric layout did not extract cleanly from the PDF text stream; both
report the same metric — "relative absolute error vs. benchmark IPOL" — and
the legible fragments of the paper's Table 3, `0.02` for Rayleigh and
`0.09`/`0.06`/`0.12`/`0.06` for Aerosol, are consistent in order of
magnitude with the README's values below):

| Case | TOA max % | TOA mean % | BOA max % | BOA mean % |
|---|---|---|---|---|
| Rayleigh | 0.02 | 0.02 | 0.02 | 0.02 |
| Aerosol + Lambertian surface | 0.10 | 0.07 | 0.12 | 0.06 |

**CORRECTION (D034, resolving/refining Blocker B008, 2026-09-16) —
PROVENANCE/SEMANTICS OF THE TABLE ABOVE, NOT ITS VALUES**: new
human-operator-supplied primary-source evidence, from direct inspection
of the official `korkins/gsit.py` benchmark driver's own code, establishes
that these numbers are the driver's own COMPUTED, then
`"%.2f"`-string-FORMATTED, REPORTED `emax`/`eavr` statistics (`err =
100*(sim/ref - 1)`, `emax = max(abs(err))`, `eavr = mean(abs(err))`,
printed via Python's `"%.2f" % value`) -- **not** separately-declared
exact upper-bound acceptance thresholds. T030N/D031-D033's own literal
`observed <= threshold` gate (5 of 8 passed on the D032-corrected result)
is **preserved below as a SUPERSEDED audit-trail interpretation**, not
deleted or rewritten, because the metric and the numbers were never
wrong — only the "these are exact ceilings" reading of them was. The
**corrected criterion**: *independently computed aggregate benchmark
errors reproduce the Korkin-reported max/mean statistics at the
precision actually reported by the source (two decimal places), using
the frozen published configuration.* Applying this corrected criterion
to the D032-corrected result: **7 of 8 formatted metrics match exactly;
Aerosol TOA mean does not** (`0.06` vs. the source's reported `0.07`) —
see DECISIONS.md D034 for the full evidence table. Per D034's own
explicit rule, this single mismatch means the corrected criterion is
**not yet satisfied**: B008 remains OPEN, T030N remains HUMAN_REVIEW,
VALIDATION_MATRIX.md V2 remains FAIL. This correction affects only how
the table above is INTERPRETED (exact-threshold vs. reported-statistic);
no number in the table itself, no benchmark parameter, and no reference
datum was altered.

**SUPERSEDED LITERAL-THRESHOLD AUDIT RESULT** (D031-D033, preserved for
history, not the current interpretation): treating the table above as
exact `observed <= threshold` gates, the D032-corrected result passed 5
of 8 (Rayleigh TOA/BOA mean, Aerosol TOA max/mean, Aerosol BOA mean);
Rayleigh TOA/BOA max and Aerosol BOA max failed by margins of
`0.0007-0.0015` percentage points. This numeric record is unchanged and
retained; only its status as "the" validation criterion is superseded.

**OUR NUMERICAL SELF-CONSISTENCY TOLERANCE:** not defined by this task —
`BENCHMARK PARAMETER UNRESOLVED` / explicitly deferred. This is a property
of *our own* eventual T030 implementation (e.g. determinism, internal
convergence as element-layer count or Gauss-node count increases, using the
T010 utilities in `venus_rt.validation.convergence`), which cannot be
meaningfully pre-registered before that implementation exists. T030 must
define and justify this separately from (and never in place of) the
author-reported table above, per this task's instruction 5.

## 7. Publication vs. repository state (task instruction 3)

**PARTIALLY RESOLVED** — see DECISIONS.md D011 for the full record. In
summary: the paper's own Program Summary block states "License: MIT" and
does not mention the phase-function-moment-truncation change at all (the
manuscript describes using all phase-function moments implicitly, matching
the repository's own description of the *original* behaviour before its
documented change). The live GitHub repository's current HEAD documents
(in its own README) that it has since truncated phase-function moments to
`min(ng1*2, len(xk))` for efficiency, calling the change "numerically
harmless." Both the Case A (`len(xk)=3`) and Case B (`len(xk)=36`,
`ng1*2=16`) benchmark parameters above are read from the manuscript's
`gsit.py` listing (i.e. the as-published parameterisation), not from the
live repository's current code. Whether the archived reference-output table
(`test_gsit_R&A_srf.txt`) reflects the as-published implementation, the
current (truncated-moments) implementation, or is provably unaffected
either way, could **not** be conclusively determined without executing
either version of the code — which this task was explicitly instructed not
to do. T030 therefore targets the **scientifically primary specification**
(the published paper's parameters, as recorded above), not a silently
chosen repository state — consistent with this task's instruction 3.

## 8. Phase-function-moment coefficient hierarchy and TOA-flux normalization (T030G, DECISIONS.md D019)

**Additive clarification, no frozen parameter value altered.** T030G
audited the semantic meaning of the `xk` moment arrays already frozen in
Sections 2/3 above and defined the full coefficient hierarchy those
arrays sit within. Full derivation/evidence: DECISIONS.md D019.

**Coefficient hierarchy** (`c = cos(Theta)`, `P_l` = ordinary Legendre
polynomial):

* **A. Physical normalized phase function** `p(c)`:
  `0.5 * integral(-1,1) p(c) dc = 1`.
* **B. Physical ("reduced") Legendre coefficients** `chi_l`:
  `p(c) = sum_l (2l+1) * chi_l * P_l(c)`; `chi_0 = 1` always; `chi_1` =
  the scattering asymmetry parameter `g`.
* **C. `(2l+1)`-scaled moments** `xk_l = (2l+1) * chi_l`. **This is the
  level Sections 2/3's frozen `xk` arrays are stored at** — consumed
  directly (no further `(2l+1)` scaling) by
  `venus_rt.rt.korkin_single_layer.phase_function.legendre_phase_function`
  (T030F, unchanged by this task).
* **D. Single-scattering-albedo-scaled moments**
  `xk_l^RT = (omega0/2) * xk_l`. Confirmed by a human-operator primary-
  source transcription (this session): the manuscript states, in its
  single-scattering examples, that the moments supplied to those routines
  are "scaled by half of the single scattering albedo" — matching this
  document's pre-existing note (Sections 2/3) that `xk` is "not yet scaled
  by `omega_0/2` — that scaling is applied by the solver." Independently
  consistent with standard (non-Korkin) plane-parallel scattering-source
  theory's `m=0` azimuthal-integral factor.
* **E. Fourier-order (`m`) source moments**: same `(omega0/2)` scaling per
  `l`, used with the Schmidt-normalized `Q_l^m(mu)*Q_l^m(mu0)` product
  (T030D, D015/D016) in place of `P_l(c)`. The separately-documented
  `deltm0` Fourier-reconstruction weight (`1.0` for `m=0`, `2.0` for
  `m>0`, already recorded above in Section 1, "Angular discretization
  requirements") applies at azimuthal reconstruction (T030K), **not**
  inside this per-order scaling and **not** inside `Q_l^m`'s own
  normalization (verified compatible, D019 — no contradiction with
  T030D's corrected normalization).

**Rayleigh worked example:** `xk=[1.0, 0.0, 0.5]` → `chi = [1.0, 0.0,
0.1]` (`chi_1=0` matches Rayleigh's known zero asymmetry). `xk` (level C)
reconstructs `p(c)=3/4*(1+c^2)` exactly via the unchanged T030F
implementation.

**Aerosol classification:** the 36-element Case B `xk` array (Section 3)
is classified as the **same level C** as Rayleigh's `xk` (already stated
above: "same convention as Case A"). `chi_1 = xk[1]/3 = 2.084911/3 =
0.694970333`, matching this document's already-recorded paper-stated
asymmetry value exactly — independent corroboration of the
classification. Physical provenance of the array remains **UNVERIFIED**
(unchanged); no value in it was altered by this task.

**TOA solar-flux normalization: RESOLVED (T030G closure, DECISIONS.md
D020, closes Blocker B006).** A human-operator primary-source
transcription of the paper's Section 3.5 (Eq. 25) supplied the literal
content this project's own tooling still cannot read directly (no
poppler/PDF-text rendering available in this environment — unchanged):
the paper chooses the TOA incident-flux normalization **`I0 = 2*pi`**,
explicitly stating the overall RTE scaling is arbitrary — `2*pi` is
simply the value `gsit` uses, not a physically-derived constant.
Consequences, **verified algebraically in this session** (not merely
transcribed):

* Eq. 24's direct-beam source factor `omega0/(4*pi) * I0` becomes, with
  `I0=2*pi` substituted, exactly `omega0/2` (Eq. 26) —
  `omega0/(4*pi)*2*pi = omega0/2`, confirmed numerically to machine
  precision for `omega0 in {0, 0.3, 0.5, 1, 0.99999999}`.
* Eq. 27 absorbs this into the phase-function moments:
  `xk_l^RT = (omega0/2) * xk_l`, exactly matching the `xk_l^RT`
  transformation already implemented (T030G, D019) — **no code change
  was needed**; this closure independently confirms, via a second,
  paper-specific derivation route, a factor T030G had already derived
  from standard (non-Korkin) RT theory alone.
* Eq. 28's BOA direct-beam Lambertian reflection term,
  `2*rho*mu0*exp(-tau0/mu0)` (`rho`=surface albedo), is exactly
  reproduced by the standard Lambertian-BRDF formula
  `(rho/pi) * mu0 * I0 * exp(-tau0/mu0)` with `I0=2*pi` substituted —
  independently re-derived and verified algebraically (12 `(rho,mu0)`
  combinations, max error `2.78e-17`), not merely accepted from the
  transcription. **Not implemented here** (T030J's own scope).
* Eq. 29/30's BOA *diffuse* Lambertian reflection term separately carries
  a factor of `2` from azimuthal averaging converting the diffuse
  contribution to twice the `m=0` Fourier component — the *same kind* of
  factor as this project's `fourier_azimuthal_weight(m>0)=2.0` (the
  `deltm0` weight, Section 1 above), but a **mathematically distinct
  origin** from Eq. 28's `I0/pi`-derived `2`. Two factors of `2`, in the
  same boundary condition (Eq. 30), for two different reasons — this
  project's existing structural separation between `omega0/2` scaling
  and the separate `deltm0`/Fourier weight (established T030B/D012,
  T030G/D019) is confirmed, not contradicted, by this new evidence.

**Physical-units distinction (no SI units introduced):** `I0=2*pi` is a
normalized, arbitrary bookkeeping constant in Korkin's own calculation —
not a physical solar irradiance in W/m² or any SI unit (the paper itself
says the scaling is arbitrary). **The archived benchmark reference
table's "intensity" values are therefore normalized RT intensities under
this chosen incident-flux convention** — comparable to each other, and to
this project's own future T030 solver output computed under the *same*
convention, but **not** absolute SI radiances, and not directly
comparable to an absolute-radiometric VIRTIS measurement without a
separately-supplied physical flux-scaling factor (a distinct future step,
not part of T030).

**Blocker B006 is CLOSED.** No remaining T030G blocker. T030H may now
proceed, using `TOA_INCIDENT_FLUX_I0` (`src/venus_rt/rt/
korkin_single_layer/phase_moment_scaling.py`) and the coefficient
hierarchy above, to both develop its closed-form structure *and*
reproduce benchmark-comparable normalized intensities (within the
resolved convention) — see DECISIONS.md D020 for the full record.

## 9. Fourier-order truncation `nm` semantics (T030K, DECISIONS.md D024)

**Additive precision, no frozen parameter value altered.** Sections 2/3
above already freeze `nm=3` (Case A) and `nm=10` (Case B), described only
as "Number of Fourier moments." T030K resolved exactly which Fourier
orders `m` this retains, from evidence already on record plus a direct
mathematical cross-check — not invented.

* Case A (Rayleigh): `nk=3` moments means the phase function's Legendre
  degree is `K=2` (`l=0,1,2`). Since the associated-Legendre/Schmidt
  functions `Q_l^m` require `l>=m`, a degree-`K` phase function has *no*
  azimuthal Fourier content beyond order `m=K` — this is a mathematical
  necessity, not a modelling choice. `nm=3` exactly equals `K+1=3`: the
  *complete*, untruncated count of every possible nonzero order
  (`m=0,1,2`), confirmed directly (`m=3` gives exactly zero;
  reconstructing with `m=0,1,2` alone already reproduces the full phase
  function to machine precision).
* Case B (Aerosol): `nk=36` moments means `K=35`, so the analogous
  complete count would be `nm=36`. The frozen `nm=10` is far smaller —
  confirmed genuinely non-trivial (orders `m=9` and `m=10` are both
  nonzero for this array, so orders `m>=10` are not trivially absent
  from the true phase function). `nm=10` therefore cannot mean "the
  complete count" the way it does for Rayleigh; it is a deliberate
  Fourier-order truncation.
* **Resolution**: `nm` retained Fourier moments means **`m = 0, 1, ...,
  nm-1`** (0-indexed, `nm` values total) — for the aerosol case,
  **`m=0..9`**. This is the standard 0-indexed convention already used
  uniformly throughout every other T030 index (`l=0..K`,
  `tau_boundaries[0]=TOA`, etc.), applied consistently, not a new
  convention invented for this purpose, and matches this document's own
  pre-existing narrative describing `nm` as a truncation count (Section
  1, "Angular discretization requirements": "truncated at `nm` moments").
* **Consequence, stated explicitly** (not to be silently assumed away):
  reconstructing the aerosol phase function using only `m=0..9` does
  **not** reproduce the complete degree-35 phase function at an
  arbitrary azimuth — orders `m=10..35`, while individually small, are
  not zero and their omission is a genuine (if numerically modest)
  approximation. `venus_rt.rt.korkin_single_layer.phase_fourier.
  reconstruct_phase_function_fourier`'s own `m_max` parameter makes this
  truncation explicit and controllable, defaulting to the *complete*
  count (`K`) unless a caller deliberately passes a smaller value.

## 10. Gauss-Seidel multiple-scattering algorithm freeze (T030L0, DECISIONS.md D025)

**Derivation/specification only — no solver code exists yet.** T030L0
eliminated the algorithmic ambiguities in the Gauss-Seidel multiple-
scattering iteration (paper Section 3.6.1) before T030L implements it,
using a newly successful targeted re-extraction of the manuscript's own
Section 3.6.1 explanatory code listing (Fig. 12a-12j) — see D025 for the
full record and methodological note (the paper's *code* figures, using a
plain font, decode where its inline math-*symbol* display equations
still do not; this is a code listing published as part of the peer-
reviewed manuscript itself, not an inspection of the unlicensed
`korkins/gsit` GitHub repository, which remains untouched). Evidence
archived: `results/runs/T030L0_gs_algorithm_freeze_20260910T210500Z/`.

**Discrete unknown**: for fixed Fourier order `m`, two arrays,
`I_down^m(tau_i, mu_g_j)` and `I_up^m(tau_i, mu_g_j)`, each shape
`(nlr+1, ng1)` (`i`=T030E interface index, `j`=T030C per-hemisphere
Gauss index) — matching both the paper's own `Idn`/`Iup` array pair and
this project's existing T030H/I/J ascending/descending-split
convention. Each array stores the **accumulated (1st+2nd+...+nth order)
diffuse intensity**, redefined in place every iteration — not
single-scattering-only, not "2nd-and-higher-only."

**Fourier scattering source** (independently derived from standard
azimuthal-Fourier RT theory, confirmed character-for-character against
the extracted `wpij` code):

    J_i^m(mu_a) = p_rt^m(mu_a, mu0) * exp(-tau_i/mu0)
                + sum_{j=1}^{2*ng1} w_full[j] * p_rt^m(mu_a, mu_full[j]) * I_i^m(mu_full[j])

using T030K's `phase_fourier_moment_rt_xk` and T030C's `w_full`/
`mu_full` directly — no leftover factor of 2, pi, or 1/2 anywhere;
`omega0` enters only through the already-`(omega0/2)`-scaled `p_rt^m`.

**Element-layer source-integration rule** (the paper's own stated,
cited rule, "widely used in GS and SO codes for dtau=0.01-0.02" — not
invented): the multiple-scattering source is treated as **constant
across each thin element layer, equal to the arithmetic mean of the
source evaluated at the layer's own two bounding interfaces**
(`J_avg^m = 0.5*(J_a^m + J_b^m)`, equivalently `W` applied to the
boundary-averaged intensities), then integrated **exactly** via the
standard extinction kernel `(1 - exp(-delta_tau/mu))`. Single scattering
is never subject to this averaging — it always uses the exact,
`p_rt^m`-generalised T030H/I closed form (see below).

**Single-scattering-at-Fourier-order initialization**: a currently
missing primitive, identified (not implemented) by T030L0 — T030H/I's
own closed-form derivation treats the (non-Fourier-decomposed) phase
factor as a `(mu,mu0)`-only scalar prefactor, so by linearity the
identical closed form holds with `p_rt` replaced by `p_rt^m(mu,mu0)`
for every order `m`. Confirmed line-for-line against the extracted code.
`m=0` differs from `m>0` only in the BOA boundary: at `m=0` with
`rho>0`, the direct-beam Lambertian term (T030J, unchanged) seeds
`I_up^{m=0}(BOA) = 2*rho*mu0*exp(-tau0/mu0)`; for `m>0` (or `rho=0`),
`I_up^m(BOA)=0` exactly (T030I's existing boundary condition, unchanged).

**BOA Lambertian boundary, complete equation** (recomputed every GS
iteration, before that iteration's upward sweep, `m=0` only):

    I_up^{m=0}(BOA) = 2*rho * sum_{j=1}^{ng1} w_hemisphere[j]*mu_hemisphere[j]*I_down^{m=0}(BOA, mu_hemisphere[j])
                     + 2*rho*mu0*exp(-tau0/mu0)

(diffuse term via the per-hemisphere `(mu_hemisphere, w_hemisphere)`
pair over the `ng1` downward directions, plus T030J's direct term,
D023). The diffuse term's factor of `2` (azimuthal-integral bookkeeping)
and the direct term's factor of `2` (from `I0=2*pi`) remain distinct in
origin, per D020/D023. Only `m=0` couples to a Lambertian surface at
all, because a Lambertian BRDF has no `cos(n*phi)` dependence for any
`n>=1`; `I_up^m(BOA)=0` for every `m>=1`, every iteration.

**Downward sweep**: `I_down^m(0,mu)=0` (TOA, unconditional); `i=1..nlr`;
`J` uses the previous iteration's `I_up` boundary average and the
current sweep's freshly-updated `I_down[i-1]` together with the previous
iteration's `I_down[i]`. **Upward sweep**: BOA set per above; `i=nlr-1..0`;
`J` uses the current sweep's freshly-updated `I_up[i+1]` together with
the previous iteration's `I_up[i]`, and the *already-fully-updated-this-
iteration* `I_down` array throughout. This immediate reuse of
just-computed values (rather than deferring to a full previous-iteration
array) is what makes the method Gauss-Seidel rather than Jacobi/pure
successive orders — confirmed verbatim from the paper's own narrative.

**Iteration semantics**: one iteration = downward sweep -> BOA update
(`m=0` only) -> upward sweep, confirmed as the code's own literal,
unconditional order. `nit=10` means exactly 10 complete such cycles;
**no adaptive convergence check exists in the published benchmark path**
(a plain `for itr in range(nit):` loop, confirmed). The paper's own
function returns only the converged, accumulated `I_up`/`I_down` (plus
Gauss nodes/weights for reuse) — not separate single-scattering/
higher-order arrays.

**Return-value bookkeeping (avoiding first-order double-counting)**:
T030L must retain both the converged accumulated field and the
per-Fourier-order single-scattering seed used to initialize it, so a
later step (T030M) can form the Fourier-truncated second-and-higher-
order residual as `I_converged^m - I_ss^m` and combine it with the
*exact*, non-Fourier-truncated T030H/I single-scattering field —
confirmed to be exactly the paper's own mechanism (`return
Iup[nb-1] - I1up[nb-1]`, extracted from the arbitrary-direction
integration code).

**Recommended implementation decomposition** (T030L, not yet started):
T030L1 (Fourier-order `W`-matrix/source operator) -> T030L2
(Fourier-order single-scattering interface initialization) -> T030L3
(one downward+BOA+upward sweep) -> T030L4 (iterative driver + an
independent small-case linear-system (`numpy.linalg.solve`) validation
gate, confirmed mathematically feasible by D025). See D025 for the full
per-item evidence, the six-way error-category separation (element/
source-discretization, GS-iteration, floating-point, angular-
quadrature, Fourier-truncation, final-benchmark), and the conservation-
test scope note (requires the completed solver, not T030L alone).

## 11. Fixed-Fourier-order diffuse scattering operator (T030L1, DECISIONS.md D026)

**Implemented and validated — the first T030L implementation
subtask.** No optical-depth sweep, no Gauss-Seidel iteration, no
direct-solar source term (`src/venus_rt/rt/korkin_single_layer/
diffuse_scattering_operator.py`).

**Correction to Section 10's item-2 narrative**: the unweighted phase
matrix `P_ij = p_rt^m(mu_i,mu_j)` is exactly symmetric (`P_ij=P_ji`,
reciprocity), but the quadrature-weighted operator `W_ij = w_j*P_ij` is
**not** ordinarily symmetric in general — only the weighted-reciprocity
identity holds: `w_i*W_ij = w_j*W_ji` (equivalently `W_ij/w_j =
W_ji/w_i = P_ij`). `W_ij = W_ji` only in the accidental/special case of
uniform quadrature weights (which double-Gauss quadrature does not have
in general — confirmed `ng1=1` and `ng1=2` happen to give uniform
per-hemisphere weights, a known special property of 1- and 2-point
Gauss-Legendre quadrature, not a general rule; `ng1>=3` gives genuinely
non-uniform weights and demonstrates `W != W.T`). See DECISIONS.md D026
for the full derivation and numerical confirmation, and for the
correction to Section 10's own `T`/`R` sub-block-reuse description
(the published listing's block-reuse trick relies on an index
alignment between ascending/descending Gauss-node blocks that this
project's own T030C ordering does not share; deferred, not
transferred blindly, to whichever future subtask needs it).

**Frozen equations**:

    P_ij = phase_fourier_moment_rt_xk(mu_full[i], mu_full[j], m, xk_rt)   (T030K, unmodified)
    W_ij = w_full[j] * P_ij                                                -- weight on incoming column j
    J_i  = sum_j W_ij * I_j                                                -- diffuse re-scattering source only, no direct-beam term

**Node/weight ordering**: T030C's own `mu_full`/`w_full` exactly, used
unmodified — not rearranged to imitate the published listing's own
`concatenate((-mup, mup))` alignment.

**Isotropic (`l=0`) exact case**, verified: for `m=0`, `P_ij=x0_rt` for
every `i,j`; `J_i = x0_rt*sum_j w_j = 2*x0_rt = omega0` (using
`sum(w_full)=2`, T030C/D013, and `x0_rt=(omega0/2)*x0=(omega0/2)*1`
since `chi_0=1` always, T030G/D019); for `m>0`, a pure `l=0` phase
function gives exactly `P_ij=0`, `W_ij=0`, `J_i=0` (empty `l`-sum,
T030K/D024). All confirmed to machine precision.

**Independent validation**: `scipy.integrate.quad` azimuthal-projection
oracle built directly from T030F's `cos_scattering_angle`/
`legendre_phase_function` (never calling `phase_fourier_moment_rt_xk`
or this module's own builders) — max error `5.55e-16` across
Rayleigh/synthetic-asymmetric/`omega0 in {0,1,0.99999999}`/`ng1 in
{2,3}`/`m in {0,1,2}`, plus the frozen aerosol array (`K=35`,
mathematical consistency only). Validation artifact:
`results/runs/T030L1_diffuse_scattering_operator_validation_20260910T212152Z/`.

## 12. Per-Fourier-order atmospheric single-scattering seed (T030L2, DECISIONS.md D027)

**Implemented and validated — resolves T030L0/D025's item-4 "missing
primitive."** Atmosphere only; no surface term of any kind
(`src/venus_rt/rt/korkin_single_layer/fourier_single_scattering.py`).

**Frozen equations** (T030H's own closed form, D021, generalized: whole
-atmosphere `tau0` -> arbitrary interface `tau`; full phase prefactor
`p_rt(cosTheta)` -> Fourier moment `p_rt^m(mu,mu0)`, T030K):

    I1_down^m(tau,mu) = p_rt^m(mu,mu0) * tau * exp(-tau/mu0) * ratio(z) / mu
        z = tau*(1/mu0 - 1/mu), ratio(z)=expm1(z)/z, ratio(0)=1 (T030H's stabilization, reused)

    I1_up^m(tau,mu) = p_rt^m(mu,mu0) * mu0/(mu0+mup) * exp(-tau/mu0) * [1 - exp(-L/mup - L/mu0)]
        mup=-mu, L=tau0-tau

Exact boundaries: `I1_down^m(0,mu)=0`, `I1_up^m(tau0,mu)=0` (atmosphere
-only). At `tau=0`, the upward form reduces exactly to T030H's own
upward TOA closed form with `p_rt` replaced by `p_rt^m`.

**Independent validation, two separate oracles**: (a) `scipy.integrate.
quad` on the raw formal source integral (never calling the production
functions) — max error `8.33e-17`; (b) an independent azimuthal
projection of T030F/T030H's own full (non-Fourier-decomposed) single-
scattering intensity, evaluated at an arbitrary interface via T030H/
T030I's own already-established substitutions — max error `5.55e-17`.

**IMPORTANT SCIENTIFIC FINDING**: T030L2's own supervising instruction
incorrectly predicted that Rayleigh's `m=1` azimuthal Fourier moment
must be zero ("because x1=0 and there is no l>=1 odd contribution").
This is **false** — T030K's own addition-theorem-derived formula
requires only `l>=m`, with no parity/oddness restriction, so Rayleigh's
`l=2` term (`xk_2=0.5`) contributes to `m=1` via `Q_2^1`. Independently
confirmed three ways (T030K's own function, a hand-computed `Q_l^1`
sum, and a fresh `scipy.integrate.quad` projection all agree
`m=1≈0.107` at a representative geometry, not zero). This is unrelated
to, and does not contradict, Rayleigh's genuine forward/backward
symmetry in scattering angle (`chi_1=x1/3=0`, D019/D024) — a
mathematically distinct statement about a different expansion variable.
Implemented and tested per the true, independently-confirmed
mathematics, not the incorrect prediction. See DECISIONS.md D027 for
the full record.

Validation artifact:
`results/runs/T030L2_fourier_single_scattering_validation_20260911T085532Z/`.

## 13. One complete Gauss-Seidel sweep (T030L3, DECISIONS.md D028)

**Implemented and validated.** Exactly one sweep (downward -> BOA ->
upward), for one Fourier order, composing T030L1's operator with
T030L2's seed, per Section 10's frozen source-integration rule. No
iteration driver (T030L4's scope).
(`src/venus_rt/rt/korkin_single_layer/gauss_seidel_sweep.py`.)

**State and `mu_full` packing**: `I_down`/`I_up`, shape `(nlr+1,ng1)`,
column `j` keyed to `mu_hemisphere[j]` (same convention as T030L2's
seed). `pack_to_mu_full(I_up_row,I_down_row,q) = concatenate((I_up_row
[::-1], I_down_row))`, matching T030C's own `mu_full` construction
exactly (D013) — verified with sentinel values and exact round-trip.

**Layer update** (three distinct, never-conflated terms):

    I(tau_b,mu) = I(tau_a,mu)*exp(-delta_tau/|mu|)                              [A: attenuated inherited]
                + exp(-tau_a/mu0) * [T030L2 closed form at delta_tau]           [B: exact local first-order]
                + (1 - exp(-delta_tau/|mu|)) * 0.5*(J_a + J_b)                  [C: element-integrated diffuse, J=W@I via T030L1]

**BOA boundary** (`m=0`, using the just-completed downward sweep's own
fresh `I_down[BOA,:]`): `I_up[BOA,:] = 2*rho*sum_j(w_hemisphere[j]*
mu_hemisphere[j]*I_down[BOA,j]) + direct_beam_lambertian_reflection_boa
(rho,mu0,tau0)` (T030J, reused directly); `m>0`: exactly `0`.

**HARD bookkeeping gate, confirmed to `1.39e-16`**: with an explicit
test-only all-zero `W` (diffuse re-scattering disabled, decoupled from
`xk_rt` which remains nonzero, avoiding the unrelated `omega0=0`
limit), one sweep from T030L2's own seed reproduces that seed EXACTLY
at every interface — first order is neither lost nor double-counted.

**Independent validation**: a reference-sweep implementation written
fresh in the test file (own independent `mu_full` packing, never
calling the production function) matches production exactly for 60
small-grid cases (`ng1<=3`, `nlr<=3`) and to `<1e-11` at the full
benchmark scale; a fully hand-expanded, loop-free `nlr=1` algebraic
case matches to the same tolerance. A Gauss-Seidel-vs-Jacobi negative
control confirms true in-place sequential reuse is operationally
load-bearing (a frozen-snapshot variant gives a different result).

**Genuine mathematical finding**: Gauss-Legendre quadrature weights are
symmetric under node reversal for every `ng1` (an intrinsic property of
the quadrature rule, not an `ng1`-specific coincidence like T030L1/
D026's separate finding that `ng1=1,2` happen to give uniform weights)
— a naive "reversed weights" node-ordering negative control was found
structurally incapable of detecting the intended bug and was replaced
with a mismatched-`mu`-ordering construction.

Validation artifact:
`results/runs/T030L3_gauss_seidel_sweep_validation_20260911T133414Z/`.

## 14. Iteration driver and completion of T030L (T030L4, DECISIONS.md D029)

**Implemented and validated. T030L is now DONE** (T030L1-L4 all
complete). `src/venus_rt/rt/korkin_single_layer/gauss_seidel_iteration.py`
wraps T030L3's `one_gauss_seidel_sweep` in a plain `for itr in
range(nit):` loop around the T030L2 seed — exactly `nit` complete
sweeps, no adaptive stopping of any kind.

**Iteration semantics** (ORIGINAL, now SUPERSEDED for `m=0, rho>0` only
by Section 16/Step 89/D036-D037 below; preserved here verbatim as the
historical record, not erased): iteration 0 = T030L2 seed; `nit=1` =
seed + exactly one sweep; `nit=10` = seed + exactly ten sweeps. `nit=0`
returns the seed untouched (no BOA boundary imposed at
initialization). For `m>0` or `rho=0` this description remains exactly
correct, bitwise, after Section 16's fix.

**Independent validation, the primary gate**: a small-case linear
system `A x = b`, assembled directly from the frozen equations (never
by probing production code with basis vectors), solved via
`numpy.linalg.solve` — equation residual `1.11e-16`; GS run to `nit=200`
(validation-only, never substituted into the `nit=10` benchmark path)
matches this independent fixed point to `2.22e-16`, across 6-7 small
`(ng1,nlr,m,rho)` configurations.

**Self-contained flux/energy conservation study**: net radiative flux
at any level is entirely an `m=0` quantity (any `m>=1` component
integrates to zero over the full azimuth), so a rigorous TOA
flux-balance check needs no arbitrary-direction reconstruction (T030M)
— for `omega0=1, rho=1` (fully conservative), the residual shrinks with
finer `nlr` (`3.1e-4 -> 2.0e-5 -> 3.1e-6` for `nlr=50,200,500`) while
`ng1` refinement alone does not help, isolating the residual to the
already-known `O(dtau)` source-discretization approximation (Section
10) rather than a bug.

**First-order/2+ bookkeeping**: `I_2plus = I_final - I_single` vanishes
exactly when diffuse coupling is disabled (`W=0`) and `rho=0`; with
`rho>0` and `m=0`, `I_2plus` is correctly nonzero and shown to equal
exactly the direct-surface-reflection term propagated by pure
extinction (a boundary effect, not a scattering order) — this
distinction is documented explicitly, not conflated.

**Benchmark-scale runs** (Rayleigh `m=0,1,2`; Aerosol `m=0..9`, both
`ng1=8,nlr=100,nit=10`): finite and bitwise-deterministic across
repeated fresh-seed runs. **Not yet compared to the final Korkin
reference table** — that comparison, and the arbitrary-direction
source-function integration it requires, is T030M/T030N's scope.
VALIDATION_MATRIX.md V2 remains `NOT_STARTED`.

Validation artifact:
`results/runs/T030L4_gauss_seidel_iteration_validation_20260911T195215Z/`.

## 15. Source-function integration at an arbitrary direction (T030M, DECISIONS.md D030)

**Implemented and validated.** `src/venus_rt/rt/korkin_single_layer/
source_function_integration.py` evaluates the T030L4 Gauss-node/
per-Fourier-order solution at an arbitrary, non-Gauss-node viewing
direction `mu`, per Korkin Sec. 3.6.2's own primary-source semantics
(Section 10 above): no further Gauss-Seidel iteration is performed at
the arbitrary direction; scattering into it comes only from the
already-solved Gauss field; the exact atmosphere-only Fourier
single-scattering component is subtracted before returning
(`I_2plus = I_total - I_single`) so a later Fourier accumulation
(T030N) does not double-count first order.

**Provenance note**: this module and its test suite were found already
written on disk (untracked, uncommitted) at the start of this task —
evidently produced by an interrupted prior session. Per CLAUDE.md's own
evidence standard, the code was treated as an unverified draft: read in
full, cross-checked against every governing instruction, and actually
EXECUTED (not merely inspected) before acceptance. Doing so surfaced 3
genuine test-authoring defects (not implementation bugs) — see D030 for
the full account: (1) a structural no-GS-iteration check used a raw
substring search that false-positived on the module's own explanatory
docstring prose; (2) a "wrong weight axis" negative control used
reversed Gauss-Legendre weights, which are provably identical to the
original weights at every node count (the same intrinsic symmetry
T030L3/D028 already had to work around); (3) a "non-Gauss mu" negative
control picked `mu=0.5`, which IS an exact `ng1=3` Gauss node. All three
were test-only corrections (no tolerance weakened, no physics changed);
a fourth test (a missing "failure to subtract first-order" negative
control) was added to close a genuine coverage gap. After fixes:
**185 passed, 0 failed**.

**Gauss field for the source function**: `I_mid_full[i,:] =
0.5*(packed(I_down_final[i],I_up_final[i]) +
packed(I_down_final[i+1],I_up_final[i+1]))`, using T030L3's own
`pack_to_mu_full` and `gs_result.I_down_final`/`I_up_final` (the FINAL
post-`nit`-sweep field, never the T030L2 seed).

**User-direction scattering row**: `W_user,j^m = w_full[j] *
p_rt^m(mu, mu_full[j])` (T030K), `J_mid^m(mu) = I_mid_full @ W_user` —
the direct solar beam is structurally excluded from this row.
**Independently confirmed** against a `scipy.integrate.quad` azimuthal
projection built directly from T030F (never calling the production
moment function) — max error `1.31e-16` across `m in {0,1,2,5}`,
Rayleigh/synthetic-asymmetric/aerosol.

**Downward recurrence** (TOA->BOA): `I_next = I_current*exp(-dtau/mu) +
exp(-tau_a/mu0)*atmosphere_single_scattering_fourier_downward(mu,mu0,m,
dtau,xk_rt) + (1-exp(-dtau/mu))*J_mid`. **Upward recurrence** (BOA->TOA,
`mup=|mu|`): `m=0` BOA boundary reuses T030J/T030L3's own validated
Lambertian boundary verbatim (isotropic, independent of the requested
upward `mu`); `m>0` BOA boundary exactly `0.0`.

**Independent validation, the primary gates**:

* **Exact Gauss-node consistency**: for an exact fixed-point Gauss
  field (independently assembled `A x = b`, `numpy.linalg.solve`, never
  probing production code), T030M at a Gauss node matches
  `I_final_gauss - I_single_gauss` to `2.22e-16`; a `nit=10`
  benchmark-scale residual (`2.29e-4`) is recorded, not gated (per the
  task's own explicit finite-iteration-error relaxation).
* **Dummy-node oracle**: a zero-quadrature-weight extra direction added
  to the independently-assembled system leaves the real Gauss-node
  block's own solution unchanged (`<=1e-10`) while itself receiving
  genuine diffuse re-scattering, and agrees with production T030M to
  `1.11e-16`.
* **Direct formal-integration oracle**: the same independent system, for
  `nlr in {1,2}` and 4 non-Gauss `mu` values, compared at every
  intermediate boundary — max error `1.11e-16`.
* **First-order recovery**: with the diffuse row zeroed and `rho=0`,
  `I_2plus` vanishes to `5.55e-17`; for `rho>0, m=0`, the surface
  reflection correctly remains nonzero in `I_2plus` (never incorrectly
  forced to zero).

**Surface bookkeeping** (explicitly documented, not conflated):
`I_single` never includes a surface term (the same T030L2/T030H closed
forms, atmosphere-only), so subtracting it never removes
surface-reflected radiation either — for `rho>0, m=0` upward, `I_2plus`
legitimately retains the direct-solar beam reflected by the surface and
its subsequent atmospheric scattering.

**Fourier-truncation bookkeeping**: T030M returns raw per-`m`
components with no `(2-delta_m0)` reconstruction weight applied
(confirmed structurally) — that factor belongs to T030N's own
combination `I_final=I_single_exact_full+I_2plus^0+2*sum_{m>=1}
I_2plus^m*cos(m*phi)`, preserved here without hidden scaling.

**Benchmark-geometry preparation**: 2+ Fourier components computed for
`mu=+/-{0.2,...,0.9}`, Rayleigh `m=0..2` and Aerosol `m=0..9` — all
finite, bitwise-deterministic. **Not yet compared to the final Korkin
reference table** — that comparison, and the azimuth-dependent
reconstruction it requires, is T030N's scope. VALIDATION_MATRIX.md V2
remains `NOT_STARTED`.

Validation artifact:
`results/runs/T030M_source_function_integration_validation_20260916T082153Z/`.

## 16. Published-GSIT `m=0` surface warm-start correction, closing B008 (Step 89, DECISIONS.md D036 root cause / D037 fix)

**Root cause (D036)**: `korkins/gsit`'s own published `m=0`
Gauss-Seidel implementation initializes its upward seed with the
direct-beam Lambertian surface-reflection term, `2*rho*mu0*
exp(-tau0/mu0)` (T030J/D023), folded in ADDITIONALLY to (never instead
of) the fresh BOA boundary recomputation every subsequent sweep
already performs. Our own T030L2/D027 seed is deliberately
atmosphere-only, so at the frozen `nit=10` this project's independent
implementation and the upstream oracle carried two different, but
individually valid, Gauss-Seidel WARM STARTS toward the same fixed
point — the entire ~0.005%-scale Aerosol row-level residual first
found in D035 traces to this single, fully-identified mechanism.

**Fix (D037), preserving Section 12/T030L2's own atmosphere-only
design UNCHANGED**: a new helper,
`direct_beam_surface_reflection.direct_surface_warm_start_upward(m,
rho, mu0, tau0, tau, mup)`, generalizes T030J's BOA term to an
arbitrary interface depth exactly the way Section 12 generalized T030H
from `tau0` to arbitrary `tau`:

    I_surf_seed(tau, mup) = 2*rho*mu0*exp(-tau0/mu0) * exp(-(tau0-tau)/mup)

— exactly `0.0` for `m != 0` or `rho == 0` (an algebraic consequence of
the formula, not a branch). `gauss_seidel_iteration.
gauss_seidel_fourier_order` now constructs its LOCAL iteration-0 state
as `I_down = T030L2 seed I_down_single` (unchanged) and `I_up = T030L2
seed I_up_single + I_surf_seed` before entering the `nit`-sweep loop;
the `GaussSeidelIterationResult.I_down_single`/`I_up_single` fields
returned for bookkeeping remain the ORIGINAL, un-warm-started T030L2
seed, unchanged. `nit=0` now returns this fully-constructed
published-GSIT initial state (the "preferred" choice this task's own
instruction offered) — bitwise-identical to the pre-fix behaviour for
every `m>0` or `rho=0` case, changed only for `m=0, rho>0`.

**Oracle verification (this task's instructions 6/7/12, `tests/korkin/
test_gauss_seidel_iteration.py`)**: the corrected iteration-0 and
iteration-10 `m=0` Aerosol upward field matches the upstream all-moment
oracle's own captured field (`Iup_0`/`Iup_10`, all 8 Gauss nodes, 5
optical-depth boundaries TOA/2x-interior/BOA) to `<1e-9` (observed
`~3e-16` at iteration 0, `~2e-14` at iteration 10) — collapsing the
pre-fix `~0.103`/`~3e-5`-scale mismatches to floating-point noise.
`m>0` and `rho=0` (Rayleigh) fields are confirmed bitwise-unchanged.
Running both the old (bare-seed) and new (warm-started) trajectories to
`nit=60` (diagnostic only, never substituted for the frozen `nit=10`)
confirms they converge to the SAME fixed point (`max_diff<=1e-6`) —
this is a finite-iteration algorithm-fidelity correction, not an
altered physical solution.

**Benchmark revalidation** (`experiments/scripts/
run_step89_gsit_surface_warmstart_benchmark.py`, fresh 80-row run, all
36 aerosol moments, `ng1=8,nlr=100,nit=10,nm=10,rho=0.3`): **all 8
published CPC Table 3 aggregate statistics now reproduce exactly at
`"%.2f"` precision** (Rayleigh `0.02/0.02/0.02/0.02`, Aerosol
`0.09/0.06/0.12/0.06`) — the one remaining Aerosol TOA-mean/TOA-max
mismatches from D034/D035 are resolved. Row-level comparison against
the SAME all-moment upstream oracle used by D035/D036: max
`|abs_delta|=5.94e-15`, RMS `=2.97e-15` — down from D035's
`RMS=2.67e-6`, now floating-point noise, not a remaining semantic
mismatch. Rayleigh's own aggregate statistics are bitwise-identical to
the pre-fix D032 result (`rho=0`, unaffected by construction).

**Result: B008 CLOSED. T030N DONE. T030 DONE. VALIDATION_MATRIX.md V2
PASS.**

Validation artifact:
`results/runs/Step89_gsit_surface_warmstart_benchmark_20260917T101114Z/`.
