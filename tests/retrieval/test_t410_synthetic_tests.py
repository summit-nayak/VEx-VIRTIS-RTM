"""Tests for Task T410: Synthetic Injection-Recovery Validation Suite."""

from __future__ import annotations

import sys
from pathlib import Path
import numpy as np
import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from experiments.scripts.run_t410_synthetic_tests import (
    plot_figure_7_synthetic_recovery,
)

FIG7_PATH = REPO_ROOT / "results" / "runs" / "fig7_synthetic_recovery.png"
DATASET_PATH = REPO_ROOT / "results" / "runs" / "t410_synthetic_recovery_data.npz"


def test_fig7_file_exists() -> None:
    """Verify Figure 7 PNG exists and has non-trivial size."""
    assert FIG7_PATH.exists(), f"Expected {FIG7_PATH} to exist."
    assert FIG7_PATH.stat().st_size > 50_000, f"File {FIG7_PATH} is too small ({FIG7_PATH.stat().st_size} bytes)."


def test_synthetic_recovery_dataset_metrics() -> None:
    """Verify synthetic recovery metrics computed from the dataset."""
    assert DATASET_PATH.exists(), f"Expected {DATASET_PATH} to exist."
    data = np.load(DATASET_PATH)

    assert len(data["case_id"]) == 28
    assert len(data["eps_true"]) == 28
    assert len(data["eps_retrieved"]) == 28

    eps_true = data["eps_true"]
    eps_ret = data["eps_retrieved"]
    converged = data["converged"]
    failed = data["failed"]

    # Filter valid non-failed cases
    valid_mask = np.isfinite(eps_ret)
    assert np.sum(valid_mask) >= 20

    offsets = eps_ret[valid_mask] - eps_true[valid_mask]
    bias = float(np.mean(offsets))
    precision = float(np.std(offsets, ddof=1))

    # Bias should be bounded within ±0.10
    assert abs(bias) < 0.10, f"Systematic bias too large: {bias}"
    # Precision should be bounded within 0.20
    assert precision < 0.20, f"Precision spread too wide: {precision}"

    # Convergence rate must exceed 80%
    conv_rate = (np.sum(converged) / len(converged)) * 100.0
    assert conv_rate >= 80.0, f"Convergence rate too low: {conv_rate}%"

    # Failure rate must be under 20%
    fail_rate = (np.sum(failed) / len(failed)) * 100.0
    assert fail_rate < 20.0, f"Failure rate too high: {fail_rate}%"


def test_plot_figure_7_dummy_execution(tmp_path: Path) -> None:
    """Verify plot_figure_7_synthetic_recovery execution with dummy results."""
    dummy_results = [
        {
            "case_id": i,
            "eps_true": 0.60 + 0.05 * i,
            "s_cloud_true": 1.0,
            "eps_retrieved": 0.62 + 0.05 * i,
            "s_cloud_retrieved": 1.02,
            "eps_err": 0.05,
            "converged": True,
            "failed": False,
            "status": "OK",
        }
        for i in range(6)
    ]

    out_file = tmp_path / "test_fig7.png"
    bias, precision, failure_rate = plot_figure_7_synthetic_recovery(dummy_results, out_file)

    assert out_file.exists()
    assert out_file.stat().st_size > 10_000
    assert bias == pytest.approx(0.02, abs=1e-3)
    assert precision == pytest.approx(0.0, abs=1e-3)
    assert failure_rate == 0.0
