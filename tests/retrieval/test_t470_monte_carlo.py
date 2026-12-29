"""Acceptance tests for Task T470 (True Monte Carlo Ensemble & Elevation-Adjusted Regression)."""

from __future__ import annotations

import json
from pathlib import Path
import numpy as np
import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]
RUNS_DIR = REPO_ROOT / "results" / "runs"
NPZ_FILE = RUNS_DIR / "t470_monte_carlo_data.npz"
JSON_FILE = RUNS_DIR / "t470_monte_carlo_summary.json"
FIG13_FILE = RUNS_DIR / "fig13_monte_carlo_ensemble.png"


@pytest.mark.skipif(not NPZ_FILE.exists(), reason="T470 dataset not generated yet")
def test_t470_dataset_integrity() -> None:
    """Verify that the T470 Monte Carlo dataset contains 89 support soundings and 100 realizations."""
    data = np.load(NPZ_FILE)
    assert len(data["support_indices"]) == 89
    assert len(data["support_units"]) == 89
    assert len(data["support_alts_km"]) == 89

    assert len(data["null_beta_geos"]) == 100
    assert len(data["inj_beta_geos"]) == 100
    assert np.all(np.isfinite(data["null_beta_geos"]))
    assert np.all(np.isfinite(data["inj_beta_geos"]))


@pytest.mark.skipif(not JSON_FILE.exists(), reason="T470 summary JSON not generated yet")
def test_t470_statistical_metrics() -> None:
    """Verify elevation-adjusted regression, Monte Carlo null p-value, and attenuation fraction."""
    with open(JSON_FILE, "r", encoding="utf-8") as f:
        summary = json.load(f)

    assert summary["n_footprints_common_support"] == 89
    assert summary["n_plains"] == 67
    assert summary["n_tesserae"] == 22
    assert summary["support_elevation_range_km"] == [0.52, 1.84]
    assert summary["num_monte_carlo_realizations"] == 100

    # 1. Real Data Elevation-Adjusted Contrast
    obs_reg = summary["observed_regression"]
    assert obs_reg["beta_geo"] > 0.030, f"Observed beta_geo {obs_reg['beta_geo']} is too low"
    assert obs_reg["beta_geo"] < 0.050, f"Observed beta_geo {obs_reg['beta_geo']} is too high"
    assert obs_reg["beta_z"] < 0.0, "Topographic slope should be negative"

    # 2. Structured Null Distribution
    null_ens = summary["structured_null_ensemble"]
    assert abs(null_ens["median"]) < 0.015, f"Null median {null_ens['median']} is too large"
    assert null_ens["ci_95_low"] < 0.005
    assert null_ens["ci_95_high"] > -0.005

    # 3. Nonzero Recovery and Attenuation
    inj_ens = summary["nonzero_recovery_ensemble"]
    assert inj_ens["median"] > 0.010, f"Recovered median {inj_ens['median']} is too low"
    assert 0.20 < inj_ens["attenuation_fraction"] < 0.85, (
        f"Attenuation fraction {inj_ens['attenuation_fraction']} outside expected bounds"
    )

    # 4. Significance (Monte Carlo p-value)
    sig = summary["significance"]
    assert sig["monte_carlo_p_value"] < 0.05, (
        f"Monte Carlo p-value {sig['monte_carlo_p_value']} is not statistically significant"
    )


@pytest.mark.skipif(not FIG13_FILE.exists(), reason="Figure 13 not generated yet")
def test_t470_figure_13_exists() -> None:
    """Verify Figure 13 was generated and has non-trivial file size."""
    assert FIG13_FILE.exists()
    assert FIG13_FILE.stat().st_size > 50_000
