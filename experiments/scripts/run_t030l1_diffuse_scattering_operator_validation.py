#!/usr/bin/env python
"""T030L1 validation run: fixed-Fourier-order discrete diffuse
scattering operator (TASK_QUEUE.md T030L1, DECISIONS.md D026).

No optical-depth sweep, no Gauss-Seidel iteration, no direct-solar
source term, no benchmark radiance comparison. Records: P/W
definitions, node/weight ordering, P reciprocity, weighted-reciprocity
(the corrected identity -- NOT ordinary W symmetry, this task's
"IMPORTANT CORRECTION TO FREEZE"), the isotropic (l=0) exact
normalization chain, the independent scipy.integrate.quad
azimuthal-projection oracle, synthetic intensity-vector comparisons,
negative controls, maximum errors, tolerance rationale, and provenance.

Usage::

    $HOME/miniforge3/envs/venus-rt/bin/python \\
        experiments/scripts/run_t030l1_diffuse_scattering_operator_validation.py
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
from scipy import integrate

REPO_ROOT = Path(__file__).resolve().parents[2]

import venus_rt  # noqa: E402
from venus_rt.rt.korkin_single_layer.diffuse_scattering_operator import (  # noqa: E402
    apply_diffuse_scattering_operator,
    build_diffuse_scattering_operator_rt,
    build_phase_fourier_matrix_rt,
)
from venus_rt.rt.korkin_single_layer.phase_function import legendre_phase_function  # noqa: E402
from venus_rt.rt.korkin_single_layer.phase_moment_scaling import (  # noqa: E402
    AZIMUTHAL_M0_ALBEDO_FACTOR,
    apply_single_scattering_albedo_scaling,
)
from venus_rt.rt.korkin_single_layer.quadrature import double_gauss_hemisphere_quadrature  # noqa: E402
from venus_rt.rt.korkin_single_layer.scattering_geometry import cos_scattering_angle  # noqa: E402

EPS = float(np.finfo(float).eps)
ATOL_ALGEBRAIC = 1e-12

BENCHMARK_CONFIG_PATH = REPO_ROOT / "experiments" / "configs" / "t030_korkin_single_layer_benchmark.yaml"


def quad_reference_pm(mu, mu_prime, m, xk_rt, epsabs=1e-13, epsrel=1e-12):
    def integrand(dphi):
        c = float(cos_scattering_angle(mu, mu_prime, dphi))
        p_rt = float(legendre_phase_function(c, xk_rt))
        return p_rt * np.cos(m * dphi)

    value, err = integrate.quad(integrand, 0.0, 2.0 * np.pi, epsabs=epsabs, epsrel=epsrel, limit=200)
    return value / (2.0 * np.pi), err


def quad_tolerance(quad_err: float, floor: float = 1e-10) -> float:
    return max(floor, 30.0 * quad_err)


def reference_W(quadrature, m, xk_rt):
    n = 2 * quadrature.ng1
    W_ref = np.zeros((n, n))
    max_quad_err = 0.0
    for i in range(n):
        for j in range(n):
            p_ref, err = quad_reference_pm(quadrature.mu_full[i], quadrature.mu_full[j], m, xk_rt)
            W_ref[i, j] = quadrature.w_full[j] * p_ref
            max_quad_err = max(max_quad_err, err)
    return W_ref, max_quad_err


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
    run_id = "T030L1_diffuse_scattering_operator_validation_" + datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    run_dir = REPO_ROOT / "results" / "runs" / run_id
    run_dir.mkdir(parents=True, exist_ok=False)

    log_lines: list[str] = []

    def log(msg: str) -> None:
        print(msg)
        log_lines.append(msg)

    log(f"T030L1 validation run {run_id}")
    log("No optical-depth sweep, no Gauss-Seidel iteration, no direct-solar source.")
    log("")
    log("P_ij = phase_fourier_moment_rt_xk(mu_full[i], mu_full[j], m, xk_rt)  (T030K, unmodified)")
    log("W_ij = w_full[j] * P_ij   -- weight on INCOMING (column) direction j")
    log("J_i  = sum_j W_ij * I_j  -- diffuse re-scattering source only")
    log("P is symmetric by reciprocity: P_ij = P_ji.")
    log("W is NOT ordinarily symmetric in general -- correct identity is")
    log("weighted reciprocity: w_i*W_ij = w_j*W_ji  (equivalently W_ij/w_j = W_ji/w_i = P_ij).")
    log("Node/weight ordering: T030C's own mu_full/w_full exactly, unmodified, not rearranged")
    log("to imitate the published gsit.py listing's own concatenate((-mup,mup)) alignment.")

    bench_config = json.loads(BENCHMARK_CONFIG_PATH.read_text())
    xk_rayleigh = bench_config["case_A_rayleigh"]["phase_function_moments_xk"]
    xk_aerosol = bench_config["case_B_aerosol_lambertian_surface"]["phase_function_moments_xk"]
    omega0_benchmark = bench_config["common_parameters"]["single_scattering_albedo"]
    xk_synthetic_asymmetric = [1.0, 0.3, 0.1, 0.05]

    all_passed = True
    max_algebraic_error = 0.0
    max_projection_error = 0.0

    # --- P reciprocity / W weighted-reciprocity, several ng1/m/xk ---
    log("")
    log("P reciprocity and W weighted-reciprocity:")
    reciprocity_results = []
    for ng1 in (1, 2, 3, 8):
        q = double_gauss_hemisphere_quadrature(ng1)
        for m in (0, 1, 2, 5):
            for name, xk in (("rayleigh", xk_rayleigh), ("synthetic_asymmetric", xk_synthetic_asymmetric), ("aerosol", xk_aerosol)):
                xk_rt = apply_single_scattering_albedo_scaling(xk, omega0_benchmark)
                P = build_phase_fourier_matrix_rt(q, m, xk_rt)
                W = build_diffuse_scattering_operator_rt(q, m, xk_rt)
                p_err = float(np.max(np.abs(P - P.T)))
                w_lhs = q.w_full[:, None] * W
                w_rhs = q.w_full[None, :] * W.T
                w_err = float(np.max(np.abs(w_lhs - w_rhs)))
                max_algebraic_error = max(max_algebraic_error, p_err, w_err)
                passed = p_err <= ATOL_ALGEBRAIC and w_err <= ATOL_ALGEBRAIC
                all_passed &= passed
                reciprocity_results.append(
                    {"ng1": ng1, "m": m, "xk": name, "P_reciprocity_error": p_err, "W_weighted_reciprocity_error": w_err, "passed": passed}
                )
    log(f"  {len(reciprocity_results)} (ng1,m,xk) cases: max P-reciprocity error {max(r['P_reciprocity_error'] for r in reciprocity_results):.3e}, "
        f"max W-weighted-reciprocity error {max(r['W_weighted_reciprocity_error'] for r in reciprocity_results):.3e}")

    # --- Explicit demonstration: ordinary W symmetry is NOT general ---
    q3 = double_gauss_hemisphere_quadrature(3)
    xk_rt = apply_single_scattering_albedo_scaling(xk_synthetic_asymmetric, omega0_benchmark)
    W3 = build_diffuse_scattering_operator_rt(q3, 1, xk_rt)
    ordinary_symmetric = bool(np.allclose(W3, W3.T))
    log(f"  ordinary-W-symmetry check (ng1=3, m=1): W==W.T is {ordinary_symmetric} (expected False -- not a general invariant)")
    all_passed &= not ordinary_symmetric

    # --- Isotropic (l=0) exact normalization chain ---
    log("")
    log("Isotropic (l=0) exact normalization chain:")
    isotropic_results = []
    for ng1 in (1, 2, 3, 8):
        q = double_gauss_hemisphere_quadrature(ng1)
        for omega0 in (0.0, 0.3, 1.0, omega0_benchmark):
            xk_rt_iso = apply_single_scattering_albedo_scaling([1.0], omega0)
            x0_rt = float(xk_rt_iso[0])
            P0 = build_phase_fourier_matrix_rt(q, 0, xk_rt_iso)
            P0_err = float(np.max(np.abs(P0 - x0_rt)))
            W0 = build_diffuse_scattering_operator_rt(q, 0, xk_rt_iso)
            J = apply_diffuse_scattering_operator(W0, np.ones(2 * ng1))
            J_err = float(np.max(np.abs(J - omega0)))
            P1 = build_phase_fourier_matrix_rt(q, 1, xk_rt_iso)
            m_gt_0_is_zero = bool(np.all(P1 == 0.0))
            max_algebraic_error = max(max_algebraic_error, P0_err, J_err)
            passed = P0_err <= ATOL_ALGEBRAIC and J_err <= 1e-9 and m_gt_0_is_zero
            all_passed &= passed
            isotropic_results.append(
                {"ng1": ng1, "omega0": omega0, "x0_rt": x0_rt, "P0_err": P0_err, "J_err": J_err, "m_gt_0_is_exactly_zero": m_gt_0_is_zero, "passed": passed}
            )
    log(f"  {len(isotropic_results)} (ng1,omega0) cases: max P0 error {max(r['P0_err'] for r in isotropic_results):.3e}, "
        f"max J-vs-omega0 error {max(r['J_err'] for r in isotropic_results):.3e}, all m>0 exactly zero: "
        f"{all(r['m_gt_0_is_exactly_zero'] for r in isotropic_results)}")

    # --- Independent azimuthal-projection oracle ---
    log("")
    log("Independent azimuthal-projection oracle (scipy.integrate.quad, never calling production builders):")
    oracle_results = []
    for ng1 in (2, 3):
        q = double_gauss_hemisphere_quadrature(ng1)
        for m in (0, 1, 2):
            for name, xk in (("rayleigh", xk_rayleigh), ("synthetic_asymmetric", xk_synthetic_asymmetric)):
                for omega0 in (0.0, 1.0, omega0_benchmark):
                    xk_rt = apply_single_scattering_albedo_scaling(xk, omega0)
                    W_prod = build_diffuse_scattering_operator_rt(q, m, xk_rt)
                    W_ref, quad_err = reference_W(q, m, xk_rt)
                    tol = quad_tolerance(quad_err)
                    err = float(np.max(np.abs(W_prod - W_ref)))
                    max_projection_error = max(max_projection_error, err)
                    passed = err <= tol
                    all_passed &= passed
                    oracle_results.append(
                        {"ng1": ng1, "m": m, "xk": name, "omega0": omega0, "max_err": err, "tol": tol, "quad_err": quad_err, "passed": passed}
                    )
    log(f"  {len(oracle_results)} (ng1,m,xk,omega0) cases: max independent-reference error {max(r['max_err'] for r in oracle_results):.3e}")

    # Aerosol mathematical-consistency-only case
    K_aerosol = len(xk_aerosol) - 1
    q2 = double_gauss_hemisphere_quadrature(2)
    xk_rt_aerosol = apply_single_scattering_albedo_scaling(xk_aerosol, omega0_benchmark)
    W_prod_aero = build_diffuse_scattering_operator_rt(q2, 3, xk_rt_aerosol)
    W_ref_aero, quad_err_aero = reference_W(q2, 3, xk_rt_aerosol)
    tol_aero = quad_tolerance(quad_err_aero, floor=1e-9) + 30 * (2 * K_aerosol + 40) * EPS
    err_aero = float(np.max(np.abs(W_prod_aero - W_ref_aero)))
    aerosol_passed = err_aero <= tol_aero
    all_passed &= aerosol_passed
    max_projection_error = max(max_projection_error, err_aero)
    log(f"  aerosol (K=35, mathematical consistency only) m=3, ng1=2: error {err_aero:.3e}, tol {tol_aero:.3e}, passed={aerosol_passed}")

    # --- Negative controls ---
    log("")
    log("Negative controls:")
    negative_control_results = []

    q_nc = double_gauss_hemisphere_quadrature(3)
    xk_rt_nc = apply_single_scattering_albedo_scaling(xk_synthetic_asymmetric, omega0_benchmark)
    W_correct = build_diffuse_scattering_operator_rt(q_nc, 1, xk_rt_nc)
    P_nc = build_phase_fourier_matrix_rt(q_nc, 1, xk_rt_nc)

    def record_nc(name, W_wrong, expect_different=True):
        different = not np.allclose(W_wrong, W_correct, atol=ATOL_ALGEBRAIC)
        ok = different == expect_different
        negative_control_results.append({"name": name, "detected_as_different": different, "passed": ok})
        return ok

    all_passed &= record_nc("weight_on_outgoing_row", q_nc.w_full[:, None] * P_nc)
    all_passed &= record_nc("omitted_quadrature_weight", P_nc)
    all_passed &= record_nc("weight_applied_twice", (q_nc.w_full[None, :] ** 2) * P_nc)
    all_passed &= record_nc("accidental_fourier_factor_2", 2.0 * W_correct)
    xk_rt_double = apply_single_scattering_albedo_scaling(xk_rt_nc, omega0_benchmark)
    all_passed &= record_nc("double_omega0_scaling", build_diffuse_scattering_operator_rt(q_nc, 1, xk_rt_double))
    all_passed &= record_nc("physical_level_c_as_level_d", build_diffuse_scattering_operator_rt(q_nc, 1, xk_synthetic_asymmetric))
    all_passed &= record_nc("wrong_fourier_order", build_diffuse_scattering_operator_rt(q_nc, 2, xk_rt_nc))

    for r in negative_control_results:
        log(f"  {r['name']}: detected_as_different={r['detected_as_different']} passed={r['passed']}")

    log("")
    log(f"Overall max algebraic error: {max_algebraic_error:.3e}")
    log(f"Overall max independent-reference error: {max_projection_error:.3e}")
    log(f"Overall: {'PASS' if all_passed else 'FAIL'}")

    config = {
        "task": "T030L1",
        "decision": "D026",
        "xk_rayleigh": xk_rayleigh,
        "xk_synthetic_asymmetric": xk_synthetic_asymmetric,
        "omega0_benchmark": omega0_benchmark,
        "azimuthal_m0_albedo_factor": AZIMUTHAL_M0_ALBEDO_FACTOR,
        "source": "experiments/configs/t030_korkin_single_layer_benchmark.yaml",
    }
    config_path = run_dir / "config.yaml"
    config_path.write_text(json.dumps(config, indent=2) + "\n")

    metrics = {
        "max_algebraic_error": max_algebraic_error,
        "max_independent_reference_error": max_projection_error,
        "all_passed": all_passed,
        "reciprocity_results": reciprocity_results,
        "ordinary_W_symmetry_ng1_3_m_1": ordinary_symmetric,
        "isotropic_exact_case_results": isotropic_results,
        "azimuthal_projection_oracle_results": oracle_results,
        "aerosol_consistency_only_result": {"max_err": err_aero, "tol": tol_aero, "passed": aerosol_passed},
        "negative_control_results": negative_control_results,
    }
    (run_dir / "metrics.json").write_text(json.dumps(metrics, indent=2, default=str) + "\n")

    lock_path = REPO_ROOT / "conda-linux-64.lock"

    manifest = {
        "run_id": run_id,
        "date_utc": datetime.now(timezone.utc).isoformat(),
        "git_commit": git_commit(),
        "git_dirty": git_dirty(),
        "git_dirty_note": (
            "T030L1 source/test files were present in the working tree at "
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
        "vertical_layers": None,
        "angular_streams": "ng1 in {1,2,3,8}, 2*ng1 total Gauss nodes per case",
        "convergence_tolerance": None,
        "convergence_tolerance_note": "N/A -- see per-case tolerance fields in metrics.json (no iteration exists in T030L1)",
        "comparison_rtol": None,
        "comparison_rtol_note": "N/A -- floating-point/quadrature-error-derived atol, not a Korkin benchmark radiance tolerance",
        "random_seed": None,
        "random_seed_note": "N/A -- fully deterministic, no randomness used",
        "machine_platform": platform.platform(),
        "solver_mode": "diffuse_scattering_operator_only_no_sweep_no_iteration",
        "output_files": ["config.yaml", "metrics.json", "stdout.log", "manifest.json"],
    }
    (run_dir / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n")
    (run_dir / "stdout.log").write_text("\n".join(log_lines) + "\n")

    print(f"\nRun directory: {run_dir}")
    return 0 if all_passed else 1


if __name__ == "__main__":
    raise SystemExit(main())
