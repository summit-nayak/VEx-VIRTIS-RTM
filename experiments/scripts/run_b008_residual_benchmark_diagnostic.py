#!/usr/bin/env python
"""B008: residual benchmark diagnostic (TASK_QUEUE.md B008, DECISIONS.md
D032's own follow-on blocker).

**DIAGNOSTIC ONLY -- DOES NOT CHANGE PASS/FAIL.** After D032 resolved
Blocker B007 (the benchmark-output unit-flux normalization), T030N's
re-run gives 5/8 frozen gates PASS and 3/8 marginally FAIL (all three
are max-error gates: Rayleigh TOA max, Rayleigh BOA max, Aerosol BOA
max). This script investigates WHY, without touching any production
RT physics module, without loosening any frozen gate, and without
promoting VALIDATION_MATRIX.md V2 to PASS.

Governing constraints (human-operator instructions, this task):

* V2 stays FAIL; T030N stays HUMAN_REVIEW; T030 remains incomplete;
  B008 stays OPEN, regardless of what any diagnostic variant shows.
* The official Korkin GSIT configuration is ng1=8, nlr=100, nit=10,
  dtau=0.01 -- increasing nlr/nit/ng1 here is diagnostic-only and
  CANNOT by itself justify passing the frozen benchmark.
* The current official `korkins/gsit` repository documents a
  post-publication modification: multiple scattering uses only
  `xk[0:nk]`, `nk=min(2*ng1, len(xk))`, while exact single scattering
  continues to use the full moment set. For aerosol (`ng1=8`,
  `len(xk)=36`), `nk=16`. This is investigated here as
  DIAGNOSTIC B, explicitly kept distinct from the AS-PUBLISHED
  (all-moment) mathematical algorithm this project has implemented
  throughout T030C-M.

No `src/venus_rt/rt/korkin_single_layer/*.py` file is imported for
anything other than its already-validated PUBLIC functions, called
with different (diagnostic-only) arguments than the frozen benchmark
run uses. No production module is edited by this script.
"""

from __future__ import annotations

import csv
import hashlib
import json
import platform
import subprocess
import sys
import time
from dataclasses import asdict
from datetime import datetime, timezone
from pathlib import Path

import numpy as np

REPO_ROOT = Path(__file__).resolve().parents[2]

import venus_rt  # noqa: E402
from venus_rt.rt.korkin_single_layer.benchmark_adapter import (  # noqa: E402
    RowResult,
    aggregate_hemisphere_errors,
    exact_single_scattering_full,
    internal_intensity_to_unit_toa_flux,
    parse_reference_table,
    reconstruct_2plus,
    relative_error_percent,
    run_benchmark_case,
    solve_fourier_orders,
)
from venus_rt.rt.korkin_single_layer.optical_depth_grid import element_layer_grid  # noqa: E402
from venus_rt.rt.korkin_single_layer.phase_moment_scaling import apply_single_scattering_albedo_scaling  # noqa: E402
from venus_rt.rt.korkin_single_layer.quadrature import double_gauss_hemisphere_quadrature  # noqa: E402
from venus_rt.rt.korkin_single_layer.source_function_integration import (  # noqa: E402
    arbitrary_direction_source_function_integration,
)

FROZEN_T030N_ARTIFACT = REPO_ROOT / "results" / "runs" / "T030N_final_benchmark_comparison_20260916T102347Z"
BENCHMARK_CONFIG_PATH = REPO_ROOT / "experiments" / "configs" / "t030_korkin_single_layer_benchmark.yaml"
REFERENCE_TABLE_PATH = REPO_ROOT / "data" / "benchmark" / "korkin_gsit" / "test_gsit_Rayleigh_Aerosol_srf.txt"

FROZEN_GATES = {
    "rayleigh": {"toa_max": 0.02, "toa_mean": 0.02, "boa_max": 0.02, "boa_mean": 0.02},
    "aerosol": {"toa_max": 0.10, "toa_mean": 0.07, "boa_max": 0.12, "boa_mean": 0.06},
}


def log_factory(log_lines):
    def log(msg=""):
        print(msg, flush=True)
        log_lines.append(msg)

    return log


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


def sha256_of(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


# ---------------------------------------------------------------------------
# Generalized case runner: allows the phase moments used for EXACT single
# scattering and for the MULTIPLE-SCATTERING (GS + source-function
# integration) pipeline to differ, so Diagnostic B (aerosol 36-vs-16
# moment truncation) can be built purely by calling existing production
# functions with two different `xk_rt` arrays -- no production module is
# edited. When `xk_rt_single is xk_rt_ms` (or numerically identical),
# this reduces EXACTLY to `run_benchmark_case`'s own formula (verified
# below, Step 2).
# ---------------------------------------------------------------------------
def run_case_general(case_name, rows, ref_field, q, grid, mu0, xk_rt_single, xk_rt_ms, rho, nm, nit):
    gs_results = solve_fourier_orders(q, grid, mu0, xk_rt_ms, rho, nm, nit)
    mu_values = sorted({row.mu for row in rows})
    i2plus_by_mu = {}
    for mu in mu_values:
        components = np.empty(nm, dtype=float)
        for m in range(nm):
            result = arbitrary_direction_source_function_integration(q, grid, m, mu, mu0, xk_rt_ms, rho, gs_results[m])
            components[m] = result.I_2plus_boundary
        i2plus_by_mu[mu] = components

    tau0 = grid.tau0
    results = []
    for row in rows:
        phi = np.radians(row.aza_deg)
        i_single = exact_single_scattering_full(row.mu, mu0, phi, tau0, xk_rt_single)
        i_2plus = reconstruct_2plus(i2plus_by_mu[row.mu], phi)
        i_internal = i_single + i_2plus
        i_unit_flux = internal_intensity_to_unit_toa_flux(i_internal)
        ref = getattr(row, ref_field)
        results.append(
            RowResult(
                index=row.index, case=case_name, sza_deg=row.sza_deg, aza_deg=row.aza_deg, mu=row.mu,
                hemisphere=row.hemisphere, reference_intensity=ref, i_single=i_single, i_2plus=i_2plus,
                i_internal=i_internal, i_unit_flux=i_unit_flux, abs_diff=abs(i_unit_flux - ref),
                relative_error_percent=relative_error_percent(i_unit_flux, ref),
            )
        )
    return results


def gates_for(case_name, row_results):
    out = {}
    for hemi, agg_key in [("TOA", "toa"), ("BOA", "boa")]:
        agg = aggregate_hemisphere_errors(row_results, case_name, hemi)
        out[f"{agg_key}_max"] = {
            "observed": agg.max_relative_error_percent,
            "threshold": FROZEN_GATES[case_name][f"{agg_key}_max"],
            "passed": agg.max_relative_error_percent <= FROZEN_GATES[case_name][f"{agg_key}_max"],
            "worst_row_index": agg.worst_row_index,
            "worst_aza_deg": agg.worst_aza_deg,
            "worst_mu": agg.worst_mu,
        }
        out[f"{agg_key}_mean"] = {
            "observed": agg.mean_relative_error_percent,
            "threshold": FROZEN_GATES[case_name][f"{agg_key}_mean"],
            "passed": agg.mean_relative_error_percent <= FROZEN_GATES[case_name][f"{agg_key}_mean"],
        }
    return out


def row_lookup(row_results, index):
    return next(r for r in row_results if r.index == index)


def fmt_gates(g):
    return "{" + ", ".join(f"{k}={v['observed']:.5f}%" for k, v in g.items()) + "}"


def main():
    run_id = "B008_residual_benchmark_diagnostic_" + datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    run_dir = REPO_ROOT / "results" / "runs" / run_id
    run_dir.mkdir(parents=True, exist_ok=False)
    log_lines: list[str] = []
    log = log_factory(log_lines)
    t_start = time.time()

    log(f"B008 residual benchmark diagnostic run {run_id}")
    log("DIAGNOSTIC ONLY -- does not change V2/T030N/B008 status; no production module edited.")
    log("")

    # ---- Step 1: freeze / read the D032-corrected T030N artifact ----
    log("=" * 78)
    log("STEP 1: read (do not alter) the D032-corrected T030N artifact")
    log("=" * 78)
    frozen_gate_results = json.loads((FROZEN_T030N_ARTIFACT / "gate_results.json").read_text())
    frozen_aggregate_metrics = json.loads((FROZEN_T030N_ARTIFACT / "aggregate_metrics.json").read_text())
    with open(FROZEN_T030N_ARTIFACT / "row_results.csv") as f:
        frozen_rows = list(csv.DictReader(f))
    log(f"  artifact: {FROZEN_T030N_ARTIFACT.name}")
    log(f"  gate_results.json: {json.dumps(frozen_gate_results['gate_results'], indent=2)}")

    failed_gates = []
    for case in ("rayleigh", "aerosol"):
        for metric, d in frozen_gate_results["gate_results"][case].items():
            if not d["passed"]:
                failed_gates.append((case, metric, d))
    log(f"  FAILED gates ({len(failed_gates)} of 8): {[(c, m) for c, m, _ in failed_gates]}")

    # ---- Step 2: reproduce the corrected baseline, verify bitwise ----
    log("")
    log("=" * 78)
    log("STEP 2: reproduce the D032-corrected baseline; verify reproducibility")
    log("=" * 78)
    bench_config = json.loads(BENCHMARK_CONFIG_PATH.read_text())
    common = bench_config["common_parameters"]
    ng1_official, nlr_official, nit_official = common["gauss_nodes_per_hemisphere"], common["n_element_layers"], common["gauss_seidel_iterations"]
    tau0_official = common["total_optical_depth_tau0"]
    omega0 = common["single_scattering_albedo"]
    mu0 = float(np.cos(np.radians(common["solar_zenith_angle_deg"])))
    case_a, case_b = bench_config["case_A_rayleigh"], bench_config["case_B_aerosol_lambertian_surface"]
    xk_rayleigh = apply_single_scattering_albedo_scaling(case_a["phase_function_moments_xk"], omega0)
    xk_aerosol = apply_single_scattering_albedo_scaling(case_b["phase_function_moments_xk"], omega0)
    rho_rayleigh, nm_rayleigh = case_a["surface_albedo"], case_a["n_fourier_moments"]
    rho_aerosol, nm_aerosol = case_b["surface_albedo"], case_b["n_fourier_moments"]

    actual_sha = sha256_of(REFERENCE_TABLE_PATH)
    rows = parse_reference_table(REFERENCE_TABLE_PATH)
    log(f"  reference table SHA-256: {actual_sha}")
    log(f"  ng1={ng1_official}, nlr={nlr_official}, nit={nit_official}, tau0={tau0_official}, omega0={omega0}")

    q_off = double_gauss_hemisphere_quadrature(ng1_official)
    grid_off = element_layer_grid(tau0_official, nlr_official)

    t0 = time.time()
    baseline_rayleigh = run_benchmark_case("rayleigh", rows, "rayleigh_ref", q_off, grid_off, mu0, xk_rayleigh, rho_rayleigh, nm_rayleigh, nit_official)
    baseline_aerosol = run_benchmark_case("aerosol", rows, "aerosol_ref", q_off, grid_off, mu0, xk_aerosol, rho_aerosol, nm_aerosol, nit_official)
    log(f"  baseline (production run_benchmark_case) computed in {time.time() - t0:.1f}s")

    # Bitwise cross-check against the on-disk frozen artifact.
    frozen_by_case_index = {(r["case"], int(r["index"])): float(r["i_unit_flux"]) for r in frozen_rows}
    mismatches = []
    for r in baseline_rayleigh + baseline_aerosol:
        frozen_val = frozen_by_case_index[(r.case, r.index)]
        if frozen_val != r.i_unit_flux:
            mismatches.append((r.case, r.index, frozen_val, r.i_unit_flux))
    reproducible = len(mismatches) == 0
    log(f"  bitwise-identical to on-disk T030N artifact: {reproducible} ({len(mismatches)} mismatches)")
    if mismatches:
        log(f"    mismatches (first 5): {mismatches[:5]}")

    # Sanity: run_case_general with xk_single == xk_ms must reduce exactly
    # to run_benchmark_case (validates the diagnostic scaffolding itself
    # before it is trusted for Diagnostic B).
    scaffold_rayleigh = run_case_general("rayleigh", rows, "rayleigh_ref", q_off, grid_off, mu0, xk_rayleigh, xk_rayleigh, rho_rayleigh, nm_rayleigh, nit_official)
    scaffold_aerosol = run_case_general("aerosol", rows, "aerosol_ref", q_off, grid_off, mu0, xk_aerosol, xk_aerosol, rho_aerosol, nm_aerosol, nit_official)
    scaffold_ok = all(
        a.i_unit_flux == b.i_unit_flux
        for a, b in zip(scaffold_rayleigh + scaffold_aerosol, baseline_rayleigh + baseline_aerosol)
    )
    log(f"  diagnostic scaffolding (run_case_general with xk_single==xk_ms) bitwise-matches run_benchmark_case: {scaffold_ok}")

    baseline_gates = {"rayleigh": gates_for("rayleigh", baseline_rayleigh), "aerosol": gates_for("aerosol", baseline_aerosol)}
    log(f"  baseline gates (must match frozen artifact): {json.dumps({c: {k: v['observed'] for k, v in g.items()} for c, g in baseline_gates.items()}, indent=2)}")

    # ---- Step 3: Diagnostic B -- aerosol 36-vs-16-moment MS truncation ----
    log("")
    log("=" * 78)
    log("STEP 3: DIAGNOSTIC B -- aerosol 36-vs-16-moment multiple-scattering truncation")
    log("=" * 78)
    nk = min(2 * ng1_official, len(xk_aerosol))
    log(f"  nk = min(2*ng1, len(xk)) = min({2 * ng1_official}, {len(xk_aerosol)}) = {nk}")
    t0 = time.time()
    aerosol_16 = run_case_general("aerosol", rows, "aerosol_ref", q_off, grid_off, mu0, xk_aerosol, xk_aerosol[:nk], rho_aerosol, nm_aerosol, nit_official)
    log(f"  aerosol 16-moment-MS variant computed in {time.time() - t0:.1f}s")
    gates_16 = gates_for("aerosol", aerosol_16)
    log(f"  aerosol gates (16-moment MS, 36-moment exact single scattering): {json.dumps({k: v['observed'] for k, v in gates_16.items()}, indent=2)}")
    diag_b_deltas = {}
    for metric in gates_16:
        d_obs = gates_16[metric]["observed"] - baseline_gates["aerosol"][metric]["observed"]
        diag_b_deltas[metric] = {
            "baseline_36moment": baseline_gates["aerosol"][metric]["observed"],
            "truncated_16moment": gates_16[metric]["observed"],
            "delta": d_obs,
            "baseline_passed": baseline_gates["aerosol"][metric]["passed"],
            "truncated_passed": gates_16[metric]["passed"],
        }
        log(f"    {metric}: 36-moment={baseline_gates['aerosol'][metric]['observed']:.5f}%  "
            f"16-moment={gates_16[metric]['observed']:.5f}%  delta={d_obs:+.5f}pp  "
            f"({'PASS' if gates_16[metric]['passed'] else 'FAIL'} at 16-moment)")
    aerosol_16_all_pass = all(v["passed"] for v in gates_16.values())
    log(f"  Would 16-moment-MS alone flip ALL aerosol gates to PASS? {aerosol_16_all_pass}")

    # Row-level delta_I for the worst aerosol rows (both the failing BOA-max
    # worst row and the (passing) TOA-max worst row, for context).
    aerosol_worst_indices = sorted({
        baseline_gates["aerosol"]["boa_max"]["worst_row_index"],
        baseline_gates["aerosol"]["toa_max"]["worst_row_index"],
    })
    diag_b_rows = {}
    for idx in aerosol_worst_indices:
        r36 = row_lookup(baseline_aerosol, idx)
        r16 = row_lookup(aerosol_16, idx)
        diag_b_rows[idx] = {
            "case": "aerosol", "hemisphere": r36.hemisphere, "aza_deg": r36.aza_deg, "mu": r36.mu,
            "reference_intensity": r36.reference_intensity,
            "i_unit_flux_36moment": r36.i_unit_flux, "i_unit_flux_16moment": r16.i_unit_flux,
            "delta_I": r16.i_unit_flux - r36.i_unit_flux,
            "relative_error_percent_36moment": r36.relative_error_percent,
            "relative_error_percent_16moment": r16.relative_error_percent,
            "delta_relative_error_percent": r16.relative_error_percent - r36.relative_error_percent,
        }
        log(f"  row {idx} ({r36.hemisphere}, AZA={r36.aza_deg}, mu={r36.mu}): "
            f"delta_I={diag_b_rows[idx]['delta_I']:+.3e}, "
            f"delta_relative_error_percent={diag_b_rows[idx]['delta_relative_error_percent']:+.5f}pp")

    # ---- Step 4: Diagnostic C -- nit sensitivity (original project physics) ----
    log("")
    log("=" * 78)
    log("STEP 4: DIAGNOSTIC C -- nit sensitivity (ng1=8, nlr=100, full moments)")
    log("=" * 78)
    diag_c = {"rayleigh": {}, "aerosol": {}}
    nit_values = [10, 20, 30, 60]
    for case_name, ref_field, xk_rt, rho, nm, baseline_results in [
        ("rayleigh", "rayleigh_ref", xk_rayleigh, rho_rayleigh, nm_rayleigh, baseline_rayleigh),
        ("aerosol", "aerosol_ref", xk_aerosol, rho_aerosol, nm_aerosol, baseline_aerosol),
    ]:
        for nit_val in nit_values:
            if nit_val == nit_official:
                rr = baseline_results
                elapsed = 0.0
            else:
                t0 = time.time()
                rr = run_benchmark_case(case_name, rows, ref_field, q_off, grid_off, mu0, xk_rt, rho, nm, nit_val)
                elapsed = time.time() - t0
            g = gates_for(case_name, rr)
            diag_c[case_name][nit_val] = {"gates": g, "elapsed_s": elapsed}
            log(f"  {case_name} nit={nit_val} (t={elapsed:.1f}s): {fmt_gates(g)}")

    for case_name in ("rayleigh", "aerosol"):
        for metric in FROZEN_GATES[case_name]:
            v10 = diag_c[case_name][10]["gates"][metric]["observed"]
            v60 = diag_c[case_name][60]["gates"][metric]["observed"]
            log(f"  {case_name} {metric}: nit10->nit60 change = {v60 - v10:+.5f}pp "
                f"({'converged' if abs(v60 - v10) < 0.002 else 'NOT yet converged at nit=10'})")

    # ---- Step 5: Diagnostic D -- nlr (dtau) sensitivity ----
    log("")
    log("=" * 78)
    log("STEP 5: DIAGNOSTIC D -- nlr/dtau sensitivity (ng1=8, tau0=1)")
    log("=" * 78)
    diag_d = {"rayleigh": {}, "aerosol": {}}
    nlr_values_nit10 = [50, 100, 200, 500]
    nlr_values_nit_high = [100, 200]
    nit_high = 60
    for case_name, ref_field, xk_rt, rho, nm, baseline_results in [
        ("rayleigh", "rayleigh_ref", xk_rayleigh, rho_rayleigh, nm_rayleigh, baseline_rayleigh),
        ("aerosol", "aerosol_ref", xk_aerosol, rho_aerosol, nm_aerosol, baseline_aerosol),
    ]:
        diag_d[case_name]["nit10"] = {}
        for nlr_val in nlr_values_nit10:
            if nlr_val == nlr_official:
                rr = baseline_results
                elapsed = 0.0
            else:
                grid_v = element_layer_grid(tau0_official, nlr_val)
                t0 = time.time()
                rr = run_benchmark_case(case_name, rows, ref_field, q_off, grid_v, mu0, xk_rt, rho, nm, nit_official)
                elapsed = time.time() - t0
            g = gates_for(case_name, rr)
            diag_d[case_name]["nit10"][nlr_val] = {"gates": g, "elapsed_s": elapsed}
            log(f"  {case_name} nlr={nlr_val}, nit=10 (t={elapsed:.1f}s): {fmt_gates(g)}")

        diag_d[case_name][f"nit{nit_high}"] = {}
        for nlr_val in nlr_values_nit_high:
            if nlr_val == nlr_official and nit_high in diag_c[case_name]:
                rr_gates = diag_c[case_name][nit_high]["gates"]
                elapsed = 0.0
            else:
                grid_v = element_layer_grid(tau0_official, nlr_val)
                t0 = time.time()
                rr = run_benchmark_case(case_name, rows, ref_field, q_off, grid_v, mu0, xk_rt, rho, nm, nit_high)
                elapsed = time.time() - t0
                rr_gates = gates_for(case_name, rr)
            diag_d[case_name][f"nit{nit_high}"][nlr_val] = {"gates": rr_gates, "elapsed_s": elapsed}
            log(f"  {case_name} nlr={nlr_val}, nit={nit_high} (t={elapsed:.1f}s): {fmt_gates(rr_gates)}")

    # dtau scaling check for the failing metrics: is error ~ linear in dtau (~1/nlr)?
    log("")
    log("  dtau-scaling check (failing metrics only, nit=10):")
    for case_name, metric in [("rayleigh", "toa_max"), ("rayleigh", "boa_max"), ("aerosol", "boa_max")]:
        vals = {nlr_val: diag_d[case_name]["nit10"][nlr_val]["gates"][metric]["observed"] for nlr_val in nlr_values_nit10}
        log(f"    {case_name} {metric} vs nlr (dtau=1/nlr): {vals}")

    # ---- Step 6: Diagnostic E -- angular quadrature (ng1) sensitivity ----
    log("")
    log("=" * 78)
    log("STEP 6: DIAGNOSTIC E -- ng1 sensitivity (nit=10, nlr=100)")
    log("=" * 78)
    diag_e = {"rayleigh": {}, "aerosol": {}}
    ng1_values = [8, 16]
    for case_name, ref_field, xk_rt, rho, nm, baseline_results in [
        ("rayleigh", "rayleigh_ref", xk_rayleigh, rho_rayleigh, nm_rayleigh, baseline_rayleigh),
        ("aerosol", "aerosol_ref", xk_aerosol, rho_aerosol, nm_aerosol, baseline_aerosol),
    ]:
        for ng1_val in ng1_values:
            if ng1_val == ng1_official:
                rr = baseline_results
                elapsed = 0.0
            else:
                q_v = double_gauss_hemisphere_quadrature(ng1_val)
                t0 = time.time()
                rr = run_benchmark_case(case_name, rows, ref_field, q_v, grid_off, mu0, xk_rt, rho, nm, nit_official)
                elapsed = time.time() - t0
            g = gates_for(case_name, rr)
            diag_e[case_name][ng1_val] = {"gates": g, "elapsed_s": elapsed}
            log(f"  {case_name} ng1={ng1_val} (t={elapsed:.1f}s): {fmt_gates(g)}")

    # ---- Step 7: error-source attribution (heuristic decomposition) ----
    log("")
    log("=" * 78)
    log("STEP 7: error-source attribution (heuristic, kept as SEPARATE numbers)")
    log("=" * 78)
    attribution = {}
    for case_name, metric in [("rayleigh", "toa_max"), ("rayleigh", "boa_max"), ("aerosol", "boa_max")]:
        baseline_val = baseline_gates[case_name][metric]["observed"]
        iter_contrib = abs(diag_c[case_name][60]["gates"][metric]["observed"] - diag_c[case_name][10]["gates"][metric]["observed"])
        dtau_contrib = abs(diag_d[case_name]["nit10"][500]["gates"][metric]["observed"] - diag_d[case_name]["nit10"][100]["gates"][metric]["observed"])
        angular_contrib = abs(diag_e[case_name][16]["gates"][metric]["observed"] - diag_e[case_name][8]["gates"][metric]["observed"])
        moment_contrib = abs(diag_b_deltas[metric]["delta"]) if case_name == "aerosol" and metric in diag_b_deltas else 0.0
        explained = iter_contrib + dtau_contrib + angular_contrib + moment_contrib
        attribution[f"{case_name}_{metric}"] = {
            "observed_excess_above_threshold_pp": baseline_val - FROZEN_GATES[case_name][metric],
            "finite_gs_iteration_contribution_pp": iter_contrib,
            "optical_depth_discretization_contribution_pp": dtau_contrib,
            "angular_quadrature_contribution_pp": angular_contrib,
            "aerosol_moment_truncation_contribution_pp": moment_contrib,
            "sum_of_measured_contributions_pp": explained,
            "note": "these are magnitudes of independent one-factor-at-a-time perturbations from the baseline, NOT a rigorous orthogonal error budget; they are not guaranteed to add linearly or to fully explain the observed baseline error.",
        }
        log(f"  {case_name} {metric}: iter={iter_contrib:.5f}pp, dtau={dtau_contrib:.5f}pp, "
            f"angular={angular_contrib:.5f}pp, moment_trunc={moment_contrib:.5f}pp, sum={explained:.5f}pp")

    # ---- Step 8: Rayleigh / Aerosol special diagnoses (worst rows) ----
    log("")
    log("=" * 78)
    log("STEP 8: Rayleigh/Aerosol worst-row special diagnosis")
    log("=" * 78)
    special = {}
    for case_name, worst_idx, hemi_label in [
        ("rayleigh", baseline_gates["rayleigh"]["toa_max"]["worst_row_index"], "TOA_max"),
        ("rayleigh", baseline_gates["rayleigh"]["boa_max"]["worst_row_index"], "BOA_max"),
        ("aerosol", baseline_gates["aerosol"]["boa_max"]["worst_row_index"], "BOA_max"),
    ]:
        baseline_results = baseline_rayleigh if case_name == "rayleigh" else baseline_aerosol
        r = row_lookup(baseline_results, worst_idx)
        special[f"{case_name}_{hemi_label}"] = {
            "row_index": worst_idx, "aza_deg": r.aza_deg, "mu": r.mu, "hemisphere": r.hemisphere,
            "reference_intensity": r.reference_intensity, "i_single": r.i_single, "i_2plus": r.i_2plus,
            "i_internal": r.i_internal, "i_unit_flux": r.i_unit_flux, "abs_diff": r.abs_diff,
            "relative_error_percent": r.relative_error_percent,
            "single_scattering_fraction_of_internal": r.i_single / r.i_internal,
            "two_plus_fraction_of_internal": r.i_2plus / r.i_internal,
        }
        log(f"  {case_name} {hemi_label} worst row {worst_idx}: i_single={r.i_single:.6f} "
            f"({r.i_single / r.i_internal:.1%} of internal), i_2plus={r.i_2plus:.6f} "
            f"({r.i_2plus / r.i_internal:.1%} of internal), rel_err={r.relative_error_percent:.5f}%")

    # ---- Step 9: version-target summary ----
    log("")
    log("=" * 78)
    log("STEP 9: version-target distinction (AS-PUBLISHED vs CURRENT-REPO)")
    log("=" * 78)
    log("  AS-PUBLISHED (all 36 moments in multiple scattering): this project's T030C-M implementation,")
    log("  the frozen benchmark_adapter.py, and the D032-corrected T030N result above.")
    log("  CURRENT-REPO (nk=min(2*ng1,len(xk)) moment truncation in multiple scattering only,")
    log("  exact single scattering unaffected): Diagnostic B above, NOT implemented in production code.")
    log(f"  Aerosol gates under CURRENT-REPO 16-moment truncation, all-pass: {aerosol_16_all_pass}")
    log("  Rayleigh has only 3 moments (< 2*ng1=16), so nk=min(16,3)=3 -- the truncation is a no-op for")
    log("  Rayleigh; its own residual (if any) is UNRELATED to this modification.")

    elapsed_total = time.time() - t_start
    log("")
    log(f"Total diagnostic runtime: {elapsed_total:.1f}s")

    # ---- Write artifact ----
    commit = git_commit()
    dirty = git_dirty()
    output = {
        "run_id": run_id,
        "task": "B008",
        "purpose": "diagnostic only -- does not change V2/T030N/B008 status",
        "git_commit": commit,
        "git_dirty": dirty,
        "reference_table_sha256": actual_sha,
        "frozen_t030n_artifact": FROZEN_T030N_ARTIFACT.name,
        "step1_frozen_gate_results": frozen_gate_results,
        "step2_baseline_reproducibility": {
            "bitwise_identical_to_frozen_artifact": reproducible,
            "n_mismatches": len(mismatches),
            "diagnostic_scaffolding_matches_production": scaffold_ok,
            "baseline_gates": baseline_gates,
        },
        "step3_diagnostic_B_aerosol_moment_truncation": {
            "nk": nk,
            "gate_deltas": diag_b_deltas,
            "row_deltas": diag_b_rows,
            "all_aerosol_gates_pass_at_16_moments": aerosol_16_all_pass,
        },
        "step4_diagnostic_C_nit_sensitivity": diag_c,
        "step5_diagnostic_D_nlr_sensitivity": diag_d,
        "step6_diagnostic_E_ng1_sensitivity": diag_e,
        "step7_error_source_attribution": attribution,
        "step8_special_worst_row_diagnosis": special,
        "elapsed_total_s": elapsed_total,
    }
    (run_dir / "b008_diagnostic_results.json").write_text(json.dumps(output, indent=2, default=str) + "\n")
    manifest = {
        "run_id": run_id,
        "date_utc": datetime.now(timezone.utc).isoformat(),
        "git_commit": commit,
        "git_dirty": dirty,
        "code_version": f"venus_rt {venus_rt.__version__}",
        "python_version": sys.version,
        "machine_platform": platform.platform(),
        "purpose": "B008 residual benchmark diagnostic -- see DECISIONS.md / TASK_QUEUE.md B008. Does not alter production code, benchmark config, or pass/fail status.",
        "output_files": ["b008_diagnostic_results.json", "stdout.log"],
    }
    (run_dir / "manifest.json").write_text(json.dumps(manifest, indent=2, default=str) + "\n")
    (run_dir / "stdout.log").write_text("\n".join(log_lines) + "\n")
    print(f"\nRun directory: {run_dir}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
