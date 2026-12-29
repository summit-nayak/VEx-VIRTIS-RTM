"""Tests for Task T420: Multi-Window Expansion & Topographic Correlation."""

from __future__ import annotations

import sys
from pathlib import Path
import numpy as np
import pytest
from scipy import stats

REPO_ROOT = Path(__file__).resolve().parents[2]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from venus_rt.retrieval import WINDOW_CONFIGS, WindowBandDefinition
from venus_rt.spectroscopy import CalibratedWindowContinuumModel

RUNS_DIR = REPO_ROOT / "results" / "runs"
NPZ_FILE = RUNS_DIR / "t420_multi_window_mosaic_data.npz"
FIG8_FILE = RUNS_DIR / "fig8_multi_window_correlation.png"


def test_window_configs_definitions() -> None:
    """Verify WINDOW_CONFIGS defines standard parameters for all three windows."""
    assert "1.02um" in WINDOW_CONFIGS
    assert "1.10um" in WINDOW_CONFIGS
    assert "1.18um" in WINDOW_CONFIGS

    cfg_102 = WINDOW_CONFIGS["1.02um"]
    assert cfg_102.wavelength_min_um == 1.01
    assert cfg_102.wavelength_max_um == 1.04
    assert cfg_102.nominal_wavelength_um == 1.024
    assert cfg_102.default_aerosol_scale > 0.0

    cfg_110 = WINDOW_CONFIGS["1.10um"]
    assert cfg_110.wavelength_min_um == 1.09
    assert cfg_110.wavelength_max_um == 1.115
    assert cfg_110.nominal_wavelength_um == 1.101
    assert cfg_110.default_aerosol_scale > 0.0

    cfg_118 = WINDOW_CONFIGS["1.18um"]
    assert cfg_118.wavelength_min_um == 1.15
    assert cfg_118.wavelength_max_um == 1.21
    assert cfg_118.nominal_wavelength_um == 1.188
    assert cfg_118.default_aerosol_scale > 0.0


def test_calibrated_window_continuum_factory() -> None:
    """Verify CalibratedWindowContinuumModel creates distinct instances for all windows."""
    wn_grid = np.array([8450.0, 9080.0, 9766.0])
    t_layer = np.array([735.0, 600.0, 500.0])

    m102 = CalibratedWindowContinuumModel.for_window("1.02um")
    k102 = m102.evaluate_k_cont(wn_grid, t_layer)
    assert k102.shape == (3, 3)
    assert np.all(k102 > 0.0)

    m110 = CalibratedWindowContinuumModel.for_window("1.10um")
    k110 = m110.evaluate_k_cont(wn_grid, t_layer)
    assert k110.shape == (3, 3)
    assert np.all(k110 > 0.0)

    m118 = CalibratedWindowContinuumModel.for_window("1.18um")
    k118 = m118.evaluate_k_cont(wn_grid, t_layer)
    assert k118.shape == (3, 3)
    assert np.all(k118 > 0.0)


@pytest.mark.skipif(not NPZ_FILE.exists(), reason="T420 dataset not generated yet")
def test_t420_multi_window_dataset_integrity() -> None:
    """Verify the multi-window dataset integrity, soundings count, and correlation metrics."""
    data = np.load(NPZ_FILE)
    required_keys = [
        "orbit_ids",
        "lines",
        "samples",
        "latitudes",
        "longitudes",
        "magellan_alt_km",
        "emissivity_102",
        "emissivity_110",
        "emissivity_118",
    ]
    for k in required_keys:
        assert k in data, f"Missing key {k} in {NPZ_FILE}"

    n_samples = len(data["orbit_ids"])
    assert n_samples >= 100, f"Expected at least 100 soundings, got {n_samples}"

    # Verify multi-orbit coverage
    unique_orbits = np.unique(data["orbit_ids"])
    assert len(unique_orbits) >= 3, f"Expected 3 orbits, got {unique_orbits}"

    alts = data["magellan_alt_km"]
    eps_102 = data["emissivity_102"]
    eps_110 = data["emissivity_110"]
    eps_118 = data["emissivity_118"]

    # Verify physical bounds
    assert np.all((eps_102 >= 0.50) & (eps_102 <= 1.0))
    assert np.all((eps_110 >= 0.50) & (eps_110 <= 1.0))
    assert np.all((eps_118 >= 0.50) & (eps_118 <= 1.0))

    # Verify negative correlation across all three windows
    for wname, eps in [("1.02um", eps_102), ("1.10um", eps_110), ("1.18um", eps_118)]:
        slope, intercept, r_val, p_val, std_err = stats.linregress(alts, eps)
        assert slope < -0.01, f"{wname} slope {slope} is not negative"
        assert r_val < -0.20, f"{wname} Pearson r {r_val} is not negative"
        assert p_val < 0.01, f"{wname} p-value {p_val} is not statistically significant"


@pytest.mark.skipif(not FIG8_FILE.exists(), reason="Figure 8 not generated yet")
def test_figure_8_file_exists() -> None:
    """Verify Figure 8 was generated and has non-trivial file size."""
    assert FIG8_FILE.exists()
    assert FIG8_FILE.stat().st_size > 50_000
