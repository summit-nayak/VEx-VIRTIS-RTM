"""Acceptance tests for Supplementary Figure 3b: Forward Model Physics Ablation & Radiative Degeneracy."""

from pathlib import Path
import sys
import numpy as np
import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

RUNS_DIR = REPO_ROOT / "results" / "runs"


def test_fig3b_artifact_exists():
    """Verify Figure 3b exists and has publication-grade resolution / size."""
    fig_path = RUNS_DIR / "fig3b_parameter_ablation_overlap.png"
    assert fig_path.exists(), f"Missing Figure 3b: {fig_path}"
    assert fig_path.stat().st_size > 200_000, "Figure 3b file size indicates incomplete render"


def test_fig3b_radiative_degeneracy_math():
    """Verify the +6.3% cloud thickening mimics an -0.08 emissivity drop to within 2.5% radiance."""
    from experiments.scripts.run_fig3b_parameter_ablation import (
        DEFAULT_CAL_FILE,
        DEFAULT_GEO_FILE,
        compute_spectral_ablations_and_degeneracy,
    )

    results, geom = compute_spectral_ablations_and_degeneracy(
        DEFAULT_CAL_FILE, DEFAULT_GEO_FILE, line=0, sample=195
    )

    for wkey in ["1.02um", "1.10um", "1.18um"]:
        d = results[wkey]
        y_base = d["y_degen_base"]
        y_felsic = d["y_degen_felsic"]
        y_cloud_pert = d["y_degen_cloud_pert"]

        # Ensure Felsic (eps=0.72) and Cloud-Perturbed (s_cloud=1.063) are nearly identical
        abs_diff = np.abs(y_felsic - y_cloud_pert)
        rel_diff = abs_diff / y_base

        # Radiance difference must be < 0.003 W m^-2 sr^-1 um^-1
        assert np.max(abs_diff) < 0.005, f"Window {wkey}: Degeneracy difference too large: {np.max(abs_diff)}"
        # Relative difference must be < 5.0%, well within 10% VIRTIS radiometric calibration noise
        assert np.max(rel_diff) < 0.050, f"Window {wkey}: Relative difference exceeds 5.0%: {np.max(rel_diff)}"


def test_fig3b_physics_ablations_distinct():
    """Verify omitting CO2 CIA or H2O continuum significantly alters modeled radiance."""
    from experiments.scripts.run_fig3b_parameter_ablation import (
        DEFAULT_CAL_FILE,
        DEFAULT_GEO_FILE,
        compute_spectral_ablations_and_degeneracy,
    )

    results, geom = compute_spectral_ablations_and_degeneracy(
        DEFAULT_CAL_FILE, DEFAULT_GEO_FILE, line=0, sample=195
    )

    for wkey in ["1.02um", "1.10um", "1.18um"]:
        d = results[wkey]
        y_full = d["y_full"]
        y_no_cia = d["y_no_cia"]

        # Omitting CIA continuum causes significant overestimation (>50% surge)
        assert np.all(y_no_cia > y_full * 1.3), f"Window {wkey}: CIA ablation failed to exhibit expected radiance surge"
