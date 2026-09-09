#!/usr/bin/env python
"""T030C validation run: double-Gauss hemisphere quadrature exactness
(TASK_QUEUE.md T030C, DECISIONS.md D013).

Independent of the Korkin benchmark reference table -- every check here is
against closed-form analytic integrals of monomials
(``integral of x**k dx``) or symmetry/positivity identities that follow
from the construction itself (TASK_QUEUE.md T030C, "Independent
validation: Exact polynomial-integration identities (not the Korkin
benchmark)").

Usage::

    $HOME/miniforge3/envs/venus-rt/bin/python \\
        experiments/scripts/run_t030c_quadrature_validation.py

Writes ``results/runs/<run_id>/{manifest.json, config.yaml, metrics.json,
stdout.log}`` per CLAUDE.md §23. Never overwrites a prior successful run --
each execution creates a fresh timestamped run_id.

Records the generated `ng1=8` nodes/weights themselves (not merely
pass/fail) so this artifact is independently reproducible/inspectable,
per TASK_QUEUE.md T030C instruction 5's "Record the generated nodes and
weights in a reproducible validation artifact, but do not hard-code them
merely to make tests pass" -- nothing here is consulted by
`quadrature.py` or `tests/korkin/test_quadrature.py`; both compute nodes
and weights afresh from `numpy.polynomial.legendre.leggauss` every time.

Tolerance rationale: see the module docstring of
`tests/korkin/test_quadrature.py` for the full derivation from IEEE-754
floating-point precision and standard summation/repeated-multiplication
error bounds (not a benchmark-radiance tolerance, CLAUDE.md §20).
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
from venus_rt.rt.korkin_single_layer.quadrature import (  # noqa: E402
    double_gauss_hemisphere_quadrature,
)

EPS = float(np.finfo(float).eps)

# Frozen benchmark value (experiments/configs/t030_korkin_single_layer_benchmark.yaml,
# common_parameters.gauss_nodes_per_hemisphere = 8).
NG1_BENCHMARK = 8


def exactness_tolerance(ng1: int, safety_constant: float = 20.0) -> float:
    """Same derivation as tests/korkin/test_quadrature.py's module
    docstring: tol = C * (max_degree + 2*ng1) * eps."""
    max_degree = 2 * ng1 - 1
    return safety_constant * (max_degree + 2 * ng1) * EPS


def hemisphere_monomial_integral(k: int) -> float:
    return 1.0 / (k + 1)


def full_range_monomial_integral(k: int) -> float:
    if k % 2 == 1:
        return 0.0
    return 2.0 / (k + 1)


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
    run_id = "T030C_double_gauss_quadrature_" + datetime.now(timezone.utc).strftime(
        "%Y%m%dT%H%M%SZ"
    )
    run_dir = REPO_ROOT / "results" / "runs" / run_id
    run_dir.mkdir(parents=True, exist_ok=False)

    log_lines: list[str] = []

    def log(msg: str) -> None:
        print(msg)
        log_lines.append(msg)

    log(f"T030C validation run {run_id}")
    log(f"ng1 = {NG1_BENCHMARK} (frozen benchmark value)")

    ng1 = NG1_BENCHMARK
    q = double_gauss_hemisphere_quadrature(ng1)
    tol = exactness_tolerance(ng1)
    max_degree = 2 * ng1 - 1

    log(f"Exactness tolerance (derived, not fitted): {tol!r}")
    log(f"mu_hemisphere = {q.mu_hemisphere.tolist()!r}")
    log(f"w_hemisphere  = {q.w_hemisphere.tolist()!r}")
    log(f"mu_full = {q.mu_full.tolist()!r}")
    log(f"w_full  = {q.w_full.tolist()!r}")

    degree_results = []
    max_observed_error = 0.0
    all_exact_degrees_passed = True
    for k in range(0, max_degree + 1):
        hemi_value = float(np.sum(q.w_hemisphere * q.mu_hemisphere**k))
        hemi_exact = hemisphere_monomial_integral(k)
        hemi_error = abs(hemi_value - hemi_exact)

        full_value = float(np.sum(q.w_full * q.mu_full**k))
        full_exact = full_range_monomial_integral(k)
        full_error = abs(full_value - full_exact)

        max_observed_error = max(max_observed_error, hemi_error, full_error)
        passed = hemi_error <= tol and full_error <= tol
        all_exact_degrees_passed = all_exact_degrees_passed and passed

        degree_results.append(
            {
                "degree": k,
                "hemisphere_quadrature_value": hemi_value,
                "hemisphere_exact_value": hemi_exact,
                "hemisphere_error": hemi_error,
                "full_range_quadrature_value": full_value,
                "full_range_exact_value": full_exact,
                "full_range_error": full_error,
                "passed": passed,
            }
        )
        log(
            f"  degree={k:2d}: hemi_err={hemi_error:.3e} full_err={full_error:.3e} "
            f"{'PASS' if passed else 'FAIL'}"
        )

    # Demonstration only (TASK_QUEUE.md T030C instruction 6): degree 2*ng1
    # is mathematically guaranteed to lie outside the exactness guarantee
    # (classical Gauss-quadrature remainder result) -- recorded here for
    # inspection, not used as a pass/fail gate on the module itself.
    degree_beyond = 2 * ng1
    full_value_beyond = float(np.sum(q.w_full * q.mu_full**degree_beyond))
    full_exact_beyond = full_range_monomial_integral(degree_beyond)
    error_beyond = abs(full_value_beyond - full_exact_beyond)
    log(
        f"  degree={degree_beyond:2d} (beyond exactness guarantee, "
        f"demonstration only): full_err={error_beyond:.3e} "
        f"(tol={tol:.3e}, ratio={error_beyond / tol:.1f}x)"
    )

    hemisphere_weight_sum_error = abs(float(np.sum(q.w_hemisphere)) - 1.0)
    full_weight_sum_error = abs(float(np.sum(q.w_full)) - 2.0)
    log(f"hemisphere weight sum error: {hemisphere_weight_sum_error!r}")
    log(f"full weight sum error: {full_weight_sum_error!r}")

    nodes_strictly_inside = bool(
        np.all(q.mu_hemisphere > 0.0) and np.all(q.mu_hemisphere < 1.0)
    )
    weights_positive = bool(np.all(q.w_hemisphere > 0.0))
    node_mirror_symmetric = bool(
        np.array_equal(q.mu_full[:ng1], -q.mu_full[ng1:][::-1])
    )
    weight_pair_symmetric = bool(
        np.array_equal(q.w_full[:ng1], q.w_full[ng1:][::-1])
    )
    strictly_increasing = bool(np.all(np.diff(q.mu_full) > 0.0))

    log(f"nodes strictly inside hemisphere: {nodes_strictly_inside}")
    log(f"weights strictly positive: {weights_positive}")
    log(f"node mirror symmetry exact: {node_mirror_symmetric}")
    log(f"weight pair symmetry exact: {weight_pair_symmetric}")
    log(f"mu_full strictly increasing: {strictly_increasing}")

    all_passed = (
        all_exact_degrees_passed
        and hemisphere_weight_sum_error <= tol
        and full_weight_sum_error <= tol
        and nodes_strictly_inside
        and weights_positive
        and node_mirror_symmetric
        and weight_pair_symmetric
        and strictly_increasing
    )
    log(f"Overall: {'PASS' if all_passed else 'FAIL'}")

    config = {
        "task": "T030C",
        "ng1": ng1,
        "exactness_safety_constant": 20.0,
        "exactness_tolerance": tol,
        "max_degree_tested": max_degree,
        "degree_beyond_exactness_demonstration": degree_beyond,
        "source": "experiments/configs/t030_korkin_single_layer_benchmark.yaml "
        "(common_parameters.gauss_nodes_per_hemisphere = 8)",
    }
    config_path = run_dir / "config.yaml"
    config_path.write_text(json.dumps(config, indent=2) + "\n")

    metrics = {
        "ng1": ng1,
        "exactness_tolerance": tol,
        "max_observed_error_degree_le_2ng1_minus_1": max_observed_error,
        "degree_2ng1_demonstration_error": error_beyond,
        "degree_2ng1_demonstration_error_to_tolerance_ratio": error_beyond / tol,
        "hemisphere_weight_sum_error": hemisphere_weight_sum_error,
        "full_weight_sum_error": full_weight_sum_error,
        "nodes_strictly_inside_hemisphere": nodes_strictly_inside,
        "weights_strictly_positive": weights_positive,
        "node_mirror_symmetry_exact": node_mirror_symmetric,
        "weight_pair_symmetry_exact": weight_pair_symmetric,
        "mu_full_strictly_increasing": strictly_increasing,
        "all_passed": all_passed,
        "mu_hemisphere": q.mu_hemisphere.tolist(),
        "w_hemisphere": q.w_hemisphere.tolist(),
        "mu_full": q.mu_full.tolist(),
        "w_full": q.w_full.tolist(),
        "degree_results": degree_results,
    }
    (run_dir / "metrics.json").write_text(json.dumps(metrics, indent=2) + "\n")

    lock_path = REPO_ROOT / "conda-linux-64.lock"

    manifest = {
        "run_id": run_id,
        "date_utc": datetime.now(timezone.utc).isoformat(),
        "git_commit": git_commit(),
        "git_dirty": git_dirty(),
        "git_dirty_note": (
            "T030C source/test files were present in the working tree at "
            "run time and committed immediately after, referencing this "
            "run_id; git_commit above is the commit the code ran against, "
            "not the eventual T030C commit."
        ),
        "code_version": f"venus_rt {venus_rt.__version__}",
        "python_version": sys.version,
        "environment_lock_hash": sha256_of(lock_path) if lock_path.exists() else None,
        "dataset_product_ids": None,
        "dataset_product_ids_note": "N/A -- exact-mathematics validation, no observational data used",
        "raw_data_checksums": None,
        "configuration_hash": sha256_of(config_path),
        "atmospheric_profile": None,
        "atmospheric_profile_note": "N/A -- angular quadrature only, no atmosphere model",
        "spectroscopy_version": None,
        "cloud_model": None,
        "wavelength_grid": None,
        "wavelength_grid_note": "N/A -- angular quadrature only, no spectral grid",
        "vertical_layers": None,
        "vertical_layers_note": "N/A -- angular quadrature only, no vertical discretisation",
        "angular_streams": 2 * ng1,
        "convergence_tolerance": None,
        "convergence_tolerance_note": (
            "N/A -- Gauss-Legendre quadrature is exact (not merely "
            "convergent) up to degree 2*ng1-1; exactness_tolerance in "
            "metrics.json is the relevant floating-point-derived bound"
        ),
        "comparison_rtol": None,
        "comparison_rtol_note": "N/A -- see exactness_tolerance in metrics.json (an atol on monomial-integration error, not a benchmark radiance rtol)",
        "random_seed": None,
        "random_seed_note": "N/A -- fully deterministic, no randomness used",
        "machine_platform": platform.platform(),
        "solver_mode": "exact_gauss_legendre_quadrature",
        "output_files": ["config.yaml", "metrics.json", "stdout.log", "manifest.json"],
    }
    (run_dir / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n")
    (run_dir / "stdout.log").write_text("\n".join(log_lines) + "\n")

    print(f"\nRun directory: {run_dir}")
    return 0 if all_passed else 1


if __name__ == "__main__":
    raise SystemExit(main())
