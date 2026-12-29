"""Acceptance test suite for Task T550 / T560: 10-Cube Multi-Orbit Expansion & Variance-Scaling Test."""

import json
from pathlib import Path
import numpy as np
import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]
DATA_VIRTIS = REPO_ROOT / "data" / "virtis"
RUNS_DIR = REPO_ROOT / "results" / "runs"
SUMMARY_JSON = RUNS_DIR / "t560_ten_cube_expansion_summary.json"
FIG18_PNG = RUNS_DIR / "fig18_ten_cube_multi_orbit_scaling.png"
DATA_NPZ = RUNS_DIR / "t560_ten_cube_expansion_data.npz"

ALL_10_CUBES = [
    "VI0106_01",
    "VI0107_01",
    "VI0110_01",
    "VI0111_01",
    "VI0112_01",
    "VI0113_01",
    "VI0114_01",
    "VI0115_01",
    "VI0116_01",
    "VI0117_01",
]


def test_t560_cubes_on_disk():
    """Verify all 10 VIRTIS cubes (.CAL and .GEO) exist on disk."""
    for cid in ALL_10_CUBES:
        cal = DATA_VIRTIS / f"{cid}.CAL"
        geo = DATA_VIRTIS / f"{cid}.GEO"
        assert cal.exists(), f"Missing CAL file: {cal}"
        assert geo.exists(), f"Missing GEO file: {geo}"
        assert cal.stat().st_size > 500000, f"CAL file too small: {cal}"
        assert geo.stat().st_size > 50000, f"GEO file too small: {geo}"


def test_t560_expanded_sample_size_and_geology():
    """Verify common-support expansion to N=104 footprints across 10 orbits."""
    assert SUMMARY_JSON.exists(), f"Missing summary JSON: {SUMMARY_JSON}"
    with open(SUMMARY_JSON, "r") as f:
        data = json.load(f)

    ds = data["dataset"]
    assert ds["total_cubes"] == 10
    assert ds["common_support_footprints"] == 104
    assert ds["common_support_plains"] == 81
    assert ds["common_support_tesserae"] == 23

    # Every orbit must contribute at least 1 footprint
    fp_by_orbit = ds["footprints_by_orbit"]
    assert len(fp_by_orbit) == 10
    for cid in ALL_10_CUBES:
        assert cid in fp_by_orbit
        assert fp_by_orbit[cid] >= 1


def test_t560_pooled_vs_fixed_effects_regression():
    """Verify pooled and fixed-effects regression metrics and variance reduction."""
    with open(SUMMARY_JSON, "r") as f:
        data = json.load(f)

    test_a = data["test_a_pooled_regression"]
    test_b = data["test_b_orbit_fixed_effects"]

    # Fixed effects must reduce residual variance by absorbing orbit baselines
    assert test_b["residual_variance"] < test_a["residual_variance"]
    assert test_b["residual_std_reduction_pct"] > 0.0

    # Calibrated contrast Delta_corr must be positive
    assert test_a["delta_corr"] > 0.0
    assert test_b["delta_corr_fe"] > 0.0

    # Conley HAC standard errors must be positive and realistic
    assert 0.01 < test_a["se_delta_corr_hac"] < 0.15
    assert 0.01 < test_b["se_delta_corr_fe_hac"] < 0.15

    # Inter-orbit baseline offsets alpha_k must be 10 entries with reasonable values
    offsets = test_b["inter_orbit_offsets"]
    assert len(offsets) == 10
    for rec in offsets:
        assert 0.40 < rec["baseline_alpha"] < 1.00


def test_t560_variance_scaling_and_projection():
    """Verify empirical variance-scaling exponent gamma and zero-exclusion projection."""
    with open(SUMMARY_JSON, "r") as f:
        data = json.load(f)

    test_c = data["test_c_variance_scaling"]
    assert len(test_c["empirical_scaling_records"]) >= 5
    assert test_c["empirical_gamma"] > 0.0

    # Zero exclusion target SE <= 0.0232
    target_se = test_c["target_se_zero_exclusion"]
    assert np.isclose(target_se, 0.0454 / 1.96, atol=0.001)

    # Projected orbits to exclude zero should be ~20 to 35 from 3-orbit pooled baseline
    assert 15 <= test_c["projected_orbits_from_baseline_3"] <= 45
    # Under fixed-effects decoupling, SE is already below target SE, so required orbits <= 10
    assert test_c["projected_orbits_required_ideal"] <= 10.0


def test_t560_artifacts_generated():
    """Verify Figure 18 and NPZ dataset artifacts are properly created."""
    assert FIG18_PNG.exists(), f"Missing Figure 18: {FIG18_PNG}"
    assert FIG18_PNG.stat().st_size > 100000, "Figure 18 file too small"

    assert DATA_NPZ.exists(), f"Missing NPZ dataset: {DATA_NPZ}"
    npz = np.load(DATA_NPZ)
    assert len(npz["supp_indices"]) == 104
    assert len(npz["all_orbits"]) == 363
