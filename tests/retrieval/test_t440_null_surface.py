"""Tests for Task T440: Null-Surface Injection-Recovery Experiment."""

from __future__ import annotations

import json
from pathlib import Path
import numpy as np
import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]
RUNS_DIR = REPO_ROOT / "results" / "runs"
NPZ_FILE = RUNS_DIR / "t440_null_surface_data.npz"
JSON_FILE = RUNS_DIR / "t440_null_surface_summary.json"
FIG10_FILE = RUNS_DIR / "fig10_null_surface.png"


@pytest.mark.skipif(not NPZ_FILE.exists(), reason="T440 dataset not generated yet")
def test_t440_null_surface_dataset_integrity() -> None:
    """Verify that the null-surface dataset contains 315 valid retrievals."""
    data = np.load(NPZ_FILE)
    assert len(data["orbit_ids"]) == 315
    assert len(data["magellan_alt_km"]) == 315

    for wkey in ["102", "110", "118"]:
        eps = data[f"emissivity_{wkey}"]
        post_corr = data[f"posterior_corr_{wkey}"]

        assert len(eps) == 315
        assert np.all(np.isfinite(eps))
        assert np.all((eps >= 0.50) & (eps <= 1.0))

        # Posterior correlation should confirm strong parameter coupling
        assert np.mean(post_corr) > 0.85


@pytest.mark.skipif(not JSON_FILE.exists(), reason="T440 summary JSON not generated yet")
def test_t440_null_surface_slopes_and_contrasts() -> None:
    """Verify that false slopes and false regional contrasts are bounded near zero."""
    with open(JSON_FILE, "r") as f:
        summary = json.load(f)

    assert summary["true_emissivity"] == 0.80
    assert summary["n_soundings"] == 315

    for wkey in ["1.02um", "1.10um", "1.18um"]:
        w_stats = summary["windows"][wkey]

        # False slope must be well below observed -0.03 km^-1
        assert abs(w_stats["slope_false"]) < 0.010, f"{wkey} false slope {w_stats['slope_false']} is too large"

        # False contrast between plains and highlands must be minimal (< 0.015)
        assert abs(w_stats["delta_eps_false"]) < 0.015, f"{wkey} false contrast {w_stats['delta_eps_false']} is too large"

        # Posterior correlation confirms the strong coupling
        assert w_stats["avg_posterior_corr"] > 0.90


@pytest.mark.skipif(not FIG10_FILE.exists(), reason="Figure 10 not generated yet")
def test_figure_10_file_exists() -> None:
    """Verify Figure 10 was generated and has non-trivial file size."""
    assert FIG10_FILE.exists()
    assert FIG10_FILE.stat().st_size > 50_000
