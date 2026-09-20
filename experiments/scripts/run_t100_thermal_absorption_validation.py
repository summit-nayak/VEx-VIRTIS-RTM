#!/usr/bin/env python
"""T100 validation run: non-scattering thermal absorption-only
formal-solution solver (TASK_QUEUE.md T100, DECISIONS.md D049,
THERMAL_RT_SPEC.md).

Assembles representative one-layer solutions, multilayer analytic-
oracle comparisons, numerical-quadrature comparisons, partition
invariance, thin/thick limits, multi-spectral consistency, and
positivity/linearity diagnostics into one artifact (this task's own
instruction 32).

Usage::

    $HOME/miniforge3/envs/venus-rt/bin/python \\
        experiments/scripts/run_t100_thermal_absorption_validation.py

Writes ``results/runs/<run_id>/{manifest.json, config.yaml,
metrics.json, stdout.log}`` per CLAUDE.md §23.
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
from scipy import integrate

REPO_ROOT = Path(__file__).resolve().parents[2]

import venus_rt  # noqa: E402
from venus_rt.rt.thermal.absorption_only import (  # noqa: E402
    thermal_absorption_downward,
    thermal_absorption_upward,
)


def git_commit() -> str | None:
    try:
        return subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=REPO_ROOT, text=True).strip()
    except Exception:
        return None


def git_dirty() -> bool | None:
    try:
        out = subprocess.check_output(["git", "status", "--porcelain"], cwd=REPO_ROOT, text=True)
        return bool(out.strip())
    except Exception:
        return None


def sha256_of(path: Path) -> str:
    return "sha256:" + hashlib.sha256(path.read_bytes()).hexdigest()


def oracle_downward(mu, dtau, S, I0):
    n_layers = dtau.shape[0]
    total = I0 * np.exp(-dtau.sum(axis=0) / mu)
    for k in range(n_layers):
        b_k = -np.expm1(-dtau[k, :] / mu)
        tail = dtau[k + 1 :, :].sum(axis=0)
        total = total + S[k, :] * b_k * np.exp(-tail / mu)
    return total


def main() -> int:
    run_id = "T100_thermal_absorption_validation_" + datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    run_dir = REPO_ROOT / "results" / "runs" / run_id
    run_dir.mkdir(parents=True, exist_ok=False)

    log_lines: list[str] = []

    def log(msg: str) -> None:
        print(msg)
        log_lines.append(msg)

    log(f"T100 validation run {run_id}")
    log("Non-scattering thermal absorption-only formal-solution solver (TASK_QUEUE.md T100).")

    metrics: dict = {}

    # 1. One-layer representative solution
    r1 = thermal_absorption_downward(0.6, np.array([[0.5]]), np.array([[3.0]]), np.array([1.0]))
    metrics["one_layer_downward_emergent"] = float(r1.emergent_radiance[0])
    log(f"  one-layer downward emergent radiance: {metrics['one_layer_downward_emergent']:.6f}")

    # 2. Multilayer closed-form oracle comparison (8 random columns)
    max_oracle_err = 0.0
    for seed in range(8):
        rng = np.random.default_rng(seed)
        n_layers = int(rng.integers(1, 8))
        n_spec = int(rng.integers(1, 4))
        dtau = rng.uniform(0.0, 1.5, size=(n_layers, n_spec))
        S = rng.uniform(0.0, 10.0, size=(n_layers, n_spec))
        I0 = rng.uniform(0.0, 5.0, size=n_spec)
        mu = float(rng.uniform(0.1, 1.0))
        r = thermal_absorption_downward(mu, dtau, S, I0)
        oracle = oracle_downward(mu, dtau, S, I0)
        max_oracle_err = max(max_oracle_err, float(np.max(np.abs(r.emergent_radiance - oracle))))
    metrics["closed_form_oracle_max_abs_error"] = max_oracle_err
    log(f"  closed-form oracle max abs error: {max_oracle_err:.3e}")

    # 3. Numerical-quadrature oracle
    mu = 0.6
    dtau = np.array([[0.3], [0.5], [0.2]])
    S = np.array([[1.0], [4.0], [2.5]])
    I0 = 0.7
    tau_bounds = np.concatenate(([0.0], np.cumsum(dtau[:, 0])))
    tau_total = tau_bounds[-1]

    def S_of_t(t):
        idx = np.searchsorted(tau_bounds, t, side="right") - 1
        idx = min(max(idx, 0), len(S) - 1)
        return S[idx, 0]

    integral, _ = integrate.quad(
        lambda t: S_of_t(t) / mu * np.exp(-(tau_total - t) / mu), 0.0, tau_total, limit=200, points=list(tau_bounds[1:-1])
    )
    expected = I0 * np.exp(-tau_total / mu) + integral
    r_quad = thermal_absorption_downward(mu, dtau, S, np.array([I0]))
    quad_err = abs(r_quad.emergent_radiance[0] - expected)
    metrics["numerical_quadrature_oracle_abs_error"] = float(quad_err)
    log(f"  numerical-quadrature oracle abs error: {quad_err:.3e}")

    # 4. Partition invariance
    tau_total_p = 0.9
    S_const = 3.3
    I_boundary = np.array([1.1])
    mu_p = 0.65
    r1_layer = thermal_absorption_downward(mu_p, np.array([[tau_total_p]]), np.array([[S_const]]), I_boundary)
    max_partition_err = 0.0
    for n_split in (1, 2, 10, 100):
        dtau_split = np.full((n_split, 1), tau_total_p / n_split)
        S_split = np.full((n_split, 1), S_const)
        r_split = thermal_absorption_downward(mu_p, dtau_split, S_split, I_boundary)
        max_partition_err = max(max_partition_err, abs(r_split.emergent_radiance[0] - r1_layer.emergent_radiance[0]))
    metrics["partition_invariance_max_abs_error"] = float(max_partition_err)
    log(f"  partition invariance max abs error: {max_partition_err:.3e}")

    # 5. Optically thin/thick limits
    mu_t = 0.8
    I_in, S_t = 2.0, 5.0
    x = 1e-5
    r_thin = thermal_absorption_downward(mu_t, np.array([[x * mu_t]]), np.array([[S_t]]), np.array([I_in]))
    first_order = I_in + x * (S_t - I_in)
    metrics["optically_thin_first_order_diff"] = float(abs(r_thin.emergent_radiance[0] - first_order))
    r_thick = thermal_absorption_downward(mu_t, np.array([[700.0]]), np.array([[S_t]]), np.array([100.0]))
    metrics["optically_thick_approaches_source_diff"] = float(abs(r_thick.emergent_radiance[0] - S_t))
    log(f"  optically thin first-order diff: {metrics['optically_thin_first_order_diff']:.3e}")
    log(f"  optically thick source-approach diff: {metrics['optically_thick_approaches_source_diff']:.3e}")

    # 6. Multi-spectral consistency
    rng = np.random.default_rng(11)
    dtau_ms = rng.uniform(0.0, 1.0, size=(6, 5))
    S_ms = rng.uniform(0.0, 4.0, size=(6, 5))
    I_boa_ms = rng.uniform(0.0, 2.0, size=5)
    vectorized = thermal_absorption_upward(-0.7, dtau_ms, S_ms, I_boa_ms)
    max_scalar_vec_diff = 0.0
    for j in range(5):
        scalar = thermal_absorption_upward(-0.7, dtau_ms[:, j : j + 1], S_ms[:, j : j + 1], I_boa_ms[j : j + 1])
        max_scalar_vec_diff = max(max_scalar_vec_diff, abs(vectorized.emergent_radiance[j] - scalar.emergent_radiance[0]))
    metrics["scalar_vs_vectorized_max_abs_diff"] = float(max_scalar_vec_diff)
    log(f"  scalar-vs-vectorized max abs diff: {max_scalar_vec_diff:.3e}")

    # 7. Linearity and positivity
    dtau_l = np.array([[0.3], [0.6], [0.2]])
    rng2 = np.random.default_rng(3)
    S_a = rng2.uniform(0.0, 5.0, size=(3, 1))
    S_b = rng2.uniform(0.0, 5.0, size=(3, 1))
    r_a = thermal_absorption_downward(0.6, dtau_l, S_a, np.array([1.0]))
    r_b = thermal_absorption_downward(0.6, dtau_l, S_b, np.array([2.0]))
    a, b = 0.3, 0.7
    r_comb = thermal_absorption_downward(0.6, dtau_l, a * S_a + b * S_b, np.array([a * 1.0 + b * 2.0]))
    expected_comb = a * r_a.emergent_radiance[0] + b * r_b.emergent_radiance[0]
    metrics["linearity_abs_error"] = float(abs(r_comb.emergent_radiance[0] - expected_comb))
    log(f"  linearity abs error: {metrics['linearity_abs_error']:.3e}")

    rng3 = np.random.default_rng(21)
    dtau_pos = rng3.uniform(0.0, 3.0, size=(5, 4))
    S_pos = rng3.uniform(0.0, 10.0, size=(5, 4))
    I0_pos = rng3.uniform(0.0, 5.0, size=4)
    r_pos = thermal_absorption_downward(0.6, dtau_pos, S_pos, I0_pos)
    metrics["all_outputs_non_negative"] = bool(np.all(r_pos.intensity_at_boundaries >= 0.0))
    log(f"  all outputs non-negative: {metrics['all_outputs_non_negative']}")

    all_passed = (
        metrics["closed_form_oracle_max_abs_error"] < 1e-10
        and metrics["numerical_quadrature_oracle_abs_error"] < 1e-8
        and metrics["partition_invariance_max_abs_error"] < 1e-9
        and metrics["scalar_vs_vectorized_max_abs_diff"] < 1e-10
        and metrics["linearity_abs_error"] < 1e-9
        and metrics["all_outputs_non_negative"]
    )
    log(f"Overall: {'PASS' if all_passed else 'FAIL'}")

    config = {"task": "T100", "source": "TASK_QUEUE.md T100; THERMAL_RT_SPEC.md"}
    config_path = run_dir / "config.yaml"
    config_path.write_text(json.dumps(config, indent=2) + "\n")

    metrics["all_passed"] = all_passed
    (run_dir / "metrics.json").write_text(json.dumps(metrics, indent=2, default=str) + "\n")

    lock_path = REPO_ROOT / "conda-linux-64.lock"
    manifest = {
        "run_id": run_id,
        "date_utc": datetime.now(timezone.utc).isoformat(),
        "git_commit": git_commit(),
        "git_dirty": git_dirty(),
        "git_dirty_note": (
            "T100 source/test files were present in the working tree at "
            "run time and committed immediately after, referencing this run_id."
        ),
        "code_version": f"venus_rt {venus_rt.__version__}",
        "python_version": sys.version,
        "environment_lock_hash": sha256_of(lock_path) if lock_path.exists() else None,
        "dataset_product_ids": [],
        "raw_data_checksums": "N/A -- no external dataset, synthetic/analytic validation only",
        "configuration_hash": sha256_of(config_path),
        "atmospheric_profile": None,
        "atmospheric_profile_note": "N/A -- generic non-scattering thermal RT kernel, no atmosphere",
        "spectroscopy_version": None,
        "spectroscopy_version_note": "N/A -- prescribed source_radiance, no spectroscopy",
        "cloud_model": None,
        "wavelength_grid": None,
        "vertical_layers": None,
        "vertical_layers_note": "synthetic, varies per test case",
        "angular_streams": None,
        "angular_streams_note": "single mu per call, this module has no angular quadrature",
        "convergence_tolerance": None,
        "convergence_tolerance_note": "N/A -- exact closed-form solution, no iteration",
        "random_seed": None,
        "random_seed_note": "per-test numpy.random.default_rng seeds, recorded in the test/script source",
        "machine_platform": platform.platform(),
        "solver_mode": "thermal_absorption_only_formal_solution",
        "output_files": ["config.yaml", "metrics.json", "stdout.log", "manifest.json"],
    }
    (run_dir / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n")
    (run_dir / "stdout.log").write_text("\n".join(log_lines) + "\n")

    print(f"\nRun directory: {run_dir}")
    return 0 if all_passed else 1


if __name__ == "__main__":
    raise SystemExit(main())
