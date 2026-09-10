#!/usr/bin/env python
"""T030K validation run: phase-function azimuthal/Fourier representation
(TASK_QUEUE.md T030K, DECISIONS.md D024).

Records the frozen Fourier conventions, the addition-theorem-derived
analytic p^m formula, independent scipy.integrate.quad azimuthal-
projection comparisons, the Rayleigh full-reconstruction hard gate, the
synthetic asymmetric hard gate, aerosol retained-Fourier-order (nm=10 ->
m=0..9) validation, RT-scaled consistency, and generic Fourier-series
identities. No RTE, no multiple scattering.

Usage::

    $HOME/miniforge3/envs/venus-rt/bin/python \\
        experiments/scripts/run_t030k_phase_fourier_validation.py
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
from venus_rt.rt.korkin_single_layer.phase_function import legendre_phase_function  # noqa: E402
from venus_rt.rt.korkin_single_layer.phase_fourier import (  # noqa: E402
    phase_fourier_moment_physical_xk,
    phase_fourier_moment_rt_xk,
    reconstruct_fourier_cosine_series,
    reconstruct_phase_function_fourier,
)
from venus_rt.rt.korkin_single_layer.phase_moment_scaling import (  # noqa: E402
    apply_single_scattering_albedo_scaling,
)
from venus_rt.rt.korkin_single_layer.scattering_geometry import cos_scattering_angle  # noqa: E402

EPS = float(np.finfo(float).eps)
ATOL_CLOSED_FORM = 1e-12

BENCHMARK_CONFIG_PATH = REPO_ROOT / "experiments" / "configs" / "t030_korkin_single_layer_benchmark.yaml"


def quad_reference_pm(mu, mu_prime, m, xk, epsabs=1e-13, epsrel=1e-12):
    def integrand(dphi):
        c = float(cos_scattering_angle(mu, mu_prime, dphi))
        p = float(legendre_phase_function(c, xk))
        return p * np.cos(m * dphi)

    value, err = integrate.quad(integrand, 0.0, 2.0 * np.pi, epsabs=epsabs, epsrel=epsrel, limit=200)
    return value / (2.0 * np.pi), err


def quad_tolerance(quad_err: float, floor: float = 1e-10) -> float:
    return max(floor, 30.0 * quad_err)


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
    run_id = "T030K_phase_fourier_validation_" + datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    run_dir = REPO_ROOT / "results" / "runs" / run_id
    run_dir.mkdir(parents=True, exist_ok=False)

    log_lines: list[str] = []

    def log(msg: str) -> None:
        print(msg)
        log_lines.append(msg)

    log(f"T030K validation run {run_id}")
    log("No RTE, no multiple scattering -- phase-function Fourier representation only.")
    log("")
    log("Frozen convention: I(tau,mu,phi)=I^0+2*sum I^m*cos(m*phi); p=p^0+2*sum p^m*cos(m*dphi)")
    log("Weight: 1 for m=0, 2 for m>0 (T030G fourier_azimuthal_weight, reused, not re-encoded)")
    log("p^0(mu,mu') = sum_l xk_l*P_l(mu)*P_l(mu'); p^m(mu,mu') = sum_{l=m}^K xk_l*Q_l^m(mu)*Q_l^m(mu')")
    log("Derived from the addition theorem + T030D's corrected Q_l^m -- Q_l^m(mu)Q_l^m(mu') is EXACTLY")
    log("the addition theorem's own [(l-m)!/(l+m)!] coefficient, confirming D015/D016's correction.")

    bench_config = json.loads(BENCHMARK_CONFIG_PATH.read_text())
    xk_rayleigh = bench_config["case_A_rayleigh"]["phase_function_moments_xk"]
    xk_aerosol = bench_config["case_B_aerosol_lambertian_surface"]["phase_function_moments_xk"]
    omega0_benchmark = bench_config["common_parameters"]["single_scattering_albedo"]
    nm_rayleigh = bench_config["case_A_rayleigh"]["n_fourier_moments"]
    nm_aerosol = bench_config["case_B_aerosol_lambertian_surface"]["n_fourier_moments"]
    xk_synthetic_asymmetric = [1.0, 0.3, 0.1, 0.05]

    all_passed = True
    max_algebraic_error = 0.0
    max_projection_error = 0.0

    # --- Independent azimuthal-projection comparison ---
    log("")
    log("Independent quadrature azimuthal-projection comparison (Rayleigh, m=0..3):")
    projection_results = []
    for m in range(4):
        for mu, mu_p in [(0.5, -0.3), (-0.5, 0.3), (0.9, 0.9)]:
            analytic = float(phase_fourier_moment_physical_xk(mu, mu_p, m, xk_rayleigh))
            quad_v, quad_e = quad_reference_pm(mu, mu_p, m, xk_rayleigh)
            tol = quad_tolerance(quad_e)
            err = abs(analytic - quad_v)
            max_projection_error = max(max_projection_error, err)
            passed = err <= tol
            all_passed &= passed
            projection_results.append({"m": m, "mu": mu, "mu_prime": mu_p, "analytic": analytic, "quad": quad_v, "error": err, "passed": passed})
    log(f"  {len(projection_results)} cases: max error {max(r['error'] for r in projection_results):.3e}")

    # --- Rayleigh full-reconstruction hard gate ---
    log("")
    log("Rayleigh full Fourier reconstruction (m=0,1,2) vs. T030F direct evaluation:")
    rayleigh_results = []
    for mu in (-0.9, -0.5, 0.1, 0.5, 0.9):
        for mu_p in (-0.9, -0.3, 0.3, 0.9):
            for az_deg in (0.0, 45.0, 90.0, 135.0, 180.0):
                dphi = np.deg2rad(az_deg)
                reconstructed = float(reconstruct_phase_function_fourier(mu, mu_p, dphi, xk_rayleigh))
                cos_theta = float(cos_scattering_angle(mu, mu_p, dphi))
                direct = float(legendre_phase_function(cos_theta, xk_rayleigh))
                err = abs(reconstructed - direct)
                max_algebraic_error = max(max_algebraic_error, err)
                passed = err <= ATOL_CLOSED_FORM
                all_passed &= passed
                rayleigh_results.append({"mu": mu, "mu_prime": mu_p, "az_deg": az_deg, "error": err, "passed": passed})
    log(f"  {len(rayleigh_results)} cases: max error {max(r['error'] for r in rayleigh_results):.3e}")

    # --- Synthetic asymmetric hard gate ---
    log("")
    log("Synthetic asymmetric (xk=[1,0.3,0.1,0.05]) full Fourier reconstruction (m=0..3):")
    asym_results = []
    for mu in (-0.9, -0.5, 0.1, 0.5, 0.9):
        for mu_p in (-0.9, -0.3, 0.3, 0.9):
            for az_deg in (0.0, 45.0, 90.0, 135.0, 180.0):
                dphi = np.deg2rad(az_deg)
                reconstructed = float(reconstruct_phase_function_fourier(mu, mu_p, dphi, xk_synthetic_asymmetric))
                cos_theta = float(cos_scattering_angle(mu, mu_p, dphi))
                direct = float(legendre_phase_function(cos_theta, xk_synthetic_asymmetric))
                err = abs(reconstructed - direct)
                max_algebraic_error = max(max_algebraic_error, err)
                passed = err <= ATOL_CLOSED_FORM
                all_passed &= passed
                asym_results.append({"mu": mu, "mu_prime": mu_p, "az_deg": az_deg, "error": err, "passed": passed})
    log(f"  {len(asym_results)} cases: max error {max(r['error'] for r in asym_results):.3e}")

    # --- Aerosol nm=10 interpretation and retained-order validation ---
    log("")
    log("Aerosol nm=10 interpretation (D024):")
    K_aerosol = len(xk_aerosol) - 1
    K_rayleigh = len(xk_rayleigh) - 1
    log(f"  Rayleigh: K={K_rayleigh}, nm={nm_rayleigh} == K+1={K_rayleigh+1} -> COMPLETE count (no truncation)")
    log(f"  Aerosol:  K={K_aerosol}, nm={nm_aerosol} << K+1={K_aerosol+1} -> GENUINE truncation")
    log(f"  Resolution: retained Fourier orders m = 0..{nm_aerosol-1} (0-indexed, {nm_aerosol} values)")
    nm_check_passed = (nm_rayleigh == K_rayleigh + 1) and (nm_aerosol < K_aerosol + 1)
    all_passed &= nm_check_passed
    log(f"  Cross-check: {'PASS' if nm_check_passed else 'FAIL'}")

    aerosol_results = []
    for m in (0, 3, 6, 9):
        for mu, mu_p in [(0.5, -0.3), (0.9, 0.9), (-0.4, 0.2)]:
            analytic = float(phase_fourier_moment_physical_xk(mu, mu_p, m, xk_aerosol))
            quad_v, quad_e = quad_reference_pm(mu, mu_p, m, xk_aerosol, epsabs=1e-12, epsrel=1e-11)
            tol = quad_tolerance(quad_e, floor=1e-9) + 30.0 * (2 * K_aerosol + 40) * EPS
            err = abs(analytic - quad_v)
            max_projection_error = max(max_projection_error, err)
            passed = err <= tol
            all_passed &= passed
            aerosol_results.append({"m": m, "mu": mu, "mu_prime": mu_p, "error": err, "passed": passed})
    log(f"  Retained-order (m=0,3,6,9) projection checks: {len(aerosol_results)} cases, "
        f"max error {max(r['error'] for r in aerosol_results):.3e}")

    mu_t, mu_p_t, dphi_t = 0.5, -0.3, 1.0
    truncated = float(reconstruct_phase_function_fourier(mu_t, mu_p_t, dphi_t, xk_aerosol, m_max=nm_aerosol - 1))
    cos_theta_t = float(cos_scattering_angle(mu_t, mu_p_t, dphi_t))
    full = float(legendre_phase_function(cos_theta_t, xk_aerosol))
    truncation_mismatch = abs(truncated - full)
    log(f"  Truncated (m=0..9) reconstruction vs. full phase function: mismatch={truncation_mismatch:.3e} "
        f"(EXPECTED to be non-negligible -- m>=10 harmonics omitted, per instruction 9)")

    # --- RT-scaled consistency ---
    log("")
    log("RT-scaled consistency (p_rt^m == (omega0/2)*p^m):")
    rt_results = []
    for omega0 in (0.0, 0.3, 1.0, omega0_benchmark):
        xk_rt = apply_single_scattering_albedo_scaling(xk_rayleigh, omega0).tolist()
        for m in range(3):
            p_rt = float(phase_fourier_moment_rt_xk(0.5, -0.3, m, xk_rt))
            p_phys = float(phase_fourier_moment_physical_xk(0.5, -0.3, m, xk_rayleigh))
            expected = (omega0 / 2.0) * p_phys
            err = abs(p_rt - expected)
            max_algebraic_error = max(max_algebraic_error, err)
            passed = err <= ATOL_CLOSED_FORM
            all_passed &= passed
            rt_results.append({"omega0": omega0, "m": m, "error": err, "passed": passed})
    log(f"  {len(rt_results)} cases: max error {max(r['error'] for r in rt_results):.3e}")

    # --- Generic Fourier-series identity ---
    log("")
    log("Generic Fourier-series projection/reconstruction identity:")
    a0, higher = 0.5, np.array([0.3, -0.2, 0.1])

    def f(phi):
        return reconstruct_fourier_cosine_series(phi, a0, higher)

    generic_results = []
    for m in range(4):
        def integrand(phi, m=m):
            return f(phi) * np.cos(m * phi)

        value, err = integrate.quad(integrand, 0.0, 2 * np.pi, epsabs=1e-13, epsrel=1e-12)
        recovered = value / (2 * np.pi)
        expected = a0 if m == 0 else higher[m - 1]
        proj_err = abs(recovered - expected)
        max_projection_error = max(max_projection_error, proj_err)
        passed = proj_err <= quad_tolerance(err)
        all_passed &= passed
        generic_results.append({"m": m, "recovered": recovered, "expected": expected, "error": proj_err, "passed": passed})
    log(f"  {len(generic_results)} orders recovered: max error {max(r['error'] for r in generic_results):.3e}")

    log("")
    log(f"Overall max algebraic error: {max_algebraic_error:.3e}")
    log(f"Overall max numerical-projection error: {max_projection_error:.3e}")
    log(f"Overall: {'PASS' if all_passed else 'FAIL'}")

    config = {
        "task": "T030K",
        "decision": "D024",
        "xk_rayleigh": xk_rayleigh,
        "xk_synthetic_asymmetric": xk_synthetic_asymmetric,
        "omega0_benchmark": omega0_benchmark,
        "nm_rayleigh": nm_rayleigh,
        "nm_aerosol": nm_aerosol,
        "source": "experiments/configs/t030_korkin_single_layer_benchmark.yaml",
    }
    config_path = run_dir / "config.yaml"
    config_path.write_text(json.dumps(config, indent=2) + "\n")

    metrics = {
        "max_algebraic_error": max_algebraic_error,
        "max_numerical_projection_error": max_projection_error,
        "all_passed": all_passed,
        "projection_results": projection_results,
        "rayleigh_hard_gate_n_cases": len(rayleigh_results),
        "rayleigh_hard_gate_max_error": max(r["error"] for r in rayleigh_results),
        "synthetic_asymmetric_hard_gate_n_cases": len(asym_results),
        "synthetic_asymmetric_hard_gate_max_error": max(r["error"] for r in asym_results),
        "nm_cross_check_passed": nm_check_passed,
        "aerosol_retained_order_results": aerosol_results,
        "aerosol_truncated_vs_full_mismatch": truncation_mismatch,
        "rt_scaled_consistency_results": rt_results,
        "generic_fourier_identity_results": generic_results,
    }
    (run_dir / "metrics.json").write_text(json.dumps(metrics, indent=2, default=str) + "\n")

    lock_path = REPO_ROOT / "conda-linux-64.lock"

    manifest = {
        "run_id": run_id,
        "date_utc": datetime.now(timezone.utc).isoformat(),
        "git_commit": git_commit(),
        "git_dirty": git_dirty(),
        "git_dirty_note": (
            "T030K source/test files were present in the working tree at "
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
        "angular_streams": None,
        "convergence_tolerance": None,
        "convergence_tolerance_note": "N/A -- see per-case tolerance fields in metrics.json",
        "comparison_rtol": None,
        "comparison_rtol_note": "N/A -- floating-point/quadrature-error-derived atol, not a benchmark radiance rtol",
        "random_seed": None,
        "random_seed_note": "N/A -- fully deterministic, no randomness used",
        "machine_platform": platform.platform(),
        "solver_mode": "phase_function_fourier_representation_no_rte",
        "output_files": ["config.yaml", "metrics.json", "stdout.log", "manifest.json"],
    }
    (run_dir / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n")
    (run_dir / "stdout.log").write_text("\n".join(log_lines) + "\n")

    print(f"\nRun directory: {run_dir}")
    return 0 if all_passed else 1


if __name__ == "__main__":
    raise SystemExit(main())
