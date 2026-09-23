# Thermal Radiative-Transfer Specification — T100/T110/T120 (non-scattering absorption-only stage + opaque Lambertian surface boundary + Planck spectral source)

Frozen specification for the thermal RT development track (CLAUDE.md §3
stages 5-6), analogous in role to `tests/korkin/BENCHMARK_SPEC.md`/
`tests/korkin/MULTILAYER_BENCHMARK_SPEC.md` for the solar/Korkin GSIT
track. This document freezes the governing equation, coordinate
convention, spectral-array shapes, and validation record for
`src/venus_rt/rt/thermal/absorption_only.py` (T100, TASK_QUEUE.md,
DECISIONS.md D049), `src/venus_rt/rt/thermal/surface_boundary.py`
(T110, TASK_QUEUE.md, DECISIONS.md D050) and
`src/venus_rt/rt/thermal/planck.py` (T120, TASK_QUEUE.md, DECISIONS.md
D051, §11-12 below).

---

## 1. Scope

T100 implements the exact, non-iterative, piecewise-constant formal
solution of the non-scattering plane-parallel thermal radiative-transfer
equation, for an arbitrary CALLER-SUPPLIED per-layer source radiance
(not necessarily Planck) and arbitrary caller-supplied boundary
radiance. It does **not** implement: scattering of any kind, a Planck
function, temperature-profile handling, spectroscopy, a surface
boundary model, or any Venus-specific physics. Those are later,
explicitly separate stages (CLAUDE.md §3 stages 6+).

## 2. Architectural independence from the solar/Korkin RT stack

The thermal RT track is architecturally independent of the solar/Korkin
GSIT track (T030/T040, already validated V1-V3). `src/venus_rt/rt/
thermal/absorption_only.py` imports nothing from `venus_rt.rt.
korkin_single_layer` or `venus_rt.rt.multilayer` — no `I0=2*pi`, no
`BENCHMARK_UNIT_FLUX_CONVERSION_FACTOR`, no Fourier coefficients, no
scattering operators, no single-scattering albedo, no phase functions,
no direct solar beam. It operates in whatever PHYSICAL spectral-radiance
unit the caller's own `source_radiance`/boundary-radiance arrays are
already expressed in — every output is in that same unit, unchanged.
Verified structurally by `tests/analytic/test_thermal_absorption_only.py
::test_no_solar_benchmark_normalization_dependency` (an AST-based import/
reference check, not a docstring text search).

## 3. Coordinate convention (matching T030/T040's own established convention)

    tau = 0       TOA, tau = tau_total    BOA, tau increasing downward
    mu > 0        downward propagation
    mu < 0        upward propagation (mup = abs(mu))

## 4. Governing equation

For a non-scattering, LTE-like medium:

    mu * dI/dtau = S - I

For one homogeneous layer of optical thickness `dtau` and constant
source radiance `S`, the exact closed-form solution is:

    I_out = I_in * exp(-dtau/|mu|) + S * (1 - exp(-dtau/|mu|))

implemented with the numerically stable, cancellation-free form
`1 - exp(-x) = -expm1(-x)`: `t = exp(-x)` (`venus_rt.validation.
beer_lambert_transmittance`, T010/D008, reused unchanged) and
`b = -numpy.expm1(-x)` are computed INDEPENDENTLY, never as `b = 1 - t`.

`tau_ext = tau_abs` identically — no scattering optical depth exists in
T100.

## 5. Layer recurrence

**Downward** (`mu > 0`, TOA → BOA, boundary `0` = TOA):

    I_down[0, :] = I_TOA
    I_down[k+1, :] = I_down[k, :] * t_k + S[k, :] * b_k     for k = 0..n_layers-1

**Upward** (`mu < 0`, BOA → TOA, boundary `n_layers` = BOA, `mup = |mu|`):

    I_up[n_layers, :] = I_BOA
    I_up[k, :] = I_up[k+1, :] * t_k + S[k, :] * b_k         for k = n_layers-1..0

Boundary conditions (`I_TOA`/`I_BOA`) are always caller-supplied inputs
— T100 contains no surface-temperature/emissivity/reflection physics of
any kind (CLAUDE.md §3 stage 6, a later, separate task).

## 6. Spectral-array conventions

    delta_tau_abs.shape   = (n_layers, n_spectral)
    source_radiance.shape = (n_layers, n_spectral)
    I_boundary.shape      = (n_spectral,)

Every spectral point is solved as a completely independent scalar RT
problem — no cross-spectral-index coupling exists anywhere in the
arithmetic (verified: `test_multi_spectral_independence`,
`test_scalar_vs_vectorized_consistency`). `n_spectral=1` is supported
naturally, with no special-casing. T100 treats any spectral-coordinate
metadata (wavelength/wavenumber) as opaque — it neither computes nor
requires one; Planck-law evaluation and spectral-unit conventions are
explicitly deferred to a later, separate task (this task's own
instruction 3/30).

## 7. Domain validation (explicit choices)

* `delta_tau_abs`: finite, `>= 0` (no scattering optical depth exists;
  a negative value has no physical meaning here).
* `mu`: finite, `0 < |mu| <= 1`; `mu=0` is always rejected, never
  silently clipped.
* `source_radiance` and boundary radiance: finite, **`>= 0`, REJECTED
  if negative** — a physical spectral radiance cannot be negative, and
  silently accepting one would risk masking an upstream unit/sign bug
  rather than surfacing it at this, the first, thermal-RT entry point
  (this task's own explicit instruction 10 choice).
* At least one layer, at least one spectral point.
* Zero-optical-depth layer: `I_out = I_in` exactly, no numerical
  warning/NaN, the zero-thickness layer's own `S` has no effect
  (verified: `test_zero_tau_layer_is_identity`).

## 8. Validation record (T100, DECISIONS.md D049)

See DECISIONS.md D049 for the full record. Summary:

| Check | Result |
| --- | --- |
| Zero-source pure attenuation (single layer, full column) | exact, `<1e-12` |
| Isothermal/constant-source slab, partition-independent (1/2/5/13/47 layers) | exact, `<1e-10` |
| Optically thin limit (first-order Taylor agreement) | confirmed, error `O(x^2)` |
| Optically thick limit | approaches `S`, no instability, `dtau` up to 700 |
| Independent piecewise closed-form oracle (never calls production) | `<1e-12`, 8 random synthetic columns x up/down |
| Independent numerical-quadrature oracle (`scipy.integrate.quad`) | `<1e-9`, up/down |
| Partition invariance (1/2/10/100 layers, irregular Dirichlet split) | `<1e-10` |
| Source-order sensitivity | confirmed responsive to vertical structure |
| Absorption-location sensitivity | confirmed responsive |
| Up/down mirror test | exact, `<1e-12` |
| Multi-spectral independence | confirmed, no cross-coupling |
| Scalar-vs-vectorized consistency | `<1e-13` |
| Linearity (boundary + source, convex combination) | `<1e-11` |
| Positivity (non-negative inputs → non-negative output) | confirmed |
| Single-layer output boundedness (`I_out` between `I_in` and `S`) | confirmed |
| Immutability (inputs unmutated, outputs read-only) | confirmed |
| Architectural independence (no `2*pi`/benchmark-normalization symbol) | confirmed (AST-based check) |

**VALIDATION_MATRIX.md V4 (analytic thermal RT) — PASS.**

Permitted claim (verbatim, no stronger wording): "The non-scattering
thermal radiative-transfer kernel reproduces the exact piecewise-constant
formal solution for arbitrary layered absorption/source profiles and
boundary radiances to numerical precision."

Not yet claimed: Venus thermal validity, Planck-law/unit validation,
CO2 spectroscopy validity, LTE validity for Venus, continuum/CIA
validity, cloud thermal scattering, surface-emissivity retrieval
validity, ARTS/PyARTS agreement.

## 9. T110 — opaque Lambertian thermal surface boundary

T110 implements the physical BOA boundary condition for an opaque
Lambertian surface (CLAUDE.md §3 stage 6): thermal emission plus
Lambertian reflection of downwelling thermal atmospheric radiation. It
does **not** implement a Planck function — `B_surface` is a plain
CALLER-SUPPLIED spectral radiance array (a later, separate task maps
`surface_temperature -> B_surface`). It does **not** compute atmospheric
transport of any kind — T100 (or a later thermal-scattering solver)
supplies the downwelling field/flux this module consumes.

### 9.1 Governing boundary equation

For an opaque Lambertian surface with spectral emissivity `epsilon`
(`0 <= epsilon <= 1`), Kirchhoff's law gives the spectral hemispherical
reflectivity `rho = 1 - epsilon` (frozen — no independent reflectivity
parameter is supported). For downwelling hemispheric spectral irradiance
`F_down`, the upward Lambertian spectral radiance (isotropic over the
upward hemisphere) is:

    I_up_surface = epsilon * B_surface + rho * F_down / pi

This `/pi` is standard Lambertian-BRDF radiometry (`I_reflected =
rho*F_down/pi`) — it is architecturally and numerically UNRELATED to
T030/T040's own `I0=2*pi` internal solar-RT normalization or the
`/2*pi` benchmark-output unit-flux conversion
(`internal_intensity_to_unit_toa_flux`, T030N/D032). Those live
entirely inside the solar/Korkin GSIT stack, never imported here.

### 9.2 Hemispheric downward flux from a discrete angular field

For an azimuth-symmetric downward radiance field, `F_down = 2*pi *
integral_0^1 mu*I_down(mu) dmu`. With a hemisphere quadrature satisfying
`sum(w_hemisphere) == 1` (the same convention T030C's own
`double_gauss_hemisphere_quadrature` establishes, reused here only as a
NUMERIC CONVENTION, never as a code/type dependency):

    F_down ~= 2*pi * sum_j(w_j * mu_j * I_down_j)

so the reflected radiance becomes `I_reflected ~= 2*rho*sum_j(w_j*mu_j
*I_down_j)`. The leading factor `2` traces ENTIRELY to `2*pi /
Lambertian pi` (a physical radiometric identity, true regardless of any
RT normalization convention) — a numeric coincidence with, not the same
physics as, T030L3's own `2*rho*sum(...)` BOA-boundary formula
(T030J/D023, whose own `2` traces to the arbitrary internal
`I0=2*pi` solar-flux normalization).

### 9.3 Spectral-array conventions

    epsilon.shape    = (n_spectral,) or scalar (broadcast explicitly)
    B_surface.shape  = (n_spectral,)
    F_down.shape     = (n_spectral,)
    I_down.shape     = (n_mu, n_spectral)   (quadrature-based API only)

`B_surface`/`I_down` are spectral RADIANCE; `F_down` is spectral
IRRADIANCE/FLUX; `I_up_surface` is spectral RADIANCE. No assumption is
made about per-wavelength/per-wavenumber/per-frequency convention — only
dimensional consistency between the caller's own inputs is required.

### 9.4 Domain validation (explicit choices)

* `epsilon`: finite, `0 <= epsilon <= 1`, never silently clipped.
* `B_surface`/`F_down`/`I_down`: finite, `>= 0` — same non-negative-
  radiance/flux policy as T100 (D049), rejected rather than silently
  propagated.
* `mu_hemisphere`: finite, `0 < mu <= 1` (downward hemisphere direction
  magnitudes); `w_hemisphere`: finite, strictly positive,
  `sum(w_hemisphere) == 1`.
* No Boltzmann constant, Planck constant, speed of light, temperature
  input used in an equation, or wavelength/wavenumber conversion exists
  anywhere in this module — verified structurally
  (`test_no_solar_benchmark_normalization_or_planck_dependency`, an
  AST-based check).

### 9.5 Analytic limits (hard invariants)

* **Black surface** (`epsilon=1`): `rho=0`, `I_up_surface=B_surface`
  independent of `F_down`.
* **Perfect reflector** (`epsilon=0`): `rho=1`,
  `I_up_surface=F_down/pi` (`=2*sum(w*mu*I_down)` for the quadrature
  form). Surface emission vanishes.
* **No downwelling** (`F_down=0`): `I_up_surface=epsilon*B_surface`.
* **Isothermal equilibrium** (Kirchhoff/detailed balance): if the
  downwelling field is isotropic and equal to `B_surface`, then
  `F_down=pi*B_surface` and `I_up_surface=B_surface` for ANY
  `0<=epsilon<=1`.
* **Surface energy conservation**: `pi*I_up_surface ==
  pi*epsilon*B_surface + rho*F_down` for every spectral point.

### 9.6 Validation record (T110, DECISIONS.md D050)

See DECISIONS.md D050 for the full record. Summary:

| Check | Result |
| --- | --- |
| Black-surface limit (flux + quadrature APIs) | exact, `0.0` |
| Perfectly-reflecting limit (flux + quadrature APIs) | exact, `0.0` |
| No-downwelling limit | exact, `0.0` |
| Isothermal equilibrium (flux API, epsilon in [0,1]) | exact, `0.0` |
| Isothermal equilibrium (quadrature API, ng1 in {1,2,4,8}) | `<1e-10` |
| Constant-field quadrature flux identity `F_down=pi*B` | `<1e-10` |
| Surface hemispheric-flux conservation | `<1e-11` |
| Quadrature convergence vs. analytic `a+b*mu+c*mu^2` oracle | exact (`<1e-14`) for `ng1>=2`; non-exact for `ng1=1` on a nontrivial field (genuine convergence demonstrated) |
| Flux-based / quadrature-based API equivalence | `<1e-13` |
| Kirchhoff negative control (`rho != 1-epsilon`, test-only) | equilibrium detectably broken, `O(1)` |
| `/(2*pi)` negative control (test-only) | equilibrium and flux conservation both detectably broken, `O(1)` |
| Linearity in `B_surface`/`F_down` at fixed `epsilon` | `<1e-11` |
| Spectral-emissivity independence | confirmed, no cross-spectral-point coupling |
| Immutability (inputs unmutated, outputs read-only) | confirmed |
| Architectural independence (no solar/Korkin normalization or Planck/Boltzmann symbol) | confirmed (AST-based check) |
| T100+T110 bridge: vacuum + black surface | exact, `0.0` |
| T100+T110 bridge: vacuum + grey surface + zero space radiance | exact, `0.0` |
| T100+T110 bridge: full isothermal atmosphere/surface equilibrium | `<1e-10` |
| T100+T110 bridge: cold space (nonzero downwelling BOA/reflected flux/non-negative TOA-up) | confirmed |

**VALIDATION_MATRIX.md V4 status unchanged (PASS); V5 status unchanged
(NOT_STARTED)** — T110 is a thermal-physics building block under the
already-validated V4 gate, not a new validation-ladder promotion.

Permitted claim (verbatim, no stronger wording): "The opaque Lambertian
thermal surface boundary satisfies Kirchhoff consistency, hemispheric
flux conservation, and the vacuum/isothermal analytic limits in physical
radiance units."

Not yet claimed: Planck-law validation, Venus surface-emissivity
retrieval validity, spectral-emissivity interpretation from VIRTIS,
cloud/scattering thermal validity, ARTS agreement.

## 10. Next thermal-track task after T110 — DONE as T120

The Planck mapping `temperature -> B` foreseen here was implemented by
T120 (§11-12, DECISIONS.md D051) as a separate module. T100 and T110
are unchanged: they still consume caller-supplied radiance arrays, and
neither imports the Planck module.

## 11. T120 — Planck spectral radiance (`venus_rt.rt.thermal.planck`)

### 11.1 Exact SI constants

Centralized in `src/venus_rt/physics/constants.py` (post-2019 SI
defining constants, exact by definition; REFERENCES.md
`BIPM2019SIBrochure`, status UNVERIFIED — values as supplied in the T120
task instruction, which match the SI 2019 definitions):

| Symbol | Name in code | Value |
| --- | --- | --- |
| h | `PLANCK_CONSTANT_J_S` | `6.62607015e-34` J s |
| c | `SPEED_OF_LIGHT_M_PER_S` | `299792458` m s^-1 |
| k_B | `BOLTZMANN_CONSTANT_J_PER_K` | `1.380649e-23` J K^-1 |

No rounded textbook constants are used anywhere. Derived combinations
(`h*c/k_B`, `2*h*c^2`, `2*h/c^2`) are formed in `planck.py` from these.
The high-precision oracle (`src/venus_rt/validation/planck_oracle.py`)
carries its own decimal-string copies and never imports this module.

### 11.2 Representations, equations and units

`sigma` is the spectroscopic wavenumber `1/lambda` (never the angular
wavenumber `2*pi/lambda`).

| API | Coordinate (unit) | Equation | Returned density |
| --- | --- | --- | --- |
| `planck_wavelength_m` | lambda (m) | `2hc^2/lambda^5 / (exp(hc/(lambda k_B T)) - 1)` | W m^-2 sr^-1 m^-1 (= W m^-3 sr^-1) |
| `planck_wavelength_um` | lambda (um) | `1e-6 * B_lambda[per m](1e-6*lambda_um)` | W m^-2 sr^-1 um^-1 |
| `planck_frequency_hz` | nu (Hz) | `2h nu^3/c^2 / (exp(h nu/(k_B T)) - 1)` | W m^-2 sr^-1 Hz^-1 |
| `planck_wavenumber_m_inv` | sigma (m^-1) | `2hc^2 sigma^3 / (exp(hc sigma/(k_B T)) - 1)` | W m^-2 sr^-1 (m^-1)^-1 |
| `planck_wavenumber_cm_inv` | sigma (cm^-1) | `100 * B_sigma[per m^-1](100*sigma_cm)` | W m^-2 sr^-1 (cm^-1)^-1 |

Machine-readable: `PLANCK_REPRESENTATION_UNITS` (read-only mapping).
There is no generic `planck(x, T)`; units never come from numeric
magnitude.

Jacobian identities at the same physical point (`nu = c/lambda`,
`sigma = 1/lambda`):

    B_nu = B_lambda * lambda^2 / c
    B_sigma[per m^-1] = B_lambda[per m] * lambda^2 = c * B_nu
    B_lambda[per um] = 1e-6 * B_lambda[per m]
    B_sigma[per cm^-1] = 100 * B_sigma[per m^-1]
    => B_sigma[per cm^-1] = 1e-4 * lambda_um^2 * B_lambda[per um]

**No pi normalization.** B is already per steradian. No factor of pi or
2*pi is applied in `planck.py` (AST check: the name `pi` never occurs in
that module). `pi*B` appears only where a caller deliberately converts
isotropic radiance to hemispheric flux (T110's Lambertian relation;
`integral B dlambda = sigma_SB T^4 / pi`).

### 11.3 Shapes

Result shape = `temperature_k.shape + coordinate.shape` (outer product,
each argument scalar or 1-D). Scalar/scalar returns a 0-d read-only
`numpy.ndarray`. `temperature[layer]` + spectral grid gives
`B[layer, spectral]`, T100's `source_radiance` layout. Equal-length
arrays are never broadcast elementwise. Inputs are never mutated;
outputs are read-only.

### 11.4 Domain validation

Temperature and spectral coordinate: finite and strictly positive,
otherwise `ValueError` (no clipping/replacement). Inputs of more than
one dimension or empty arrays: `ValueError`. A valid input whose result
is not representable in double precision (e.g. `lambda*T > ~1e306` m K,
where `x` underflows to 0): `FloatingPointError`, never inf/NaN.

### 11.5 Numerical strategy

Bose-Einstein factor `1/(exp(x)-1)`:
* `x <= 50`: `1/expm1(x)` (full relative accuracy in the Rayleigh-Jeans
  regime; naive `exp(x)-1` loses ~6 digits at `x=1e-10`, confirmed by a
  negative-control test);
* `x > 50`: `exp(-x)/(-expm1(-x))`, never forms `exp(x)`, cannot
  overflow. Where `exp(-x)` underflows to 0 the radiance is exactly 0.0,
  even if the power-law prefactor overflowed (no `inf*0 = NaN`).

The switch point is not accuracy-critical (both forms are accurate over
`0 < x < 709`).

## 12. T120 validation record (DECISIONS.md D051)

Run: `results/runs/T120_planck_unit_validation_20260923T110739Z/` (PASS).
Tests: `tests/analytic/test_thermal_planck.py` (164 tests).

Tolerances were fixed before any comparison was run. Oracle tolerance
`rel_err <= 1e-14*(1+x)`: the exponent `x` is formed from three
double-rounded constants and ~3 operations (`|dx/x| <~ 8 eps`), which
perturbs B by `~x*|dx/x|` for `x >> 1`, plus ~10 eps from the prefactor
and Bose-Einstein factor, i.e. `~(2.2 + 1.8x)e-15`; the bound gives ~4x
headroom. It grows with `x` because the problem's condition number does.

| Check | Result |
| --- | --- |
| 50-digit `decimal` oracle, 13 T (50-10000 K) x 51 lambda (0.1 um-1 cm), all 5 APIs (647 compared points each, 16 underflow points each) | max rel error `1.04e-13` (all x); `8.9e-15` for `x <= 50`; max `rel/(1+x)` = `5.8e-16` |
| Regression 300 K / 10 um | `9.924033330070692` W m^-2 sr^-1 um^-1 (oracle `9.924033330070694`) |
| Regression 735 K / 1.02 um (Planck-only regression point, NOT a Venus radiance) | `0.4991387006731852` W m^-2 sr^-1 um^-1 (oracle `0.49913870067318544`) |
| Pointwise Jacobians (nu/lambda, sigma/lambda, sigma/nu, cm^-1/m^-1, um/m), 6 T x 97 lambda | max rel `1.14e-13`; max `rel/(1+x)` = `1.1e-15` |
| Finite-band invariance (5 bands; lambda_m, lambda_um, nu, sigma_m^-1, sigma_cm^-1) | max rel `1.0e-14` |
| per-m vs per-um band integral | `3.2e-15` (negative control: per-m density over um coordinates off by exactly `1e6`) |
| per-m^-1 vs per-cm^-1 band integral | `3.4e-15` (negative control: unscaled density off by exactly `100`) |
| Stefan-Boltzmann (100/300/735/1000/5772 K; lambda, nu, cm^-1; fixed domain lambda in [1e-9, 1] m; sigma_SB derived as `2 pi^5 k_B^4/(15 h^3 c^2)`) | max rel `1.5e-13` (at 100 K; the Rayleigh-Jeans tail beyond 1 m is ~1.5e-13 of the total, as expected) |
| Wien displacement (constant derived by root-finding `x = 5(1-e^-x)`) | `b = 2.8977719551851727e-3` m K (supplied `2.897771955e-3`); numerical argmax of B_lambda within `8.6e-8` |
| B_nu vs B_lambda peak location | differ by factor `1.759781` in wavelength (density maxima are not coordinate invariant) |
| Rayleigh-Jeans limit | `B/B_RJ - 1` follows `-x/2 + x^2/12` to `O(x^4)` for x = 1e-1 ... 1e-8 |
| Wien limit | `B/B_W - 1` follows `exp(-x)` for x = 20 ... 300 |
| Large x (to ~1.4e6) | finite, non-negative, exact 0.0 on underflow, no warnings |
| Positivity / strict monotonicity in T | confirmed on the oracle grid (strict where representable) |
| Vectorization (5 T x 23 lambda) vs scalar calls | max rel `2.2e-16` |
| No cross-spectral coupling, immutability, determinism | confirmed |
| Structural: no solar/Korkin/T100/T110/scipy import, no `pi` in `planck.py`; T100/T110 do not import Planck | confirmed (AST) |
| Mutation check (not part of the suite): dropping the 1e-6 or 100 density factor, naive `exp-1`, a 1e-9 constant perturbation, rounded textbook constants, swapped broadcasting | each detected by 8-33 failing tests |
| T110 bridge: black surface (`epsilon=1`), incl. vacuum to TOA | exact, `0.0` |
| T110 bridge: grey surface, no downwelling | exact, `0.0` |
| T100 bridge: `B[layer, spectral]` from a 6-layer temperature profile | finite, non-negative, bounded; per-cm^-1 vs per-um through transport `1.1e-15` |
| Isothermal T100+T110+T120 equilibrium (3 representations x epsilon in {0, 0.3, 0.7, 1}, 7 layers incl. vacuum and optically thick) | every boundary, both directions, surface and `F_down/pi` equal Planck(T) to `2.2e-16` |

**VALIDATION_MATRIX.md: V4 unchanged (PASS); new V4.1 (Planck spectral
source / unit-density / Jacobian validation) PASS; V5 unchanged
(NOT_STARTED, reserved for the ARTS comparison per CLAUDE.md §18).**

Permitted claim (verbatim): "The thermal-source module reproduces Planck
spectral radiance in wavelength, frequency, and spectroscopic-wavenumber
representations with validated SI/unit-density transformations and
Jacobian-equivalent band radiances."

Not claimed: Venus spectroscopy validity, LTE validity throughout Venus,
line-by-line absorption validity, HITRAN/HITEMP validity, CIA/continuum
validity, cloud thermal-scattering validity, VIRTIS calibration
validity, surface-emissivity retrieval validity.

## 13. Next thermal/spectroscopy task (not begun by T120) — specification frozen by T130

T130 (DECISIONS.md D052) froze the CO2 line-by-line conventions in
`SPECTROSCOPY_SPEC.md`. The T100 interface point is §10.2 there:
`alpha_m_inv = 100 * alpha_cm_inv` and `delta_tau = alpha_m_inv * path_m`
(dimensionless), supplied as T100's `delta_tau_abs[layer, spectral]`.
Nothing is wired into T100 yet (T140 onward).

Original T120 note:

The next stage in CLAUDE.md §3's order is line-by-line gas absorption
(stage 8), which T100 would consume as `delta_tau_abs`. It needs a
pre-registered spectroscopy specification (database/version,
isotopologues, partition functions, line shape, far-wing cut-off,
CLAUDE.md §10) before any code. Planck radiance for spectroscopy work in
cm^-1 must use `planck_wavenumber_cm_inv`.
