#!/usr/bin/env python
"""T020 validation run: `absorbing_slab_intensity` vs. an independent
analytic Beer-Lambert reference (VALIDATION_MATRIX.md V1, DECISIONS.md
D009).

Usage::

    $HOME/miniforge3/envs/venus-rt/bin/python \\
        experiments/scripts/run_t020_absorbing_slab_validation.py

Writes ``results/runs/<run_id>/{manifest.json, config.yaml, metrics.json,
stdout.log}`` per CLAUDE.md §23. Never overwrites a prior successful run —
each execution creates a fresh timestamped run_id.

Note on ``config.yaml``: no YAML library is installed in the `venus-rt`
environment yet (only numpy/scipy/pytest were authorised for T000), and
installing one was not authorised for T020. Since JSON is a syntactic
subset of YAML 1.2, this script writes ``config.yaml`` as JSON text — a
valid YAML document readable without a YAML parser — rather than either
blocking on an unauthorised dependency install or silently deviating from
REPRODUCIBILITY.md's stated `config.yaml` convention.
"""

from __future__ import annotations

import hashlib
import json
import math
import platform
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

import numpy as np

REPO_ROOT = Path(__file__).resolve().parents[2]
INPUT_CONFIG_PATH = REPO_ROOT / "experiments" / "configs" / "t020_absorbing_slab.yaml"

import venus_rt  # noqa: E402
from venus_rt.rt import absorbing_slab_intensity  # noqa: E402


def load_input_config() -> dict:
    # experiments/configs/t020_absorbing_slab.yaml is JSON text (valid
    # YAML 1.2) -- see the module docstring for why no YAML library is
    # used. rtol is pre-registered there (VALIDATION_MATRIX.md V1,
    # DECISIONS.md D009) before this script is run or its output examined.
    return json.loads(INPUT_CONFIG_PATH.read_text())


def independent_reference(i0: float, tau: float, mu: float) -> float:
    """Hand-derived reference using Python's stdlib math.exp -- a separate
    code path from the implementation under test (which uses numpy)."""
    return i0 * math.exp(-tau / mu)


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
    input_config = load_input_config()
    rtol = input_config["rtol"]
    case_matrix = [(c["i0"], c["tau"], c["mu"]) for c in input_config["case_matrix"]]

    run_id = "T020_absorbing_slab_analytic_" + datetime.now(timezone.utc).strftime(
        "%Y%m%dT%H%M%SZ"
    )
    run_dir = REPO_ROOT / "results" / "runs" / run_id
    run_dir.mkdir(parents=True, exist_ok=False)

    log_lines: list[str] = []

    def log(msg: str) -> None:
        print(msg)
        log_lines.append(msg)

    log(f"T020 validation run {run_id}")
    log(f"Input config: {INPUT_CONFIG_PATH}")
    log(f"Case matrix: {len(case_matrix)} cases, rtol={rtol}")

    results = []
    max_rel_err = 0.0
    for i0, tau, mu in case_matrix:
        actual = float(absorbing_slab_intensity(i0, tau, mu))
        expected = independent_reference(i0, tau, mu)
        if expected == 0.0:
            rel_err = 0.0 if actual == 0.0 else float("inf")
        else:
            rel_err = abs(actual - expected) / abs(expected)
        max_rel_err = max(max_rel_err, rel_err)
        passed = rel_err <= rtol
        results.append(
            {
                "i0": i0,
                "tau": tau,
                "mu": mu,
                "actual": actual,
                "expected": expected,
                "relative_error": rel_err,
                "passed": passed,
            }
        )
        log(
            f"  I0={i0:g} tau={tau:g} mu={mu:g}: actual={actual!r} "
            f"expected={expected!r} rel_err={rel_err:.3e} "
            f"{'PASS' if passed else 'FAIL'}"
        )

    all_passed = all(r["passed"] for r in results)
    log(
        f"Overall: {'PASS' if all_passed else 'FAIL'} (max relative error "
        f"{max_rel_err:.3e}, rtol={rtol:.3e})"
    )

    # config.yaml in the run directory is a snapshot of the frozen input
    # config actually used for this run (REPRODUCIBILITY.md convention).
    config_path = run_dir / "config.yaml"
    config_path.write_text(INPUT_CONFIG_PATH.read_text())

    metrics = {
        "max_relative_error": max_rel_err,
        "rtol": rtol,
        "n_cases": len(case_matrix),
        "n_passed": sum(1 for r in results if r["passed"]),
        "all_passed": all_passed,
        "cases": results,
    }
    (run_dir / "metrics.json").write_text(json.dumps(metrics, indent=2) + "\n")

    lock_path = REPO_ROOT / "conda-linux-64.lock"

    manifest = {
        "run_id": run_id,
        "date_utc": datetime.now(timezone.utc).isoformat(),
        "git_commit": git_commit(),
        "git_dirty": git_dirty(),
        "git_dirty_note": (
            "T020 source/test/doc changes were present in the working tree "
            "at run time and committed immediately after, referencing this "
            "run_id; git_commit above is the commit the code ran against, "
            "not the eventual T020 commit."
        ),
        "code_version": f"venus_rt {venus_rt.__version__}",
        "python_version": sys.version,
        "environment_lock_hash": sha256_of(lock_path) if lock_path.exists() else None,
        "dataset_product_ids": None,
        "dataset_product_ids_note": "N/A -- analytic calculation, no observational data used",
        "raw_data_checksums": None,
        "configuration_hash": sha256_of(config_path),
        "atmospheric_profile": None,
        "atmospheric_profile_note": "N/A -- single homogeneous absorbing slab, no atmosphere model",
        "spectroscopy_version": None,
        "cloud_model": None,
        "wavelength_grid": None,
        "wavelength_grid_note": "N/A -- monochromatic/dimensionless formal solution",
        "vertical_layers": None,
        "vertical_layers_note": "N/A -- exact closed-form solution, no vertical discretisation",
        "angular_streams": None,
        "angular_streams_note": (
            "N/A -- no angular quadrature; discrete test mu values are recorded "
            "in config.yaml/metrics.json instead"
        ),
        "convergence_tolerance": None,
        "convergence_tolerance_note": (
            "N/A -- no numerical discretisation to converge (CLAUDE.md instruction: "
            "do not invent a fake convergence study); comparison_rtol below is the "
            "relevant tolerance"
        ),
        "comparison_rtol": rtol,
        "random_seed": None,
        "random_seed_note": "N/A -- fully deterministic, no randomness used",
        "machine_platform": platform.platform(),
        "solver_mode": "analytic_exact_closed_form",
        "output_files": ["config.yaml", "metrics.json", "stdout.log", "manifest.json"],
    }
    (run_dir / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n")
    (run_dir / "stdout.log").write_text("\n".join(log_lines) + "\n")

    print(f"\nRun directory: {run_dir}")
    return 0 if all_passed else 1


if __name__ == "__main__":
    raise SystemExit(main())
