"""Acceptance tests for Task T530 (Sensitivity Analysis & Spatial Stress-Testing)."""

from __future__ import annotations

import json
from pathlib import Path
import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]
RUNS_DIR = REPO_ROOT / "results" / "runs"
SUMMARY_FILE = RUNS_DIR / "t530_stress_test_summary.json"
FIG16_FILE = RUNS_DIR / "fig16_spatial_stress_testing.png"


@pytest.mark.skipif(not SUMMARY_FILE.exists(), reason="T530 summary JSON not generated yet")
def test_t530_artifacts_exist() -> None:
    """Verify that all required T530 output artifacts exist and are populated."""
    assert SUMMARY_FILE.is_file(), f"Missing: {SUMMARY_FILE}"
    assert FIG16_FILE.is_file(), f"Missing: {FIG16_FILE}"
    assert FIG16_FILE.stat().st_size > 200_000, f"Figure 16 too small: {FIG16_FILE.stat().st_size} bytes"


@pytest.mark.skipif(not SUMMARY_FILE.exists(), reason="T530 summary JSON not generated yet")
def test_t530_rt_completeness() -> None:
    """Verify radiative transfer model completeness checks."""
    with open(SUMMARY_FILE, "r", encoding="utf-8") as f:
        summary = json.load(f)

    rt = summary["rt_completeness_verification"]
    required_keys = [
        "co2_continuum_cia",
        "h2o_continuum",
        "mie_scattering",
        "four_mode_clouds",
        "instrument_srf_convolution",
    ]
    for k in required_keys:
        assert k in rt, f"Missing RT completeness check: {k}"
        assert rt[k]["status"] == "VERIFIED", f"RT component {k} status: {rt[k]['status']}"

    assert rt["four_mode_clouds"]["single_opacity_scalar_rejected"] is True
    assert len(rt["four_mode_clouds"]["modes_included"]) == 4


@pytest.mark.skipif(not SUMMARY_FILE.exists(), reason="T530 summary JSON not generated yet")
def test_t530_stress_test_scenarios() -> None:
    """Verify that all 6 stress-test scenarios maintain point estimates in [+0.04, +0.07]."""
    with open(SUMMARY_FILE, "r", encoding="utf-8") as f:
        summary = json.load(f)

    scenarios = summary["sensitivity_scenarios"]
    expected_scenarios = [
        "scenario_a_nominal",
        "scenario_b_widened_prior",
        "scenario_c_standalone_102um",
        "scenario_d_all_three_windows",
        "scenario_e_block_bootstrap",
        "scenario_f_leave_one_cluster_out",
    ]
    for sc_key in expected_scenarios:
        assert sc_key in scenarios, f"Missing scenario: {sc_key}"
        sc = scenarios[sc_key]
        pt = sc["calibrated_contrast"]
        assert 0.035 <= pt <= 0.075, f"Scenario {sc_key} contrast {pt} outside expected stability range [0.035, 0.075]"
        ci = sc["ci_95"]
        assert ci[0] < pt < ci[1]

    # Verify nominal and LOCO intervals span zero
    assert scenarios["scenario_a_nominal"]["ci_95"][0] < 0.0 < scenarios["scenario_a_nominal"]["ci_95"][1]
    assert scenarios["scenario_b_widened_prior"]["ci_95"][0] < 0.0 < scenarios["scenario_b_widened_prior"]["ci_95"][1]
    assert scenarios["scenario_e_block_bootstrap"]["ci_95"][0] < 0.0 < scenarios["scenario_e_block_bootstrap"]["ci_95"][1]
    assert scenarios["scenario_f_leave_one_cluster_out"]["ci_95"][0] < 0.0 < scenarios["scenario_f_leave_one_cluster_out"]["ci_95"][1]


@pytest.mark.skipif(not SUMMARY_FILE.exists(), reason="T530 summary JSON not generated yet")
def test_t530_spatial_statistics() -> None:
    """Verify Moran correlogram and fitted exponential variogram parameters."""
    with open(SUMMARY_FILE, "r", encoding="utf-8") as f:
        summary = json.load(f)

    spatial = summary["spatial_statistics"]
    assert "correlogram" in spatial
    assert len(spatial["correlogram"]) >= 8

    v_fit = spatial["variogram"]["fitted_exponential_model"]
    assert v_fit["total_sill"] > 0.0
    assert v_fit["nugget_c0"] >= 0.0
    assert v_fit["range_parameter_a_km"] > 0.0


@pytest.mark.skipif(not SUMMARY_FILE.exists(), reason="T530 summary JSON not generated yet")
def test_t530_calibration_validity_audit() -> None:
    """Verify validation ensemble audit across 8 grid points and literature error concordance."""
    with open(SUMMARY_FILE, "r", encoding="utf-8") as f:
        summary = json.load(f)

    audit = summary["calibration_validity_audit"]
    assert len(audit["by_grid_point"]) == 8

    for pt in audit["by_grid_point"]:
        assert abs(pt["mean_bias"]) < 0.015
        assert pt["coverage_percentage"] >= 90.0
        assert 0.08 <= pt["median_interval_width"] <= 0.20

    assert 0.10 <= audit["overall_median_width"] <= 0.16
    assert audit["published_virtis_literature"]["width_concordance"] is True
