"""Tests for Task T430: Geological Unit Stratification & Spatial Statistics."""

from __future__ import annotations

import json
from pathlib import Path
import sys
import numpy as np
import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from experiments.scripts.run_t430_geology_stats import (
    categorize_geological_units,
    compute_dutilleul_neff,
    compute_pairwise_distances,
    compute_spatial_block_bootstrap,
    VENUS_RADIUS_KM,
)

RUNS_DIR = REPO_ROOT / "results" / "runs"
JSON_FILE = RUNS_DIR / "t430_geological_statistics.json"
FIG9_FILE = RUNS_DIR / "fig9_geological_units.png"


def test_categorize_geological_units_boundaries() -> None:
    """Verify correct classification into standard Venusian geological units."""
    test_alts = np.array([-1.5, -0.01, 0.0, 0.5, 0.999, 1.0, 2.5, 4.0])
    units = categorize_geological_units(test_alts)

    expected = [
        "Lowland Volcanic Plains",
        "Lowland Volcanic Plains",
        "Themis Corona Summit/Rift",
        "Themis Corona Summit/Rift",
        "Themis Corona Summit/Rift",
        "Highland Tesserae",
        "Highland Tesserae",
        "Highland Tesserae",
    ]
    assert list(units) == expected


def test_compute_pairwise_distances_properties() -> None:
    """Verify distance metric properties on the Venusian sphere."""
    lats = np.array([0.0, 0.0, 90.0, -90.0])
    lons = np.array([0.0, 90.0, 0.0, 0.0])

    dist = compute_pairwise_distances(lats, lons)
    assert dist.shape == (4, 4)
    assert np.allclose(np.diag(dist), 0.0)
    assert np.allclose(dist, dist.T)
    assert np.all(dist >= 0.0)

    # Equator quarter circumference: pi/2 * R_V
    expected_quarter = 0.5 * np.pi * VENUS_RADIUS_KM
    assert dist[0, 1] == pytest.approx(expected_quarter, rel=1e-3)

    # Pole to pole: pi * R_V
    expected_pole_to_pole = np.pi * VENUS_RADIUS_KM
    assert dist[2, 3] == pytest.approx(expected_pole_to_pole, rel=1e-3)


def test_compute_dutilleul_neff_synthetic() -> None:
    """Verify Dutilleul effective sample size computation on synthetic autocorrelated fields."""
    np.random.seed(42)
    n = 100
    # Line of points separated by 10 km
    lats = np.linspace(-60.0, -50.0, n)
    lons = np.zeros(n)
    dist = compute_pairwise_distances(lats, lons)

    # Spatially correlated signal
    x = np.linspace(-1.0, 2.0, n)
    smooth_noise = np.convolve(np.random.normal(0, 1, n + 10), np.ones(11) / 11, mode="valid")[:n]
    y = -0.5 * x + smooth_noise

    r_nom, neff, p_corr = compute_dutilleul_neff(x, y, dist, blur_scale_km=100.0)

    assert r_nom < -0.3
    # N_eff should be significantly smaller than nominal N due to strong autocorrelation
    assert neff < n
    assert neff > 3.0
    assert 0.0 <= p_corr <= 1.0


@pytest.mark.skipif(not JSON_FILE.exists(), reason="T430 statistics JSON not generated yet")
def test_t430_statistics_json_metrics() -> None:
    """Verify the generated T430 statistics JSON contains valid, expected values."""
    with open(JSON_FILE, "r") as f:
        data = json.load(f)

    assert data["n_total_soundings"] == 315
    assert data["blur_scale_km"] == 100.0

    units = data["geological_units"]
    assert "Lowland Volcanic Plains" in units
    assert "Themis Corona Summit/Rift" in units
    assert "Highland Tesserae" in units

    # Check counts match total
    total_cnt = sum(u["count"] for u in units.values())
    assert total_cnt == 315

    # Check monotonic emissivity decrease
    low_102 = units["Lowland Volcanic Plains"]["emissivity_102_mean"]
    cor_102 = units["Themis Corona Summit/Rift"]["emissivity_102_mean"]
    tess_102 = units["Highland Tesserae"]["emissivity_102_mean"]
    assert low_102 > cor_102 > tess_102

    low_118 = units["Lowland Volcanic Plains"]["emissivity_118_mean"]
    cor_118 = units["Themis Corona Summit/Rift"]["emissivity_118_mean"]
    tess_118 = units["Highland Tesserae"]["emissivity_118_mean"]
    assert low_118 > cor_118 > tess_118

    # Check spatial autocorrelation metrics
    spat = data["spatial_statistics"]["window_1.02um"]
    assert 200.0 <= spat["effective_n"] <= 315.0
    assert spat["dutilleul_corrected_p"] < 1e-6
    assert spat["block_bootstrap"]["p_boot_one_sided"] < 0.01


@pytest.mark.skipif(not FIG9_FILE.exists(), reason="Figure 9 not generated yet")
def test_figure_9_file_exists() -> None:
    """Verify Figure 9 was generated and has non-trivial file size."""
    assert FIG9_FILE.exists()
    assert FIG9_FILE.stat().st_size > 50_000
