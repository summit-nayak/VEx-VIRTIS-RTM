#!/usr/bin/env python
"""T040H validation run: multilayer Gauss-Seidel iteration driver
(`nit` sweeps + `m=0` direct-surface warm start), for all four frozen
T040 multilayer benchmark cases (TASK_QUEUE.md T040H instruction 25,
`tests/korkin/MULTILAYER_BENCHMARK_SPEC.md` §11/§12).

**Iteration driver state validation only -- no arbitrary-direction
source-function integration, no comparison against MYSTIC.** Uses each
case's own frozen `dtau_max=0.01` (T040C), frozen `nit=10`, and the
TRUE frozen Fourier-order retention (Cases 1-2: `m=0..2`; Cases 3-4:
`m=0..15`) -- this task's own instruction 25, taken literally (unlike
the routine pytest suite, which uses a reduced `nm` for Cases 3/4's
expensive `ng1=32` operator construction; this one-time validation
script pays that cost once, same precedent as T040F's own validation
script).

Usage::

    $HOME/miniforge3/envs/venus-rt/bin/python \\
        experiments/scripts/run_t040h_gauss_seidel_iteration_validation.py

Writes ``results/runs/<run_id>/{manifest.json, config.yaml, metrics.json,
stdout.log}`` per CLAUDE.md §23.

**Runtime note**: Cases 3/4 (`ng1=32`, `nm=16`) each take roughly 100
CPU-seconds to build their operator library (T030L1's own
`scipy.special.lpmv`-per-degree cost, unchanged) -- the iteration itself
is cheap by comparison. Total runtime: several minutes.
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
    direct_surface_warm_start_upward,
)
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
    """T030L4 bridge: one physical layer, split into nlr elements,
    compared against T030's own already-validated single-layer driver
    (this task's instruction 18)."""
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
        t030 = gauss_seidel_fourier_order(q30, grid30, m, mu0, xk_rt, rho, nit)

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
        t040 = multilayer_gauss_seidel_fourier_order(lib, m, mu0, nit)

        err = max(
            float(np.max(np.abs(t040.I_down_single - t030.I_down_single))),
            float(np.max(np.abs(t040.I_up_single - t030.I_up_single))),
            float(np.max(np.abs(t040.I_down_final - t030.I_down_final))),
            float(np.max(np.abs(t040.I_up_final - t030.I_up_final))),
        )
        max_err = max(max_err, err)

        if m == 0:
            tau_col = grid30.tau_boundaries[:, np.newaxis]
            mup_row = q30.mu_hemisphere[np.newaxis, :]
            expected_warm = direct_surface_warm_start_upward(0, rho, mu0, grid30.tau0, tau_col, mup_row)
            warm_err = float(np.max(np.abs(t040.direct_surface_warm_start - expected_warm)))
            max_err = max(max_err, warm_err)

    return max_err


def main() -> int:
    run_id = "T040H_gauss_seidel_iteration_validation_" + datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    run_dir = REPO_ROOT / "results" / "runs" / run_id
    run_dir.mkdir(parents=True, exist_ok=False)

    log_lines: list[str] = []

    def log(msg: str) -> None:
        print(msg)
        log_lines.append(msg)

    log(f"T040H validation run {run_id}")
    log(
        "Multilayer Gauss-Seidel iteration driver (nit sweeps + m=0 "
        "direct-surface warm start), all four frozen korkins/gsit_multilayer "
        "cases (dtau_max=0.01, nit=10, TRUE frozen Fourier-order retention). "
        "No source-function integration, no MYSTIC comparison (TASK_QUEUE.md T040H)."
    )

    bridge_err = homogeneous_reduction_max_error()
    log(f"T030L4 homogeneous-reduction max abs error (m=0,1,2; includes warm-start field): {bridge_err:.3e}")
    all_passed = bridge_err < 1e-9

    case_reports = []
    for case in CASE_NAMES:
        cfg = CASE_CONFIG[case]
        p = load_case_vertical_profile(case)
        g = multilayer_element_grid(p, DTAU_MAX)
        q = double_gauss_hemisphere_quadrature(cfg["ng1"])
        lib = multilayer_fourier_operator_library(g, q, nm=cfg["nm"])
        mu0 = mu0_from_solar_zenith_angle_deg(cfg["sza"])

        n_elements = g.n_elements
        expected_shape = (n_elements + 1, cfg["ng1"])

        case_finite = True
        case_deterministic = True
        for m in range(cfg["nm"]):
            r1 = multilayer_gauss_seidel_fourier_order(lib, m, mu0, NIT_FROZEN)
            r2 = multilayer_gauss_seidel_fourier_order(lib, m, mu0, NIT_FROZEN)
            if not (np.all(np.isfinite(r1.I_down_final)) and np.all(np.isfinite(r1.I_up_final))):
                case_finite = False
            if not (np.array_equal(r1.I_down_final, r2.I_down_final) and np.array_equal(r1.I_up_final, r2.I_up_final)):
                case_deterministic = False
            if r1.I_down_final.shape != expected_shape or r1.I_up_final.shape != expected_shape:
                case_finite = False

        report = {
            "case": case,
            "ng1": cfg["ng1"],
            "nm": cfg["nm"],
            "nit": NIT_FROZEN,
            "n_elements": n_elements,
            "finite": case_finite,
            "deterministic": case_deterministic,
        }
        case_reports.append(report)
        log(
            f"  {case}: ng1={cfg['ng1']} nm={cfg['nm']} nit={NIT_FROZEN} n_elements={n_elements} "
            f"finite={case_finite} deterministic={case_deterministic}"
        )
        all_passed &= case_finite and case_deterministic

    # Case3/4 relation, at the TRUE frozen nm=16 (this task's instruction 24)
    p3 = load_case_vertical_profile("iprt_b3")
    p4 = load_case_vertical_profile("iprt_b3_lambert")
    g3 = multilayer_element_grid(p3, DTAU_MAX)
    g4 = multilayer_element_grid(p4, DTAU_MAX)
    q34 = double_gauss_hemisphere_quadrature(32)
    lib3 = multilayer_fourier_operator_library(g3, q34, nm=16)
    lib4 = multilayer_fourier_operator_library(g4, q34, nm=16)
    mu0_34 = mu0_from_solar_zenith_angle_deg(30.0)

    # This task's own instruction 24, taken literally: downward INITIAL
    # states are identical for every m (rho never enters before the BOA
    # boundary). For m>0 the warm start is exactly 0, so the ENTIRE
    # trajectory (down and up, every iteration) stays identical. For
    # m=0, only the downward INITIAL state is guaranteed identical --
    # the warm-started I_up_initial differs, and because the diffuse
    # operator W couples up/down within a sweep (off-diagonal blocks),
    # that difference propagates into BOTH the down and up fields over
    # repeated sweeps ("subsequent divergence is surface-driven",
    # instruction 24's own wording -- not "downward stays identical
    # forever"). An earlier draft of this script incorrectly asserted
    # down_final equality for every m including m=0; verified by direct
    # diagnostic to be a validation-script assumption error, not a
    # production-code defect (m=1,2 down_final diff exactly 0.0; only
    # m=0 differs, by construction of the coupled sweep -- see D045).
    down_initial_identical = True
    m0_down_final_diverges = None
    m0_up_final_diverges = None
    m_gt0_fully_identical = True
    for m in range(16):
        r3 = multilayer_gauss_seidel_fourier_order(lib3, m, mu0_34, NIT_FROZEN)
        r4 = multilayer_gauss_seidel_fourier_order(lib4, m, mu0_34, NIT_FROZEN)
        if not np.array_equal(r3.I_down_initial, r4.I_down_initial):
            down_initial_identical = False
        if m == 0:
            m0_down_final_diverges = not np.array_equal(r3.I_down_final, r4.I_down_final)
            m0_up_final_diverges = not np.array_equal(r3.I_up_final, r4.I_up_final)
        else:
            if not (
                np.array_equal(r3.I_down_final, r4.I_down_final) and np.array_equal(r3.I_up_final, r4.I_up_final)
            ):
                m_gt0_fully_identical = False

    case34_relation_ok = (
        down_initial_identical and bool(m0_down_final_diverges) and bool(m0_up_final_diverges) and m_gt0_fully_identical
    )
    log(
        f"Case3/4 relation (nm=16, nit=10): down_initial_identical={down_initial_identical} "
        f"m=0_down_final_diverges={m0_down_final_diverges} m=0_up_final_diverges={m0_up_final_diverges} "
        f"m>0_fully_identical={m_gt0_fully_identical}"
    )
    all_passed &= case34_relation_ok

    log(f"Overall: {'PASS' if all_passed else 'FAIL'}")

    config = {
        "task": "T040H",
        "dtau_max": DTAU_MAX,
        "nit": NIT_FROZEN,
        "case_config": CASE_CONFIG,
        "source": "tests/korkin/MULTILAYER_BENCHMARK_SPEC.md §11/§12 (T040A/D038, T040G/D044)",
    }
    config_path = run_dir / "config.yaml"
    config_path.write_text(json.dumps(config, indent=2) + "\n")

    metrics = {
        "all_passed": all_passed,
        "t030l4_homogeneous_reduction_max_abs_error": bridge_err,
        "case_reports": case_reports,
        "case3_4_relation": {
            "down_initial_identical": down_initial_identical,
            "m0_down_final_diverges": m0_down_final_diverges,
            "m0_up_final_diverges": m0_up_final_diverges,
            "m_gt0_fully_identical": m_gt0_fully_identical,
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
            "T040H source/test files were present in the working tree at "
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
        "spectroscopy_version_note": "N/A -- Gauss-node iterative driver state only",
        "cloud_model": "frozen benchmark aerosol phase moments/ssa (MULTILAYER_BENCHMARK_SPEC.md §6)",
        "wavelength_grid": None,
        "vertical_layers": None,
        "vertical_layers_note": "see per-case n_elements in metrics.json",
        "angular_streams": None,
        "angular_streams_note": "see per-case ng1 in case_config",
        "convergence_tolerance": None,
        "convergence_tolerance_note": "N/A -- frozen nit=10, no adaptive convergence check",
        "random_seed": None,
        "random_seed_note": "N/A -- fully deterministic, no randomness used",
        "machine_platform": platform.platform(),
        "solver_mode": "multilayer_gauss_seidel_iteration_driver_nit10",
        "output_files": ["config.yaml", "metrics.json", "stdout.log", "manifest.json"],
    }
    (run_dir / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n")
    (run_dir / "stdout.log").write_text("\n".join(log_lines) + "\n")

    print(f"\nRun directory: {run_dir}")
    return 0 if all_passed else 1


if __name__ == "__main__":
    raise SystemExit(main())
