"""Acceptance tests for Task T540: Manuscript Metadata & Configuration Extraction."""

from pathlib import Path
import sys
import numpy as np
import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from venus_rt.atmosphere import build_venus_atmosphere
from venus_rt.retrieval import WINDOW_CONFIGS

RUNS_DIR = REPO_ROOT / "results" / "runs"
SUBMISSION_DIR = REPO_ROOT / "results" / "submission_package"


def test_t540_virtis_cubes_and_footprint_provenance():
    """Verify the 89 common-support footprints are derived from VI0112_01, VI0113_01, and VI0114_01."""
    t420_data = np.load(RUNS_DIR / "t420_multi_window_mosaic_data.npz")
    t470_data = np.load(RUNS_DIR / "t470_monte_carlo_data.npz")

    supp_idx = t470_data["support_indices"]
    assert len(supp_idx) == 89

    orbits_89 = t420_data["orbit_ids"][supp_idx]
    unique_orbits, counts = np.unique(orbits_89, return_counts=True)
    orbit_dict = dict(zip(unique_orbits, counts))

    assert "VI0112_01" in orbit_dict
    assert "VI0113_01" in orbit_dict
    assert "VI0114_01" in orbit_dict
    assert orbit_dict["VI0112_01"] == 41
    assert orbit_dict["VI0113_01"] == 23
    assert orbit_dict["VI0114_01"] == 25


def test_t540_dbscan_parameters():
    """Verify DBSCAN destriping and outlier filtering configuration."""
    from experiments.scripts.run_t320_global_map import apply_dbscan_destriping
    import inspect

    sig = inspect.signature(apply_dbscan_destriping)
    params = sig.parameters

    assert params["eps"].default == 0.8
    assert params["min_samples"].default == 3
    assert params["k_neighbors"].default == 4


def test_t540_radiative_transfer_configuration():
    """Verify RT solver stream count and atmospheric grid resolution."""
    from venus_rt.forward.forward_model import VenusNightsideForwardConfig

    # Default forward configuration streams
    assert VenusNightsideForwardConfig.ng1 == 8  # 16-stream full benchmark default

    # Atmospheric layer discretization
    atm = build_venus_atmosphere()
    assert atm.layers.n_layers == 100
    assert atm.levels.n_levels == 101
    assert float(atm.levels.z_km[0]) == 0.0
    assert float(atm.levels.z_km[-1]) == 100.0

    # Surface window definitions
    assert "1.02um" in WINDOW_CONFIGS
    assert "1.10um" in WINDOW_CONFIGS
    assert "1.18um" in WINDOW_CONFIGS


def test_t540_diagnostic_figure_artifacts_exist():
    """Verify primary diagnostic plots exist in results/runs/ for Overleaf inclusion."""
    fig14 = RUNS_DIR / "fig14_simulation_calibrated_retrieval.png"
    fig15 = RUNS_DIR / "fig15_statistical_vulnerability_patching.png"
    fig16 = RUNS_DIR / "fig16_spatial_stress_testing.png"

    assert fig14.exists(), f"Missing Figure 14: {fig14}"
    assert fig15.exists(), f"Missing Figure 15: {fig15}"
    assert fig16.exists(), f"Missing Figure 16: {fig16}"

    # Verify non-trivial size (>100 KB)
    assert fig14.stat().st_size > 100_000
    assert fig15.stat().st_size > 100_000
    assert fig16.stat().st_size > 100_000
