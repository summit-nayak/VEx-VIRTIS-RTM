"""Tests for Task T350: Multi-Orbit Regional Mosaic & Magellan Correlation."""

from __future__ import annotations

import sys
from pathlib import Path
import numpy as np
import pytest
import rasterio

REPO_ROOT = Path(__file__).resolve().parents[2]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from experiments.scripts.run_t350_magellan_mosaic import (
    extract_orbit_pixel_tasks,
    plot_figure_4_emissivity_vs_topography,
)
MAGELLAN_TIF = REPO_ROOT / "data" / "magellan" / "Venus_Magellan_Topography_Global_4641m_v02.tif"
VIRTIS_CAL = REPO_ROOT / "data" / "virtis" / "VI0112_01.CAL"
VIRTIS_GEO = REPO_ROOT / "data" / "virtis" / "VI0112_01.GEO"


@pytest.mark.skipif(not MAGELLAN_TIF.exists(), reason="Magellan GeoTIFF not present")
def test_magellan_geotiff_properties() -> None:
    """Verify Magellan topography GeoTIFF properties, CRS, and coordinate bounds."""
    with rasterio.open(MAGELLAN_TIF) as src:
        assert src.shape == (4096, 8192)
        assert src.nodata == -32768.0
        assert "SimpleCylindrical" in src.crs.to_string() or "Equirectangular" in src.crs.wkt
        # Check global dimensions
        assert src.bounds.left == pytest.approx(-19009777.25, rel=1e-3)
        assert src.bounds.right == pytest.approx(19009777.25, rel=1e-3)


@pytest.mark.skipif(not MAGELLAN_TIF.exists(), reason="Magellan GeoTIFF not present")
def test_magellan_themis_regio_altitude_query() -> None:
    """Verify altitude extraction at Themis Regio benchmark pixel (0, 195)."""
    with rasterio.open(MAGELLAN_TIF) as src:
        R = 6051000.0
        lat = -72.29
        lon = 323.52
        lon_180 = (lon + 180.0) % 360.0 - 180.0
        x = np.radians(lon_180) * R
        y = np.radians(lat) * R
        row, col = rasterio.transform.rowcol(src.transform, x, y)
        val = src.read(1)[row, col]
        # Benchmark pixel elevation is around -300 to -1100 m
        assert -1500 < val < 1000


@pytest.mark.skipif(not (MAGELLAN_TIF.exists() and VIRTIS_CAL.exists()), reason="Data files not present")
def test_extract_orbit_pixel_tasks_filters_nightside() -> None:
    """Verify extract_orbit_pixel_tasks strictly enforces nightside incidence > 95 deg and valid alt."""
    with rasterio.open(MAGELLAN_TIF) as src:
        data = src.read(1)
        tasks, ch_waves = extract_orbit_pixel_tasks(
            cal_file=VIRTIS_CAL,
            geo_file=VIRTIS_GEO,
            magellan_src=src,
            magellan_data=data,
            line_stride=100,
            sample_stride=100,
            min_incidence_deg=95.0,
        )
        assert len(tasks) > 0
        assert len(ch_waves) == 6
        for t in tasks:
            assert t["incidence_angle"] >= 95.0
            assert t["magellan_alt_km"] > -10.0  # nodata filtered
            assert len(t["y_obs"]) == 6


def test_correlation_statistics_synthetic(tmp_path: Path) -> None:
    """Verify linear regression and statistics calculation in plot_figure_4."""
    # Synthetic negative correlation (higher altitude -> lower emissivity)
    np.random.seed(42)
    alt = np.linspace(-0.5, 2.0, 50)
    eps = 0.85 - 0.05 * alt + np.random.normal(0, 0.02, 50)
    err = np.full(50, 0.05)
    orbs = ["VI0112_01"] * 50

    fig_path = tmp_path / "test_fig4.png"
    r_val, p_val, slope, intercept = plot_figure_4_emissivity_vs_topography(
        altitudes=alt,
        emissivities=eps,
        emissivity_errs=err,
        orbits=orbs,
        output_path=fig_path,
    )
    assert fig_path.exists()
    assert r_val < -0.7  # strong inverse correlation
    assert p_val < 0.001
    assert slope < -0.03
    assert 0.80 < intercept < 0.90
