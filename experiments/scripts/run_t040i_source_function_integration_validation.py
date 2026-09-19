#!/usr/bin/env python
"""T040I validation run: multilayer source-function integration to
arbitrary user viewing directions and internal physical levels, for all
four frozen T040 multilayer benchmark cases (TASK_QUEUE.md T040I
instruction 28, `tests/korkin/MULTILAYER_BENCHMARK_SPEC.md` §11/§15).

**Direct 2+ integration state validation only -- no azimuthal
reconstruction, no combination with exact single scattering, no
comparison against MYSTIC.** Uses each case's own frozen
`dtau_max=0.01` (T040C), frozen `nit=10` (T040H), and the TRUE frozen
Fourier-order retention (Cases 1-2: `m=0..2`; Cases 3-4: `m=0..15`).

Usage::

    $HOME/miniforge3/envs/venus-rt/bin/python \\
        experiments/scripts/run_t040i_source_function_integration_validation.py

Writes ``results/runs/<run_id>/{manifest.json, config.yaml, metrics.json,
stdout.log}`` per CLAUDE.md §23.

**Runtime note**: Cases 3/4 (`ng1=32`, `nm=16`) each take roughly 100
CPU-seconds to build their operator library -- source-function
integration itself is cheap by comparison (a handful of representative
user directions is used, not the full 18-value benchmark VZA grid, to
keep total runtime reasonable for a routine validation script).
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
from venus_rt.rt.korkin_single_layer.gauss_seidel_iteration import (  # noqa: E402
    gauss_seidel_fourier_order,
)
from venus_rt.rt.korkin_single_layer.optical_depth_grid import element_layer_grid  # noqa: E402
from venus_rt.rt.korkin_single_layer.phase_moment_scaling import (  # noqa: E402
    apply_single_scattering_albedo_scaling,
)
from venus_rt.rt.korkin_single_layer.quadrature import double_gauss_hemisphere_quadrature  # noqa: E402
from venus_rt.rt.korkin_single_layer.scattering_geometry import (  # noqa: E402
    mu0_from_solar_zenith_angle_deg,
)
from venus_rt.rt.korkin_single_layer.source_function_integration import (  # noqa: E402
    arbitrary_direction_source_function_integration as t030_arbitrary_direction,
)
from venus_rt.rt.multilayer.element_grid import multilayer_element_grid  # noqa: E402
from venus_rt.rt.multilayer.fourier_scattering import multilayer_fourier_operator_library  # noqa: E402
from venus_rt.rt.multilayer.gauss_seidel_iteration import (  # noqa: E402
    multilayer_gauss_seidel_fourier_order,
)
from venus_rt.rt.multilayer.korkin_multilayer_benchmark_adapter import (  # noqa: E402
    CASE_NAMES,
    load_case_vertical_profile,
    rayleigh_phase_moments,
)
from venus_rt.rt.multilayer.source_function_integration import (  # noqa: E402
    multilayer_arbitrary_direction_source_function_integration,
)
from venus_rt.rt.multilayer.vertical_profile import (  # noqa: E402
    lambertian_surface,
    shared_phase_moment_library,
    vertical_profile,
)

DTAU_MAX = 0.01
NIT_FROZEN = 10
CASE_CONFIG = {
    "iprt_b1": {"ng1": 8, "nm": 3, "sza": 60.0},
    "iprt_b2": {"ng1": 8, "nm": 3, "sza": 60.0},
    "iprt_b3": {"ng1": 32, "nm": 16, "sza": 30.0},
    "iprt_b3_lambert": {"ng1": 32, "nm": 16, "sza": 30.0},
}
# Representative subset of the benchmark's own VZA grid (this task's
# instruction 29's own runtime-economy allowance) -- includes near-nadir,
# oblique, and near-limb directions, both hemispheres.
USER_MU = (0.9, 0.5, 0.1, -0.1, -0.5, -0.9)
LOA_LEVEL = 29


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


def homogeneous_reduction_max_error() -> float:
    """T030M bridge: one physical layer, split into nlr elements,
    compared against T030's own already-validated single-layer
    source-function integration (this task's instruction 19)."""
    ng1 = 4
    nlr = 6
    tau0 = 0.6
    omega0 = 0.8
    rho = 0.3
    mu0 = mu0_from_solar_zenith_angle_deg(45.0)
    nit = 5
    xk = rayleigh_phase_moments()

    max_err = 0.0
    for m in range(3):
        q30 = double_gauss_hemisphere_quadrature(ng1)
        grid30 = element_layer_grid(tau0, nlr)
        xk_rt = apply_single_scattering_albedo_scaling(xk, omega0)
        t030_gs = gauss_seidel_fourier_order(q30, grid30, m, mu0, xk_rt, rho, nit)

        profile = vertical_profile(
            altitude_km=[30.0, 0.0],
            delta_tau_rayleigh_scat=[tau0 * omega0],
            delta_tau_aerosol_scat=[0.0],
            delta_tau_aerosol_abs=[0.0],
            delta_tau_gas_abs=[tau0 * (1.0 - omega0)],
            rayleigh_phase_moments=shared_phase_moment_library(xk, 1),
            aerosol_phase_moments=None,
            surface=lambertian_surface(rho),
        )
        grid40 = multilayer_element_grid(profile, tau0 / nlr)
        q40 = double_gauss_hemisphere_quadrature(ng1)
        lib = multilayer_fourier_operator_library(grid40, q40, nm=m + 1)
        t040_gs = multilayer_gauss_seidel_fourier_order(lib, m, mu0, nit)

        for mu_user in (0.9, 0.5, 0.1):
            t030_down = t030_arbitrary_direction(q30, grid30, m, mu_user, mu0, xk_rt, rho, t030_gs)
            t040_down = multilayer_arbitrary_direction_source_function_integration(lib, m, mu_user, mu0, t040_gs)
            max_err = max(max_err, float(np.max(np.abs(t040_down.boundary_intensity - t030_down.I_2plus))))

            t030_up = t030_arbitrary_direction(q30, grid30, m, -mu_user, mu0, xk_rt, rho, t030_gs)
            t040_up = multilayer_arbitrary_direction_source_function_integration(lib, m, -mu_user, mu0, t040_gs)
            max_err = max(max_err, float(np.max(np.abs(t040_up.boundary_intensity - t030_up.I_2plus))))

    return max_err


def main() -> int:
    run_id = "T040I_source_function_integration_validation_" + datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    run_dir = REPO_ROOT / "results" / "runs" / run_id
    run_dir.mkdir(parents=True, exist_ok=False)

    log_lines: list[str] = []

    def log(msg: str) -> None:
        print(msg)
        log_lines.append(msg)

    log(f"T040I validation run {run_id}")
    log(
        "Multilayer source-function integration to arbitrary user directions "
        "and internal levels, all four frozen korkins/gsit_multilayer cases "
        "(dtau_max=0.01, nit=10, TRUE frozen Fourier-order retention). No "
        "azimuthal reconstruction, no MYSTIC comparison (TASK_QUEUE.md T040I)."
    )

    bridge_err = homogeneous_reduction_max_error()
    log(f"T030M homogeneous-reduction max abs error (m=0,1,2; up+down, 3 mu values): {bridge_err:.3e}")
    all_passed = bridge_err < 1e-9

    case_reports = []
    for case in CASE_NAMES:
        cfg = CASE_CONFIG[case]
        p = load_case_vertical_profile(case)
        g = multilayer_element_grid(p, DTAU_MAX)
        q = double_gauss_hemisphere_quadrature(cfg["ng1"])
        lib = multilayer_fourier_operator_library(g, q, nm=cfg["nm"])
        mu0 = mu0_from_solar_zenith_angle_deg(cfg["sza"])
        loa_idx = g.element_boundary_index_for_physical_level(LOA_LEVEL)

        case_finite = True
        case_deterministic = True
        for m in range(cfg["nm"]):
            gs = multilayer_gauss_seidel_fourier_order(lib, m, mu0, NIT_FROZEN)
            for mu_user in USER_MU:
                r1 = multilayer_arbitrary_direction_source_function_integration(lib, m, mu_user, mu0, gs)
                r2 = multilayer_arbitrary_direction_source_function_integration(lib, m, mu_user, mu0, gs)
                if not np.all(np.isfinite(r1.boundary_intensity)):
                    case_finite = False
                if not np.array_equal(r1.boundary_intensity, r2.boundary_intensity):
                    case_deterministic = False
                if r1.boundary_intensity.shape != (g.n_elements + 1,):
                    case_finite = False
                if not np.isfinite(r1.intensity_at_physical_level(LOA_LEVEL)):
                    case_finite = False

        report = {
            "case": case,
            "ng1": cfg["ng1"],
            "nm": cfg["nm"],
            "nit": NIT_FROZEN,
            "n_elements": g.n_elements,
            "loa_element_boundary_index": int(loa_idx),
            "finite": case_finite,
            "deterministic": case_deterministic,
        }
        case_reports.append(report)
        log(
            f"  {case}: ng1={cfg['ng1']} nm={cfg['nm']} n_elements={g.n_elements} "
            f"loa_idx={loa_idx} finite={case_finite} deterministic={case_deterministic}"
        )
        all_passed &= case_finite and case_deterministic

    log(f"Overall: {'PASS' if all_passed else 'FAIL'}")

    config = {
        "task": "T040I",
        "dtau_max": DTAU_MAX,
        "nit": NIT_FROZEN,
        "user_mu": USER_MU,
        "loa_level": LOA_LEVEL,
        "case_config": CASE_CONFIG,
        "source": "tests/korkin/MULTILAYER_BENCHMARK_SPEC.md §11/§15/§28 (T040A/D038, T040F/D043, T040H/D045)",
    }
    config_path = run_dir / "config.yaml"
    config_path.write_text(json.dumps(config, indent=2) + "\n")

    metrics = {
        "all_passed": all_passed,
        "t030m_homogeneous_reduction_max_abs_error": bridge_err,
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
            "T040I source/test files were present in the working tree at "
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
        "spectroscopy_version_note": "N/A -- Gauss-node source-function integration state only",
        "cloud_model": "frozen benchmark aerosol phase moments/ssa (MULTILAYER_BENCHMARK_SPEC.md §6)",
        "wavelength_grid": None,
        "vertical_layers": None,
        "vertical_layers_note": "see per-case n_elements in metrics.json",
        "angular_streams": None,
        "angular_streams_note": "see per-case ng1 in case_config",
        "convergence_tolerance": None,
        "convergence_tolerance_note": "N/A -- no iteration performed here (uses T040H's frozen nit=10 field)",
        "random_seed": None,
        "random_seed_note": "N/A -- fully deterministic, no randomness used",
        "machine_platform": platform.platform(),
        "solver_mode": "multilayer_source_function_integration_2plus_only",
        "output_files": ["config.yaml", "metrics.json", "stdout.log", "manifest.json"],
    }
    (run_dir / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n")
    (run_dir / "stdout.log").write_text("\n".join(log_lines) + "\n")

    print(f"\nRun directory: {run_dir}")
    return 0 if all_passed else 1


if __name__ == "__main__":
    raise SystemExit(main())
