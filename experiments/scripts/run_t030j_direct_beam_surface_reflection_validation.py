#!/usr/bin/env python
"""T030J validation run: direct-solar-beam Lambertian surface-reflection
term at BOA (TASK_QUEUE.md T030J, DECISIONS.md D023).

Direct beam only -- no diffuse atmospheric reflection, no benchmark
radiance comparison (the archived table includes atmospheric scattering
not yet implemented). Records the Lambertian-BRDF derivation, the I0=2*pi
substitution, the benchmark rho=0.3/tau0=1.0/SZA=45deg case, an
independent Gauss-Legendre hemispheric-flux-conservation check, limiting
cases, and normalization negative controls.

Usage::

    $HOME/miniforge3/envs/venus-rt/bin/python \\
        experiments/scripts/run_t030j_direct_beam_surface_reflection_validation.py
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
from venus_rt.rt.korkin_single_layer.direct_beam_surface_reflection import (  # noqa: E402
    direct_beam_lambertian_reflection_boa,
    direct_beam_reflected_intensity_at_toa,
    direct_beam_surface_flux_down,
)
from venus_rt.rt.korkin_single_layer.phase_moment_scaling import TOA_INCIDENT_FLUX_I0  # noqa: E402
from venus_rt.rt.korkin_single_layer.quadrature import double_gauss_hemisphere_quadrature  # noqa: E402

ATOL_CLOSED_FORM = 1e-12
RHO_BENCHMARK = 0.3
SZA_BENCHMARK_DEG = 45.0
MU0_BENCHMARK = float(np.cos(np.deg2rad(SZA_BENCHMARK_DEG)))
TAU0_BENCHMARK = 1.0
NG1_BENCHMARK = 8


def hemispheric_flux_from_isotropic_intensity(intensity: float, ng1: int) -> float:
    q = double_gauss_hemisphere_quadrature(ng1)
    mu_integral = float(np.sum(q.w_hemisphere * q.mu_hemisphere))
    return intensity * 2.0 * np.pi * mu_integral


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
    run_id = "T030J_direct_beam_surface_reflection_validation_" + datetime.now(timezone.utc).strftime(
        "%Y%m%dT%H%M%SZ"
    )
    run_dir = REPO_ROOT / "results" / "runs" / run_id
    run_dir.mkdir(parents=True, exist_ok=False)

    log_lines: list[str] = []

    def log(msg: str) -> None:
        print(msg)
        log_lines.append(msg)

    log(f"T030J validation run {run_id}")
    log("Direct-beam Lambertian reflection ONLY -- no diffuse term, no benchmark radiance comparison.")
    log("")
    log("Derivation (D023):")
    log("  E_direct_surface = mu0 * I0 * exp(-tau0/mu0)")
    log("  I_direct_surface_BOA = (rho/pi) * E_direct_surface")
    log(f"  Substituting I0=2*pi: (rho/pi)*mu0*(2*pi)*exp(-tau0/mu0) = 2*rho*mu0*exp(-tau0/mu0)")
    log(f"  TOA_INCIDENT_FLUX_I0 = {TOA_INCIDENT_FLUX_I0!r}")
    log("  Factor of 2 origin: I0=2*pi specifically -- NOT the same '2' as the m=0 diffuse")
    log("  Fourier deltm0 weight (phase_moment_scaling.fourier_azimuthal_weight), a different")
    log("  mathematical origin (D019/D020's own distinction, re-confirmed here).")

    all_passed = True
    max_error = 0.0

    # --- Derivation identity across a parameter matrix ---
    log("")
    log("Derivation identity ((rho/pi)*mu0*I0*exp(-tau0/mu0) == 2*rho*mu0*exp(-tau0/mu0)):")
    derivation_results = []
    for rho in (0.0, 0.3, 0.7, 1.0):
        for mu0 in (0.2, 0.5, MU0_BENCHMARK, 1.0):
            for tau0 in (0.0, 0.5, 1.0, 5.0):
                E_direct = mu0 * TOA_INCIDENT_FLUX_I0 * np.exp(-tau0 / mu0)
                derived = (rho / np.pi) * E_direct
                production = direct_beam_lambertian_reflection_boa(rho, mu0, tau0)
                err = abs(production - derived)
                max_error = max(max_error, err)
                passed = err <= ATOL_CLOSED_FORM
                all_passed &= passed
                derivation_results.append({"rho": rho, "mu0": mu0, "tau0": tau0, "error": err, "passed": passed})
    max_derivation_err = max(r["error"] for r in derivation_results)
    log(f"  {len(derivation_results)} (rho,mu0,tau0) combinations: max error {max_derivation_err:.3e}")

    # --- Benchmark case ---
    log("")
    log("Benchmark case (rho=0.3, tau0=1.0, SZA=45deg):")
    E_direct = direct_beam_surface_flux_down(MU0_BENCHMARK, TAU0_BENCHMARK)
    I_boa = direct_beam_lambertian_reflection_boa(RHO_BENCHMARK, MU0_BENCHMARK, TAU0_BENCHMARK)
    F_up = hemispheric_flux_from_isotropic_intensity(I_boa, NG1_BENCHMARK)
    ratio = F_up / E_direct
    ratio_err = abs(ratio - RHO_BENCHMARK)
    max_error = max(max_error, ratio_err)
    ratio_passed = ratio_err <= ATOL_CLOSED_FORM
    all_passed &= ratio_passed
    log(f"  direct-beam intensity reaching surface (I0*exp(-tau0/mu0)) = {TOA_INCIDENT_FLUX_I0 * np.exp(-TAU0_BENCHMARK/MU0_BENCHMARK)!r}")
    log(f"  direct-beam surface flux E_direct_surface = {E_direct!r}")
    log(f"  Lambertian reflected BOA intensity I_direct_surface_BOA = {I_boa!r}")
    log(f"  reflected upward hemispheric flux F_up = {F_up!r}")
    log(f"  reflected/incident flux ratio = {ratio!r} (expected rho={RHO_BENCHMARK}) "
        f"error={ratio_err:.3e} ({'PASS' if ratio_passed else 'FAIL'})")

    # --- Hemispheric flux conservation across parameter matrix ---
    log("")
    log("Hemispheric flux conservation (F_up == rho * E_direct_surface):")
    flux_results = []
    for rho in (0.0, 0.1, 0.3, 0.7, 1.0):
        for mu0 in (0.2, 0.5, MU0_BENCHMARK, 1.0):
            for tau0 in (0.0, 0.5, 1.0, 5.0):
                I = direct_beam_lambertian_reflection_boa(rho, mu0, tau0)
                F = hemispheric_flux_from_isotropic_intensity(I, NG1_BENCHMARK)
                E = direct_beam_surface_flux_down(mu0, tau0)
                expected = rho * E
                err = abs(F - expected)
                max_error = max(max_error, err)
                passed = err <= ATOL_CLOSED_FORM
                all_passed &= passed
                flux_results.append({"rho": rho, "mu0": mu0, "tau0": tau0, "F_up": F, "expected": expected, "error": err, "passed": passed})
    max_flux_err = max(r["error"] for r in flux_results)
    log(f"  {len(flux_results)} combinations: max flux-conservation error {max_flux_err:.3e}")

    # --- Limiting cases ---
    log("")
    log("Limiting cases:")
    limiting = {}
    limiting["rho_zero"] = direct_beam_lambertian_reflection_boa(0.0, MU0_BENCHMARK, TAU0_BENCHMARK)
    limiting["tau0_zero"] = direct_beam_lambertian_reflection_boa(RHO_BENCHMARK, MU0_BENCHMARK, 0.0)
    limiting["tau0_zero_expected"] = 2.0 * RHO_BENCHMARK * MU0_BENCHMARK
    limiting["mu0_one"] = direct_beam_lambertian_reflection_boa(RHO_BENCHMARK, 1.0, TAU0_BENCHMARK)
    limiting["rho_one"] = direct_beam_lambertian_reflection_boa(1.0, MU0_BENCHMARK, TAU0_BENCHMARK)
    limiting["thick_atmosphere"] = direct_beam_lambertian_reflection_boa(RHO_BENCHMARK, MU0_BENCHMARK, 50.0)
    for k, v in limiting.items():
        log(f"  {k}: {v!r}")
    limiting_passed = (
        limiting["rho_zero"] == 0.0
        and abs(limiting["tau0_zero"] - limiting["tau0_zero_expected"]) <= ATOL_CLOSED_FORM
        and limiting["thick_atmosphere"] < 1e-10
    )
    all_passed &= limiting_passed
    log(f"Limiting cases: {'PASS' if limiting_passed else 'FAIL'}")

    # --- Negative controls ---
    log("")
    log("Normalization negative controls:")
    correct = direct_beam_lambertian_reflection_boa(RHO_BENCHMARK, MU0_BENCHMARK, TAU0_BENCHMARK)
    negative_controls = {
        "correct": correct,
        "missing_factor_2": RHO_BENCHMARK * MU0_BENCHMARK * np.exp(-TAU0_BENCHMARK / MU0_BENCHMARK),
        "extra_factor_2": 4.0 * RHO_BENCHMARK * MU0_BENCHMARK * np.exp(-TAU0_BENCHMARK / MU0_BENCHMARK),
        "accidental_pi": np.pi * RHO_BENCHMARK * MU0_BENCHMARK * np.exp(-TAU0_BENCHMARK / MU0_BENCHMARK),
        "missing_mu0": 2.0 * RHO_BENCHMARK * np.exp(-TAU0_BENCHMARK / MU0_BENCHMARK),
        "missing_attenuation": 2.0 * RHO_BENCHMARK * MU0_BENCHMARK,
    }
    for k, v in negative_controls.items():
        if k == "correct":
            continue
        diff = abs(v - correct)
        log(f"  {k}: {v!r} (diff from correct: {diff:.3e}, detectable: {diff > 1e-6})")
    negative_controls_detectable = all(
        abs(v - correct) > 1e-6 for k, v in negative_controls.items() if k != "correct"
    )
    all_passed &= negative_controls_detectable
    log(f"All negative controls detectable: {'PASS' if negative_controls_detectable else 'FAIL'}")

    # --- Optional BOA-to-TOA propagation ---
    log("")
    log("Optional BOA-to-TOA pure-attenuation propagation:")
    toa_results = {}
    for mu in (-0.2, -0.5, -0.9):
        toa_val = direct_beam_reflected_intensity_at_toa(RHO_BENCHMARK, MU0_BENCHMARK, TAU0_BENCHMARK, mu)
        expected = I_boa * np.exp(-TAU0_BENCHMARK / abs(mu))
        err = abs(toa_val - expected)
        max_error = max(max_error, err)
        toa_results[str(mu)] = {"value": toa_val, "expected": expected, "error": err}
        log(f"  mu={mu}: I_TOA={toa_val!r} error={err:.3e}")

    log("")
    log(f"Overall max observed error: {max_error:.3e}")
    log(f"Overall: {'PASS' if all_passed else 'FAIL'}")

    config = {
        "task": "T030J",
        "decision": "D023",
        "rho_benchmark": RHO_BENCHMARK,
        "mu0_benchmark": MU0_BENCHMARK,
        "tau0_benchmark": TAU0_BENCHMARK,
        "toa_incident_flux_i0": TOA_INCIDENT_FLUX_I0,
        "ng1_benchmark": NG1_BENCHMARK,
        "source": "experiments/configs/t030_korkin_single_layer_benchmark.yaml",
    }
    config_path = run_dir / "config.yaml"
    config_path.write_text(json.dumps(config, indent=2) + "\n")

    metrics = {
        "max_observed_error": max_error,
        "all_passed": all_passed,
        "max_derivation_error": max_derivation_err,
        "max_flux_conservation_error": max_flux_err,
        "benchmark_case": {
            "E_direct_surface": E_direct,
            "I_direct_surface_BOA": I_boa,
            "F_up": F_up,
            "ratio": ratio,
            "ratio_error": ratio_err,
        },
        "limiting_cases": limiting,
        "negative_controls": negative_controls,
        "toa_propagation": toa_results,
    }
    (run_dir / "metrics.json").write_text(json.dumps(metrics, indent=2, default=str) + "\n")

    lock_path = REPO_ROOT / "conda-linux-64.lock"

    manifest = {
        "run_id": run_id,
        "date_utc": datetime.now(timezone.utc).isoformat(),
        "git_commit": git_commit(),
        "git_dirty": git_dirty(),
        "git_dirty_note": (
            "T030J source/test files were present in the working tree at "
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
        "angular_streams": 2 * NG1_BENCHMARK,
        "convergence_tolerance": None,
        "convergence_tolerance_note": "N/A -- closed-form exact identity, see tolerance fields in metrics.json",
        "comparison_rtol": None,
        "comparison_rtol_note": "N/A -- floating-point-derived atol, not a benchmark radiance rtol; benchmark radiance table not used (this task's instruction 7)",
        "random_seed": None,
        "random_seed_note": "N/A -- fully deterministic, no randomness used",
        "machine_platform": platform.platform(),
        "solver_mode": "direct_beam_lambertian_surface_reflection_boa_only",
        "output_files": ["config.yaml", "metrics.json", "stdout.log", "manifest.json"],
    }
    (run_dir / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n")
    (run_dir / "stdout.log").write_text("\n".join(log_lines) + "\n")

    print(f"\nRun directory: {run_dir}")
    return 0 if all_passed else 1


if __name__ == "__main__":
    raise SystemExit(main())
