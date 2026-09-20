# Korkin GSIT Multilayer Benchmark — Specification Freeze (T040A)

Frozen provenance/mathematical specification for T040 (vertically inhomogeneous /
multilayer scalar RT), analogous to `tests/korkin/BENCHMARK_SPEC.md` for T030
(single-layer). This document is the product of **read-only inspection** of
`korkins/gsit_multilayer` (cloned into an isolated scratch workspace outside
this repository, never vendored — THIRD_PARTY_NOTICES.md) — no line of upstream
source was translated or copied into `src/`. T040B onward will implement an
INDEPENDENT solver from this specification, exactly as T030 was implemented
independently from `tests/korkin/BENCHMARK_SPEC.md`.

**No production multilayer physics exists yet. This document freezes what to
build against, not an implementation.**

---

## 1. Provenance

* **Repository:** https://github.com/korkins/gsit_multilayer
* **Branch:** `main`
* **HEAD commit:** `6f24ca35e1c139c394108e91f69d5b9a42951d66` (2026-06-04T10:52:50-04:00) — matches the commit already recorded in `THIRD_PARTY_NOTICES.md` before this task began; re-verified via a fresh `git clone` this task, no drift.
* **Retrieval date:** 2026-09-17 (this task, T040A).
* **Top-level files:** `README.md`, `main_gsit.py`, `gsit.py`, `gsitm.py`, `splittau.py`, `sglscat.py`, `sglscatup.py`, `sglscatdn.py`, `sglscatupm.py`, `sglscatdnm.py`, `srcfintup.py`, `srcfintdn.py`, `gauszw.py`, `polleg.py`, `polqkm.py`, `tree.txt`, `bmrk_data/` (four case subdirectories).
* **File hashes:** all 16 top-level files and all 19 `bmrk_data/` files hashed this task (SHA-256); benchmark-data hashes recorded in `data/benchmark/korkin_gsit_multilayer/PROVENANCE.md` (the archived copies). Source-file hashes are recorded only as an identity fingerprint (THIRD_PARTY_NOTICES.md) — the `.py` files themselves are NOT archived in this repository (read-only inspection only, per CLAUDE.md §5).

## 2. License / third-party status

**NONE VERIFIED.** No `LICENSE`/`LICENSE.md`/`COPYING` file exists in the repository root (confirmed by direct listing of a full clone). Unlike `korkins/gsit` (single-layer), this repository has no companion CPC/journal Program Summary of its own — its README cites only the single-layer paper (Korkin2022CPC) as background reading, not as a co-published artifact carrying its own license statement. **Source-code reuse is prohibited pending human review** (THIRD_PARTY_NOTICES.md). Only benchmark *data* (profiles + MYSTIC reference intensities) is archived, as numerical validation targets, never as licensed code. Read-only scientific inspection (this document) is explicitly permitted by CLAUDE.md §5 ("permit read-only scientific inspection for algorithm/provenance").

## 3. The four frozen benchmark cases

Selected in `main_gsit.py` via `bmrk_id` (repository default: `4`); README's own reported (author-computed) statistics, format `%.2f` (this task's own instruction 17, see §17 below — **not yet confirmed to be exact thresholds**, treated the same way T030's D034 correction required):

| Case | `bmrk_id` | Description | `sza` | `ng1` | `nm` | Data subdir | TOA (max/mean) | LOA (max/mean) | BOA (max/mean) |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 1 | 1 | Rayleigh only (IPRT B1) | 60° | 8 | 3 | `iprt_b1` | 0.05% / 0.02% | 0.24% / 0.06% | 0.05% / 0.02% |
| 2 | 2 | Rayleigh + gas absorption (IPRT B2) | 60° | 8 | 3 | `iprt_b2` | 0.03% / 0.01% | 0.09% / 0.02% | 0.05% / 0.01% |
| 3 | 3 | Rayleigh + gas + aerosol (IPRT B3) | 30° | 32 | 16 | `iprt_b3` | 0.05% / 0.01% | 0.27% / 0.05% | 0.39% / 0.06% |
| 4 | 4 | Case 3 + Lambertian surface (`srfa=0.3`) | 30° | 32 | 16 | `iprt_b3_lambert` | 0.05% / 0.01% | 0.20% / 0.03% | 0.33% / 0.05% |

Common to all four cases: `nit=10` (module-level constant in `main_gsit.py`, identical for every case — this task's instruction 14, confirmed, not guessed); Rayleigh depolarization factor `depf=0.03`, giving `d=(1-depf)/(1+0.5*depf)`, `xk_ray=[1.0, 0.0, 0.5*d]` (3 moments, standard depolarized-Rayleigh phase function, same functional form independently derivable from first principles — not copied from upstream, matching this project's own existing Rayleigh convention where applicable); `srfa=0.0` except Case 4 (`0.3`); `azd=[0,45,90,135,180]` degrees; `vza_up = arange(180,95-1,-5)` (18 values), `vza_dn = arange(85,0-1,-5)` (18 values).

**Note on `gsitm.py`'s own standalone `__main__` test block**: uses slightly different `nm` values (e.g. `nm=24` for its own IPRT-B3 self-test, vs. `main_gsit.py`'s `nm=16` for the SAME case) and a different, smaller local data directory (`../iprt_data_ll/...`, not `bmrk_data/`) — this is upstream's own internal development/debugging harness, NOT one of the four official cases; the authoritative case definitions are `main_gsit.py`'s own (`bmrk_id=1..4`), which is also the only driver that reads from the archived `bmrk_data/` directory and prints the official `emax`/`eavr` statistics quoted in the README. This distinction is recorded explicitly so a future task does not confuse the two.

## 4. Benchmark origin

* Cases 1-3 = IPRT benchmark cases B1, B2, B3 — **independently verified** this task against the IPRT project's own hosted intercomparison page (`libradtran.org/iprt/doku.php?id=intercomparisons:intercomparisons`, the canonical redirect target of the README's own cited URL), which lists "B1: Rayleigh scattering, standard atmosphere," "B2: Rayleigh scattering and molecular absorption, standard atmosphere," "B3: Aerosol profile" — matching exactly (REFERENCES.md `IPRT_Intercomparison`).
* Case 4 extends Case 3 with a Lambertian surface (`srfa=0.3`); its own MYSTIC run is described as new/author-run, not part of the original IPRT B1-B3 set.
* Reference intensities are MYSTIC Monte Carlo (part of libRadtran) — this specific MYSTIC/libRadtran attribution was NOT independently re-confirmed from a primary source this task (not found in the fetched IPRT page excerpt; recorded as README-stated, not independently verified — REFERENCES.md).
* Polarization is stated to be disabled in the MYSTIC runs used here (scalar comparison) — consistent with the archived `.out` files having only 4 columns (no Q/U/V Stokes components) and with `xk1000_0838_iprt_original.txt` (the IPRT project's own 6-column vector/polarization phase-matrix file) being present but UNUSED by any of the case drivers (only `xk1000_0838.txt`'s single scalar-moments column is read).
* LOA (Level of Atmosphere) = 1 km — see §9.
* **Uncertainty columns**: NONE. Every archived `RT_rad_scal_{toa,loa,boa}_ms.out` file has exactly 4 columns (`SZA AZA VZA Intensity`) — confirmed by direct inspection of all 12 files (3 levels × 4 cases, with Case 3/4 sharing no files). No photon-count or statistical-uncertainty column is present in this reduced-format data. **Consequence for the future acceptance criterion**: as with T030/D034's correction, the reported `emax`/`eavr` percentages cannot be interpreted as accounting for (or bounded by) known Monte Carlo noise — they are deterministic point-to-point relative differences against a single MYSTIC realization, whose own intrinsic statistical uncertainty is NOT quantified in the data available to this project. This must be treated as a genuine, currently-unquantified structural limitation of the acceptance criterion (mark `EVIDENCE REQUIRED` per CLAUDE.md §7 if a future task needs to distinguish "solver error" from "MYSTIC's own photon noise").

## 5. Benchmark data files — parsed structure (read-only; `data/benchmark/korkin_gsit_multilayer/`)

All files copied byte-for-byte from upstream; SHA-256 for every file recorded in `data/benchmark/korkin_gsit_multilayer/PROVENANCE.md`. Summary (see that file for the complete per-file hash table):

| File pattern | Rows | Columns | Notes |
| --- | --- | --- | --- |
| `iprt_b1/taur.txt` | 31 data rows (+1 header), levels `hkm=30..0` | `hkm, tau_ray(layer), tau_ray(cumulative profile)` | Per-LEVEL rows; column 1 is PER-LAYER optical depth (row `hkm=30`/TOA is exactly `0.0`, no layer above TOA); column 2 is a redundant cumulative sum, unused by any driver. |
| `iprt_b2/taur_taug.txt` | 32 lines (1 header + 31 data rows) | `hkm, tau_ray, profile, tau_gas, profile` | 5 columns; driver reads column 1 (Rayleigh, per-layer) and column **3** (gas, per-layer) — column indices 2/4 are cumulative, unused. |
| `iprt_b3{,_lambert}/taur_taug_taua.txt` | 31 data rows (+1 header) | `km, tau_ray, tau_gas, tau_aer` | 4 columns, all per-layer (no cumulative columns this time); byte-identical between Case 3 and Case 4 (confirmed by SHA-256). |
| `iprt_b3{,_lambert}/xk1000_0838.txt` | 1000 data rows (+1 header) | `k, xk=(2k+1)*g_k` | Single shared aerosol phase-function-moment array, `l=0..999`, applied identically to every aerosol-bearing layer (mixed with Rayleigh per-layer by scattering-optical-depth weight, §13). Byte-identical between Case 3 and Case 4. |
| `iprt_b3/xk1000_0838_iprt_original.txt` | 1000 rows, no header | 6 columns (unlabeled) | The IPRT project's own original vector/polarization phase-matrix expansion coefficients — NOT read by any case driver (scalar-only benchmark); archived for provenance/reference only. |
| `{case}/RT_rad_scal_toa_ms.out` | 90 rows | `SZA, AZA, VZA, Intensity` | `90 = 18 (VZA_up) × 5 (AZA)`; no header line. |
| `{case}/RT_rad_scal_loa_ms.out` | 180 rows | `SZA, AZA, VZA, Intensity` | `180 = 36 (VZA_up + VZA_dn) × 5 (AZA)` — LOA reports BOTH hemispheres (an internal level sees radiance going both up and down). |
| `{case}/RT_rad_scal_boa_ms.out` | 90 rows | `SZA, AZA, VZA, Intensity` | `90 = 18 (VZA_dn) × 5 (AZA)`. |

Finiteness/positivity: not yet exhaustively re-verified numerically by an automated test at the time of this freeze document's writing — see `tests/korkin/test_multilayer_benchmark_data.py` (T040A, this task) for the actual executed ingestion/parsing tests, which DO check finiteness and positivity (mirroring T030B/`parse_reference_table`'s own hard checks) and were run before this document was finalized.

Row-order convention (confirmed structurally, not merely assumed): `main_gsit.py` reads each `.out` file's 4th column and reshapes it as `.reshape(naz, n_vza).T` — i.e. the file's own row order is AZA-outer / VZA-inner (all `n_vza` VZA values for AZA=0 first, then all for AZA=45, etc.), confirmed consistent with the row counts above (90 = 5 blocks of 18; 180 = 5 blocks of 36).

## 6. Vertical atmospheric inputs, per case

All four cases share the SAME vertical grid convention: **31 levels, `hkm = 30, 29, ..., 1, 0` km (TOA to BOA, 1 km spacing)** — this is the standard IPRT B1-B3 vertical grid, confirmed directly from the row count (31) and the explicit `hkm` column values in every profile file (not inferred). `nlro = 30` physical (optical) layers.

| Parameter | Case 1 | Case 2 | Case 3 | Case 4 |
| --- | --- | --- | --- | --- |
| Altitude grid | 30..0 km, 1 km steps (31 levels) | same | same | same (identical file to Case 3) |
| `nlro` (physical layers) | 30 | 30 | 30 | 30 |
| Rayleigh OD profile | `taur.txt` col 1 | `taur_taug.txt` col 1 | `taur_taug_taua.txt` col 1 | same as Case 3 |
| Gas-absorption OD profile | none (zeros) | `taur_taug.txt` col 3 | `taur_taug_taua.txt` col 2 | same as Case 3 |
| Aerosol OD profile | none (zeros) | none (zeros) | `taur_taug_taua.txt` col 3 | same as Case 3 |
| Aerosol single-scattering albedo | N/A | N/A | `0.787581` — a SINGLE SCALAR, uniform across every aerosol-bearing layer, NOT a per-layer array | same, `0.787581` |
| Aerosol phase moments | N/A | N/A | `xk1000_0838.txt`, 1000 moments, a SINGLE SHARED array for every layer (not per-layer distinct) | same array |
| Rayleigh phase moments | `[1.0, 0.0, 0.5*d]`, `d=(1-0.03)/(1+0.015)` | same | same | same |
| Surface albedo (`srfa`) | 0.0 | 0.0 | 0.0 | 0.3 |
| Solar zenith angle | 60° | 60° | 30° | 30° |
| `ng1` (Gauss nodes/hemisphere) | 8 | 8 | 32 | 32 |
| `nm` (Fourier orders) | 3 | 3 | 16 | 16 |
| `nit` (GS iterations) | 10 | 10 | 10 | 10 |
| Wavelength | Not explicit in any file inspected — UNRESOLVED, mark `EVIDENCE REQUIRED` before any wavelength-dependent claim (e.g. Rayleigh-optical-depth-to-wavelength conversion) is made in T040B+. IPRT B1-B3 are published at a specific nominal wavelength per the IPRT case definitions; this project has not yet retrieved that value from a primary IPRT source. | same | same | same |

**Per-layer combination** (identical formula for Cases 2-4, from `main_gsit.py`/`gsitm.py`, both independently re-derivable from standard mixing-rule physics, not merely copied):

```
tau_sca_aer[i] = ssa_aer * tau_aer[i]
tau_abs_aer[i] = max(tau_aer[i] - tau_sca_aer[i], 0)
tau_sca[i]     = tau_ray[i] + tau_sca_aer[i]
tau_abs[i]     = tau_gas[i] + tau_abs_aer[i]
tau[i]         = tau_sca[i] + tau_abs[i]
ssa[i]         = tau_sca[i] / tau[i]

wray[i] = tau_ray[i] / tau_sca[i]         # Rayleigh fraction of layer's OWN scattering OD
waer[i] = max(0, 1 - wray[i])             # aerosol fraction
xk[i, k] = wray[i]*xk_ray[k] + waer[i]*xk_aer[k]   for k < len(xk_ray)
xk[i, k] = waer[i]*xk_aer[k]                        for k >= len(xk_ray)
```

This is the standard scattering-optical-depth-weighted phase-function mixing rule for multiple co-located scattering species — independently re-derivable from the definition of the phase function as a scattering-probability-weighted average, NOT Korkin-specific. **A hard future reduction invariant** (§19.C, this task's item 19): setting `tau_aer=tau_gas=0` for every layer must reduce this pipeline exactly to a pure-Rayleigh multilayer atmosphere.

## 7. Optical-depth coordinate convention — comparison with T030

| | T030 (single-layer) | T040 (multilayer, `gsit_multilayer`) |
| --- | --- | --- |
| `tau=0` at TOA? | Yes | Yes (`taue[0]=0`, `Tsun[0]=1`) |
| `tau` increasing direction | Downward (TOA→BOA) | Downward (same) |
| Layer-boundary definition | `nlr` element layers between TOA/BOA (T030E), uniform `dtau0/nlr` split of the WHOLE homogeneous column | `nlro` PHYSICAL (optically distinct) layers, each independently further split into element sub-layers of `dtau<=dtau_max` (§8) |
| Optical properties | Constant for the WHOLE column (single homogeneous layer) | Constant PER PHYSICAL LAYER; element sub-layers inherit their parent physical layer's properties unchanged (via `mask[]`, never interpolated) |
| Level vs. layer indexing | `tau_boundaries[0..nlr]`, `nlr+1` interfaces | Analogous: `nlv=nlr+1` element-level array, PLUS a separate physical-level index (`nlvo=nlro+1`) mapped into the element grid via cumulative `ndtau` sums (§8/§9) |

**No convention difference found** in the fundamental `tau=0`-at-TOA / downward-increasing choice — T040 is a direct generalization of T030's own convention to multiple physical layers, not a different coordinate system. The ONLY new machinery is the physical-layer/element-layer distinction (§8) and its associated `mask`/`ndtau` bookkeeping, which T030 (a single homogeneous layer) never needed.

**Quadrature/full-vector node ordering DIFFERS and must NOT be copied blindly**: `gsit_multilayer`'s own `mug = concatenate((-mup, mup))` (ascending block **NOT reversed**) differs from this project's own already-validated T030C/D013 convention, `mu_full = concatenate((-mu_hemisphere[::-1], mu_hemisphere))` (ascending block REVERSED). T040 must continue using THIS PROJECT'S OWN T030C convention (already validated, `quadrature.py`, `DoubleGaussQuadrature`) — reusing `double_gauss_hemisphere_quadrature` unchanged — rather than adopting upstream's different ordering. This also means upstream's own "T/R block-reuse trick" (§11) relies on ITS OWN ordering choice and is not directly transferable, exactly as T030L1/D026 already found and flagged for the single-layer case.

## 8. `splittau.py` — mathematical specification (NOT translated; independently specified here)

For each physical layer `i` (0-indexed, `i=0..nlro-1`) with optical depth `tau[i] > 0` and a single frozen threshold `dtau_max=0.01` (module-level constant in `gsit.py`, identical for every one of the four cases — confirmed, not per-case):

```
nel[i]      = ceil(tau[i] / dtau_max)          # number of element sub-layers, >= 1
dtau_sub[i] = tau[i] / nel[i]                  # EVEN split: every sub-layer of physical layer i
                                                # gets the SAME optical depth dtau_sub[i] <= dtau_max
                                                # (equality only when tau[i] is an exact multiple)
```

The full element-layer array is the concatenation, in physical-layer order, of `nel[i]` copies of `dtau_sub[i]` for each `i`; a parallel `mask[]` array of the same total length records, for every element sub-layer, which physical layer `i` it belongs to (`mask[j]=i`); `ndtau[i]=nel[i]` records the per-physical-layer sub-layer COUNT (used later for level-index mapping, §9).

**Why**: a single physical layer may have `tau[i]` far exceeding `dtau_max` (optically thick), and the underlying GS sweep's own per-layer approximations (the same `O(dtau)` midpoint-source-averaging approximation already characterized for T030, T030L0/D025 item 3, T030L3/D028) accumulate error proportional to `dtau` — subdividing keeps each element's own local error bounded regardless of how optically thick the parent physical layer is. This directly explains the single-layer repository's own explicit warning (cited in this task's background) that a uniform-`dtau` element grid sized for the WHOLE column can be inadequate when different physical layers have very different optical properties — `splittau` solves this by sizing each physical layer's OWN subdivision independently, rather than using one global element count for the whole atmosphere.

**Cumulative-tau mapping**: trivial concatenation in physical-layer order — no re-ordering, no renumbering beyond the simple running index. **Inheritance of optical properties**: NOT interpolated — every element sub-layer of physical layer `i` uses physical layer `i`'s own `ssa[i]`/`xk[i,:]` UNCHANGED (via the `mask[]` lookup at every point `wpij`/`ssa` is needed inside the GS sweep, §11) — i.e. optical properties are **layer-constant** at the ELEMENT level too, simply inherited identically from the parent physical layer, exactly as T030E's own single-homogeneous-layer element grid already assumed (generalized here to multiple distinct physical layers rather than one).

**Preservation of requested internal levels**: `splittau` itself does not know about output-request levels at all — it operates purely on the `tau[]` array of physical-layer optical depths. The mapping BACK from a physical LEVEL index (a boundary between two physical layers, or TOA/BOA) to its corresponding ELEMENT-level index is computed separately, in `gsit.py`, as `idx_ilvo = sum(ndtau[0:ilvo])` (§9) — an EXACT integer cumulative sum, never an interpolation, because every physical-layer boundary is by construction also an element-layer boundary (splitting only ever happens STRICTLY WITHIN a physical layer, never across one).

## 9. LOA = 1 km handling

**Answered directly from data + code, not inferred**:

* Is 1 km guaranteed to be an original physical boundary? **YES** — every profile file (`taur.txt`, `taur_taug.txt`, `taur_taug_taua.txt`) has an explicit row with `hkm=1` at index 29 (0-based, out of 31 rows `hkm=30..0`) — confirmed by direct inspection of the file contents, not merely by the code's own hardcoded comment.
* Is it introduced by splitting? **NO** — it is a genuine input LEVEL from the archived profile file, present before `splittau` ever runs.
* Is intensity evaluated directly at a solver boundary? **YES** — `main_gsit.py`: `I1updn = vstack([Iup[nlvo-2,:,:], Idn[nlvo-2,:,:]])` with `nlvo=31` (so index 29, matching `hkm=1`'s row position exactly) — read directly from the assembled PHYSICAL-level output array `Iup`/`Idn` (already mapped from the finer element grid via `idx_ilvo=sum(ndtau[0:ilvo])`, §8), never interpolated.
* Is interpolation ever used? **NO** anywhere in this pathway — the physical-level index IS an exact element-level index by construction (§8).
* Which upward/downward quantities are reported there? **BOTH** — `Iup[nlvo-2,:,:]` (upward-going radiance AT that internal level) and `Idn[nlvo-2,:,:]` (downward-going radiance at the SAME level), vertically stacked before comparison against `I_bmrk_loa` (which itself has `36=18+18` rows for exactly this reason, §5).

`gsitm.py`'s own standalone test block independently hardcodes `ix_hkm_1km=29 # by definition` — a second, independent confirmation of the same row-index fact from a DIFFERENT file in the same repository, not a single point of failure in this verification.

## 10. Multilayer exact single scattering (`sglscat.py`/`sglscatup.py`/`sglscatdn.py`) — mathematical specification

Computed ONCE per case (not per Fourier order), directly on the ORIGINAL physical-layer grid (`nlro` layers, never the finer element grid), using the FULL (untruncated) phase-function moments and the FULL scattering-angle cosine (never a Fourier-truncated reconstruction) — structurally identical in spirit to T030H/T030I's own "exact, full, closed-form single scattering, accumulated layer-by-layer" design, now generalized across physical layers with DIFFERING optical properties:

**Downward** (descending, `mu>0`), for physical layer `i` (`0<=i<nlro`), boundary-to-boundary:

```
I1dn[i+1] = I1dn[i] * exp(-tau[i]/mu) + I11dn[i]
I11dn[i]  = ssa[i]*p_i(mu,mu0,phi) * mu0/(mu0-mu) * (exp(-taue[i]/mu0) - exp(-(taue[i]+tau[i])/mu))   [mu != mu0]
          = ssa[i]*p_i(mu,mu0,phi) * (tau[i]/mu0) * exp(-taue[i]/mu0)                                  [mu == mu0, degenerate]
```

where `taue[i]` is the CUMULATIVE physical optical depth to the TOP of layer `i` (`taue[0]=0`), `p_i(mu,mu0,phi)` is the FULL (azimuth-dependent) phase function reconstructed from layer `i`'s own moments via the scattering-angle cosine `nu=mu*mu0 + sqrt(1-mu^2)*sqrt(1-mu0^2)*cos(phi)` and `polleg` (ordinary Legendre, exactly T030F's own reconstruction, generalized per-layer). This is ALGEBRAICALLY IDENTICAL in structure to T030H/T030I's own closed form, with the SAME `expm1`-stabilization concern applicable (upstream does not explicitly stabilize this particular branch; T040's own independent implementation should reuse T030H/T030I's already-validated stable formulation, per this task's item 21's "reduce to T030" goal).

**Upward** (ascending, `mu<0`), analogous, propagating BOA→TOA, boundary condition `I1up[nh-1,:,:] = (srfa/pi)*mu0*Tsun[nh-1]` when `srfa>0` (the SAME direct-beam Lambertian surface-reflection formula as T030J, with `Fo=1` here rather than T030's `I0=2*pi`, giving `(rho/pi)*mu0*exp(-tau0/mu0)*Fo = (rho/pi)*mu0*exp(-tau0/mu0)` directly, no leading factor of `2`).

**Reduction to T030 (hard future invariant, §19.A)**: setting `nlro=1` (a single physical layer spanning the whole column) must make `sglscat`'s own recurrence reduce EXACTLY to T030H's whole-atmosphere closed form, and `nlro>1` with IDENTICAL `ssa`/`xk` in every physical layer must reduce exactly to the SAME single-layer result computed with `tau0 = sum(tau[i])` (T030I's own already-validated "exact partition invariance," D022, generalized here from element-layer partitioning within one physical layer to partitioning across physical-layer boundaries too — this project's own T030I finding directly predicts this must hold, and it becomes a hard T040D/T040E test).

## 11. Multilayer Gauss-Seidel decomposition (`gsitm.py`) — implementation-neutral specification

**State arrays** (per Fourier order `m`, computed by ONE call to `gsitm`): `Iup[nlv, ng1]`, `Idn[nlv, ng1]` — element-LEVEL indexed (`nlv=nlr+1`, `nlr`=total element-layer count across ALL physical layers), single-hemisphere-magnitude indexed (`ng1`, NOT a packed `2*ng1` vector — see below).

**Per-physical-layer scattering operator**: for each PHYSICAL layer `i` (`0<=i<nlro`, only `nlro` distinct operators needed, reused by every element sub-layer sharing that physical layer via `mask[]`):

```
wpij[i, a, b] = w_full[b] * sum_l( xk[i,l] * P_l^m(mug[a]) * P_l^m(mug[b]) )     a,b = 0..2*ng1-1
```

(`P_l^m` = ordinary Legendre for `m=0`, `polqkm`'s associated-Legendre-like `Q_l^m` for `m>0` — the SAME polynomial families and recursions T030D/D014-D016 already independently derived and validated; `polleg`/`polqkm`'s upstream formulas were read and found to match the ALREADY-VALIDATED T030D recursions structurally, not merely assumed to match). This is the FULL, un-truncated-by-hemisphere phase-moment-weighted quadrature matrix — mathematically the SAME object as T030L1's own `build_diffuse_scattering_operator_rt`'s `W` matrix, EXCEPT the `omega0/2`-style single-scattering-albedo scaling is NOT baked into `xk` here; instead, `wpij` is built from RAW (`ssa`-unscaled) moments and `0.5*ssa[i]` is multiplied in separately at every use (§16 — a pure re-factoring, not a different physical scaling, given the different `I0`/`Fo` convention chosen here, see §16).

**Downward sweep**, for element layer `j` (`0<=j<nlr`, physical layer `i=mask[j]`):

```
Iup05 = 0.5*(Iup[j,:] + Iup[j+1,:])
Idn05 = 0.5*(Idn[j,:] + Idn[j+1,:])
J     = 0.5*ssa[i] * ( R[i]@Iup05 + T[i]@Idn05 )      where T[i]=wpij[i,0:ng1,0:ng1], R[i]=wpij[i,0:ng1,ng1:2ng1]
Idn[j+1,:] = Idn[j,:]*exp(-dtau[j]/mup) + I11dn[j,:] + (1-exp(-dtau[j]/mup))*J
```

**Upward sweep**, analogous with `T`/`R` swapped (`J=0.5*ssa[i]*(T[i]@Iup05 + R[i]@Idn05)`), plus the BOA boundary (m=0 only, `srfa>` a small threshold `0.0001`):

```
Iup[nlv-1,:] = 2*srfa*dot(Idn[nlv-1,:], mup*w) + 4*srfa*mu0*exp(-tau0/mu0)
```

— structurally IDENTICAL to T030L3/D028's own BOA boundary formula (`2*rho*sum(w*mu*I_down_BOA) + direct_term`), with a different leading constant on the direct term (`4` here vs. `2` in T030) tracing DIRECTLY to the different internal-normalization choice (`Fo=4*pi` here vs. `I0=2*pi` in T030, §16) — NOT a different physical formula.

**Local (per-element-layer) first-order term** `I11dn[j,:]`/`I11up[j,:]`: computed via `sglscatdnm`/`sglscatupm` at the LOCAL element-layer thickness `dtau[j]`, using physical layer `i=mask[j]`'s own `ssa[i]*p_i^m(mu,mu0)` — mathematically identical in role and structure to T030L2's own per-layer local first-order term (`atmosphere_single_scattering_fourier_downward`/`_upward` evaluated at `delta_tau`), generalized here to allow different `ssa`/`p^m` per PHYSICAL layer.

**Iteration/convergence semantics**: exactly `nit` complete sweeps, no adaptive stopping (a plain `for itr in range(nit)` loop) — identical structure to T030L4/D029's own frozen semantics. `nit=0` returns the initial guess (`I1up`/`I1dn`) UNCHANGED, per `gsitm`'s own explicit docstring note ("nit=0: single scattering will be returned").

**Convergence/dimensions/indexing summary**: Fourier order loop is OUTSIDE `gsitm` (in `gsit.py`, `for m in range(nm)`), each call independent/stateless across `m` (fresh `wpij`/`I1up`/`I1dn`/`Iup`/`Idn` every call) — exactly matching T030N's own `solve_fourier_orders`'s "fresh state per Fourier order" design (already validated).

**What can reuse validated T030 modules unchanged**:

* `polleg`/`polqkm` — reuse T030D's own `legendre.py` recursions directly (already validated, D014-D016), just evaluated per-physical-layer instead of once globally.
* `double_gauss_hemisphere_quadrature` (T030C) — reuse UNCHANGED; do NOT adopt upstream's un-reversed `mug` ordering (§7).
* `build_diffuse_scattering_operator_rt` (T030L1) — reuse UNCHANGED, called once PER PHYSICAL LAYER (using that layer's own `xk_rt=(omega0/2)*xk`, T030G's own convention, kept — §16) instead of once globally; `mask[]` then selects which of the `nlro` pre-built `W` matrices an element layer uses.
* `atmosphere_single_scattering_fourier_downward`/`_upward` (T030L2) — reuse UNCHANGED as the per-element-layer local first-order term, called with each element layer's OWN `delta_tau` and its physical layer's `xk_rt`.
* `direct_beam_lambertian_reflection_boa` / `direct_surface_warm_start_upward` (T030J, Step 89/D037) — reuse UNCHANGED for the BOA boundary and `m=0` warm start (§12) — T030's own internal `I0=2*pi` convention and this formula's own `2*rho*mu0*exp(-tau0/mu0)` structure are UNCHANGED by going multilayer; `tau0` is simply the TOTAL column optical depth as before.
* `one_gauss_seidel_sweep` (T030L3) — the SWEEP RECURRENCE structure generalizes directly (attenuation + local first-order + midpoint-averaged diffuse source), but the function itself must be GENERALIZED (not reused as-is) to accept a PER-ELEMENT-LAYER `W`/`ssa`/`xk` (via a `mask`-like mechanism) rather than a single global `W`/`xk_rt` — this is real new work for T040G, not a drop-in reuse.
* `gauss_seidel_fourier_order` (T030L4) — analogous generalization needed for T040H (multilayer `nit`-loop driver, PLUS building `nlro` distinct `W` matrices once per Fourier order instead of one).
* `arbitrary_direction_source_function_integration` (T030M) — the RECURRENCE generalizes directly (§15), but must be extended to return the FULL vertical profile in one call (not just one requested boundary), since LOA (an internal level) is a required output — new work for T040I.
* `benchmark_adapter.py` (T030N) — the OVERALL PATTERN (parse table, solve per Fourier order, reconstruct, compare) generalizes directly; the actual code needs a new multilayer-specific adapter (T040J) since the reference-table format, TOA/LOA/BOA triple-comparison, and per-case geometry are all different from T030's single TOA/BOA pair.

## 12. Surface warm-start semantics — traced, not assumed

**CONFIRMED, directly from code (`gsitm.py`)**: the multilayer `m=0` initial guess `I1up[nlv-1,:]` is set to `4.0*srfa*mu0*Tsrf` (the direct-beam Lambertian surface term, in this repository's own `Fo=4*pi` internal units) BEFORE the iteration loop begins, i.e. the SAME "fold the direct-surface term into the m=0 seed" convention this project's own Step 89/D036-D037 (T030) independently discovered was the PUBLISHED single-layer GSIT's own seed convention — and which this project's OWN T030 implementation now also uses (`direct_surface_warm_start_upward`, `gauss_seidel_iteration.py`). **This is strong independent cross-confirmation that Step 89's design choice is the right one to carry forward into T040**, not a coincidence: `nit=0` in THIS multilayer repository ALSO returns "single scattering" (per its own docstring), which for `m=0,srfa>0` includes this warm-started direct-surface term — matching T030 Step-89's own "preferred" `nit=0` semantics choice (return the fully-constructed initial GS state at `nit=0`) exactly, independently confirmed here by a SEPARATE repository/codebase.

The multilayer BOA boundary applied EVERY subsequent sweep (`Iup[nlv-1,:] = 2*srfa*dot(Idn[nlv-1,:],mup*w) + 4*srfa*mu0*Tsrf`) recomputes the SAME direct term fresh every iteration (never accumulating it), exactly matching T030L3's own already-validated "no double counting" property (D028) — this project's own Step-89 no-double-count hard test (`test_no_surface_double_counting_boa_matches_single_application_formula`) directly generalizes to this case.

## 13. Fourier / phase-moment semantics

* Number of moments: Rayleigh always 3 (`xk_ray`); aerosol case-dependent (1000 available in `xk1000_0838.txt`, only `nk=min(nxk, 2*ng1)` used inside the GS solve for multiple scattering).
* Number of Fourier orders (`nm`): 3 (Cases 1-2), 16 (Cases 3-4) — a per-case configuration value, not derived from `nxk`/`ng1` automatically (module docstring: `nm <= ng2 = 2*ng1`, an upper-bound constraint, not an automatic choice).
* Per-layer moment arrays: aerosol moments are a SINGLE SHARED array across every aerosol-bearing layer (NOT differing by layer) — only the MIXING WEIGHT (`wray`/`waer`, §6) varies per layer, since `ssa_aer` is also a single scalar. Rayleigh moments are likewise a single, wavelength/depolarization-derived array shared by every layer. **No case in this benchmark exercises genuinely per-layer-DISTINCT phase-function moment arrays** — this is a real gap for T040's own future test coverage (a case with per-layer-varying aerosol properties would be a stronger test of the `mask`-based per-physical-layer `W`/`xk` machinery, worth adding as a project-internal synthetic test even though no official benchmark case needs it).
* Truncation: `nk=min(nxk, 2*ng1)` applied ONLY to the moments passed into the GS multiple-scattering solve (`xk[:,0:nk]`, passed into `gsitm`); the EXACT single-scattering routine (`sglscat`) always receives the FULL, untruncated `xk`/`nxk` — the SAME "surgical" truncation pattern D035 already found and confirmed for the single-layer repository, now confirmed here too, independently, in a SECOND codebase. ~~T040's own production implementation must, per the same reasoning D033/D035 already established for T030, use the FULL (untruncated) moment set for BOTH exact single scattering and the GS solve — i.e. do NOT adopt this truncation into the production path (an "AS-PUBLISHED/REFERENCE" characteristic to note for provenance parity with the reference, not a design choice to copy).~~ **CORRECTED (T040F, DECISIONS.md D043)**: this blanket recommendation incorrectly extended T030's own single-layer-specific reasoning (a PUBLISHED CPC table exists that was generated WITHOUT truncation, D033/D035) to the multilayer case without checking whether that premise holds here. It does not: `gsit_multilayer` has no separate published table (§2) — the README's own reported statistics were themselves generated BY `main_gsit.py`'s own truncating GS solve. T040's production diffuse/GS operator (T040F, `fourier_scattering.py`) therefore DOES apply `nk=min(len(xk_eff),2*ng1)` truncation, exactly reproducing what generated the only available reference numbers; T040E's exact single scattering (`single_scattering.py`) remains fully untruncated, unchanged — only the GS-operator recommendation above is revised, not the exact-single-scattering point in this same bullet.

## 14. Iteration semantics

* `nit=10`, fixed, identical for ALL FOUR cases (a single module-level constant in `main_gsit.py`, confirmed by direct reading, not per-case).
* Not convergence-based — a plain `for itr in range(nit)` loop, no adaptive stopping (module docstring confirms "method of Gauss-Seidel iterations" with a fixed count, matching T030L0/D025's own frozen semantics exactly).
* `nit=0` returns the initial guess (single scattering, INCLUDING the `m=0` surface warm start when `srfa>0` — §12), per `gsitm`'s own explicit docstring note.
* Surface warm-start included: YES, for `m=0` and `srfa>0.0001` (§12).
* Sweeps performed: `10` complete downward+upward sweep pairs, per Fourier order, per case — `nm × nit` total sweep-pairs per case (e.g. Case 3/4: `16×10=160`).

## 15. Source-function integration (`srcfintup.py`/`srcfintdn.py`) — TOA/LOA/BOA evaluation

Both functions return the FULL vertical profile (`I2[nlv]`, every element level) in ONE call, for one Fourier order `m` and one requested (generally non-Gauss-node) `mu` — a genuine generalization beyond T030M's own single-boundary-per-call design (needed here because LOA, an INTERNAL level, must be reported alongside TOA/BOA, unlike T030's single-layer TOA/BOA-only scope).

**Downward** (`srcfintdn`), recurrence:

```
I2dn[0] = 0                                        # TOA boundary
J[j]    = 0.5*ssa[mask[j]] * dot(wpij[mask[j],:], Ig05[j,:])
I2dn[j+1] = I2dn[j]*exp(-dtau[j]/mu) + (1-exp(-dtau[j]/mu))*J[j]
```

where `Ig05[j,:]` is the midpoint-averaged FULL (`2*ng1`-packed) Gauss-node field from `gsitm`'s own OUTPUT (`Im_up`/`Im_dn`, the TOTAL single+multiple solution — NOT a 2+-only quantity). **No local single-scattering term is added inside this recurrence** (explicit code comment: "SS is neither added nor subtracted") — this directly (and provably, by linearity of the diffuse-source operator) produces the 2+-only field DIRECTLY, without ever needing an "add total, then subtract single" step. This is ALGEBRAICALLY EQUIVALENT to T030M's own "build total via local_ss + diffuse source, then subtract the independently-evaluated exact single-scattering closed form" approach (the local_ss terms cancel exactly under subtraction) — confirmed by direct algebraic reasoning in this task (§15 of this document), not merely observed to give similar numbers. T040I may adopt either the T030M-style "build total, subtract" pattern (safer reuse of already-validated code) or this more direct "never add, so never need to subtract" pattern — a design decision for T040I, both are mathematically proven equivalent here.

**Upward** (`srcfintup`), analogous, with the diffuse-surface-only BOA boundary `I2up[nlv-1] = 2*srfa*dot(Igboa, mup*wg_up)` (explicit comment: "no direct sunbeam bouncing" — the direct-beam surface term is excluded here since it is already fully accounted for inside `I1up` from `sglscat`, matching T030M's own already-validated no-double-count convention).

**TOA/BOA evaluation**: for TOA, `I2dn[0]=0` trivially (no diffuse contribution above the atmosphere) so only `I1up[0,:,:]` (exact single scattering) matters at TOA; for BOA, both `I1dn[nh-1]` and `I2dn[nlv-1]` (mapped through `ndtau`, §9) contribute. **LOA evaluation**: the SAME recurrence, evaluated at the internal PHYSICAL level's own mapped element-index (`idx_ilvo`, §9) — no special-casing distinguishes an internal level from a boundary level in this recurrence; only the FINAL indexing/extraction (`gsit.py`'s `for ilvo in range(nlvo): idx_ilvo=sum(ndtau[0:ilvo])`) treats them uniformly.

## 16. Normalization — independently re-derived, NOT inherited from T030

**Two distinct internal normalization constants are used, by explicit code evidence (not by any external documentation)**:

1. **Exact single scattering (`sglscat.py`/`sglscatup.py`/`sglscatdn.py`)**: module docstring states directly, "**TOA irradiance (flux) Fo = 1**." Confirmed by the surface-reflection formula used there, `I1up[nh-1,:,:] = (srfa/pi)*mu0*Tsun[nh-1]` — the standard `(rho/pi)*mu0*Fo*exp(-tau0/mu0)` formula with `Fo=1` substituted directly, giving NO leading numeric factor at all (unlike T030's `2*rho*mu0*exp(-tau0/mu0)`, which carries T030's own `I0=2*pi` choice's leading `2`). `sglscatup.py`/`sglscatdn.py`'s own elementary formulas divide their raw computation by `4*pi` INSIDE the function ("TOA scaling factor: Fo=1.0"), confirming the UNDERLYING raw formula they compute from is built assuming `Fo=4*pi` and is converted to `Fo=1` output units IMMEDIATELY, per call.

2. **Fourier/multiple-scattering solve (`gsitm.py`, `sglscatdnm.py`/`sglscatupm.py`, `srcfintup.py`/`srcfintdn.py`)**: `sglscatdnm.py`/`sglscatupm.py` state directly, "**Fo = 4pi — scaling for Fo = 1 happens later, in gsit(...)**." Confirmed by the BOA boundary's own leading constant `4.0*srfa*mu0*Tsrf` (comment: `"Fo*rho/pi = 4pi*rho/pi=4"`) and by `gsit.py`'s own final combination, `Iup[ilvo,:,:] = I1up[ilvo,:,:] + I2up[idx_ilvo,:,:]/four_pi` — I1 (exact single scattering) is added WITHOUT further conversion (already `Fo=1`); I2 (the Fourier/GS multiple-scattering result) IS divided by `4*pi` at this single point, converting it from its own internal `Fo=4*pi` working convention to the final `Fo=1` output convention.

**Reconciliation** (this task's own independent derivation, not upstream's stated reasoning): choosing `Fo_internal=4*pi` for the Fourier-decomposed pipeline makes the standard `omega0/(4*pi)*Fo` azimuthal-averaging factor equal exactly `omega0` (no leftover `1/2` or other fraction) — i.e. `wpij`/`ssapm` in `gsitm.py`/`sglscatdnm.py`/`sglscatupm.py` use RAW (`ssa`-scaled only, never `omega0/2`-prescaled) moments directly, with the `0.5*ssa` factor applied explicitly at every USE inside the sweep (§11) rather than baked into the moments once upfront (T030G's own `apply_single_scattering_albedo_scaling`/`xk_rt=(omega0/2)*xk` choice). **These are mathematically EQUIVALENT choices of where to place the SAME scaling factor**, not different physics — `0.5*ssa[i]*wpij[i]` here is the exact same numeric quantity as T030's `W` built from `xk_rt=(ssa/2)*xk`. T040's OWN production implementation is free to choose EITHER factoring; this project already has a validated `xk_rt=(omega0/2)*xk` convention (T030G/D019/D020) and `apply_single_scattering_albedo_scaling`, so **T040 should REUSE that convention unchanged** (reuse T030G/T030L1/T030L2/T030J as listed in §11) rather than adopt `Fo=4*pi`/raw-moments — the two are provably interchangeable, and reusing the already-validated T030 convention avoids re-deriving and re-validating an equivalent-but-differently-factored scaling from scratch.

**Explicit test/spec requirement for T040 (this task's instruction 16)**: T040's production pipeline will use T030's OWN `I0=2*pi`/`xk_rt=(omega0/2)*xk` internal convention (reused, unchanged) for BOTH exact single scattering AND the Fourier/GS multiple-scattering solve — UNLIKE `gsit_multilayer`'s own two-different-internal-conventions architecture (§ this section). A SINGLE final `BENCHMARK_UNIT_FLUX_CONVERSION_FACTOR = 1/TOA_INCIDENT_FLUX_I0` conversion, applied ONCE to the fully-assembled `I_single+I_2plus` sum — exactly T030N/D032's own already-validated pattern — is expected to suffice, and must be independently re-verified (not assumed) once T040's own multilayer benchmark adapter (T040J) is built, comparing against the archived MYSTIC reference values (which are presumably already in `Fo=1`-equivalent physical units, i.e. directly comparable after this SAME conversion — to be confirmed empirically in T040J, not assumed here).

## 17. Benchmark error semantics — do NOT repeat the T030 mistake

From `main_gsit.py`'s own printed statistics (the SAME formula at TOA/LOA/BOA, and in `sglscat.py`'s/`gsitm.py`'s own standalone test blocks):

```
rerr = 100.0 * abs(sim/ref - 1.0)     # per-row, elementwise over ALL (VZA, AZA) pairs at that level
emax = max(rerr)
eavr = mean(rerr)
print(f"...: emax = {emax: .2f} %, eavr = {eavr: .2f} %")
```

This is ALGEBRAICALLY IDENTICAL to T030's own `relative_error_percent_official_form` (`abs(100*(sim/ref-1))`, confirmed equivalent to this project's own `relative_error_percent` for `ref>0`, D034) — **max/mean are computed over ALL geometries at a given level combined (all AZA × all VZA), not broken out per-azimuth or per-hemisphere separately** (`np.amax`/`np.average` over the full 2-D `(nvza, naz)` array). **Display precision is Python's `"%.2f"`-equivalent** (the ` .2f` format spec), the SAME rounding-display convention T030's D034 correction already established.

**Per this task's own explicit instruction ("do NOT repeat the T030 mistake of treating rounded display numbers as exact ceilings")**: the README's Case 1-4 numbers in §3 above are the AUTHOR's OWN REPORTED, ROUNDED statistics (exactly the D034 finding for the single-layer case) — NOT independently-declared exact `<=` acceptance thresholds. **T040's own future acceptance criterion (T040K) must use the CORRECTED reproduction criterion from the start** (`reproduces_reported_two_decimal_statistic`-style: does OUR OWN independently-computed statistic, formatted the same `"%.2f"` way, reproduce the source's own reported two-decimal string?) — never a literal `<=` gate, avoiding T030's own multi-decision detour (D031→D032→D033→D034) by applying the lesson learned up front.

## 18. Benchmark structure — geometries per case

All four cases share the SAME geometry grid: `naz=5` (`azd=[0,45,90,135,180]`), `nup=18` (`vza_up`, TOA/LOA-upward), `ndn=18` (`vza_dn`, BOA/LOA-downward), `nvz=36` (LOA combined). Per-case TOA observations: `18×5=90`; LOA: `36×5=180`; BOA: `18×5=90`. Total per case: `360` reference intensities; across all four cases: `1440`. Original row ordering (AZA-outer, VZA-inner, §5) frozen and must be preserved exactly by any future parser (`tests/korkin/test_multilayer_benchmark_data.py`, this task, verifies row counts structurally; full geometry-label cross-verification against each file's own printed SZA/AZA/VZA columns is recommended, but not yet exhaustively automated, for T040B+).

## 19. Reduction invariants — designed, not yet implemented

Future T040 tests (do not implement yet, per this task's own explicit instruction):

* **A. One physical layer → T030 solution**: `nlro=1` must reduce `sglscat`-equivalent AND the full GS solution exactly to T030H/T030L-M's own already-validated single-layer results, for matching `tau0`/`ssa`/`xk`/`mu0`/`rho`.
* **B. Identical optical properties across multiple physical layers → equivalent homogeneous T030 column**: `nlro>1`, every layer sharing the SAME `ssa`/`xk`, must reduce to the single-layer T030 solution with `tau0=sum(tau[i])` — directly generalizing T030I's own "exact partition invariance" (D022) across physical-layer boundaries, not merely element-layer boundaries within one physical layer.
* **C. Zero absorption/aerosol limits**: `tau_gas=tau_aer=0` for every layer reduces the mixing formula (§6) to pure Rayleigh; `ssa_aer` irrelevant when `tau_aer=0`.
* **D. `rho=0` surface limit**: `srfa=0` recovers a black-surface BOA boundary (`Iup[BOA]=0` for every `m`), matching T030J's own already-validated black-surface limit.
* **E. No-scattering limit**: `ssa=0` everywhere (pure absorption) must recover simple multilayer Beer-Lambert attenuation, with the GS iteration converging trivially in one sweep (analogous to T030's own `test_zero_scattering_zero_surface_gives_zero_for_any_nit`/`test_zero_scattering_with_surface_stabilizes_after_one_iteration`).
* **F. Optical-depth subdivision invariance as `dtau_max` decreases**: refining `dtau_max` (e.g. `0.01→0.001`) should converge the multilayer solution, isolating any residual to the expected `O(dtau)` discretization error (T030L0/D025 item 3, already characterized for the single-layer case) — a NEW convergence axis beyond T030's own `nlr` refinement, since here EACH physical layer's own splitting threshold is what's being refined, not one global element count.
* **G. Interface continuity**: intensity fields (`Iup`/`Idn`) must be continuous (no jump) across a physical-layer boundary, for both the exact single-scattering path and the full GS solution — a natural physical requirement, testable directly once implemented.
* **H. Direct-beam Beer-Lambert propagation**: `Tsun[level] = exp(-cumulative_tau/mu0)` must match a direct, independent Beer-Lambert calculation through the SAME layer stack, for arbitrary per-layer optical depths (an elementary but essential regression check, given the cumulative-sum bookkeeping's own complexity across the `mask`/`ndtau` machinery).
* **I. Single-scattering analytic checks**: for a SINGLE, geometrically simple physical layer, `sglscat`-equivalent must match T030H's own already-validated closed form to floating-point precision (a sharper, single-layer-only version of invariant A, useful as an early T040D/T040E gate before the full multilayer machinery is built).
* **J. Energy/flux checks where applicable**: for a fully conservative case (`ssa=1` everywhere, `rho=1`), net flux at any level must equal net flux at every other level (energy conservation) — directly generalizing T030L4's own already-validated "net flux is entirely an m=0 quantity" self-contained conservation study (D029) across multiple physical layers.

## 20. Proposed T040 decomposition (proposal only, adjust as actual mathematics dictates)

* **T040A** — provenance/spec freeze (THIS task, DONE).
* **T040B** — vertical profile / layer data model: parse and represent per-case atmospheric profiles (`tau_ray`/`tau_gas`/`tau_aer`/`ssa_aer`/`xk_aer`/mixing, §6) as a validated, tested data structure; independent of any solver code.
* **T040C** — physical-to-element layer splitting: independent implementation of `splittau`'s own specification (§8), with its own unit tests (invariant F) and a `mask`/`ndtau`-based level-index mapping utility (§9), reusing T030E's own `ElementLayerGrid` concept generalized to multiple physical layers.
* **T040D** — multilayer direct beam: `Tsun`/cumulative-optical-depth attenuation through the layer stack (invariant H), and BOA/TOA total-column optical-depth bookkeeping.
* **T040E** — exact multilayer single scattering: independent implementation of §10, reducing to T030H/T030I per invariants A/B/I.
* **T040F** — layer-varying Fourier scattering operators: build `nlro` distinct `W` matrices (reusing T030L1 unchanged, §11/§16) and the `mask`-based per-element-layer lookup.
* **T040G** — multilayer GS sweep: generalize T030L3's `one_gauss_seidel_sweep` to accept per-element-layer `W`/`ssa`/local-first-order terms via `mask` (§11).
* **T040H** — iterative driver and surface initialization: generalize T030L4, including the `m=0` surface warm start (§12, reusing `direct_surface_warm_start_upward` unchanged).
* **T040I** — internal-level/source-function integration: generalize T030M to return the full vertical profile per call (§15), covering TOA/LOA/BOA uniformly.
* **T040J** — benchmark adapter: case assembly (all four cases), TOA/LOA/BOA reconstruction and normalization (§16, reusing T030's `I0=2*pi` convention), row-level comparison against the archived MYSTIC data.
* **T040K** — four-case external validation: apply the CORRECTED (§17) reproduction criterion against MYSTIC, an INDEPENDENT Monte Carlo code — a genuinely stronger validation rung (CLAUDE.md §18: "independent atmospheric/instrument dataset") than T030's own GSIT-vs-published-GSIT-table comparison.

## 21. Primary scientific target (restated, CLAUDE.md §43)

T040's goal is an INDEPENDENTLY DERIVED vertically inhomogeneous scalar RT implementation, built from this specification and this project's own already-validated T030 primitives (§11's reuse list), that (a) reduces exactly to the validated T030 single-layer solver in the appropriate limits (§19.A/B/I) and (b) reproduces the four independent MYSTIC/IPRT multilayer benchmark cases (§17's corrected criterion) — NOT a translation or port of `korkins/gsit_multilayer`.

## 22. Unresolved provenance/scientific questions (mark and trace before T040B, per this task's own instruction 6)

* **Wavelength**: not found explicit in any inspected file for Cases 1-3 (IPRT B1-B3 use a standard nominal wavelength per the IPRT case definitions themselves, not yet retrieved from a primary IPRT source by this project) — `EVIDENCE REQUIRED` before any wavelength-dependent physical claim.
* **MYSTIC/libRadtran attribution**: README-stated, not independently re-confirmed from a primary source this task (§4, REFERENCES.md) — `EXTERNAL RESEARCH REQUIRED` if a manuscript-facing claim needs this citation.
* **Emde et al. (2015) full citation**: located only as a name+year on the IPRT page's own text; full journal/DOI details not retrieved — `EXTERNAL RESEARCH REQUIRED` (REFERENCES.md `IPRT_Intercomparison`).
* **Row-order geometry cross-verification**: this task confirmed row COUNTS and block structure (§5/§18) match `main_gsit.py`'s own `reshape` assumptions, but did not exhaustively cross-check every individual row's own printed SZA/AZA/VZA label against the expected value for all 1440 reference rows — recommended as an early, cheap T040B ingestion-test addition (`tests/korkin/test_multilayer_benchmark_data.py` already checks structural counts/finiteness; label-level cross-checking is a natural, low-cost extension).
* **Monte Carlo statistical uncertainty**: none is present in the archived reduced-format files (§4) — the true photon-noise floor of the MYSTIC runs used here is unknown to this project, a genuine (not merely procedural) limitation on how tightly T040K's acceptance criterion can ever be interpreted.

## 23. T040C: frozen element-grid split configuration (additive, DECISIONS.md D040)

Computed from the archived inputs by an INDEPENDENT production implementation
(`src/venus_rt/rt/multilayer/element_grid.py`, never translated from
upstream `splittau.py`) at the frozen `dtau_max = 0.01` (§8) — not
hard-coded before calculation, per this task's own explicit instruction,
and cross-checked against an independent from-scratch split oracle
(`tests/korkin/test_multilayer_element_grid.py`).

| Case | n_elements | min positive element Δτ | max element Δτ | split-count (`n_i`) range | LOA=1km element-boundary index | τ_total before/after split |
| --- | --- | --- | --- | --- | --- | --- |
| iprt_b1 | 42 | 0.00042620475 | 0.009405344000000003 | [1, 3] | 39 | 0.218807493900 |
| iprt_b2 | 111 | 0.005096713150000001 | 0.009936513355555565 | [1, 10] | 101 | 0.967171644670 |
| iprt_b3 | 98 | 0.0013857036 | 0.009865355980000004 | [1, 15] | 83 | 0.825151677610 |
| iprt_b3_lambert | 98 | 0.0013857036 | 0.009865355980000004 | [1, 15] | 83 | 0.825151677610 |

Physical level 29 (`hkm=1km`, §9) maps to the LOA element-boundary index
above for every case, verified EXACTLY (never interpolated) against
`VerticalProfile.tau_level[29]`. Cases 3/4 produce `numpy.array_equal`
identical split counts, parent-layer masks, and cumulative element
boundaries (their atmospheric inputs are byte-identical, §3/T040A).
None of the 120 real per-layer optical depths across all four cases is
exactly zero, so this project's own explicit zero-extinction-layer
convention (`element_grid.py` module docstring, DECISIONS.md D040 — one
retained zero-thickness element, since upstream's own runtime behaviour
for this edge case was not verified and the frozen specification, §8,
does not state one) is exercised only by synthetic tests for now, not
by any official benchmark case.

No RT solution was computed to produce this table — it is a pure
optical-depth-splitting geometry result (T040C, TASK_QUEUE.md).

## 24. T040E: exact multilayer single scattering — no `*_ss.out` benchmark files exist (corrects this task's own instruction 22's premise)

`src/venus_rt/rt/multilayer/single_scattering.py` (T040E, DECISIONS.md
D042) implements exact first-order (single) scattering through the
T040C element grid, using T040B's own scattering-optical-depth-weighted
effective phase-moment mixture (§6/§8 of this document) and this
project's own `I0=2*pi`/`xk_rt=(omega/2)*xk` convention (§16, reused
unchanged) — NEVER the upstream `Fo=4*pi` convention. The downward/
upward local closed forms and TOA/BOA recurrences (§10 above) were
independently re-derived and confirmed to match the archived
`sglscatdn.py`/`sglscatup.py`/`sglscat.py` structure exactly (a
fresh, read-only re-clone this task, algebraic cross-check only, no
code translated).

**Corrected finding**: T040E's own governing instructions state "T040A
identified frozen single-scattering benchmark outputs (`*_ss.out`) for
the IPRT cases." This is not correct against this project's own
archived evidence — T040A's `PROVENANCE.md` inventory (D038) lists
all 19 archived `bmrk_data/` files, none named `_ss.out`; this task
independently re-verified this with a fresh read-only clone of
`korkins/gsit_multilayer` @ the same already-recorded commit
(`6f24ca35e1c139c394108e91f69d5b9a42951d66`, unchanged). Zero `_ss.out`
files exist anywhere in the repository. The ONLY appearance of that
filename pattern is inside `sglscat.py`'s own commented-out `__main__`
debug block, reading from a hard-coded external path
(`rootdir = '..\\iprt_data_ll'`) that points OUTSIDE the repository to
a private, never-published local directory — exactly the same
"upstream's own internal development/debugging harness, NOT one of the
four official cases" pattern §3 above already flagged for `gsitm.py`'s
own standalone test block. No single-scattering-only external reference
is therefore available to this project; T040E's cross-check requirement
was satisfied instead via T030H/T030I exact reductions, a T030J
direct-surface-bridge check, and an independent analytic-quadrature
oracle (all executed to floating-point/quadrature precision) — see
DECISIONS.md D042 for the full record and results.

No RT physics beyond exact single scattering exists yet (no Fourier
operators, no Gauss-Seidel multiple scattering, no source-function
integration) — T040F onward.

## 25. T040F: layer-varying Fourier diffuse-scattering operators — frozen per-case construction report (DECISIONS.md D043)

`src/venus_rt/rt/multilayer/fourier_scattering.py` (T040F) builds, per
physical layer and Fourier order, the diffuse/multiple-scattering
operator T040G's future Gauss-Seidel sweep will apply — reusing T030L1
(`build_phase_fourier_matrix_rt`/`build_diffuse_scattering_operator_rt`)
UNCHANGED, with `nk=min(len(xk_eff),2*ng1)` truncation applied (§13's
correction, above) and this project's own `I0=2*pi`/`xk_rt=(omega/2)*xk`
convention (§16, unchanged). Computed (never hard-coded beforehand):

| Case | ng1 | nm | physical layers | scattering layers | zero layers | full-moment range | nk range | operators | matrix shape | approx. memory |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| iprt_b1 | 8 | 3 | 30 | 30 | 0 | [3,3] | [3,3] | 90 | (16,16) | ~0.37 MB |
| iprt_b2 | 8 | 3 | 30 | 30 | 0 | [3,3] | [3,3] | 90 | (16,16) | ~0.37 MB |
| iprt_b3 | 32 | 16 | 30 | 30 | 0 | [3,1000] | [3,64] | 480 | (64,64) | ~31.46 MB |
| iprt_b3_lambert | 32 | 16 | 30 | 30 | 0 | [3,1000] | [3,64] | 480 | (64,64) | ~31.46 MB |

Cases 3/4 operator libraries are `numpy.array_equal` bitwise-identical
per physical layer/Fourier order (surface albedo has no effect on this
module, by construction — it never reads `profile.surface`). No
intensity sweep, iteration, or source-function integration was performed
to produce this table — pure operator-construction geometry/composition
(T040F, TASK_QUEUE.md).

## 26. T040G: one multilayer Gauss-Seidel sweep — internal GS moment-truncation re-confirmation (DECISIONS.md D044)

Before implementing T040G's own single-sweep production module, this task's own instruction 2 required directly re-confirming (not assuming) which moment set governs the archived reference's own internal Gauss-Seidel local first-order source: T040F's GS-truncated `xk_rt_gs`, or T040E's separate untruncated `xk_rt`. A fresh, read-only re-inspection of `korkins/gsit_multilayer`'s `gsitm.py` (same already-recorded commit `6f24ca35e1c139c394108e91f69d5b9a42951d66`) confirms: `main_gsit.py` truncates to `nk=min(nxk,2*ng1)` and passes `xk[:,0:nk]` into `gsitm(...)`; INSIDE `gsitm`, this same truncated slice (`xmom=xk[ilro,:]`) is the ONLY moment source for BOTH the diffuse operator (`wpij`, §11 above) AND the per-element-layer local first-order term (`p[ilro,:]`, feeding `I11dn`/`I11up` via `sglscatdnm`/`sglscatupm`) — there is no separate untruncated array anywhere inside `gsitm`'s own internal Gauss-Seidel state. This CONFIRMS §13's already-documented finding at the specification level and directly answers T040G's own pre-registered question: **the internal GS local source uses the SAME GS-truncated moments as the diffuse operator** (T040F's `xk_rt_gs`), never T040E's separate untruncated field. No contradiction was found; T040G's own STOP condition on this question was evaluated and not triggered.

`sglscatdnm(mu0,mu,nmu,dtau,ssapm)`/`sglscatupm(mu0,mu,nmu,dtau,ssapm)` were also read directly and confirmed algebraically identical in structure to T030L2's own already-validated `atmosphere_single_scattering_fourier_downward`/`_upward` closed forms, evaluated at the LOCAL element thickness `dtau` rather than the whole-column depth — exactly the per-element generalization T040G's own production module implements (reusing T030L2 unchanged, per §11's own reuse map).

**Production result** (T040G, DECISIONS.md D044): `src/venus_rt/rt/multilayer/gauss_seidel_sweep.py` (`one_multilayer_gauss_seidel_sweep`) generalizes T030L3's sweep structure/ordering exactly, reading `xk_rt_gs`/`W` per element via `MultilayerFourierOperatorLibrary.operator_for_element` (T040F) and `rho`/`tau0` directly from `grid.profile`. Verified bitwise-exact (`0.0`) against T030L3 in the one-physical-layer homogeneous limit; see DECISIONS.md D044 for the full validation record (independent tiny-oracle, variable-thickness, Jacobi and wrong-operator-at-interface negative controls, zero-scattering/vacuum/zero-operator reductions, Case3/4 relation, four-case benchmark-scale smoke test). No iteration driver, warm start, source-function integration, or final benchmark radiances were implemented (T040H onward).

## 27. T040H: multilayer Gauss-Seidel iteration driver and direct-surface warm start (DECISIONS.md D045)

`src/venus_rt/rt/multilayer/gauss_seidel_iteration.py` generalizes T030L4/Step-89's already-validated single-layer driver (D029/D036/D037) to the multilayer element grid, keeping three concepts explicitly distinguishable (never conflated): (A) the atmospheric single-scattering seed (per-element recurrence, no diffuse `W@I` term, T040F's GS-truncated `xk_rt_gs` -- the SAME moment set T040G/D044 already froze and independently re-verified from the archived `gsit_multilayer` reference); (B) the `m=0`, `rho>0` direct-surface warm-start field, reusing T030J/Step-89's `direct_surface_warm_start_upward` completely UNCHANGED; (C) the complete initial GS state (`I_down_initial=A`, `I_up_initial=A+B`), i.e. "iteration 0". `nit=0` returns C exactly; `nit>=1` performs exactly `nit` calls to T040G's already-validated `one_multilayer_gauss_seidel_sweep`, never re-adding the warm-start field after any sweep (T040G's own BOA boundary already recomputes the complete physical surface term fresh, in full, on every sweep -- exactly the same "warm start is initialization, not a repeated source" rule §12 above already established for the single-layer case).

**Shared local-direct-source helpers** (`local_direct_source_downward`/`local_direct_source_upward`, factored out of T040G's own sweep loop into `gauss_seidel_sweep.py`, a pure code-motion refactor with zero behavior change, confirmed by T040G's own 32 tests re-passing bitwise-unchanged) are reused by BOTH T040G's per-sweep local term and T040H's atmospheric seed builder, so the two cannot silently drift apart -- directly satisfying this task's own instruction 4.

**2+ bookkeeping** (`multilayer_second_and_higher_order_field`, `I_2plus = I_final - I_single`, NEVER `I_final - I_initial`) matches T030's own already-validated convention exactly (`gauss_seidel_iteration.second_and_higher_order_field`, T030L4): for `m=0, rho>0`, the direct-surface reflection and all atmosphere-surface coupling legitimately remain inside `I_up_2plus`. This is required, not merely permitted, by the later final-radiance assembly design (T040J+): `exact full atmospheric single scattering (T040E) + Fourier-reconstructed 2+ field` -- T040E's own exact single-scattering term contains no surface reflection at all (kept structurally separate there), so the surface's direct reflection would be silently dropped from the final assembly if subtracted out of the 2+ residual here.

**Validation summary** (DECISIONS.md D045 has the full record): T030L4 homogeneous-reduction bridge `<1e-9` (the PRIMARY invariant); an independent per-element Ax=b fixed-point oracle (generalizing T030L4's own oracle to a `mask`) agrees to `<1e-6` at diagnostic `nit=60`; a warm-start fixed-point-invariance diagnostic confirms the correct and a deliberately-zeroed warm start diverge at low `nit` and converge together at high `nit` (the same Step-89 lesson, reproduced here); zero-scattering/pure-absorption and vacuum-column (`tau_total=0`) cases are both analytically exact; the Case3/Case4 relation and a four-case `nit=10` benchmark-scale smoke test (at the TRUE frozen per-case `nm`, not a reduced economy value) both confirmed. No arbitrary-direction source-function integration or final benchmark radiances were implemented (T040I onward).

**Case3/Case4 downward-field subtlety, discovered and frozen here (DECISIONS.md D045)**: the DOWNWARD INITIAL state (iteration 0, before any sweep) is identical between Case3 (`rho=0`) and Case4 (`rho=0.3`) for every Fourier order (`rho` never enters before the BOA boundary). For `m>0` the warm start is exactly `0`, so the ENTIRE trajectory (down and up, every subsequent iteration) stays identical. For `m=0`, however, the warm-started `I_up_initial` DIFFERS between the two cases, and because the diffuse scattering operator `W`'s off-diagonal blocks (coupling up and down directions WITHIN one sweep) are generally nonzero for a non-isotropic phase function, that difference propagates into the DOWNWARD field too, over repeated sweeps -- confirmed numerically (`m=1,2` downward-field diff exactly `0.0` at `nit=10`; `m=0` diff `0.244`, real and physically expected, not a bug). Any future consumer of this module must NOT assume `m=0` downward fields stay Case3/Case4-identical after iteration -- only the `m=0` downward INITIAL state and the `m>0` full trajectory carry that guarantee.

## 28. T040I: multilayer source-function integration -- source-integration moment semantics FROZEN FROM PRIMARY EVIDENCE (DECISIONS.md D046)

Before writing `src/venus_rt/rt/multilayer/source_function_integration.py`, this task's own instruction 2 required a mandatory evidence gate: does source-function integration (`srcfintdn`/`srcfintup`) use the GS-truncated moment set (`nk=min(len(xk_eff),2*ng1)`, T040F's own `xk_rt_gs`) or the full untruncated physical moments (T040E's own `xk_eff`/`xk_rt`)? A fresh, read-only inspection of the archived `korkins/gsit_multilayer` reference's TRUE top-level orchestrator, `gsit.py` (NOT `main_gsit.py`'s own `__main__` block, which -- newly discovered by this task -- never calls `srcfintdn`/`srcfintup`/`sglscat` at all; it only reproduces the Gauss-node field for a crude illustrative plot against the benchmark's own arbitrary-VZA data, without ever performing genuine source-function integration or single-scattering addition) shows unambiguously:

```
nk = min(nxk, ng2)                                                    # gsit.py line 50
Imup, Imdn = gsitm(m, nit, ..., xk[:, 0:nk], nlro, nk, srfa)           # line 86-87  -- GS solve, TRUNCATED
I2mdn = srcfintdn(m, mu, mu0, Img05, ..., xk[:, 0:nk], nlro, nk)       # line 97-98  -- SFI, TRUNCATED (SAME slice)
I2mup = srcfintup(m, mu, mu0, Img05, ..., xk[:, 0:nk], nlro, nk, ...)  # line 108-109 -- SFI, TRUNCATED
I1up, I1dn = sglscat(tau, ssa, nlro, xk, nxk, mu0, ...)                # line 118    -- EXACT single, FULL
```

**Answer: A -- the GS-truncated moment set**, identical to what the GS solve itself uses; `sglscat`/T040E's own counterpart is the only place the full untruncated moments are used. No contradiction with the expected answer was found; no STOP was required. This module therefore reuses `LayerFourierScatteringOperator.xk_rt_gs` (T040F) per physical layer for the user-direction scattering row -- it builds no new full-moment source-row library (this task's own instruction 14's conditional "if full moments are required" branch does not apply).

**Surface-boundary bookkeeping deliberately diverges from the archived reference's own I1/I2 split** (this task's own instruction 4, "preserve the existing project convention"): `srcfintup`'s own BOA term is `2*srfa*dot(Igboa,mup*w)` ONLY ("no direct sunbeam bouncing", its own explicit comment) -- upstream's own `sglscat`/`I1up` already folds the direct surface reflection into its own "single scattering". This project's own `single_scattering.py` (T040E, D042) keeps the direct-surface term structurally SEPARATE from exact atmospheric single scattering, mirroring T030M/D030's own already-validated convention where `I_single` is atmosphere-only by construction -- so this module's own BOA boundary includes BOTH the diffuse AND direct Lambertian terms (T040G/T040H's own already-validated formula), broader than upstream's own narrower `I2up`. This is a deliberate, already-frozen project convention difference, not an oversight -- see DECISIONS.md D046 for the full record.

**Direct 2+ bookkeeping** (this task's instructions 3/26): the production recurrence never adds a local direct-solar term at all (mirroring `srcfintdn`/`srcfintup`'s own algebraic structure, "SS is neither added nor subtracted" -- reused as a STRUCTURE, never as translated code) -- this module never imports T040E's `single_scattering.py` or T040G's `local_direct_source_downward`/`_upward` in its own production path; those remain reserved for later final-radiance assembly (T040J) and this task's own test-only add/subtract-single equivalence oracle (DECISIONS.md D046, `<1e-10` agreement with the direct route).

**Validation summary** (DECISIONS.md D046 has the full record): T030M homogeneous-reduction bridge `<1e-15` (machine precision, the PRIMARY invariant); an independent formal-integration oracle (fixed synthetic Gauss fields, never calling production) agrees to `<1e-10`; LOA=1km resolves to the already-frozen per-case element-boundary indices (39/101/83/83) exactly, no interpolation; a physical-interface-material negative control (swapped element-to-layer mask) and a stale-seed-instead-of-final-field negative control both confirmed to differ from the correct result; zero-scattering/pure-absorption/vacuum-element cases are all analytically exact; the Case3/Case4 relation is confirmed, correctly expecting (not merely tolerating) `m=0` downward divergence after iteration -- the SAME up/down coupling T040H/D045 already established, now propagating into the T040I coefficient too, not a new bug; a four-case benchmark-scale smoke test (a representative subset of the benchmark's own VZA grid, TOA/LOA/BOA, the TRUE frozen per-case `nm`) is finite/deterministic. No azimuthal `cos(m*phi)` reconstruction or `exact single + 2+` final assembly was performed (T040J onward).

## 29. T040J: final multilayer radiance assembly / benchmark adapter -- geometry and normalization evidence gates (DECISIONS.md D047)

**Geometry evidence gate, resolved from the archived `.out` files' own literal columns** (never `main_gsit.py`'s own separately-defined `vza_up`/`vza_dn`/`azd` arrays, which discard the file's own geometry columns entirely after reading only `[:,3]`, an approach `src/venus_rt/rt/multilayer/benchmark_adapter.py` deliberately does NOT reuse -- too fragile). Each row of `RT_rad_scal_{toa,loa,boa}_ms.out` has exactly 4 columns: `SZA AZA VZA intensity`. Direct inspection (`numpy.loadtxt`, all four cases) shows:

* TOA file: 90 rows/case, `VZA` in `{0,5,...,85}` (18 distinct values).
* BOA file: 90 rows/case, `VZA` in `{95,100,...,180}` (18 distinct values).
* LOA file: 180 rows/case, `VZA` the UNION of both (36 distinct values) -- confirming (this task's instruction 16) that LOA is a COMBINED (both-hemisphere) statistic, matching `main_gsit.py`'s own `vstack([Iup[nlvo-2,:,:], Idn[nlvo-2,:,:]])` compared against the FULL `I_bmrk_loa` in a single `rerr` computation, never split by hemisphere.
* `AZA` in `{0,45,90,135,180}` (5 distinct values); `SZA` constant per case, matching §3's own frozen value (60/60/30/30) exactly.

Physical necessity fixes the hemisphere without a sign guess: TOA can only contain upward-exiting radiance (`mu<0`); BOA only downwelling (`mu>0`). Given TOA's own file VZA range `[0,85]` and BOA's `[95,180]`, this fixes **`project_mu = -cos(radians(VZA))`** -- independently cross-confirmed algebraically against `main_gsit.py`'s own `vza_up=arange(180,95-1,-5)`/`muup=cos(vza_up*rad)`: `main_gsit_VZA = 180 - file_VZA` exactly reproduces `muup`'s own numeric range (`cos(pi-x)=-cos(x)`), a second, independent confirmation of the identical formula. No STOP was required. **Relative azimuth**: `gsit.py`'s own `kron_cmaz=deltm0*cos(m*azr)` uses `azr=azd*rad` (raw AZA in radians) directly, confirming `phi=radians(AZA)` under frozen `phi0=0`, matching this project's own already-established convention exactly.

**Exact observation levels**: TOA=physical level 0; LOA=physical level 29 (1km, T040C's own already-frozen mapping, re-verified: `profile.level_index_for_altitude(1.0)==29` for all four cases); BOA=physical level `n_layers` (30) -- resolved via `element_boundary_index_for_physical_level`, never interpolated.

**Normalization gate, re-derived (this task's instruction 11)**: upstream's own `gsit.py` applies an ASYMMETRIC final combination, `Iup=I1up+I2up/(4*pi)` -- traced to `sglscat.py`'s own documented `"TOA irradiance (flux) Fo=1"` (exact single scattering is ALREADY unit-flux) versus `gsitm.py`'s own internal `Fo=4*pi` Gauss-node/SFI field (needing the extra `/4*pi`). This project made a DIFFERENT, already-validated architectural choice from T030G/D019/D020 onward: ONE uniform `I0=2*pi` convention applied identically everywhere (T040A/D038's own pre-registered decision, carried through T040E-I unchanged and independently bitwise/near-machine-bridged to T030 at every stage). Because T040E's exact single scattering and T040H/T040I's Gauss-node/SFI field are therefore ALREADY in the SAME units, only ONE uniform division (`internal_intensity_to_unit_toa_flux`, T030N, reused completely unchanged) is needed, applied once to `I_single_atmospheric_exact_full + I_2plus_fourier` -- never upstream's own per-term asymmetric split. Confirmed by TRANSITIVITY through the validated T040D-I bridge chain to T030N/D032/D037's own empirically-confirmed MYSTIC-scale (CPC Table 3) result.

**Final assembly equation**: `I_internal = I_single_atmospheric_exact_full(T040E, ATMOSPHERE ONLY, full moments) + I_2plus_fourier(T040I)`; `I_unit_flux = I_internal/(2*pi)`. Only T040E's `atmospheric_boundary_intensity` (never `total_first_order_boundary_intensity`, which also carries the direct-surface term) is used -- the `m=0` 2+ residual (T040H/T040I's own already-established convention, D045/D046) already contains the COMPLETE surface term; adding T040E's own separate direct-surface field on top would double-count it (this task's own instruction 21's negative control confirms this explicitly).

**Diagnostic four-case result (explicitly NOT a V3 promotion, this task's own instructions 25/30)**: `experiments/scripts/run_t040j_final_assembly_validation.py` reproduces ALL 24 formatted TOA/LOA/BOA max/mean statistics across all four cases EXACTLY matching the source-reported values in §3's own table, on the first corrected run. This is recorded here as an honest diagnostic finding -- it does NOT promote VALIDATION_MATRIX.md V3 (still NOT_STARTED); T040K performs the formal, independent external-validation decision. No `dtau_max`/`ng1`/`nm`/`nit`/moment truncation/reference data was tuned in response to this result (none needed tuning).

## 30. T040K: FORMAL four-case external validation — V3 PROMOTED TO PASS (DECISIONS.md D048)

`experiments/scripts/run_t040k_formal_external_validation.py` performed the formal, independent validation-promotion gate for the entire T040 multilayer effort (distinct from T040J's own diagnostic-only run, which explicitly could not promote V3). It re-verified the frozen validation target (upstream `korkins/gsit_multilayer` commit `6f24ca35e1c139c394108e91f69d5b9a42951d66`, all 19 archived benchmark file hashes, project git HEAD, environment, and the frozen `dtau_max=0.01`/per-case `ng1`/`nm`/`sza` configuration — no drift), then performed TWO complete FRESH four-case solves (every object rebuilt from scratch each time — profile, element grid, operator library, all Fourier-order Gauss-Seidel states, exact single scattering, source-function integration, final reconstruction — never reusing T040J's own prior objects or its `row_results.csv`).

**Result: ALL 24 of 24 required source-reported aggregate statistics reproduce exactly** (§3's own table, reproduced verbatim by the fresh solve); row-level determinism `0.0` exact across 1440 rows between the two fresh solves; a reproducibility cross-check against the already-committed T040J artifact also gives `0.0` exact across the same 1440 rows; row counts (90/180/90 per case) and LOA=1km/physical-level-29 geometry re-confirmed for all four cases; Case3/Case4 atmospheric consistency (profile, element grid, T040F operators, and T040E exact single scattering) confirmed identical, isolating any final-radiance difference to the `m=0` surface-coupled solution alone; a fresh rerun of the T030 single-layer benchmark reproduces all 8 published CPC Table 3 statistics exactly, confirming the multilayer work has not regressed the single-layer solver (VALIDATION_MATRIX.md V2 remains PASS).

**A validation-script bug (never a production-code defect) was found and corrected during this task**: the first execution's own aggregate tally incorrectly counted one match per (case, level) pair rather than one per individual max/mean statistic, reporting "12/24" and a spurious `FAIL` despite every one of the 12 underlying case/level comparisons already showing BOTH `max` and `mean` matching the source exactly (directly confirmed by reading the run's own `formatted_source_comparison.json`). Classified IMPLEMENTATION_ERROR in the script (CLAUDE.md §31); the counting logic was corrected and the ENTIRE formal validation re-run from scratch, producing the clean, self-consistent, authoritative PASS artifact this section records. No `src/venus_rt/` production module was touched.

**VALIDATION_MATRIX.md V3 is PROMOTED TO PASS.** No parameter tuning (`dtau_max`/`ng1`/`nm`/`nit`/moment truncation/normalization/surface treatment) was performed at any point in this task. Permitted claim (verbatim): "The independent vertically inhomogeneous scalar RT implementation reproduces all 24 published Korkin multilayer/IPRT-MYSTIC aggregate benchmark statistics at the source-reported two-decimal precision for the frozen four-case configuration, while retaining the independently validated T030 single-layer limit." This project does not additionally claim Venus atmospheric fidelity, thermal-emission validation, CO2 spectroscopy validity, cloud-model validity, VIRTIS instrument fidelity, or retrieval validity — those remain later, unstarted stages. **Parent task T040 (Korkin multilayer benchmark reproduction) is now DONE.**
