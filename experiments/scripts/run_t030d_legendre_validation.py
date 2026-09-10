#!/usr/bin/env python
"""T030D validation run: Legendre/Schmidt semi-normalized associated
Legendre exact-mathematics identities (TASK_QUEUE.md T030D, DECISIONS.md
D014).

Independent of the Korkin benchmark reference table -- every check here is
against closed-form analytic values or orthogonality/normalization
identities of standard special-function mathematics (TASK_QUEUE.md T030D,
"Independent validation: Closed-form polynomial values and orthogonality
integrals (not the Korkin benchmark)").

Usage::

    $HOME/miniforge3/envs/venus-rt/bin/python \\
        experiments/scripts/run_t030d_legendre_validation.py

Writes ``results/runs/<run_id>/{manifest.json, config.yaml, metrics.json,
stdout.log}`` per CLAUDE.md §23. Never overwrites a prior successful run --
each execution creates a fresh timestamped run_id.

Tolerance rationale: see the module docstring of
`tests/korkin/test_legendre.py` for the full derivation from IEEE-754
floating-point precision, standard summation/repeated-multiplication error
bounds, and the textbook forward-stability of three-term recurrences for
classical orthogonal polynomials (not a Korkin radiance benchmark
tolerance, CLAUDE.md §20, this task's instruction 7).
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
from venus_rt.rt.korkin_single_layer.legendre import (  # noqa: E402
    ordinary_legendre,
    schmidt_normalization_factor,
    schmidt_seminormalized_assoc_legendre,
)
from venus_rt.rt.korkin_single_layer.quadrature import (  # noqa: E402
    double_gauss_hemisphere_quadrature,
)

EPS = float(np.finfo(float).eps)

# Frozen benchmark ranges (experiments/configs/t030_korkin_single_layer_benchmark.yaml).
LMAX_RAYLEIGH, MMAX_RAYLEIGH = 2, 2
LMAX_AEROSOL, MMAX_AEROSOL = 35, 9
NG1_BENCHMARK = 8
VIEW_MU_MAGNITUDES = [0.2, 0.3, 0.4, 0.5, 0.6, 0.7, 0.8, 0.9]
MU0_SZA45 = float(np.cos(np.deg2rad(45.0)))


def quadrature_tolerance(n_nodes: int, max_degree: int, max_l: int, safety_constant: float = 30.0) -> float:
    return safety_constant * (max_degree + n_nodes + max_l) * EPS


def full_range_quadrature(n: int):
    return np.polynomial.legendre.leggauss(n)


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
    run_id = "T030D_legendre_schmidt_validation_" + datetime.now(timezone.utc).strftime(
        "%Y%m%dT%H%M%SZ"
    )
    run_dir = REPO_ROOT / "results" / "runs" / run_id
    run_dir.mkdir(parents=True, exist_ok=False)

    log_lines: list[str] = []

    def log(msg: str) -> None:
        print(msg)
        log_lines.append(msg)

    log(f"T030D validation run {run_id}")
    log(
        "Convention: standard physicists' ordinary Legendre polynomials "
        "(numpy.polynomial.legendre.legvander); real/Ferrers associated "
        "Legendre functions with Condon-Shortley phase INCLUDED "
        "(scipy.special.lpmv, per its own documented convention); "
        "Schmidt semi-normalization S_l^m = sqrt[(2-delta_m0)(l-m)!/(l+m)!] "
        "* P_l^m -- see src/venus_rt/rt/korkin_single_layer/legendre.py "
        "module docstring for full derivation and the EVIDENCE REQUIRED "
        "flag on matching the paper's literal Eq. 12-15 symbolic form "
        "(PDF math-symbol extraction unavailable in this environment)."
    )
    log(f"Rayleigh range: lmax={LMAX_RAYLEIGH}, mmax={MMAX_RAYLEIGH}")
    log(f"Aerosol range: lmax={LMAX_AEROSOL}, mmax={MMAX_AEROSOL}")

    results: dict = {}
    max_observed_error = 0.0
    all_passed = True

    # --- P_l(1) = 1 -----------------------------------------------------
    p1_errors = []
    for l in range(0, LMAX_AEROSOL + 1):
        val = float(ordinary_legendre(1.0, l)[l])
        err = abs(val - 1.0)
        p1_errors.append(err)
    max_p1_err = max(p1_errors)
    max_observed_error = max(max_observed_error, max_p1_err)
    log(f"P_l(1)=1 identity: max error over l=0..{LMAX_AEROSOL}: {max_p1_err:.3e}")
    results["p_l_at_one_max_error"] = max_p1_err
    results["p_l_at_one_passed"] = bool(max_p1_err <= 1e-12)
    all_passed &= results["p_l_at_one_passed"]

    # --- ordinary Legendre orthogonality, low + high degree --------------
    q = double_gauss_hemisphere_quadrature(NG1_BENCHMARK)
    mu_low, w_low = q.mu_full, q.w_full
    n_high = 40
    mu_high, w_high = full_range_quadrature(n_high)

    ortho_cases = [
        ("low", 0, 0), ("low", 3, 3), ("low", 7, 7), ("low", 2, 5),
        ("high", 0, 35), ("high", 20, 20), ("high", 35, 35), ("high", 10, 25), ("high", 34, 35),
    ]
    ortho_results = []
    for kind, k, l in ortho_cases:
        if kind == "low":
            mu, w, n_nodes = mu_low, w_low, 2 * NG1_BENCHMARK
        else:
            mu, w, n_nodes = mu_high, w_high, n_high
        lmax = max(k, l)
        p = ordinary_legendre(mu, lmax)
        integral = float(np.sum(w * p[k] * p[l]))
        expected = 2.0 / (2 * l + 1) if k == l else 0.0
        tol = quadrature_tolerance(n_nodes, k + l, lmax)
        err = abs(integral - expected)
        max_observed_error = max(max_observed_error, err)
        passed = err <= tol
        all_passed &= passed
        ortho_results.append(
            {"kind": kind, "k": k, "l": l, "integral": integral, "expected": expected,
             "error": err, "tolerance": tol, "passed": passed}
        )
        log(f"  ordinary orthogonality ({kind}) k={k} l={l}: err={err:.3e} tol={tol:.3e} "
            f"{'PASS' if passed else 'FAIL'}")
    results["ordinary_orthogonality"] = ortho_results

    # --- Schmidt diagonal normalization, full Aerosol (l,m) range ---------
    schmidt_diag_results = []
    for m in range(0, MMAX_AEROSOL + 1):
        for l in range(m, LMAX_AEROSOL + 1):
            s = schmidt_seminormalized_assoc_legendre(mu_high, l, m)[-1]
            integral = float(np.sum(w_high * s * s))
            delta_factor = 1.0 if m == 0 else 2.0
            expected = delta_factor * 2.0 / (2 * l + 1)
            tol = quadrature_tolerance(n_high, 2 * l, l)
            err = abs(integral - expected)
            max_observed_error = max(max_observed_error, err)
            passed = err <= tol
            all_passed &= passed
            schmidt_diag_results.append(
                {"m": m, "l": l, "integral": integral, "expected": expected,
                 "error": err, "tolerance": tol, "passed": passed}
            )
    n_schmidt_diag_failed = sum(1 for r in schmidt_diag_results if not r["passed"])
    max_schmidt_diag_err = max(r["error"] for r in schmidt_diag_results)
    log(
        f"Schmidt diagonal normalization: {len(schmidt_diag_results)} (l,m) pairs "
        f"tested (full Aerosol range l=0..{LMAX_AEROSOL}, m=0..{MMAX_AEROSOL}); "
        f"max error={max_schmidt_diag_err:.3e}; failed={n_schmidt_diag_failed}"
    )
    results["schmidt_diagonal_n_pairs"] = len(schmidt_diag_results)
    results["schmidt_diagonal_max_error"] = max_schmidt_diag_err
    results["schmidt_diagonal_n_failed"] = n_schmidt_diag_failed

    # --- Schmidt cross-orthogonality sample --------------------------------
    cross_cases = [(0, 3, 7), (1, 2, 9), (1, 5, 30), (5, 6, 20), (9, 9, 35), (9, 15, 34)]
    cross_results = []
    for m, l, lprime in cross_cases:
        lmax = max(l, lprime)
        s = schmidt_seminormalized_assoc_legendre(mu_high, lmax, m)
        integral = float(np.sum(w_high * s[l - m] * s[lprime - m]))
        tol = quadrature_tolerance(n_high, l + lprime, lmax)
        err = abs(integral)
        max_observed_error = max(max_observed_error, err)
        passed = err <= tol
        all_passed &= passed
        cross_results.append(
            {"m": m, "l": l, "lprime": lprime, "integral": integral, "error": err,
             "tolerance": tol, "passed": passed}
        )
        log(f"  Schmidt cross-orthogonality m={m} l={l} l'={lprime}: err={err:.3e} "
            f"tol={tol:.3e} {'PASS' if passed else 'FAIL'}")
    results["schmidt_cross_orthogonality"] = cross_results

    # --- finiteness over benchmark-relevant domain -------------------------
    x_domain = np.concatenate(
        [q.mu_hemisphere, np.array(VIEW_MU_MAGNITUDES), np.array([MU0_SZA45])]
    )
    finite_ok = True
    finite_ok &= bool(np.all(np.isfinite(ordinary_legendre(x_domain, LMAX_AEROSOL))))
    for m in range(0, MMAX_AEROSOL + 1):
        finite_ok &= bool(
            np.all(np.isfinite(schmidt_seminormalized_assoc_legendre(x_domain, LMAX_AEROSOL, m)))
        )
    log(f"Finite outputs over benchmark-relevant domain (n={len(x_domain)} points, "
        f"full Aerosol l/m range): {finite_ok}")
    results["finite_over_benchmark_domain"] = finite_ok
    all_passed &= finite_ok

    log(f"Overall max observed error: {max_observed_error:.3e}")
    log(f"Overall: {'PASS' if all_passed else 'FAIL'}")

    config = {
        "task": "T030D",
        "lmax_rayleigh": LMAX_RAYLEIGH,
        "mmax_rayleigh": MMAX_RAYLEIGH,
        "lmax_aerosol": LMAX_AEROSOL,
        "mmax_aerosol": MMAX_AEROSOL,
        "ng1_low_degree_quadrature": NG1_BENCHMARK,
        "n_nodes_high_degree_quadrature": n_high,
        "safety_constant": 30.0,
        "source": "experiments/configs/t030_korkin_single_layer_benchmark.yaml "
        "(phase_function_n_moments, n_fourier_moments for both cases)",
    }
    config_path = run_dir / "config.yaml"
    config_path.write_text(json.dumps(config, indent=2) + "\n")

    metrics = {
        "max_observed_error": max_observed_error,
        "all_passed": all_passed,
        **results,
    }
    (run_dir / "metrics.json").write_text(json.dumps(metrics, indent=2, default=str) + "\n")

    lock_path = REPO_ROOT / "conda-linux-64.lock"

    manifest = {
        "run_id": run_id,
        "date_utc": datetime.now(timezone.utc).isoformat(),
        "git_commit": git_commit(),
        "git_dirty": git_dirty(),
        "git_dirty_note": (
            "T030D source/test files were present in the working tree at "
            "run time and committed immediately after, referencing this "
            "run_id; git_commit above is the commit the code ran against, "
            "not the eventual T030D commit."
        ),
        "code_version": f"venus_rt {venus_rt.__version__}",
        "python_version": sys.version,
        "environment_lock_hash": sha256_of(lock_path) if lock_path.exists() else None,
        "dataset_product_ids": None,
        "dataset_product_ids_note": "N/A -- exact-mathematics validation, no observational data used",
        "raw_data_checksums": None,
        "configuration_hash": sha256_of(config_path),
        "atmospheric_profile": None,
        "atmospheric_profile_note": "N/A -- special-functions module only, no atmosphere model",
        "spectroscopy_version": None,
        "cloud_model": None,
        "wavelength_grid": None,
        "wavelength_grid_note": "N/A -- special-functions module only, no spectral grid",
        "vertical_layers": None,
        "vertical_layers_note": "N/A -- special-functions module only, no vertical discretisation",
        "angular_streams": 2 * NG1_BENCHMARK,
        "convergence_tolerance": None,
        "convergence_tolerance_note": (
            "N/A -- Legendre/associated-Legendre evaluation and quadrature "
            "are exact/near-exact (not merely convergent) for the degrees "
            "tested; quadrature_tolerance in metrics.json is the relevant "
            "floating-point-derived bound"
        ),
        "comparison_rtol": None,
        "comparison_rtol_note": "N/A -- see per-case tolerance fields in metrics.json (floating-point-derived atol, not a benchmark radiance rtol)",
        "random_seed": None,
        "random_seed_note": "N/A -- fully deterministic, no randomness used",
        "machine_platform": platform.platform(),
        "solver_mode": "exact_legendre_schmidt_special_functions",
        "output_files": ["config.yaml", "metrics.json", "stdout.log", "manifest.json"],
    }
    (run_dir / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n")
    (run_dir / "stdout.log").write_text("\n".join(log_lines) + "\n")

    print(f"\nRun directory: {run_dir}")
    return 0 if all_passed else 1


if __name__ == "__main__":
    raise SystemExit(main())
