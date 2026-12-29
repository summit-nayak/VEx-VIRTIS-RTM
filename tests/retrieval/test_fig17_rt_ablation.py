"""Acceptance tests for Figure 17: RT Physics Ablation Overlap & Percentage Residuals."""

from pathlib import Path
import sys
import numpy as np
import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

RUNS_DIR = REPO_ROOT / "results" / "runs"


def test_fig17_artifact_exists():
    """Verify Figure 17 exists and has publication-grade resolution / size."""
    fig_path = RUNS_DIR / "fig17_rt_ablation_overlap.png"
    assert fig_path.exists(), f"Missing Figure 17: {fig_path}"
    assert fig_path.stat().st_size > 200_000, "Figure 17 file size indicates incomplete render"


def test_fig17_physics_ablation_residuals():
    """Verify percentage residuals Delta I / I (%) for all 5 forward model variants."""
    from experiments.scripts.run_fig17_rt_ablation import (
        DEFAULT_CAL_FILE,
        DEFAULT_GEO_FILE,
        compute_rt_ablation_spectra,
    )

    results, geom = compute_rt_ablation_spectra(
        DEFAULT_CAL_FILE, DEFAULT_GEO_FILE, line=0, sample=195
    )

    for wkey in ["1.02um", "1.10um", "1.18um"]:
        d = results[wkey]
        pct_no_cia = d["pct_no_cia"]
        pct_lorentz = d["pct_lorentz"]
        pct_absorber = d["pct_absorber"]
        pct_unconvolved = d["pct_unconvolved"]

        # 1. Omitting CIA continuum causes massive radiance surge (>+50%)
        assert np.all(pct_no_cia > 50.0), f"Window {wkey}: No-CIA failed to exhibit expected surge: {pct_no_cia}"

        # 2. Lorentzian far-wings without sub-Lorentzian chi-factor causes severe radiance collapse (<-50%)
        assert np.all(pct_lorentz < -50.0), f"Window {wkey}: Lorentzian lines failed to exhibit expected collapse: {pct_lorentz}"

        # 3. Single-scalar absorber cloud exhibits slight negative attenuation (-2% to -20%)
        assert np.all((pct_absorber > -20.0) & (pct_absorber < 0.0)), f"Window {wkey}: Absorber residual out of range: {pct_absorber}"

        # 4. Unconvolved monochromatic spectrum exhibits peak enhancement at center
        assert np.max(pct_unconvolved) >= 5.0, f"Window {wkey}: Monochromatic peak enhancement too small: {pct_unconvolved}"
