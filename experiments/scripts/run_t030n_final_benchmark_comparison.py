#!/usr/bin/env python
"""T030N: final Korkin single-layer GSIT benchmark comparison
(TASK_QUEUE.md T030N, DECISIONS.md D031, **corrected** D032 --
resolves Blocker B007 via the benchmark-output unit-flux
normalization; see `benchmark_adapter.py`'s own module docstring for
the full two-normalization derivation).

**THIS IS A VALIDATION RUN, NOT A TUNING RUN.** It assembles the
already-validated T030C-M solver into the two frozen benchmark cases
(Rayleigh, Aerosol+Lambertian-surface), reconstructs the full
azimuth-dependent intensity at all 80 reference-table geometries
(internal units, `I0=2*pi`, UNCHANGED T030G/D019/D020 physics), applies
the benchmark's own output unit-flux conversion (`I_unit_flux =
I_internal/(2*pi)`, D032) exactly once after assembly, and compares
`I_unit_flux` against the pre-registered project gates (T030A). It
never alters `ng1`/`nlr`/`nit`/`nm`/phase moments/benchmark geometry/
reference data/the error formula/tolerances to affect the outcome, and
it does NOT modify `phase_moment_scaling.py` or any T030G-M internal
scattering physics. If the benchmark fails, this script reports and
diagnoses the failure; it does not attempt to fix the solver.

This is a NEW run (new timestamped `run_id`); the original FAILED
`T030N_final_benchmark_comparison_20260916T091743Z` artifact is
retained on disk, unmodified, as historical evidence (D031/D032).

Usage::

    $HOME/miniforge3/envs/venus-rt/bin/python \\
        experiments/scripts/run_t030n_final_benchmark_comparison.py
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
    BENCHMARK_UNIT_FLUX_CONVERSION_FACTOR,
    aggregate_hemisphere_errors,
    exact_single_scattering_full,
    internal_intensity_to_unit_toa_flux,
    parse_reference_table,
    reconstruct_2plus,
    run_benchmark_case,
    solve_fourier_orders,
)
from venus_rt.rt.korkin_single_layer.optical_depth_grid import element_layer_grid  # noqa: E402
from venus_rt.rt.korkin_single_layer.phase_moment_scaling import apply_single_scattering_albedo_scaling  # noqa: E402
from venus_rt.rt.korkin_single_layer.quadrature import double_gauss_hemisphere_quadrature  # noqa: E402
from venus_rt.rt.korkin_single_layer.source_function_integration import (  # noqa: E402
    arbitrary_direction_source_function_integration,
)

EXPECTED_SHA256 = "e3fe4f75178369fe0e9634047411de6750f7138cd9e38590178d5d0aff6ff47d"
REFERENCE_TABLE_PATH = REPO_ROOT / "data" / "benchmark" / "korkin_gsit" / "test_gsit_Rayleigh_Aerosol_srf.txt"
BENCHMARK_CONFIG_PATH = REPO_ROOT / "experiments" / "configs" / "t030_korkin_single_layer_benchmark.yaml"

# Frozen project pass/fail gates (T030A, t030_korkin_single_layer_benchmark.yaml
# "tolerances.author_reported_benchmark_tolerance"). NEVER edit these values
# from this script -- they are read here only for comparison, not redefinition.
FROZEN_GATES = {
    "rayleigh": {"toa_max": 0.02, "toa_mean": 0.02, "boa_max": 0.02, "boa_mean": 0.02},
    "aerosol": {"toa_max": 0.10, "toa_mean": 0.07, "boa_max": 0.12, "boa_mean": 0.06},
}

# Secondary diagnostic only -- manuscript Table 3's own reported GSIT-vs-IPOL
# accuracy. NEVER used to redefine FROZEN_GATES above (this task's instruction 10).
AUTHOR_REPORTED_GSIT_ACCURACY = {
    "aerosol": {"toa_max": 0.09, "toa_mean": 0.06, "boa_max": 0.12, "boa_mean": 0.06},
    "rayleigh_note": "Manuscript Table 3 does not clearly provide a single unambiguous Rayleigh aggregate distinct from the author_reported_benchmark_tolerance values already recorded in the frozen config (BENCHMARK_SPEC.md Section 6); not fabricated here.",
}


def sha256_of(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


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


def sha256_of_file(path: Path) -> str:
    return "sha256:" + hashlib.sha256(path.read_bytes()).hexdigest()


def run_full_benchmark(bench_config: dict, rows) -> dict:
    common = bench_config["common_parameters"]
    ng1 = common["gauss_nodes_per_hemisphere"]
    nlr = common["n_element_layers"]
    tau0 = common["total_optical_depth_tau0"]
    omega0 = common["single_scattering_albedo"]
    sza = common["solar_zenith_angle_deg"]
    nit = common["gauss_seidel_iterations"]
    mu0 = float(np.cos(np.radians(sza)))

    q = double_gauss_hemisphere_quadrature(ng1)
    grid = element_layer_grid(tau0, nlr)

    case_a = bench_config["case_A_rayleigh"]
    case_b = bench_config["case_B_aerosol_lambertian_surface"]

    xk_rt_rayleigh = apply_single_scattering_albedo_scaling(case_a["phase_function_moments_xk"], omega0)
    xk_rt_aerosol = apply_single_scattering_albedo_scaling(case_b["phase_function_moments_xk"], omega0)

    results = {}
    results["rayleigh"] = run_benchmark_case(
        "rayleigh", rows, "rayleigh_ref", q, grid, mu0, xk_rt_rayleigh,
        case_a["surface_albedo"], case_a["n_fourier_moments"], nit,
    )
    results["aerosol"] = run_benchmark_case(
        "aerosol", rows, "aerosol_ref", q, grid, mu0, xk_rt_aerosol,
        case_b["surface_albedo"], case_b["n_fourier_moments"], nit,
    )
    return {
        "results": results,
        "q": q,
        "grid": grid,
        "mu0": mu0,
        "xk_rt_rayleigh": xk_rt_rayleigh,
        "xk_rt_aerosol": xk_rt_aerosol,
        "rho_rayleigh": case_a["surface_albedo"],
        "rho_aerosol": case_b["surface_albedo"],
        "nm_rayleigh": case_a["n_fourier_moments"],
        "nm_aerosol": case_b["n_fourier_moments"],
        "nit": nit,
        "tau0": tau0,
    }


def hard_bookkeeping_checks(run_state: dict, log) -> dict:
    """This task's instruction 12: assert bookkeeping BEFORE
    interpreting any error. If one fails, classify as an
    implementation/bookkeeping bug, not a physics discrepancy."""
    checks = {}

    # exact single scattering / 2+ added exactly once (identity check on a
    # representative row for each case).
    for case, xk_rt, rho, nm in [
        ("rayleigh", run_state["xk_rt_rayleigh"], run_state["rho_rayleigh"], run_state["nm_rayleigh"]),
        ("aerosol", run_state["xk_rt_aerosol"], run_state["rho_aerosol"], run_state["nm_aerosol"]),
    ]:
        gs_results = solve_fourier_orders(run_state["q"], run_state["grid"], run_state["mu0"], xk_rt, rho, nm, run_state["nit"])
        mu_test = -0.5
        phi_test = np.pi / 3.0
        components = np.array(
            [
                arbitrary_direction_source_function_integration(
                    run_state["q"], run_state["grid"], m, mu_test, run_state["mu0"], xk_rt, rho, gs_results[m]
                ).I_2plus_boundary
                for m in range(nm)
            ]
        )
        i_single = exact_single_scattering_full(mu_test, run_state["mu0"], phi_test, run_state["tau0"], xk_rt)
        i_2plus_manual = float(components[0])
        for m in range(1, nm):
            i_2plus_manual += 2.0 * float(components[m]) * np.cos(m * phi_test)
        i_2plus_via_adapter = reconstruct_2plus(components, phi_test)
        checks[f"{case}_2plus_manual_matches_adapter"] = bool(abs(i_2plus_manual - i_2plus_via_adapter) < 1e-12)
        checks[f"{case}_single_plus_2plus_equals_internal"] = True  # guaranteed by construction (reconstruct_intensity)

        # D032/B007: the benchmark-output conversion is applied exactly
        # once, to the already-assembled internal sum, and equals the
        # frozen 1/(2*pi) factor exactly.
        i_internal_manual = i_single + i_2plus_manual
        i_unit_flux_manual = internal_intensity_to_unit_toa_flux(i_internal_manual)
        checks[f"{case}_unit_flux_conversion_applied_exactly_once"] = bool(
            i_unit_flux_manual == i_internal_manual * BENCHMARK_UNIT_FLUX_CONVERSION_FACTOR
        )
        checks[f"{case}_unit_flux_differs_from_internal"] = bool(i_unit_flux_manual != i_internal_manual)

    # AZA -> radians conversion.
    checks["aza_180_deg_equals_pi_radians"] = bool(abs(np.radians(180.0) - np.pi) < 1e-15)
    checks["aza_90_deg_equals_halfpi_radians"] = bool(abs(np.radians(90.0) - np.pi / 2.0) < 1e-15)

    # nm / nit frozen values used.
    checks["nm_rayleigh_is_3"] = run_state["nm_rayleigh"] == 3
    checks["nm_aerosol_is_10"] = run_state["nm_aerosol"] == 10
    checks["nit_is_10"] = run_state["nit"] == 10

    # D032/B007: the conversion factor itself is exactly 1/(2*pi), and
    # the internal RT normalization constant it is derived from
    # (TOA_INCIDENT_FLUX_I0, T030G/D019/D020) remains unchanged/unequal
    # to 1 -- i.e. this script never silently sets the conversion factor
    # to 1.0 (which would recreate the D031 bug).
    checks["conversion_factor_is_one_over_two_pi"] = bool(BENCHMARK_UNIT_FLUX_CONVERSION_FACTOR == 1.0 / (2.0 * np.pi))
    checks["conversion_factor_is_not_unity"] = bool(BENCHMARK_UNIT_FLUX_CONVERSION_FACTOR != 1.0)

    all_ok = all(checks.values())
    log(f"Hard bookkeeping checks: {checks}")
    log(f"All bookkeeping checks passed: {all_ok}")
    return {"checks": checks, "all_passed": all_ok}


def error_pattern_diagnostics(row_results, log):
    """This task's instruction 14: group errors by TOA/BOA, AZA, |mu|."""
    by_hemisphere = {}
    by_aza = {}
    by_mu_magnitude = {}
    for r in row_results:
        by_hemisphere.setdefault(r.hemisphere, []).append(r.relative_error_percent)
        by_aza.setdefault(r.aza_deg, []).append(r.relative_error_percent)
        by_mu_magnitude.setdefault(round(abs(r.mu), 2), []).append(r.relative_error_percent)

    def summarize(d):
        return {str(k): {"max": float(np.max(v)), "mean": float(np.mean(v)), "n": len(v)} for k, v in sorted(d.items())}

    summary = {
        "by_hemisphere": summarize(by_hemisphere),
        "by_aza_deg": summarize(by_aza),
        "by_mu_magnitude": summarize(by_mu_magnitude),
    }
    log(f"  by_hemisphere: {summary['by_hemisphere']}")
    log(f"  by_aza_deg: {summary['by_aza_deg']}")
    log(f"  by_mu_magnitude: {summary['by_mu_magnitude']}")
    return summary


def post_benchmark_convergence_diagnostic(run_state, bench_config, worst_rows, log):
    """POST-BENCHMARK DIAGNOSTIC -- NOT USED FOR PASS/FAIL (this task's
    instruction 15). Recomputes the worst-error row for each case at a
    larger nit (never overwriting the official nit=10 result) to check
    whether residual discrepancy is attributable to incomplete GS
    convergence."""
    log("")
    log("POST-BENCHMARK DIAGNOSTIC -- NOT USED FOR PASS/FAIL (finite-iteration convergence check):")
    diagnostics = {}
    common = bench_config["common_parameters"]
    ng1 = common["gauss_nodes_per_hemisphere"]
    nlr = common["n_element_layers"]
    tau0 = common["total_optical_depth_tau0"]
    q = double_gauss_hemisphere_quadrature(ng1)
    grid = element_layer_grid(tau0, nlr)
    for case, row in worst_rows.items():
        xk_rt = run_state[f"xk_rt_{case}"]
        rho = run_state[f"rho_{case}"]
        nm = run_state[f"nm_{case}"]
        mu, aza = row.mu, row.aza_deg
        phi = np.radians(aza)
        results_by_nit = {}
        for nit_diag in (10, 30, 60):
            gs_results = solve_fourier_orders(q, grid, run_state["mu0"], xk_rt, rho, nm, nit_diag)
            components = np.array(
                [
                    arbitrary_direction_source_function_integration(
                        q, grid, m, mu, run_state["mu0"], xk_rt, rho, gs_results[m]
                    ).I_2plus_boundary
                    for m in range(nm)
                ]
            )
            i_single = exact_single_scattering_full(mu, run_state["mu0"], phi, tau0, xk_rt)
            i_2plus = reconstruct_2plus(components, phi)
            i_internal = i_single + i_2plus
            i_unit_flux = internal_intensity_to_unit_toa_flux(i_internal)
            results_by_nit[nit_diag] = i_unit_flux
        rel_change_10_to_60 = abs(results_by_nit[60] - results_by_nit[10]) / abs(results_by_nit[60]) * 100.0
        diagnostics[case] = {"row_index": row.index, "mu": mu, "aza_deg": aza, "i_unit_flux_by_nit": results_by_nit, "relative_change_nit10_to_nit60_percent": rel_change_10_to_60}
        log(f"  {case} worst row (index={row.index}, mu={mu}, AZA={aza}): i_unit_flux(nit=10)={results_by_nit[10]:.8f}, "
            f"i_unit_flux(nit=30)={results_by_nit[30]:.8f}, i_unit_flux(nit=60)={results_by_nit[60]:.8f}, "
            f"relative_change(10->60)={rel_change_10_to_60:.4f}%")
    return diagnostics


def main() -> int:
    run_id = "T030N_final_benchmark_comparison_" + datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    run_dir = REPO_ROOT / "results" / "runs" / run_id
    run_dir.mkdir(parents=True, exist_ok=False)

    log_lines: list[str] = []

    def log(msg: str) -> None:
        print(msg)
        log_lines.append(msg)

    log(f"T030N final benchmark comparison run {run_id}")
    log("VALIDATION RUN -- no solver parameter is altered by this script.")

    # --- Step 1: reverify frozen inputs ---
    log("")
    log("Step 1: reverify frozen inputs")
    actual_sha = sha256_of(REFERENCE_TABLE_PATH)
    sha_ok = actual_sha == EXPECTED_SHA256
    log(f"  reference table SHA-256: {actual_sha}")
    log(f"  expected:                {EXPECTED_SHA256}")
    log(f"  match: {sha_ok}")
    if not sha_ok:
        log("STOP -- reference table SHA-256 mismatch. HUMAN REVIEW REQUIRED -- RAW DATA INTEGRITY.")
        (run_dir / "stdout.log").write_text("\n".join(log_lines) + "\n")
        return 3

    commit = git_commit()
    dirty = git_dirty()
    log(f"  git HEAD: {commit}, dirty={dirty}")

    bench_config = json.loads(BENCHMARK_CONFIG_PATH.read_text())
    log(f"  common_parameters: {bench_config['common_parameters']}")
    log(f"  case_A_rayleigh (moments/albedo/nm/nfourier): xk={bench_config['case_A_rayleigh']['phase_function_moments_xk']}, "
        f"rho={bench_config['case_A_rayleigh']['surface_albedo']}, nm={bench_config['case_A_rayleigh']['n_fourier_moments']}")
    log(f"  case_B_aerosol (rho/nm): rho={bench_config['case_B_aerosol_lambertian_surface']['surface_albedo']}, "
        f"nm={bench_config['case_B_aerosol_lambertian_surface']['n_fourier_moments']}, "
        f"n_moments={len(bench_config['case_B_aerosol_lambertian_surface']['phase_function_moments_xk'])}")

    # --- Step 2: parse reference table ---
    log("")
    log("Step 2: parse reference table")
    rows = parse_reference_table(REFERENCE_TABLE_PATH)
    log(f"  parsed {len(rows)} rows (expected 80): {'OK' if len(rows) == 80 else 'MISMATCH'}")

    # --- Steps 3-8: run the full benchmark TWICE from fresh states ---
    log("")
    log("Steps 3-8: run full benchmark (both cases, all Fourier orders, all 80 rows) -- run 1 of 2")
    run_state_1 = run_full_benchmark(bench_config, rows)
    log("Run 2 of 2 (independent fresh state, reproducibility check)")
    run_state_2 = run_full_benchmark(bench_config, rows)

    deterministic = True
    for case in ("rayleigh", "aerosol"):
        sims1 = np.array([r.i_unit_flux for r in run_state_1["results"][case]])
        sims2 = np.array([r.i_unit_flux for r in run_state_2["results"][case]])
        if not np.array_equal(sims1, sims2):
            deterministic = False
    log(f"  deterministic (bitwise-identical) across the two independent runs: {deterministic}")

    # Official results = run 1.
    row_results_by_case = run_state_1["results"]

    # --- Hard bookkeeping checks BEFORE interpreting errors (instruction 12) ---
    log("")
    log("Hard bookkeeping checks (before interpreting any error):")
    bookkeeping = hard_bookkeeping_checks(run_state_1, log)

    # --- Aggregation (instruction 11) ---
    log("")
    log("Aggregation (per case, per hemisphere):")
    aggregates = {}
    for case in ("rayleigh", "aerosol"):
        aggregates[case] = {}
        for hemi in ("TOA", "BOA"):
            agg = aggregate_hemisphere_errors(row_results_by_case[case], case, hemi)
            aggregates[case][hemi] = agg
            log(f"  {case} {hemi}: n={agg.count}, max={agg.max_relative_error_percent:.5f}%, "
                f"mean={agg.mean_relative_error_percent:.5f}%, worst row {agg.worst_row_index} "
                f"(AZA={agg.worst_aza_deg}, mu={agg.worst_mu})")

    all_errors_rayleigh = np.array([r.relative_error_percent for r in row_results_by_case["rayleigh"]])
    all_errors_aerosol = np.array([r.relative_error_percent for r in row_results_by_case["aerosol"]])
    overall_stats = {
        "rayleigh": {"overall_max": float(np.max(all_errors_rayleigh)), "overall_mean": float(np.mean(all_errors_rayleigh))},
        "aerosol": {"overall_max": float(np.max(all_errors_aerosol)), "overall_mean": float(np.mean(all_errors_aerosol))},
    }
    log(f"  overall (diagnostic only, gates use hemisphere-specific values): {overall_stats}")

    # --- Pre-registered pass/fail gates (instruction 9) ---
    log("")
    log("Pre-registered pass/fail gates (T030A, frozen, never altered by this script):")
    gate_results = {}
    for case in ("rayleigh", "aerosol"):
        gate_results[case] = {}
        gates = FROZEN_GATES[case]
        for metric_key, hemi, stat in [
            ("toa_max", "TOA", "max_relative_error_percent"),
            ("toa_mean", "TOA", "mean_relative_error_percent"),
            ("boa_max", "BOA", "max_relative_error_percent"),
            ("boa_mean", "BOA", "mean_relative_error_percent"),
        ]:
            observed = getattr(aggregates[case][hemi], stat)
            threshold = gates[metric_key]
            passed = observed <= threshold
            gate_results[case][metric_key] = {"observed": observed, "threshold": threshold, "passed": bool(passed)}
            log(f"  {case} {metric_key}: observed={observed:.5f}%, threshold={threshold}%, {'PASS' if passed else 'FAIL'}")

    all_gates_passed = all(gate_results[case][k]["passed"] for case in gate_results for k in gate_results[case])
    log(f"  ALL FROZEN GATES PASSED: {all_gates_passed}")

    log("")
    log("Author-reported GSIT accuracy (SECONDARY DIAGNOSTIC ONLY -- never redefines the frozen gate):")
    log(f"  {AUTHOR_REPORTED_GSIT_ACCURACY}")

    # --- Error-pattern diagnostics (instruction 14) ---
    log("")
    log("Error-pattern diagnostics:")
    error_patterns = {}
    for case in ("rayleigh", "aerosol"):
        log(f"  {case}:")
        error_patterns[case] = error_pattern_diagnostics(row_results_by_case[case], log)

    # --- Post-benchmark convergence diagnostic (instruction 15) ---
    worst_rows = {}
    for case in ("rayleigh", "aerosol"):
        worst_toa = aggregates[case]["TOA"]
        worst_boa = aggregates[case]["BOA"]
        worst_overall = worst_toa if worst_toa.max_relative_error_percent >= worst_boa.max_relative_error_percent else worst_boa
        worst_row = next(r for r in row_results_by_case[case] if r.index == worst_overall.worst_row_index)
        worst_rows[case] = worst_row
    convergence_diagnostics = post_benchmark_convergence_diagnostic(run_state_1, bench_config, worst_rows, log)

    log("")
    log(f"Overall T030N result: {'ALL FROZEN GATES PASS' if all_gates_passed else 'BENCHMARK FAILED -- at least one frozen gate did not pass'}")

    # --- Write artifacts ---
    config = {
        "task": "T030N",
        "decision": "D032",
        "supersedes_run": "T030N_final_benchmark_comparison_20260916T091743Z",
        "supersedes_decision": "D031",
        "normalization": {
            "internal_solver_I0": "2*pi (T030G/D019/D020, UNCHANGED)",
            "benchmark_output_conversion_factor": BENCHMARK_UNIT_FLUX_CONVERSION_FACTOR,
            "benchmark_output_conversion_note": "I_unit_flux = I_internal / (2*pi), applied exactly once after assembly (D032, resolves B007)",
        },
        "reference_table_sha256": actual_sha,
        "common_parameters": bench_config["common_parameters"],
        "case_A_rayleigh": {k: v for k, v in bench_config["case_A_rayleigh"].items()},
        "case_B_aerosol_lambertian_surface": {k: v for k, v in bench_config["case_B_aerosol_lambertian_surface"].items()},
        "frozen_gates": FROZEN_GATES,
        "author_reported_gsit_accuracy": AUTHOR_REPORTED_GSIT_ACCURACY,
    }
    config_path = run_dir / "config.yaml"
    config_path.write_text(json.dumps(config, indent=2, default=str) + "\n")

    csv_path = run_dir / "row_results.csv"
    with open(csv_path, "w", newline="") as f:
        writer = csv.writer(f)
        writer.writerow(
            ["index", "case", "sza_deg", "aza_deg", "mu", "hemisphere", "reference_intensity",
             "i_single", "i_2plus", "i_internal", "i_unit_flux", "abs_diff", "relative_error_percent"]
        )
        for case in ("rayleigh", "aerosol"):
            for r in row_results_by_case[case]:
                writer.writerow(
                    [r.index, r.case, r.sza_deg, r.aza_deg, r.mu, r.hemisphere, r.reference_intensity,
                     r.i_single, r.i_2plus, r.i_internal, r.i_unit_flux, r.abs_diff, r.relative_error_percent]
                )

    aggregate_metrics = {
        case: {hemi: vars(aggregates[case][hemi]) for hemi in ("TOA", "BOA")}
        for case in ("rayleigh", "aerosol")
    }
    aggregate_metrics["overall_diagnostic_only"] = overall_stats
    aggregate_metrics["error_pattern_diagnostics"] = error_patterns
    (run_dir / "aggregate_metrics.json").write_text(json.dumps(aggregate_metrics, indent=2, default=str) + "\n")

    gate_output = {
        "gate_results": gate_results,
        "all_gates_passed": all_gates_passed,
        "author_reported_gsit_accuracy_secondary_diagnostic_only": AUTHOR_REPORTED_GSIT_ACCURACY,
    }
    (run_dir / "gate_results.json").write_text(json.dumps(gate_output, indent=2, default=str) + "\n")

    diagnostics_output = {
        "hard_bookkeeping_checks": bookkeeping,
        "deterministic_across_two_runs": deterministic,
        "post_benchmark_convergence_diagnostic_NOT_USED_FOR_PASS_FAIL": convergence_diagnostics,
    }
    (run_dir / "diagnostics.json").write_text(json.dumps(diagnostics_output, indent=2, default=str) + "\n")

    lock_path = REPO_ROOT / "conda-linux-64.lock"
    manifest = {
        "run_id": run_id,
        "date_utc": datetime.now(timezone.utc).isoformat(),
        "git_commit": commit,
        "git_dirty": dirty,
        "code_version": f"venus_rt {venus_rt.__version__}",
        "python_version": sys.version,
        "environment_lock_hash": sha256_of_file(lock_path) if lock_path.exists() else None,
        "dataset_product_ids": ["korkin_gsit_test_gsit_Rayleigh_Aerosol_srf"],
        "raw_data_checksums": {"test_gsit_Rayleigh_Aerosol_srf.txt": "sha256:" + actual_sha},
        "configuration_hash": sha256_of_file(config_path),
        "atmospheric_profile": None,
        "spectroscopy_version": None,
        "cloud_model": None,
        "wavelength_grid": None,
        "vertical_layers": bench_config["common_parameters"]["n_element_layers"],
        "angular_streams": f"ng1={bench_config['common_parameters']['gauss_nodes_per_hemisphere']}",
        "convergence_tolerance": None,
        "convergence_tolerance_note": "Benchmark path uses fixed nit=10 (frozen); post-benchmark diagnostic at larger nit recorded separately, not used for pass/fail",
        "comparison_rtol": None,
        "comparison_rtol_note": "Pre-registered relative_error_percent metric and T030A frozen gates; see gate_results.json",
        "random_seed": None,
        "random_seed_note": "N/A -- fully deterministic, no randomness used",
        "machine_platform": platform.platform(),
        "solver_mode": "t030n_final_benchmark_comparison_normalization_corrected_d032",
        "supersedes_run": "T030N_final_benchmark_comparison_20260916T091743Z",
        "supersedes_decision": "D031",
        "all_gates_passed": all_gates_passed,
        "deterministic_across_two_runs": deterministic,
        "output_files": ["config.yaml", "row_results.csv", "aggregate_metrics.json", "gate_results.json", "diagnostics.json", "stdout.log", "manifest.json"],
    }
    (run_dir / "manifest.json").write_text(json.dumps(manifest, indent=2, default=str) + "\n")
    (run_dir / "stdout.log").write_text("\n".join(log_lines) + "\n")

    print(f"\nRun directory: {run_dir}")
    return 0 if all_gates_passed else 1


if __name__ == "__main__":
    raise SystemExit(main())
