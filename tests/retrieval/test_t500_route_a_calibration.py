"""Acceptance tests for Task T500 (Route A: Simulation-Calibrated Retrieval & Independent Validation)."""

from __future__ import annotations

import json
from pathlib import Path
import numpy as np
import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]
RUNS_DIR = REPO_ROOT / "results" / "runs"
NPZ_FILE = RUNS_DIR / "t500_route_a_data.npz"
SUMMARY_FILE = RUNS_DIR / "t500_route_a_summary.json"
FIG14_FILE = RUNS_DIR / "fig14_simulation_calibrated_retrieval.png"


@pytest.mark.skipif(not SUMMARY_FILE.exists(), reason="T500 summary JSON not generated yet")
def test_t500_artifacts_exist() -> None:
    """Verify that all required T500 output files exist and are populated."""
    assert SUMMARY_FILE.exists()
    assert NPZ_FILE.exists()
    assert FIG14_FILE.exists()
    assert FIG14_FILE.stat().st_size > 100_000


@pytest.mark.skipif(not SUMMARY_FILE.exists(), reason="T500 summary JSON not generated yet")
def test_t500_calibration_parameters() -> None:
    """Verify calibration linear response parameters on the Calibration Ensemble."""
    with open(SUMMARY_FILE, "r", encoding="utf-8") as f:
        summary = json.load(f)

    cal = summary["calibration"]
    assert cal["num_datasets"] == 800
    assert abs(cal["a_hat"]) < 0.010, f"Offset a_hat {cal['a_hat']} is too large"
    assert 0.50 <= cal["b_hat"] <= 0.75, f"Slope b_hat {cal['b_hat']} outside expected range"
    assert 25.0 <= cal["amplitude_attenuation_percentage"] <= 50.0
    assert cal["se_a_hat"] > 0.0
    assert cal["se_b_hat"] > 0.0


@pytest.mark.skipif(not SUMMARY_FILE.exists(), reason="T500 summary JSON not generated yet")
def test_t500_validation_performance() -> None:
    """Verify performance metrics on the independent Validation Ensemble."""
    with open(SUMMARY_FILE, "r", encoding="utf-8") as f:
        summary = json.load(f)

    val = summary["validation"]
    overall = val["overall"]
    assert overall["num_datasets"] == 800
    assert abs(overall["median_bias"]) < 0.015, f"Bias {overall['median_bias']} is too large"
    assert 92.0 <= overall["coverage_percentage"] <= 98.0, (
        f"Coverage {overall['coverage_percentage']}% deviates significantly from nominal 95.0%"
    )
    assert 0.08 <= overall["median_interval_width"] <= 0.20

    # Verify all 8 grid points maintain nominal coverage (>= 90%)
    for pt in val["by_grid_point"]:
        assert pt["coverage_percentage"] >= 90.0, (
            f"Coverage at Delta={pt['delta_true']}, eps0={pt['base_eps']} dropped below 90%: {pt['coverage_percentage']}%"
        )
        assert abs(pt["median_bias"]) < 0.020


@pytest.mark.skipif(not SUMMARY_FILE.exists(), reason="T500 summary JSON not generated yet")
def test_t500_observational_themis_regio() -> None:
    """Verify observational calibrated contrast and Delta-method confidence intervals."""
    with open(SUMMARY_FILE, "r", encoding="utf-8") as f:
        summary = json.load(f)

    obs = summary["observational_themis_regio"]
    assert obs["n_footprints"] == 89
    assert obs["corrected_contrast_delta"] > 0.0
    assert obs["delta_method_standard_error"] > 0.0
    ci = obs["delta_method_ci_95"]
    assert len(ci) == 2
    assert ci[0] < obs["corrected_contrast_delta"] < ci[1]
