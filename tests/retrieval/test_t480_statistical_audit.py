"""Acceptance tests for Task T480 (Final Statistical Audit & Methodological Definitions)."""

from __future__ import annotations

import json
from pathlib import Path
import numpy as np
import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]
RUNS_DIR = REPO_ROOT / "results" / "runs"
NPZ_FILE = RUNS_DIR / "t470_monte_carlo_data.npz"
SUMMARY_FILE = RUNS_DIR / "t480_statistical_audit_summary.json"


@pytest.mark.skipif(not SUMMARY_FILE.exists(), reason="T480 summary JSON not generated yet")
def test_uncentered_null_exceedance() -> None:
    """Verify that the uncentered null distribution has 0 exceedances against observed contrast."""
    with open(SUMMARY_FILE, "r", encoding="utf-8") as f:
        summary = json.load(f)

    null_aud = summary["uncentered_null_exceedance"]
    assert null_aud["num_realizations"] == 100
    assert null_aud["uncentered_exceedance_count_b"] == 0
    assert null_aud["max_null_contrast"] < 0.0396
    assert abs(null_aud["p_value_monte_carlo"] - 0.0099) < 1.0e-4

    # Also verify raw arrays
    if NPZ_FILE.exists():
        data = np.load(NPZ_FILE)
        null_betas = data["null_beta_geos"]
        b_count = int(np.sum(null_betas >= 0.0396))
        assert b_count == 0


@pytest.mark.skipif(not SUMMARY_FILE.exists(), reason="T480 summary JSON not generated yet")
def test_nonzero_power_and_coverage() -> None:
    """Verify detection power and 95% confidence interval coverage for the nonzero ensemble."""
    with open(SUMMARY_FILE, "r", encoding="utf-8") as f:
        summary = json.load(f)

    nz_aud = summary["nonzero_power_and_coverage"]
    assert nz_aud["true_injected_contrast"] == 0.060
    assert 0.55 <= nz_aud["detection_power_one_sided_alpha_0_05"] <= 0.65
    assert 0.10 <= nz_aud["interval_coverage_fraction_95_ci"] <= 0.20
    assert 0.010 <= nz_aud["mean_se_beta_geo"] <= 0.015


@pytest.mark.skipif(not SUMMARY_FILE.exists(), reason="T480 summary JSON not generated yet")
def test_observational_regression_parameters() -> None:
    """Verify observational regression parameters, standard errors, and binary geological coding."""
    with open(SUMMARY_FILE, "r", encoding="utf-8") as f:
        summary = json.load(f)

    obs = summary["observational_regression"]
    assert obs["n_footprints"] == 89
    assert obs["n_plains"] == 67
    assert obs["n_tesserae"] == 22
    assert obs["degrees_of_freedom"] == 86

    # beta_geo
    b_geo = obs["beta_geo"]
    assert abs(b_geo["coefficient"] - 0.03957) < 1.0e-4
    assert abs(b_geo["standard_error"] - 0.01377) < 1.0e-4
    assert b_geo["p_value"] < 0.01

    # beta_z (elevation)
    b_z = obs["beta_z"]
    assert abs(b_z["coefficient"] - (-0.01584)) < 1.0e-4
    assert abs(b_z["standard_error"] - 0.01939) < 1.0e-4
    assert b_z["p_value"] > 0.05  # Elevation is not statistically significant in common support


@pytest.mark.skipif(not SUMMARY_FILE.exists(), reason="T480 summary JSON not generated yet")
def test_methodological_definitions_and_gis() -> None:
    """Verify physical equations and GIS provenance."""
    with open(SUMMARY_FILE, "r", encoding="utf-8") as f:
        summary = json.load(f)

    m = summary["methodological_definitions"]
    assert "T_{\\mathrm{surf}}(z_{s,i})" in m["thermal_perturbation_equation_latex"]
    assert "T(h, z_{s,i})" in m["thermal_perturbation_equation_latex"]
    assert "\\mathbf{K}_{ij}" in m["cholesky_covariance_kernel_latex"]
    assert m["cholesky_parameters"]["correlation_length_km"] == 300.0

    gis = m["gis_provenance"]
    assert "Ivanov & Head (2011)" in gis["source_map"]
    assert "Removed" in gis["status_usgs_sim_3118"]
