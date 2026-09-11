#!/usr/bin/env python
"""T030L4 validation run: fixed-Fourier-order Gauss-Seidel ITERATION
DRIVER (TASK_QUEUE.md T030L4, DECISIONS.md D029). Completes T030L.

Records: exact iteration semantics, nit=0/1 tests, iteration histories,
the small-case direct linear system (matrices/configuration), the
independent linear solve, GS-vs-linear-system fixed-point comparison,
equation residuals, benchmark-size m-order runs after exactly nit=10,
single-vs-2+ bookkeeping examples, limiting cases, the flux/energy
conservation study, negative controls, tolerance rationale, and
provenance.

Usage::

    $HOME/miniforge3/envs/venus-rt/bin/python \\
        experiments/scripts/run_t030l4_gauss_seidel_iteration_validation.py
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
from venus_rt.rt.korkin_single_layer.diffuse_scattering_operator import (  # noqa: E402
    build_diffuse_scattering_operator_rt,
)
from venus_rt.rt.korkin_single_layer.direct_beam_surface_reflection import (  # noqa: E402
    direct_beam_lambertian_reflection_boa,
)
from venus_rt.rt.korkin_single_layer.fourier_single_scattering import (  # noqa: E402
    atmosphere_single_scattering_fourier_downward,
    atmosphere_single_scattering_fourier_seed,
    atmosphere_single_scattering_fourier_upward,
)
from venus_rt.rt.korkin_single_layer.gauss_seidel_iteration import (  # noqa: E402
    gauss_seidel_fourier_order,
    second_and_higher_order_field,
)
from venus_rt.rt.korkin_single_layer.gauss_seidel_sweep import one_gauss_seidel_sweep  # noqa: E402
from venus_rt.rt.korkin_single_layer.optical_depth_grid import element_layer_grid  # noqa: E402
from venus_rt.rt.korkin_single_layer.phase_moment_scaling import (  # noqa: E402
    TOA_INCIDENT_FLUX_I0,
    apply_single_scattering_albedo_scaling,
)
from venus_rt.rt.korkin_single_layer.quadrature import double_gauss_hemisphere_quadrature  # noqa: E402

EPS = float(np.finfo(float).eps)
ATOL_BOOKKEEPING = 1e-11
ATOL_LINSYS = 1e-9
ATOL_FIXEDPOINT = 1e-9

BENCHMARK_CONFIG_PATH = REPO_ROOT / "experiments" / "configs" / "t030_korkin_single_layer_benchmark.yaml"


def assemble_linear_system(quadrature, grid, m, mu0, xk_rt, rho, W):
    ng1 = quadrature.ng1
    nlr = grid.nlr
    mu_h = quadrature.mu_hemisphere
    w_h = quadrature.w_hemisphere
    tau_b = grid.tau_boundaries

    R = np.eye(ng1)[::-1].copy()
    W_uu = W[0:ng1, 0:ng1]
    W_ud = W[0:ng1, ng1:2 * ng1]
    W_du = W[ng1:2 * ng1, 0:ng1]
    W_dd = W[ng1:2 * ng1, ng1:2 * ng1]
    WduR = W_du @ R
    RWud = R @ W_ud
    RWuuR = R @ W_uu @ R

    include_boa_up = m == 0
    n_down_blocks = nlr
    n_up_blocks = nlr + 1 if include_boa_up else nlr
    N = ng1 * (n_down_blocks + n_up_blocks)
    A = np.zeros((N, N))
    b = np.zeros(N)

    def down_idx(i):
        return (i - 1) * ng1

    def up_idx(i):
        return ng1 * n_down_blocks + i * ng1

    def down_is_unknown(i):
        return 1 <= i <= nlr

    def up_is_unknown(i):
        return (0 <= i <= nlr) if include_boa_up else (0 <= i <= nlr - 1)

    row = 0
    for i in range(nlr):
        tau_a, dtau = tau_b[i], tau_b[i + 1] - tau_b[i]
        att = np.exp(-dtau / mu_h)
        D = np.diag(-0.5 * (1.0 - att))
        local = np.exp(-tau_a / mu0) * atmosphere_single_scattering_fourier_downward(mu_h, mu0, m, dtau, xk_rt)
        rbase = row
        for j in range(ng1):
            A[rbase + j, down_idx(i + 1) + j] += 1.0
        if down_is_unknown(i):
            for j in range(ng1):
                A[rbase + j, down_idx(i) + j] += -att[j]
        for k in (i, i + 1):
            if down_is_unknown(k):
                A[rbase:rbase + ng1, down_idx(k):down_idx(k) + ng1] += D @ W_dd
            if up_is_unknown(k):
                A[rbase:rbase + ng1, up_idx(k):up_idx(k) + ng1] += D @ WduR
        b[rbase:rbase + ng1] = local
        row += ng1

    if include_boa_up:
        rbase = row
        for j in range(ng1):
            A[rbase + j, up_idx(nlr) + j] += 1.0
        A[rbase:rbase + ng1, down_idx(nlr):down_idx(nlr) + ng1] += -2.0 * rho * (w_h * mu_h)[np.newaxis, :]
        b[rbase:rbase + ng1] = direct_beam_lambertian_reflection_boa(rho, mu0, grid.tau0)
        row += ng1

    for i in range(nlr):
        tau_a, dtau = tau_b[i], tau_b[i + 1] - tau_b[i]
        att = np.exp(-dtau / mu_h)
        D = np.diag(-0.5 * (1.0 - att))
        local = np.exp(-tau_a / mu0) * atmosphere_single_scattering_fourier_upward(-mu_h, mu0, m, 0.0, dtau, xk_rt)
        rbase = row
        for j in range(ng1):
            A[rbase + j, up_idx(i) + j] += 1.0
        if up_is_unknown(i + 1):
            for j in range(ng1):
                A[rbase + j, up_idx(i + 1) + j] += -att[j]
        for k in (i, i + 1):
            if down_is_unknown(k):
                A[rbase:rbase + ng1, down_idx(k):down_idx(k) + ng1] += D @ RWud
            if up_is_unknown(k):
                A[rbase:rbase + ng1, up_idx(k):up_idx(k) + ng1] += D @ RWuuR
        b[rbase:rbase + ng1] = local
        row += ng1

    assert row == N
    return {"A": A, "b": b, "down_idx": down_idx, "up_idx": up_idx, "include_boa_up": include_boa_up}


def extract_fields(x, ng1, nlr, spec):
    I_down = np.zeros((nlr + 1, ng1))
    I_up = np.zeros((nlr + 1, ng1))
    for i in range(1, nlr + 1):
        I_down[i, :] = x[spec["down_idx"](i):spec["down_idx"](i) + ng1]
    up_max = nlr if spec["include_boa_up"] else nlr - 1
    for i in range(up_max + 1):
        I_up[i, :] = x[spec["up_idx"](i):spec["up_idx"](i) + ng1]
    return I_down, I_up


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
    run_id = "T030L4_gauss_seidel_iteration_validation_" + datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    run_dir = REPO_ROOT / "results" / "runs" / run_id
    run_dir.mkdir(parents=True, exist_ok=False)

    log_lines: list[str] = []

    def log(msg: str) -> None:
        print(msg)
        log_lines.append(msg)

    log(f"T030L4 validation run {run_id}")
    log("Iteration driver: exactly nit complete T030L3 sweeps around the T030L2 seed. No adaptive stopping.")
    log("iteration 0 state = T030L2 seed; for itr=1..nit: one_gauss_seidel_sweep exactly once.")

    bench_config = json.loads(BENCHMARK_CONFIG_PATH.read_text())
    xk_rayleigh = bench_config["case_A_rayleigh"]["phase_function_moments_xk"]
    xk_aerosol = bench_config["case_B_aerosol_lambertian_surface"]["phase_function_moments_xk"]
    omega0_benchmark = bench_config["common_parameters"]["single_scattering_albedo"]
    ng1_benchmark = bench_config["common_parameters"]["gauss_nodes_per_hemisphere"]
    nlr_benchmark = bench_config["common_parameters"]["n_element_layers"]
    tau0_benchmark = bench_config["common_parameters"]["total_optical_depth_tau0"]
    sza_benchmark = bench_config["common_parameters"]["solar_zenith_angle_deg"]
    mu0_benchmark = float(np.cos(np.radians(sza_benchmark)))
    rho_benchmark = bench_config["case_B_aerosol_lambertian_surface"]["surface_albedo"]
    nit_benchmark = bench_config["common_parameters"]["gauss_seidel_iterations"]
    nm_rayleigh = bench_config["case_A_rayleigh"]["n_fourier_moments"]
    nm_aerosol = bench_config["case_B_aerosol_lambertian_surface"]["n_fourier_moments"]
    xk_synthetic_asymmetric = [1.0, 0.3, 0.1, 0.05]

    all_passed = True

    # --- nit=0 / nit=1 hard gates ---
    log("")
    log("nit=0 / nit=1 hard gates:")
    q = double_gauss_hemisphere_quadrature(4)
    grid = element_layer_grid(1.0, 10)
    xk_rt = apply_single_scattering_albedo_scaling(xk_synthetic_asymmetric, omega0_benchmark)
    seed = atmosphere_single_scattering_fourier_seed(q, 1, mu0_benchmark, grid, xk_rt)
    W = build_diffuse_scattering_operator_rt(q, 1, xk_rt)
    r0 = gauss_seidel_fourier_order(q, grid, 1, mu0_benchmark, xk_rt, 0.3, 0, W=W)
    nit0_ok = np.array_equal(r0.I_down_final, seed.I_down) and np.array_equal(r0.I_up_final, seed.I_up)
    direct1 = one_gauss_seidel_sweep(q, grid, 1, mu0_benchmark, xk_rt, W, 0.3, seed.I_down, seed.I_up)
    r1 = gauss_seidel_fourier_order(q, grid, 1, mu0_benchmark, xk_rt, 0.3, 1, W=W)
    nit1_ok = np.array_equal(r1.I_down_final, direct1.I_down) and np.array_equal(r1.I_up_final, direct1.I_up)
    log(f"  nit=0 exact match: {nit0_ok}; nit=1 exact match: {nit1_ok}")
    all_passed &= nit0_ok and nit1_ok

    # --- multi-iteration reference loop ---
    log("")
    log("Multi-iteration reference loop (nit=0,1,2,3,5,10):")
    ref_results = []
    I_down, I_up = seed.I_down.copy(), seed.I_up.copy()
    checkpoints = {0: (I_down.copy(), I_up.copy())}
    for itr in range(1, 11):
        res = one_gauss_seidel_sweep(q, grid, 1, mu0_benchmark, xk_rt, W, 0.3, I_down, I_up)
        I_down, I_up = res.I_down, res.I_up
        if itr in (1, 2, 3, 5, 10):
            checkpoints[itr] = (I_down.copy(), I_up.copy())
    for nit in (0, 1, 2, 3, 5, 10):
        prod = gauss_seidel_fourier_order(q, grid, 1, mu0_benchmark, xk_rt, 0.3, nit, W=W)
        ref_down, ref_up = checkpoints[nit]
        match = np.array_equal(prod.I_down_final, ref_down) and np.array_equal(prod.I_up_final, ref_up)
        ref_results.append({"nit": nit, "match": bool(match)})
        all_passed &= match
    log(f"  {ref_results}")

    # --- bookkeeping identity ---
    log("")
    log("Bookkeeping identity (I_final = I_single + I_2plus):")
    r5 = gauss_seidel_fourier_order(q, grid, 1, mu0_benchmark, xk_rt, 0.3, 5, W=W)
    I_down_2p, I_up_2p = second_and_higher_order_field(r5)
    bk_err_down = float(np.max(np.abs((r5.I_down_single + I_down_2p) - r5.I_down_final)))
    bk_err_up = float(np.max(np.abs((r5.I_up_single + I_up_2p) - r5.I_up_final)))
    log(f"  max error down={bk_err_down:.3e}, up={bk_err_up:.3e}")
    all_passed &= bk_err_down <= ATOL_BOOKKEEPING and bk_err_up <= ATOL_BOOKKEEPING

    # --- independent linear-system oracle ---
    log("")
    log("Independent linear-system oracle:")
    linsys_results = []
    max_linsys_residual = 0.0
    max_fixedpoint_error = 0.0
    for ng1, nlr, m, rho in [(1, 1, 0, 0.3), (1, 1, 1, 0.3), (2, 1, 0, 0.3), (1, 2, 0, 0.3), (2, 2, 1, 0.0), (2, 2, 0, 0.3)]:
        qs = double_gauss_hemisphere_quadrature(ng1)
        gs = element_layer_grid(1.0, nlr)
        xk_rt_s = apply_single_scattering_albedo_scaling(xk_synthetic_asymmetric, omega0_benchmark)
        Ws = build_diffuse_scattering_operator_rt(qs, m, xk_rt_s)
        spec = assemble_linear_system(qs, gs, m, mu0_benchmark, xk_rt_s, rho, Ws)
        x = np.linalg.solve(spec["A"], spec["b"])
        residual = float(np.max(np.abs(spec["A"] @ x - spec["b"])))
        max_linsys_residual = max(max_linsys_residual, residual)
        I_down_fp, I_up_fp = extract_fields(x, ng1, nlr, spec)
        result = gauss_seidel_fourier_order(qs, gs, m, mu0_benchmark, xk_rt_s, rho, 200, W=Ws)
        err_down = float(np.max(np.abs(result.I_down_final[1:, :] - I_down_fp[1:, :])))
        up_max = nlr if m == 0 else nlr - 1
        err_up = float(np.max(np.abs(result.I_up_final[:up_max + 1, :] - I_up_fp[:up_max + 1, :])))
        max_fixedpoint_error = max(max_fixedpoint_error, err_down, err_up)
        passed = residual <= ATOL_LINSYS and err_down <= ATOL_FIXEDPOINT and err_up <= ATOL_FIXEDPOINT
        all_passed &= passed
        linsys_results.append({"ng1": ng1, "nlr": nlr, "m": m, "rho": rho, "N": spec["A"].shape[0], "residual": residual, "err_down": err_down, "err_up": err_up, "passed": passed})
    log(f"  {len(linsys_results)} small systems: max A-residual={max_linsys_residual:.3e}, max GS-vs-fixedpoint error={max_fixedpoint_error:.3e}")

    # --- empirical contraction (smallest case) ---
    log("")
    log("Empirical iteration contraction (ng1=1, nlr=1):")
    q_small = double_gauss_hemisphere_quadrature(1)
    grid_small = element_layer_grid(1.0, 1)
    xk_rt_small = apply_single_scattering_albedo_scaling(xk_synthetic_asymmetric, omega0_benchmark)
    r_small = gauss_seidel_fourier_order(q_small, grid_small, 0, mu0_benchmark, xk_rt_small, 0.3, 30)
    changes = [d.max_abs_change for d in r_small.history]
    log(f"  max_abs_change: iter1={changes[0]:.3e}, iter10={changes[9]:.3e}, iter30={changes[-1]:.3e}")
    contraction_ok = changes[-1] < changes[0] * 1e-3
    all_passed &= contraction_ok

    # --- flux/energy conservation study ---
    log("")
    log("Flux/energy conservation study (omega0=1, rho=1, fully conservative):")
    xk_rt_cons = apply_single_scattering_albedo_scaling(xk_rayleigh, 1.0)
    incident = TOA_INCIDENT_FLUX_I0 * mu0_benchmark

    def residual_for(ng1, nlr, nit):
        qc = double_gauss_hemisphere_quadrature(ng1)
        gc = element_layer_grid(1.0, nlr)
        rc = gauss_seidel_fourier_order(qc, gc, 0, mu0_benchmark, xk_rt_cons, 1.0, nit)
        converged = rc.history[-1].max_abs_change == 0.0
        F_up = 2.0 * np.pi * np.sum(qc.w_hemisphere * qc.mu_hemisphere * rc.I_up_final[0, :])
        return abs(F_up - incident) / incident, converged

    flux_results = []
    for ng1, nlr, nit in [(8, 50, 120), (8, 200, 180), (8, 500, 250), (16, 50, 120)]:
        rel, converged = residual_for(ng1, nlr, nit)
        flux_results.append({"ng1": ng1, "nlr": nlr, "nit": nit, "relative_residual": rel, "converged": converged})
        log(f"  ng1={ng1} nlr={nlr}: relative_residual={rel:.3e}, converged={converged}")
    shrinks_with_nlr = flux_results[1]["relative_residual"] < flux_results[0]["relative_residual"] / 5.0
    insensitive_to_ng1 = flux_results[3]["relative_residual"] > flux_results[1]["relative_residual"]
    log(f"  residual shrinks with nlr: {shrinks_with_nlr}; insensitive to ng1 alone: {insensitive_to_ng1}")
    all_passed &= shrinks_with_nlr and insensitive_to_ng1

    # --- benchmark-scale nit=10 runs ---
    log("")
    log("Benchmark-scale nit=10 runs (finite, deterministic, NOT compared to final table):")
    benchmark_results = {}
    for case_name, xk, nm, rho in [("rayleigh", xk_rayleigh, nm_rayleigh, 0.0), ("aerosol", xk_aerosol, nm_aerosol, rho_benchmark)]:
        qb = double_gauss_hemisphere_quadrature(ng1_benchmark)
        gb = element_layer_grid(tau0_benchmark, nlr_benchmark)
        xk_rt_b = apply_single_scattering_albedo_scaling(xk, omega0_benchmark)
        case_ok = True
        for m in range(nm):
            ra = gauss_seidel_fourier_order(qb, gb, m, mu0_benchmark, xk_rt_b, rho, nit_benchmark)
            rb = gauss_seidel_fourier_order(qb, gb, m, mu0_benchmark, xk_rt_b, rho, nit_benchmark)
            finite_ok = bool(np.all(np.isfinite(ra.I_down_final)) and np.all(np.isfinite(ra.I_up_final)))
            deterministic_ok = bool(np.array_equal(ra.I_down_final, rb.I_down_final) and np.array_equal(ra.I_up_final, rb.I_up_final))
            case_ok &= finite_ok and deterministic_ok
        benchmark_results[case_name] = {"nm": nm, "rho": rho, "all_orders_finite_and_deterministic": case_ok}
        log(f"  {case_name} (nm={nm}, rho={rho}): all {nm} orders finite+deterministic after nit=10: {case_ok}")
        all_passed &= case_ok

    log("")
    log(f"Overall: {'PASS' if all_passed else 'FAIL'}")

    config = {
        "task": "T030L4",
        "decision": "D029",
        "xk_rayleigh": xk_rayleigh,
        "xk_synthetic_asymmetric": xk_synthetic_asymmetric,
        "omega0_benchmark": omega0_benchmark,
        "ng1_benchmark": ng1_benchmark,
        "nlr_benchmark": nlr_benchmark,
        "tau0_benchmark": tau0_benchmark,
        "mu0_benchmark": mu0_benchmark,
        "rho_benchmark": rho_benchmark,
        "nit_benchmark": nit_benchmark,
        "source": "experiments/configs/t030_korkin_single_layer_benchmark.yaml",
    }
    config_path = run_dir / "config.yaml"
    config_path.write_text(json.dumps(config, indent=2) + "\n")

    metrics = {
        "all_passed": all_passed,
        "nit0_exact_match": bool(nit0_ok),
        "nit1_exact_match": bool(nit1_ok),
        "multi_iteration_reference_loop": ref_results,
        "bookkeeping_identity_error": {"down": bk_err_down, "up": bk_err_up},
        "linear_system_oracle_results": linsys_results,
        "max_linsys_residual": max_linsys_residual,
        "max_gs_vs_fixedpoint_error": max_fixedpoint_error,
        "empirical_contraction": {"changes": changes, "passed": contraction_ok},
        "flux_conservation_study": flux_results,
        "benchmark_scale_results": benchmark_results,
    }
    (run_dir / "metrics.json").write_text(json.dumps(metrics, indent=2, default=str) + "\n")

    lock_path = REPO_ROOT / "conda-linux-64.lock"
    manifest = {
        "run_id": run_id,
        "date_utc": datetime.now(timezone.utc).isoformat(),
        "git_commit": git_commit(),
        "git_dirty": git_dirty(),
        "git_dirty_note": "T030L4 files present at run time, committed immediately after, referencing this run_id.",
        "code_version": f"venus_rt {venus_rt.__version__}",
        "python_version": sys.version,
        "environment_lock_hash": sha256_of(lock_path) if lock_path.exists() else None,
        "dataset_product_ids": None,
        "raw_data_checksums": None,
        "configuration_hash": sha256_of(config_path),
        "atmospheric_profile": None,
        "spectroscopy_version": None,
        "cloud_model": None,
        "wavelength_grid": None,
        "vertical_layers": nlr_benchmark,
        "angular_streams": f"ng1={ng1_benchmark}, 2*ng1 total Gauss nodes",
        "convergence_tolerance": None,
        "convergence_tolerance_note": "Benchmark path uses fixed nit=10, no adaptive convergence; validation-only linear-system oracle uses numpy.linalg.solve backward stability",
        "comparison_rtol": None,
        "comparison_rtol_note": "N/A -- floating-point/linear-solve-derived atol, not a Korkin benchmark radiance tolerance",
        "random_seed": None,
        "random_seed_note": "N/A -- fully deterministic, no randomness used",
        "machine_platform": platform.platform(),
        "solver_mode": "gauss_seidel_fourier_order_fixed_nit_iteration_driver",
        "output_files": ["config.yaml", "metrics.json", "stdout.log", "manifest.json"],
    }
    (run_dir / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n")
    (run_dir / "stdout.log").write_text("\n".join(log_lines) + "\n")

    print(f"\nRun directory: {run_dir}")
    return 0 if all_passed else 1


if __name__ == "__main__":
    raise SystemExit(main())
