#!/usr/bin/env python
"""Step 89: published-GSIT `m=0` surface warm-start benchmark
revalidation (TASK_QUEUE.md Step 89, DECISIONS.md D036 root cause /
D037 fix).

**THIS IS A VALIDATION RUN, NOT A TUNING RUN.** It re-runs the complete,
already-corrected T030C-M pipeline (the ONLY change since T030N/D032 is
`gauss_seidel_iteration.py`'s own iteration-0 initial-state construction
-- T030L2/`fourier_single_scattering.py` and every other T030 module are
UNCHANGED, confirmed by `git diff` before this script was written) against
the two frozen benchmark cases, using the CORRECTED validation-semantics
criterion established by D034 (`"%.2f"`-reproduction of the source's own
reported statistic, not a literal `<=` threshold) applied to the
PUBLISHED CPC Table 3 target (D035's own correction: production's
all-moment implementation is validated against Table 3, not the
current-repo README numbers). It never alters `ng1`/`nlr`/`nit`/`nm`/
phase moments/benchmark geometry/reference data/the error formula.

It additionally performs a row-level comparison against the SAME
ephemeral, non-vendored, all-moment upstream oracle already used for
D035/D036 (`korkins/gsit` @ commit
`f375e83fdb982b4ff0b23053e76ace2887cc0c14`, all-moment single-line
patch `nk=len(xk)`), whose raw `Itoa`/`Iboa` output was captured this
project's D035/D036 session into an isolated scratch workspace OUTSIDE
this repository (`upstream_gsit_allmoment_perm/capture_output.npz`,
never vendored, read here only if present -- this script degrades
gracefully, recording the section as unavailable, in any environment
without that scratch workspace, e.g. a future fresh session).

Usage::

    $HOME/miniforge3/envs/venus-rt/bin/python \\
        experiments/scripts/run_step89_gsit_surface_warmstart_benchmark.py
"""

from __future__ import annotations

import csv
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
from venus_rt.rt.korkin_single_layer.benchmark_adapter import (  # noqa: E402
    aggregate_hemisphere_errors,
    official_two_decimal_format,
    parse_reference_table,
    reproduces_reported_two_decimal_statistic,
    run_benchmark_case,
)
from venus_rt.rt.korkin_single_layer.optical_depth_grid import element_layer_grid  # noqa: E402
from venus_rt.rt.korkin_single_layer.phase_moment_scaling import apply_single_scattering_albedo_scaling  # noqa: E402
from venus_rt.rt.korkin_single_layer.quadrature import double_gauss_hemisphere_quadrature  # noqa: E402

EXPECTED_SHA256 = "e3fe4f75178369fe0e9634047411de6750f7138cd9e38590178d5d0aff6ff47d"
REFERENCE_TABLE_PATH = REPO_ROOT / "data" / "benchmark" / "korkin_gsit" / "test_gsit_Rayleigh_Aerosol_srf.txt"
BENCHMARK_CONFIG_PATH = REPO_ROOT / "experiments" / "configs" / "t030_korkin_single_layer_benchmark.yaml"

UPSTREAM_GIT_COMMIT = "f375e83fdb982b4ff0b23053e76ace2887cc0c14"
UPSTREAM_ORACLE_NPZ = Path(
    "/tmp/claude-1000/-home-summit-nayak-venus-rt/fa2793bf-67d5-4900-b595-6086d7c72f44/scratchpad/"
    "b008_oracle/upstream_gsit_allmoment_perm/capture_output.npz"
)

# SUPERSEDED literal-threshold interpretation (D031-D033), preserved
# unmodified for audit continuity only -- NOT the pass criterion used
# by this script (D034/D035's corrected criterion is; see below).
FROZEN_GATES_SUPERSEDED = {
    "rayleigh": {"toa_max": 0.02, "toa_mean": 0.02, "boa_max": 0.02, "boa_mean": 0.02},
    "aerosol": {"toa_max": 0.10, "toa_mean": 0.07, "boa_max": 0.12, "boa_mean": 0.06},
}

# Step 89 instruction 10's own PRIMARY VALIDATION TARGET: the published
# CPC Table 3 aggregate statistics (D035's own correction -- this is
# the mathematically matching target for an UNTRUNCATED, all-moment
# algorithm, not the current-repo README's 16-moment-truncated
# numbers). Compared via the corrected `"%.2f"`-reproduction criterion
# (D034), never as a literal `<=` threshold.
CPC_TABLE3_TARGETS = {
    "rayleigh": {"toa_max": "0.02", "toa_mean": "0.02", "boa_max": "0.02", "boa_mean": "0.02"},
    "aerosol": {"toa_max": "0.09", "toa_mean": "0.06", "boa_max": "0.12", "boa_mean": "0.06"},
}


def sha256_of(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def sha256_of_file(path: Path) -> str:
    return "sha256:" + hashlib.sha256(path.read_bytes()).hexdigest()


def git_commit():
    try:
        return subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=REPO_ROOT, text=True).strip()
    except Exception:
        return None


def git_dirty():
    try:
        out = subprocess.check_output(["git", "status", "--porcelain"], cwd=REPO_ROOT, text=True)
        return bool(out.strip())
    except Exception:
        return None


def run_full_benchmark(bench_config, rows):
    common = bench_config["common_parameters"]
    ng1, nlr, tau0 = common["gauss_nodes_per_hemisphere"], common["n_element_layers"], common["total_optical_depth_tau0"]
    omega0, sza, nit = common["single_scattering_albedo"], common["solar_zenith_angle_deg"], common["gauss_seidel_iterations"]
    mu0 = float(np.cos(np.radians(sza)))
    q = double_gauss_hemisphere_quadrature(ng1)
    grid = element_layer_grid(tau0, nlr)
    case_a, case_b = bench_config["case_A_rayleigh"], bench_config["case_B_aerosol_lambertian_surface"]
    xk_rt_rayleigh = apply_single_scattering_albedo_scaling(case_a["phase_function_moments_xk"], omega0)
    xk_rt_aerosol = apply_single_scattering_albedo_scaling(case_b["phase_function_moments_xk"], omega0)
    results = {
        "rayleigh": run_benchmark_case("rayleigh", rows, "rayleigh_ref", q, grid, mu0, xk_rt_rayleigh,
                                        case_a["surface_albedo"], case_a["n_fourier_moments"], nit),
        "aerosol": run_benchmark_case("aerosol", rows, "aerosol_ref", q, grid, mu0, xk_rt_aerosol,
                                       case_b["surface_albedo"], case_b["n_fourier_moments"], nit),
    }
    return results, {"tau0": tau0, "nit": nit}


def row_level_oracle_comparison(row_results_aerosol, log):
    """This task's instruction 11: row-by-row comparison against the
    all-moment upstream oracle's own raw `Itoa`/`Iboa`, if the isolated
    scratch workspace (outside this repository, never vendored) is
    still present in this environment. Degrades gracefully otherwise."""
    if not UPSTREAM_ORACLE_NPZ.exists():
        log(f"  Upstream oracle capture not found at {UPSTREAM_ORACLE_NPZ} -- section skipped (not required to run in a fresh environment).")
        return {"available": False, "path": str(UPSTREAM_ORACLE_NPZ)}

    oracle = np.load(UPSTREAM_ORACLE_NPZ)
    if int(oracle["nk"]) != 36 or int(oracle["ng1"]) != 8 or int(oracle["nlr"]) != 100 or int(oracle["nit"]) != 10:
        log("  Upstream oracle capture parameters do not match the frozen benchmark configuration -- section skipped.")
        return {"available": False, "reason": "parameter_mismatch"}

    Itoa, Iboa = oracle["Itoa"], oracle["Iboa"]
    muup, azd = oracle["muup"], oracle["azd"]
    by_key = {(round(r.mu, 6), round(r.aza_deg, 6)): r for r in row_results_aerosol}
    diffs = []
    for imu, mu in enumerate(muup):
        for iaz, az in enumerate(azd):
            key_toa = (round(float(mu), 6), round(float(az), 6))
            key_boa = (round(float(-mu), 6), round(float(az), 6))
            if key_toa in by_key:
                r = by_key[key_toa]
                up_val = float(Itoa[imu, iaz])
                diffs.append({"hemisphere": "TOA", "mu": key_toa[0], "aza_deg": key_toa[1],
                              "ours": r.i_unit_flux, "upstream": up_val, "abs_delta": r.i_unit_flux - up_val,
                              "rel_delta_percent": (r.i_unit_flux - up_val) / abs(up_val) * 100.0})
            if key_boa in by_key:
                r = by_key[key_boa]
                up_val = float(Iboa[imu, iaz])
                diffs.append({"hemisphere": "BOA", "mu": key_boa[0], "aza_deg": key_boa[1],
                              "ours": r.i_unit_flux, "upstream": up_val, "abs_delta": r.i_unit_flux - up_val,
                              "rel_delta_percent": (r.i_unit_flux - up_val) / abs(up_val) * 100.0})

    abs_deltas = np.array([abs(d["abs_delta"]) for d in diffs])
    rel_deltas = np.array([d["rel_delta_percent"] for d in diffs])
    signed_deltas = np.array([d["abs_delta"] for d in diffs])
    rms = float(np.sqrt(np.mean(signed_deltas**2)))
    worst_idx = int(np.argmax(abs_deltas))
    summary = {
        "available": True,
        "upstream_git_commit": UPSTREAM_GIT_COMMIT,
        "n_rows_compared": len(diffs),
        "max_abs_delta": float(abs_deltas.max()),
        "max_rel_delta_percent": float(np.max(np.abs(rel_deltas))),
        "rms_abs_delta": rms,
        "mean_signed_delta": float(np.mean(signed_deltas)),
        "worst_row": diffs[worst_idx],
    }
    log(f"  n_rows_compared={summary['n_rows_compared']}")
    log(f"  max |abs_delta| = {summary['max_abs_delta']:.3e}")
    log(f"  max |rel_delta_percent| = {summary['max_rel_delta_percent']:.5f}%")
    log(f"  RMS abs_delta = {summary['rms_abs_delta']:.3e}")
    log(f"  mean signed delta = {summary['mean_signed_delta']:.3e}")
    log(f"  worst row: {summary['worst_row']}")
    return summary


def main() -> int:
    run_id = "Step89_gsit_surface_warmstart_benchmark_" + datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    run_dir = REPO_ROOT / "results" / "runs" / run_id
    run_dir.mkdir(parents=True, exist_ok=False)
    log_lines = []

    def log(msg=""):
        print(msg)
        log_lines.append(msg)

    log(f"Step 89 GSIT surface warm-start benchmark revalidation, run {run_id}")
    log("VALIDATION RUN -- no solver parameter altered by this script; the only production change since T030N/D032")
    log("is gauss_seidel_iteration.py's own m=0 iteration-0 initial-state construction (D036 root cause / D037 fix).")

    log("")
    log("Step 1: reverify frozen inputs")
    actual_sha = sha256_of(REFERENCE_TABLE_PATH)
    sha_ok = actual_sha == EXPECTED_SHA256
    log(f"  reference table SHA-256: {actual_sha} (expected {EXPECTED_SHA256}, match={sha_ok})")
    if not sha_ok:
        log("STOP -- reference table SHA-256 mismatch. HUMAN REVIEW REQUIRED -- RAW DATA INTEGRITY.")
        (run_dir / "stdout.log").write_text("\n".join(log_lines) + "\n")
        return 3

    commit, dirty = git_commit(), git_dirty()
    log(f"  git HEAD: {commit}, dirty={dirty}")

    bench_config = json.loads(BENCHMARK_CONFIG_PATH.read_text())
    rows = parse_reference_table(REFERENCE_TABLE_PATH)
    log(f"  parsed {len(rows)} rows (expected 80)")

    log("")
    log("Step 2: run full benchmark (both cases, all Fourier orders, all 80 rows) from FRESH state -- run 1 of 2")
    results_1, meta = run_full_benchmark(bench_config, rows)
    log("  run 2 of 2 (independent fresh state, reproducibility check)")
    results_2, _ = run_full_benchmark(bench_config, rows)
    deterministic = all(
        np.array_equal(
            np.array([r.i_unit_flux for r in results_1[case]]),
            np.array([r.i_unit_flux for r in results_2[case]]),
        )
        for case in ("rayleigh", "aerosol")
    )
    log(f"  deterministic (bitwise-identical) across the two independent runs: {deterministic}")
    row_results = results_1

    log("")
    log("Step 3: aggregate hemisphere statistics")
    aggregates = {}
    for case in ("rayleigh", "aerosol"):
        aggregates[case] = {}
        for hemi in ("TOA", "BOA"):
            agg = aggregate_hemisphere_errors(row_results[case], case, hemi)
            aggregates[case][hemi] = agg
            log(f"  {case} {hemi}: n={agg.count}, max={agg.max_relative_error_percent:.5f}%, mean={agg.mean_relative_error_percent:.5f}%")

    log("")
    log("Step 4: CORRECTED criterion (D034) against PUBLISHED CPC Table 3 (D035's corrected target, instruction 10)")
    metric_map = [
        ("toa_max", "TOA", "max_relative_error_percent"),
        ("toa_mean", "TOA", "mean_relative_error_percent"),
        ("boa_max", "BOA", "max_relative_error_percent"),
        ("boa_mean", "BOA", "mean_relative_error_percent"),
    ]
    cpc_results = {}
    for case in ("rayleigh", "aerosol"):
        cpc_results[case] = {}
        for metric_key, hemi, stat in metric_map:
            observed = getattr(aggregates[case][hemi], stat)
            reported = CPC_TABLE3_TARGETS[case][metric_key]
            formatted = official_two_decimal_format(observed)
            matches = reproduces_reported_two_decimal_statistic(observed, reported)
            cpc_results[case][metric_key] = {"observed_raw": observed, "observed_formatted": formatted, "cpc_table3_reported": reported, "matches": matches}
            log(f"  {case} {metric_key}: observed={observed:.5f}% -> \"{formatted}\", CPC Table 3=\"{reported}\", {'MATCH' if matches else 'MISMATCH'}")
    all_8_match = all(cpc_results[case][k]["matches"] for case in cpc_results for k in cpc_results[case])
    log(f"  ALL 8 PUBLISHED CPC TABLE 3 AGGREGATE STATISTICS MATCH: {all_8_match}")

    log("")
    log("Step 5 (audit continuity only, NOT the pass criterion): SUPERSEDED literal-threshold gates (D031-D033)")
    literal_results = {}
    for case in ("rayleigh", "aerosol"):
        literal_results[case] = {}
        for metric_key, hemi, stat in metric_map:
            observed = getattr(aggregates[case][hemi], stat)
            threshold = FROZEN_GATES_SUPERSEDED[case][metric_key]
            literal_results[case][metric_key] = {"observed": observed, "threshold": threshold, "passed": bool(observed <= threshold)}
    literal_all_pass = all(literal_results[case][k]["passed"] for case in literal_results for k in literal_results[case])
    log(f"  literal 8/8 pass (SUPERSEDED interpretation, informational only): {literal_all_pass}")

    log("")
    log("Step 6: row-level differential against the all-moment upstream oracle (instruction 11)")
    row_oracle = row_level_oracle_comparison(row_results["aerosol"], log)

    log("")
    log("Step 7: bookkeeping (16-moment truncation NOT adopted; no production-code diff beyond the driver's own initial-state construction)")
    diff_output = subprocess.run(["git", "diff", "--stat", "HEAD"], cwd=REPO_ROOT, capture_output=True, text=True)
    log(f"  git diff --stat HEAD:\n{diff_output.stdout}")
    aerosol_nm = bench_config["case_B_aerosol_lambertian_surface"]["n_fourier_moments"]
    aerosol_n_moments = len(bench_config["case_B_aerosol_lambertian_surface"]["phase_function_moments_xk"])
    log(f"  aerosol case uses {aerosol_n_moments} moments, nm={aerosol_nm} (all-moment production policy, D033/D035 -- 16-moment truncation confirmed NOT adopted)")

    log("")
    status_pass = all_8_match and deterministic
    log(f"Overall Step 89 / T030N / V2 result: {'PASS -- all 8 published CPC Table 3 statistics reproduced' if status_pass else 'NOT YET PASS -- see mismatches above'}")

    config = {
        "task": "Step89", "decision": "D037", "supersedes_run": None,
        "reference_table_sha256": actual_sha,
        "common_parameters": bench_config["common_parameters"],
        "cpc_table3_targets": CPC_TABLE3_TARGETS,
        "frozen_gates_superseded_audit_only": FROZEN_GATES_SUPERSEDED,
    }
    config_path = run_dir / "config.yaml"
    config_path.write_text(json.dumps(config, indent=2, default=str) + "\n")

    csv_path = run_dir / "row_results.csv"
    with open(csv_path, "w", newline="") as f:
        writer = csv.writer(f)
        writer.writerow(["index", "case", "sza_deg", "aza_deg", "mu", "hemisphere", "reference_intensity",
                          "i_single", "i_2plus", "i_internal", "i_unit_flux", "abs_diff", "relative_error_percent"])
        for case in ("rayleigh", "aerosol"):
            for r in row_results[case]:
                writer.writerow([r.index, r.case, r.sza_deg, r.aza_deg, r.mu, r.hemisphere, r.reference_intensity,
                                  r.i_single, r.i_2plus, r.i_internal, r.i_unit_flux, r.abs_diff, r.relative_error_percent])

    aggregate_metrics = {case: {hemi: vars(aggregates[case][hemi]) for hemi in ("TOA", "BOA")} for case in ("rayleigh", "aerosol")}
    (run_dir / "aggregate_metrics.json").write_text(json.dumps(aggregate_metrics, indent=2, default=str) + "\n")

    gate_output = {
        "cpc_table3_corrected_criterion": cpc_results,
        "all_8_cpc_table3_statistics_match": all_8_match,
        "literal_threshold_superseded_audit_only": literal_results,
        "literal_8_of_8_pass_superseded_audit_only": literal_all_pass,
    }
    (run_dir / "gate_results.json").write_text(json.dumps(gate_output, indent=2, default=str) + "\n")

    diagnostics_output = {
        "deterministic_across_two_runs": deterministic,
        "row_level_upstream_oracle_comparison": row_oracle,
    }
    (run_dir / "diagnostics.json").write_text(json.dumps(diagnostics_output, indent=2, default=str) + "\n")

    lock_path = REPO_ROOT / "conda-linux-64.lock"
    manifest = {
        "run_id": run_id, "date_utc": datetime.now(timezone.utc).isoformat(), "git_commit": commit, "git_dirty": dirty,
        "code_version": f"venus_rt {venus_rt.__version__}", "python_version": sys.version,
        "environment_lock_hash": sha256_of_file(lock_path) if lock_path.exists() else None,
        "dataset_product_ids": ["korkin_gsit_test_gsit_Rayleigh_Aerosol_srf"],
        "raw_data_checksums": {"test_gsit_Rayleigh_Aerosol_srf.txt": "sha256:" + actual_sha},
        "configuration_hash": sha256_of_file(config_path),
        "vertical_layers": bench_config["common_parameters"]["n_element_layers"],
        "angular_streams": f"ng1={bench_config['common_parameters']['gauss_nodes_per_hemisphere']}",
        "machine_platform": platform.platform(),
        "solver_mode": "step89_gsit_surface_warmstart_fix",
        "all_8_cpc_table3_statistics_match": all_8_match,
        "deterministic_across_two_runs": deterministic,
        "output_files": ["config.yaml", "row_results.csv", "aggregate_metrics.json", "gate_results.json", "diagnostics.json", "stdout.log", "manifest.json"],
    }
    (run_dir / "manifest.json").write_text(json.dumps(manifest, indent=2, default=str) + "\n")
    (run_dir / "stdout.log").write_text("\n".join(log_lines) + "\n")

    print(f"\nRun directory: {run_dir}")
    return 0 if status_pass else 1


if __name__ == "__main__":
    raise SystemExit(main())
