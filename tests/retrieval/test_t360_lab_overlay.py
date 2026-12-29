"""Tests for Task T360: High-Temperature Laboratory Spectroscopy & VIRTIS-M Overlay."""

from __future__ import annotations

import sys
from pathlib import Path
import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from experiments.scripts.run_t360_lab_overlay import (
    LAB_RANGES,
    DEFAULT_LOWLAND_MEAN,
    DEFAULT_HIGHLAND_MEAN,
    plot_figure_6_lab_overlay,
)

FIG6_PATH = REPO_ROOT / "results" / "runs" / "fig6_lab_endmembers.png"
MOSAIC_NPZ = REPO_ROOT / "results" / "runs" / "t350_magellan_mosaic_data.npz"


def test_fig6_file_exists() -> None:
    """Verify Figure 6 PNG was generated and has non-zero size."""
    assert FIG6_PATH.exists(), f"Expected {FIG6_PATH} to exist."
    assert FIG6_PATH.stat().st_size > 50_000, f"File {FIG6_PATH} too small ({FIG6_PATH.stat().st_size} bytes)."


def test_laboratory_bounds_and_separation() -> None:
    """Verify standard 450°C Venus analog bounds and separation from retrieved means."""
    assert LAB_RANGES["fresh_basalt"] == (0.85, 0.90)
    assert LAB_RANGES["granite"] == (0.65, 0.70)
    assert LAB_RANGES["oxidized_basalt"] == (0.60, 0.70)

    # Highland Tessera mean (0.721) must be strictly depleted compared to fresh basalt
    assert DEFAULT_HIGHLAND_MEAN < LAB_RANGES["fresh_basalt"][0]
    departure_fresh = LAB_RANGES["fresh_basalt"][0] - DEFAULT_HIGHLAND_MEAN
    assert departure_fresh > 0.10, f"Departure from fresh basalt should be substantial: {departure_fresh}"

    # Highland Tessera mean (0.721) is near felsic/oxidized basalt upper boundary (0.70)
    diff_felsic_max = abs(DEFAULT_HIGHLAND_MEAN - LAB_RANGES["granite"][1])
    assert diff_felsic_max < 0.03, f"Highland mean should closely align near 0.70: {diff_felsic_max}"


def test_plot_figure_6_execution(tmp_path: Path) -> None:
    """Verify plot_figure_6_lab_overlay generates output file and returns valid means."""
    test_out = tmp_path / "test_fig6.png"
    low_m, high_m = plot_figure_6_lab_overlay(test_out)

    assert test_out.exists()
    assert test_out.stat().st_size > 10_000

    # Lowland mean should be ~0.772
    assert low_m == pytest.approx(0.772, abs=0.01)
    # Highland mean should be ~0.721
    assert high_m == pytest.approx(0.721, abs=0.01)
    assert high_m < low_m, "Highland emissivity must be lower than lowland emissivity."
