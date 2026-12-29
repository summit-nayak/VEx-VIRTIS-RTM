"""Acceptance tests for Task T520 (Statistical Vulnerability Patching)."""

from __future__ import annotations

import json
from pathlib import Path
import numpy as np
import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]
RUNS_DIR = REPO_ROOT / "results" / "runs"
SUMMARY_FILE = RUNS_DIR / "t520_statistical_patching_summary.json"
NPZ_FILE = RUNS_DIR / "t520_null_10000_data.npz"
FIG15_FILE = RUNS_DIR / "fig15_statistical_vulnerability_patching.png"


@pytest.mark.skipif(not SUMMARY_FILE.exists(), reason="T520 summary JSON not generated yet")
def test_t520_artifacts_exist() -> None:
    """Verify that all required T520 output artifacts exist and are populated."""
    assert SUMMARY_FILE.is_file(), f"Missing: {SUMMARY_FILE}"
    assert NPZ_FILE.is_file(), f"Missing: {NPZ_FILE}"
    assert FIG15_FILE.is_file(), f"Missing: {FIG15_FILE}"
    assert FIG15_FILE.stat().st_size > 200_000, f"Figure 15 too small: {FIG15_FILE.stat().st_size} bytes"

    data = np.load(NPZ_FILE)
    assert "null_betas" in data
    assert len(data["null_betas"]) == 10000


@pytest.mark.skipif(not SUMMARY_FILE.exists(), reason="T520 summary JSON not generated yet")
def test_t520_high_resolution_null() -> None:
    """Verify R=10,000 null distribution, empirical p-value, and Clopper-Pearson interval."""
    with open(SUMMARY_FILE, "r", encoding="utf-8") as f:
        summary = json.load(f)

    null_info = summary["high_resolution_null"]
    assert null_info["num_realizations"] == 10000
    assert abs(null_info["mean_beta_null"]) < 0.002
    assert 0.010 <= null_info["std_beta_null"] <= 0.015

    # Test against T470 observed contrast (0.0396)
    t470_res = null_info["against_t470_observed_0396"]
    assert t470_res["exceedance_count"] == 5
    assert abs(t470_res["empirical_p_value"] - 0.0005) < 1e-6
    ci = t470_res["exact_95_binomial_ci"]
    assert len(ci) == 2
    assert ci[0] < t470_res["empirical_p_value"] < ci[1]
    assert 0.0001 <= ci[0] <= 0.0003
    assert 0.0009 <= ci[1] <= 0.0014

    # Test against sequential B_obs (0.0288)
    seq_res = null_info["against_sequential_b_obs"]
    assert seq_res["exceedance_count"] == 100
    assert abs(seq_res["empirical_p_value"] - 0.0100) < 1e-6


@pytest.mark.skipif(not SUMMARY_FILE.exists(), reason="T520 summary JSON not generated yet")
def test_t520_spatial_ess() -> None:
    """Verify spatial autocorrelation (Moran's I), N_eff, and standard error adjustments."""
    with open(SUMMARY_FILE, "r", encoding="utf-8") as f:
        summary = json.load(f)

    spatial = summary["spatial_effective_sample_size"]
    assert spatial["n_footprints"] == 89
    assert spatial["min_pairwise_distance_km"] >= 100.0  # 106.08 km
    assert 0.15 <= spatial["moran_I"] <= 0.25  # 0.2121
    assert spatial["p_moran"] < 0.05

    assert 70.0 <= spatial["n_eff_clifford"] <= 80.0  # 73.68
    assert 80.0 <= spatial["n_eff_dutilleul"] <= 89.0  # 85.96

    assert 0.038 <= spatial["nominal_se_B"] <= 0.042
    assert 0.040 <= spatial["se_B_adj_dutilleul"] <= 0.043
    assert 0.042 <= spatial["se_B_adj_clifford"] <= 0.046
    assert 0.040 <= spatial["se_B_conley"] <= 0.044


@pytest.mark.skipif(not SUMMARY_FILE.exists(), reason="T520 summary JSON not generated yet")
def test_t520_nonlinear_calibration_check() -> None:
    """Verify quadratic calibration check: c is statistically indistinguishable from zero."""
    with open(SUMMARY_FILE, "r", encoding="utf-8") as f:
        summary = json.load(f)

    nonlin = summary["nonlinear_calibration"]
    quad = nonlin["quadratic_model"]
    ht = nonlin["hypothesis_test"]

    assert abs(quad["c"]) < 0.50
    assert quad["se_c"] > 0.0
    assert ht["p_value_c"] > 0.50, f"Quadratic curvature unexpectedly significant: p = {ht['p_value_c']}"
    assert ht["p_value_f"] > 0.50, f"Nested F-test unexpectedly significant: p = {ht['p_value_f']}"
    assert ht["is_nonlinear_significant_at_05"] is False


@pytest.mark.skipif(not SUMMARY_FILE.exists(), reason="T520 summary JSON not generated yet")
def test_t520_empirical_posterior_intervals() -> None:
    """Verify that full Monte Carlo posterior intervals agree with Delta method and cover zero."""
    with open(SUMMARY_FILE, "r", encoding="utf-8") as f:
        summary = json.load(f)

    emp = summary["empirical_posterior_intervals"]
    assert abs(emp["point_estimate"] - 0.0454) < 1e-4

    dt_ci = emp["delta_method"]["ci_95"]
    gauss_ci = emp["empirical_gaussian"]["ci_95"]
    t_ci = emp["empirical_student_t"]["ci_95"]
    spatial_ci = emp["empirical_spatial_adjusted"]["ci_95"]

    # All CIs must cover zero (retaining null hypothesis)
    for ci_name, ci_bounds in [("Delta", dt_ci), ("Gaussian", gauss_ci), ("Student-t", t_ci), ("Spatial", spatial_ci)]:
        assert ci_bounds[0] < 0.0 < ci_bounds[1], f"{ci_name} CI does not cover zero: {ci_bounds}"

    # Delta method vs Gaussian empirical CI should agree within 0.001
    assert abs(dt_ci[0] - gauss_ci[0]) < 0.001
    assert abs(dt_ci[1] - gauss_ci[1]) < 0.001

    # Student-t and spatial CIs should be slightly wider
    assert t_ci[0] <= dt_ci[0]
    assert t_ci[1] >= dt_ci[1]
    assert spatial_ci[0] <= dt_ci[0]
    assert spatial_ci[1] >= dt_ci[1]
