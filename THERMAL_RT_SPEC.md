# Thermal Radiative-Transfer Specification — T100/T110 (non-scattering absorption-only stage + opaque Lambertian surface boundary)

Frozen specification for the thermal RT development track (CLAUDE.md §3
stages 5-6), analogous in role to `tests/korkin/BENCHMARK_SPEC.md`/
`tests/korkin/MULTILAYER_BENCHMARK_SPEC.md` for the solar/Korkin GSIT
track. This document freezes the governing equation, coordinate
convention, spectral-array shapes, and validation record for
`src/venus_rt/rt/thermal/absorption_only.py` (T100, TASK_QUEUE.md,
DECISIONS.md D049) and `src/venus_rt/rt/thermal/surface_boundary.py`
(T110, TASK_QUEUE.md, DECISIONS.md D050).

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

## 10. Next thermal-track task (not begun by T110)

A future task maps `surface_temperature -> B_surface` (the Planck
function), with explicit spectral-unit validation, kept separate so
Planck-unit conventions never contaminate T110's own boundary-condition
validation. Thermal scattering (H2SO4 aerosol/cloud, CLAUDE.md §3 stage
11) and coupled surface-atmosphere iteration remain later, unstarted
stages.
