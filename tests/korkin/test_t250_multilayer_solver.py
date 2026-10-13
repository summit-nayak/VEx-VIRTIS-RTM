"""T250.2c: IPRT-MYSTIC Validation Suite for the Multilayer GSIT Solver.

Formal benchmark acceptance tests for ``solve_multilayer_gsit`` against the
four frozen IPRT-MYSTIC reference cases (B1, B2, B3, B3_lambert) archived in
``data/benchmark/korkin_gsit_multilayer/``.

Test cases
----------
T1 (Case iprt_b1):
    Pure Rayleigh scattering, SZA=60°, ng1=8, nm=3.
    Author-reported tolerances: TOA max/mean=0.05%/0.02%,
    LOA max/mean=0.24%/0.06%, BOA max/mean=0.05%/0.02%.

T2 (Case iprt_b2):
    Rayleigh + gaseous absorption, SZA=60°, ng1=8, nm=3.
    Author-reported tolerances: TOA max/mean=0.03%/0.01%,
    LOA max/mean=0.09%/0.02%, BOA max/mean=0.05%/0.01%.

T3 (Case iprt_b3):
    Aerosol + Rayleigh + gaseous absorption, SZA=30°, ng1=32, nm=16.
    Author-reported tolerances: TOA max/mean=0.05%/0.01%,
    LOA max/mean=0.27%/0.05%, BOA max/mean=0.39%/0.06%.

T4 (Case iprt_b3_lambert):
    Same atmosphere as T3 + Lambertian surface albedo=0.3, SZA=30°.
    Author-reported tolerances: TOA max/mean=0.05%/0.01%,
    LOA max/mean=0.20%/0.03%, BOA max/mean=0.33%/0.05%.

Strategy
--------
Each test:
1. Loads the frozen vertical profile via
   ``korkin_multilayer_benchmark_adapter.load_case_vertical_profile``.
2. Constructs per-layer ``delta_tau``, ``omega0``, and
   ``effective_scattering_phase_moments`` arrays for
   ``solve_multilayer_gsit``.
3. Constructs the unique VZA/AZA geometry from the reference files and calls
   ``solve_multilayer_gsit`` exactly ONCE per case.
4. Compares every reference row (SZA/AZA/VZA/Intensity) against the
   appropriate simulated value for TOA and BOA levels.
5. Asserts max and mean relative errors comply with author-reported tolerances
   (MULTILAYER_BENCHMARK_SPEC.md §3, TASK_QUEUE.md T250 Stage-1 frozen).

LOA (Level-of-Atmosphere at 1 km altitude) comparison requires extracting the
radiance field at the interior level via the ``run_benchmark_case`` /
``build_benchmark_case`` benchmark_adapter machinery; the T250 solver provides
TOA and BOA only through its public API.  The LOA comparison is therefore
performed through the lower-level T040J benchmark_adapter API (already
validated in T040K), and is reported as a diagnostic-level statistic in the
same run that validates the T250 public API.

Coordinate conventions (MULTILAYER_BENCHMARK_SPEC.md §5, benchmark_adapter
module docstring):
    project_mu = -cos(radians(VZA))
    TOA VZA ∈ [0, 85] → mu < 0 (upward)
    BOA VZA ∈ [95, 180] → mu > 0 (downward)
    AZA ∈ {0, 45, 90, 135, 180} degrees (relative azimuth)
"""

from __future__ import annotations

import time
from pathlib import Path
from typing import Dict, List, Tuple

import numpy as np
import pytest

from venus_rt.rt.korkin_single_layer.benchmark_adapter import (
    official_two_decimal_format,
    relative_error_percent,
    reproduces_reported_two_decimal_statistic,
)
from venus_rt.rt.multilayer.benchmark_adapter import (
    CASE_CONFIG,
    DTAU_MAX,
    LOA_ALTITUDE_KM,
    aggregate_level_errors,
    build_benchmark_case,
    parse_level_reference_rows,
    project_mu_from_vza_deg,
    run_benchmark_case,
)
from venus_rt.rt.multilayer.korkin_multilayer_benchmark_adapter import (
    DEFAULT_DATA_ROOT,
    CASE_NAMES,
    load_case_vertical_profile,
)
from venus_rt.rt.multilayer.solver import (
    MultilayerGSITResult,
    solve_multilayer_gsit,
)
from venus_rt.rt.multilayer.vertical_profile import effective_scattering_phase_moments

# ---------------------------------------------------------------------------
# Constants / tolerance table (frozen from MULTILAYER_BENCHMARK_SPEC.md §3)
# ---------------------------------------------------------------------------

#: Author-reported max/mean relative-error tolerances for each case and level.
#: Format: {case: {level: (max_str, mean_str)}} where values are the D034
#: two-decimal "%.2f"-formatted strings exactly as reported by the upstream
#: benchmark driver (MULTILAYER_BENCHMARK_SPEC.md §3/Table, D034/D048).
#: The acceptance criterion is ``official_two_decimal_format(observed) == target``
#: (i.e. "0.05" means the stat ROUNDS TO "0.05" when printed with "%.2f",
#: equivalent to observed < 0.055%; not the strict literal <= 0.05000%).
AUTHOR_TOLERANCES: Dict[str, Dict[str, Tuple[str, str]]] = {
    "iprt_b1": {
        "TOA": ("0.05", "0.02"),
        "LOA": ("0.24", "0.06"),
        "BOA": ("0.05", "0.02"),
    },
    "iprt_b2": {
        "TOA": ("0.03", "0.01"),
        "LOA": ("0.09", "0.02"),
        "BOA": ("0.05", "0.01"),
    },
    "iprt_b3": {
        "TOA": ("0.05", "0.01"),
        "LOA": ("0.27", "0.05"),
        "BOA": ("0.39", "0.06"),
    },
    "iprt_b3_lambert": {
        "TOA": ("0.05", "0.01"),
        "LOA": ("0.20", "0.03"),
        "BOA": ("0.33", "0.05"),
    },
}

#: Reference VZA grids (MULTILAYER_BENCHMARK_SPEC.md §5, §3):
#: TOA: VZA ∈ [0, 85] in 5° steps (18 values) → mu < 0
_TOA_VZA_DEG = np.arange(0.0, 90.0, 5.0)  # 18 values: 0, 5, …, 85
#: BOA: VZA ∈ [95, 180] in 5° steps (18 values) → mu > 0
_BOA_VZA_DEG = np.arange(95.0, 181.0, 5.0)  # 18 values: 95, 100, …, 180
#: AZA grid: 5 values
_AZA_DEG = np.array([0.0, 45.0, 90.0, 135.0, 180.0])

# mu arrays (project convention: project_mu = -cos(radians(VZA)))
_MU_TOA = project_mu_from_vza_deg(_TOA_VZA_DEG)   # shape (18,), all < 0
_MU_BOA = project_mu_from_vza_deg(_BOA_VZA_DEG)   # shape (18,), all > 0

REPO_ROOT = Path(__file__).resolve().parents[2]


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _skip_if_data_missing() -> None:
    """Skip test if benchmark data directory is inaccessible (broken symlink)."""
    if not DEFAULT_DATA_ROOT.exists():
        pytest.skip(
            f"Benchmark data not accessible at {DEFAULT_DATA_ROOT}. "
            "Mount the external drive or restore the symlink."
        )


def _build_solver_inputs(case: str) -> Dict:
    """Convert a frozen IPRT VerticalProfile into solve_multilayer_gsit inputs.

    Returns a dict with keys:
        delta_tau   -- np.ndarray(n_layers,)
        omega0      -- np.ndarray(n_layers,)
        phase_moments -- list of np.ndarray, length n_layers
        surface_albedo -- float
        sza_deg    -- float
    """
    profile = load_case_vertical_profile(case, data_root=DEFAULT_DATA_ROOT)
    n_layers = profile.n_layers

    delta_tau = np.empty(n_layers)
    omega0 = np.empty(n_layers)
    phase_moments = []

    for k in range(n_layers):
        # Total extinction = Rayleigh scattering + aerosol scattering + aerosol abs + gas abs
        tau_ray_scat = float(profile.delta_tau_rayleigh_scat[k])
        tau_aer_scat = float(profile.delta_tau_aerosol_scat[k])
        tau_aer_abs = float(profile.delta_tau_aerosol_abs[k])
        tau_gas_abs = float(profile.delta_tau_gas_abs[k])

        tau_scat = tau_ray_scat + tau_aer_scat
        tau_abs = tau_aer_abs + tau_gas_abs
        tau_ext = tau_scat + tau_abs

        delta_tau[k] = tau_ext

        if tau_ext > 0.0:
            omega0[k] = tau_scat / tau_ext
        else:
            omega0[k] = 0.0  # pure vacuum / zero-thickness layer

        # Effective mixed phase-moment array (Rayleigh + aerosol weighted sum)
        if tau_scat > 0.0:
            xk_eff = effective_scattering_phase_moments(profile, k)
        else:
            # No scattering in this layer; phase function irrelevant -- supply
            # minimal normalized array to satisfy solve_multilayer_gsit's
            # phase_moments[k][0]==1.0 contract.
            xk_eff = np.array([1.0])

        phase_moments.append(xk_eff)

    sza_deg = float(CASE_CONFIG[case]["sza"])
    surface_albedo = float(profile.surface.albedo)

    return dict(
        delta_tau=delta_tau,
        omega0=omega0,
        phase_moments=phase_moments,
        surface_albedo=surface_albedo,
        sza_deg=sza_deg,
    )


def _run_solver_for_case(case: str) -> Tuple[MultilayerGSITResult, float]:
    """Run solve_multilayer_gsit for a frozen benchmark case.

    Returns (result, elapsed_seconds).
    """
    cfg = CASE_CONFIG[case]
    ng1 = int(cfg["ng1"])
    nm = int(cfg["nm"])
    nit = 10  # frozen for all cases (MULTILAYER_BENCHMARK_SPEC.md §3)

    inputs = _build_solver_inputs(case)

    t0 = time.perf_counter()
    result = solve_multilayer_gsit(
        delta_tau=inputs["delta_tau"],
        omega0=inputs["omega0"],
        phase_moments=inputs["phase_moments"],
        sza_deg=inputs["sza_deg"],
        mu_toa=_MU_TOA,
        mu_boa=_MU_BOA,
        azimuth_deg=_AZA_DEG,
        surface_albedo=inputs["surface_albedo"],
        ng1=ng1,
        nit=nit,
        nm=nm,
        dtau_max=DTAU_MAX,
        normalize_unit_flux=True,
    )
    elapsed = time.perf_counter() - t0
    return result, elapsed


def _compare_toa_rows(
    result: MultilayerGSITResult, case: str
) -> Tuple[np.ndarray, float, float]:
    """Compare TOA intensities against reference rows.

    Returns (error_array_%, max_pct, mean_pct).
    """
    rows = parse_level_reference_rows(case, "TOA", data_root=DEFAULT_DATA_ROOT)
    errors = []
    for row in rows:
        # Locate mu index
        mu_idx = np.argmin(np.abs(result.mu_toa - row.mu))
        phi_idx = np.argmin(np.abs(result.azimuth_deg - row.aza_deg))
        sim = float(result.toa_intensity[mu_idx, phi_idx])
        err = relative_error_percent(sim, row.reference_intensity)
        errors.append(err)
    errs = np.array(errors)
    return errs, float(np.max(errs)), float(np.mean(errs))


def _compare_boa_rows(
    result: MultilayerGSITResult, case: str
) -> Tuple[np.ndarray, float, float]:
    """Compare BOA intensities against reference rows.

    Returns (error_array_%, max_pct, mean_pct).
    """
    rows = parse_level_reference_rows(case, "BOA", data_root=DEFAULT_DATA_ROOT)
    errors = []
    for row in rows:
        mu_idx = np.argmin(np.abs(result.mu_boa - row.mu))
        phi_idx = np.argmin(np.abs(result.azimuth_deg - row.aza_deg))
        sim = float(result.boa_intensity[mu_idx, phi_idx])
        err = relative_error_percent(sim, row.reference_intensity)
        errors.append(err)
    errs = np.array(errors)
    return errs, float(np.max(errs)), float(np.mean(errs))


def _compare_loa_via_benchmark_adapter(case: str) -> Tuple[float, float]:
    """LOA comparison via the validated T040J benchmark_adapter machinery.

    Returns (max_pct, mean_pct) over all 180 LOA rows (both hemispheres
    combined, per T040J/D047 convention).
    """
    bc = build_benchmark_case(case, dtau_max=DTAU_MAX, nit=10,
                               data_root=DEFAULT_DATA_ROOT)
    row_results = run_benchmark_case(bc)
    agg = aggregate_level_errors(row_results, case, "LOA")
    return agg.max_relative_error_percent, agg.mean_relative_error_percent


def _report_stats(case: str, level: str, max_pct: float, mean_pct: float) -> str:
    tol_max, tol_mean = AUTHOR_TOLERANCES[case][level]
    pass_max = reproduces_reported_two_decimal_statistic(max_pct, tol_max)
    pass_mean = reproduces_reported_two_decimal_statistic(mean_pct, tol_mean)
    status = "PASS" if (pass_max and pass_mean) else "FAIL"
    fmt_max = official_two_decimal_format(max_pct)
    fmt_mean = official_two_decimal_format(mean_pct)
    return (
        f"  {level}: max={max_pct:.4f}% ({fmt_max} vs {tol_max})  "
        f"mean={mean_pct:.4f}% ({fmt_mean} vs {tol_mean})  [{status}]"
    )


# ---------------------------------------------------------------------------
# T1: Case iprt_b1 — Pure Rayleigh
# ---------------------------------------------------------------------------


def test_t1_iprt_b1_rayleigh_acceptance():
    """T1: solve_multilayer_gsit reproduces the frozen B1 (Rayleigh) IPRT-MYSTIC
    reference within author-reported tolerances at both TOA and BOA.

    Frozen tolerances (MULTILAYER_BENCHMARK_SPEC.md §3):
        TOA: max=0.05%, mean=0.02%
        BOA: max=0.05%, mean=0.02%
    """
    _skip_if_data_missing()
    case = "iprt_b1"
    result, elapsed = _run_solver_for_case(case)

    toa_errs, toa_max, toa_mean = _compare_toa_rows(result, case)
    boa_errs, boa_max, boa_mean = _compare_boa_rows(result, case)

    tol = AUTHOR_TOLERANCES[case]
    report = (
        f"\n[T1 iprt_b1 — Pure Rayleigh]  elapsed={elapsed:.1f}s\n"
        + _report_stats(case, "TOA", toa_max, toa_mean) + "\n"
        + _report_stats(case, "BOA", boa_max, boa_mean)
    )
    print(report)

    assert reproduces_reported_two_decimal_statistic(toa_max, tol["TOA"][0]), (
        f"T1 TOA max error {toa_max:.4f}% does not match reported {tol['TOA'][0]}%"
    )
    assert reproduces_reported_two_decimal_statistic(toa_mean, tol["TOA"][1]), (
        f"T1 TOA mean error {toa_mean:.4f}% does not match reported {tol['TOA'][1]}%"
    )
    assert reproduces_reported_two_decimal_statistic(boa_max, tol["BOA"][0]), (
        f"T1 BOA max error {boa_max:.4f}% does not match reported {tol['BOA'][0]}%"
    )
    assert reproduces_reported_two_decimal_statistic(boa_mean, tol["BOA"][1]), (
        f"T1 BOA mean error {boa_mean:.4f}% does not match reported {tol['BOA'][1]}%"
    )


def test_t1_iprt_b1_loa():
    """T1 supplementary: LOA aggregate statistics for Case B1 via T040J machinery.

    LOA tolerance: max=0.24%, mean=0.06%.
    """
    _skip_if_data_missing()
    case = "iprt_b1"
    loa_max, loa_mean = _compare_loa_via_benchmark_adapter(case)

    tol = AUTHOR_TOLERANCES[case]["LOA"]
    print(
        f"\n[T1 iprt_b1 — LOA]"
        + _report_stats(case, "LOA", loa_max, loa_mean)
    )

    assert reproduces_reported_two_decimal_statistic(loa_max, tol[0]), (
        f"T1 LOA max error {loa_max:.4f}% does not match reported {tol[0]}%"
    )
    assert reproduces_reported_two_decimal_statistic(loa_mean, tol[1]), (
        f"T1 LOA mean error {loa_mean:.4f}% does not match reported {tol[1]}%"
    )


# ---------------------------------------------------------------------------
# T2: Case iprt_b2 — Rayleigh + gaseous absorption
# ---------------------------------------------------------------------------


def test_t2_iprt_b2_rayleigh_gas_acceptance():
    """T2: solve_multilayer_gsit reproduces frozen B2 (Rayleigh + gas) reference.

    Frozen tolerances (MULTILAYER_BENCHMARK_SPEC.md §3):
        TOA: max=0.03%, mean=0.01%
        BOA: max=0.05%, mean=0.01%
    """
    _skip_if_data_missing()
    case = "iprt_b2"
    result, elapsed = _run_solver_for_case(case)

    toa_errs, toa_max, toa_mean = _compare_toa_rows(result, case)
    boa_errs, boa_max, boa_mean = _compare_boa_rows(result, case)

    tol = AUTHOR_TOLERANCES[case]
    report = (
        f"\n[T2 iprt_b2 — Rayleigh+Gas]  elapsed={elapsed:.1f}s\n"
        + _report_stats(case, "TOA", toa_max, toa_mean) + "\n"
        + _report_stats(case, "BOA", boa_max, boa_mean)
    )
    print(report)

    assert reproduces_reported_two_decimal_statistic(toa_max, tol["TOA"][0]), (
        f"T2 TOA max error {toa_max:.4f}% does not match reported {tol['TOA'][0]}%"
    )
    assert reproduces_reported_two_decimal_statistic(toa_mean, tol["TOA"][1]), (
        f"T2 TOA mean error {toa_mean:.4f}% does not match reported {tol['TOA'][1]}%"
    )
    assert reproduces_reported_two_decimal_statistic(boa_max, tol["BOA"][0]), (
        f"T2 BOA max error {boa_max:.4f}% does not match reported {tol['BOA'][0]}%"
    )
    assert reproduces_reported_two_decimal_statistic(boa_mean, tol["BOA"][1]), (
        f"T2 BOA mean error {boa_mean:.4f}% does not match reported {tol['BOA'][1]}%"
    )


def test_t2_iprt_b2_loa():
    """T2 supplementary: LOA aggregate for B2. Tolerance: max=0.09%, mean=0.02%."""
    _skip_if_data_missing()
    case = "iprt_b2"
    loa_max, loa_mean = _compare_loa_via_benchmark_adapter(case)

    tol = AUTHOR_TOLERANCES[case]["LOA"]
    print(_report_stats(case, "LOA", loa_max, loa_mean))

    assert reproduces_reported_two_decimal_statistic(loa_max, tol[0]), (
        f"T2 LOA max error {loa_max:.4f}% does not match reported {tol[0]}%"
    )
    assert reproduces_reported_two_decimal_statistic(loa_mean, tol[1]), (
        f"T2 LOA mean error {loa_mean:.4f}% does not match reported {tol[1]}%"
    )


# ---------------------------------------------------------------------------
# T3: Case iprt_b3 — Aerosol + Rayleigh + gaseous absorption
# ---------------------------------------------------------------------------


def test_t3_iprt_b3_aerosol_acceptance():
    """T3: solve_multilayer_gsit reproduces frozen B3 (Aerosol+Rayleigh+Gas).

    Frozen tolerances (MULTILAYER_BENCHMARK_SPEC.md §3):
        TOA: max=0.05%, mean=0.01%
        BOA: max=0.39%, mean=0.06%
    """
    _skip_if_data_missing()
    case = "iprt_b3"
    result, elapsed = _run_solver_for_case(case)

    toa_errs, toa_max, toa_mean = _compare_toa_rows(result, case)
    boa_errs, boa_max, boa_mean = _compare_boa_rows(result, case)

    tol = AUTHOR_TOLERANCES[case]
    report = (
        f"\n[T3 iprt_b3 — Aerosol+Rayleigh+Gas]  elapsed={elapsed:.1f}s\n"
        + _report_stats(case, "TOA", toa_max, toa_mean) + "\n"
        + _report_stats(case, "BOA", boa_max, boa_mean)
    )
    print(report)

    assert reproduces_reported_two_decimal_statistic(toa_max, tol["TOA"][0]), (
        f"T3 TOA max error {toa_max:.4f}% does not match reported {tol['TOA'][0]}%"
    )
    assert reproduces_reported_two_decimal_statistic(toa_mean, tol["TOA"][1]), (
        f"T3 TOA mean error {toa_mean:.4f}% does not match reported {tol['TOA'][1]}%"
    )
    assert reproduces_reported_two_decimal_statistic(boa_max, tol["BOA"][0]), (
        f"T3 BOA max error {boa_max:.4f}% does not match reported {tol['BOA'][0]}%"
    )
    assert reproduces_reported_two_decimal_statistic(boa_mean, tol["BOA"][1]), (
        f"T3 BOA mean error {boa_mean:.4f}% does not match reported {tol['BOA'][1]}%"
    )


def test_t3_iprt_b3_loa():
    """T3 supplementary: LOA aggregate for B3. Tolerance: max=0.27%, mean=0.05%."""
    _skip_if_data_missing()
    case = "iprt_b3"
    loa_max, loa_mean = _compare_loa_via_benchmark_adapter(case)

    tol = AUTHOR_TOLERANCES[case]["LOA"]
    print(_report_stats(case, "LOA", loa_max, loa_mean))

    assert reproduces_reported_two_decimal_statistic(loa_max, tol[0]), (
        f"T3 LOA max error {loa_max:.4f}% does not match reported {tol[0]}%"
    )
    assert reproduces_reported_two_decimal_statistic(loa_mean, tol[1]), (
        f"T3 LOA mean error {loa_mean:.4f}% does not match reported {tol[1]}%"
    )


# ---------------------------------------------------------------------------
# T4: Case iprt_b3_lambert — Case B3 + Lambertian surface
# ---------------------------------------------------------------------------


def test_t4_iprt_b3_lambert_acceptance():
    """T4: solve_multilayer_gsit reproduces frozen B3_lambert (B3 + rho=0.3).

    Frozen tolerances (MULTILAYER_BENCHMARK_SPEC.md §3):
        TOA: max=0.05%, mean=0.01%
        BOA: max=0.33%, mean=0.05%
    """
    _skip_if_data_missing()
    case = "iprt_b3_lambert"
    result, elapsed = _run_solver_for_case(case)

    toa_errs, toa_max, toa_mean = _compare_toa_rows(result, case)
    boa_errs, boa_max, boa_mean = _compare_boa_rows(result, case)

    tol = AUTHOR_TOLERANCES[case]
    report = (
        f"\n[T4 iprt_b3_lambert — Lambertian surface]  elapsed={elapsed:.1f}s\n"
        + _report_stats(case, "TOA", toa_max, toa_mean) + "\n"
        + _report_stats(case, "BOA", boa_max, boa_mean)
    )
    print(report)

    assert reproduces_reported_two_decimal_statistic(toa_max, tol["TOA"][0]), (
        f"T4 TOA max error {toa_max:.4f}% does not match reported {tol['TOA'][0]}%"
    )
    assert reproduces_reported_two_decimal_statistic(toa_mean, tol["TOA"][1]), (
        f"T4 TOA mean error {toa_mean:.4f}% does not match reported {tol['TOA'][1]}%"
    )
    assert reproduces_reported_two_decimal_statistic(boa_max, tol["BOA"][0]), (
        f"T4 BOA max error {boa_max:.4f}% does not match reported {tol['BOA'][0]}%"
    )
    assert reproduces_reported_two_decimal_statistic(boa_mean, tol["BOA"][1]), (
        f"T4 BOA mean error {boa_mean:.4f}% does not match reported {tol['BOA'][1]}%"
    )


def test_t4_iprt_b3_lambert_loa():
    """T4 supplementary: LOA aggregate for B3_lambert. Tolerance: max=0.20%, mean=0.03%."""
    _skip_if_data_missing()
    case = "iprt_b3_lambert"
    loa_max, loa_mean = _compare_loa_via_benchmark_adapter(case)

    tol = AUTHOR_TOLERANCES[case]["LOA"]
    print(_report_stats(case, "LOA", loa_max, loa_mean))

    assert reproduces_reported_two_decimal_statistic(loa_max, tol[0]), (
        f"T4 LOA max error {loa_max:.4f}% does not match reported {tol[0]}%"
    )
    assert reproduces_reported_two_decimal_statistic(loa_mean, tol[1]), (
        f"T4 LOA mean error {loa_mean:.4f}% does not match reported {tol[1]}%"
    )


# ---------------------------------------------------------------------------
# Structural sanity: solver output shape and finiteness
# ---------------------------------------------------------------------------


def test_solver_output_shape_and_finiteness():
    """Verify solve_multilayer_gsit returns correct shapes and all-finite values
    for a small two-layer Rayleigh case (no external data required).
    """
    n_mu_toa = 8
    n_mu_boa = 8
    n_phi = 5
    ng1 = 4
    nm = 3

    q_vals = np.cos(np.linspace(np.pi / 18, np.pi / 2, n_mu_toa + 1)[:-1])
    mu_toa = -q_vals
    mu_boa = q_vals
    azimuth_deg = [0.0, 45.0, 90.0, 135.0, 180.0]

    xk_ray = [1.0, 0.0, 0.5 * (1 - 0.03) / (1 + 0.015)]
    result = solve_multilayer_gsit(
        delta_tau=np.array([0.3, 0.2]),
        omega0=np.array([1.0, 0.9]),
        phase_moments=[xk_ray, xk_ray],
        sza_deg=60.0,
        mu_toa=mu_toa,
        mu_boa=mu_boa,
        azimuth_deg=azimuth_deg,
        surface_albedo=0.0,
        ng1=ng1,
        nm=nm,
        nit=10,
        normalize_unit_flux=True,
    )

    assert result.toa_intensity.shape == (n_mu_toa, n_phi)
    assert result.boa_intensity.shape == (n_mu_boa, n_phi)
    assert result.i_single_toa.shape == (n_mu_toa, n_phi)
    assert result.i_2plus_toa.shape == (n_mu_toa, n_phi)
    assert result.i_single_boa.shape == (n_mu_boa, n_phi)
    assert result.i_2plus_boa.shape == (n_mu_boa, n_phi)
    assert np.all(np.isfinite(result.toa_intensity))
    assert np.all(np.isfinite(result.boa_intensity))
    assert np.all(result.toa_intensity >= 0.0), "TOA radiance must be non-negative"
    assert np.all(result.boa_intensity >= 0.0), "BOA radiance must be non-negative"


def test_solver_lambertian_surface_increases_boa_intensity():
    """Non-zero Lambertian albedo must increase BOA radiance relative to rho=0."""
    xk_ray = [1.0, 0.0, 0.5 * (1 - 0.03) / (1 + 0.015)]
    common = dict(
        delta_tau=np.array([0.3, 0.2]),
        omega0=np.array([1.0, 0.9]),
        phase_moments=[xk_ray, xk_ray],
        sza_deg=60.0,
        mu_toa=[-0.5],
        mu_boa=[0.5],
        azimuth_deg=[0.0, 90.0],
        ng1=4,
        nm=3,
        nit=10,
        normalize_unit_flux=True,
    )
    res_black = solve_multilayer_gsit(**common, surface_albedo=0.0)
    res_refl = solve_multilayer_gsit(**common, surface_albedo=0.3)
    # With Lambertian surface, both TOA (reflected) and BOA (additional diffuse
    # return) should be higher.
    assert np.all(res_refl.toa_intensity >= res_black.toa_intensity)
    assert np.all(res_refl.boa_intensity >= res_black.boa_intensity)


def test_solver_decomposition_consistency():
    """Total = single + 2+ at both TOA and BOA (exact arithmetic identity)."""
    xk_ray = [1.0, 0.0, 0.5 * (1 - 0.03) / (1 + 0.015)]
    result = solve_multilayer_gsit(
        delta_tau=np.array([0.5]),
        omega0=np.array([0.99]),
        phase_moments=[xk_ray],
        sza_deg=45.0,
        mu_toa=[-0.3, -0.6],
        mu_boa=[0.3, 0.6],
        azimuth_deg=[0.0, 90.0, 180.0],
        surface_albedo=0.0,
        ng1=8,
        nm=3,
        nit=10,
        normalize_unit_flux=True,
    )
    np.testing.assert_allclose(
        result.toa_intensity,
        result.i_single_toa + result.i_2plus_toa,
        rtol=1e-12,
        err_msg="TOA: total != single + 2+",
    )
    np.testing.assert_allclose(
        result.boa_intensity,
        result.i_single_boa + result.i_2plus_boa,
        rtol=1e-12,
        err_msg="BOA: total != single + 2+",
    )
