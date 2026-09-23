#!/usr/bin/env python
"""T110 validation run: opaque Lambertian thermal surface boundary
(TASK_QUEUE.md T110, DECISIONS.md D050, THERMAL_RT_SPEC.md).

Assembles black/mirror limits, isothermal equilibrium, hemispheric-flux
conservation, angular-quadrature convergence against an analytic oracle,
2*pi/Kirchhoff negative controls, and T100+T110 bridged end-to-end
examples into one artifact (this task's own instruction 32).

Usage::

    $HOME/miniforge3/envs/venus-rt/bin/python \\
        experiments/scripts/run_t110_thermal_surface_boundary_validation.py

Writes ``results/runs/<run_id>/{manifest.json, config.yaml,
metrics.json, stdout.log}`` per CLAUDE.md §23.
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
from venus_rt.rt.korkin_single_layer.quadrature import double_gauss_hemisphere_quadrature  # noqa: E402
from venus_rt.rt.thermal.absorption_only import (  # noqa: E402
    thermal_absorption_downward,
    thermal_absorption_upward,
)
from venus_rt.rt.thermal.surface_boundary import (  # noqa: E402
    hemispheric_downward_flux,
    lambertian_thermal_surface_from_flux,
    lambertian_thermal_surface_from_quadrature,
)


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


def run_bridged_column(mu_hemisphere, w_hemisphere, dtau_layers, source_layers, I_toa_down, eps, B_surface):
    """T100 downward -> T110 surface -> T100 upward, no iteration
    (valid because the absorption-only atmosphere has no scattering)."""
    n_mu = mu_hemisphere.shape[0]
    n_spectral = dtau_layers.shape[1]
    I_down_boa = np.empty((n_mu, n_spectral))
    for j, mu in enumerate(mu_hemisphere):
        r_down = thermal_absorption_downward(float(mu), dtau_layers, source_layers, I_toa_down)
        I_down_boa[j, :] = r_down.emergent_radiance

    surf = lambertian_thermal_surface_from_quadrature(eps, B_surface, mu_hemisphere, w_hemisphere, I_down_boa)

    I_toa_up = np.empty((n_mu, n_spectral))
    for j, mu in enumerate(mu_hemisphere):
        r_up = thermal_absorption_upward(-float(mu), dtau_layers, source_layers, surf.I_up_surface)
        I_toa_up[j, :] = r_up.emergent_radiance

    return I_down_boa, surf, I_toa_up


def main() -> int:
    run_id = "T110_thermal_surface_boundary_validation_" + datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    run_dir = REPO_ROOT / "results" / "runs" / run_id
    run_dir.mkdir(parents=True, exist_ok=False)

    log_lines: list[str] = []

    def log(msg: str) -> None:
        print(msg)
        log_lines.append(msg)

    log(f"T110 validation run {run_id}")
    log("Opaque Lambertian thermal surface boundary condition (TASK_QUEUE.md T110).")

    metrics: dict = {}

    # 1. Black-surface limit
    B = np.array([2.5, 7.1, 0.0])
    max_black_err = 0.0
    for F_down in (np.array([0.0, 0.0, 0.0]), np.array([1.0, 5.0, 100.0])):
        r = lambertian_thermal_surface_from_flux(1.0, B, F_down)
        max_black_err = max(max_black_err, float(np.max(np.abs(r.I_up_surface - B))))
    metrics["black_surface_limit_max_abs_error"] = max_black_err
    log(f"  black-surface limit max abs error: {max_black_err:.3e}")

    # 2. Perfectly reflecting limit
    F_down_mirror = np.array([3.14159, 6.0])
    r_mirror = lambertian_thermal_surface_from_flux(0.0, np.array([9.0, 4.0]), F_down_mirror)
    metrics["perfect_reflector_limit_max_abs_error"] = float(np.max(np.abs(r_mirror.I_up_surface - F_down_mirror / np.pi)))
    log(f"  perfect-reflector limit max abs error: {metrics['perfect_reflector_limit_max_abs_error']:.3e}")

    # 3. No-downwelling limit
    B_nd = np.array([5.0, 2.0, 0.0])
    max_nd_err = 0.0
    for eps in (0.0, 0.2, 0.5, 0.8, 1.0):
        r = lambertian_thermal_surface_from_flux(eps, B_nd, np.zeros(3))
        max_nd_err = max(max_nd_err, float(np.max(np.abs(r.I_up_surface - eps * B_nd))))
    metrics["no_downwelling_limit_max_abs_error"] = max_nd_err
    log(f"  no-downwelling limit max abs error: {max_nd_err:.3e}")

    # 4. Isothermal equilibrium (flux + quadrature APIs)
    B_eq = np.array([1.0, 4.4, 273.15])
    F_eq = np.pi * B_eq
    max_eq_err = 0.0
    for eps in (0.0, 0.13, 0.25, 0.5, 0.77, 1.0):
        r = lambertian_thermal_surface_from_flux(eps, B_eq, F_eq)
        max_eq_err = max(max_eq_err, float(np.max(np.abs(r.I_up_surface - B_eq))))
    q_eq = double_gauss_hemisphere_quadrature(8)
    I_down_const = np.tile(np.array([2.5]), (8, 1))
    for eps in (0.0, 0.3, 0.6, 1.0):
        r = lambertian_thermal_surface_from_quadrature(eps, np.array([2.5]), q_eq.mu_hemisphere, q_eq.w_hemisphere, I_down_const)
        max_eq_err = max(max_eq_err, float(abs(r.I_up_surface[0] - 2.5)))
    metrics["isothermal_equilibrium_max_abs_error"] = max_eq_err
    log(f"  isothermal equilibrium max abs error: {max_eq_err:.3e}")

    # 5. Surface flux conservation (6 random spectral cases)
    max_conservation_err = 0.0
    for seed in range(6):
        rng = np.random.default_rng(seed)
        n_spectral = int(rng.integers(1, 6))
        B_c = rng.uniform(0.0, 15.0, size=n_spectral)
        F_c = rng.uniform(0.0, 15.0, size=n_spectral)
        eps_c = rng.uniform(0.0, 1.0, size=n_spectral)
        r = lambertian_thermal_surface_from_flux(eps_c, B_c, F_c)
        F_up_expected = np.pi * eps_c * B_c + r.rho * F_c
        F_up_actual = np.pi * r.I_up_surface
        max_conservation_err = max(max_conservation_err, float(np.max(np.abs(F_up_actual - F_up_expected))))
    metrics["surface_flux_conservation_max_abs_error"] = max_conservation_err
    log(f"  surface flux conservation max abs error: {max_conservation_err:.3e}")

    # 6. Quadrature analytic-oracle convergence: I(mu)=a+b*mu+c*mu^2
    a, b, c = 1.0, 2.0, 3.0
    F_exact = 2.0 * np.pi * (a / 2.0 + b / 3.0 + c / 4.0)
    oracle_errors = {}
    for ng1 in (1, 2, 3, 5, 8):
        q = double_gauss_hemisphere_quadrature(ng1)
        I_down = (a + b * q.mu_hemisphere + c * q.mu_hemisphere**2).reshape(-1, 1)
        F_num = hemispheric_downward_flux(q.mu_hemisphere, q.w_hemisphere, I_down)
        oracle_errors[f"ng1_{ng1}"] = float(abs(float(F_num[0]) - F_exact))
    metrics["quadrature_analytic_oracle_errors"] = oracle_errors
    log(f"  quadrature analytic-oracle errors by ng1: {oracle_errors}")

    # 7. 2*pi negative control (test-only, not production)
    B_neg = np.array([5.0])
    F_neg = np.pi * B_neg
    eps_neg, rho_neg = 0.5, 0.5
    I_up_wrong_2pi = eps_neg * B_neg + rho_neg * F_neg / (2.0 * np.pi)
    metrics["negative_control_2pi_equilibrium_violation"] = float(abs(I_up_wrong_2pi[0] - B_neg[0]))
    log(f"  2*pi negative control equilibrium violation (expected large, non-passing by design): "
        f"{metrics['negative_control_2pi_equilibrium_violation']:.3e}")

    # 8. Kirchhoff negative control (test-only, not production)
    rho_wrong = 1.0 - eps_neg**2
    I_up_wrong_kirchhoff = eps_neg * B_neg + rho_wrong * F_neg / np.pi
    metrics["negative_control_kirchhoff_equilibrium_violation"] = float(abs(I_up_wrong_kirchhoff[0] - B_neg[0]))
    log(f"  Kirchhoff negative control equilibrium violation (expected large, non-passing by design): "
        f"{metrics['negative_control_kirchhoff_equilibrium_violation']:.3e}")

    # 9. T100+T110 bridge: vacuum + black surface
    q3 = double_gauss_hemisphere_quadrature(3)
    dtau_vac = np.zeros((1, 2))
    S_vac = np.zeros((1, 2))
    rng_vac = np.random.default_rng(5)
    I_toa_down_vac = rng_vac.uniform(0.0, 10.0, size=2)
    B_vac = np.array([7.7, 1.1])
    _, surf_vac, I_toa_up_vac = run_bridged_column(q3.mu_hemisphere, q3.w_hemisphere, dtau_vac, S_vac, I_toa_down_vac, 1.0, B_vac)
    metrics["bridge_vacuum_black_surface_max_abs_error"] = float(np.max(np.abs(I_toa_up_vac - B_vac)))
    log(f"  bridge vacuum+black-surface max abs error: {metrics['bridge_vacuum_black_surface_max_abs_error']:.3e}")

    # 10. T100+T110 bridge: vacuum + grey surface + zero space radiance
    eps_grey = np.array([0.1, 0.5, 0.9])
    B_grey = np.array([4.0, 8.0, 12.0])
    dtau_grey = np.zeros((1, 3))
    S_grey = np.zeros((1, 3))
    I_toa_down_grey = np.zeros(3)
    _, surf_grey, I_toa_up_grey = run_bridged_column(
        q3.mu_hemisphere, q3.w_hemisphere, dtau_grey, S_grey, I_toa_down_grey, eps_grey, B_grey
    )
    expected_grey = eps_grey * B_grey
    metrics["bridge_vacuum_grey_surface_max_abs_error"] = float(np.max(np.abs(I_toa_up_grey - expected_grey)))
    log(f"  bridge vacuum+grey-surface max abs error: {metrics['bridge_vacuum_grey_surface_max_abs_error']:.3e}")

    # 11. T100+T110 bridge: full isothermal column equilibrium
    q4 = double_gauss_hemisphere_quadrature(4)
    B_iso = np.array([5.0, 11.0])
    rng_iso = np.random.default_rng(9)
    n_layers_iso = 6
    dtau_iso = rng_iso.uniform(0.0, 2.0, size=(n_layers_iso, 2))
    S_iso = np.tile(B_iso, (n_layers_iso, 1))
    I_toa_down_iso = B_iso.copy()
    max_iso_bridge_err = 0.0
    for eps_value in (0.0, 0.3, 0.7, 1.0):
        eps_iso = np.full(2, eps_value)
        _, surf_iso, I_toa_up_iso = run_bridged_column(
            q4.mu_hemisphere, q4.w_hemisphere, dtau_iso, S_iso, I_toa_down_iso, eps_iso, B_iso
        )
        max_iso_bridge_err = max(max_iso_bridge_err, float(np.max(np.abs(I_toa_up_iso - B_iso))))
        max_iso_bridge_err = max(max_iso_bridge_err, float(np.max(np.abs(surf_iso.I_up_surface - B_iso))))
    metrics["bridge_isothermal_column_equilibrium_max_abs_error"] = max_iso_bridge_err
    log(f"  bridge isothermal-column equilibrium max abs error: {max_iso_bridge_err:.3e}")

    # 12. T100+T110 bridge: cold space
    rng_cold = np.random.default_rng(13)
    dtau_cold = rng_cold.uniform(0.2, 2.0, size=(4, 2))
    S_cold = rng_cold.uniform(1.0, 10.0, size=(4, 2))
    I_toa_down_cold = np.zeros(2)
    eps_cold = np.array([0.4, 0.8])
    B_cold = rng_cold.uniform(1.0, 10.0, size=2)
    I_down_boa_cold, surf_cold, I_toa_up_cold = run_bridged_column(
        q4.mu_hemisphere, q4.w_hemisphere, dtau_cold, S_cold, I_toa_down_cold, eps_cold, B_cold
    )
    metrics["bridge_cold_space_downwelling_boa_min"] = float(np.min(I_down_boa_cold))
    metrics["bridge_cold_space_F_down_min"] = float(np.min(surf_cold.F_down))
    metrics["bridge_cold_space_toa_up_min"] = float(np.min(I_toa_up_cold))
    log(
        "  bridge cold-space: downwelling BOA min "
        f"{metrics['bridge_cold_space_downwelling_boa_min']:.3e}, "
        f"F_down min {metrics['bridge_cold_space_F_down_min']:.3e}, "
        f"TOA-up min {metrics['bridge_cold_space_toa_up_min']:.3e}"
    )

    all_passed = (
        metrics["black_surface_limit_max_abs_error"] < 1e-10
        and metrics["perfect_reflector_limit_max_abs_error"] < 1e-10
        and metrics["no_downwelling_limit_max_abs_error"] < 1e-10
        and metrics["isothermal_equilibrium_max_abs_error"] < 1e-9
        and metrics["surface_flux_conservation_max_abs_error"] < 1e-9
        and all(v < 1e-9 for k, v in oracle_errors.items() if k != "ng1_1")
        and metrics["negative_control_2pi_equilibrium_violation"] > 1e-3
        and metrics["negative_control_kirchhoff_equilibrium_violation"] > 1e-3
        and metrics["bridge_vacuum_black_surface_max_abs_error"] < 1e-10
        and metrics["bridge_vacuum_grey_surface_max_abs_error"] < 1e-10
        and metrics["bridge_isothermal_column_equilibrium_max_abs_error"] < 1e-9
        and metrics["bridge_cold_space_downwelling_boa_min"] > 0.0
        and metrics["bridge_cold_space_F_down_min"] > 0.0
        and metrics["bridge_cold_space_toa_up_min"] >= 0.0
    )
    log(f"Overall: {'PASS' if all_passed else 'FAIL'}")

    config = {"task": "T110", "source": "TASK_QUEUE.md T110; THERMAL_RT_SPEC.md"}
    config_path = run_dir / "config.yaml"
    config_path.write_text(json.dumps(config, indent=2) + "\n")

    metrics["all_passed"] = all_passed
    (run_dir / "metrics.json").write_text(json.dumps(metrics, indent=2, default=str) + "\n")

    lock_path = REPO_ROOT / "conda-linux-64.lock"
    manifest = {
        "run_id": run_id,
        "date_utc": datetime.now(timezone.utc).isoformat(),
        "git_commit": git_commit(),
        "git_dirty": git_dirty(),
        "git_dirty_note": (
            "T110 source/test files were present in the working tree at "
            "run time and committed immediately after, referencing this run_id."
        ),
        "code_version": f"venus_rt {venus_rt.__version__}",
        "python_version": sys.version,
        "environment_lock_hash": sha256_of(lock_path) if lock_path.exists() else None,
        "dataset_product_ids": [],
        "raw_data_checksums": "N/A -- no external dataset, synthetic/analytic validation only",
        "configuration_hash": sha256_of(config_path),
        "atmospheric_profile": None,
        "atmospheric_profile_note": "N/A -- generic thermal surface-boundary kernel, no Venus atmosphere",
        "spectroscopy_version": None,
        "spectroscopy_version_note": "N/A -- prescribed B_surface/F_down/I_down, no spectroscopy",
        "cloud_model": None,
        "wavelength_grid": None,
        "vertical_layers": None,
        "vertical_layers_note": "synthetic, varies per test case; only used by the T100 bridge cases",
        "angular_streams": "double-Gauss hemisphere quadrature, ng1 in (1,2,3,4,5,6,8) across cases (T030C reused as a numeric convention only)",
        "convergence_tolerance": None,
        "convergence_tolerance_note": "N/A -- exact closed-form boundary condition, no iteration",
        "random_seed": None,
        "random_seed_note": "per-case numpy.random.default_rng seeds, recorded in this script's own source",
        "machine_platform": platform.platform(),
        "solver_mode": "opaque_lambertian_thermal_surface_boundary",
        "output_files": ["config.yaml", "metrics.json", "stdout.log", "manifest.json"],
    }
    (run_dir / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n")
    (run_dir / "stdout.log").write_text("\n".join(log_lines) + "\n")

    print(f"\nRun directory: {run_dir}")
    return 0 if all_passed else 1


if __name__ == "__main__":
    raise SystemExit(main())
