#!/usr/bin/env python
"""T040C validation run: physical-layer -> element-layer optical-depth
splitting for all four frozen T040 multilayer benchmark cases
(TASK_QUEUE.md T040C instructions 13/14,
`tests/korkin/MULTILAYER_BENCHMARK_SPEC.md` §8/§9).

**Geometric/data transformation only -- no RT solution is computed.**
Uses the frozen benchmark `dtau_max = 0.01`. Computes (never hard-codes
in advance) the total element count, min/max positive element
`delta_tau`, split-count range, 1km element-boundary index, and total
optical depth before/after splitting for each case, and checks the
LOA=1km hard invariant and the T030E single-layer reduction.

Usage::

    $HOME/miniforge3/envs/venus-rt/bin/python \\
        experiments/scripts/run_t040c_element_grid_validation.py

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
from venus_rt.rt.korkin_single_layer.optical_depth_grid import element_layer_grid  # noqa: E402
from venus_rt.rt.multilayer.element_grid import multilayer_element_grid  # noqa: E402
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
IX_HKM_1KM = 29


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
    run_id = "T040C_element_grid_validation_" + datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    run_dir = REPO_ROOT / "results" / "runs" / run_id
    run_dir.mkdir(parents=True, exist_ok=False)

    log_lines: list[str] = []

    def log(msg: str) -> None:
        print(msg)
        log_lines.append(msg)

    log(f"T040C validation run {run_id}")
    log(
        "Splits all four frozen korkins/gsit_multilayer cases' "
        "VerticalProfile into an element grid (dtau_max=0.01, "
        "MULTILAYER_BENCHMARK_SPEC.md §8). No RT solution computed -- "
        "geometric/data transformation only (TASK_QUEUE.md T040C)."
    )

    all_passed = True
    case_reports = []

    for case in CASE_NAMES:
        p = load_case_vertical_profile(case)
        g = multilayer_element_grid(p, DTAU_MAX)

        level = p.level_index_for_altitude(1.0)
        elem_idx = g.element_boundary_index_for_physical_level(level)

        positive = g.element_delta_tau_ext[g.element_delta_tau_ext > 0.0]

        checks = {
            "loa_1km_physical_level_is_29": level == IX_HKM_1KM,
            "loa_1km_element_boundary_tau_matches_physical": bool(
                g.tau_element_boundary[elem_idx] == p.tau_level[level]
            ),
            "every_element_at_most_dtau_max": bool(np.all(g.element_delta_tau_ext <= DTAU_MAX + 1e-12)),
            "tau_boundary_starts_at_zero": g.tau_element_boundary[0] == 0.0,
            "tau_boundary_ends_at_tau_total": g.tau_element_boundary[-1] == p.tau_total,
            "sum_element_ext_equals_tau_total": abs(float(np.sum(g.element_delta_tau_ext)) - p.tau_total) < 1e-10,
        }
        passed = all(checks.values())
        all_passed &= passed

        report = {
            "case": case,
            "n_physical_layers": g.n_physical_layers,
            "n_elements": g.n_elements,
            "min_positive_element_delta_tau": float(positive.min()),
            "max_element_delta_tau": float(g.element_delta_tau_ext.max()),
            "n_i_min": int(g.n_elements_by_physical_layer.min()),
            "n_i_max": int(g.n_elements_by_physical_layer.max()),
            "loa_1km_physical_level_index": int(level),
            "loa_1km_element_boundary_index": int(elem_idx),
            "tau_total_before": p.tau_total,
            "tau_total_after": float(g.tau_element_boundary[-1]),
            "checks": checks,
            "passed": passed,
        }
        case_reports.append(report)

        log(
            f"  {case}: n_elements={g.n_elements} "
            f"min_dtau={report['min_positive_element_delta_tau']:.12g} "
            f"max_dtau={report['max_element_delta_tau']:.12g} "
            f"n_i=[{report['n_i_min']},{report['n_i_max']}] "
            f"1km_level={level} 1km_elem_idx={elem_idx} "
            f"tau_before={report['tau_total_before']:.12g} "
            f"tau_after={report['tau_total_after']:.12g} "
            f"{'PASS' if passed else 'FAIL'}"
        )

    # Cases 3/4 identical-mapping check.
    p3 = load_case_vertical_profile("iprt_b3")
    p4 = load_case_vertical_profile("iprt_b3_lambert")
    g3 = multilayer_element_grid(p3, DTAU_MAX)
    g4 = multilayer_element_grid(p4, DTAU_MAX)
    cases34_identical = bool(
        np.array_equal(g3.n_elements_by_physical_layer, g4.n_elements_by_physical_layer)
        and np.array_equal(g3.element_parent_layer, g4.element_parent_layer)
        and np.array_equal(g3.tau_element_boundary, g4.tau_element_boundary)
    )
    all_passed &= cases34_identical
    log(f"Cases 3/4 identical split mapping: {cases34_identical}")

    # T030E single-layer reduction check.
    p_single = vertical_profile(
        altitude_km=[30.0, 0.0],
        delta_tau_rayleigh_scat=[1.0],
        delta_tau_aerosol_scat=[0.0],
        delta_tau_aerosol_abs=[0.0],
        delta_tau_gas_abs=[0.0],
        rayleigh_phase_moments=shared_phase_moment_library([1.0, 0.0, 0.5], 1),
        aerosol_phase_moments=None,
        surface=lambertian_surface(0.0),
    )
    g_single = multilayer_element_grid(p_single, DTAU_MAX)
    g_t030e = element_layer_grid(1.0, 100)
    reduction_ok = bool(
        g_single.n_elements == 100
        and np.array_equal(g_single.tau_element_boundary, g_t030e.tau_boundaries)
        and np.array_equal(g_single.element_delta_tau_ext, g_t030e.layer_thickness)
    )
    all_passed &= reduction_ok
    log(f"T030E single-layer reduction check (tau0=1, dtau_max=0.01 -> 100 elements): {reduction_ok}")

    log(f"Overall: {'PASS' if all_passed else 'FAIL'}")

    config = {
        "task": "T040C",
        "cases_tested": list(CASE_NAMES),
        "dtau_max": DTAU_MAX,
        "source": "tests/korkin/MULTILAYER_BENCHMARK_SPEC.md §8/§9 (T040A, DECISIONS.md D038)",
    }
    config_path = run_dir / "config.yaml"
    config_path.write_text(json.dumps(config, indent=2) + "\n")

    metrics = {
        "all_passed": all_passed,
        "case_reports": case_reports,
        "cases_3_4_identical_mapping": cases34_identical,
        "t030e_single_layer_reduction_ok": reduction_ok,
    }
    (run_dir / "metrics.json").write_text(json.dumps(metrics, indent=2, default=str) + "\n")

    lock_path = REPO_ROOT / "conda-linux-64.lock"

    manifest = {
        "run_id": run_id,
        "date_utc": datetime.now(timezone.utc).isoformat(),
        "git_commit": git_commit(),
        "git_dirty": git_dirty(),
        "git_dirty_note": (
            "T040C source/test files were present in the working tree at "
            "run time and committed immediately after, referencing this run_id."
        ),
        "code_version": f"venus_rt {venus_rt.__version__}",
        "python_version": sys.version,
        "environment_lock_hash": sha256_of(lock_path) if lock_path.exists() else None,
        "dataset_product_ids": ["KORKIN_GSIT_MULTILAYER_BENCHMARK_2026"],
        "raw_data_checksums": "see data/benchmark/korkin_gsit_multilayer/PROVENANCE.md",
        "configuration_hash": sha256_of(config_path),
        "atmospheric_profile": "korkins/gsit_multilayer bmrk_data/ (four cases, T040A/D038) via T040B VerticalProfile",
        "spectroscopy_version": None,
        "spectroscopy_version_note": "N/A -- element-splitting geometry only",
        "cloud_model": None,
        "cloud_model_note": "N/A -- geometric split, no scattering solution computed",
        "wavelength_grid": None,
        "vertical_layers": None,
        "vertical_layers_note": "see per-case n_elements in metrics.json (varies by case, dtau_max=0.01)",
        "angular_streams": None,
        "angular_streams_note": "N/A -- no angular quadrature used by this data-transformation-only task",
        "convergence_tolerance": None,
        "convergence_tolerance_note": "N/A -- no iterative solve in this task",
        "random_seed": None,
        "random_seed_note": "N/A -- fully deterministic, no randomness used",
        "machine_platform": platform.platform(),
        "solver_mode": "element_grid_splitting_only",
        "output_files": ["config.yaml", "metrics.json", "stdout.log", "manifest.json"],
    }
    (run_dir / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n")
    (run_dir / "stdout.log").write_text("\n".join(log_lines) + "\n")

    print(f"\nRun directory: {run_dir}")
    return 0 if all_passed else 1


if __name__ == "__main__":
    raise SystemExit(main())
