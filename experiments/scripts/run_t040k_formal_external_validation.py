#!/usr/bin/env python
"""T040K: FORMAL, independent external validation of the completed
multilayer solver against the four frozen Korkin/IPRT/MYSTIC reference
cases (TASK_QUEUE.md T040K, DECISIONS.md D048).

**THIS IS THE FORMAL VALIDATION-PROMOTION GATE.** Unlike T040J (assembly
diagnostics only), a PASS here is what promotes VALIDATION_MATRIX.md V3.
This script:

1. Freezes and verifies the exact validation target (upstream commit,
   archived benchmark hashes, project git HEAD, environment, benchmark
   configuration) -- aborts with BLOCKED if anything has drifted.
2. Solves all four cases TWICE, each time from a completely FRESH
   Python-level state (fresh profile/grid/operator-library/Gauss-Seidel/
   source-integration objects -- never reusing T040J's own prior
   objects or its `row_results.csv`), to test determinism.
3. Cross-checks the fresh row-level results against the already-
   committed T040J artifact (a reproducibility check, never used as the
   SOURCE of the T040K answer).
4. Reruns the critical T030 single-layer benchmark fresh, to guard
   against the multilayer work having regressed the single-layer
   solver.
5. Computes raw and `"%.2f"`-formatted aggregate statistics for every
   case/level and compares them against the 24 frozen source-reported
   targets.
6. Applies the pre-registered promotion rule (TASK_QUEUE.md T040K
   instruction 21) and reports PASS/FAIL. This script does NOT edit
   VALIDATION_MATRIX.md itself -- the operator/session applies that
   update after reviewing this script's own output.

**No parameter tuning of any kind is performed in response to this
script's own output** (instructions 18-19).

Usage::

    $HOME/miniforge3/envs/venus-rt/bin/python \\
        experiments/scripts/run_t040k_formal_external_validation.py

Writes ``results/runs/<run_id>/{manifest.json, config.yaml,
raw_aggregate_metrics.json, formatted_source_comparison.json,
row_results.csv, worst_rows.json, reproducibility_check.json,
t040j_cross_check.json, t030_regression_guard.json, decision.json,
stdout.log}`` per CLAUDE.md §23. Does NOT overwrite T040J's or any
earlier artifact.

**Runtime note**: this script performs the expensive Case 3/4
(`ng1=32`, `nm=16`) assembly FOUR times total (two full four-case runs,
for the determinism check) -- expect ~30-40 minutes total.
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
from venus_rt.rt.korkin_single_layer.benchmark_adapter import (  # noqa: E402
    exact_single_scattering_full,
    parse_reference_table,
    run_benchmark_case as t030_run_benchmark_case,
    solve_fourier_orders as t030_solve_fourier_orders,
)
from venus_rt.rt.korkin_single_layer.optical_depth_grid import element_layer_grid  # noqa: E402
from venus_rt.rt.korkin_single_layer.phase_moment_scaling import apply_single_scattering_albedo_scaling  # noqa: E402
from venus_rt.rt.korkin_single_layer.quadrature import double_gauss_hemisphere_quadrature  # noqa: E402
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
UPSTREAM_COMMIT = "6f24ca35e1c139c394108e91f69d5b9a42951d66"
PROVENANCE_MD = REPO_ROOT / "data" / "benchmark" / "korkin_gsit_multilayer" / "PROVENANCE.md"
BENCHMARK_ROOT = REPO_ROOT / "data" / "benchmark" / "korkin_gsit_multilayer"
T030_REFERENCE_TABLE = REPO_ROOT / "data" / "benchmark" / "korkin_gsit" / "test_gsit_Rayleigh_Aerosol_srf.txt"
T030_CONFIG_PATH = REPO_ROOT / "experiments" / "configs" / "t030_korkin_single_layer_benchmark.yaml"
T040J_ARTIFACT_DIR = REPO_ROOT / "results" / "runs" / "T040J_final_assembly_validation_20260920T071545Z"

# 24 frozen source-reported aggregate targets (MULTILAYER_BENCHMARK_SPEC.md §3,
# TASK_QUEUE.md T040K instruction 9). NEVER edit these from this script.
SOURCE_TARGETS = {
    "iprt_b1": {"TOA": ("0.05", "0.02"), "LOA": ("0.24", "0.06"), "BOA": ("0.05", "0.02")},
    "iprt_b2": {"TOA": ("0.03", "0.01"), "LOA": ("0.09", "0.02"), "BOA": ("0.05", "0.01")},
    "iprt_b3": {"TOA": ("0.05", "0.01"), "LOA": ("0.27", "0.05"), "BOA": ("0.39", "0.06")},
    "iprt_b3_lambert": {"TOA": ("0.05", "0.01"), "LOA": ("0.20", "0.03"), "BOA": ("0.33", "0.05")},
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
    return hashlib.sha256(path.read_bytes()).hexdigest()


def parse_provenance_hashes(path: Path) -> dict:
    """Parse the `| file | sha256 |` rows of PROVENANCE.md."""
    hashes = {}
    for line in path.read_text().splitlines():
        line = line.strip()
        if not line.startswith("|") or "SHA-256" in line or set(line) <= {"|", "-", " "}:
            continue
        parts = [p.strip() for p in line.strip("|").split("|")]
        if len(parts) != 2:
            continue
        fname, hashval = parts
        fname = fname.strip("`")
        hashval = hashval.split("`")[1] if "`" in hashval else hashval
        if len(hashval) == 64 and all(c in "0123456789abcdef" for c in hashval):
            hashes[fname] = hashval
    return hashes


def verify_provenance(log) -> dict:
    report = {"blocked": False, "reasons": []}

    upstream_commit_recorded = None
    for line in (REPO_ROOT / "THIRD_PARTY_NOTICES.md").read_text().splitlines():
        if "korkins/gsit_multilayer" in line and "commit" in line:
            upstream_commit_recorded = UPSTREAM_COMMIT if UPSTREAM_COMMIT in line else None
            break
    if upstream_commit_recorded != UPSTREAM_COMMIT:
        report["blocked"] = True
        report["reasons"].append("upstream commit not found/matched in THIRD_PARTY_NOTICES.md")
    report["upstream_commit_expected"] = UPSTREAM_COMMIT
    report["upstream_commit_recorded_match"] = upstream_commit_recorded == UPSTREAM_COMMIT
    log(f"  upstream commit recorded match: {report['upstream_commit_recorded_match']}")

    expected_hashes = parse_provenance_hashes(PROVENANCE_MD)
    hash_mismatches = []
    hash_checked = 0
    for case in CASE_NAMES:
        case_dir = BENCHMARK_ROOT / case
        for f in sorted(case_dir.glob("*")):
            rel = f"{case}/{f.name}"
            actual = sha256_of(f)
            hash_checked += 1
            expected = expected_hashes.get(rel)
            if expected is None:
                hash_mismatches.append(f"{rel} (no recorded hash found in PROVENANCE.md)")
            elif actual != expected:
                hash_mismatches.append(rel)
    report["files_hash_checked"] = hash_checked
    report["hash_mismatches"] = hash_mismatches
    if hash_mismatches:
        report["blocked"] = True
        report["reasons"].append(f"hash mismatch: {hash_mismatches}")
    log(f"  archived benchmark files checked: {hash_checked}, mismatches: {len(hash_mismatches)}")

    report["dtau_max"] = DTAU_MAX
    report["case_config"] = CASE_CONFIG
    expected_config = {
        "iprt_b1": {"ng1": 8, "nm": 3, "sza": 60.0},
        "iprt_b2": {"ng1": 8, "nm": 3, "sza": 60.0},
        "iprt_b3": {"ng1": 32, "nm": 16, "sza": 30.0},
        "iprt_b3_lambert": {"ng1": 32, "nm": 16, "sza": 30.0},
    }
    if DTAU_MAX != 0.01 or CASE_CONFIG != expected_config:
        report["blocked"] = True
        report["reasons"].append("benchmark configuration does not match the frozen T040K instruction 2 values")
    log(f"  benchmark configuration matches frozen values: {DTAU_MAX == 0.01 and CASE_CONFIG == expected_config}")

    return report


def run_full_four_case(log, label: str):
    """One complete, FRESH four-case solve (this task's instruction 3):
    reload profile, rebuild grid, rebuild operator library, rerun every
    Fourier order, rerun exact single scattering, rerun source-function
    integration, reconstruct every row, normalize -- for all four cases.
    """
    all_results = {}
    timings = {}
    for case in CASE_NAMES:
        t0 = time.time()
        bc = build_benchmark_case(case, dtau_max=DTAU_MAX, nit=NIT)
        results = run_benchmark_case(bc)
        timings[case] = time.time() - t0
        all_results[case] = results
        log(f"  [{label}] {case}: {len(results)} rows in {timings[case]:.1f}s")
    return all_results, timings


def compare_row_sets(results_a: dict, results_b: dict) -> dict:
    """Exact-equality determinism comparison between two fresh runs."""
    max_abs_diff = 0.0
    n_compared = 0
    n_exact = 0
    for case in results_a:
        for ra, rb in zip(results_a[case], results_b[case]):
            n_compared += 1
            if ra.i_unit_flux == rb.i_unit_flux:
                n_exact += 1
            max_abs_diff = max(max_abs_diff, abs(ra.i_unit_flux - rb.i_unit_flux))
    return {"n_compared": n_compared, "n_exact_bitwise_equal": n_exact, "max_abs_diff": max_abs_diff}


def cross_check_t040j(results: dict, log) -> dict:
    """This task's instruction 15: compare fresh row-level results
    against the already-committed T040J artifact -- never used as the
    SOURCE of the T040K answer, only a reproducibility cross-check."""
    csv_path = T040J_ARTIFACT_DIR / "row_results.csv"
    if not csv_path.exists():
        return {"available": False, "reason": f"{csv_path} not found"}

    t040j_rows = {}
    with csv_path.open() as f:
        reader = csv.DictReader(f)
        for row in reader:
            key = (row["case"], row["level"], int(row["index"]))
            t040j_rows[key] = float(row["i_unit_flux"])

    max_abs_diff = 0.0
    max_rel_diff = 0.0
    n_compared = 0
    n_missing = 0
    for case, rows in results.items():
        for r in rows:
            key = (r.case, r.level, r.index)
            if key not in t040j_rows:
                n_missing += 1
                continue
            n_compared += 1
            diff = abs(r.i_unit_flux - t040j_rows[key])
            max_abs_diff = max(max_abs_diff, diff)
            if t040j_rows[key] != 0.0:
                max_rel_diff = max(max_rel_diff, diff / abs(t040j_rows[key]))

    report = {
        "available": True,
        "n_compared": n_compared,
        "n_missing_in_t040j": n_missing,
        "max_abs_diff": max_abs_diff,
        "max_rel_diff": max_rel_diff,
        "negligible": max_abs_diff < 1e-9,
    }
    log(f"  T040J cross-check: n_compared={n_compared} max_abs_diff={max_abs_diff:.3e} negligible={report['negligible']}")
    return report


def t030_regression_guard(log) -> dict:
    """This task's instruction 14: rerun the critical T030 single-layer
    benchmark fresh, confirm all 8 aggregate statistics still reproduce
    the published CPC Table 3 values exactly (D037's own established
    result)."""
    config = json.loads(T030_CONFIG_PATH.read_text())
    rows = parse_reference_table(T030_REFERENCE_TABLE)

    common = config["common_parameters"]
    ng1, nlr, tau0, omega0 = (
        common["gauss_nodes_per_hemisphere"],
        common["n_element_layers"],
        common["total_optical_depth_tau0"],
        common["single_scattering_albedo"],
    )
    sza, nit = common["solar_zenith_angle_deg"], common["gauss_seidel_iterations"]
    mu0 = float(np.cos(np.radians(sza)))
    q = double_gauss_hemisphere_quadrature(ng1)
    grid = element_layer_grid(tau0, nlr)

    case_a = config["case_A_rayleigh"]
    case_b = config["case_B_aerosol_lambertian_surface"]
    xk_rt_ray = apply_single_scattering_albedo_scaling(case_a["phase_function_moments_xk"], omega0)
    xk_rt_aer = apply_single_scattering_albedo_scaling(case_b["phase_function_moments_xk"], omega0)

    ray_results = t030_run_benchmark_case(
        "rayleigh", rows, "rayleigh_ref", q, grid, mu0, xk_rt_ray, case_a["surface_albedo"], case_a["n_fourier_moments"], nit
    )
    aer_results = t030_run_benchmark_case(
        "aerosol", rows, "aerosol_ref", q, grid, mu0, xk_rt_aer, case_b["surface_albedo"], case_b["n_fourier_moments"], nit
    )

    def agg(results, hemisphere):
        subset = [r for r in results if r.hemisphere == hemisphere]
        errors = np.array([r.relative_error_percent for r in subset])
        return float(np.max(errors)), float(np.mean(errors))

    stats = {}
    all_match = True
    expected = {
        "rayleigh": {"TOA": ("0.02", "0.02"), "BOA": ("0.02", "0.02")},
        "aerosol": {"TOA": ("0.09", "0.06"), "BOA": ("0.12", "0.06")},
    }
    for case_name, results in (("rayleigh", ray_results), ("aerosol", aer_results)):
        for hemisphere in ("TOA", "BOA"):
            max_e, mean_e = agg(results, hemisphere)
            fmax, fmean = official_two_decimal_format(max_e), official_two_decimal_format(mean_e)
            exp_max, exp_mean = expected[case_name][hemisphere]
            match = (fmax == exp_max) and (fmean == exp_mean)
            all_match &= match
            stats[f"{case_name}_{hemisphere}"] = {
                "max": fmax, "mean": fmean, "expected_max": exp_max, "expected_mean": exp_mean, "match": match
            }
    log(f"  T030 regression guard: all 8 statistics match published CPC Table 3: {all_match}")
    return {"v2_regression_ok": all_match, "stats": stats}


def main() -> int:
    run_id = "T040K_formal_external_validation_" + datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    run_dir = REPO_ROOT / "results" / "runs" / run_id
    run_dir.mkdir(parents=True, exist_ok=False)

    log_lines: list[str] = []

    def log(msg: str) -> None:
        print(msg)
        log_lines.append(msg)

    log(f"T040K FORMAL validation run {run_id}")
    log("Independent, frozen, reproducible external validation against the four Korkin/IPRT/MYSTIC cases.")

    log("\n[1] Verifying frozen validation target...")
    provenance = verify_provenance(log)
    if provenance["blocked"]:
        log(f"BLOCKED: {provenance['reasons']}")
        (run_dir / "decision.json").write_text(json.dumps({"decision": "BLOCKED", "reasons": provenance["reasons"]}, indent=2))
        (run_dir / "stdout.log").write_text("\n".join(log_lines) + "\n")
        return 2

    log("\n[2] T030 single-layer regression guard (fresh rerun)...")
    t030_guard = t030_regression_guard(log)

    log("\n[3] Fresh four-case multilayer solve, RUN 1...")
    results_1, timings_1 = run_full_four_case(log, "run1")

    log("\n[4] Fresh four-case multilayer solve, RUN 2 (determinism check)...")
    results_2, timings_2 = run_full_four_case(log, "run2")

    log("\n[5] Determinism comparison (run1 vs run2)...")
    determinism = compare_row_sets(results_1, results_2)
    log(f"  n_compared={determinism['n_compared']} n_exact_bitwise_equal={determinism['n_exact_bitwise_equal']} "
        f"max_abs_diff={determinism['max_abs_diff']:.3e}")
    deterministic_ok = determinism["n_compared"] == determinism["n_exact_bitwise_equal"]

    log("\n[6] T040J reproducibility cross-check (run1 vs committed T040J artifact)...")
    t040j_cross = cross_check_t040j(results_1, log)

    log("\n[7] Row counts / geometry verification...")
    row_count_ok = True
    for case in CASE_NAMES:
        counts = {"TOA": 0, "LOA": 0, "BOA": 0}
        for r in results_1[case]:
            counts[r.level] += 1
        expected_counts = {"TOA": 90, "LOA": 180, "BOA": 90}
        ok = counts == expected_counts
        row_count_ok &= ok
        log(f"  {case}: {counts} (expected {expected_counts}) match={ok}")

    log("\n[8] Case3/4 atmospheric consistency cross-check...")
    bc3 = build_benchmark_case("iprt_b3", dtau_max=DTAU_MAX, nit=NIT)
    bc4 = build_benchmark_case("iprt_b3_lambert", dtau_max=DTAU_MAX, nit=NIT)
    profile_identical = (
        np.array_equal(bc3.profile.delta_tau_rayleigh_scat, bc4.profile.delta_tau_rayleigh_scat)
        and np.array_equal(bc3.profile.delta_tau_aerosol_scat, bc4.profile.delta_tau_aerosol_scat)
        and np.array_equal(bc3.profile.delta_tau_gas_abs, bc4.profile.delta_tau_gas_abs)
    )
    grid_identical = (
        bc3.grid.n_elements == bc4.grid.n_elements
        and np.array_equal(bc3.grid.tau_element_boundary, bc4.grid.tau_element_boundary)
    )
    operators_identical = all(
        np.array_equal(
            bc3.operator_library.operator_for_layer(layer, 0).W, bc4.operator_library.operator_for_layer(layer, 0).W
        )
        for layer in range(bc3.grid.n_physical_layers)
    )
    toa_rows_3 = [r for r in results_1["iprt_b3"] if r.level == "TOA"]
    toa_rows_4 = [r for r in results_1["iprt_b3_lambert"] if r.level == "TOA"]
    single_scattering_identical = all(
        r3.i_single == r4.i_single for r3, r4 in zip(toa_rows_3, toa_rows_4)
    )
    case34_report = {
        "profile_identical": bool(profile_identical),
        "grid_identical": bool(grid_identical),
        "operators_identical": bool(operators_identical),
        "atmospheric_single_scattering_identical": bool(single_scattering_identical),
    }
    log(f"  {case34_report}")
    case34_ok = all(case34_report.values())

    log("\n[9] Raw and formatted aggregate metrics, comparison against 24 source-reported targets...")
    raw_metrics = {}
    formatted_comparison = {}
    worst_rows = {}
    n_matched = 0
    for case in CASE_NAMES:
        raw_metrics[case] = {}
        formatted_comparison[case] = {}
        worst_rows[case] = {}
        for level in ("TOA", "LOA", "BOA"):
            agg = aggregate_level_errors(results_1[case], case, level)
            fmax = official_two_decimal_format(agg.max_relative_error_percent)
            fmean = official_two_decimal_format(agg.mean_relative_error_percent)
            src_max, src_mean = SOURCE_TARGETS[case][level]
            match = (fmax == src_max) and (fmean == src_mean)
            # This task's own instruction 9: "24 required aggregate values"
            # means 4 cases x 3 levels x 2 metrics (max, mean) = 24
            # INDIVIDUAL statistics -- count max and mean separately, never
            # one increment per (case, level) pair (a counting bug an
            # earlier draft of this script had, caught by directly reading
            # this run's own formatted_source_comparison.json, which showed
            # every single max_match/mean_match already True -- see
            # DECISIONS.md D048 for the full record).
            n_matched += int(fmax == src_max) + int(fmean == src_mean)
            raw_metrics[case][level] = {
                "count": agg.count,
                "max_relative_error_percent": agg.max_relative_error_percent,
                "mean_relative_error_percent": agg.mean_relative_error_percent,
            }
            formatted_comparison[case][level] = {
                "formatted_max": fmax, "formatted_mean": fmean,
                "source_max": src_max, "source_mean": src_mean,
                "max_match": fmax == src_max, "mean_match": fmean == src_mean, "both_match": match,
            }
            worst = [r for r in results_1[case] if r.level == level and r.index == agg.worst_row_index][0]
            worst_rows[case][level] = {
                "index": worst.index, "sza_deg": worst.sza_deg, "aza_deg": worst.aza_deg, "vza_deg": worst.vza_deg,
                "mu": worst.mu, "reference_intensity": worst.reference_intensity, "i_unit_flux": worst.i_unit_flux,
                "signed_residual": worst.i_unit_flux - worst.reference_intensity,
                "relative_error_percent": worst.relative_error_percent,
            }
            log(f"  {case} {level}: max={fmax} (src {src_max}) mean={fmean} (src {src_mean}) match={match}")

    log(f"\nAggregate statistics matched: {n_matched} / 24")

    log("\n[10] Applying promotion rule...")
    conditions = {
        "A_hashes_match": not provenance["hash_mismatches"] and provenance["upstream_commit_recorded_match"],
        "B_all_four_cases_ran": all(len(results_1[c]) == 360 for c in CASE_NAMES),
        "C_row_counts_geometry_ok": row_count_ok,
        "D_all_24_match": n_matched == 24,
        "E_deterministic": deterministic_ok,
        "F_t030_v2_ok": t030_guard["v2_regression_ok"],
        "G_case34_consistency_ok": case34_ok,
    }
    all_pass = all(conditions.values())
    decision = "PASS" if all_pass else "FAIL"
    log(f"  conditions: {conditions}")
    log(f"DECISION: V3 {decision}")

    # --- write artifact ---
    config_record = {
        "task": "T040K",
        "dtau_max": DTAU_MAX,
        "nit": NIT,
        "case_config": CASE_CONFIG,
        "upstream_commit": UPSTREAM_COMMIT,
        "source": "TASK_QUEUE.md T040K; MULTILAYER_BENCHMARK_SPEC.md §3",
    }
    (run_dir / "config.yaml").write_text(json.dumps(config_record, indent=2) + "\n")
    (run_dir / "raw_aggregate_metrics.json").write_text(json.dumps(raw_metrics, indent=2) + "\n")
    (run_dir / "formatted_source_comparison.json").write_text(json.dumps(formatted_comparison, indent=2) + "\n")
    (run_dir / "worst_rows.json").write_text(json.dumps(worst_rows, indent=2) + "\n")
    (run_dir / "reproducibility_check.json").write_text(
        json.dumps({"determinism": determinism, "deterministic_ok": deterministic_ok, "timings_run1": timings_1, "timings_run2": timings_2}, indent=2)
    )
    (run_dir / "t040j_cross_check.json").write_text(json.dumps(t040j_cross, indent=2) + "\n")
    (run_dir / "t030_regression_guard.json").write_text(json.dumps(t030_guard, indent=2) + "\n")
    (run_dir / "provenance_verification.json").write_text(json.dumps(provenance, indent=2) + "\n")
    (run_dir / "case3_4_consistency.json").write_text(json.dumps(case34_report, indent=2) + "\n")
    (run_dir / "decision.json").write_text(
        json.dumps(
            {
                "decision": decision,
                "conditions": conditions,
                "n_matched_of_24": n_matched,
                "permitted_claim": (
                    "The independent vertically inhomogeneous scalar RT implementation reproduces all 24 "
                    "published Korkin multilayer/IPRT-MYSTIC aggregate benchmark statistics at the "
                    "source-reported two-decimal precision for the frozen four-case configuration, while "
                    "retaining the independently validated T030 single-layer limit."
                ) if all_pass else None,
            },
            indent=2,
        )
    )

    csv_path = run_dir / "row_results.csv"
    with csv_path.open("w", newline="") as f:
        writer = csv.writer(f)
        writer.writerow(
            ["case", "level", "index", "sza_deg", "aza_deg", "vza_deg", "mu", "mu0", "reference_intensity",
             "i_single", "i_2plus", "i_internal", "i_unit_flux", "abs_diff", "relative_error_percent"]
        )
        for case in CASE_NAMES:
            for r in results_1[case]:
                writer.writerow(
                    [r.case, r.level, r.index, r.sza_deg, r.aza_deg, r.vza_deg, r.mu, r.mu0, r.reference_intensity,
                     r.i_single, r.i_2plus, r.i_internal, r.i_unit_flux, r.abs_diff, r.relative_error_percent]
                )

    lock_path = REPO_ROOT / "conda-linux-64.lock"
    manifest = {
        "run_id": run_id,
        "date_utc": datetime.now(timezone.utc).isoformat(),
        "git_commit": git_commit(),
        "git_dirty": git_dirty(),
        "code_version": f"venus_rt {venus_rt.__version__}",
        "python_version": sys.version,
        "environment_lock_hash": ("sha256:" + sha256_of(lock_path)) if lock_path.exists() else None,
        "dataset_product_ids": ["KORKIN_GSIT_MULTILAYER_BENCHMARK_2026"],
        "upstream_commit": UPSTREAM_COMMIT,
        "raw_data_checksums": "see data/benchmark/korkin_gsit_multilayer/PROVENANCE.md; independently re-verified this run (provenance_verification.json)",
        "configuration_hash": "sha256:" + sha256_of(run_dir / "config.yaml"),
        "machine_platform": platform.platform(),
        "solver_mode": "multilayer_formal_external_validation",
        "decision": decision,
        "output_files": [
            "config.yaml", "raw_aggregate_metrics.json", "formatted_source_comparison.json", "row_results.csv",
            "worst_rows.json", "reproducibility_check.json", "t040j_cross_check.json", "t030_regression_guard.json",
            "provenance_verification.json", "case3_4_consistency.json", "decision.json", "stdout.log", "manifest.json",
        ],
    }
    (run_dir / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n")
    (run_dir / "stdout.log").write_text("\n".join(log_lines) + "\n")

    print(f"\nRun directory: {run_dir}")
    return 0 if all_pass else 1


if __name__ == "__main__":
    raise SystemExit(main())
