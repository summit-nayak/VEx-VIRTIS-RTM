"""T030N: Korkin single-layer benchmark adapter -- case assembly,
azimuth-dependent final-intensity reconstruction, and comparison
against the frozen reference table (TASK_QUEUE.md T030N,
DECISIONS.md D031).

**THIS IS A VALIDATION MODULE, NOT A TUNING MODULE.** It assembles the
already-validated T030C-M primitives into the two frozen benchmark
cases and compares the result against the archived reference table. It
must never alter `ng1`/`nlr`/`nit`/`nm`/phase moments/benchmark
geometry/reference data/the error formula/tolerances, and it contains
no case-specific special-casing of individual benchmark rows.

-------------------------------------------------------------------------
Final reconstruction equation (frozen; this task's own instructions 5-7,
Korkin Sec. 3.6.2)
-------------------------------------------------------------------------

    I_sim(mu, phi) = I_single_exact_full(mu, mu0, phi, tau0, xk_rt)
                     + I_2plus(mu, phi)

    I_2plus(mu, phi) = I_2plus^0(mu)
                       + 2 * sum_{m=1}^{nm-1} I_2plus^m(mu) * cos(m*phi)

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
contract) and never doubled here. No `omega0`, `1/2`, or `pi` factor is
inserted beyond what `apply_single_scattering_albedo_scaling` (T030G)
already supplies once, upstream, when `xk_rt` is built.

For `m=0`/upward reflecting cases, surface reflection is already
carried entirely inside T030M's own `I_2plus^0` (T030J's direct-beam
term is added once, inside T030M's BOA boundary condition, T030M/D030) --
this module never calls `direct_beam_lambertian_reflection_boa` itself,
so the surface term cannot be added a second time here (verified
structurally: this module does not import that function).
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
from venus_rt.rt.korkin_single_layer.quadrature import DoubleGaussQuadrature
from venus_rt.rt.korkin_single_layer.single_scattering import (
    exact_single_scattering_boa_downward,
    exact_single_scattering_toa_upward,
)
from venus_rt.rt.korkin_single_layer.source_function_integration import (
    arbitrary_direction_source_function_integration,
)

__all__ = [
    "ReferenceRow",
    "parse_reference_table",
    "solve_fourier_orders",
    "i2plus_components_by_mu",
    "reconstruct_2plus",
    "exact_single_scattering_full",
    "reconstruct_intensity",
    "relative_error_percent",
    "RowResult",
    "run_benchmark_case",
    "aggregate_hemisphere_errors",
    "HemisphereAggregate",
]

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


def reconstruct_intensity(mu: float, phi: float, mu0: float, tau0: float, xk_rt, i2plus_m) -> tuple[float, float, float]:
    """`I_sim = I_single_exact_full + I_2plus_fourier` (this task's
    instruction 7 -- "the only final assembly formula"). Returns
    `(i_single, i_2plus, i_sim)`."""
    i_single = exact_single_scattering_full(mu, mu0, phi, tau0, xk_rt)
    i_2plus = reconstruct_2plus(i2plus_m, phi)
    return i_single, i_2plus, i_single + i_2plus


def relative_error_percent(sim: float, ref: float) -> float:
    """The pre-registered metric, unmodified (this task's instruction
    8/16 -- no floor, no hybrid rule, per T030B/D012's own resolution
    that all reference values are safely nonzero)."""
    return abs(sim - ref) / abs(ref) * 100.0


@dataclass(frozen=True)
class RowResult:
    """One row of the row-level audit table (this task's instruction 8)."""

    index: int
    case: str
    sza_deg: float
    aza_deg: float
    mu: float
    hemisphere: str
    reference_intensity: float
    i_single: float
    i_2plus: float
    i_sim: float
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
        i_single, i_2plus, i_sim = reconstruct_intensity(row.mu, phi, mu0, tau0, xk_rt, i2plus_by_mu[row.mu])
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
                i_sim=i_sim,
                abs_diff=abs(i_sim - ref),
                relative_error_percent=relative_error_percent(i_sim, ref),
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
