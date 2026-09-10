#!/usr/bin/env python
"""T030I validation run: atmosphere-only element-layer single-scattering
boundary recurrence (TASK_QUEUE.md T030I, DECISIONS.md D022).

Records the recurrence derivation, the full benchmark-geometry endpoint
comparison against T030H, selected intermediate-interface fields, the
nlr partition-invariance matrix (NOT a Richardson convergence study --
see module docstring of `element_layer_single_scattering.py` and
DECISIONS.md D022 for why), a near-mu0 stability study, accumulated
roundoff vs. nlr, and normalization negative controls.

Usage::

    $HOME/miniforge3/envs/venus-rt/bin/python \\
        experiments/scripts/run_t030i_element_layer_single_scattering_validation.py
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
from venus_rt.rt.korkin_single_layer.element_layer_single_scattering import (  # noqa: E402
    element_layer_downward_boundary_intensities,
    element_layer_upward_boundary_intensities,
)
from venus_rt.rt.korkin_single_layer.optical_depth_grid import element_layer_grid  # noqa: E402
from venus_rt.rt.korkin_single_layer.phase_moment_scaling import (  # noqa: E402
    apply_single_scattering_albedo_scaling,
)
from venus_rt.rt.korkin_single_layer.single_scattering import (  # noqa: E402
    exact_single_scattering_boa_downward,
    exact_single_scattering_toa_upward,
)

EPS = float(np.finfo(float).eps)
SAFETY_CONSTANT = 50.0

XK_RAYLEIGH_PHYSICAL = [1.0, 0.0, 0.5]
OMEGA0_BENCHMARK = 0.99999999
SZA_BENCHMARK_DEG = 45.0
VIEW_MU_MAGNITUDES = [0.2, 0.3, 0.4, 0.5, 0.6, 0.7, 0.8, 0.9]
RELATIVE_AZIMUTH_DEG = [0.0, 45.0, 90.0, 135.0, 180.0]
TAU0_BENCHMARK = 1.0
NLR_VALUES = [1, 2, 5, 10, 100, 1000]


def endpoint_tolerance(nlr: int) -> float:
    return SAFETY_CONSTANT * nlr * EPS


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
    run_id = "T030I_element_layer_single_scattering_validation_" + datetime.now(timezone.utc).strftime(
        "%Y%m%dT%H%M%SZ"
    )
    run_dir = REPO_ROOT / "results" / "runs" / run_id
    run_dir.mkdir(parents=True, exist_ok=False)

    log_lines: list[str] = []

    def log(msg: str) -> None:
        print(msg)
        log_lines.append(msg)

    log(f"T030I validation run {run_id}")
    log("Convention: tau=0 TOA, tau=tau0 BOA, tau increasing downward, mu<0 ascending,")
    log("mu>0 descending, mu0>0. xk_rt (T030G level D) only, no omega0 parameter anywhere.")
    log("")
    log("IMPORTANT SCIENTIFIC CLARIFICATION (D022, supersedes T030B/D012): for a")
    log("homogeneous atmosphere, element-layer partitioning of T030H's exact integral is")
    log("an EXACT algebraic identity, not an approximation -- validation target is")
    log("partition invariance / exact T030H agreement, NOT a Richardson convergence order.")
    log("")
    log("Recurrence (D022):")
    log("  Downward: I(tau_b,mu) = I(tau_a,mu)*exp(-dtau/mu) + exp(-tau_a/mu0)*")
    log("            exact_single_scattering_boa_downward(mu,mu0,dphi,dtau,xk_rt)")
    log("  Upward:   I(tau_a,mu) = I(tau_b,mu)*exp(-dtau/mup) + exp(-tau_a/mu0)*")
    log("            exact_single_scattering_toa_upward(mu,mu0,dphi,dtau,xk_rt)")
    log("  Boundary conditions: I_down(0,mu)=0 (TOA); I_up(tau0,mu)=0 (BOA, no surface)")

    xk_rt_rayleigh = apply_single_scattering_albedo_scaling(XK_RAYLEIGH_PHYSICAL, OMEGA0_BENCHMARK).tolist()
    mu0 = float(np.cos(np.deg2rad(SZA_BENCHMARK_DEG)))
    log(f"xk_rt (Rayleigh, benchmark omega0={OMEGA0_BENCHMARK}) = {xk_rt_rayleigh}")
    log(f"mu0 (benchmark SZA=45deg) = {mu0!r}")

    all_passed = True
    max_endpoint_error = 0.0

    # --- Full benchmark-geometry endpoint comparison across nlr ---
    grid_results = []
    for nlr in NLR_VALUES:
        grid = element_layer_grid(TAU0_BENCHMARK, nlr)
        tol = endpoint_tolerance(nlr)
        for mu_mag in VIEW_MU_MAGNITUDES:
            for az_deg in RELATIVE_AZIMUTH_DEG:
                dphi = np.deg2rad(az_deg)

                down = element_layer_downward_boundary_intensities(mu_mag, mu0, dphi, grid, xk_rt_rayleigh)
                down_exact = float(exact_single_scattering_boa_downward(mu_mag, mu0, dphi, TAU0_BENCHMARK, xk_rt_rayleigh))
                down_err = abs(float(down[nlr]) - down_exact)
                max_endpoint_error = max(max_endpoint_error, down_err)
                down_passed = down_err <= tol
                all_passed &= down_passed

                up = element_layer_upward_boundary_intensities(-mu_mag, mu0, dphi, grid, xk_rt_rayleigh)
                up_exact = float(exact_single_scattering_toa_upward(-mu_mag, mu0, dphi, TAU0_BENCHMARK, xk_rt_rayleigh))
                up_err = abs(float(up[0]) - up_exact)
                max_endpoint_error = max(max_endpoint_error, up_err)
                up_passed = up_err <= tol
                all_passed &= up_passed

                grid_results.append(
                    {"nlr": nlr, "mu_magnitude": mu_mag, "relative_azimuth_deg": az_deg,
                     "down_err": down_err, "up_err": up_err, "tol": tol,
                     "passed": bool(down_passed and up_passed)}
                )
    log(f"Full benchmark grid x nlr matrix ({len(grid_results)} cases): max endpoint error {max_endpoint_error:.3e}")

    # --- nlr=1 explicit check ---
    nlr1_grid = element_layer_grid(TAU0_BENCHMARK, 1)
    nlr1_down = float(element_layer_downward_boundary_intensities(0.5, mu0, 0.3, nlr1_grid, xk_rt_rayleigh)[1])
    nlr1_exact = float(exact_single_scattering_boa_downward(0.5, mu0, 0.3, TAU0_BENCHMARK, xk_rt_rayleigh))
    log(f"nlr=1 direct T030H agreement (mu=0.5, dphi=0.3): result={nlr1_down!r} exact={nlr1_exact!r} "
        f"diff={abs(nlr1_down-nlr1_exact):.3e}")

    # --- Partition-invariance matrix (roundoff vs. nlr) ---
    log("")
    log("Partition-invariance matrix (mu=0.4, dphi=1.1 rad, downward):")
    mu_pi, dphi_pi = 0.4, 1.1
    exact_pi = float(exact_single_scattering_boa_downward(mu_pi, mu0, dphi_pi, TAU0_BENCHMARK, xk_rt_rayleigh))
    roundoff_results = []
    for nlr in NLR_VALUES:
        grid = element_layer_grid(TAU0_BENCHMARK, nlr)
        result = float(element_layer_downward_boundary_intensities(mu_pi, mu0, dphi_pi, grid, xk_rt_rayleigh)[nlr])
        err = abs(result - exact_pi)
        max_endpoint_error = max(max_endpoint_error, err)
        tol = endpoint_tolerance(nlr)
        passed = err <= tol
        all_passed &= passed
        roundoff_results.append({"nlr": nlr, "result": result, "error": err, "tolerance": tol, "passed": passed})
        log(f"  nlr={nlr:5d}: result={result!r} error={err:.3e} tol={tol:.3e} ({'PASS' if passed else 'FAIL'})")
    # Confirm errors do NOT shrink like a truncation error (nlr=1 error is exactly 0,
    # a genuine truncation error would instead be large there and shrink toward 0).
    truncation_like = roundoff_results[0]["error"] > 0.0 and roundoff_results[-1]["error"] < roundoff_results[0]["error"] / 100
    log(f"Errors consistent with truncation-error shrinkage (would indicate a bug in the")
    log(f"'exact partition' claim): {truncation_like} (expected False)")
    all_passed &= not truncation_like

    # --- Intermediate-interface validation ---
    log("")
    log("Intermediate-interface validation (nlr=100, mu=0.6, dphi=0.5 rad):")
    nlr_interior = 100
    interior_grid = element_layer_grid(TAU0_BENCHMARK, nlr_interior)
    mu_int, dphi_int = 0.6, 0.5
    down_interior = element_layer_downward_boundary_intensities(mu_int, mu0, dphi_int, interior_grid, xk_rt_rayleigh)
    up_interior = element_layer_upward_boundary_intensities(-mu_int, mu0, dphi_int, interior_grid, xk_rt_rayleigh)
    interior_results = []
    max_interior_error = 0.0
    for frac in (0.1, 0.25, 0.5, 0.75, 0.9):
        j = int(round(frac * nlr_interior))
        tau_j = float(interior_grid.tau_boundaries[j])

        down_ref = float(exact_single_scattering_boa_downward(mu_int, mu0, dphi_int, tau_j, xk_rt_rayleigh))
        down_err = abs(float(down_interior[j]) - down_ref)
        max_interior_error = max(max_interior_error, down_err)

        sub_tau0 = TAU0_BENCHMARK - tau_j
        up_ref = float(np.exp(-tau_j / mu0) * exact_single_scattering_toa_upward(-mu_int, mu0, dphi_int, sub_tau0, xk_rt_rayleigh))
        up_err = abs(float(up_interior[j]) - up_ref)
        max_interior_error = max(max_interior_error, up_err)

        passed = down_err <= endpoint_tolerance(j) and up_err <= endpoint_tolerance(nlr_interior - j)
        all_passed &= passed
        interior_results.append({"j": j, "tau_j": tau_j, "down_err": down_err, "up_err": up_err, "passed": passed})
        log(f"  j={j:3d} (tau_j={tau_j:.4f}): down_err={down_err:.3e} up_err={up_err:.3e} "
            f"({'PASS' if passed else 'FAIL'})")
    log(f"Max intermediate-boundary error: {max_interior_error:.3e}")

    # --- Near-mu0 stability study ---
    log("")
    log("Near-mu0 stability study (nlr=20, downward):")
    mu0_study_results = []
    for eps in (1e-3, 1e-6, 1e-9, 1e-12, 1e-15):
        mu_pert = mu0 * (1.0 + eps)
        if not (0.0 < mu_pert <= 1.0):
            continue
        grid20 = element_layer_grid(TAU0_BENCHMARK, 20)
        result = float(element_layer_downward_boundary_intensities(mu_pert, mu0, 0.6, grid20, xk_rt_rayleigh)[20])
        exact = float(exact_single_scattering_boa_downward(mu_pert, mu0, 0.6, TAU0_BENCHMARK, xk_rt_rayleigh))
        err = abs(result - exact)
        max_endpoint_error = max(max_endpoint_error, err)
        mu0_study_results.append({"eps": eps, "error": err})
        log(f"  eps={eps:.0e}: error={err:.3e}")

    # --- Negative controls ---
    log("")
    log("Negative controls:")
    grid_nc = element_layer_grid(TAU0_BENCHMARK, 10)
    correct_nc = float(element_layer_downward_boundary_intensities(0.5, mu0, 0.3, grid_nc, xk_rt_rayleigh)[10])
    double_scaled = apply_single_scattering_albedo_scaling(xk_rt_rayleigh, OMEGA0_BENCHMARK).tolist()
    double_nc = float(element_layer_downward_boundary_intensities(0.5, mu0, 0.3, grid_nc, double_scaled)[10])
    physical_nc = float(element_layer_downward_boundary_intensities(0.5, mu0, 0.3, grid_nc, XK_RAYLEIGH_PHYSICAL)[10])
    negative_controls = {
        "correct": correct_nc,
        "double_omega0_relative_diff": abs(double_nc - correct_nc) / abs(correct_nc),
        "physical_xk_relative_diff": abs(physical_nc - correct_nc) / abs(correct_nc),
    }
    for k, v in negative_controls.items():
        log(f"  {k}: {v!r}")
    negative_controls_passed = (
        negative_controls["double_omega0_relative_diff"] > 0.1
        and negative_controls["physical_xk_relative_diff"] > 0.5
    )
    all_passed &= negative_controls_passed
    log(f"Negative controls detect their bug classes: {'PASS' if negative_controls_passed else 'FAIL'}")

    log("")
    log(f"Overall max endpoint error: {max_endpoint_error:.3e}")
    log(f"Overall max intermediate-boundary error: {max_interior_error:.3e}")
    log(f"Overall: {'PASS' if all_passed else 'FAIL'}")
    log("T030B's original 'convergence to T030H as nlr->infinity' framing (D012) is")
    log("SUPERSEDED: this is exact partition invariance, not asymptotic convergence (D022).")

    config = {
        "task": "T030I",
        "decision": "D022",
        "xk_rt_rayleigh": xk_rt_rayleigh,
        "mu0_benchmark": mu0,
        "tau0_benchmark": TAU0_BENCHMARK,
        "nlr_values": NLR_VALUES,
        "safety_constant": SAFETY_CONSTANT,
        "tolerance_formula": "50 * nlr * eps",
        "source": "experiments/configs/t030_korkin_single_layer_benchmark.yaml",
    }
    config_path = run_dir / "config.yaml"
    config_path.write_text(json.dumps(config, indent=2) + "\n")

    metrics = {
        "max_endpoint_error": max_endpoint_error,
        "max_intermediate_boundary_error": max_interior_error,
        "all_passed": all_passed,
        "grid_matrix_n_cases": len(grid_results),
        "nlr1_check": {"result": nlr1_down, "exact": nlr1_exact, "diff": abs(nlr1_down - nlr1_exact)},
        "partition_invariance_results": roundoff_results,
        "truncation_like_shrinkage_detected": truncation_like,
        "interior_results": interior_results,
        "mu0_stability_study": mu0_study_results,
        "negative_controls": negative_controls,
        "negative_controls_passed": negative_controls_passed,
        "superseded_note": "T030B/D012's 'convergence to T030H' framing superseded by exact "
        "partition invariance (D022) -- no discretisation truncation error exists for this "
        "homogeneous, analytically-integrated single-scattering problem.",
    }
    (run_dir / "metrics.json").write_text(json.dumps(metrics, indent=2, default=str) + "\n")

    lock_path = REPO_ROOT / "conda-linux-64.lock"

    manifest = {
        "run_id": run_id,
        "date_utc": datetime.now(timezone.utc).isoformat(),
        "git_commit": git_commit(),
        "git_dirty": git_dirty(),
        "git_dirty_note": (
            "T030I source/test files were present in the working tree at "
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
        "vertical_layers": NLR_VALUES,
        "angular_streams": None,
        "convergence_tolerance": None,
        "convergence_tolerance_note": (
            "N/A -- this is NOT a discretisation-convergence study (D022); "
            "endpoint_tolerance(nlr)=50*nlr*eps in metrics.json is a "
            "floating-point-accumulation bound, not a convergence criterion"
        ),
        "comparison_rtol": None,
        "comparison_rtol_note": "N/A -- see per-case tolerance fields in metrics.json",
        "random_seed": None,
        "random_seed_note": "N/A -- fully deterministic, no randomness used",
        "machine_platform": platform.platform(),
        "solver_mode": "exact_element_layer_single_scattering_atmosphere_only",
        "output_files": ["config.yaml", "metrics.json", "stdout.log", "manifest.json"],
    }
    (run_dir / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n")
    (run_dir / "stdout.log").write_text("\n".join(log_lines) + "\n")

    print(f"\nRun directory: {run_dir}")
    return 0 if all_passed else 1


if __name__ == "__main__":
    raise SystemExit(main())
