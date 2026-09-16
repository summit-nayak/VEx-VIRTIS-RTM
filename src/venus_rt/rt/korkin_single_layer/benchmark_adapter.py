"""T030N: Korkin single-layer benchmark adapter -- case assembly,
azimuth-dependent final-intensity reconstruction, and comparison
against the frozen reference table (TASK_QUEUE.md T030N,
DECISIONS.md D031, **corrected** D032 -- see "Two distinct
normalizations" below, resolving Blocker B007; **reporting-semantics
correction** D034 -- see `official_two_decimal_format`/
`reproduces_reported_two_decimal_statistic` below, refining B008).

**D034 note**: the `0.02`/`0.10`/`0.07`/`0.12`/`0.06`-type numbers in
`t030_korkin_single_layer_benchmark.yaml`/`BENCHMARK_SPEC.md` Section 6
were established (primary-source, human-operator-supplied) to be the
official `korkins/gsit.py` driver's own `"%.2f"`-formatted REPORTED
`emax`/`eavr` statistics, not exact upper-bound acceptance thresholds.
The FROZEN_GATES-style literal `<=` comparison used by T030N/D031-D033
remains preserved, unmodified, as a SUPERSEDED audit-trail
interpretation (never deleted or rewritten) -- it is simply not the
scientifically correct reproduction criterion. The corrected criterion
(`reproduces_reported_two_decimal_statistic`) checks whether this
project's own independently-computed statistic, formatted the same
way, reproduces the source's own reported two-decimal string exactly.

**THIS IS A VALIDATION MODULE, NOT A TUNING MODULE.** It assembles the
already-validated T030C-M primitives into the two frozen benchmark
cases and compares the result against the archived reference table. It
must never alter `ng1`/`nlr`/`nit`/`nm`/phase moments/benchmark
geometry/reference data/the error formula/tolerances, and it contains
no case-specific special-casing of individual benchmark rows. It must
never modify, and does not import for computation, `phase_moment_
scaling.py`'s own scattering-physics scaling functions (`apply_single_
scattering_albedo_scaling`) -- **the internal RT normalization
(`xk_rt=(omega0/2)*xk`, `I0_internal=2*pi`) is frozen, unchanged, and
out of scope for this module** (D019/D020, reaffirmed by D032 below).

-------------------------------------------------------------------------
Two distinct normalizations (D032, resolving Blocker B007) -- do not
conflate them
-------------------------------------------------------------------------

**(1) INTERNAL solver normalization** (T030G/D019/D020, frozen,
unchanged by this module): the RTE is solved throughout T030H-M under
`I0_internal = 2*pi` (`TOA_INCIDENT_FLUX_I0`, `phase_moment_scaling.py`),
which is why `xk_rt = (omega0/2)*xk` is the correct scaling for every
scattering-physics computation (Eq. 24 -> Eq. 26, D020) -- this is
**not** touched, reconsidered, or re-derived here.

**(2) BENCHMARK-OUTPUT normalization** (new evidence resolving B007,
D032): the manuscript's own official benchmark driver, AFTER assembling
the complete internal intensity (exact single scattering + Fourier
multiple scattering, in `I0_internal=2*pi` units), applies one further,
DISTINCT scaling step before writing the comparison table:

    Itoa *= 0.5/np.pi
    Iboa *= 0.5/np.pi
    # "Scale to unit flux on TOA"

i.e. `I_benchmark = I_internal / (2*pi)`. This is a benchmark-output
UNIT conversion (comparable to converting Kelvin to Celsius after a
physics calculation is complete), not a change to the RTE physics or to
any scattering coefficient -- it is applied exactly once, here, strictly
AFTER `I_internal = I_single_exact_full + I_2plus_fourier` is fully
assembled, never inside any T030H-M scattering primitive.

**Why the competing `omega0/(4*pi)` hypothesis (this project's own
prior B007 candidate, DECISIONS.md D031) is REJECTED (D032)**: that
candidate would have moved this exact same `1/(2*pi)` factor INSIDE the
scattering-physics scaling (`AZIMUTHAL_M0_ALBEDO_FACTOR`), contradicting
the manuscript's own explicit Eq. 25 (`I0=2*pi`) -> Eq. 26
(`omega0/(4*pi)*I0 = omega0/2`) algebraic chain, and would have altered
every T030G-M module's already-validated internal physics to fix what
is, per the new evidence, purely an output-unit mismatch. `omega0/2`
REMAINS the correct internal scaling; `omega0/(4*pi)` was never applied
and is explicitly rejected below.

-------------------------------------------------------------------------
Final reconstruction equation (frozen; this task's own instructions 5-7,
Korkin Sec. 3.6.2)
-------------------------------------------------------------------------

    I_single_exact_full(mu, mu0, phi, tau0, xk_rt)   -- T030H, internal units
    I_2plus(mu, phi) = I_2plus^0(mu)
                       + 2 * sum_{m=1}^{nm-1} I_2plus^m(mu) * cos(m*phi)  -- T030M, internal units

    I_internal(mu, phi) = I_single_exact_full(mu, phi) + I_2plus(mu, phi)

    I_unit_flux(mu, phi) = internal_intensity_to_unit_toa_flux(I_internal(mu, phi))
                         = I_internal(mu, phi) / (2*pi)

Only `I_unit_flux` is compared against the frozen reference table.

`I_single_exact_full` is T030H's own closed form, evaluated with the
FULL (unexpanded, non-Fourier-decomposed) phase function via
`legendre_phase_function` -- never reconstructed from truncated Fourier
components (this task's instruction 5's own explicit "central Korkin
bookkeeping rule"). `I_2plus^m(mu)` is T030M's
`arbitrary_direction_source_function_integration(...).I_2plus_boundary`,
using a T030L4 Gauss field solved fresh (`nit=10`, no state carried
between Fourier orders) for that same `m`. The factor `2` for `m>=1`
appears exactly once, inside this module's own `reconstruct_2plus` --
never inside T030M (T030M/D030's own "Fourier-truncation bookkeeping"
contract) and never doubled here. No `omega0`, `1/2`, or extra `pi`
factor is inserted beyond what `apply_single_scattering_albedo_scaling`
(T030G) already supplies once, upstream, when `xk_rt` is built, and the
single output-normalization division by `2*pi` applied exactly once,
here, after assembly.

For `m=0`/upward reflecting cases, surface reflection is already
carried entirely inside T030M's own `I_2plus^0` (T030J's direct-beam
term is added once, inside T030M's BOA boundary condition, T030M/D030) --
this module never calls `direct_beam_lambertian_reflection_boa` itself,
so the surface term cannot be added a second time here (verified
structurally: this module does not import that function). The
benchmark-output normalization is applied to `I_internal` (the SUM of
`I_single_exact_full` and `I_2plus`, which already contains the surface
term) -- **never to the surface and atmospheric terms separately before
their sum** -- so surface and atmospheric contributions are converted
together, only after final assembly, exactly once.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

import numpy as np

from venus_rt.rt.korkin_single_layer.gauss_seidel_iteration import (
    GaussSeidelIterationResult,
    gauss_seidel_fourier_order,
)
from venus_rt.rt.korkin_single_layer.optical_depth_grid import ElementLayerGrid
from venus_rt.rt.korkin_single_layer.phase_function import legendre_phase_function  # noqa: F401  (re-exported for diagnostics)
from venus_rt.rt.korkin_single_layer.phase_moment_scaling import TOA_INCIDENT_FLUX_I0
from venus_rt.rt.korkin_single_layer.quadrature import DoubleGaussQuadrature
from venus_rt.rt.korkin_single_layer.single_scattering import (
    exact_single_scattering_boa_downward,
    exact_single_scattering_toa_upward,
)
from venus_rt.rt.korkin_single_layer.source_function_integration import (
    arbitrary_direction_source_function_integration,
)

__all__ = [
    "BENCHMARK_UNIT_FLUX_CONVERSION_FACTOR",
    "internal_intensity_to_unit_toa_flux",
    "ReferenceRow",
    "parse_reference_table",
    "solve_fourier_orders",
    "i2plus_components_by_mu",
    "reconstruct_2plus",
    "exact_single_scattering_full",
    "reconstruct_intensity",
    "relative_error_percent",
    "relative_error_percent_official_form",
    "official_two_decimal_format",
    "reproduces_reported_two_decimal_statistic",
    "RowResult",
    "run_benchmark_case",
    "aggregate_hemisphere_errors",
    "HemisphereAggregate",
]

#: Benchmark-OUTPUT unit-flux conversion factor (D032, resolving B007):
#: ``I_benchmark = I_internal / TOA_INCIDENT_FLUX_I0 = I_internal / (2*pi)``,
#: matching the official benchmark driver's own ``Itoa *= 0.5/np.pi``
#: ("Scale to unit flux on TOA"). Deliberately derived FROM
#: `TOA_INCIDENT_FLUX_I0` (read-only import, T030G/D019/D020's frozen
#: internal-normalization constant) rather than restated as a bare
#: literal ``1/(2*pi)`` -- this keeps the traceable link between the two
#: distinct normalizations explicit rather than an unexplained number.
BENCHMARK_UNIT_FLUX_CONVERSION_FACTOR = 1.0 / TOA_INCIDENT_FLUX_I0


def internal_intensity_to_unit_toa_flux(i_internal):
    """Convert an internal-units intensity (`I0_internal=2*pi`,
    T030G/D019/D020, UNCHANGED) to the benchmark's own unit-TOA-flux
    output convention (D032, resolving Blocker B007):

        I_unit_flux = I_internal * BENCHMARK_UNIT_FLUX_CONVERSION_FACTOR
                    = I_internal / (2*pi)

    This is the ONLY place in this module (and the only place in the
    whole T030 codebase) where this benchmark-output conversion is
    applied. It must be called exactly once, on the fully-assembled
    `I_internal = I_single_exact_full + I_2plus`, never on `I_single`/
    `I_2plus` individually before their sum, and never anywhere inside
    T030H-M's own internal scattering-physics primitives.
    """
    return i_internal * BENCHMARK_UNIT_FLUX_CONVERSION_FACTOR

_EXPECTED_N_DATA_ROWS = 80


@dataclass(frozen=True)
class ReferenceRow:
    """One row of the archived reference table, in its original,
    unreordered file position (`index`, 0-based over the 80 data
    rows -- this task's instruction 2's own "maintain the original
    reference-table row index")."""

    index: int
    sza_deg: float
    aza_deg: float
    mu: float
    rayleigh_ref: float
    aerosol_ref: float

    @property
    def hemisphere(self) -> str:
        """``"TOA"`` for `mu<0` (ascending), ``"BOA"`` for `mu>0`
        (descending) -- the frozen `reference_table_layout.geometry_
        mapping` (`t030_korkin_single_layer_benchmark.yaml`), stated
        directly by the paper's own Appendix text, not inferred."""
        if self.mu < 0.0:
            return "TOA"
        if self.mu > 0.0:
            return "BOA"
        raise ValueError(f"reference row {self.index} has mu=0, which has no TOA/BOA mapping")


def parse_reference_table(path) -> list[ReferenceRow]:
    """Parse the frozen, read-only reference table (columns: `SZA AZA
    mu Rayleigh Aerosol+Surface`, one `#`-prefixed header line, this
    task's instruction 2). Rows are returned in their original file
    order; never reordered or filtered.

    Hard-tests the expected structure (exactly 80 data rows, all
    finite, no zero/negative reference intensities, `SZA=45`, `AZA` in
    the frozen set) -- raises `ValueError` if any check fails, rather
    than silently accepting a corrupted/altered file.
    """
    lines = Path(path).read_text().splitlines()
    data_lines = [ln for ln in lines if ln.strip() and not ln.strip().startswith("#")]
    if len(data_lines) != _EXPECTED_N_DATA_ROWS:
        raise ValueError(
            f"expected exactly {_EXPECTED_N_DATA_ROWS} data rows in {path}, found {len(data_lines)}"
        )

    rows: list[ReferenceRow] = []
    allowed_aza = {0.0, 45.0, 90.0, 135.0, 180.0}
    for i, line in enumerate(data_lines):
        parts = line.split()
        if len(parts) != 5:
            raise ValueError(f"reference row {i} does not have exactly 5 columns: {line!r}")
        sza, aza, mu, rayleigh, aerosol = (float(p) for p in parts)
        if sza != 45.0:
            raise ValueError(f"reference row {i}: expected SZA=45, got {sza}")
        if aza not in allowed_aza:
            raise ValueError(f"reference row {i}: AZA={aza} not in the frozen set {sorted(allowed_aza)}")
        if not (np.isfinite(rayleigh) and np.isfinite(aerosol) and np.isfinite(mu)):
            raise ValueError(f"reference row {i}: non-finite value(s): {line!r}")
        if rayleigh <= 0.0 or aerosol <= 0.0:
            raise ValueError(f"reference row {i}: non-positive reference intensity: {line!r}")
        if mu == 0.0:
            raise ValueError(f"reference row {i}: mu=0 has no TOA/BOA mapping: {line!r}")
        rows.append(ReferenceRow(index=i, sza_deg=sza, aza_deg=aza, mu=mu, rayleigh_ref=rayleigh, aerosol_ref=aerosol))
    return rows


def solve_fourier_orders(
    quadrature: DoubleGaussQuadrature,
    grid: ElementLayerGrid,
    mu0: float,
    xk_rt,
    rho: float,
    nm: int,
    nit: int,
) -> dict[int, GaussSeidelIterationResult]:
    """Run T030L4 independently for every retained Fourier order
    `m = 0 .. nm-1`, at the frozen `nit` (this task's instruction 4).

    Each call is a fresh, independent `gauss_seidel_fourier_order`
    invocation with its own internally-built diffuse operator (`W`
    omitted) -- **no state (accumulated field, diagnostics, or `W`
    matrix) is carried between Fourier orders**, matching this task's
    own explicit "run each Fourier-order solution from a fresh state"
    requirement structurally (each `m` gets its own independent Python
    call with no shared mutable object passed across calls).
    """
    if not isinstance(nm, (int, np.integer)) or nm < 1:
        raise ValueError(f"nm must be a positive int, got {nm!r}")
    return {m: gauss_seidel_fourier_order(quadrature, grid, m, mu0, xk_rt, rho, nit) for m in range(nm)}


def i2plus_components_by_mu(
    quadrature: DoubleGaussQuadrature,
    grid: ElementLayerGrid,
    mu0: float,
    xk_rt,
    rho: float,
    gs_results: dict[int, GaussSeidelIterationResult],
    mu_values,
) -> dict[float, np.ndarray]:
    """For every requested (signed, arbitrary) `mu` and every retained
    Fourier order, compute `I_2plus^m(mu)` via T030M -- once per
    `(mu, m)` pair, reused across all azimuths for that `mu` (this
    task's instruction 6's own reconstruction formula depends on `mu`
    only through these per-order components, not on azimuth).

    Returns
    -------
    dict[float, numpy.ndarray]
        `mu -> array of shape (nm,)`, ordered `m=0..nm-1`.
    """
    nm = len(gs_results)
    out: dict[float, np.ndarray] = {}
    for mu in mu_values:
        mu_val = float(mu)
        components = np.empty(nm, dtype=float)
        for m in range(nm):
            result = arbitrary_direction_source_function_integration(
                quadrature, grid, m, mu_val, mu0, xk_rt, rho, gs_results[m]
            )
            components[m] = result.I_2plus_boundary
        out[mu_val] = components
    return out


def reconstruct_2plus(i2plus_m, phi: float) -> float:
    """`I_2plus(phi) = I_2plus^0 + 2 * sum_{m=1}^{nm-1} I_2plus^m *
    cos(m*phi)` (this task's instruction 6). The factor `2` for `m>=1`
    is applied exactly once, here, and nowhere else; `m=0` is added
    exactly once, unscaled, as the loop's own starting value (not
    inside the `m>=1` loop)."""
    arr = np.asarray(i2plus_m, dtype=float)
    if arr.ndim != 1 or arr.shape[0] < 1:
        raise ValueError(f"i2plus_m must be a non-empty 1-D array, got shape {arr.shape!r}")
    total = float(arr[0])
    for m in range(1, arr.shape[0]):
        total += 2.0 * float(arr[m]) * np.cos(m * phi)
    return total


def exact_single_scattering_full(mu: float, mu0: float, phi: float, tau0: float, xk_rt) -> float:
    """Exact, FULL (unexpanded) atmospheric single scattering at
    `(mu, phi)` -- T030H's own closed forms, using the full phase
    function via `legendre_phase_function` (T030F), never a
    Fourier-truncated reconstruction (this task's instruction 5's own
    "central Korkin bookkeeping rule"). Dispatches by the sign of `mu`
    exactly as T030H's own validators require (`mu<0` ascending/TOA,
    `mu>0` descending/BOA)."""
    if mu < 0.0:
        return float(exact_single_scattering_toa_upward(mu, mu0, phi, tau0, xk_rt))
    if mu > 0.0:
        return float(exact_single_scattering_boa_downward(mu, mu0, phi, tau0, xk_rt))
    raise ValueError("mu must not be exactly 0 (no TOA/BOA mapping)")


def reconstruct_intensity(
    mu: float, phi: float, mu0: float, tau0: float, xk_rt, i2plus_m
) -> tuple[float, float, float, float]:
    """`I_internal = I_single_exact_full + I_2plus_fourier` (this task's
    original instruction 7 -- "the only final assembly formula"), then
    `I_unit_flux = internal_intensity_to_unit_toa_flux(I_internal)`
    (D032, resolving B007) -- the benchmark-output conversion is applied
    exactly once, to the fully-assembled sum, never to `i_single`/
    `i_2plus` separately.

    Returns
    -------
    tuple[float, float, float, float]
        `(i_single, i_2plus, i_internal, i_unit_flux)`. `i_single` and
        `i_2plus` remain in INTERNAL (`I0=2*pi`) units, unchanged from
        before D032 -- only `i_internal`'s already-summed total is
        converted, giving `i_unit_flux`, the quantity actually compared
        against the reference table.
    """
    i_single = exact_single_scattering_full(mu, mu0, phi, tau0, xk_rt)
    i_2plus = reconstruct_2plus(i2plus_m, phi)
    i_internal = i_single + i_2plus
    i_unit_flux = internal_intensity_to_unit_toa_flux(i_internal)
    return i_single, i_2plus, i_internal, i_unit_flux


def relative_error_percent(sim: float, ref: float) -> float:
    """The pre-registered metric, unmodified (this task's instruction
    8/16 -- no floor, no hybrid rule, per T030B/D012's own resolution
    that all reference values are safely nonzero)."""
    return abs(sim - ref) / abs(ref) * 100.0


def relative_error_percent_official_form(sim: float, ref: float) -> float:
    """The official `korkins/gsit.py` benchmark driver's own error
    formula, `err = 100*(sim/ref - 1)`, `abs(err)` -- kept ONLY for an
    explicit equivalence check against `relative_error_percent` above
    (D034, resolving/refining B008's validation-semantics question),
    never used in place of it. Algebraically identical to
    `relative_error_percent` whenever `ref>0`
    (`abs(100*(sim/ref-1)) == 100*abs(sim-ref)/ref == 100*abs(sim-ref)/abs(ref)`)
    -- true for every row of the frozen reference table, confirmed
    zero/negative-free by T030B/D012."""
    return abs(100.0 * (sim / ref - 1.0))


def official_two_decimal_format(value: float) -> str:
    """Format a percentage value exactly as the official
    `korkins/gsit.py` benchmark driver reports its own `emax`/`eavr`
    statistics -- Python's `"%.2f" % value` (D034). This is a
    REPORTING-PRECISION helper, not a new tolerance or a change to any
    frozen numerical comparison: it is used only to determine whether
    this project's own independently-computed aggregate statistic
    reproduces the source's own two-decimal-rounded reported value,
    per the corrected V2 criterion (D034, superseding the earlier
    literal-exact-threshold interpretation, D031-D033)."""
    return "%.2f" % value


def reproduces_reported_two_decimal_statistic(observed: float, reported: str) -> bool:
    """`True` iff `observed`, formatted the same way the source itself
    reports its statistics (`official_two_decimal_format`), exactly
    equals the source's own reported two-decimal string `reported`
    (e.g. `"0.02"`, `"0.10"`) -- the corrected V2 pass criterion at the
    per-metric level (D034)."""
    return official_two_decimal_format(observed) == reported


@dataclass(frozen=True)
class RowResult:
    """One row of the row-level audit table (this task's instruction 8;
    extended by D032/B007's resolution to carry both normalizations
    explicitly, per that task's own instruction 5).

    `i_single`/`i_2plus`/`i_internal` remain in INTERNAL (`I0=2*pi`)
    units, exactly as produced by T030H/T030M -- unchanged by D032.
    `i_unit_flux = internal_intensity_to_unit_toa_flux(i_internal)` is
    the benchmark-output-normalized quantity actually compared against
    `reference_intensity` (`abs_diff`/`relative_error_percent` are
    computed from `i_unit_flux`, never from `i_internal`).
    """

    index: int
    case: str
    sza_deg: float
    aza_deg: float
    mu: float
    hemisphere: str
    reference_intensity: float
    i_single: float
    i_2plus: float
    i_internal: float
    i_unit_flux: float
    abs_diff: float
    relative_error_percent: float


def run_benchmark_case(
    case_name: str,
    rows: list[ReferenceRow],
    ref_field: str,
    quadrature: DoubleGaussQuadrature,
    grid: ElementLayerGrid,
    mu0: float,
    xk_rt,
    rho: float,
    nm: int,
    nit: int,
) -> list[RowResult]:
    """Assemble and compare one full benchmark case against every row
    in `rows` (this task's instructions 3-8). `ref_field` selects
    `"rayleigh_ref"` or `"aerosol_ref"`.

    Solves all `nm` Fourier orders once (fresh state per order),
    computes `I_2plus^m(mu)` once per distinct signed `mu` actually
    present in `rows` (reused across azimuths for that `mu`), then
    reconstructs and compares every row -- in the ORIGINAL row order,
    never reordered.
    """
    gs_results = solve_fourier_orders(quadrature, grid, mu0, xk_rt, rho, nm, nit)
    mu_values = sorted({row.mu for row in rows})
    i2plus_by_mu = i2plus_components_by_mu(quadrature, grid, mu0, xk_rt, rho, gs_results, mu_values)

    tau0 = grid.tau0
    results: list[RowResult] = []
    for row in rows:
        phi = np.radians(row.aza_deg)
        i_single, i_2plus, i_internal, i_unit_flux = reconstruct_intensity(
            row.mu, phi, mu0, tau0, xk_rt, i2plus_by_mu[row.mu]
        )
        ref = getattr(row, ref_field)
        results.append(
            RowResult(
                index=row.index,
                case=case_name,
                sza_deg=row.sza_deg,
                aza_deg=row.aza_deg,
                mu=row.mu,
                hemisphere=row.hemisphere,
                reference_intensity=ref,
                i_single=i_single,
                i_2plus=i_2plus,
                i_internal=i_internal,
                i_unit_flux=i_unit_flux,
                abs_diff=abs(i_unit_flux - ref),
                relative_error_percent=relative_error_percent(i_unit_flux, ref),
            )
        )
    return results


@dataclass(frozen=True)
class HemisphereAggregate:
    """Per-case, per-hemisphere aggregate statistics (this task's
    instruction 11)."""

    case: str
    hemisphere: str
    count: int
    max_relative_error_percent: float
    mean_relative_error_percent: float
    worst_row_index: int
    worst_aza_deg: float
    worst_mu: float


def aggregate_hemisphere_errors(row_results: list[RowResult], case: str, hemisphere: str) -> HemisphereAggregate:
    subset = [r for r in row_results if r.case == case and r.hemisphere == hemisphere]
    if not subset:
        raise ValueError(f"no rows found for case={case!r}, hemisphere={hemisphere!r}")
    errors = np.array([r.relative_error_percent for r in subset], dtype=float)
    worst = subset[int(np.argmax(errors))]
    return HemisphereAggregate(
        case=case,
        hemisphere=hemisphere,
        count=len(subset),
        max_relative_error_percent=float(np.max(errors)),
        mean_relative_error_percent=float(np.mean(errors)),
        worst_row_index=worst.index,
        worst_aza_deg=worst.aza_deg,
        worst_mu=worst.mu,
    )
