#!/usr/bin/env python
"""T030F validation run: scattering-angle geometry and Legendre-moment
phase-function reconstruction exact-mathematics identities
(TASK_QUEUE.md T030F, DECISIONS.md D018).

Independent of the Korkin benchmark reference table -- every check here
is a closed-form limiting case, an independently-constructed 3-D
unit-vector dot-product reference, the textbook analytic Rayleigh phase
function, or a Gauss-Legendre-quadrature normalization identity
(TASK_QUEUE.md T030F, "Independent validation").

Usage::

    $HOME/miniforge3/envs/venus-rt/bin/python \\
        experiments/scripts/run_t030f_scattering_phase_validation.py

Writes ``results/runs/<run_id>/{manifest.json, config.yaml, metrics.json,
stdout.log}`` per CLAUDE.md §23. Never overwrites a prior successful run --
each execution creates a fresh timestamped run_id.

Tolerance rationale: see the module docstrings of
`tests/korkin/test_scattering_geometry.py` and
`tests/korkin/test_phase_function.py` for the full derivation from
IEEE-754 floating-point precision (not a Korkin radiance benchmark
tolerance, CLAUDE.md §20, this task's instruction 9).
"""

from __future__ import annotations

import hashlib
import json
import platform
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

import numpy as np

REPO_ROOT = Path(__file__).resolve().parents[2]

import venus_rt  # noqa: E402
from venus_rt.rt.korkin_single_layer.phase_function import (  # noqa: E402
    legendre_phase_function,
)
from venus_rt.rt.korkin_single_layer.scattering_geometry import (  # noqa: E402
    cos_scattering_angle,
    mu0_from_solar_zenith_angle_deg,
)

ATOL_CLOSED_FORM = 1e-12
ATOL_VECTOR_REFERENCE = 1e-10

SZA_BENCHMARK_DEG = 45.0
VIEW_MU_MAGNITUDES = [0.2, 0.3, 0.4, 0.5, 0.6, 0.7, 0.8, 0.9]
RELATIVE_AZIMUTH_DEG = [0.0, 45.0, 90.0, 135.0, 180.0]
XK_RAYLEIGH = [1.0, 0.0, 0.5]


def vector_dot_product_reference(mu, mu0, relative_azimuth, phi0=0.37):
    phi0 = float(phi0)
    phi = phi0 + float(relative_azimuth)
    s0 = np.array(
        [np.sqrt(1.0 - mu0**2) * np.cos(phi0), np.sqrt(1.0 - mu0**2) * np.sin(phi0), mu0]
    )
    s = np.array([np.sqrt(1.0 - mu**2) * np.cos(phi), np.sqrt(1.0 - mu**2) * np.sin(phi), mu])
    return float(np.dot(s0, s))


def rayleigh_analytic(c):
    c = np.asarray(c, dtype=float)
    return 0.75 * (1.0 + c**2)


def git_commit() -> str | None:
    try:
        return subprocess.check_output(
            ["git", "rev-parse", "HEAD"], cwd=REPO_ROOT, text=True
        ).strip()
    except Exception:
        return None


def git_dirty() -> bool | None:
    try:
        out = subprocess.check_output(
            ["git", "status", "--porcelain"], cwd=REPO_ROOT, text=True
        )
        return bool(out.strip())
    except Exception:
        return None


def sha256_of(path: Path) -> str:
    return "sha256:" + hashlib.sha256(path.read_bytes()).hexdigest()


def main() -> int:
    run_id = "T030F_scattering_phase_validation_" + datetime.now(timezone.utc).strftime(
        "%Y%m%dT%H%M%SZ"
    )
    run_dir = REPO_ROOT / "results" / "runs" / run_id
    run_dir.mkdir(parents=True, exist_ok=False)

    log_lines: list[str] = []

    def log(msg: str) -> None:
        print(msg)
        log_lines.append(msg)

    log(f"T030F validation run {run_id}")
    log(
        "Convention: tau=0 TOA, tau=tau0 BOA, tau increasing downward, "
        "mu>0 descending, mu<0 ascending (D011/D012/D017). Scattering-"
        "angle formula (D018): cos(Theta) = mu*mu0 + "
        "sqrt(1-mu^2)*sqrt(1-mu0^2)*cos(relative_azimuth), derived from "
        "explicit 3-D propagation-direction unit vectors in a "
        "downward-positive z-axis frame (see "
        "src/venus_rt/rt/korkin_single_layer/scattering_geometry.py "
        "module docstring). mu0 = cos(SZA) maps directly (no extra sign "
        "flip) onto the incident beam's own downward propagation "
        "direction cosine in this frame."
    )

    all_passed = True
    max_error_overall = 0.0

    # --- Scattering-angle limiting cases -----------------------------------
    limiting_cases = []
    for mu in (-0.9, -0.5, -0.1, 0.1, 0.5, 0.9, 1.0, -1.0):
        c = float(cos_scattering_angle(mu, mu, 0.0))
        err = abs(c - 1.0)
        max_error_overall = max(max_error_overall, err)
        passed = err <= ATOL_CLOSED_FORM
        all_passed &= passed
        limiting_cases.append({"case": "identical_direction", "mu": mu, "value": c, "error": err, "passed": passed})
    for mu0 in (-0.9, -0.5, -0.1, 0.1, 0.5, 0.9):
        c = float(cos_scattering_angle(-mu0, mu0, np.pi))
        err = abs(c - (-1.0))
        max_error_overall = max(max_error_overall, err)
        passed = err <= ATOL_CLOSED_FORM
        all_passed &= passed
        limiting_cases.append({"case": "opposite_direction", "mu0": mu0, "value": c, "error": err, "passed": passed})
    log(f"Limiting cases (identical->+1, opposite->-1): {len(limiting_cases)} checked, "
        f"max error {max(r['error'] for r in limiting_cases):.3e}")

    # --- Independent vector-dot-product comparison, full benchmark grid ---
    mu0_bench = float(mu0_from_solar_zenith_angle_deg(SZA_BENCHMARK_DEG))
    vector_ref_results = []
    for mu_mag in VIEW_MU_MAGNITUDES:
        for mu_sign in (-1.0, 1.0):
            mu = mu_sign * mu_mag
            for az_deg in RELATIVE_AZIMUTH_DEG:
                dphi = np.deg2rad(az_deg)
                computed = float(cos_scattering_angle(mu, mu0_bench, dphi))
                reference = vector_dot_product_reference(mu, mu0_bench, dphi)
                err = abs(computed - reference)
                max_error_overall = max(max_error_overall, err)
                passed = err <= ATOL_VECTOR_REFERENCE and -1.0 <= computed <= 1.0
                all_passed &= passed
                vector_ref_results.append(
                    {"mu": mu, "mu0": mu0_bench, "relative_azimuth_deg": az_deg,
                     "computed": computed, "vector_reference": reference, "error": err, "passed": passed}
                )
    max_vector_ref_err = max(r["error"] for r in vector_ref_results)
    log(f"Benchmark geometry grid (8 mu magnitudes x 2 signs x 5 azimuths = "
        f"{len(vector_ref_results)} points) vs. independent 3-D vector-dot-product "
        f"reference: max error {max_vector_ref_err:.3e}")

    # --- Rayleigh phase-function reconstruction -----------------------------
    c_dense = np.linspace(-1.0, 1.0, 2001)
    p_computed = legendre_phase_function(c_dense, XK_RAYLEIGH)
    p_expected = rayleigh_analytic(c_dense)
    rayleigh_max_err = float(np.max(np.abs(p_computed - p_expected)))
    max_error_overall = max(max_error_overall, rayleigh_max_err)
    rayleigh_passed = rayleigh_max_err <= ATOL_CLOSED_FORM
    all_passed &= rayleigh_passed
    log(f"Rayleigh reconstruction (xk={XK_RAYLEIGH}) vs. textbook p(c)=3/4*(1+c^2), "
        f"{len(c_dense)} points: max error {rayleigh_max_err:.3e} "
        f"({'PASS' if rayleigh_passed else 'FAIL'})")

    isotropic_p = legendre_phase_function(c_dense, [1.0, 0.0, 0.0])
    isotropic_err = float(np.max(np.abs(isotropic_p - 1.0)))
    max_error_overall = max(max_error_overall, isotropic_err)
    isotropic_passed = isotropic_err <= ATOL_CLOSED_FORM
    all_passed &= isotropic_passed
    log(f"Isotropic limit (xk=[1,0,0]) vs. p=1: max error {isotropic_err:.3e} "
        f"({'PASS' if isotropic_passed else 'FAIL'})")

    # --- Angular normalization -----------------------------------------------
    n_nodes = 10
    x_quad, w_quad = np.polynomial.legendre.leggauss(n_nodes)
    p_quad = legendre_phase_function(x_quad, XK_RAYLEIGH)
    normalization = 0.5 * float(np.sum(w_quad * p_quad))
    normalization_err = abs(normalization - 1.0)
    max_error_overall = max(max_error_overall, normalization_err)
    normalization_passed = normalization_err <= ATOL_CLOSED_FORM
    all_passed &= normalization_passed
    log(f"Angular normalization (0.5*integral p dc, Gauss-Legendre n={n_nodes}): "
        f"{normalization!r}, error {normalization_err:.3e} "
        f"({'PASS' if normalization_passed else 'FAIL'})")

    # --- (2l+1)-scaling detection, non-Rayleigh synthetic sets ---------------
    scaling_check_results = []
    for c in (-1.0, -0.6, -0.3, 0.0, 0.3, 0.6, 1.0):
        computed = float(legendre_phase_function(c, [0.0, 1.0, 0.0]))
        err = abs(computed - c)
        max_error_overall = max(max_error_overall, err)
        passed = err <= ATOL_CLOSED_FORM
        all_passed &= passed
        scaling_check_results.append({"xk": [0.0, 1.0, 0.0], "c": c, "computed": computed, "expected": c, "error": err, "passed": passed})
    max_scaling_check_err = max(r["error"] for r in scaling_check_results)
    log(f"(2l+1)-scaling detection (xk=[0,1,0] -> p(c)=c, not 3c): "
        f"max error {max_scaling_check_err:.3e}")

    # --- Degree-35 numerical stability (no physical claim) -------------------
    synthetic_xk = np.array([1.0 / (k + 1) for k in range(36)])
    synthetic_result = legendre_phase_function(c_dense, synthetic_xk)
    synthetic_finite = bool(np.all(np.isfinite(synthetic_result)))
    all_passed &= synthetic_finite
    log(f"Synthetic degree-35 (l=0..35) coefficient stability: finite={synthetic_finite}")

    config_path = REPO_ROOT / "experiments" / "configs" / "t030_korkin_single_layer_benchmark.yaml"
    bench_config = json.loads(config_path.read_text())
    xk_aerosol = bench_config["case_B_aerosol_lambertian_surface"]["phase_function_moments_xk"]
    aerosol_result = legendre_phase_function(c_dense, xk_aerosol)
    aerosol_finite = bool(np.all(np.isfinite(aerosol_result)))
    all_passed &= aerosol_finite
    log(f"Frozen aerosol moments (n={len(xk_aerosol)}, already present in "
        f"project evidence, NOT invented by this task) stability check: "
        f"finite={aerosol_finite} -- NOTE: numerical stability only, "
        f"NOT a physical/benchmark validation claim (instruction 7)")

    log(f"Overall max observed error: {max_error_overall:.3e}")
    log(f"Overall: {'PASS' if all_passed else 'FAIL'}")

    config = {
        "task": "T030F",
        "atol_closed_form": ATOL_CLOSED_FORM,
        "atol_vector_reference": ATOL_VECTOR_REFERENCE,
        "sza_benchmark_deg": SZA_BENCHMARK_DEG,
        "view_mu_magnitudes": VIEW_MU_MAGNITUDES,
        "relative_azimuth_deg": RELATIVE_AZIMUTH_DEG,
        "xk_rayleigh": XK_RAYLEIGH,
        "aerosol_moments_source": "experiments/configs/t030_korkin_single_layer_benchmark.yaml "
        "(case_B_aerosol_lambertian_surface.phase_function_moments_xk) -- already frozen (T030A/D011), "
        "not invented by this task; physical provenance UNVERIFIED (BENCHMARK_SPEC.md), "
        "used here for numerical stability only",
    }
    config_path_out = run_dir / "config.yaml"
    config_path_out.write_text(json.dumps(config, indent=2) + "\n")

    metrics = {
        "max_observed_error": max_error_overall,
        "all_passed": all_passed,
        "limiting_cases": limiting_cases,
        "vector_reference_max_error": max_vector_ref_err,
        "vector_reference_n_points": len(vector_ref_results),
        "rayleigh_max_error": rayleigh_max_err,
        "rayleigh_passed": rayleigh_passed,
        "isotropic_max_error": isotropic_err,
        "normalization_value": normalization,
        "normalization_error": normalization_err,
        "scaling_check_max_error": max_scaling_check_err,
        "synthetic_degree_35_finite": synthetic_finite,
        "aerosol_degree_35_finite": aerosol_finite,
        "aerosol_note": "stability only, not a physical/benchmark validation claim",
    }
    (run_dir / "metrics.json").write_text(json.dumps(metrics, indent=2, default=str) + "\n")

    lock_path = REPO_ROOT / "conda-linux-64.lock"

    manifest = {
        "run_id": run_id,
        "date_utc": datetime.now(timezone.utc).isoformat(),
        "git_commit": git_commit(),
        "git_dirty": git_dirty(),
        "git_dirty_note": (
            "T030F source/test files were present in the working tree at "
            "run time and committed immediately after, referencing this "
            "run_id; git_commit above is the commit the code ran against, "
            "not the eventual T030F commit."
        ),
        "code_version": f"venus_rt {venus_rt.__version__}",
        "python_version": sys.version,
        "environment_lock_hash": sha256_of(lock_path) if lock_path.exists() else None,
        "dataset_product_ids": None,
        "dataset_product_ids_note": "N/A -- exact-mathematics validation, no observational data used",
        "raw_data_checksums": None,
        "configuration_hash": sha256_of(config_path_out),
        "atmospheric_profile": None,
        "atmospheric_profile_note": "N/A -- geometry/phase-function reconstruction only, no atmosphere model",
        "spectroscopy_version": None,
        "cloud_model": None,
        "wavelength_grid": None,
        "wavelength_grid_note": "N/A -- no spectral grid",
        "vertical_layers": None,
        "angular_streams": None,
        "convergence_tolerance": None,
        "convergence_tolerance_note": "N/A -- closed-form/exact identities, see per-case tolerance fields in metrics.json",
        "comparison_rtol": None,
        "comparison_rtol_note": "N/A -- floating-point-derived atol, not a benchmark radiance rtol",
        "random_seed": None,
        "random_seed_note": "N/A -- fully deterministic, no randomness used",
        "machine_platform": platform.platform(),
        "solver_mode": "exact_scattering_geometry_and_phase_function_reconstruction",
        "output_files": ["config.yaml", "metrics.json", "stdout.log", "manifest.json"],
    }
    (run_dir / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n")
    (run_dir / "stdout.log").write_text("\n".join(log_lines) + "\n")

    print(f"\nRun directory: {run_dir}")
    return 0 if all_passed else 1


if __name__ == "__main__":
    raise SystemExit(main())
