"""T240 Stage 2: Validation of Single-Layer Korkin GSIT Multiple-Scattering Solver.

Tests covering:
- T1: Rayleigh Benchmark (reproduce reference table within 0.02% author tolerance)
- T2: Aerosol + Lambertian Surface Benchmark (TOA max <= 0.10%, BOA max <= 0.12%)
- T3: Energy Conservation in conservative limit (omega0=1.0, rho=0.0, residual < 0.5%)
- T4: Pure Absorption Limit (omega0=0.0 collapses to exact Beer-Lambert, I_2+=0)
- T5: Singularity Handling (mu -> mu0, expm1 stability without NaN or cancellation)
- Input validation & normalization consistency
"""

from __future__ import annotations

import json
import math
from pathlib import Path

import numpy as np
import pytest

from venus_rt.rt.korkin_single_layer.benchmark_adapter import (
    official_two_decimal_format,
    parse_reference_table,
    relative_error_percent,
    reproduces_reported_two_decimal_statistic,
)
from venus_rt.rt.korkin_single_layer.phase_moment_scaling import TOA_INCIDENT_FLUX_I0
from venus_rt.rt.korkin_single_layer.quadrature import double_gauss_hemisphere_quadrature
from venus_rt.rt.korkin_single_layer.solver import (
    SingleLayerGSITConfig,
    SingleLayerGSITResult,
    solve_single_layer_gsit,
)

REPO_ROOT = Path(__file__).resolve().parents[2]
BENCHMARK_CONFIG_PATH = REPO_ROOT / "experiments" / "configs" / "t030_korkin_single_layer_benchmark.yaml"
REFERENCE_TABLE_PATH = REPO_ROOT / "data" / "benchmark" / "korkin_gsit" / "test_gsit_Rayleigh_Aerosol_srf.txt"

_BENCHMARK_CONFIG = json.loads(BENCHMARK_CONFIG_PATH.read_text())
COMMON = _BENCHMARK_CONFIG["common_parameters"]
CASE_A = _BENCHMARK_CONFIG["case_A_rayleigh"]
CASE_B = _BENCHMARK_CONFIG["case_B_aerosol_lambertian_surface"]


# ---------------------------------------------------------------------------
# T1: Rayleigh Benchmark
# ---------------------------------------------------------------------------


def test_t1_rayleigh_benchmark():
    """T1: Verify solve_single_layer_gsit reproduces frozen Rayleigh benchmark table.

    Author reported tolerance: 0.02% for both TOA and BOA (max and mean).
    """
    rows = parse_reference_table(REFERENCE_TABLE_PATH)
    mu_toa = [-0.2, -0.3, -0.4, -0.5, -0.6, -0.7, -0.8, -0.9]
    mu_boa = [0.2, 0.3, 0.4, 0.5, 0.6, 0.7, 0.8, 0.9]
    azimuth_deg = [0.0, 45.0, 90.0, 135.0, 180.0]

    result = solve_single_layer_gsit(
        tau0=COMMON["total_optical_depth_tau0"],
        omega0=COMMON["single_scattering_albedo"],
        phase_moments=CASE_A["phase_function_moments_xk"],
        sza_deg=COMMON["solar_zenith_angle_deg"],
        mu_toa=mu_toa,
        mu_boa=mu_boa,
        azimuth_deg=azimuth_deg,
        surface_albedo=CASE_A["surface_albedo"],
        ng1=COMMON["gauss_nodes_per_hemisphere"],
        nlr=COMMON["n_element_layers"],
        nit=COMMON["gauss_seidel_iterations"],
        nm=CASE_A["n_fourier_moments"],
        normalize_unit_flux=True,
    )

    toa_errs = []
    boa_errs = []

    for row in rows:
        i_phi = azimuth_deg.index(row.aza_deg)
        if row.hemisphere == "TOA":
            i_mu = mu_toa.index(row.mu)
            sim = result.toa_intensity[i_mu, i_phi]
            err = relative_error_percent(sim, row.rayleigh_ref)
            toa_errs.append(err)
        else:
            i_mu = mu_boa.index(row.mu)
            sim = result.boa_intensity[i_mu, i_phi]
            err = relative_error_percent(sim, row.rayleigh_ref)
            boa_errs.append(err)

    max_toa = max(toa_errs)
    mean_toa = float(np.mean(toa_errs))
    max_boa = max(boa_errs)
    mean_boa = float(np.mean(boa_errs))

    # Verification against author reported 0.02% statistic
    assert reproduces_reported_two_decimal_statistic(max_toa, "0.02")
    assert reproduces_reported_two_decimal_statistic(mean_toa, "0.02")
    assert reproduces_reported_two_decimal_statistic(max_boa, "0.02")
    assert reproduces_reported_two_decimal_statistic(mean_boa, "0.02")

    # Numeric threshold checks
    assert max_toa < 0.025
    assert max_boa < 0.025


# ---------------------------------------------------------------------------
# T2: Aerosol + Surface Benchmark
# ---------------------------------------------------------------------------


def test_t2_aerosol_surface_benchmark():
    """T2: Verify solve_single_layer_gsit reproduces frozen Aerosol benchmark table.

    Author reported tolerance: TOA max <= 0.10%, BOA max <= 0.12%.
    """
    rows = parse_reference_table(REFERENCE_TABLE_PATH)
    mu_toa = [-0.2, -0.3, -0.4, -0.5, -0.6, -0.7, -0.8, -0.9]
    mu_boa = [0.2, 0.3, 0.4, 0.5, 0.6, 0.7, 0.8, 0.9]
    azimuth_deg = [0.0, 45.0, 90.0, 135.0, 180.0]

    result = solve_single_layer_gsit(
        tau0=COMMON["total_optical_depth_tau0"],
        omega0=COMMON["single_scattering_albedo"],
        phase_moments=CASE_B["phase_function_moments_xk"],
        sza_deg=COMMON["solar_zenith_angle_deg"],
        mu_toa=mu_toa,
        mu_boa=mu_boa,
        azimuth_deg=azimuth_deg,
        surface_albedo=CASE_B["surface_albedo"],
        ng1=COMMON["gauss_nodes_per_hemisphere"],
        nlr=COMMON["n_element_layers"],
        nit=COMMON["gauss_seidel_iterations"],
        nm=CASE_B["n_fourier_moments"],
        normalize_unit_flux=True,
    )

    toa_errs = []
    boa_errs = []

    for row in rows:
        i_phi = azimuth_deg.index(row.aza_deg)
        if row.hemisphere == "TOA":
            i_mu = mu_toa.index(row.mu)
            sim = result.toa_intensity[i_mu, i_phi]
            err = relative_error_percent(sim, row.aerosol_ref)
            toa_errs.append(err)
        else:
            i_mu = mu_boa.index(row.mu)
            sim = result.boa_intensity[i_mu, i_phi]
            err = relative_error_percent(sim, row.aerosol_ref)
            boa_errs.append(err)

    max_toa = max(toa_errs)
    mean_toa = float(np.mean(toa_errs))
    max_boa = max(boa_errs)
    mean_boa = float(np.mean(boa_errs))

    # Check author tolerances
    assert max_toa <= 0.10, f"TOA max error exceeded 0.10%: {max_toa}"
    assert max_boa <= 0.12, f"BOA max error exceeded 0.12%: {max_boa}"

    # Match published Table 3 statistics (0.09% TOA max, 0.12% BOA max)
    assert reproduces_reported_two_decimal_statistic(max_toa, "0.09")
    assert reproduces_reported_two_decimal_statistic(mean_toa, "0.06")
    assert reproduces_reported_two_decimal_statistic(max_boa, "0.12")
    assert reproduces_reported_two_decimal_statistic(mean_boa, "0.06")


# ---------------------------------------------------------------------------
# T3: Energy Conservation in Conservative Limit
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("tau0", [0.5, 1.0, 2.0])
@pytest.mark.parametrize("sza_deg", [30.0, 45.0, 60.0])
def test_t3_energy_conservation_conservative_limit(tau0, sza_deg):
    """T3: In the conservative limit (omega0=1.0, rho=0.0), verify flux conservation:
    emergent net flux at TOA plus BOA (diffuse + direct) must equal incident flux
    within numerical quadrature precision (< 0.5%).
    """
    ng1 = 8
    q = double_gauss_hemisphere_quadrature(ng1)
    mu_toa = -q.mu_hemisphere
    mu_boa = q.mu_hemisphere
    # Sample azimuths to perform numerical azimuthal integration
    azimuth_deg = np.linspace(0.0, 360.0, 24, endpoint=False)

    result = solve_single_layer_gsit(
        tau0=tau0,
        omega0=1.0,
        phase_moments=[1.0, 0.0, 0.5],  # Rayleigh
        sza_deg=sza_deg,
        mu_toa=mu_toa,
        mu_boa=mu_boa,
        azimuth_deg=azimuth_deg,
        surface_albedo=0.0,
        ng1=ng1,
        nlr=100,
        nit=15,
        nm=3,
        normalize_unit_flux=True,
    )

    mu0 = result.mu0
    f_incident = result.incident_flux  # mu0 * 1.0

    # Hemispheric diffuse flux integration: 2*pi * sum(w_j * mu_j * mean_phi(I))
    mean_toa_phi = np.mean(result.toa_intensity, axis=1)  # shape: (ng1,)
    f_toa_diffuse = 2.0 * np.pi * np.sum(q.w_hemisphere * q.mu_hemisphere * mean_toa_phi)

    mean_boa_phi = np.mean(result.boa_intensity, axis=1)  # shape: (ng1,)
    f_boa_diffuse = 2.0 * np.pi * np.sum(q.w_hemisphere * q.mu_hemisphere * mean_boa_phi)

    f_direct_boa = result.direct_boa_flux

    f_total_emergent = f_toa_diffuse + f_boa_diffuse + f_direct_boa
    rel_error = abs(f_total_emergent - f_incident) / f_incident

    assert rel_error * 100.0 < 0.5, (
        f"Flux conservation violated at tau0={tau0}, SZA={sza_deg}: "
        f"F_inc={f_incident}, F_emergent={f_total_emergent}, rel_err={rel_error * 100.0:.4f}%"
    )


# ---------------------------------------------------------------------------
# T4: Pure Absorption Limit (omega0 = 0)
# ---------------------------------------------------------------------------


def test_t4_pure_absorption_limit():
    """T4: Verify omega0 = 0 collapses to exact Beer-Lambert extinction with zero multiple scattering."""
    tau0 = 1.5
    sza_deg = 45.0
    mu_toa = [-0.2, -0.5, -0.8]
    mu_boa = [0.2, 0.5, 0.8]
    azimuth_deg = [0.0, 90.0, 180.0]

    result = solve_single_layer_gsit(
        tau0=tau0,
        omega0=0.0,
        phase_moments=[1.0, 0.0, 0.5],
        sza_deg=sza_deg,
        mu_toa=mu_toa,
        mu_boa=mu_boa,
        azimuth_deg=azimuth_deg,
        surface_albedo=0.0,
        ng1=4,
        nlr=20,
        nit=5,
        normalize_unit_flux=True,
    )

    # 1. Multiple scattering residual must be identically zero
    assert np.allclose(result.i_2plus_toa, 0.0, atol=1e-15)
    assert np.allclose(result.i_2plus_boa, 0.0, atol=1e-15)

    # 2. Single scattering must be identically zero
    assert np.allclose(result.i_single_toa, 0.0, atol=1e-15)
    assert np.allclose(result.i_single_boa, 0.0, atol=1e-15)

    # 3. Total emergent diffuse radiances must be identically zero
    assert np.allclose(result.toa_intensity, 0.0, atol=1e-15)
    assert np.allclose(result.boa_intensity, 0.0, atol=1e-15)

    # 4. Direct beam transmission matches exact Beer-Lambert law
    mu0 = math.cos(math.radians(sza_deg))
    expected_t = math.exp(-tau0 / mu0)
    assert result.direct_transmission == pytest.approx(expected_t, rel=1e-12)
    assert result.direct_boa_flux == pytest.approx(mu0 * expected_t, rel=1e-12)


# ---------------------------------------------------------------------------
# T5: Singularity Handling (mu -> mu0)
# ---------------------------------------------------------------------------


def test_t5_singularity_handling_mu_approaching_mu0():
    """T5: Test viewing directions where mu -> mu0 (e.g. |mu| = mu0) to verify
    the expm1 formulation produces finite, cancellation-free radiances without
    division-by-zero, NaN, or loss of precision.
    """
    sza_deg = 45.0
    mu0 = math.cos(math.radians(sza_deg))
    eps = 1e-14

    mu_boa_test = [mu0 - eps, mu0, mu0 + eps, 0.3, 0.8]
    mu_toa_test = [-mu0 - eps, -mu0, -mu0 + eps, -0.3, -0.8]

    result = solve_single_layer_gsit(
        tau0=1.0,
        omega0=0.99,
        phase_moments=[1.0, 0.0, 0.5],
        sza_deg=sza_deg,
        mu_toa=mu_toa_test,
        mu_boa=mu_boa_test,
        azimuth_deg=[0.0, 45.0, 90.0],
        surface_albedo=0.0,
        ng1=8,
        nlr=50,
        nit=10,
        normalize_unit_flux=True,
    )

    # Assert strictly finite everywhere (no NaN or inf)
    assert np.all(np.isfinite(result.toa_intensity))
    assert np.all(np.isfinite(result.boa_intensity))
    assert np.all(np.isfinite(result.i_single_toa))
    assert np.all(np.isfinite(result.i_single_boa))
    assert np.all(np.isfinite(result.i_2plus_toa))
    assert np.all(np.isfinite(result.i_2plus_boa))

    # Assert smooth continuity across mu0 without numerical jump
    # Index 1 is exact mu0, index 0 is mu0 - eps, index 2 is mu0 + eps
    boa_left = result.boa_intensity[0, 0]
    boa_exact = result.boa_intensity[1, 0]
    boa_right = result.boa_intensity[2, 0]

    assert abs(boa_left - boa_exact) < 1e-10
    assert abs(boa_right - boa_exact) < 1e-10

    # Check exact single scattering stability
    ss_left = result.i_single_boa[0, 0]
    ss_exact = result.i_single_boa[1, 0]
    ss_right = result.i_single_boa[2, 0]

    assert abs(ss_left - ss_exact) < 1e-10
    assert abs(ss_right - ss_exact) < 1e-10


# ---------------------------------------------------------------------------
# Normalization & Input Validation Tests
# ---------------------------------------------------------------------------


def test_normalization_consistency_factor_2pi():
    """Verify that normalize_unit_flux=True scales exactly by 1/(2*pi) relative to False."""
    params = dict(
        tau0=0.8,
        omega0=0.95,
        phase_moments=[1.0, 0.0, 0.5],
        sza_deg=45.0,
        mu_toa=[-0.3, -0.6],
        mu_boa=[0.3, 0.6],
        azimuth_deg=[0.0, 90.0],
        surface_albedo=0.1,
        ng1=4,
        nlr=20,
        nit=5,
    )

    res_unit = solve_single_layer_gsit(**params, normalize_unit_flux=True)
    res_internal = solve_single_layer_gsit(**params, normalize_unit_flux=False)

    scale = 2.0 * math.pi
    assert np.allclose(res_internal.toa_intensity, res_unit.toa_intensity * scale, rtol=1e-12)
    assert np.allclose(res_internal.boa_intensity, res_unit.boa_intensity * scale, rtol=1e-12)
    assert np.allclose(res_internal.i_single_toa, res_unit.i_single_toa * scale, rtol=1e-12)
    assert np.allclose(res_internal.i_2plus_toa, res_unit.i_2plus_toa * scale, rtol=1e-12)
    assert np.allclose(res_internal.i_single_boa, res_unit.i_single_boa * scale, rtol=1e-12)
    assert np.allclose(res_internal.i_2plus_boa, res_unit.i_2plus_boa * scale, rtol=1e-12)


def test_config_validation_rejects_invalid_inputs():
    """Verify solver properly validates domain and type constraints."""
    # tau0 <= 0
    with pytest.raises(ValueError, match="tau0"):
        solve_single_layer_gsit(tau0=0.0, omega0=0.9, phase_moments=[1.0], sza_deg=45.0)

    # omega0 < 0 or > 1
    with pytest.raises(ValueError, match="omega0"):
        solve_single_layer_gsit(tau0=1.0, omega0=1.05, phase_moments=[1.0], sza_deg=45.0)

    # sza_deg >= 90
    with pytest.raises(ValueError, match="sza_deg"):
        solve_single_layer_gsit(tau0=1.0, omega0=0.9, phase_moments=[1.0], sza_deg=90.0)

    # surface_albedo < 0 or > 1
    with pytest.raises(ValueError, match="surface_albedo"):
        solve_single_layer_gsit(tau0=1.0, omega0=0.9, phase_moments=[1.0], sza_deg=45.0, surface_albedo=-0.1)

    # mu_toa positive
    with pytest.raises(ValueError, match="mu_toa"):
        solve_single_layer_gsit(tau0=1.0, omega0=0.9, phase_moments=[1.0], sza_deg=45.0, mu_toa=[0.5])

    # mu_boa negative
    with pytest.raises(ValueError, match="mu_boa"):
        solve_single_layer_gsit(tau0=1.0, omega0=0.9, phase_moments=[1.0], sza_deg=45.0, mu_boa=[-0.5])

    # phase_moments[0] != 1
    with pytest.raises(ValueError, match="phase_moments"):
        solve_single_layer_gsit(tau0=1.0, omega0=0.9, phase_moments=[0.5, 0.2], sza_deg=45.0)
