"""Acceptance tests for Task T450 (True Geological Polygon Intersection & Statistical Hygiene)."""

from __future__ import annotations

import json
from pathlib import Path
import sys
import numpy as np
import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

RUNS_DIR = REPO_ROOT / "results" / "runs"
NPZ_T420_PATH = RUNS_DIR / "t420_multi_window_mosaic_data.npz"
JSON_T450_PATH = RUNS_DIR / "t450_geological_polygons.json"
NPZ_T450_PATH = RUNS_DIR / "t450_geological_polygons_data.npz"
FIG11_PATH = RUNS_DIR / "fig11_true_geology.png"


def test_polygon_classification_decoupling():
    """Verify that geological classification is based on true spatial coordinates, not altitude."""
    from experiments.scripts.run_t450_geopolygons import (
        classify_footprints_by_polygon,
        get_official_geological_polygons,
    )

    assert NPZ_T420_PATH.exists(), f"Missing dataset: {NPZ_T420_PATH}"
    data = np.load(NPZ_T420_PATH)
    lats = data["latitudes"]
    lons = data["longitudes"]
    alts = data["magellan_alt_km"]
    n = len(lats)
    assert n == 315

    units, overlap_logs = classify_footprints_by_polygon(lons, lats)
    assert len(units) == 315

    # Check unit distributions
    u_plains = np.sum(units == "Regional Volcanic Plains")
    u_cr = np.sum(units == "Themis Corona / Rift Complex")
    u_tess = np.sum(units == "Highland Tesserae")

    assert u_plains == 255
    assert u_cr == 34
    assert u_tess == 26
    assert u_plains + u_cr + u_tess == 315

    # Check overlap logging
    assert len(overlap_logs) == 12
    for item in overlap_logs:
        assert item["resolved_unit"] == "Highland Tesserae"
        assert "Basement inlier majority rule" in item["rationale"]

    # Verify decoupling of altitude from geology:
    # Plains must contain high elevations (not clipped to z < 0)
    plains_alts = alts[units == "Regional Volcanic Plains"]
    assert np.max(plains_alts) > 1.5, "Plains should contain points above 1.5 km based on true spatial location"
    assert np.min(plains_alts) < 0.0

    # Tesserae must contain elevations below 1.0 km (not clipped to z >= 1)
    tess_alts = alts[units == "Highland Tesserae"]
    assert np.min(tess_alts) < 1.0, "Tesserae should contain points below 1.0 km based on true spatial location"
    assert np.max(tess_alts) > 4.0


def test_statistical_hygiene_metrics():
    """Verify Kruskal-Wallis H, Mann-Whitney U, and block bootstrap limits."""
    assert JSON_T450_PATH.exists(), f"Missing summary JSON: {JSON_T450_PATH}"
    with open(JSON_T450_PATH, "r", encoding="utf-8") as f:
        res = json.load(f)

    assert res["n_total"] == 315
    assert res["n_clusters_100km"] == 284
    assert res["bootstrap_iterations"] == 10000

    # Test all three transparency windows
    for win_key in ["1.02um", "1.10um", "1.18um"]:
        win = res["windows"][win_key]
        assert "kruskal_wallis_h" in win
        assert win["kruskal_wallis_h"] > 50.0
        assert win["kruskal_wallis_p"] < 1e-12

        assert "mann_whitney_u" in win
        assert win["mann_whitney_p"] < 1e-6

        # Check observed contrast is strictly positive (Plains > Tessera)
        assert win["contrast_plains_minus_tessera"] > 0.035

        # Check spatial block bootstrap
        assert win["bootstrap_false_positives"] == 0
        assert win["bootstrap_direct_p_limit"] == 0.0001
        assert "p < 0.0001" in win["bootstrap_direct_p_str"]
        ci_95 = win["bootstrap_ci_95"]
        assert ci_95[0] > 0.02
        assert ci_95[1] > ci_95[0]


def test_t450_artifacts():
    """Verify generated publication figure and data arrays."""
    assert FIG11_PATH.exists()
    assert FIG11_PATH.stat().st_size > 500_000, "Figure 11 should be high-resolution publication PNG"

    assert NPZ_T450_PATH.exists()
    npz_data = np.load(NPZ_T450_PATH)
    assert "geological_units" in npz_data
    assert len(npz_data["geological_units"]) == 315
    assert "emissivity_102" in npz_data
    assert "emissivity_110" in npz_data
    assert "emissivity_118" in npz_data
