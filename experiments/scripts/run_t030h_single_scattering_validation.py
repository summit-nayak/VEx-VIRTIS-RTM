#!/usr/bin/env python
"""T030H validation run: exact closed-form atmospheric single-scattering
solution (TASK_QUEUE.md T030H, DECISIONS.md D021).

Independent of the Korkin benchmark reference table -- every check here
is against an independent numerical quadrature of the formal source-
function integral (`scipy.integrate.quad`, never calling the production
closed-form functions), closed-form limiting cases, or asymptotic
identities (this task's instruction 10: "Do NOT use the final Korkin
benchmark radiance tolerance to validate this task").

Usage::

    $HOME/miniforge3/envs/venus-rt/bin/python \\
        experiments/scripts/run_t030h_single_scattering_validation.py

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
from scipy import integrate

REPO_ROOT = Path(__file__).resolve().parents[2]

import venus_rt  # noqa: E402
from venus_rt.rt.korkin_single_layer.phase_function import legendre_phase_function  # noqa: E402
from venus_rt.rt.korkin_single_layer.phase_moment_scaling import (  # noqa: E402
    apply_single_scattering_albedo_scaling,
)
from venus_rt.rt.korkin_single_layer.scattering_geometry import cos_scattering_angle  # noqa: E402
from venus_rt.rt.korkin_single_layer.single_scattering import (  # noqa: E402
    exact_single_scattering_boa_downward,
    exact_single_scattering_toa_upward,
)

XK_RAYLEIGH_PHYSICAL = [1.0, 0.0, 0.5]
OMEGA0_BENCHMARK = 0.99999999
SZA_BENCHMARK_DEG = 45.0
VIEW_MU_MAGNITUDES = [0.2, 0.3, 0.4, 0.5, 0.6, 0.7, 0.8, 0.9]
RELATIVE_AZIMUTH_DEG = [0.0, 45.0, 90.0, 135.0, 180.0]
TAU0_BENCHMARK = 1.0


def quad_reference_upward(mu, mu0, dphi, tau0, xk_rt):
    mup = abs(mu)
    p_rt = float(legendre_phase_function(cos_scattering_angle(mu, mu0, dphi), xk_rt))

    def integrand(t):
        return p_rt * np.exp(-t / mu0) * np.exp(-t / mup) / mup

    if tau0 == 0.0:
        return 0.0, 0.0
    return integrate.quad(integrand, 0.0, tau0, epsabs=1e-13, epsrel=1e-12)


def quad_reference_downward(mu, mu0, dphi, tau0, xk_rt):
    p_rt = float(legendre_phase_function(cos_scattering_angle(mu, mu0, dphi), xk_rt))

    def integrand(t):
        return p_rt * np.exp(-t / mu0) * np.exp(-(tau0 - t) / mu) / mu

    if tau0 == 0.0:
        return 0.0, 0.0
    return integrate.quad(integrand, 0.0, tau0, epsabs=1e-13, epsrel=1e-12)


def quad_tolerance(quad_err: float) -> float:
    return max(1e-11, 30.0 * quad_err)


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
    run_id = "T030H_single_scattering_validation_" + datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    run_dir = REPO_ROOT / "results" / "runs" / run_id
    run_dir.mkdir(parents=True, exist_ok=False)

    log_lines: list[str] = []

    def log(msg: str) -> None:
        print(msg)
        log_lines.append(msg)

    log(f"T030H validation run {run_id}")
    log("Convention: tau=0 TOA, tau=tau0 BOA, tau increasing downward, mu<0 ascending, mu>0")
    log("descending, mu0=cos(SZA)>0, I0=2*pi (D020). Atmosphere-only single scattering, NO")
    log("surface reflection (T030J's scope). Accepts xk_rt (level D, omega0/2-scaled) ONLY.")
    log("")
    log("Governing equations (D021):")
    log("  I1_up_TOA(mup)   = p_rt * mu0/(mu0+mup) * [1 - exp(-tau0/mup - tau0/mu0)]")
    log("  I1_down_BOA(mu)  = p_rt * mu0/(mu0-mu)   * [exp(-tau0/mu0) - exp(-tau0/mu)]   (mu != mu0)")
    log("  I1_down_BOA(mu0) = p_rt * (tau0/mu0) * exp(-tau0/mu0)")
    log("  Stable unified downward form: I1 = p_rt*tau0*exp(-tau0/mu0)*expm1_ratio(z)/mu,")
    log("    z = tau0*(1/mu0 - 1/mu), expm1_ratio(z)=expm1(z)/z (=1 at z=0 exactly)")

    xk_rt_rayleigh = apply_single_scattering_albedo_scaling(XK_RAYLEIGH_PHYSICAL, OMEGA0_BENCHMARK).tolist()
    log(f"xk_rt (Rayleigh, benchmark omega0={OMEGA0_BENCHMARK}) = {xk_rt_rayleigh}")
    mu0 = float(np.cos(np.deg2rad(SZA_BENCHMARK_DEG)))
    log(f"mu0 (benchmark SZA=45deg) = {mu0!r}")

    all_passed = True
    max_error = 0.0

    # --- Full benchmark parameter matrix vs. independent quadrature ---
    grid_results = []
    for mu_mag in VIEW_MU_MAGNITUDES:
        for az_deg in RELATIVE_AZIMUTH_DEG:
            dphi = np.deg2rad(az_deg)

            up_analytic = float(exact_single_scattering_toa_upward(-mu_mag, mu0, dphi, TAU0_BENCHMARK, xk_rt_rayleigh))
            up_quad, up_err = quad_reference_upward(-mu_mag, mu0, dphi, TAU0_BENCHMARK, xk_rt_rayleigh)
            up_tol = quad_tolerance(up_err)
            up_diff = abs(up_analytic - up_quad)
            max_error = max(max_error, up_diff)
            up_passed = up_diff <= up_tol
            all_passed &= up_passed

            down_analytic = float(exact_single_scattering_boa_downward(mu_mag, mu0, dphi, TAU0_BENCHMARK, xk_rt_rayleigh))
            down_quad, down_err = quad_reference_downward(mu_mag, mu0, dphi, TAU0_BENCHMARK, xk_rt_rayleigh)
            down_tol = quad_tolerance(down_err)
            down_diff = abs(down_analytic - down_quad)
            max_error = max(max_error, down_diff)
            down_passed = down_diff <= down_tol
            all_passed &= down_passed

            grid_results.append(
                {
                    "mu_magnitude": mu_mag, "relative_azimuth_deg": az_deg,
                    "up_analytic": up_analytic, "up_quad": up_quad, "up_quad_err": up_err,
                    "up_diff": up_diff, "up_tol": up_tol, "up_passed": up_passed,
                    "down_analytic": down_analytic, "down_quad": down_quad, "down_quad_err": down_err,
                    "down_diff": down_diff, "down_tol": down_tol, "down_passed": down_passed,
                }
            )
    max_grid_err = max(max(r["up_diff"], r["down_diff"]) for r in grid_results)
    log(f"Full benchmark grid (8 mu x 5 azimuths x {{up,down}} = {len(grid_results)*2} points) "
        f"vs. independent quadrature: max error {max_grid_err:.3e}")

    # --- mu -> mu0 continuity study ---
    continuity_results = []
    for sign in (1.0, -1.0):
        for eps in (1e-2, 1e-4, 1e-6, 1e-8, 1e-10, 1e-12, 1e-15):
            mu = mu0 * (1.0 + sign * eps)
            if not (0.0 < mu <= 1.0):
                continue
            dphi = 0.7
            analytic = float(exact_single_scattering_boa_downward(mu, mu0, dphi, TAU0_BENCHMARK, xk_rt_rayleigh))
            quad_v, quad_e = quad_reference_downward(mu, mu0, dphi, TAU0_BENCHMARK, xk_rt_rayleigh)
            tol = quad_tolerance(quad_e)
            diff = abs(analytic - quad_v)
            max_error = max(max_error, diff)
            passed = diff <= tol
            all_passed &= passed
            continuity_results.append({"sign": sign, "eps": eps, "mu": mu, "analytic": analytic, "quad": quad_v, "diff": diff, "tol": tol, "passed": passed})
    max_continuity_err = max(r["diff"] for r in continuity_results)
    log(f"mu->mu0 continuity study ({len(continuity_results)} points, eps down to 1e-15 both sides): "
        f"max error vs. quadrature {max_continuity_err:.3e}")

    # exact mu=mu0
    exact_mu0_val = float(exact_single_scattering_boa_downward(mu0, mu0, 0.5, TAU0_BENCHMARK, xk_rt_rayleigh))
    exact_mu0_quad, exact_mu0_err = quad_reference_downward(mu0, mu0, 0.5, TAU0_BENCHMARK, xk_rt_rayleigh)
    exact_mu0_diff = abs(exact_mu0_val - exact_mu0_quad)
    max_error = max(max_error, exact_mu0_diff)
    exact_mu0_passed = exact_mu0_diff <= quad_tolerance(exact_mu0_err)
    all_passed &= exact_mu0_passed
    log(f"Exact mu=mu0: analytic={exact_mu0_val!r} quad={exact_mu0_quad!r} diff={exact_mu0_diff:.3e} "
        f"({'PASS' if exact_mu0_passed else 'FAIL'})")

    # --- optically thin limit study ---
    # Upward and downward use DIFFERENT geometry (mu=-mup for the upward
    # observation vs. mu=+mu_thin for the downward one), so p_rt differs
    # between the two and must be computed separately with the correct
    # sign of mu in each case (matching what the production functions
    # themselves pass to cos_scattering_angle internally).
    thin_results = []
    mup_thin = 0.6  # upward: mu = -mup_thin
    mu_thin = 0.6  # downward: mu = +mu_thin
    dphi_thin = 0.9
    p_rt_up_thin = float(legendre_phase_function(cos_scattering_angle(-mup_thin, mu0, dphi_thin), xk_rt_rayleigh))
    p_rt_down_thin = float(legendre_phase_function(cos_scattering_angle(mu_thin, mu0, dphi_thin), xk_rt_rayleigh))
    for tau0 in (1e-3, 1e-4, 1e-5, 1e-6):
        leading_up = p_rt_up_thin * tau0 / mup_thin
        exact_up = float(exact_single_scattering_toa_upward(-mup_thin, mu0, dphi_thin, tau0, xk_rt_rayleigh))
        rel_dev_up = abs(exact_up - leading_up) / abs(leading_up)

        leading_down = p_rt_down_thin * tau0 / mu_thin
        exact_down = float(exact_single_scattering_boa_downward(mu_thin, mu0, dphi_thin, tau0, xk_rt_rayleigh))
        rel_dev_down = abs(exact_down - leading_down) / abs(leading_down)

        thin_results.append({"tau0": tau0, "rel_dev_up": rel_dev_up, "rel_dev_down": rel_dev_down})
    log("Optically-thin-limit study (relative deviation of exact from leading-order p_rt*tau0/|mu|):")
    for r in thin_results:
        log(f"  tau0={r['tau0']:.0e}: rel_dev_up={r['rel_dev_up']:.3e} rel_dev_down={r['rel_dev_down']:.3e}")
    thin_limit_passed = all(r["rel_dev_up"] <= 10 * r["tau0"] and r["rel_dev_down"] <= 10 * r["tau0"] for r in thin_results)
    all_passed &= thin_limit_passed
    log(f"Thin-limit O(tau0) relative-deviation check: {'PASS' if thin_limit_passed else 'FAIL'}")

    # --- normalization negative controls ---
    log("")
    log("Normalization negative controls:")
    mu_nc, dphi_nc = 0.6, 0.4
    correct = float(exact_single_scattering_boa_downward(mu_nc, mu0, dphi_nc, TAU0_BENCHMARK, xk_rt_rayleigh))
    double_scaled_xk_rt = apply_single_scattering_albedo_scaling(xk_rt_rayleigh, OMEGA0_BENCHMARK).tolist()
    double_scaled = float(exact_single_scattering_boa_downward(mu_nc, mu0, dphi_nc, TAU0_BENCHMARK, double_scaled_xk_rt))
    physical_xk_wrong = float(exact_single_scattering_boa_downward(mu_nc, mu0, dphi_nc, TAU0_BENCHMARK, XK_RAYLEIGH_PHYSICAL))
    quad_v, _ = quad_reference_downward(mu_nc, mu0, dphi_nc, TAU0_BENCHMARK, xk_rt_rayleigh)
    negative_controls = {
        "correct": correct,
        "quad_reference": quad_v,
        "double_omega0_applied": double_scaled,
        "double_omega0_relative_diff": abs(double_scaled - correct) / abs(correct),
        "physical_xk_used_instead_of_rt": physical_xk_wrong,
        "physical_xk_relative_diff": abs(physical_xk_wrong - correct) / abs(correct),
        "extra_factor_2_detectable": abs(correct - 2 * quad_v) > 1e-6,
        "extra_factor_pi_detectable": abs(correct - np.pi * quad_v) > 1e-6,
    }
    for k, v in negative_controls.items():
        log(f"  {k}: {v!r}")
    negative_controls_passed = (
        negative_controls["double_omega0_relative_diff"] > 0.1
        and negative_controls["physical_xk_relative_diff"] > 0.5
        and negative_controls["extra_factor_2_detectable"]
        and negative_controls["extra_factor_pi_detectable"]
    )
    all_passed &= negative_controls_passed
    log(f"Negative controls all detect their respective bug classes: {'PASS' if negative_controls_passed else 'FAIL'}")

    log("")
    log(f"Overall max observed analytic-vs-quadrature error: {max_error:.3e}")
    log(f"Overall: {'PASS' if all_passed else 'FAIL'}")

    config = {
        "task": "T030H",
        "decision": "D021",
        "xk_rt_rayleigh": xk_rt_rayleigh,
        "mu0_benchmark": mu0,
        "tau0_benchmark": TAU0_BENCHMARK,
        "quad_epsabs": 1e-13,
        "quad_epsrel": 1e-12,
        "tolerance_formula": "max(1e-11, 30*quad_reported_err)",
        "source": "experiments/configs/t030_korkin_single_layer_benchmark.yaml",
    }
    config_path = run_dir / "config.yaml"
    config_path.write_text(json.dumps(config, indent=2) + "\n")

    metrics = {
        "max_observed_error": max_error,
        "all_passed": all_passed,
        "grid_max_error": max_grid_err,
        "grid_results": grid_results,
        "continuity_max_error": max_continuity_err,
        "continuity_results": continuity_results,
        "exact_mu0_diff": exact_mu0_diff,
        "thin_limit_results": thin_results,
        "thin_limit_passed": thin_limit_passed,
        "negative_controls": negative_controls,
        "negative_controls_passed": negative_controls_passed,
    }
    (run_dir / "metrics.json").write_text(json.dumps(metrics, indent=2, default=str) + "\n")

    lock_path = REPO_ROOT / "conda-linux-64.lock"

    manifest = {
        "run_id": run_id,
        "date_utc": datetime.now(timezone.utc).isoformat(),
        "git_commit": git_commit(),
        "git_dirty": git_dirty(),
        "git_dirty_note": (
            "T030H source/test files were present in the working tree at "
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
        "convergence_tolerance_note": "N/A -- closed-form exact solution; quadrature-derived tolerance in metrics.json",
        "comparison_rtol": None,
        "comparison_rtol_note": "N/A -- see per-case tolerance fields in metrics.json (quadrature-error-derived atol, not a benchmark radiance rtol)",
        "random_seed": None,
        "random_seed_note": "N/A -- fully deterministic, no randomness used",
        "machine_platform": platform.platform(),
        "solver_mode": "exact_single_scattering_closed_form_atmosphere_only",
        "output_files": ["config.yaml", "metrics.json", "stdout.log", "manifest.json"],
    }
    (run_dir / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n")
    (run_dir / "stdout.log").write_text("\n".join(log_lines) + "\n")

    print(f"\nRun directory: {run_dir}")
    return 0 if all_passed else 1


if __name__ == "__main__":
    raise SystemExit(main())
