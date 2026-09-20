# Thermal Radiative-Transfer Specification — T100 (non-scattering absorption-only stage)

Frozen specification for the thermal RT development track (CLAUDE.md §3
stages 5+), analogous in role to `tests/korkin/BENCHMARK_SPEC.md`/
`tests/korkin/MULTILAYER_BENCHMARK_SPEC.md` for the solar/Korkin GSIT
track. This document freezes the governing equation, coordinate
convention, spectral-array shapes, and validation record for
`src/venus_rt/rt/thermal/absorption_only.py` (T100, TASK_QUEUE.md,
DECISIONS.md D049).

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

## 9. Next thermal-track task (not begun by T100)

T110 — Thermal surface boundary (CLAUDE.md §3 stage 6): construct a
physical BOA boundary condition (surface temperature, emissivity,
reflected downwelling thermal radiation) to feed into T100's own
`I_BOA` input, validated against vacuum/black-surface/isothermal
limiting cases.
