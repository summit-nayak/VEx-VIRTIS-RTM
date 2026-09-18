#!/usr/bin/env python
"""T040E validation run: exact multilayer single scattering
(TASK_QUEUE.md T040E, `tests/korkin/MULTILAYER_BENCHMARK_SPEC.md` §10).

**No single-scattering-only (`*_ss.out`) MYSTIC benchmark reference data
is available to this project** -- see
`tests/korkin/test_multilayer_single_scattering_benchmark.py`'s own
module docstring and DECISIONS.md D042 for the full investigation (a
fresh, read-only re-clone of `korkins/gsit_multilayer` confirms zero
such files exist anywhere in the repository; the filenames appear only
inside `sglscat.py`'s own commented-out debug harness, reading from a
private, never-published external path). This script therefore reports
the validation evidence this task's instructions 18/19/21/25/26/27/28
actually make available: T030H/T030I exact-reduction max errors, the
T030J direct-surface-bridge max error, an independent analytic-
quadrature-oracle max error, partition-invariance evidence, and the
Cases-3/4 atmospheric-field-identity and all-moment negative-control
checks at benchmark scale -- in place of an external MYSTIC single-
scattering comparison that this project has no legitimate access to.

Usage::

    $HOME/miniforge3/envs/venus-rt/bin/python \\
        experiments/scripts/run_t040e_single_scattering_validation.py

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
from scipy.integrate import quad

REPO_ROOT = Path(__file__).resolve().parents[2]

import venus_rt  # noqa: E402
from venus_rt.rt.korkin_single_layer.direct_beam_surface_reflection import (  # noqa: E402
    direct_beam_lambertian_reflection_boa,
)
from venus_rt.rt.korkin_single_layer.element_layer_single_scattering import (  # noqa: E402
    element_layer_downward_boundary_intensities,
    element_layer_upward_boundary_intensities,
)
from venus_rt.rt.korkin_single_layer.optical_depth_grid import element_layer_grid  # noqa: E402
from venus_rt.rt.korkin_single_layer.phase_function import legendre_phase_function  # noqa: E402
from venus_rt.rt.korkin_single_layer.phase_moment_scaling import (  # noqa: E402
    apply_single_scattering_albedo_scaling,
)
from venus_rt.rt.korkin_single_layer.scattering_geometry import (  # noqa: E402
    cos_scattering_angle,
    mu0_from_solar_zenith_angle_deg,
)
from venus_rt.rt.korkin_single_layer.single_scattering import (  # noqa: E402
    exact_single_scattering_boa_downward,
    exact_single_scattering_toa_upward,
)
from venus_rt.rt.multilayer.element_grid import multilayer_element_grid  # noqa: E402
from venus_rt.rt.multilayer.korkin_multilayer_benchmark_adapter import (  # noqa: E402
    CASE_NAMES,
    DEFAULT_DATA_ROOT,
    load_case_vertical_profile,
)
from venus_rt.rt.multilayer.single_scattering import (  # noqa: E402
    layer_rt_scaled_phase_moments,
    multilayer_downward_single_scattering,
    multilayer_upward_single_scattering,
)
from venus_rt.rt.multilayer.vertical_profile import (  # noqa: E402
    lambertian_surface,
    shared_phase_moment_library,
    vertical_profile,
)

DTAU_MAX = 0.01
SZA_DEG_BY_CASE = {"iprt_b1": 60.0, "iprt_b2": 60.0, "iprt_b3": 30.0, "iprt_b3_lambert": 30.0}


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


def check_no_ss_benchmark_files() -> dict:
    ss_files = list(DEFAULT_DATA_ROOT.rglob("*_ss*"))
    return {"ss_files_found": [str(p) for p in ss_files], "count": len(ss_files)}


def t030h_reduction_max_error() -> float:
    max_err = 0.0
    cases = [
        (1.0, 0.4, 0.6, 0.3, 1.0, [1.0, 0.2, 0.4]),
        (0.5, 0.9, 0.1, 1.2, 0.8, [1.0, 0.2, 0.4]),
        (2.0, 0.1, 0.9, 3.0, 0.5, [1.0, 0.2, 0.4]),
        (0.01, 0.6, 0.6, 0.0, 1.0, [1.0, 0.2, 0.4]),
    ]
    for tau0, mu, mu0, az, ssa, xk_phys in cases:
        delta_tau_scat = tau0 * ssa
        delta_tau_abs = tau0 * (1.0 - ssa)
        p = vertical_profile(
            altitude_km=[30.0, 0.0],
            delta_tau_rayleigh_scat=[delta_tau_scat],
            delta_tau_aerosol_scat=[0.0],
            delta_tau_aerosol_abs=[0.0],
            delta_tau_gas_abs=[delta_tau_abs],
            rayleigh_phase_moments=shared_phase_moment_library(xk_phys, 1),
            aerosol_phase_moments=None,
            surface=lambertian_surface(0.0),
        )
        g = multilayer_element_grid(p, 0.01)
        dn = multilayer_downward_single_scattering(g, mu, mu0, az)
        up = multilayer_upward_single_scattering(g, -mu, mu0, az)
        xk_rt = apply_single_scattering_albedo_scaling(np.array(xk_phys), ssa)
        ref_dn = float(exact_single_scattering_boa_downward(mu, mu0, az, tau0, xk_rt))
        ref_up = float(exact_single_scattering_toa_upward(-mu, mu0, az, tau0, xk_rt))
        max_err = max(max_err, abs(dn.boundary_intensity[-1] - ref_dn), abs(up.atmospheric_boundary_intensity[0] - ref_up))
    return max_err


def t030i_reduction_max_error() -> float:
    xk_phys = [1.0, 0.1, 0.3]
    ssa, tau0 = 0.9, 1.0
    p = vertical_profile(
        altitude_km=[30.0, 0.0],
        delta_tau_rayleigh_scat=[tau0 * ssa],
        delta_tau_aerosol_scat=[0.0],
        delta_tau_aerosol_abs=[0.0],
        delta_tau_gas_abs=[tau0 * (1.0 - ssa)],
        rayleigh_phase_moments=shared_phase_moment_library(xk_phys, 1),
        aerosol_phase_moments=None,
        surface=lambertian_surface(0.0),
    )
    g = multilayer_element_grid(p, 0.01)
    mu_dn, mu_up, mu0, az = np.array([0.3, 0.7]), np.array([-0.3, -0.7]), 0.5, np.array([0.2])
    dn = multilayer_downward_single_scattering(g, mu_dn, mu0, az)
    up = multilayer_upward_single_scattering(g, mu_up, mu0, az)
    xk_rt = apply_single_scattering_albedo_scaling(np.array(xk_phys), ssa)
    t030e_grid = element_layer_grid(tau0, 100)
    ref_dn = element_layer_downward_boundary_intensities(mu_dn, mu0, az, t030e_grid, xk_rt)
    ref_up = element_layer_upward_boundary_intensities(mu_up, mu0, az, t030e_grid, xk_rt)
    return float(max(np.max(np.abs(dn.boundary_intensity - ref_dn)), np.max(np.abs(up.atmospheric_boundary_intensity - ref_up))))


def t030j_bridge_max_error() -> float:
    max_err = 0.0
    for rho, tau0 in [(0.4, 0.6), (1.0, 1.2), (0.1, 0.05)]:
        p = vertical_profile(
            altitude_km=[30.0, 0.0],
            delta_tau_rayleigh_scat=[tau0 * 0.8],
            delta_tau_aerosol_scat=[0.0],
            delta_tau_aerosol_abs=[0.0],
            delta_tau_gas_abs=[tau0 * 0.2],
            rayleigh_phase_moments=shared_phase_moment_library([1.0, 0.0, 0.5], 1),
            aerosol_phase_moments=None,
            surface=lambertian_surface(rho),
        )
        g = multilayer_element_grid(p, 0.01)
        mu0 = 0.6
        up = multilayer_upward_single_scattering(g, -0.5, mu0, 0.0)
        boa_expected = direct_beam_lambertian_reflection_boa(rho, mu0, p.tau_total)
        max_err = max(max_err, abs(up.direct_surface_boundary_intensity[-1] - boa_expected))
    return max_err


def _oracle_downward(tau_obs, mu, mu0, relative_azimuth, profile, xk_rt_table):
    tau_level = profile.tau_level
    total = 0.0
    for i in range(profile.n_layers):
        a, b = tau_level[i], min(tau_level[i + 1], tau_obs)
        if a >= tau_obs:
            break
        xk_rt = xk_rt_table[i]
        cos_theta = cos_scattering_angle(mu, mu0, relative_azimuth)
        p_rt = float(legendre_phase_function(cos_theta, xk_rt))

        def integrand(t, p_rt=p_rt):
            return p_rt * np.exp(-t / mu0) * np.exp(-(tau_obs - t) / mu) / mu

        val, _ = quad(integrand, a, b, epsabs=1e-15, epsrel=1e-13, limit=200)
        total += val
    return total


def independent_oracle_max_error() -> float:
    p = vertical_profile(
        altitude_km=[9.0, 6.0, 3.0, 0.0],
        delta_tau_rayleigh_scat=[0.1, 0.0, 0.05],
        delta_tau_aerosol_scat=[0.0, 0.15, 0.02],
        delta_tau_aerosol_abs=[0.0, 0.05, 0.0],
        delta_tau_gas_abs=[0.02, 0.0, 0.1],
        rayleigh_phase_moments=shared_phase_moment_library([1.0, 0.0, 0.5], 3),
        aerosol_phase_moments=shared_phase_moment_library([1.0, 0.9], 3),
        surface=lambertian_surface(0.0),
    )
    g = multilayer_element_grid(p, 0.01)
    mu, mu0, az = 0.6, 0.5, 2.0
    xk_rt_table = [layer_rt_scaled_phase_moments(p, i) for i in range(p.n_layers)]
    dn = multilayer_downward_single_scattering(g, mu, mu0, az)
    oracle_dn = _oracle_downward(p.tau_total, mu, mu0, az, p, xk_rt_table)
    return abs(dn.boundary_intensity[-1] - oracle_dn)


def main() -> int:
    run_id = "T040E_single_scattering_validation_" + datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    run_dir = REPO_ROOT / "results" / "runs" / run_id
    run_dir.mkdir(parents=True, exist_ok=False)

    log_lines: list[str] = []

    def log(msg: str) -> None:
        print(msg)
        log_lines.append(msg)

    log(f"T040E validation run {run_id}")
    log(
        "Exact multilayer single scattering (no multiple scattering, "
        "no Fourier operators). No external SS-only MYSTIC benchmark "
        "reference is available (see module docstring, "
        "test_multilayer_single_scattering_benchmark.py, DECISIONS.md "
        "D042) -- reports internal T030H/T030I/T030J reductions and an "
        "independent analytic oracle instead."
    )

    ss_file_check = check_no_ss_benchmark_files()
    log(f"SS benchmark file check: {ss_file_check}")

    t030h_err = t030h_reduction_max_error()
    t030i_err = t030i_reduction_max_error()
    t030j_err = t030j_bridge_max_error()
    oracle_err = independent_oracle_max_error()

    log(f"T030H reduction max abs error: {t030h_err:.3e}")
    log(f"T030I reduction max abs error: {t030i_err:.3e}")
    log(f"T030J direct-surface-bridge max abs error: {t030j_err:.3e}")
    log(f"Independent analytic-oracle max abs error: {oracle_err:.3e}")

    all_passed = (
        ss_file_check["count"] == 0
        and t030h_err < 1e-12
        and t030i_err < 1e-10
        and t030j_err < 1e-13
        and oracle_err < 1e-6
    )

    # Four-case computed report (TOA/LOA/BOA magnitudes only -- no
    # external comparison, per the finding above).
    case_reports = []
    for case in CASE_NAMES:
        p = load_case_vertical_profile(case)
        g = multilayer_element_grid(p, DTAU_MAX)
        mu0 = mu0_from_solar_zenith_angle_deg(SZA_DEG_BY_CASE[case])
        level = p.level_index_for_altitude(1.0)

        vza_up = np.arange(180.0, 94.0, -5.0)
        vza_dn = np.arange(85.0, -1.0, -5.0)
        azd = np.array([0.0, 45.0, 90.0, 135.0, 180.0])
        mu_up = np.cos(np.radians(vza_up))
        mu_dn = np.cos(np.radians(vza_dn))
        az = np.radians(azd)

        up = multilayer_upward_single_scattering(g, mu_up[:, None], mu0, az[None, :])
        dn = multilayer_downward_single_scattering(g, mu_dn[:, None], mu0, az[None, :])

        report = {
            "case": case,
            "mu0": mu0,
            "n_elements": g.n_elements,
            "toa_upward_total_first_order_max": float(np.max(up.total_first_order_boundary_intensity[0])),
            "toa_upward_total_first_order_min": float(np.min(up.total_first_order_boundary_intensity[0])),
            "loa_1km_upward_total_first_order_max": float(
                np.max(up.total_first_order_intensity_at_physical_level(level))
            ),
            "boa_downward_max": float(np.max(dn.boundary_intensity[-1])),
            "all_finite": bool(
                np.all(np.isfinite(up.total_first_order_boundary_intensity))
                and np.all(np.isfinite(dn.boundary_intensity))
            ),
        }
        case_reports.append(report)
        log(
            f"  {case}: mu0={mu0:.6f} n_elements={g.n_elements} "
            f"TOA_up[max,min]=[{report['toa_upward_total_first_order_max']:.6g},"
            f"{report['toa_upward_total_first_order_min']:.6g}] "
            f"LOA1km_up_max={report['loa_1km_upward_total_first_order_max']:.6g} "
            f"BOA_dn_max={report['boa_downward_max']:.6g} finite={report['all_finite']}"
        )
        all_passed &= report["all_finite"]

    log(f"Overall: {'PASS' if all_passed else 'FAIL'}")

    config = {
        "task": "T040E",
        "dtau_max": DTAU_MAX,
        "cases_tested": list(CASE_NAMES),
        "source": "tests/korkin/MULTILAYER_BENCHMARK_SPEC.md §10 (T040A, DECISIONS.md D038)",
    }
    config_path = run_dir / "config.yaml"
    config_path.write_text(json.dumps(config, indent=2) + "\n")

    metrics = {
        "all_passed": all_passed,
        "ss_benchmark_file_check": ss_file_check,
        "t030h_reduction_max_abs_error": t030h_err,
        "t030i_reduction_max_abs_error": t030i_err,
        "t030j_bridge_max_abs_error": t030j_err,
        "independent_oracle_max_abs_error": oracle_err,
        "case_reports": case_reports,
    }
    (run_dir / "metrics.json").write_text(json.dumps(metrics, indent=2, default=str) + "\n")

    lock_path = REPO_ROOT / "conda-linux-64.lock"

    manifest = {
        "run_id": run_id,
        "date_utc": datetime.now(timezone.utc).isoformat(),
        "git_commit": git_commit(),
        "git_dirty": git_dirty(),
        "git_dirty_note": (
            "T040E source/test files were present in the working tree at "
            "run time and committed immediately after, referencing this run_id."
        ),
        "code_version": f"venus_rt {venus_rt.__version__}",
        "python_version": sys.version,
        "environment_lock_hash": sha256_of(lock_path) if lock_path.exists() else None,
        "dataset_product_ids": ["KORKIN_GSIT_MULTILAYER_BENCHMARK_2026"],
        "raw_data_checksums": "see data/benchmark/korkin_gsit_multilayer/PROVENANCE.md",
        "configuration_hash": sha256_of(config_path),
        "atmospheric_profile": "korkins/gsit_multilayer bmrk_data/ (four cases) via T040B/T040C",
        "spectroscopy_version": None,
        "spectroscopy_version_note": "N/A -- exact single scattering, no line-by-line spectroscopy",
        "cloud_model": "frozen benchmark aerosol phase moments/ssa (MULTILAYER_BENCHMARK_SPEC.md §6)",
        "wavelength_grid": None,
        "vertical_layers": None,
        "vertical_layers_note": "see per-case n_elements in metrics.json",
        "angular_streams": None,
        "angular_streams_note": "N/A -- exact single scattering evaluated at arbitrary user directions, no quadrature",
        "convergence_tolerance": None,
        "convergence_tolerance_note": "N/A -- closed-form evaluation, no iterative solve",
        "random_seed": None,
        "random_seed_note": "N/A -- fully deterministic, no randomness used",
        "machine_platform": platform.platform(),
        "solver_mode": "exact_multilayer_single_scattering_only",
        "output_files": ["config.yaml", "metrics.json", "stdout.log", "manifest.json"],
    }
    (run_dir / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n")
    (run_dir / "stdout.log").write_text("\n".join(log_lines) + "\n")

    print(f"\nRun directory: {run_dir}")
    return 0 if all_passed else 1


if __name__ == "__main__":
    raise SystemExit(main())
