#!/usr/bin/env python
"""T030E validation run: element-layer optical-depth grid exact-mathematics
identities (TASK_QUEUE.md T030E, DECISIONS.md D017).

Independent of the Korkin benchmark reference table -- every check here is
trivial arithmetic exactness or a floating-point-derived closure/spacing
bound (TASK_QUEUE.md T030E, "Independent validation: Trivial arithmetic
exactness (not the Korkin benchmark)").

Usage::

    $HOME/miniforge3/envs/venus-rt/bin/python \\
        experiments/scripts/run_t030e_optical_depth_grid_validation.py

Writes ``results/runs/<run_id>/{manifest.json, config.yaml, metrics.json,
stdout.log}`` per CLAUDE.md §23. Never overwrites a prior successful run --
each execution creates a fresh timestamped run_id.

Tolerance rationale: see the module docstring of
`tests/korkin/test_optical_depth_grid.py` for the full derivation from
IEEE-754 floating-point precision and standard summation error bounds
(not a Korkin radiance benchmark tolerance, CLAUDE.md §20, this task's
instruction 7).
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
from venus_rt.rt.korkin_single_layer.optical_depth_grid import (  # noqa: E402
    element_layer_grid,
)

EPS = float(np.finfo(float).eps)
SAFETY_CONSTANT = 20.0

TAU0_BENCHMARK = 1.0
NLR_BENCHMARK = 100
DTAU_BENCHMARK = 0.01

NON_BENCHMARK_CASES = [
    (1.0, 1),
    (2.5, 10),
    (0.37, 2),
    (5.0, 3),
    (10.0, 1000),
    (1.0, 7),
]
ALL_CASES = [(TAU0_BENCHMARK, NLR_BENCHMARK)] + NON_BENCHMARK_CASES


def tol_spacing(tau0: float) -> float:
    return SAFETY_CONSTANT * EPS * max(abs(tau0), 1.0)


def tol_closure(tau0: float, nlr: int) -> float:
    return SAFETY_CONSTANT * nlr * EPS * max(abs(tau0), 1.0)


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
    run_id = "T030E_optical_depth_grid_validation_" + datetime.now(timezone.utc).strftime(
        "%Y%m%dT%H%M%SZ"
    )
    run_dir = REPO_ROOT / "results" / "runs" / run_id
    run_dir.mkdir(parents=True, exist_ok=False)

    log_lines: list[str] = []

    def log(msg: str) -> None:
        print(msg)
        log_lines.append(msg)

    log(f"T030E validation run {run_id}")
    log(
        "Convention: tau=0 at TOA, tau=tau0 at BOA, tau increasing "
        "downward, nlr equal-thickness element layers, boundaries via "
        "numpy.linspace(0, tau0, nlr+1) -- see "
        "src/venus_rt/rt/korkin_single_layer/optical_depth_grid.py module "
        "docstring and DECISIONS.md D017. Deliberately opposite "
        "boundary/sign convention from T020 (D009); layer centers "
        "deliberately not implemented (D017)."
    )

    max_observed_error = 0.0
    all_passed = True
    case_results = []

    for tau0, nlr in ALL_CASES:
        g = element_layer_grid(tau0, nlr)

        toa_err = abs(float(g.tau_boundaries[0]) - 0.0)
        boa_err = abs(float(g.tau_boundaries[-1]) - tau0)
        n_boundaries_ok = g.tau_boundaries.shape == (nlr + 1,)
        n_thickness_ok = g.layer_thickness.shape == (nlr,)
        all_positive = bool(np.all(g.layer_thickness > 0.0))
        strictly_increasing = bool(np.all(np.diff(g.tau_boundaries) > 0.0))

        spacing_dev = float(np.max(np.abs(g.layer_thickness - g.dtau)))
        spacing_tol = tol_spacing(tau0)

        closure_err = abs(float(np.sum(g.layer_thickness)) - tau0)
        closure_tol = tol_closure(tau0, nlr)

        max_observed_error = max(max_observed_error, toa_err, boa_err, spacing_dev, closure_err)

        passed = (
            toa_err == 0.0
            and boa_err == 0.0
            and n_boundaries_ok
            and n_thickness_ok
            and all_positive
            and strictly_increasing
            and spacing_dev <= spacing_tol
            and closure_err <= closure_tol
        )
        all_passed &= passed

        case_results.append(
            {
                "tau0": tau0,
                "nlr": nlr,
                "dtau": g.dtau,
                "toa_boundary_error": toa_err,
                "boa_boundary_error": boa_err,
                "n_boundaries": int(g.tau_boundaries.size),
                "n_thicknesses": int(g.layer_thickness.size),
                "all_positive": all_positive,
                "strictly_increasing": strictly_increasing,
                "spacing_max_deviation": spacing_dev,
                "spacing_tolerance": spacing_tol,
                "closure_error": closure_err,
                "closure_tolerance": closure_tol,
                "passed": passed,
            }
        )
        log(
            f"  tau0={tau0} nlr={nlr}: dtau={g.dtau!r} "
            f"spacing_dev={spacing_dev:.3e} (tol={spacing_tol:.3e}) "
            f"closure_err={closure_err:.3e} (tol={closure_tol:.3e}) "
            f"{'PASS' if passed else 'FAIL'}"
        )

    # Explicit frozen-benchmark case, with full boundary/thickness arrays recorded.
    g_bench = element_layer_grid(TAU0_BENCHMARK, NLR_BENCHMARK)
    benchmark_dtau_exact = bool(g_bench.dtau == DTAU_BENCHMARK)
    log(f"Benchmark (tau0=1.0, nlr=100) dtau == 0.01 exactly: {benchmark_dtau_exact}")
    all_passed &= benchmark_dtau_exact

    log(f"Overall max observed error: {max_observed_error:.3e}")
    log(f"Overall: {'PASS' if all_passed else 'FAIL'}")

    config = {
        "task": "T030E",
        "safety_constant": SAFETY_CONSTANT,
        "cases_tested": [{"tau0": t, "nlr": n} for t, n in ALL_CASES],
        "source": "experiments/configs/t030_korkin_single_layer_benchmark.yaml "
        "(common_parameters.total_optical_depth_tau0, n_element_layers, dtau)",
    }
    config_path = run_dir / "config.yaml"
    config_path.write_text(json.dumps(config, indent=2) + "\n")

    metrics = {
        "max_observed_error": max_observed_error,
        "all_passed": all_passed,
        "case_results": case_results,
        "benchmark_dtau_exact_match": benchmark_dtau_exact,
        "benchmark_tau_boundaries": g_bench.tau_boundaries.tolist(),
        "benchmark_layer_thickness": g_bench.layer_thickness.tolist(),
    }
    (run_dir / "metrics.json").write_text(json.dumps(metrics, indent=2, default=str) + "\n")

    lock_path = REPO_ROOT / "conda-linux-64.lock"

    manifest = {
        "run_id": run_id,
        "date_utc": datetime.now(timezone.utc).isoformat(),
        "git_commit": git_commit(),
        "git_dirty": git_dirty(),
        "git_dirty_note": (
            "T030E source/test files were present in the working tree at "
            "run time and committed immediately after, referencing this "
            "run_id; git_commit above is the commit the code ran against, "
            "not the eventual T030E commit."
        ),
        "code_version": f"venus_rt {venus_rt.__version__}",
        "python_version": sys.version,
        "environment_lock_hash": sha256_of(lock_path) if lock_path.exists() else None,
        "dataset_product_ids": None,
        "dataset_product_ids_note": "N/A -- exact-mathematics validation, no observational data used",
        "raw_data_checksums": None,
        "configuration_hash": sha256_of(config_path),
        "atmospheric_profile": None,
        "atmospheric_profile_note": "N/A -- vertical grid only, no atmosphere model",
        "spectroscopy_version": None,
        "cloud_model": None,
        "wavelength_grid": None,
        "wavelength_grid_note": "N/A -- optical-depth grid only, no spectral grid",
        "vertical_layers": NLR_BENCHMARK,
        "angular_streams": None,
        "convergence_tolerance": None,
        "convergence_tolerance_note": (
            "N/A -- grid construction is exact/near-exact (not merely "
            "convergent); spacing_tolerance/closure_tolerance fields in "
            "metrics.json are the relevant floating-point-derived bounds"
        ),
        "comparison_rtol": None,
        "comparison_rtol_note": "N/A -- see per-case tolerance fields in metrics.json (floating-point-derived atol, not a benchmark radiance rtol)",
        "random_seed": None,
        "random_seed_note": "N/A -- fully deterministic, no randomness used",
        "machine_platform": platform.platform(),
        "solver_mode": "exact_element_layer_optical_depth_grid",
        "output_files": ["config.yaml", "metrics.json", "stdout.log", "manifest.json"],
    }
    (run_dir / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n")
    (run_dir / "stdout.log").write_text("\n".join(log_lines) + "\n")

    print(f"\nRun directory: {run_dir}")
    return 0 if all_passed else 1


if __name__ == "__main__":
    raise SystemExit(main())
