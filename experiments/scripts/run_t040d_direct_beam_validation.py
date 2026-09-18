#!/usr/bin/env python
"""T040D validation run: multilayer direct-beam Beer-Lambert
transmission for all four frozen T040 multilayer benchmark cases
(TASK_QUEUE.md T040D instruction 17,
`tests/korkin/MULTILAYER_BENCHMARK_SPEC.md` §10).

**Beer-Lambert transmission only -- no scattering, no benchmark
radiances.** Uses the frozen `dtau_max=0.01` (T040C) and each case's
own frozen SZA. Computes (never hard-codes in advance) mu0, tau at
LOA=1km, tau_total, and T_TOA/T_LOA/T_BOA for each case, checks the
LOA=1km hard invariant, the T030 single-layer reduction, and the
direct-surface-beam bridge against T030J's own validated formula.

Usage::

    $HOME/miniforge3/envs/venus-rt/bin/python \\
        experiments/scripts/run_t040d_direct_beam_validation.py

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

REPO_ROOT = Path(__file__).resolve().parents[2]

import venus_rt  # noqa: E402
from venus_rt.rt.korkin_single_layer.direct_beam_surface_reflection import (  # noqa: E402
    direct_beam_lambertian_reflection_boa,
)
from venus_rt.rt.korkin_single_layer.optical_depth_grid import element_layer_grid  # noqa: E402
from venus_rt.rt.korkin_single_layer.scattering_geometry import (  # noqa: E402
    mu0_from_solar_zenith_angle_deg,
)
from venus_rt.rt.multilayer.direct_beam import multilayer_direct_beam  # noqa: E402
from venus_rt.rt.multilayer.element_grid import multilayer_element_grid  # noqa: E402
from venus_rt.rt.multilayer.korkin_multilayer_benchmark_adapter import (  # noqa: E402
    CASE_NAMES,
    load_case_vertical_profile,
)
from venus_rt.rt.multilayer.vertical_profile import (  # noqa: E402
    lambertian_surface,
    shared_phase_moment_library,
    vertical_profile,
)

DTAU_MAX = 0.01
IX_HKM_1KM = 29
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


def main() -> int:
    run_id = "T040D_direct_beam_validation_" + datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    run_dir = REPO_ROOT / "results" / "runs" / run_id
    run_dir.mkdir(parents=True, exist_ok=False)

    log_lines: list[str] = []

    def log(msg: str) -> None:
        print(msg)
        log_lines.append(msg)

    log(f"T040D validation run {run_id}")
    log(
        "Beer-Lambert direct-beam transmission for all four frozen "
        "korkins/gsit_multilayer cases (dtau_max=0.01, per-case frozen "
        "SZA). No scattering/benchmark radiance computed -- attenuation "
        "only (TASK_QUEUE.md T040D)."
    )

    all_passed = True
    case_reports = []

    for case in CASE_NAMES:
        p = load_case_vertical_profile(case)
        g = multilayer_element_grid(p, DTAU_MAX)
        mu0 = mu0_from_solar_zenith_angle_deg(SZA_DEG_BY_CASE[case])
        db = multilayer_direct_beam(g, mu0)

        level = p.level_index_for_altitude(1.0)
        t_loa = db.transmission_at_physical_level(level)

        checks = {
            "loa_1km_physical_level_is_29": level == IX_HKM_1KM,
            "t_toa_is_exactly_one": db.boundary_transmission[0] == 1.0,
            "t_loa_matches_exact_mapping": bool(
                abs(t_loa - np.exp(-p.tau_level[level] / mu0)) < 1e-14
            ),
            "t_boa_matches_tau_total": bool(
                abs(db.boundary_transmission[-1] - np.exp(-p.tau_total / mu0)) < 1e-14
            ),
            "transmission_non_increasing": bool(np.all(np.diff(db.boundary_transmission) <= 0.0)),
        }
        passed = all(checks.values())
        all_passed &= passed

        report = {
            "case": case,
            "sza_deg": SZA_DEG_BY_CASE[case],
            "mu0": mu0,
            "tau_loa": float(p.tau_level[level]),
            "tau_total": p.tau_total,
            "t_toa": float(db.boundary_transmission[0]),
            "t_loa": float(t_loa),
            "t_boa": float(db.boundary_transmission[-1]),
            "checks": checks,
            "passed": passed,
        }
        case_reports.append(report)

        log(
            f"  {case}: SZA={report['sza_deg']} mu0={mu0:.15g} "
            f"tau_LOA={report['tau_loa']:.12g} tau_total={report['tau_total']:.12g} "
            f"T_TOA={report['t_toa']:.12g} T_LOA={report['t_loa']:.12g} "
            f"T_BOA={report['t_boa']:.12g} {'PASS' if passed else 'FAIL'}"
        )

    # Cases 3/4 identity.
    p3 = load_case_vertical_profile("iprt_b3")
    p4 = load_case_vertical_profile("iprt_b3_lambert")
    g3 = multilayer_element_grid(p3, DTAU_MAX)
    g4 = multilayer_element_grid(p4, DTAU_MAX)
    mu0_34 = mu0_from_solar_zenith_angle_deg(30.0)
    db3 = multilayer_direct_beam(g3, mu0_34)
    db4 = multilayer_direct_beam(g4, mu0_34)
    cases34_identical = bool(np.array_equal(db3.boundary_transmission, db4.boundary_transmission))
    all_passed &= cases34_identical
    log(f"Cases 3/4 bitwise-identical direct-beam transmission: {cases34_identical}")

    # T030 single-layer reduction.
    p_single = vertical_profile(
        altitude_km=[30.0, 0.0],
        delta_tau_rayleigh_scat=[1.0],
        delta_tau_aerosol_scat=[0.0],
        delta_tau_aerosol_abs=[0.0],
        delta_tau_gas_abs=[0.0],
        rayleigh_phase_moments=shared_phase_moment_library([1.0, 0.0, 0.5], 1),
        aerosol_phase_moments=None,
        surface=lambertian_surface(0.0),
    )
    g_single = multilayer_element_grid(p_single, DTAU_MAX)
    g_t030e = element_layer_grid(1.0, 100)
    mu0_test = 0.6
    db_single = multilayer_direct_beam(g_single, mu0_test)
    expected = np.exp(-g_t030e.tau_boundaries / mu0_test)
    reduction_ok = bool(np.array_equal(db_single.boundary_transmission, expected))
    all_passed &= reduction_ok
    log(f"T030E single-layer reduction (tau0=1, dtau_max=0.01, mu0={mu0_test}): {reduction_ok}")

    # Direct surface-beam bridge (rho=1 extraction of the bare exp(-tau0/mu0) factor).
    bridge_max_err = 0.0
    for case in CASE_NAMES:
        p = load_case_vertical_profile(case)
        g = multilayer_element_grid(p, DTAU_MAX)
        mu0 = mu0_from_solar_zenith_angle_deg(SZA_DEG_BY_CASE[case])
        db = multilayer_direct_beam(g, mu0)
        boa_reflected = direct_beam_lambertian_reflection_boa(1.0, mu0, p.tau_total)
        bare_attenuation = boa_reflected / (2.0 * mu0)
        bridge_max_err = max(bridge_max_err, abs(bare_attenuation - db.boundary_transmission[-1]))
    bridge_ok = bridge_max_err < 1e-13
    all_passed &= bridge_ok
    log(f"Direct surface-beam bridge vs T030J (max abs error {bridge_max_err:.3e}): {bridge_ok}")

    log(f"Overall: {'PASS' if all_passed else 'FAIL'}")

    config = {
        "task": "T040D",
        "cases_tested": list(CASE_NAMES),
        "dtau_max": DTAU_MAX,
        "sza_deg_by_case": SZA_DEG_BY_CASE,
        "source": "tests/korkin/MULTILAYER_BENCHMARK_SPEC.md §3/§6/§10 (T040A, DECISIONS.md D038)",
    }
    config_path = run_dir / "config.yaml"
    config_path.write_text(json.dumps(config, indent=2) + "\n")

    metrics = {
        "all_passed": all_passed,
        "case_reports": case_reports,
        "cases_3_4_identical": cases34_identical,
        "t030e_single_layer_reduction_ok": reduction_ok,
        "direct_surface_beam_bridge_max_abs_error": bridge_max_err,
        "direct_surface_beam_bridge_ok": bridge_ok,
    }
    (run_dir / "metrics.json").write_text(json.dumps(metrics, indent=2, default=str) + "\n")

    lock_path = REPO_ROOT / "conda-linux-64.lock"

    manifest = {
        "run_id": run_id,
        "date_utc": datetime.now(timezone.utc).isoformat(),
        "git_commit": git_commit(),
        "git_dirty": git_dirty(),
        "git_dirty_note": (
            "T040D source/test files were present in the working tree at "
            "run time and committed immediately after, referencing this run_id."
        ),
        "code_version": f"venus_rt {venus_rt.__version__}",
        "python_version": sys.version,
        "environment_lock_hash": sha256_of(lock_path) if lock_path.exists() else None,
        "dataset_product_ids": ["KORKIN_GSIT_MULTILAYER_BENCHMARK_2026"],
        "raw_data_checksums": "see data/benchmark/korkin_gsit_multilayer/PROVENANCE.md",
        "configuration_hash": sha256_of(config_path),
        "atmospheric_profile": "korkins/gsit_multilayer bmrk_data/ (four cases) via T040B VerticalProfile + T040C element grid",
        "spectroscopy_version": None,
        "spectroscopy_version_note": "N/A -- direct-beam attenuation only",
        "cloud_model": None,
        "cloud_model_note": "N/A -- no scattering solution computed",
        "wavelength_grid": None,
        "vertical_layers": None,
        "vertical_layers_note": "see per-case element counts recorded by T040C",
        "angular_streams": None,
        "angular_streams_note": "N/A -- direct beam is an analytic external source, not a discrete angular stream",
        "convergence_tolerance": None,
        "convergence_tolerance_note": "N/A -- closed-form attenuation, no iterative solve",
        "random_seed": None,
        "random_seed_note": "N/A -- fully deterministic, no randomness used",
        "machine_platform": platform.platform(),
        "solver_mode": "direct_beam_transmission_only",
        "output_files": ["config.yaml", "metrics.json", "stdout.log", "manifest.json"],
    }
    (run_dir / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n")
    (run_dir / "stdout.log").write_text("\n".join(log_lines) + "\n")

    print(f"\nRun directory: {run_dir}")
    return 0 if all_passed else 1


if __name__ == "__main__":
    raise SystemExit(main())
