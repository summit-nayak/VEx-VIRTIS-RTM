"""Tests for Task T460: Structured-Error Nulls & Nonzero Contrast Recovery."""

from __future__ import annotations

import json
from pathlib import Path
import numpy as np
import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]
RUNS_DIR = REPO_ROOT / "results" / "runs"
NPZ_FILE = RUNS_DIR / "t460_structured_nulls_data.npz"
JSON_FILE = RUNS_DIR / "t460_structured_nulls_summary.json"
FIG12_FILE = RUNS_DIR / "fig12_contrast_recovery.png"


@pytest.mark.skipif(not NPZ_FILE.exists(), reason="T460 dataset not generated yet")
def test_t460_dataset_integrity() -> None:
    """Verify that the T460 dataset contains 315 footprints and valid bootstrap distributions."""
    data = np.load(NPZ_FILE)
    assert len(data["geological_units"]) == 315
    assert len(data["magellan_alt_km"]) == 315
    assert len(data["latitudes"]) == 315
    assert len(data["longitudes"]) == 315

    for wcode in ["102", "110", "118"]:
        null_boot = data[f"boot_contrasts_null_{wcode}"]
        inj_boot = data[f"boot_contrasts_inj_{wcode}"]

        assert len(null_boot) == 10000
        assert len(inj_boot) == 10000
        assert np.all(np.isfinite(null_boot))
        assert np.all(np.isfinite(inj_boot))


@pytest.mark.skipif(not JSON_FILE.exists(), reason="T460 summary JSON not generated yet")
def test_t460_null_and_recovery_metrics() -> None:
    """Verify that structured null false contrasts are near zero and injected contrast is recovered."""
    with open(JSON_FILE, "r", encoding="utf-8") as f:
        summary = json.load(f)

    assert summary["n_footprints"] == 315
    assert summary["temperature_error_slope_k_per_km"] == -2.5
    assert summary["continuum_error_slope_per_km"] == 0.015
    assert summary["true_null_contrast"] == 0.000
    assert summary["true_injected_contrast"] == pytest.approx(0.060, abs=1e-5)

    for wkey in ["1.02um", "1.10um", "1.18um"]:
        win_data = summary["windows"][wkey]
        null_stats = win_data["structured_null"]
        inj_stats = win_data["nonzero_recovery"]

        # Structured null false contrast should be bounded near zero (< 0.015)
        # and 95% confidence interval should span near zero
        assert abs(null_stats["median"]) < 0.015, (
            f"{wkey} null median {null_stats['median']} is too large"
        )
        assert null_stats["ci_95_low"] <= 0.010
        assert null_stats["ci_95_high"] >= -0.010

        # Nonzero recovery (true contrast = 0.060) should recover a statistically
        # significant positive contrast (> 0.025) with lower bound > 0.015
        assert inj_stats["median"] > 0.025, (
            f"{wkey} recovered contrast {inj_stats['median']} is too low"
        )
        assert inj_stats["ci_95_low"] > 0.015, (
            f"{wkey} recovered 95% CI lower bound {inj_stats['ci_95_low']} is too low"
        )


@pytest.mark.skipif(not FIG12_FILE.exists(), reason="Figure 12 not generated yet")
def test_figure_12_file_exists() -> None:
    """Verify Figure 12 was generated and has non-trivial file size."""
    assert FIG12_FILE.exists()
    assert FIG12_FILE.stat().st_size > 50_000
