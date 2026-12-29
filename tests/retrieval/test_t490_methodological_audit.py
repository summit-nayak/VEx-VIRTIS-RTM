"""Acceptance tests for Task T490 (Methodological Audit & Provenance Verification)."""

from __future__ import annotations

import json
from pathlib import Path
import numpy as np
import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]
RUNS_DIR = REPO_ROOT / "results" / "runs"
SUMMARY_FILE = RUNS_DIR / "t490_methodological_audit_summary.json"


@pytest.mark.skipif(not SUMMARY_FILE.exists(), reason="T490 summary JSON not generated yet")
def test_null_fpr_and_monte_carlo_errors() -> None:
    """Verify that null false-positive rate and Monte Carlo standard errors are properly computed."""
    with open(SUMMARY_FILE, "r", encoding="utf-8") as f:
        summary = json.load(f)

    fpr_info = summary["null_false_positive_rate"]
    assert fpr_info["num_realizations"] == 100
    assert 0.03 <= fpr_info["fpr_one_sided"] <= 0.08, f"FPR {fpr_info['fpr_one_sided']} outside expected range"
    assert fpr_info["rejections_one_sided"] == 6

    mc_se = summary["monte_carlo_standard_errors"]
    # Power 60% -> SE = sqrt(0.60 * 0.40 / 100) = 0.04899
    pow_info = mc_se["detection_power"]
    assert pow_info["value"] == 0.60
    assert abs(pow_info["se"] - 0.04899) < 1.0e-4

    # Coverage 13% -> SE = sqrt(0.13 * 0.87 / 100) = 0.03363
    cov_info = mc_se["interval_coverage"]
    assert cov_info["value"] == 0.13
    assert abs(cov_info["se"] - 0.03363) < 1.0e-4

    # FPR 6% -> SE = sqrt(0.06 * 0.94 / 100) = 0.02375
    fpr_se_info = mc_se["false_positive_rate"]
    assert fpr_se_info["value"] == 0.06
    assert abs(fpr_se_info["se"] - 0.02375) < 1.0e-4


@pytest.mark.skipif(not SUMMARY_FILE.exists(), reason="T490 summary JSON not generated yet")
def test_thermal_perturbation_extraction() -> None:
    """Verify physical implementation details of the elevation-dependent thermal perturbation."""
    with open(SUMMARY_FILE, "r", encoding="utf-8") as f:
        summary = json.load(f)

    therm = summary["thermal_perturbation"]
    assert "t_surf_nature" in therm["code_block"]
    assert "surface_temperature_k=t_surf_nature" in therm["code_block"]
    assert therm["cutoff_12km"] is False
    assert therm["taper_applied"] is False
    assert "local surface elevation" in therm["evaluated_against"]


@pytest.mark.skipif(not SUMMARY_FILE.exists(), reason="T490 summary JSON not generated yet")
def test_gis_provenance() -> None:
    """Verify GIS provenance citation, DOI, and digital polygon encoding."""
    with open(SUMMARY_FILE, "r", encoding="utf-8") as f:
        summary = json.load(f)

    gis = summary["gis_provenance"]
    assert gis["doi"] == "10.1016/j.pss.2011.07.008"
    assert "Ivanov, M. A., & Head, J. W. (2011)" in gis["primary_publication"]
    assert "https://doi.org/10.1016/j.pss.2011.07.008" in gis["persistent_url"]
    assert "Highland Tesserae" in gis["unit_boundaries"]
    assert "Regional Volcanic Plains" in gis["unit_boundaries"]
