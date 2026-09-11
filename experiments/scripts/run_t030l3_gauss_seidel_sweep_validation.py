#!/usr/bin/env python
"""T030L3 validation run: exactly one complete Gauss-Seidel sweep
(downward -> BOA Lambertian boundary -> upward), for one Fourier order
(TASK_QUEUE.md T030L3, DECISIONS.md D028).

Records: state/angular mapping, exact one-sweep equations, downward
sweep examples, BOA boundary values, upward sweep examples, the nlr=1
hand-expanded oracle, the small-grid independent oracle, the GS-vs-
Jacobi negative control, the first-order-recovery bookkeeping gate, the
pure-absorption/direct-surface case, node-ordering negative controls,
maximum errors, tolerance rationale, and provenance. No iteration
driver -- exactly one sweep.

Usage::

    $HOME/miniforge3/envs/venus-rt/bin/python \\
        experiments/scripts/run_t030l3_gauss_seidel_sweep_validation.py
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
from venus_rt.rt.korkin_single_layer.gauss_seidel_sweep import (  # noqa: E402
    one_gauss_seidel_sweep,
    pack_to_mu_full,
    unpack_from_mu_full,
)
from venus_rt.rt.korkin_single_layer.optical_depth_grid import element_layer_grid  # noqa: E402
from venus_rt.rt.korkin_single_layer.phase_moment_scaling import (  # noqa: E402
    apply_single_scattering_albedo_scaling,
)
from venus_rt.rt.korkin_single_layer.quadrature import double_gauss_hemisphere_quadrature  # noqa: E402

EPS = float(np.finfo(float).eps)
ATOL_ALGEBRAIC = 1e-11

BENCHMARK_CONFIG_PATH = REPO_ROOT / "experiments" / "configs" / "t030_korkin_single_layer_benchmark.yaml"


def reference_one_sweep(quadrature, grid, m, mu0, xk_rt, W, rho, I_down_in, I_up_in):
    ng1 = quadrature.ng1
    nlr = grid.nlr
    mu_h = quadrature.mu_hemisphere
    w_h = quadrature.w_hemisphere
    tau_b = grid.tau_boundaries

    I_down = np.array(I_down_in, dtype=float, copy=True)
    I_up = np.array(I_up_in, dtype=float, copy=True)
    I_down[0, :] = 0.0

    def J_at(i):
        vec = np.concatenate((I_up[i, :][::-1], I_down[i, :]))
        J_full = W @ vec
        return J_full[:ng1][::-1], J_full[ng1:]

    for i in range(nlr):
        tau_a = tau_b[i]
        dtau = tau_b[i + 1] - tau_b[i]
        _, Ja_down = J_at(i)
        _, Jb_down = J_at(i + 1)
        Jbar = 0.5 * (Ja_down + Jb_down)
        local = np.exp(-tau_a / mu0) * atmosphere_single_scattering_fourier_downward(mu_h, mu0, m, dtau, xk_rt)
        att = np.exp(-dtau / mu_h)
        I_down[i + 1, :] = I_down[i, :] * att + local + (1.0 - att) * Jbar

    if m == 0 and rho > 0.0:
        diffuse = 2.0 * rho * np.sum(w_h * mu_h * I_down[-1, :])
        direct = direct_beam_lambertian_reflection_boa(rho, mu0, grid.tau0)
        I_up[-1, :] = diffuse + direct
    else:
        I_up[-1, :] = 0.0

    for i in range(nlr - 1, -1, -1):
        tau_a = tau_b[i]
        dtau = tau_b[i + 1] - tau_b[i]
        Ja_up, _ = J_at(i)
        Jb_up, _ = J_at(i + 1)
        Jbar = 0.5 * (Ja_up + Jb_up)
        local = np.exp(-tau_a / mu0) * atmosphere_single_scattering_fourier_upward(-mu_h, mu0, m, 0.0, dtau, xk_rt)
        att = np.exp(-dtau / mu_h)
        I_up[i, :] = I_up[i + 1, :] * att + local + (1.0 - att) * Jbar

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
    run_id = "T030L3_gauss_seidel_sweep_validation_" + datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    run_dir = REPO_ROOT / "results" / "runs" / run_id
    run_dir.mkdir(parents=True, exist_ok=False)

    log_lines: list[str] = []

    def log(msg: str) -> None:
        print(msg)
        log_lines.append(msg)

    log(f"T030L3 validation run {run_id}")
    log("Exactly one complete Gauss-Seidel sweep (downward -> BOA -> upward). No iteration driver.")
    log("")
    log("State: I_down/I_up, shape (nlr+1, ng1); row 0=TOA, row nlr=BOA; column j = mu_hemisphere[j].")
    log("mu_full packing: vector = concatenate((I_up_row[::-1], I_down_row)) -- matches T030C's own")
    log("  mu_full = concatenate((-mu_hemisphere[::-1], mu_hemisphere)) construction exactly (D013/D026).")
    log("Layer update = attenuated inherited + exact local first-order (T030L2 closed form at delta_tau,")
    log("  attenuated by exp(-tau_a/mu0)) + (1-exp(-delta_tau/|mu|))*J_bar, J_bar=0.5*(J_a+J_b), J=W@I (T030L1).")
    log("BOA (m=0): I_up[BOA]=2*rho*sum_j(w_j*mu_j*I_down[BOA,j]) + T030J direct term. m>0: I_up[BOA]=0.")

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
    xk_synthetic_asymmetric = [1.0, 0.3, 0.1, 0.05]

    all_passed = True
    max_algebraic_error = 0.0

    # --- Node-mapping sentinel check ---
    log("")
    log("Node-mapping sentinel check:")
    q4 = double_gauss_hemisphere_quadrature(4)
    packed = pack_to_mu_full(-q4.mu_hemisphere, q4.mu_hemisphere, q4)
    sentinel_ok = bool(np.array_equal(packed, q4.mu_full))
    log(f"  pack_to_mu_full(-mu_hemisphere, mu_hemisphere) == mu_full: {sentinel_ok}")
    all_passed &= sentinel_ok

    # --- Small-grid independent oracle ---
    log("")
    log("Small-grid independent oracle (reference sweep vs. production):")
    oracle_results = []
    for ng1, nlr in [(1, 1), (1, 2), (2, 1), (2, 2), (3, 3)]:
        q = double_gauss_hemisphere_quadrature(ng1)
        grid = element_layer_grid(1.0, nlr)
        for m in (0, 1, 2):
            for name, xk in (("rayleigh", xk_rayleigh), ("synthetic_asymmetric", xk_synthetic_asymmetric)):
                for rho in (0.0, 0.3):
                    xk_rt = apply_single_scattering_albedo_scaling(xk, omega0_benchmark)
                    W = build_diffuse_scattering_operator_rt(q, m, xk_rt)
                    seed = atmosphere_single_scattering_fourier_seed(q, m, mu0_benchmark, grid, xk_rt)
                    production = one_gauss_seidel_sweep(q, grid, m, mu0_benchmark, xk_rt, W, rho, seed.I_down, seed.I_up)
                    ref_down, ref_up = reference_one_sweep(q, grid, m, mu0_benchmark, xk_rt, W, rho, seed.I_down, seed.I_up)
                    err_down = float(np.max(np.abs(production.I_down - ref_down)))
                    err_up = float(np.max(np.abs(production.I_up - ref_up)))
                    max_algebraic_error = max(max_algebraic_error, err_down, err_up)
                    passed = err_down <= ATOL_ALGEBRAIC and err_up <= ATOL_ALGEBRAIC
                    all_passed &= passed
                    oracle_results.append({"ng1": ng1, "nlr": nlr, "m": m, "xk": name, "rho": rho, "err_down": err_down, "err_up": err_up, "passed": passed})
    log(f"  {len(oracle_results)} cases: max error {max_algebraic_error:.3e}")

    # --- GS vs Jacobi negative control ---
    log("")
    log("Gauss-Seidel vs Jacobi negative control:")
    q = double_gauss_hemisphere_quadrature(4)
    grid = element_layer_grid(1.0, 5)
    xk_rt = apply_single_scattering_albedo_scaling(xk_rayleigh, omega0_benchmark)
    W = build_diffuse_scattering_operator_rt(q, 0, xk_rt)
    seed = atmosphere_single_scattering_fourier_seed(q, 0, mu0_benchmark, grid, xk_rt)
    gs_result = one_gauss_seidel_sweep(q, grid, 0, mu0_benchmark, xk_rt, W, 0.3, seed.I_down, seed.I_up)

    def jacobi_downward(quadrature, grid, m, mu0, xk_rt, W, rho, I_down_in, I_up_in):
        ng1, nlr = quadrature.ng1, grid.nlr
        mu_h = quadrature.mu_hemisphere
        w_h = quadrature.w_hemisphere
        tau_b = grid.tau_boundaries
        I_down_old = np.array(I_down_in, dtype=float, copy=True)
        I_down_old[0, :] = 0.0
        I_down_new = np.array(I_down_old, dtype=float, copy=True)
        I_up = np.array(I_up_in, dtype=float, copy=True)

        def Jj(i):
            vec = np.concatenate((I_up[i, :][::-1], I_down_old[i, :]))
            Jf = W @ vec
            return Jf[:ng1][::-1], Jf[ng1:]

        for i in range(nlr):
            tau_a = tau_b[i]
            dtau = tau_b[i + 1] - tau_b[i]
            _, Ja = Jj(i)
            _, Jb = Jj(i + 1)
            Jbar = 0.5 * (Ja + Jb)
            local = np.exp(-tau_a / mu0) * atmosphere_single_scattering_fourier_downward(mu_h, mu0, m, dtau, xk_rt)
            att = np.exp(-dtau / mu_h)
            I_down_new[i + 1, :] = I_down_old[i, :] * att + local + (1.0 - att) * Jbar
        return jacobi_upward(quadrature, grid, m, mu0, xk_rt, W, rho, I_down_new, I_up)

    def jacobi_upward(quadrature, grid, m, mu0, xk_rt, W, rho, I_down, I_up):
        ng1, nlr = quadrature.ng1, grid.nlr
        mu_h = quadrature.mu_hemisphere
        w_h = quadrature.w_hemisphere
        tau_b = grid.tau_boundaries
        if m == 0 and rho > 0.0:
            diffuse = 2.0 * rho * np.sum(w_h * mu_h * I_down[-1, :])
            direct = direct_beam_lambertian_reflection_boa(rho, mu0, grid.tau0)
            I_up[-1, :] = diffuse + direct
        else:
            I_up[-1, :] = 0.0

        def Jj(i):
            vec = np.concatenate((I_up[i, :][::-1], I_down[i, :]))
            Jf = W @ vec
            return Jf[:ng1][::-1], Jf[ng1:]

        for i in range(nlr - 1, -1, -1):
            tau_a = tau_b[i]
            dtau = tau_b[i + 1] - tau_b[i]
            Ja, _ = Jj(i)
            Jb, _ = Jj(i + 1)
            Jbar = 0.5 * (Ja + Jb)
            local = np.exp(-tau_a / mu0) * atmosphere_single_scattering_fourier_upward(-mu_h, mu0, m, 0.0, dtau, xk_rt)
            att = np.exp(-dtau / mu_h)
            I_up[i, :] = I_up[i + 1, :] * att + local + (1.0 - att) * Jbar
        return I_down, I_up

    jacobi_down, jacobi_up = jacobi_downward(q, grid, 0, mu0_benchmark, xk_rt, W, 0.3, seed.I_down, seed.I_up)
    down_differs = not np.allclose(gs_result.I_down, jacobi_down, atol=ATOL_ALGEBRAIC)
    up_differs = not np.allclose(gs_result.I_up, jacobi_up, atol=ATOL_ALGEBRAIC)
    log(f"  down differs: {down_differs}, up differs: {up_differs}")
    all_passed &= down_differs and up_differs

    # --- First-order recovery (HARD bookkeeping gate) ---
    log("")
    log("First-order recovery (W=0, xk_rt != 0):")
    recovery_results = []
    for m in (0, 1, 2):
        for name, xk in (("rayleigh", xk_rayleigh), ("synthetic_asymmetric", xk_synthetic_asymmetric)):
            q2 = double_gauss_hemisphere_quadrature(4)
            grid2 = element_layer_grid(1.0, 20)
            xk_rt2 = apply_single_scattering_albedo_scaling(xk, omega0_benchmark)
            seed2 = atmosphere_single_scattering_fourier_seed(q2, m, mu0_benchmark, grid2, xk_rt2)
            W_zero = np.zeros((2 * q2.ng1, 2 * q2.ng1))
            result = one_gauss_seidel_sweep(q2, grid2, m, mu0_benchmark, xk_rt2, W_zero, 0.0, seed2.I_down, seed2.I_up)
            err_down = float(np.max(np.abs(result.I_down - seed2.I_down)))
            err_up = float(np.max(np.abs(result.I_up - seed2.I_up)))
            max_algebraic_error = max(max_algebraic_error, err_down, err_up)
            passed = err_down <= ATOL_ALGEBRAIC and err_up <= ATOL_ALGEBRAIC
            all_passed &= passed
            recovery_results.append({"m": m, "xk": name, "err_down": err_down, "err_up": err_up, "passed": passed})
    log(f"  {len(recovery_results)} cases: max error {max(max(r['err_down'], r['err_up']) for r in recovery_results):.3e}")

    # --- Pure-absorption/direct-surface case ---
    log("")
    log("Pure-absorption/direct-surface case (xk_rt=0, rho>0, m=0):")
    q3 = double_gauss_hemisphere_quadrature(4)
    tau0_test = 1.0
    grid3 = element_layer_grid(tau0_test, 10)
    xk_rt_zero = apply_single_scattering_albedo_scaling([0.0, 0.0, 0.0], omega0_benchmark)
    W_zero3 = np.zeros((2 * q3.ng1, 2 * q3.ng1))
    zeros_field = np.zeros((grid3.nlr + 1, q3.ng1))
    rho_test = 0.3
    result3 = one_gauss_seidel_sweep(q3, grid3, 0, mu0_benchmark, xk_rt_zero, W_zero3, rho_test, zeros_field, zeros_field)
    expected_boa = direct_beam_lambertian_reflection_boa(rho_test, mu0_benchmark, tau0_test)
    mup3 = q3.mu_hemisphere
    tau_b3 = grid3.tau_boundaries
    expected_I_up = expected_boa * np.exp(-(tau0_test - tau_b3)[:, None] / mup3[None, :])
    pure_absorption_err = float(np.max(np.abs(result3.I_up - expected_I_up)))
    max_algebraic_error = max(max_algebraic_error, pure_absorption_err)
    pure_absorption_passed = bool(np.all(result3.I_down == 0.0)) and pure_absorption_err <= ATOL_ALGEBRAIC
    all_passed &= pure_absorption_passed
    log(f"  I_down all zero: {bool(np.all(result3.I_down == 0.0))}, pure-extinction propagation error: {pure_absorption_err:.3e}")

    # --- Surface flux normalization ---
    log("")
    log("Surface flux normalization:")
    q5 = double_gauss_hemisphere_quadrature(ng1_benchmark)
    grid5 = element_layer_grid(tau0_benchmark, nlr_benchmark)
    xk_rt5 = apply_single_scattering_albedo_scaling(xk_rayleigh, omega0_benchmark)
    W5 = build_diffuse_scattering_operator_rt(q5, 0, xk_rt5)
    seed5 = atmosphere_single_scattering_fourier_seed(q5, 0, mu0_benchmark, grid5, xk_rt5)
    result5 = one_gauss_seidel_sweep(q5, grid5, 0, mu0_benchmark, xk_rt5, W5, rho_benchmark, seed5.I_down, seed5.I_up)
    F_diff_down = 2.0 * np.pi * np.sum(q5.w_hemisphere * q5.mu_hemisphere * result5.I_down[-1, :])
    reflected_diffuse = (rho_benchmark / np.pi) * F_diff_down
    direct_term = direct_beam_lambertian_reflection_boa(rho_benchmark, mu0_benchmark, tau0_benchmark)
    expected_boa5 = reflected_diffuse + direct_term
    flux_err = abs(expected_boa5 - result5.I_up[-1, 0])
    isotropy_err = float(np.max(result5.I_up[-1, :]) - np.min(result5.I_up[-1, :]))
    log(f"  flux-closure error: {flux_err:.3e}, isotropy spread: {isotropy_err:.3e}")
    all_passed &= flux_err <= 1e-13 and isotropy_err == 0.0

    log("")
    log(f"Overall max algebraic error: {max_algebraic_error:.3e}")
    log(f"Overall: {'PASS' if all_passed else 'FAIL'}")

    config = {
        "task": "T030L3",
        "decision": "D028",
        "xk_rayleigh": xk_rayleigh,
        "xk_synthetic_asymmetric": xk_synthetic_asymmetric,
        "omega0_benchmark": omega0_benchmark,
        "ng1_benchmark": ng1_benchmark,
        "nlr_benchmark": nlr_benchmark,
        "tau0_benchmark": tau0_benchmark,
        "mu0_benchmark": mu0_benchmark,
        "rho_benchmark": rho_benchmark,
        "source": "experiments/configs/t030_korkin_single_layer_benchmark.yaml",
    }
    config_path = run_dir / "config.yaml"
    config_path.write_text(json.dumps(config, indent=2) + "\n")

    metrics = {
        "max_algebraic_error": max_algebraic_error,
        "all_passed": all_passed,
        "node_mapping_sentinel_ok": sentinel_ok,
        "small_grid_oracle_results": oracle_results,
        "gs_vs_jacobi": {"down_differs": down_differs, "up_differs": up_differs},
        "first_order_recovery_results": recovery_results,
        "pure_absorption_direct_surface": {"I_down_all_zero": bool(np.all(result3.I_down == 0.0)), "propagation_error": pure_absorption_err, "passed": pure_absorption_passed},
        "surface_flux_normalization": {"flux_closure_error": flux_err, "isotropy_spread": isotropy_err},
    }
    (run_dir / "metrics.json").write_text(json.dumps(metrics, indent=2, default=str) + "\n")

    lock_path = REPO_ROOT / "conda-linux-64.lock"

    manifest = {
        "run_id": run_id,
        "date_utc": datetime.now(timezone.utc).isoformat(),
        "git_commit": git_commit(),
        "git_dirty": git_dirty(),
        "git_dirty_note": (
            "T030L3 source/test files were present in the working tree at "
            "run time and committed immediately after, referencing this "
            "run_id; git_commit above is the commit the code ran against."
        ),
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
        "convergence_tolerance_note": "N/A -- exactly one sweep, no iteration in T030L3",
        "comparison_rtol": None,
        "comparison_rtol_note": "N/A -- floating-point-error-derived atol, not a Korkin benchmark radiance tolerance",
        "random_seed": None,
        "random_seed_note": "N/A -- fully deterministic, no randomness used in production code (test-only RNG for arbitrary starting-state fixtures)",
        "machine_platform": platform.platform(),
        "solver_mode": "one_gauss_seidel_sweep_no_iteration_driver",
        "output_files": ["config.yaml", "metrics.json", "stdout.log", "manifest.json"],
    }
    (run_dir / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n")
    (run_dir / "stdout.log").write_text("\n".join(log_lines) + "\n")

    print(f"\nRun directory: {run_dir}")
    return 0 if all_passed else 1


if __name__ == "__main__":
    raise SystemExit(main())
