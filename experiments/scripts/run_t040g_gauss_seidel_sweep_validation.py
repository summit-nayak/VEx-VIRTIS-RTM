#!/usr/bin/env python
"""T040G validation run: one complete multilayer Gauss-Seidel sweep,
for all four frozen T040 multilayer benchmark cases (TASK_QUEUE.md
T040G instruction 29-30, `tests/korkin/MULTILAYER_BENCHMARK_SPEC.md`
§11/§12).

**One sweep only -- no iteration driver, no comparison against MYSTIC.**
Uses each case's own frozen `dtau_max=0.01` (T040C) and a REDUCED `nm`
(`2`, same established T040F precedent -- see
`experiments/scripts/run_t040f_fourier_operator_validation.py`) for
Cases 3/4 (`ng1=32`) for runtime economy, since finiteness/
determinism/shape properties do not depend on `nm`'s specific value.
Cases 1/2 (`ng1=8`) are additionally exercised at their true frozen
`nm=3`.

Usage::

    $HOME/miniforge3/envs/venus-rt/bin/python \\
        experiments/scripts/run_t040g_gauss_seidel_sweep_validation.py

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
from venus_rt.rt.korkin_single_layer.diffuse_scattering_operator import (  # noqa: E402
    build_diffuse_scattering_operator_rt,
)
from venus_rt.rt.korkin_single_layer.fourier_single_scattering import (  # noqa: E402
    atmosphere_single_scattering_fourier_seed,
)
from venus_rt.rt.korkin_single_layer.gauss_seidel_sweep import one_gauss_seidel_sweep  # noqa: E402
from venus_rt.rt.korkin_single_layer.optical_depth_grid import element_layer_grid  # noqa: E402
from venus_rt.rt.korkin_single_layer.phase_moment_scaling import (  # noqa: E402
    apply_single_scattering_albedo_scaling,
)
from venus_rt.rt.korkin_single_layer.quadrature import double_gauss_hemisphere_quadrature  # noqa: E402
from venus_rt.rt.korkin_single_layer.scattering_geometry import (  # noqa: E402
    mu0_from_solar_zenith_angle_deg,
)
from venus_rt.rt.multilayer.element_grid import multilayer_element_grid  # noqa: E402
from venus_rt.rt.multilayer.fourier_scattering import multilayer_fourier_operator_library  # noqa: E402
from venus_rt.rt.multilayer.gauss_seidel_sweep import one_multilayer_gauss_seidel_sweep  # noqa: E402
from venus_rt.rt.multilayer.korkin_multilayer_benchmark_adapter import (  # noqa: E402
    CASE_NAMES,
    load_case_vertical_profile,
    rayleigh_phase_moments,
)
from venus_rt.rt.multilayer.vertical_profile import (  # noqa: E402
    lambertian_surface,
    shared_phase_moment_library,
    vertical_profile,
)

DTAU_MAX = 0.01
CASE_CONFIG = {
    "iprt_b1": {"ng1": 8, "nm": 3, "sza": 60.0},
    "iprt_b2": {"ng1": 8, "nm": 3, "sza": 60.0},
    "iprt_b3": {"ng1": 32, "nm": 16, "sza": 30.0},
    "iprt_b3_lambert": {"ng1": 32, "nm": 16, "sza": 30.0},
}
_REDUCED_NM_LARGE_CASES = 2  # applied only to ng1=32 cases, runtime economy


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
    """T030L3 bridge: one physical layer, split into nlr elements,
    compared against T030's own already-validated single-layer sweep
    (this task's instruction 19)."""
    ng1 = 4
    nlr = 6
    tau0 = 0.6
    omega0 = 0.8
    rho = 0.3
    mu0 = mu0_from_solar_zenith_angle_deg(45.0)
    xk = rayleigh_phase_moments()

    max_err = 0.0
    for m in range(3):
        q30 = double_gauss_hemisphere_quadrature(ng1)
        grid30 = element_layer_grid(tau0, nlr)
        xk_rt = apply_single_scattering_albedo_scaling(xk, omega0)
        W30 = build_diffuse_scattering_operator_rt(q30, m, xk_rt)
        seed = atmosphere_single_scattering_fourier_seed(q30, m, mu0, grid30, xk_rt)
        t030_result = one_gauss_seidel_sweep(q30, grid30, m, mu0, xk_rt, W30, rho, seed.I_down, seed.I_up)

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
        t040_result = one_multilayer_gauss_seidel_sweep(lib, m, mu0, seed.I_down, seed.I_up)

        err = max(
            float(np.max(np.abs(t040_result.I_down - t030_result.I_down))),
            float(np.max(np.abs(t040_result.I_up - t030_result.I_up))),
        )
        max_err = max(max_err, err)
    return max_err


def main() -> int:
    run_id = "T040G_gauss_seidel_sweep_validation_" + datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    run_dir = REPO_ROOT / "results" / "runs" / run_id
    run_dir.mkdir(parents=True, exist_ok=False)

    log_lines: list[str] = []

    def log(msg: str) -> None:
        print(msg)
        log_lines.append(msg)

    log(f"T040G validation run {run_id}")
    log(
        "One complete multilayer Gauss-Seidel sweep (downward -> BOA -> "
        "upward), all four frozen korkins/gsit_multilayer cases "
        "(dtau_max=0.01). No iteration driver, no MYSTIC comparison "
        "(TASK_QUEUE.md T040G)."
    )

    bridge_err = homogeneous_reduction_max_error()
    log(f"T030L3 homogeneous-reduction max abs error (m=0,1,2): {bridge_err:.3e}")
    all_passed = bridge_err < 1e-10

    case_reports = []
    for case in CASE_NAMES:
        cfg = CASE_CONFIG[case]
        nm_used = cfg["nm"] if cfg["ng1"] <= 8 else _REDUCED_NM_LARGE_CASES
        p = load_case_vertical_profile(case)
        g = multilayer_element_grid(p, DTAU_MAX)
        q = double_gauss_hemisphere_quadrature(cfg["ng1"])
        lib = multilayer_fourier_operator_library(g, q, nm=nm_used)
        mu0 = mu0_from_solar_zenith_angle_deg(cfg["sza"])

        n_elements = g.n_elements
        seed_shape = (n_elements + 1, cfg["ng1"])
        state = np.zeros(seed_shape)

        case_finite = True
        case_deterministic = True
        for m in range(nm_used):
            r1 = one_multilayer_gauss_seidel_sweep(lib, m, mu0, state, state)
            r2 = one_multilayer_gauss_seidel_sweep(lib, m, mu0, state, state)
            if not (np.all(np.isfinite(r1.I_down)) and np.all(np.isfinite(r1.I_up))):
                case_finite = False
            if not (np.array_equal(r1.I_down, r2.I_down) and np.array_equal(r1.I_up, r2.I_up)):
                case_deterministic = False
            if r1.I_down.shape != seed_shape or r1.I_up.shape != seed_shape:
                case_finite = False

        report = {
            "case": case,
            "ng1": cfg["ng1"],
            "nm_frozen": cfg["nm"],
            "nm_used_this_run": nm_used,
            "n_elements": n_elements,
            "finite": case_finite,
            "deterministic": case_deterministic,
        }
        case_reports.append(report)
        log(
            f"  {case}: ng1={cfg['ng1']} nm_used={nm_used} n_elements={n_elements} "
            f"finite={case_finite} deterministic={case_deterministic}"
        )
        all_passed &= case_finite and case_deterministic

    # Case3/4 relation (this task's instruction 24)
    lib3 = multilayer_fourier_operator_library(
        multilayer_element_grid(load_case_vertical_profile("iprt_b3"), DTAU_MAX),
        double_gauss_hemisphere_quadrature(32),
        nm=_REDUCED_NM_LARGE_CASES,
    )
    lib4 = multilayer_fourier_operator_library(
        multilayer_element_grid(load_case_vertical_profile("iprt_b3_lambert"), DTAU_MAX),
        double_gauss_hemisphere_quadrature(32),
        nm=_REDUCED_NM_LARGE_CASES,
    )
    mu0_34 = mu0_from_solar_zenith_angle_deg(30.0)
    shape34 = (lib3.grid.n_elements + 1, 32)
    state34 = np.zeros(shape34)
    r3_m0 = one_multilayer_gauss_seidel_sweep(lib3, 0, mu0_34, state34, state34)
    r4_m0 = one_multilayer_gauss_seidel_sweep(lib4, 0, mu0_34, state34, state34)
    r3_m1 = one_multilayer_gauss_seidel_sweep(lib3, 1, mu0_34, state34, state34)
    r4_m1 = one_multilayer_gauss_seidel_sweep(lib4, 1, mu0_34, state34, state34)
    case34_downward_identical = np.array_equal(r3_m0.I_down, r4_m0.I_down) and np.array_equal(
        r3_m1.I_down, r4_m1.I_down
    )
    case34_m0_upward_diverges = not np.array_equal(r3_m0.I_up, r4_m0.I_up)
    case34_m1_upward_identical = np.array_equal(r3_m1.I_up, r4_m1.I_up)
    case34_relation_ok = case34_downward_identical and case34_m0_upward_diverges and case34_m1_upward_identical
    log(
        f"Case3/4 relation: downward_identical={case34_downward_identical} "
        f"m=0_upward_diverges={case34_m0_upward_diverges} "
        f"m>0_upward_identical={case34_m1_upward_identical}"
    )
    all_passed &= case34_relation_ok

    log(f"Overall: {'PASS' if all_passed else 'FAIL'}")

    config = {
        "task": "T040G",
        "dtau_max": DTAU_MAX,
        "case_config": CASE_CONFIG,
        "reduced_nm_large_cases": _REDUCED_NM_LARGE_CASES,
        "source": "tests/korkin/MULTILAYER_BENCHMARK_SPEC.md §11/§12 (T040A/D038, T040F/D043)",
    }
    config_path = run_dir / "config.yaml"
    config_path.write_text(json.dumps(config, indent=2) + "\n")

    metrics = {
        "all_passed": all_passed,
        "t030l3_homogeneous_reduction_max_abs_error": bridge_err,
        "case_reports": case_reports,
        "case3_4_relation": {
            "downward_identical": case34_downward_identical,
            "m0_upward_diverges": case34_m0_upward_diverges,
            "m_gt0_upward_identical": case34_m1_upward_identical,
        },
    }
    (run_dir / "metrics.json").write_text(json.dumps(metrics, indent=2, default=str) + "\n")

    lock_path = REPO_ROOT / "conda-linux-64.lock"

    manifest = {
        "run_id": run_id,
        "date_utc": datetime.now(timezone.utc).isoformat(),
        "git_commit": git_commit(),
        "git_dirty": git_dirty(),
        "git_dirty_note": (
            "T040G source/test files were present in the working tree at "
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
        "spectroscopy_version_note": "N/A -- one Gauss-Seidel sweep only",
        "cloud_model": "frozen benchmark aerosol phase moments/ssa (MULTILAYER_BENCHMARK_SPEC.md §6)",
        "wavelength_grid": None,
        "vertical_layers": None,
        "vertical_layers_note": "see per-case n_elements in metrics.json",
        "angular_streams": None,
        "angular_streams_note": "see per-case ng1 in case_config",
        "convergence_tolerance": None,
        "convergence_tolerance_note": "N/A -- exactly one sweep, no iteration/convergence loop",
        "random_seed": None,
        "random_seed_note": "N/A -- fully deterministic, no randomness used",
        "machine_platform": platform.platform(),
        "solver_mode": "multilayer_gauss_seidel_single_sweep",
        "output_files": ["config.yaml", "metrics.json", "stdout.log", "manifest.json"],
    }
    (run_dir / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n")
    (run_dir / "stdout.log").write_text("\n".join(log_lines) + "\n")

    print(f"\nRun directory: {run_dir}")
    return 0 if all_passed else 1


if __name__ == "__main__":
    raise SystemExit(main())
