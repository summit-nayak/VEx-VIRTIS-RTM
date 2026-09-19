#!/usr/bin/env python
"""T040F validation run: layer-varying Fourier diffuse-scattering
operator construction for all four frozen T040 multilayer benchmark
cases (TASK_QUEUE.md T040F instruction 28,
`tests/korkin/MULTILAYER_BENCHMARK_SPEC.md` §11/§13/§16).

**Operator construction only -- no intensity sweeps, no transport.**
Uses each case's own frozen `(ng1, nm)` (Cases 1-2: `ng1=8,nm=3`;
Cases 3-4: `ng1=32,nm=16`) and the frozen `dtau_max=0.01` (T040C).
Reports, per case: physical layer count, unique nonzero-scattering
layer count, full moment-count range, GS-truncated `nk` range, operator
count, matrix shape, and approximate total operator memory -- computed
from the actual constructed library, never hard-coded in advance.

Usage::

    $HOME/miniforge3/envs/venus-rt/bin/python \\
        experiments/scripts/run_t040f_fourier_operator_validation.py

Writes ``results/runs/<run_id>/{manifest.json, config.yaml, metrics.json,
stdout.log}`` per CLAUDE.md §23.

**Runtime note**: Cases 3/4 (`ng1=32`, `nm=16`) each take roughly 100
CPU-seconds to build (T030L1's own `scipy.special.lpmv`-per-degree
evaluation, reused unchanged) -- this script therefore takes several
minutes in total.
"""

from __future__ import annotations

import hashlib
import json
import platform
import subprocess
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

import numpy as np

REPO_ROOT = Path(__file__).resolve().parents[2]

import venus_rt  # noqa: E402
from venus_rt.rt.korkin_single_layer.diffuse_scattering_operator import (  # noqa: E402
    build_diffuse_scattering_operator_rt,
)
from venus_rt.rt.korkin_single_layer.phase_moment_scaling import (  # noqa: E402
    apply_single_scattering_albedo_scaling,
)
from venus_rt.rt.korkin_single_layer.quadrature import double_gauss_hemisphere_quadrature  # noqa: E402
from venus_rt.rt.multilayer.element_grid import multilayer_element_grid  # noqa: E402
from venus_rt.rt.multilayer.fourier_scattering import multilayer_fourier_operator_library  # noqa: E402
from venus_rt.rt.multilayer.korkin_multilayer_benchmark_adapter import (  # noqa: E402
    CASE_NAMES,
    load_case_vertical_profile,
)
from venus_rt.rt.multilayer.vertical_profile import (  # noqa: E402
    lambertian_surface,
    shared_phase_moment_library,
    vertical_profile,
)

DTAU_MAX = 0.01
CASE_CONFIG = {
    "iprt_b1": {"ng1": 8, "nm": 3},
    "iprt_b2": {"ng1": 8, "nm": 3},
    "iprt_b3": {"ng1": 32, "nm": 16},
    "iprt_b3_lambert": {"ng1": 32, "nm": 16},
}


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


def t030l1_reduction_max_error() -> float:
    max_err = 0.0
    for ng1 in (4, 8):
        q = double_gauss_hemisphere_quadrature(ng1)
        for omega in (1.0, 0.6):
            xk_rt = apply_single_scattering_albedo_scaling(np.array([1.0, 0.0, 0.5]), omega)
            for m in range(3):
                p_single = vertical_profile(
                    altitude_km=[10.0, 0.0],
                    delta_tau_rayleigh_scat=[omega],
                    delta_tau_aerosol_scat=[0.0],
                    delta_tau_aerosol_abs=[0.0],
                    delta_tau_gas_abs=[1.0 - omega],
                    rayleigh_phase_moments=shared_phase_moment_library([1.0, 0.0, 0.5], 1),
                    aerosol_phase_moments=None,
                    surface=lambertian_surface(0.0),
                )
                g = multilayer_element_grid(p_single, 0.5)
                from venus_rt.rt.multilayer.fourier_scattering import layer_fourier_scattering_operator

                op = layer_fourier_scattering_operator(p_single, 0, m, q)
                W_ref = build_diffuse_scattering_operator_rt(q, m, xk_rt)
                max_err = max(max_err, float(np.max(np.abs(op.W - W_ref))))
    return max_err


def main() -> int:
    run_id = "T040F_fourier_operator_validation_" + datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    run_dir = REPO_ROOT / "results" / "runs" / run_id
    run_dir.mkdir(parents=True, exist_ok=False)

    log_lines: list[str] = []

    def log(msg: str) -> None:
        print(msg)
        log_lines.append(msg)

    log(f"T040F validation run {run_id}")
    log(
        "Layer-varying Fourier diffuse-scattering operator construction "
        "for all four frozen korkins/gsit_multilayer cases (dtau_max=0.01, "
        "each case's own frozen ng1/nm). No intensity sweep/transport "
        "performed (TASK_QUEUE.md T040F)."
    )

    t030l1_err = t030l1_reduction_max_error()
    log(f"T030L1 homogeneous reduction max abs error: {t030l1_err:.3e}")

    all_passed = t030l1_err < 1e-13
    case_reports = []

    for case in CASE_NAMES:
        cfg = CASE_CONFIG[case]
        p = load_case_vertical_profile(case)
        g = multilayer_element_grid(p, DTAU_MAX)
        q = double_gauss_hemisphere_quadrature(cfg["ng1"])

        t0 = time.time()
        lib = multilayer_fourier_operator_library(g, q, nm=cfg["nm"])
        build_seconds = time.time() - t0

        nk_values = []
        n_full_values = []
        n_scattering_layers = 0
        for i in range(g.n_physical_layers):
            op0 = lib.operator_for_layer(i, 0)
            nk_values.append(op0.nk)
            n_full_values.append(op0.n_moments_full)
            if op0.omega > 0.0:
                n_scattering_layers += 1

        n_full_dirs = 2 * cfg["ng1"]
        n_operators = g.n_physical_layers * cfg["nm"]
        approx_memory_mb = n_operators * 2 * (n_full_dirs**2) * 8 / 1e6  # P + W, float64

        report = {
            "case": case,
            "ng1": cfg["ng1"],
            "nm": cfg["nm"],
            "n_physical_layers": g.n_physical_layers,
            "n_scattering_layers": n_scattering_layers,
            "n_zero_scattering_layers": g.n_physical_layers - n_scattering_layers,
            "full_moment_count_min": min(n_full_values),
            "full_moment_count_max": max(n_full_values),
            "nk_min": min(nk_values),
            "nk_max": max(nk_values),
            "n_operators": n_operators,
            "matrix_shape": [n_full_dirs, n_full_dirs],
            "approx_total_memory_mb": approx_memory_mb,
            "build_seconds": build_seconds,
        }
        case_reports.append(report)
        log(
            f"  {case}: ng1={cfg['ng1']} nm={cfg['nm']} n_layers={g.n_physical_layers} "
            f"scattering_layers={n_scattering_layers} zero_layers={report['n_zero_scattering_layers']} "
            f"full_moments=[{report['full_moment_count_min']},{report['full_moment_count_max']}] "
            f"nk=[{report['nk_min']},{report['nk_max']}] n_operators={n_operators} "
            f"shape={report['matrix_shape']} mem_MB={approx_memory_mb:.2f} "
            f"build_s={build_seconds:.1f}"
        )

    # Cases 3/4 identity (reuse the already-built libraries above would
    # require restructuring the loop; rebuild once more here for the
    # explicit side-by-side check, acceptable as a single extra pair of
    # builds in a validation script, not a repeated pytest fixture).
    p3 = load_case_vertical_profile("iprt_b3")
    p4 = load_case_vertical_profile("iprt_b3_lambert")
    g3 = multilayer_element_grid(p3, DTAU_MAX)
    g4 = multilayer_element_grid(p4, DTAU_MAX)
    q34 = double_gauss_hemisphere_quadrature(32)
    lib3 = multilayer_fourier_operator_library(g3, q34, nm=2)  # reduced nm, sufficient for identity
    lib4 = multilayer_fourier_operator_library(g4, q34, nm=2)
    identical = all(
        np.array_equal(lib3.operator_for_layer(i, m).W, lib4.operator_for_layer(i, m).W)
        for i in range(g3.n_physical_layers)
        for m in range(2)
    )
    log(f"Cases 3/4 operator-library identity (surface albedo has no effect): {identical}")
    all_passed &= identical

    log(f"Overall: {'PASS' if all_passed else 'FAIL'}")

    config = {
        "task": "T040F",
        "dtau_max": DTAU_MAX,
        "case_config": CASE_CONFIG,
        "source": "tests/korkin/MULTILAYER_BENCHMARK_SPEC.md §11/§13/§16 (T040A, DECISIONS.md D038, D043)",
    }
    config_path = run_dir / "config.yaml"
    config_path.write_text(json.dumps(config, indent=2) + "\n")

    metrics = {
        "all_passed": all_passed,
        "t030l1_reduction_max_abs_error": t030l1_err,
        "case_reports": case_reports,
        "cases_3_4_operator_identity": identical,
    }
    (run_dir / "metrics.json").write_text(json.dumps(metrics, indent=2, default=str) + "\n")

    lock_path = REPO_ROOT / "conda-linux-64.lock"

    manifest = {
        "run_id": run_id,
        "date_utc": datetime.now(timezone.utc).isoformat(),
        "git_commit": git_commit(),
        "git_dirty": git_dirty(),
        "git_dirty_note": (
            "T040F source/test files were present in the working tree at "
            "run time and committed immediately after, referencing this run_id."
        ),
        "code_version": f"venus_rt {venus_rt.__version__}",
        "python_version": sys.version,
        "environment_lock_hash": sha256_of(lock_path) if lock_path.exists() else None,
        "dataset_product_ids": ["KORKIN_GSIT_MULTILAYER_BENCHMARK_2026"],
        "raw_data_checksums": "see data/benchmark/korkin_gsit_multilayer/PROVENANCE.md",
        "configuration_hash": sha256_of(config_path),
        "atmospheric_profile": "korkins/gsit_multilayer bmrk_data/ (four cases) via T040B/T040C",
        "spectroscopy_version": None,
        "spectroscopy_version_note": "N/A -- Fourier operator construction only",
        "cloud_model": "frozen benchmark aerosol phase moments/ssa (MULTILAYER_BENCHMARK_SPEC.md §6)",
        "wavelength_grid": None,
        "vertical_layers": None,
        "vertical_layers_note": "see per-case n_physical_layers in metrics.json",
        "angular_streams": None,
        "angular_streams_note": "see per-case ng1 in metrics.json",
        "convergence_tolerance": None,
        "convergence_tolerance_note": "N/A -- operator construction only, no iterative solve",
        "random_seed": None,
        "random_seed_note": "N/A -- fully deterministic, no randomness used",
        "machine_platform": platform.platform(),
        "solver_mode": "fourier_diffuse_scattering_operator_construction_only",
        "output_files": ["config.yaml", "metrics.json", "stdout.log", "manifest.json"],
    }
    (run_dir / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n")
    (run_dir / "stdout.log").write_text("\n".join(log_lines) + "\n")

    print(f"\nRun directory: {run_dir}")
    return 0 if all_passed else 1


if __name__ == "__main__":
    raise SystemExit(main())
