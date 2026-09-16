#!/usr/bin/env python
"""T030M validation run: source-function integration from the completed
T030L4 Gauss-node solution to an arbitrary (non-Gauss-node) viewing
direction, for one fixed Fourier order (TASK_QUEUE.md T030M,
DECISIONS.md D030).

Records: the user-direction scattering-row independent azimuthal-
projection oracle, the midpoint-field construction, an nlr=1 hand-
expanded downward case, the dummy-node/direct-formal-integration
independent linear-system oracle, exact Gauss-node consistency against
an exact fixed-point Gauss field, the first-order-recovery gate, the
no-scattering/black-surface limits, benchmark-geometry 2+ Fourier
component generation (finiteness/determinism only), negative-control
detectability, tolerance rationale, and provenance.

Usage::

    $HOME/miniforge3/envs/venus-rt/bin/python \\
        experiments/scripts/run_t030m_source_function_integration_validation.py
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
from venus_rt.rt.korkin_single_layer.direct_beam_surface_reflection import (  # noqa: E402
    direct_beam_lambertian_reflection_boa,
)
from venus_rt.rt.korkin_single_layer.fourier_single_scattering import (  # noqa: E402
    atmosphere_single_scattering_fourier_downward,
    atmosphere_single_scattering_fourier_seed,
    atmosphere_single_scattering_fourier_upward,
)
from venus_rt.rt.korkin_single_layer.gauss_seidel_iteration import (  # noqa: E402
    GaussSeidelIterationResult,
    gauss_seidel_fourier_order,
)
from venus_rt.rt.korkin_single_layer.optical_depth_grid import element_layer_grid  # noqa: E402
from venus_rt.rt.korkin_single_layer.phase_fourier import phase_fourier_moment_rt_xk  # noqa: E402
from venus_rt.rt.korkin_single_layer.phase_function import legendre_phase_function  # noqa: E402
from venus_rt.rt.korkin_single_layer.phase_moment_scaling import apply_single_scattering_albedo_scaling  # noqa: E402
from venus_rt.rt.korkin_single_layer.quadrature import double_gauss_hemisphere_quadrature  # noqa: E402
from venus_rt.rt.korkin_single_layer.scattering_geometry import cos_scattering_angle  # noqa: E402
from venus_rt.rt.korkin_single_layer.source_function_integration import (  # noqa: E402
    arbitrary_direction_source_function_integration,
    gauss_field_layer_midpoints,
    source_function_integration_downward,
    source_function_integration_upward,
    user_direction_scattering_row,
)

ATOL_ALGEBRAIC = 1e-11
ATOL_LINEAR_ORACLE = 1e-9

BENCHMARK_CONFIG_PATH = REPO_ROOT / "experiments" / "configs" / "t030_korkin_single_layer_benchmark.yaml"

XK_SYNTHETIC_ASYMMETRIC = [1.0, 0.3, 0.1, 0.05]


def xk_rt_of(xk, omega0):
    return apply_single_scattering_albedo_scaling(xk, omega0)


# --- Independent azimuthal-projection oracle (user row) -------------------


def quad_reference_pm(mu, mu_prime, m, xk_rt):
    def integrand(dphi):
        c = float(cos_scattering_angle(mu, mu_prime, dphi))
        p_rt = float(legendre_phase_function(c, xk_rt))
        return p_rt * np.cos(m * dphi)

    value, err = integrate.quad(integrand, 0.0, 2.0 * np.pi, epsabs=1e-13, epsrel=1e-12, limit=200)
    return value / (2.0 * np.pi), err


# --- Independent generic linear-system assembler (dummy-node / direct
# formal-integration oracle), built directly from the frozen per-layer
# / BOA equations -- never calls the production T030M integrator. ------


def assemble_generic_system(mu_dirs, w_dirs, grid, m, mu0, xk_rt, rho):
    n_dirs = len(mu_dirs)
    nlr = grid.nlr
    tau_b = grid.tau_boundaries
    include_boa_up = m == 0

    def down_slots(d):
        return list(range(1, nlr + 1)) if mu_dirs[d] > 0 else []

    def up_slots(d):
        if mu_dirs[d] >= 0:
            return []
        return list(range(0, nlr + 1)) if include_boa_up else list(range(0, nlr))

    idx = {}
    counter = 0
    for d in range(n_dirs):
        for i in down_slots(d):
            idx[("down", d, i)] = counter
            counter += 1
        for i in up_slots(d):
            idx[("up", d, i)] = counter
            counter += 1
    N = counter

    A = np.zeros((N, N))
    b = np.zeros(N)

    P = np.zeros((n_dirs, n_dirs))
    for d in range(n_dirs):
        for dp in range(n_dirs):
            P[d, dp] = float(phase_fourier_moment_rt_xk(mu_dirs[d], mu_dirs[dp], m, xk_rt))
    W_ext = w_dirs[np.newaxis, :] * P

    def add_J(row, d, k, coeff):
        for dp in range(n_dirs):
            w_edp = W_ext[d, dp]
            if w_edp == 0.0:
                continue
            if mu_dirs[dp] > 0:
                if k == 0:
                    continue
                A[row, idx[("down", dp, k)]] += coeff * w_edp
            else:
                if (not include_boa_up) and k == nlr:
                    continue
                A[row, idx[("up", dp, k)]] += coeff * w_edp

    row = 0
    for d in range(n_dirs):
        if mu_dirs[d] <= 0:
            continue
        for i in range(nlr):
            tau_a = float(tau_b[i])
            dtau = float(tau_b[i + 1] - tau_b[i])
            att = float(np.exp(-dtau / mu_dirs[d]))
            local = float(np.exp(-tau_a / mu0) * atmosphere_single_scattering_fourier_downward(mu_dirs[d], mu0, m, dtau, xk_rt))
            r = row
            A[r, idx[("down", d, i + 1)]] += 1.0
            if i >= 1:
                A[r, idx[("down", d, i)]] += -att
            coeff = -0.5 * (1.0 - att)
            add_J(r, d, i, coeff)
            add_J(r, d, i + 1, coeff)
            b[r] = local
            row += 1

    if include_boa_up:
        for d in range(n_dirs):
            if mu_dirs[d] >= 0:
                continue
            r = row
            A[r, idx[("up", d, nlr)]] += 1.0
            for dp in range(n_dirs):
                if mu_dirs[dp] > 0:
                    A[r, idx[("down", dp, nlr)]] += -2.0 * rho * w_dirs[dp] * mu_dirs[dp]
            b[r] = direct_beam_lambertian_reflection_boa(rho, mu0, grid.tau0)
            row += 1

    for d in range(n_dirs):
        if mu_dirs[d] >= 0:
            continue
        mup = -mu_dirs[d]
        for i in range(nlr - 1, -1, -1):
            tau_a = float(tau_b[i])
            dtau = float(tau_b[i + 1] - tau_b[i])
            att = float(np.exp(-dtau / mup))
            local = float(np.exp(-tau_a / mu0) * atmosphere_single_scattering_fourier_upward(mu_dirs[d], mu0, m, 0.0, dtau, xk_rt))
            r = row
            A[r, idx[("up", d, i)]] += 1.0
            if (not include_boa_up) and i + 1 == nlr:
                pass
            else:
                A[r, idx[("up", d, i + 1)]] += -att
            coeff = -0.5 * (1.0 - att)
            add_J(r, d, i, coeff)
            add_J(r, d, i + 1, coeff)
            b[r] = local
            row += 1

    assert row == N
    return A, b, idx


def extract_direction(x, idx, d, nlr, sign):
    profile = np.zeros(nlr + 1)
    key = "down" if sign > 0 else "up"
    for i in range(nlr + 1):
        if (key, d, i) in idx:
            profile[i] = x[idx[(key, d, i)]]
    return profile


def exact_fixed_point_gs_result(q, grid, m, mu0, xk_rt, rho):
    A, b, idx = assemble_generic_system(list(q.mu_full), np.array(q.w_full), grid, m, mu0, xk_rt, rho)
    x = np.linalg.solve(A, b)
    ng1 = q.ng1
    nlr = grid.nlr
    I_down_final = np.zeros((nlr + 1, ng1))
    I_up_final = np.zeros((nlr + 1, ng1))
    for j in range(ng1):
        I_down_final[:, j] = extract_direction(x, idx, ng1 + j, nlr, +1)
        I_up_final[:, j] = extract_direction(x, idx, ng1 - 1 - j, nlr, -1)
    seed = atmosphere_single_scattering_fourier_seed(q, m, mu0, grid, xk_rt)
    return GaussSeidelIterationResult(
        m=m, nit=10**9, I_down_final=I_down_final, I_up_final=I_up_final,
        I_down_single=np.array(seed.I_down, copy=True), I_up_single=np.array(seed.I_up, copy=True), history=(),
    ), (A, b, idx)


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
    run_id = "T030M_source_function_integration_validation_" + datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    run_dir = REPO_ROOT / "results" / "runs" / run_id
    run_dir.mkdir(parents=True, exist_ok=False)

    log_lines: list[str] = []

    def log(msg: str) -> None:
        print(msg)
        log_lines.append(msg)

    log(f"T030M validation run {run_id}")
    log("Source-function integration at an arbitrary direction from the completed T030L4 Gauss field.")
    log("No Gauss-Seidel iteration performed here; every check below uses an already-solved field.")

    bench_config = json.loads(BENCHMARK_CONFIG_PATH.read_text())
    xk_rayleigh = bench_config["case_A_rayleigh"]["phase_function_moments_xk"]
    xk_aerosol = bench_config["case_B_aerosol_lambertian_surface"]["phase_function_moments_xk"]
    omega0_benchmark = bench_config["common_parameters"]["single_scattering_albedo"]
    ng1_benchmark = bench_config["common_parameters"]["gauss_nodes_per_hemisphere"]
    nlr_benchmark = bench_config["common_parameters"]["n_element_layers"]
    tau0_benchmark = bench_config["common_parameters"]["total_optical_depth_tau0"]
    sza_benchmark = bench_config["common_parameters"]["solar_zenith_angle_deg"]
    mu0_benchmark = float(np.cos(np.radians(sza_benchmark)))
    rho_benchmark = bench_config["case_B_aerosol_lambertian_surface"]["surface_albedo"]
    nit_benchmark = bench_config["common_parameters"]["gauss_seidel_iterations"]
    nm_rayleigh = bench_config["case_A_rayleigh"]["n_fourier_moments"]
    nm_aerosol = bench_config["case_B_aerosol_lambertian_surface"]["n_fourier_moments"]
    view_mu_magnitudes = bench_config["common_parameters"]["view_mu_grid_magnitudes"]

    all_passed = True

    # --- User-row independent azimuthal-projection oracle ---
    log("")
    log("User-direction scattering row vs independent scipy.integrate.quad azimuthal-projection oracle:")
    row_results = []
    max_row_err = 0.0
    for ng1, m, xk_phys, mu_user in [
        (2, 0, xk_rayleigh, 0.62), (4, 1, xk_rayleigh, -0.37), (2, 2, XK_SYNTHETIC_ASYMMETRIC, 0.15),
        (4, 5, xk_aerosol, -0.85),
    ]:
        q = double_gauss_hemisphere_quadrature(ng1)
        xk_rt = xk_rt_of(xk_phys, omega0_benchmark)
        W_row = user_direction_scattering_row(q, m, mu_user, xk_rt)
        err = 0.0
        for j, mu_j in enumerate(q.mu_full):
            p_ref, _ = quad_reference_pm(mu_user, mu_j, m, xk_rt)
            err = max(err, abs(W_row[j] - q.w_full[j] * p_ref))
        max_row_err = max(max_row_err, err)
        row_results.append({"ng1": ng1, "m": m, "mu_user": mu_user, "max_err": err})
        log(f"  ng1={ng1} m={m} mu={mu_user}: max_err={err:.3e}")
    all_passed &= max_row_err <= 1e-9

    # --- nlr=1 hand-expanded downward case ---
    log("")
    log("nlr=1 hand-expanded downward case:")
    ng1, nlr, m, rho, tau0 = 2, 1, 0, 0.0, 0.7
    q = double_gauss_hemisphere_quadrature(ng1)
    grid = element_layer_grid(tau0, nlr)
    xk_rt = xk_rt_of(XK_SYNTHETIC_ASYMMETRIC, omega0_benchmark)
    gs_result = gauss_seidel_fourier_order(q, grid, m, mu0_benchmark, xk_rt, rho, 8)
    mu_user = 0.42
    result = source_function_integration_downward(q, grid, m, mu_user, mu0_benchmark, xk_rt, gs_result)
    W_row = user_direction_scattering_row(q, m, mu_user, xk_rt)
    I_mid_full = gauss_field_layer_midpoints(grid, q, gs_result)
    J_mid0 = float(W_row @ I_mid_full[0, :])
    local = atmosphere_single_scattering_fourier_downward(mu_user, mu0_benchmark, m, tau0, xk_rt)
    att = np.exp(-tau0 / mu_user)
    expected_boa = 0.0 * att + local + (1.0 - att) * J_mid0
    nlr1_err = abs(result.I_total_boundary - expected_boa)
    log(f"  production BOA={result.I_total_boundary:.12f}, hand-expanded={expected_boa:.12f}, err={nlr1_err:.3e}")
    all_passed &= nlr1_err <= ATOL_ALGEBRAIC

    # --- Dummy-node / direct formal-integration oracle ---
    log("")
    log("Dummy-node (zero-weight) / direct formal-integration independent oracle:")
    dummy_results = []
    max_dummy_err = 0.0
    ng1d, nlrd, rhod, tau0d = 2, 2, 0.3, 0.8
    qd = double_gauss_hemisphere_quadrature(ng1d)
    gridd = element_layer_grid(tau0d, nlrd)
    xk_rt_d = xk_rt_of(XK_SYNTHETIC_ASYMMETRIC, omega0_benchmark)
    for m in (0, 2):
        gs_result_d, _ = exact_fixed_point_gs_result(qd, gridd, m, mu0_benchmark, xk_rt_d, rhod)
        for mu_user in (0.42, -0.42, 0.73, -0.19):
            mu_ext = list(qd.mu_full) + [mu_user]
            w_ext = np.concatenate([qd.w_full, [0.0]])
            A_ext, b_ext, idx_ext = assemble_generic_system(mu_ext, w_ext, gridd, m, mu0_benchmark, xk_rt_d, rhod)
            x_ext = np.linalg.solve(A_ext, b_ext)
            dummy_idx = len(qd.mu_full)
            oracle_profile = extract_direction(x_ext, idx_ext, dummy_idx, nlrd, +1 if mu_user > 0 else -1)
            if mu_user > 0:
                production = source_function_integration_downward(qd, gridd, m, mu_user, mu0_benchmark, xk_rt_d, gs_result_d)
            else:
                production = source_function_integration_upward(qd, gridd, m, mu_user, mu0_benchmark, xk_rt_d, rhod, gs_result_d)
            err = float(np.max(np.abs(production.I_total - oracle_profile)))
            max_dummy_err = max(max_dummy_err, err)
            dummy_results.append({"m": m, "mu_user": mu_user, "max_err": err})
    log(f"  {len(dummy_results)} cases (m in {{0,2}}, 4 mu values): max_err={max_dummy_err:.3e}")
    all_passed &= max_dummy_err <= ATOL_LINEAR_ORACLE

    # --- Exact Gauss-node consistency ---
    log("")
    log("Exact Gauss-node consistency (exact fixed-point Gauss field, downward and upward):")
    node_results = []
    max_node_err = 0.0
    for m in (0, 1):
        gs_result_n, _ = exact_fixed_point_gs_result(qd, gridd, m, mu0_benchmark, xk_rt_d, rhod)
        for j in (0, 1):
            mu_node = float(qd.mu_hemisphere[j])
            r_down = source_function_integration_downward(qd, gridd, m, mu_node, mu0_benchmark, xk_rt_d, gs_result_n)
            err_down = float(np.max(np.abs(r_down.I_total - gs_result_n.I_down_final[:, j])))
            r_up = source_function_integration_upward(qd, gridd, m, -mu_node, mu0_benchmark, xk_rt_d, rhod, gs_result_n)
            err_up = float(np.max(np.abs(r_up.I_total - gs_result_n.I_up_final[:, j])))
            max_node_err = max(max_node_err, err_down, err_up)
            node_results.append({"m": m, "j": j, "err_down": err_down, "err_up": err_up})
    log(f"  4 (m,j) cases: max_err={max_node_err:.3e}")
    all_passed &= max_node_err <= ATOL_LINEAR_ORACLE

    # Benchmark-scale (nit=10) residual, recorded but NOT gated (instruction 8's own relaxation).
    q_b0 = double_gauss_hemisphere_quadrature(ng1_benchmark)
    grid_b0 = element_layer_grid(tau0_benchmark, nlr_benchmark)
    xk_rt_b0 = xk_rt_of(xk_aerosol, omega0_benchmark)
    gs_b0 = gauss_seidel_fourier_order(q_b0, grid_b0, 0, mu0_benchmark, xk_rt_b0, rho_benchmark, nit_benchmark)
    mu_node_b0 = float(q_b0.mu_hemisphere[3])
    r_b0 = source_function_integration_downward(q_b0, grid_b0, 0, mu_node_b0, mu0_benchmark, xk_rt_b0, gs_b0)
    nit10_residual = float(np.max(np.abs(r_b0.I_total - gs_b0.I_down_final[:, 3])))
    log(f"  benchmark-scale (nit=10) residual, m=0, j=3: {nit10_residual:.3e} (recorded, not gated -- finite-iteration error)")

    # --- First-order recovery gate ---
    log("")
    log("First-order recovery gate (diffuse row disabled, rho=0):")
    q_fr = double_gauss_hemisphere_quadrature(3)
    grid_fr = element_layer_grid(0.6, 5)
    xk_rt_fr = xk_rt_of(XK_SYNTHETIC_ASYMMETRIC, omega0_benchmark)
    gs_fr = gauss_seidel_fourier_order(q_fr, grid_fr, 0, mu0_benchmark, xk_rt_fr, 0.0, 8)
    zero_row = np.zeros(2 * 3)
    r_fr = source_function_integration_downward(q_fr, grid_fr, 0, 0.42, mu0_benchmark, xk_rt_fr, gs_fr, W_user_row=zero_row)
    fr_2plus_max = float(np.max(np.abs(r_fr.I_2plus)))
    log(f"  max|I_2plus| with disabled diffuse row, rho=0: {fr_2plus_max:.3e}")
    all_passed &= fr_2plus_max <= 1e-12

    # --- No-scattering / black-surface limits ---
    log("")
    log("No-scattering (xk_rt=0) and black-surface (rho=0) limits:")
    q_ns = double_gauss_hemisphere_quadrature(2)
    grid_ns = element_layer_grid(0.6, 4)
    zero_xk = np.zeros(3)
    gs_ns0 = gauss_seidel_fourier_order(q_ns, grid_ns, 0, mu0_benchmark, zero_xk, 0.0, 5)
    r_ns0 = source_function_integration_downward(q_ns, grid_ns, 0, 0.42, mu0_benchmark, zero_xk, gs_ns0)
    ns_rho0_ok = bool(np.all(r_ns0.I_total == 0.0))
    gs_ns1 = gauss_seidel_fourier_order(q_ns, grid_ns, 0, mu0_benchmark, zero_xk, 0.4, 5)
    r_ns1 = source_function_integration_upward(q_ns, grid_ns, 0, -0.37, mu0_benchmark, zero_xk, 0.4, gs_ns1)
    boa = direct_beam_lambertian_reflection_boa(0.4, mu0_benchmark, 0.6)
    expected_toa = boa * np.exp(-0.6 / 0.37)
    ns_rho_pos_err = abs(r_ns1.I_total_boundary - expected_toa)
    gs_bs = gauss_seidel_fourier_order(q_ns, grid_ns, 0, mu0_benchmark, xk_rt_fr[:3] if len(xk_rt_fr) >= 3 else xk_rt_fr, 0.0, 5)
    r_bs = source_function_integration_upward(q_ns, grid_ns, 0, -0.4, mu0_benchmark, xk_rt_fr[:3] if len(xk_rt_fr) >= 3 else xk_rt_fr, 0.0, gs_bs)
    bs_ok = bool(r_bs.I_total[grid_ns.nlr] == 0.0)
    log(f"  xk_rt=0, rho=0: all zero = {ns_rho0_ok}")
    log(f"  xk_rt=0, rho>0, m=0 upward pure-Lambertian propagation err = {ns_rho_pos_err:.3e}")
    log(f"  black surface (rho=0): upward BOA boundary exactly zero = {bs_ok}")
    all_passed &= ns_rho0_ok and (ns_rho_pos_err <= 1e-12) and bs_ok

    # --- Benchmark-geometry 2+ Fourier components ---
    log("")
    log("Benchmark-geometry 2+ Fourier-component generation (finiteness/determinism only):")
    bench_geom_results = {}
    for case_name, xk, nm, rho in [("rayleigh", xk_rayleigh, nm_rayleigh, 0.0), ("aerosol", xk_aerosol, nm_aerosol, rho_benchmark)]:
        qb = double_gauss_hemisphere_quadrature(ng1_benchmark)
        gb = element_layer_grid(tau0_benchmark, nlr_benchmark)
        xk_rt_b = xk_rt_of(xk, omega0_benchmark)
        gs_results = {m: gauss_seidel_fourier_order(qb, gb, m, mu0_benchmark, xk_rt_b, rho, nit_benchmark) for m in range(nm)}
        values = []
        for mag in view_mu_magnitudes:
            for mu in (-mag, mag):
                for m in range(nm):
                    r = arbitrary_direction_source_function_integration(qb, gb, m, mu, mu0_benchmark, xk_rt_b, rho, gs_results[m])
                    values.append(r.I_2plus_boundary)
        values = np.array(values)
        finite_ok = bool(np.all(np.isfinite(values)))
        values2 = []
        for mag in view_mu_magnitudes:
            for mu in (-mag, mag):
                for m in range(nm):
                    r = arbitrary_direction_source_function_integration(qb, gb, m, mu, mu0_benchmark, xk_rt_b, rho, gs_results[m])
                    values2.append(r.I_2plus_boundary)
        deterministic_ok = bool(np.array_equal(values, np.array(values2)))
        bench_geom_results[case_name] = {"nm": nm, "n_values": len(values), "finite": finite_ok, "deterministic": deterministic_ok}
        log(f"  {case_name} (nm={nm}): {len(values)} (mu,m) 2+ components: finite={finite_ok}, deterministic={deterministic_ok}")
        all_passed &= finite_ok and deterministic_ok

    # --- Negative-control detectability summary ---
    log("")
    log("Negative-control detectability (summary; full suite in tests/korkin/test_source_function_integration.py):")
    nc_results = {}
    mu_user_nc = 0.5
    W_row_correct = user_direction_scattering_row(q_fr, 0, mu_user_nc, xk_rt_fr)
    P_row_nc = phase_fourier_moment_rt_xk(mu_user_nc, q_fr.mu_full, 0, xk_rt_fr)
    omitted_weight_diff = float(np.max(np.abs(W_row_correct - P_row_nc)))
    nc_results["omitted_gauss_weight_detectable"] = omitted_weight_diff > 1e-8
    log(f"  omitted Gauss weight: max diff={omitted_weight_diff:.3e} (detectable={nc_results['omitted_gauss_weight_detectable']})")
    all_passed &= nc_results["omitted_gauss_weight_detectable"]

    log("")
    log(f"Overall: {'PASS' if all_passed else 'FAIL'}")

    config = {
        "task": "T030M",
        "decision": "D030",
        "xk_rayleigh": xk_rayleigh,
        "xk_synthetic_asymmetric": XK_SYNTHETIC_ASYMMETRIC,
        "omega0_benchmark": omega0_benchmark,
        "ng1_benchmark": ng1_benchmark,
        "nlr_benchmark": nlr_benchmark,
        "tau0_benchmark": tau0_benchmark,
        "mu0_benchmark": mu0_benchmark,
        "rho_benchmark": rho_benchmark,
        "nit_benchmark": nit_benchmark,
        "view_mu_grid_magnitudes": view_mu_magnitudes,
        "source": "experiments/configs/t030_korkin_single_layer_benchmark.yaml",
    }
    config_path = run_dir / "config.yaml"
    config_path.write_text(json.dumps(config, indent=2) + "\n")

    metrics = {
        "all_passed": all_passed,
        "user_row_oracle_results": row_results,
        "max_user_row_err": max_row_err,
        "nlr1_hand_expanded_err": nlr1_err,
        "dummy_node_oracle_results": dummy_results,
        "max_dummy_node_err": max_dummy_err,
        "gauss_node_consistency_results": node_results,
        "max_gauss_node_consistency_err": max_node_err,
        "benchmark_scale_nit10_residual_recorded": nit10_residual,
        "first_order_recovery_max_2plus": fr_2plus_max,
        "no_scattering_rho_zero_all_zero": ns_rho0_ok,
        "no_scattering_rho_positive_pure_lambertian_err": ns_rho_pos_err,
        "black_surface_upward_boa_zero": bs_ok,
        "benchmark_geometry_results": bench_geom_results,
        "negative_control_results": nc_results,
    }
    (run_dir / "metrics.json").write_text(json.dumps(metrics, indent=2, default=str) + "\n")

    lock_path = REPO_ROOT / "conda-linux-64.lock"
    manifest = {
        "run_id": run_id,
        "date_utc": datetime.now(timezone.utc).isoformat(),
        "git_commit": git_commit(),
        "git_dirty": git_dirty(),
        "git_dirty_note": "T030M files present at run time, committed immediately after, referencing this run_id.",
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
        "vertical_layers": nlr_benchmark,
        "angular_streams": f"ng1={ng1_benchmark}, 2*ng1 total Gauss nodes, plus one arbitrary user direction per call",
        "convergence_tolerance": None,
        "convergence_tolerance_note": "No GS iteration performed here; consumes an already-converged T030L4 field",
        "comparison_rtol": None,
        "comparison_rtol_note": "N/A -- floating-point/linear-solve/quad-derived atol, not a Korkin benchmark radiance tolerance",
        "random_seed": None,
        "random_seed_note": "N/A -- fully deterministic, no randomness used",
        "machine_platform": platform.platform(),
        "solver_mode": "source_function_integration_arbitrary_direction",
        "output_files": ["config.yaml", "metrics.json", "stdout.log", "manifest.json"],
    }
    (run_dir / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n")
    (run_dir / "stdout.log").write_text("\n".join(log_lines) + "\n")

    print(f"\nRun directory: {run_dir}")
    return 0 if all_passed else 1


if __name__ == "__main__":
    raise SystemExit(main())
