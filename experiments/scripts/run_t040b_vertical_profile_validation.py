#!/usr/bin/env python
"""T040B validation run: vertical-profile data-model ingestion of all
four frozen T040 multilayer benchmark cases (TASK_QUEUE.md T040B
instruction 17, `tests/korkin/MULTILAYER_BENCHMARK_SPEC.md`).

**Representation and invariants only -- no RT solution is computed.**
This script instantiates each of the four official
`korkins/gsit_multilayer` cases as a `VerticalProfile`
(`venus_rt.rt.multilayer.korkin_multilayer_benchmark_adapter`), checks
the structural/physical invariants this task's own instruction 17
requires, and reports the resulting per-component and total optical-
depth sums computed from the actual frozen inputs (not hard-coded in
advance).

Usage::

    $HOME/miniforge3/envs/venus-rt/bin/python \\
        experiments/scripts/run_t040b_vertical_profile_validation.py

Writes ``results/runs/<run_id>/{manifest.json, config.yaml, metrics.json,
stdout.log}`` per CLAUDE.md §23.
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
from venus_rt.rt.multilayer.korkin_multilayer_benchmark_adapter import (  # noqa: E402
    CASE_NAMES,
    DEFAULT_DATA_ROOT,
    load_case_vertical_profile,
)

N_LEVELS = 31
N_LAYERS = 30
IX_HKM_1KM = 29
EXPECTED_SURFACE_ALBEDO = {
    "iprt_b1": 0.0,
    "iprt_b2": 0.0,
    "iprt_b3": 0.0,
    "iprt_b3_lambert": 0.3,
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


def main() -> int:
    run_id = "T040B_vertical_profile_validation_" + datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    run_dir = REPO_ROOT / "results" / "runs" / run_id
    run_dir.mkdir(parents=True, exist_ok=False)

    log_lines: list[str] = []

    def log(msg: str) -> None:
        print(msg)
        log_lines.append(msg)

    log(f"T040B validation run {run_id}")
    log(
        "Ingests all four frozen korkins/gsit_multilayer cases as "
        "VerticalProfile instances (venus_rt.rt.multilayer). No RT "
        "solution computed -- representation/invariant checks only "
        "(TASK_QUEUE.md T040B instruction 17)."
    )

    all_passed = True
    case_reports = []

    for case in CASE_NAMES:
        p = load_case_vertical_profile(case)

        checks = {
            "n_levels_31": p.n_levels == N_LEVELS,
            "n_layers_30": p.n_layers == N_LAYERS,
            "altitude_toa_30km": float(p.altitude_km[0]) == 30.0,
            "altitude_boa_0km": float(p.altitude_km[-1]) == 0.0,
            "altitude_strictly_decreasing": bool(np.all(np.diff(p.altitude_km) < 0.0)),
            "1km_level_index_is_29": p.level_index_for_altitude(1.0) == IX_HKM_1KM,
            "tau_total_equals_sum_layer_extinctions": abs(
                p.tau_total - float(np.sum(p.delta_tau_ext))
            )
            < 1e-12,
            "no_nans": bool(np.all(np.isfinite(p.delta_tau_ext)) and np.all(np.isfinite(p.single_scattering_albedo))),
            "ssa_physical": bool(np.all(p.single_scattering_albedo >= 0.0) and np.all(p.single_scattering_albedo <= 1.0)),
            "surface_albedo_matches_spec": p.surface.albedo == EXPECTED_SURFACE_ALBEDO[case],
        }
        passed = all(checks.values())
        all_passed &= passed

        report = {
            "case": case,
            "n_levels": p.n_levels,
            "n_layers": p.n_layers,
            "surface_albedo": p.surface.albedo,
            "sum_delta_tau_rayleigh_scat": float(np.sum(p.delta_tau_rayleigh_scat)),
            "sum_delta_tau_aerosol_scat": float(np.sum(p.delta_tau_aerosol_scat)),
            "sum_delta_tau_aerosol_abs": float(np.sum(p.delta_tau_aerosol_abs)),
            "sum_delta_tau_gas_abs": float(np.sum(p.delta_tau_gas_abs)),
            "tau_total": p.tau_total,
            "ssa_min": float(np.min(p.single_scattering_albedo)),
            "ssa_max": float(np.max(p.single_scattering_albedo)),
            "checks": checks,
            "passed": passed,
        }
        case_reports.append(report)

        log(
            f"  {case}: n_levels={p.n_levels} n_layers={p.n_layers} "
            f"surface_albedo={p.surface.albedo} "
            f"sum(rayleigh_scat)={report['sum_delta_tau_rayleigh_scat']:.12g} "
            f"sum(aerosol_scat)={report['sum_delta_tau_aerosol_scat']:.12g} "
            f"sum(aerosol_abs)={report['sum_delta_tau_aerosol_abs']:.12g} "
            f"sum(gas_abs)={report['sum_delta_tau_gas_abs']:.12g} "
            f"tau_total={report['tau_total']:.12g} "
            f"ssa=[{report['ssa_min']:.6g},{report['ssa_max']:.6g}] "
            f"{'PASS' if passed else 'FAIL'}"
        )

    log(f"Overall: {'PASS' if all_passed else 'FAIL'}")

    config = {
        "task": "T040B",
        "cases_tested": list(CASE_NAMES),
        "data_root": str(DEFAULT_DATA_ROOT),
        "source": "tests/korkin/MULTILAYER_BENCHMARK_SPEC.md (T040A, DECISIONS.md D038)",
    }
    config_path = run_dir / "config.yaml"
    config_path.write_text(json.dumps(config, indent=2) + "\n")

    metrics = {
        "all_passed": all_passed,
        "case_reports": case_reports,
    }
    (run_dir / "metrics.json").write_text(json.dumps(metrics, indent=2, default=str) + "\n")

    lock_path = REPO_ROOT / "conda-linux-64.lock"

    manifest = {
        "run_id": run_id,
        "date_utc": datetime.now(timezone.utc).isoformat(),
        "git_commit": git_commit(),
        "git_dirty": git_dirty(),
        "git_dirty_note": (
            "T040B source/test files were present in the working tree at "
            "run time and committed immediately after, referencing this "
            "run_id."
        ),
        "code_version": f"venus_rt {venus_rt.__version__}",
        "python_version": sys.version,
        "environment_lock_hash": sha256_of(lock_path) if lock_path.exists() else None,
        "dataset_product_ids": ["KORKIN_GSIT_MULTILAYER_BENCHMARK_2026"],
        "raw_data_checksums": "see data/benchmark/korkin_gsit_multilayer/PROVENANCE.md",
        "configuration_hash": sha256_of(config_path),
        "atmospheric_profile": "korkins/gsit_multilayer bmrk_data/ (four cases, T040A/D038)",
        "spectroscopy_version": None,
        "spectroscopy_version_note": "N/A -- benchmark line-by-line spectroscopy not used, aerosol/Rayleigh phase moments only",
        "cloud_model": "frozen benchmark aerosol single-scattering albedo/phase moments (MULTILAYER_BENCHMARK_SPEC.md §6)",
        "wavelength_grid": None,
        "wavelength_grid_note": "N/A -- wavelength UNRESOLVED for this benchmark, MULTILAYER_BENCHMARK_SPEC.md §22 EVIDENCE REQUIRED",
        "vertical_layers": N_LAYERS,
        "angular_streams": None,
        "angular_streams_note": "N/A -- no angular quadrature used by this data-model-only task",
        "convergence_tolerance": None,
        "convergence_tolerance_note": "N/A -- no iterative solve in this task",
        "random_seed": None,
        "random_seed_note": "N/A -- fully deterministic, no randomness used",
        "machine_platform": platform.platform(),
        "solver_mode": "vertical_profile_data_model_ingestion_only",
        "output_files": ["config.yaml", "metrics.json", "stdout.log", "manifest.json"],
    }
    (run_dir / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n")
    (run_dir / "stdout.log").write_text("\n".join(log_lines) + "\n")

    print(f"\nRun directory: {run_dir}")
    return 0 if all_passed else 1


if __name__ == "__main__":
    raise SystemExit(main())
