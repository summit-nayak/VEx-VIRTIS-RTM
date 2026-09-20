#!/usr/bin/env python
"""T040J validation run: complete final-radiance assembly (T040E exact
atmospheric single scattering + T040I Fourier-reconstructed 2+ residual,
benchmark-unit-flux normalized) for all four frozen T040 multilayer
benchmark cases, against the archived MYSTIC reference tables
(TASK_QUEUE.md T040J instruction 25/29).

**DIAGNOSTIC ONLY.** The row-level and aggregate errors this script
computes and records do NOT promote VALIDATION_MATRIX.md V3 -- T040K
owns that formal, independent external-validation decision (this
task's own instructions 25/30). This script does not tune `dtau_max`/
`ng1`/`nm`/`nit`/moment truncation/reference data in response to its
own output (instruction 26).

Usage::

    $HOME/miniforge3/envs/venus-rt/bin/python \\
        experiments/scripts/run_t040j_final_assembly_validation.py

Writes ``results/runs/<run_id>/{manifest.json, config.yaml,
metrics.json, row_results.csv, stdout.log}`` per CLAUDE.md §23.

**Runtime note**: Cases 3/4 (`ng1=32`, `nm=16`, ~72 distinct `mu`
values per case x 16 Fourier orders for the T040I cache, plus operator
construction) take several minutes each. Total runtime: ~15-20 minutes.
"""

from __future__ import annotations

import csv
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
from venus_rt.rt.multilayer.benchmark_adapter import (  # noqa: E402
    CASE_CONFIG,
    DTAU_MAX,
    aggregate_level_errors,
    build_benchmark_case,
    official_two_decimal_format,
    run_benchmark_case,
)
from venus_rt.rt.multilayer.korkin_multilayer_benchmark_adapter import CASE_NAMES  # noqa: E402

NIT = 10
SOURCE_REPORTED = {
    # Case: {level: "max/mean"} -- MULTILAYER_BENCHMARK_SPEC.md §3, README-
    # reported (author-computed) statistics, pre-registered T040A/D038.
    "iprt_b1": {"TOA": (0.05, 0.02), "LOA": (0.24, 0.06), "BOA": (0.05, 0.02)},
    "iprt_b2": {"TOA": (0.03, 0.01), "LOA": (0.09, 0.02), "BOA": (0.05, 0.01)},
    "iprt_b3": {"TOA": (0.05, 0.01), "LOA": (0.27, 0.05), "BOA": (0.39, 0.06)},
    "iprt_b3_lambert": {"TOA": (0.05, 0.01), "LOA": (0.20, 0.03), "BOA": (0.33, 0.05)},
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
    run_id = "T040J_final_assembly_validation_" + datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    run_dir = REPO_ROOT / "results" / "runs" / run_id
    run_dir.mkdir(parents=True, exist_ok=False)

    log_lines: list[str] = []

    def log(msg: str) -> None:
        print(msg)
        log_lines.append(msg)

    log(f"T040J validation run {run_id}")
    log(
        "Final multilayer radiance assembly (T040E exact atmospheric single "
        "+ T040I Fourier 2+ residual, unit-flux normalized), all four frozen "
        "korkins/gsit_multilayer cases. DIAGNOSTIC ONLY -- does not promote "
        "VALIDATION_MATRIX.md V3 (TASK_QUEUE.md T040J, DECISIONS.md D047)."
    )

    all_row_results = []
    case_reports = []
    all_finite = True
    all_deterministic = True

    for case in CASE_NAMES:
        cfg = CASE_CONFIG[case]
        t0 = time.time()
        bc = build_benchmark_case(case, dtau_max=DTAU_MAX, nit=NIT)
        results1 = run_benchmark_case(bc)
        results2 = run_benchmark_case(bc)
        build_seconds = time.time() - t0

        case_finite = all(np.isfinite(r.i_unit_flux) and np.isfinite(r.relative_error_percent) for r in results1)
        case_deterministic = all(
            r1.i_unit_flux == r2.i_unit_flux for r1, r2 in zip(results1, results2)
        )
        all_finite &= case_finite
        all_deterministic &= case_deterministic
        all_row_results.extend(results1)

        level_reports = {}
        for level in ("TOA", "LOA", "BOA", "LOA_UP", "LOA_DOWN"):
            agg = aggregate_level_errors(results1, case, level)
            formatted_max = official_two_decimal_format(agg.max_relative_error_percent)
            formatted_mean = official_two_decimal_format(agg.mean_relative_error_percent)
            entry = {
                "count": agg.count,
                "max_relative_error_percent": agg.max_relative_error_percent,
                "mean_relative_error_percent": agg.mean_relative_error_percent,
                "max_formatted": formatted_max,
                "mean_formatted": formatted_mean,
                "worst_row_index": agg.worst_row_index,
                "worst_aza_deg": agg.worst_aza_deg,
                "worst_vza_deg": agg.worst_vza_deg,
            }
            if level in SOURCE_REPORTED[case]:
                src_max, src_mean = SOURCE_REPORTED[case][level]
                entry["source_reported_max"] = f"{src_max:.2f}"
                entry["source_reported_mean"] = f"{src_mean:.2f}"
                entry["matches_source_max"] = formatted_max == f"{src_max:.2f}"
                entry["matches_source_mean"] = formatted_mean == f"{src_mean:.2f}"
            level_reports[level] = entry
            log(
                f"  {case} {level}: n={agg.count} max={formatted_max}% mean={formatted_mean}% "
                f"worst_row={agg.worst_row_index}"
                + (
                    f" (source: {SOURCE_REPORTED[case][level][0]:.2f}/{SOURCE_REPORTED[case][level][1]:.2f})"
                    if level in SOURCE_REPORTED[case]
                    else ""
                )
            )

        case_reports.append(
            {
                "case": case,
                "ng1": cfg["ng1"],
                "nm": cfg["nm"],
                "sza": cfg["sza"],
                "n_elements": bc.grid.n_elements,
                "n_rows": len(results1),
                "finite": case_finite,
                "deterministic": case_deterministic,
                "build_and_run_seconds": build_seconds,
                "levels": level_reports,
            }
        )
        log(f"  {case}: {len(results1)} rows, finite={case_finite}, deterministic={case_deterministic}, "
            f"time={build_seconds:.1f}s")

    log(f"Overall: finite={all_finite}, deterministic={all_deterministic}")
    log(
        "DIAGNOSTIC ONLY -- these errors do NOT promote VALIDATION_MATRIX.md V3. "
        "T040K owns the formal external-validation decision."
    )

    config = {
        "task": "T040J",
        "dtau_max": DTAU_MAX,
        "nit": NIT,
        "case_config": CASE_CONFIG,
        "source": "tests/korkin/MULTILAYER_BENCHMARK_SPEC.md §3/§29 (T040A/D038); DECISIONS.md D047",
    }
    config_path = run_dir / "config.yaml"
    config_path.write_text(json.dumps(config, indent=2) + "\n")

    metrics = {
        "all_finite": all_finite,
        "all_deterministic": all_deterministic,
        "diagnostic_only_not_a_v3_promotion": True,
        "case_reports": case_reports,
    }
    (run_dir / "metrics.json").write_text(json.dumps(metrics, indent=2, default=str) + "\n")

    csv_path = run_dir / "row_results.csv"
    with csv_path.open("w", newline="") as f:
        writer = csv.writer(f)
        writer.writerow(
            [
                "case", "level", "index", "sza_deg", "aza_deg", "vza_deg", "mu", "mu0",
                "reference_intensity", "i_single", "i_2plus", "i_internal", "i_unit_flux",
                "abs_diff", "relative_error_percent",
            ]
        )
        for r in all_row_results:
            writer.writerow(
                [
                    r.case, r.level, r.index, r.sza_deg, r.aza_deg, r.vza_deg, r.mu, r.mu0,
                    r.reference_intensity, r.i_single, r.i_2plus, r.i_internal, r.i_unit_flux,
                    r.abs_diff, r.relative_error_percent,
                ]
            )

    lock_path = REPO_ROOT / "conda-linux-64.lock"

    manifest = {
        "run_id": run_id,
        "date_utc": datetime.now(timezone.utc).isoformat(),
        "git_commit": git_commit(),
        "git_dirty": git_dirty(),
        "git_dirty_note": (
            "T040J source/test files were present in the working tree at "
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
        "spectroscopy_version_note": "N/A -- scalar RT benchmark reproduction, not spectroscopy",
        "cloud_model": "frozen benchmark aerosol phase moments/ssa (MULTILAYER_BENCHMARK_SPEC.md §6)",
        "wavelength_grid": None,
        "vertical_layers": None,
        "vertical_layers_note": "see per-case n_elements in metrics.json",
        "angular_streams": None,
        "angular_streams_note": "see per-case ng1 in case_config",
        "convergence_tolerance": None,
        "convergence_tolerance_note": "N/A -- frozen nit=10, no adaptive convergence check",
        "random_seed": None,
        "random_seed_note": "N/A -- fully deterministic, no randomness used",
        "machine_platform": platform.platform(),
        "solver_mode": "multilayer_final_radiance_assembly_diagnostic_only",
        "output_files": ["config.yaml", "metrics.json", "row_results.csv", "stdout.log", "manifest.json"],
        "important_note": (
            "DIAGNOSTIC ONLY. This run's own error statistics, even if they exactly "
            "reproduce the source-reported values, do NOT promote VALIDATION_MATRIX.md "
            "V3 to PASS -- T040K performs the formal, independent external-validation "
            "gate (TASK_QUEUE.md T040J instructions 25/30)."
        ),
    }
    (run_dir / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n")
    (run_dir / "stdout.log").write_text("\n".join(log_lines) + "\n")

    print(f"\nRun directory: {run_dir}")
    return 0 if (all_finite and all_deterministic) else 1


if __name__ == "__main__":
    raise SystemExit(main())
