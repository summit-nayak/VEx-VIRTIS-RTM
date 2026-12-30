#!/usr/bin/env python3
"""Final high-ROI science and statistics sanity checks prior to manuscript lock.

Saves:
  - results/runs/final_sanity_checks.json
  - results/runs/disort_cross_check_profile_102_174.csv

Does NOT modify manuscript/main.tex.
"""

from __future__ import annotations

import csv
from datetime import datetime, timezone
import json
import multiprocessing as mp
import os
from pathlib import Path
import pickle
import sys
import time
from typing import Any, Dict, List, Tuple

import numpy as np
from scipy import linalg, stats

REPO_ROOT = Path(__file__).resolve().parents[2]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from experiments.scripts.fast_thermal_solver import (
    _build_xk_rt_matrix,
    enable_exact_sparse_solver,
    solve_multilayer_thermal_exact_sparse,
)
from experiments.scripts.run_haus2014_benchmark import (
    HAUS2014_TYPICAL_BANDS_UM,
    Haus2014CloudStratification,
)
from experiments.scripts.run_referee_response_audit import ORBITS_3, ORBITS_10, OUTLIER_ORBITS
from experiments.scripts.run_t420_multi_window_mosaic import (
    DEFAULT_MAGELLAN_TIF,
    extract_multi_window_tasks_from_cubes,
)
from experiments.scripts.run_t470_monte_carlo import (
    CLOUD_BASE_PERTURBATION,
    CLOUD_CORRELATION_LENGTH_KM,
    CLOUD_SIGMA,
    CONTINUUM_ALT_SLOPE_PER_KM,
    CONTINUUM_BASE_PERTURBATION,
    LAPSE_RATE_PERTURBATION_K_PER_KM,
    NOMINAL_SURFACE_TEMP_K,
    FootprintSurrogateModel,
    ScaledAerosolModel,
    WINDOW_CONFIGS,
    build_venus_atmosphere,
    compute_pairwise_distances,
    generate_spatially_correlated_cloud_fields,
)
from experiments.scripts.run_t500_route_a_calibration import (
    SIGMA_CLOUD_PRIOR_ATM,
    compute_delta_method_variance,
    fit_elevation_adjusted_ols,
)
from experiments.scripts.run_chatgpt_review_upgrades import _build_venus_column_inputs
from venus_rt.aerosol import (
    ModalSizeDistribution,
    SulfuricAcidRefractiveIndex,
    VenusAerosolModel,
    VenusCloudStratification,
    generate_aerosol_lookup_table,
)
from venus_rt.forward import (
    VenusNightsideForwardConfig,
    VenusNightsideForwardModel,
)
from venus_rt.retrieval import RetrievalConfig, RetrievalState, solve_optimal_estimation
from venus_rt.retrieval.forward_wrapper import VIRTISForwardModelWrapper, VIRTISPixelGeometry
from venus_rt.rt.multilayer.element_grid import multilayer_element_grid
from venus_rt.rt.multilayer.solver import _build_vertical_profile
from venus_rt.rt.multilayer.vertical_profile import effective_scattering_phase_moments
from venus_rt.rt.thermal.planck import planck_wavelength_um
from venus_rt.spectroscopy import Bezard2011ContinuumModel, compute_continuum_optical_depth

sys.modules["__main__"].FootprintSurrogateModel = FootprintSurrogateModel

RUNS_DIR = REPO_ROOT / "results" / "runs"
VIRTIS_DIR = REPO_ROOT / "data" / "virtis"
OUT_JSON = RUNS_DIR / "final_sanity_checks.json"
OUT_CSV = RUNS_DIR / "disort_cross_check_profile_102_174.csv"

S0_OP = float(WINDOW_CONFIGS["1.02um"].default_aerosol_scale)  # 0.3254
T_SURF_NOM = 735.3
EPS_NOM = 0.80


# =============================================================================
# 1. STANDALONE STAMNES ET AL. (1988) EIGENVALUE-EIGENVECTOR DISORT SOLVER
# =============================================================================
def _legendre_all(x: np.ndarray, lmax: int) -> np.ndarray:
    """Evaluate ordinary Legendre polynomials P_0(x)..P_lmax(x) via recurrence."""
    x = np.asarray(x, dtype=np.float64)
    P = np.zeros((lmax + 1, x.size), dtype=np.float64)
    P[0] = 1.0
    if lmax >= 1:
        P[1] = x
    for l in range(1, lmax):
        P[l + 1] = ((2 * l + 1) * x * P[l] - l * P[l - 1]) / (l + 1)
    return P


def _double_gauss(ng1: int) -> Tuple[np.ndarray, np.ndarray]:
    """Double-Gauss quadrature on (0, 1] returning (mu_pos, w_pos) with sum(w*mu)=0.5."""
    xg, wg = np.polynomial.legendre.leggauss(ng1)
    mu_pos = 0.5 * (xg + 1.0)
    w_pos = 0.5 * wg
    return mu_pos, w_pos


def solve_disort_eigen_thermal(
    delta_tau: np.ndarray,
    omega0: np.ndarray,
    xk_eff_list: List[np.ndarray],
    layer_planck: np.ndarray,
    surface_planck: float,
    surface_eps: float,
    mu_toa_deg: float,
    ng1: int = 8,
) -> float:
    """Standalone Stamnes et al. (1988) m=0 thermal eigenvalue-eigenvector DISORT solver.

    Pure NumPy/SciPy implementation using standard Legendre polynomials, double-Gauss
    quadrature, exponential scaling (zero overflow at arbitrary tau), and exact
    source-function integration for arbitrary upwelling TOA cosine mu_out = cos(e).

    Parameters
    ----------
    delta_tau : (L,) top-to-bottom optical depths
    omega0 : (L,) single-scattering albedos in [0, 1)
    xk_eff_list : list of L arrays containing (2l+1)*g_l effective phase moments (chi_0=1)
    layer_planck : (L,) isothermal Planck radiance per layer
    surface_planck : float, Planck radiance at surface temperature
    surface_eps : float, Lambertian surface emissivity
    mu_toa_deg : float, viewing emission angle e in degrees (mu_out = cos(e))
    ng1 : int, number of streams per hemisphere (total streams N = 2*ng1)
    """
    dtau = np.asarray(delta_tau, dtype=np.float64)
    w0 = np.clip(np.asarray(omega0, dtype=np.float64), 0.0, 1.0 - 1.0e-12)
    B_l = np.asarray(layer_planck, dtype=np.float64)
    n_lay = dtau.size
    mu_out = float(np.cos(np.radians(mu_toa_deg)))

    # Pure absorption fast path (exact analytical Beer-Lambert-Planck)
    if not np.any(w0 > 0.0):
        I_up = surface_eps * surface_planck
        for l in range(n_lay - 1, -1, -1):
            tr = np.exp(-dtau[l] / mu_out)
            I_up = I_up * tr + B_l[l] * (1.0 - tr)
        return float(I_up)

    mu_pos, w_pos = _double_gauss(ng1)
    n_str = 2 * ng1
    # Stream ordering: [0..ng1-1] = UP (+mu_pos), [ng1..2*ng1-1] = DOWN (-mu_pos)
    mu_all = np.concatenate([mu_pos, -mu_pos])
    w_all = np.concatenate([w_pos, w_pos])

    # Precompute Legendre polynomials on quadrature nodes and mu_out
    n_mom = n_str  # 2*ng1 moments: l = 0 .. 2*ng1 - 1 (exact Stamnes 1988 2N-stream)
    P_all = _legendre_all(mu_all, n_mom - 1)   # (n_mom, n_str)
    P_out = _legendre_all(np.array([mu_out]), n_mom - 1)[:, 0]  # (n_mom,)

    # Per-layer eigensystem: mu_i dI_i/dtau = I_i - sum_j C_ij I_j - (1-w0)*B_l
    # => dI/dtau = M I - s,  where M = diag(1/mu) (I - C).
    # Note: for isothermal layer, particular solution is EXACTLY I_p = B_l (constant vector)!
    # Homogeneous solution: I(tau) = sum_k c_k^+ g_k^+ exp(-k_k (tau_bot - tau))
    #                              + sum_k c_k^- g_k^- exp(+k_k (tau - tau_top))   [with k_k > 0]
    # Wait: if dI/dtau = M I, then I = g exp(lambda * tau):
    #   lambda < 0 (call k = -lambda > 0): decays downward => scale relative to tau_top: exp(-k (tau - tau_top))
    #   lambda > 0 (call k = +lambda > 0): decays upward   => scale relative to tau_bot: exp(-k (tau_bot - tau))
    G_neg_list = []   # (n_str, ng1) eigenvectors for lambda < 0 (decaying downward from tau_top)
    G_pos_list = []   # (n_str, ng1) eigenvectors for lambda > 0 (decaying upward from tau_bot)
    k_neg_list = []   # (ng1,) positive magnitudes |lambda|
    k_pos_list = []   # (ng1,) positive magnitudes |lambda|
    C_list = []       # (n_str, n_str) scattering matrix for source-function integration
    chi_list = []     # (n_mom,) truncated (2l+1)*g_l * w0

    inv_mu = 1.0 / mu_all
    eye_s = np.eye(n_str, dtype=np.float64)

    for l in range(n_lay):
        xk_raw = np.asarray(xk_eff_list[l], dtype=np.float64)
        chi = np.zeros(n_mom, dtype=np.float64)
        m_copy = min(n_mom, xk_raw.size)
        chi[:m_copy] = w0[l] * xk_raw[:m_copy]
        chi_list.append(chi)

        # C_ij = 0.5 * w_j * sum_m chi_m P_m(mu_i) P_m(mu_j)
        C = 0.5 * (P_all.T @ (chi[:, None] * P_all)) * w_all[None, :]
        C_list.append(C)
        M = inv_mu[:, None] * (eye_s - C)

        # Solve real eigenproblem (eigenvalues of M come in +/- real pairs for symmetric phase matrix)
        # Note: for pure-absorption layer (w0 == 0), M is diagonal with +/- 1/mu_j.
        if w0[l] <= 1.0e-14:
            lam_pos = 1.0 / mu_pos
            lam_neg = -1.0 / mu_pos
            G_pos = np.zeros((n_str, ng1), dtype=np.float64)
            G_neg = np.zeros((n_str, ng1), dtype=np.float64)
            for j in range(ng1):
                G_pos[j, j] = 1.0
                G_neg[ng1 + j, j] = 1.0
            k_pos_list.append(lam_pos)
            k_neg_list.append(-lam_neg)
            G_pos_list.append(G_pos)
            G_neg_list.append(G_neg)
            continue

        # Stamnes et al. (1988) reduced symmetric-like eigenproblem via sum/diff (halves size & guarantees real!)
        # Actually full 2*ng1 eigenproblem on M is tiny (16x16) and machine-accurate in float64!
        eigvals, eigvecs = linalg.eig(M)
        if np.max(np.abs(eigvals.imag)) > 1.0e-9:
            raise RuntimeError(f"Non-real eigenvalue at layer {l}: max imag = {np.max(np.abs(eigvals.imag)):.2e}")
        eigvals = eigvals.real
        eigvecs = eigvecs.real
        order = np.argsort(eigvals)
        neg_idx = order[:ng1]
        pos_idx = order[ng1:]
        assert np.all(eigvals[neg_idx] < 0.0) and np.all(eigvals[pos_idx] > 0.0), (
            f"Eigenvalue sign failure at layer {l}: {eigvals}"
        )
        # Normalize columns
        G_neg = eigvecs[:, neg_idx]
        G_pos = eigvecs[:, pos_idx]
        G_neg = G_neg / np.linalg.norm(G_neg, axis=0, keepdims=True)
        G_pos = G_pos / np.linalg.norm(G_pos, axis=0, keepdims=True)
        k_neg_list.append(-eigvals[neg_idx])  # > 0
        k_pos_list.append(eigvals[pos_idx])   # > 0
        G_neg_list.append(G_neg)
        G_pos_list.append(G_pos)

    # Assemble global boundary-value system A * c = rhs
    # Unknowns per layer l: [c_neg (ng1), c_pos (ng1)] => total size 2*ng1*n_lay
    # At top of layer l (tau = tau_top): I_l(top) = G_neg c_neg + G_pos (e_pos * c_pos) + B_l
    # At bot of layer l (tau = tau_bot): I_l(bot) = G_neg (e_neg * c_neg) + G_pos c_pos + B_l
    # where e_neg = exp(-k_neg * dtau_l), e_pos = exp(-k_pos * dtau_l)  (ALWAYS in (0, 1]!)
    N_tot = n_str * n_lay
    A = np.zeros((N_tot, N_tot), dtype=np.float64)
    rhs = np.zeros(N_tot, dtype=np.float64)

    # 1. TOA BC (ng1 rows): downwelling streams [ng1:] of layer 0 at top equal 0
    row = 0
    e0_pos = np.exp(-k_pos_list[0] * dtau[0])
    A[row:row + ng1, 0:ng1] = G_neg_list[0][ng1:, :]
    A[row:row + ng1, ng1:n_str] = G_pos_list[0][ng1:, :] * e0_pos[None, :]
    rhs[row:row + ng1] = -B_l[0]
    row += ng1

    # 2. Interface continuity between bottom of layer l and top of layer l+1 (n_str rows each)
    for l in range(n_lay - 1):
        c_l = l * n_str
        c_n = (l + 1) * n_str
        el_neg = np.exp(-k_neg_list[l] * dtau[l])
        en_pos = np.exp(-k_pos_list[l + 1] * dtau[l + 1])
        # I_l(bot) - I_{l+1}(top) = 0  =>  hom_l(bot) - hom_{l+1}(top) = B_{l+1} - B_l
        A[row:row + n_str, c_l:c_l + ng1] = G_neg_list[l] * el_neg[None, :]
        A[row:row + n_str, c_l + ng1:c_l + n_str] = G_pos_list[l]
        A[row:row + n_str, c_n:c_n + ng1] = -G_neg_list[l + 1]
        A[row:row + n_str, c_n + ng1:c_n + n_str] = -G_pos_list[l + 1] * en_pos[None, :]
        rhs[row:row + n_str] = B_l[l + 1] - B_l[l]
        row += n_str

    # 3. Surface Lambertian BC (ng1 rows) at bottom of last layer L-1:
    #    I_up(bot) - 2*(1-eps) * sum_k w_k * mu_k * I_dn(bot)_k = eps * B_surf
    L = n_lay - 1
    c_L = L * n_str
    eL_neg = np.exp(-k_neg_list[L] * dtau[L])
    rho = 1.0 - surface_eps
    w_mu_ref = 2.0 * rho * (w_pos * mu_pos)  # (ng1,)
    # Matrix R acting on full stream vector -> ng1 upwelling residual rows
    # R = [I_ng1, -1_ng1 @ w_mu_ref^T]
    R_op = np.zeros((ng1, n_str), dtype=np.float64)
    R_op[:, :ng1] = np.eye(ng1)
    R_op[:, ng1:] = -np.ones((ng1, 1)) * w_mu_ref[None, :]

    A[row:row + ng1, c_L:c_L + ng1] = (R_op @ G_neg_list[L]) * eL_neg[None, :]
    A[row:row + ng1, c_L + ng1:c_L + n_str] = R_op @ G_pos_list[L]
    # Since I = hom + B_L:  R_op @ hom + (1 - rho * 2*sum(w*mu)) * B_L = eps * B_surf
    rhs[row:row + ng1] = surface_eps * (surface_planck - B_l[L])
    row += ng1
    assert row == N_tot

    coeffs = linalg.solve(A, rhs)

    # Analytical post-processing (source-function integration!) for arbitrary mu_out:
    # Start at surface: I_up(tau_BOA, mu_out) = eps*B_surf + 2*(1-eps)*sum w_k*mu_k*I_dn(BOA)_k
    cL_neg = coeffs[c_L:c_L + ng1]
    cL_pos = coeffs[c_L + ng1:c_L + n_str]
    I_bot_all = G_neg_list[L] @ (eL_neg * cL_neg) + G_pos_list[L] @ cL_pos + B_l[L]
    I_dn_bot = I_bot_all[ng1:]
    I_up_toa = float(surface_eps * surface_planck + np.dot(w_mu_ref, I_dn_bot))

    # Propagate upward analytically layer by layer (top-down indexing: L -> 0)
    # In layer l, source function at mu_out is:
    #   S(tau, mu_out) = B_l + sum_k c_k^- h_k^- exp(-k_k^-(tau - tau_top))
    #                        + sum_k c_k^+ h_k^+ exp(-k_k^+(tau_bot - tau))
    # where h = 0.5 * sum_m chi_m P_m(mu_out) (sum_j w_j P_m(mu_j) g_j)
    # Integrate (1/mu_out) int_0^dtau S(t) exp(-t/mu_out) dt analytically (with removable singularity)!
    for l in range(n_lay - 1, -1, -1):
        dt = dtau[l]
        tr_out = np.exp(-dt / mu_out)
        cl = l * n_str
        c_neg = coeffs[cl:cl + ng1]
        c_pos = coeffs[cl + ng1:cl + n_str]

        # Project eigenvectors onto source function at mu_out
        proj = 0.5 * (P_out * chi_list[l]) @ (P_all * w_all[None, :])  # (n_str,)
        h_neg = proj @ G_neg_list[l]  # (ng1,)
        h_pos = proj @ G_pos_list[l]  # (ng1,)

        # Term 1 (B_l): B_l * (1 - exp(-dt/mu_out))
        int_val = B_l[l] * (1.0 - tr_out)

        # Term 2 (c_neg): (1/mu_out) int_0^dt exp(-(k_neg + 1/mu_out)*t) dt
        #                 = (1 - exp(-(k_neg + 1/mu_out)*dt)) / (1 + k_neg*mu_out)
        kn = k_neg_list[l]
        f_neg = (1.0 - np.exp(-(kn + 1.0 / mu_out) * dt)) / (1.0 + kn * mu_out)
        int_val += float(np.dot(c_neg * h_neg, f_neg))

        # Term 3 (c_pos): (1/mu_out) int_0^dt exp(-k_pos*(dt - t) - t/mu_out) dt
        #               = (exp(-k_pos*dt) - exp(-dt/mu_out)) / (1 - k_pos*mu_out)
        # Handle removable singularity when k_pos * mu_out -> 1!
        kp = k_pos_list[l]
        x = kp * mu_out
        diff = 1.0 - x
        small = np.abs(diff) < 1.0e-6
        f_pos = np.empty_like(kp)
        if np.any(~small):
            f_pos[~small] = (np.exp(-kp[~small] * dt) - tr_out) / diff[~small]
        if np.any(small):
            # (exp(-dt/mu * x) - exp(-dt/mu)) / (1 - x) = exp(-dt/mu) * (exp(u) - 1)/u * (dt/mu)
            u = (diff[small] * dt) / mu_out
            f_pos[small] = tr_out * (dt / mu_out) * np.where(np.abs(u) < 1e-12, 1.0, np.expm1(u) / u)
        int_val += float(np.dot(c_pos * h_pos, f_pos))

        I_up_toa = I_up_toa * tr_out + int_val

    return float(I_up_toa)


def _build_column_arrays(wl_um: float, cloud_scale: float, strat_kind: str = "standard", ng1: int = 8):
    """Build exact TOA->BOA Venus layer arrays matching _build_venus_column_inputs bit-for-bit."""
    dtau, w0, pm, lp_cm, b_surf_cm, _tg, _ta, atm, _ts, _wn = _build_venus_column_inputs(
        wl_um, cloud_scale, ng1=ng1, strat_kind=strat_kind, n_radii=30,
    )
    conv = 1.0e4 / (wl_um**2)  # W m^-2 sr^-1 (cm^-1)^-1 -> W m^-2 sr^-1 um^-1
    prof = _build_vertical_profile(dtau, w0, pm, 0.0)
    xk_eff_list = []
    g_arr = np.zeros(len(dtau), dtype=np.float64)
    for l in range(len(dtau)):
        if w0[l] <= 0.0:
            xk_eff_list.append(np.array([1.0], dtype=np.float64))
            g_arr[l] = 0.0
        else:
            xk = np.asarray(effective_scattering_phase_moments(prof, l), dtype=np.float64)
            xk_eff_list.append(xk)
            g_arr[l] = float(xk[1] / 3.0) if xk.size > 1 else 0.0
    return {
        "dtau": np.asarray(dtau, dtype=np.float64),
        "w0": np.asarray(w0, dtype=np.float64),
        "phase_moments": pm,
        "xk_eff_list": xk_eff_list,
        "g": g_arr,
        "lp_cm": np.asarray(lp_cm, dtype=np.float64),
        "b_surf_cm": float(b_surf_cm),
        "conv": conv,
        "z_mid_km": np.asarray(atm.layers.z_mid_km, dtype=np.float64)[::-1],
        "T_mid_k": np.asarray(atm.layers.t_mid_k, dtype=np.float64)[::-1],
    }


def _run_pair(wl_um: float, sc: float, e_deg: float, strat_kind: str = "standard", ng1: int = 8, dtau_max: float = 0.30) -> Dict[str, Any]:
    col = _build_column_arrays(wl_um, sc, strat_kind=strat_kind, ng1=ng1)
    mu_val = -float(np.cos(np.radians(e_deg)))

    def _ev_both(c_dict, eps_v: float) -> Tuple[float, float]:
        r_sp = solve_multilayer_thermal_exact_sparse(
            c_dict["dtau"], c_dict["w0"], c_dict["phase_moments"],
            c_dict["lp_cm"], c_dict["b_surf_cm"], eps_v,
            mu_toa=mu_val, ng1=ng1, nit=400, dtau_max=dtau_max,
        )
        i_sp = float(r_sp.toa_radiance[0] * c_dict["conv"])
        i_di = float(solve_disort_eigen_thermal(
            c_dict["dtau"], c_dict["w0"], c_dict["xk_eff_list"],
            c_dict["lp_cm"], c_dict["b_surf_cm"], eps_v,
            mu_toa_deg=e_deg, ng1=ng1,
        ) * c_dict["conv"])
        return i_sp, i_di

    i_sp, i_di = _ev_both(col, EPS_NOM)
    i_sp_ep, i_di_ep = _ev_both(col, EPS_NOM + 0.05)
    i_sp_em, i_di_em = _ev_both(col, EPS_NOM - 0.05)

    col_cp = _build_column_arrays(wl_um, sc * 1.05, strat_kind=strat_kind, ng1=ng1)
    col_cm = _build_column_arrays(wl_um, sc * 0.95, strat_kind=strat_kind, ng1=ng1)
    i_sp_cp, i_di_cp = _ev_both(col_cp, EPS_NOM)
    i_sp_cm, i_di_cm = _ev_both(col_cm, EPS_NOM)

    dlns = np.log(1.05) - np.log(0.95)
    je_sp = (np.log(i_sp_ep) - np.log(i_sp_em)) / 0.10
    je_di = (np.log(i_di_ep) - np.log(i_di_em)) / 0.10
    jc_sp = (np.log(i_sp_cp) - np.log(i_sp_cm)) / dlns
    jc_di = (np.log(i_di_cp) - np.log(i_di_cm)) / dlns

    return {
        "wavelength_um": wl_um,
        "cloud_scale": sc,
        "emission_angle_deg": e_deg,
        "stratification": strat_kind,
        "ng1": ng1,
        "dtau_max": dtau_max,
        "I_sparse_um": i_sp,
        "I_eigen_disort_um": i_di,
        "rel_diff_I_pct": float(100.0 * (i_sp - i_di) / i_di),
        "dlnI_deps_sparse": float(je_sp),
        "dlnI_deps_eigen_disort": float(je_di),
        "rel_diff_Jeps_pct": float(100.0 * (je_sp - je_di) / je_di) if abs(je_di) > 1e-12 else 0.0,
        "dlnI_dlns_sparse": float(jc_sp),
        "dlnI_dlns_eigen_disort": float(jc_di),
        "rel_diff_Jc_pct": float(100.0 * (jc_sp - jc_di) / jc_di) if abs(jc_di) > 1e-12 else 0.0,
        "tradeoff_abs_sparse": float(abs(jc_sp / je_sp)) if abs(je_sp) > 1e-12 else None,
        "tradeoff_abs_eigen_disort": float(abs(jc_di / je_di)) if abs(je_di) > 1e-12 else None,
    }


# =============================================================================
# 2. WORKERS FOR sigma_c, MATCHED SCATTER, AND s_0 SENSITIVITY
# =============================================================================
def _eval_cal_val_on_surrogates(
    surrogates: List[FootprintSurrogateModel],
    supp_G: np.ndarray,
    supp_alts: np.ndarray,
    dist_all: np.ndarray,
    supp_idx: np.ndarray,
    eps_prior: float,
    prior_sigma_c: float,
    gen_cloud_sigma: float,
    gen_prior_noise_c: float,
    ner_floor: float,
    rel_err: float,
    l_corr_km: float,
    r_per_delta: int,
    deltas: Tuple[float, ...],
    seed_base: int,
    cal_ab: Tuple[float, float, np.ndarray] | None = None,
) -> Dict[str, Any]:
    """Run synthetic cal/val ensemble with explicit control of BOTH S_a (prior_sigma_c) and noise generators."""
    n_supp = len(supp_G)
    d_list, b_list, se_list, sres_list = [], [], [], []
    cov_flags, biases, widths = [], [], []
    for gi, dt in enumerate(deltas):
        cf = generate_spatially_correlated_cloud_fields(
            dist_all, r_per_delta, l_corr_km, gen_cloud_sigma, seed=seed_base + gi * 1000
        )[supp_idx, :]
        for r in range(r_per_delta):
            rng = np.random.default_rng(seed_base + 50000 + gi * 1000 + r)
            eps_ret = np.zeros(n_supp, dtype=np.float64)
            for i in range(n_supp):
                et = float(0.80 + dt) if supp_G[i] > 0.5 else 0.80
                cm = float(np.clip(CLOUD_BASE_PERTURBATION + cf[i, r], 0.80, 1.30))
                yc = surrogates[i].evaluate_nature(et, cm)
                ym = yc + rng.normal(0.0, np.maximum(ner_floor, rel_err * np.abs(yc)))
                if gen_prior_noise_c > 0.0:
                    mu_c = float(np.log(cm) + rng.normal(0.0, gen_prior_noise_c))
                else:
                    mu_c = 0.0
                cfg = RetrievalConfig(
                    prior_state=RetrievalState(emissivity=eps_prior, ln_cloud_scale=mu_c),
                    prior_emissivity_std=0.20,
                    prior_ln_cloud_std=prior_sigma_c,
                    ner_floor=ner_floor,
                    relative_radiometric_err=rel_err,
                    max_iterations=5,
                    initial_gamma=1.0,
                    convergence_step_tol=0.01,
                    convergence_cost_tol=0.01,
                )

                class _Ev:
                    def __init__(self, s):
                        self.s = s
                    def evaluate(self, st: RetrievalState) -> np.ndarray:
                        return self.s.evaluate_nominal(st)

                eps_ret[i] = float(solve_optimal_estimation(_Ev(surrogates[i]), ym, cfg).retrieved_state.emissivity)
            a_r, b_r, bz_r, se_r, _ = fit_elevation_adjusted_ols(eps_ret, supp_G, supp_alts)
            pred = a_r + b_r * supp_G + bz_r * supp_alts
            sres_list.append(float(np.std(eps_ret - pred, ddof=3)))
            d_list.append(dt)
            b_list.append(b_r)
            se_list.append(se_r)
            if cal_ab is not None:
                a0, b0, cov0 = cal_ab
                dc = (b_r - a0) / b0
                sd = float(np.sqrt(compute_delta_method_variance(b_r, se_r**2, a0, b0, cov0)))
                cov_flags.append((dc - 1.96 * sd <= dt) and (dt <= dc + 1.96 * sd))
                biases.append(dc - dt)
                widths.append(2.0 * 1.96 * sd)

    d_arr = np.array(d_list, dtype=np.float64)
    b_arr = np.array(b_list, dtype=np.float64)
    X = np.column_stack([np.ones_like(d_arr), d_arr])
    ab, _, _, _ = np.linalg.lstsq(X, b_arr, rcond=None)
    res = b_arr - X @ ab
    s2 = float(np.sum(res**2) / (len(b_arr) - 2))
    cov_ab = s2 * np.linalg.inv(X.T @ X)
    out = {
        "n_datasets": int(len(b_arr)),
        "a_hat": float(ab[0]),
        "se_a_hat": float(np.sqrt(cov_ab[0, 0])),
        "b_hat": float(ab[1]),
        "se_b_hat": float(np.sqrt(cov_ab[1, 1])),
        "cov_ab": cov_ab.tolist(),
        "attenuation_pct": float(100.0 * (1.0 - ab[1])),
        "median_residual_sd": float(np.median(sres_list)),
    }
    if cal_ab is not None:
        out["coverage_95_pct"] = float(100.0 * np.mean(cov_flags))
        out["median_bias"] = float(np.median(biases))
        out["median_ci_width"] = float(np.median(widths))
    return out


_G_S0_ATM = None
_G_S0_AER = None
_G_S0_BEZ = None


def _init_s0_worker():
    global _G_S0_ATM, _G_S0_AER, _G_S0_BEZ
    enable_exact_sparse_solver(min_nit=50)
    _G_S0_ATM = build_venus_atmosphere()
    _G_S0_BEZ = Bezard2011ContinuumModel()
    pw = SulfuricAcidRefractiveIndex.from_palmer_williams_1975()
    lut = generate_aerosol_lookup_table(
        wavenumbers_cm_inv=np.linspace(8000.0, 10000.0, 11),
        refractive_index=pw,
        modes=[ModalSizeDistribution.mode_1(), ModalSizeDistribution.mode_2(), ModalSizeDistribution.mode_3()],
        n_radii=30,
        n_moments=8,
    )
    _G_S0_AER = VenusAerosolModel(lookup_table=lut)


def _s0_surr_worker(item):
    task, unit, z_km, s0_val = item
    ch_waves = np.array(task["channels_1.02um"], dtype=np.float64)
    ch_wns = 10000.0 / ch_waves
    geom = VIRTISPixelGeometry(
        latitude_deg=task["lat"],
        longitude_deg=task["lon"],
        incidence_angle_deg=task["incidence_angle"],
        emission_angle_deg=task["emission_angle"],
        phase_angle_deg=task["phase_angle"],
        surface_elevation_m=task["virtis_elevation_m"],
    )
    gas_tau = compute_continuum_optical_depth(_G_S0_ATM.layers, ch_wns, model=_G_S0_BEZ)
    t_surf_nat = NOMINAL_SURFACE_TEMP_K + LAPSE_RATE_PERTURBATION_K_PER_KM * z_km
    gas_tau_nat = gas_tau * (CONTINUUM_BASE_PERTURBATION + CONTINUUM_ALT_SLOPE_PER_KM * z_km)
    fc_nom = VenusNightsideForwardConfig(
        atmosphere=_G_S0_ATM, aerosol_model=ScaledAerosolModel(_G_S0_AER, s0_val),
        surface_emissivity=0.80, surface_temperature_k=NOMINAL_SURFACE_TEMP_K,
        emission_angle_deg=task["emission_angle"], ng1=4, nit=100, dtau_max=0.30,
    )
    w_nom = VIRTISForwardModelWrapper(VenusNightsideForwardModel(fc_nom), ch_waves, geometry=geom, gas_optical_depth=gas_tau)

    def nat_builder(cloud_mult: float):
        fc_nat = VenusNightsideForwardConfig(
            atmosphere=_G_S0_ATM, aerosol_model=ScaledAerosolModel(_G_S0_AER, s0_val * cloud_mult),
            surface_emissivity=0.80, surface_temperature_k=t_surf_nat,
            emission_angle_deg=task["emission_angle"], ng1=4, nit=100, dtau_max=0.30,
        )
        return VIRTISForwardModelWrapper(VenusNightsideForwardModel(fc_nat), ch_waves, geometry=geom, gas_optical_depth=gas_tau_nat)

    return FootprintSurrogateModel(w_nom, nat_builder, ch_waves, z_km, unit)


# =============================================================================
# 3. CONLEY HAC VS OLS / HC3 / PSD KERNELS / N_eff / CR1 DIAGNOSTIC
# =============================================================================
def _dutilleul_clifford(x: np.ndarray, y: np.ndarray, dist_km: np.ndarray, n_bins: int = 12) -> Tuple[float, float]:
    """Approximate Dutilleul (1993) and Clifford et al. (1989) N_eff using spatial lag bins."""
    n = len(x)
    xz = (x - np.mean(x)) / max(np.std(x), 1e-12)
    yz = (y - np.mean(y)) / max(np.std(y), 1e-12)
    d_max = float(np.percentile(dist_km, 90))
    edges = np.linspace(0.0, d_max, n_bins + 1)
    # Use upper-triangle pairs
    iu, ju = np.triu_indices(n, k=1)
    du = dist_km[iu, ju]
    prod = xz[iu] * xz[ju]
    prody = yz[iu] * yz[ju]
    C_x = np.eye(n)
    C_y = np.eye(n)
    for b in range(n_bins):
        m = (du >= edges[b]) & (du < edges[b + 1])
        if np.sum(m) >= 5:
            rx = float(np.clip(np.mean(prod[m]), -0.95, 0.95))
            ry = float(np.clip(np.mean(prody[m]), -0.95, 0.95))
            C_x[iu[m], ju[m]] = C_x[ju[m], iu[m]] = rx
            C_y[iu[m], ju[m]] = C_y[ju[m], iu[m]] = ry
    # Clifford: N_eff = 1 + n^2 / trace(C_x @ C_y) * ... exact formula:
    # var(r) = trace(C_x C_y) / n^2 => N_eff_cliff = 1 + n^2 / trace(C_x C_y)
    # Better standard form: M = n - 1, Dutilleul uses centered matrix H = I - 11'/n
    tr_xy = float(np.sum(C_x * C_y))
    n_eff_cliff = float(np.clip(1.0 + (n**2) / max(tr_xy, 1.0), 3.0, float(n)))
    H = np.eye(n) - np.ones((n, n)) / n
    HCx = H @ C_x @ H
    HCy = H @ C_y @ H
    num = float(np.trace(HCx) * np.trace(HCy))
    den = float(np.sum(HCx * HCy))
    n_eff_dut = float(np.clip(1.0 + num / max(den, 1.0e-12), 3.0, float(n)))
    return n_eff_dut, n_eff_cliff


def _hac_suite(
    name: str,
    X: np.ndarray,
    y: np.ndarray,
    g_col: int,
    dist_km: np.ndarray,
    cluster_ids: np.ndarray | None,
    a_hat: float,
    b_hat: float,
    cov_ab: np.ndarray,
    G_vec: np.ndarray,
) -> Dict[str, Any]:
    n, p = X.shape
    df = max(n - p, 1)
    beta, _, _, _ = np.linalg.lstsq(X, y, rcond=None)
    resid = y - X @ beta
    s_sq = float(np.sum(resid**2) / df)
    inv_XtX = np.linalg.pinv(X.T @ X)
    b_val = float(beta[g_col])
    d_corr = float((b_val - a_hat) / b_hat)

    def _entry(se_b: float) -> Dict[str, Any]:
        var_dc = compute_delta_method_variance(b_val, se_b**2, a_hat, b_hat, cov_ab)
        se_dc = float(np.sqrt(var_dc))
        z = b_val / se_b if se_b > 0 else 0.0
        pv = float(2.0 * stats.norm.sf(abs(z)))
        return {"se_B": float(se_b), "se_delta_corr": se_dc, "p_two_sided": pv}

    def _kernel_se(K: np.ndarray, floor_psd: bool = False) -> Tuple[Dict[str, Any], float, float]:
        evals_k = np.linalg.eigvalsh(0.5 * (K + K.T))
        min_ev_k = float(evals_k[0])
        if floor_psd and min_ev_k < 0.0:
            ev, V = np.linalg.eigh(0.5 * (K + K.T))
            K_use = (V * np.maximum(ev, 0.0)[None, :]) @ V.T
        else:
            K_use = K
        Xr = X * resid[:, None]
        Omega = Xr.T @ (K_use @ Xr)
        min_ev_om = float(np.linalg.eigvalsh(0.5 * (Omega + Omega.T))[0])
        cov = inv_XtX @ Omega @ inv_XtX
        se_b = float(np.sqrt(max(cov[g_col, g_col], 1.0e-16)))
        return _entry(se_b), min_ev_k, min_ev_om

    # OLS
    se_ols = float(np.sqrt(max(s_sq * inv_XtX[g_col, g_col], 1.0e-16)))
    # HC3
    h_diag = np.clip(np.sum((X @ inv_XtX) * X, axis=1), 0.0, 0.9999)
    r_hc3 = resid / (1.0 - h_diag)
    Xr3 = X * r_hc3[:, None]
    cov_hc3 = inv_XtX @ (Xr3.T @ Xr3) @ inv_XtX
    se_hc3 = float(np.sqrt(max(cov_hc3[g_col, g_col], 1.0e-16)))

    res_out: Dict[str, Any] = {
        "n": int(n),
        "p": int(p),
        "raw_B": b_val,
        "delta_corr": d_corr,
        "residual_sd": float(np.sqrt(s_sq)),
        "OLS": _entry(se_ols),
        "HC3": _entry(se_hc3),
        "exp_conley": {},
    }
    for L in (50.0, 100.0, 150.0, 200.0, 300.0):
        K_exp = np.exp(-dist_km / L)
        ent, mk, mo = _kernel_se(K_exp, floor_psd=False)
        ent["min_eig_K"] = mk
        ent["min_eig_Omega"] = mo
        res_out["exp_conley"][f"L_{int(L)}km"] = ent

    # 2D Gaussian PSD kernel (exp(-(d/L)^2))
    K_gauss = np.exp(-((dist_km / 100.0) ** 2))
    ent_g, mk_g, mo_g = _kernel_se(K_gauss, floor_psd=False)
    ent_g["min_eig_K"] = mk_g
    ent_g["min_eig_Omega"] = mo_g
    res_out["gaussian_100km"] = ent_g

    # Eigenvalue-floored exponential Conley (L = 100 km)
    K_exp100 = np.exp(-dist_km / 100.0)
    ent_f, mk_f, mo_f = _kernel_se(K_exp100, floor_psd=True)
    ent_f["min_eig_K_raw"] = mk_f
    ent_f["min_eig_Omega"] = mo_f
    res_out["exp_100km_eig_floored"] = ent_f

    # Bartlett linear cutoff max(0, 1 - d/L)
    res_out["bartlett"] = {}
    for L in (100.0, 200.0):
        K_b = np.maximum(0.0, 1.0 - dist_km / L)
        ent_b, mk_b, mo_b = _kernel_se(K_b, floor_psd=False)
        ent_b["min_eig_K"] = mk_b
        ent_b["min_eig_Omega"] = mo_b
        res_out["bartlett"][f"L_{int(L)}km"] = ent_b

    # Dutilleul & Clifford N_eff-adjusted OLS SE
    n_dut, n_cliff = _dutilleul_clifford(G_vec, resid, dist_km)
    res_out["n_eff_dutilleul"] = n_dut
    res_out["n_eff_clifford"] = n_cliff
    res_out["OLS_dutilleul_neff"] = _entry(se_ols * float(np.sqrt(n / n_dut)))
    res_out["OLS_clifford_neff"] = _entry(se_ols * float(np.sqrt(n / n_cliff)))

    # CR1 orbit-clustered SE
    if cluster_ids is not None:
        u_cl = np.unique(cluster_ids)
        K_cl = len(u_cl)
        meat = np.zeros((p, p), dtype=np.float64)
        for ck in u_cl:
            mk = cluster_ids == ck
            s_k = np.sum(X[mk] * resid[mk, None], axis=0)
            meat += np.outer(s_k, s_k)
        scale = (K_cl / max(K_cl - 1, 1)) * ((n - 1) / max(n - p, 1))
        cov_cl = scale * (inv_XtX @ meat @ inv_XtX)
        se_cl = float(np.sqrt(max(cov_cl[g_col, g_col], 1.0e-16)))
        ent_cl = _entry(se_cl)
        ent_cl["n_clusters"] = int(K_cl)
        res_out["CR1_orbit"] = ent_cl

    # Also compute explicit diagnostic explaining why SE_HAC < SE_OLS (sum of off-diagonal cross terms!)
    # Compare variance ratio Var_HAC / Var_OLS for g_col
    h_w = (inv_XtX @ X.T)[g_col, :]  # linear weight vector for beta[g_col]: b = h_w @ y
    diag_term = float(np.sum((h_w * resid) ** 2))
    K_e100 = np.exp(-dist_km / 100.0)
    off_mask = ~np.eye(n, dtype=bool)
    off_term = float(np.sum((np.outer(h_w * resid, h_w * resid) * K_e100)[off_mask]))
    res_out["hac100_decomposition"] = {
        "diag_hc0_var": diag_term,
        "offdiag_spatial_var": off_term,
        "total_hac_var": diag_term + off_term,
        "ols_var": float(se_ols**2),
        "ratio_se_hac_over_ols": float(np.sqrt(max(diag_term + off_term, 0.0)) / se_ols),
        "ratio_hc0_over_ols": float(np.sqrt(diag_term) / se_ols),
    }
    return res_out


def _build_fe_design(orbits: np.ndarray, G: np.ndarray, alts: np.ndarray) -> Tuple[np.ndarray, int, np.ndarray]:
    u_orbs = [o for o in ORBITS_10 if np.any(orbits == o)]
    dummies = np.column_stack([(orbits == o).astype(np.float64) for o in u_orbs])
    X = np.column_stack([dummies, G, alts])
    g_col = len(u_orbs)
    cid = np.array([u_orbs.index(o) for o in orbits], dtype=np.int64)
    return X, g_col, cid


def _mc_job_worker(args: Tuple) -> Tuple[str, Dict[str, Any]]:
    tag, surr_list, supp_G, supp_alts, dist_all_3, idx3, eps_prior, prior_sigma_c, gen_cloud_sigma, gen_prior_noise_c, ner_floor, rel_err, l_corr_km, r_per_delta, deltas, seed_base, cal_ab = args
    return tag, _eval_cal_val_on_surrogates(
        surr_list, supp_G, supp_alts, dist_all_3, idx3, eps_prior,
        prior_sigma_c=prior_sigma_c, gen_cloud_sigma=gen_cloud_sigma, gen_prior_noise_c=gen_prior_noise_c,
        ner_floor=ner_floor, rel_err=rel_err, l_corr_km=l_corr_km,
        r_per_delta=r_per_delta, deltas=deltas, seed_base=seed_base, cal_ab=cal_ab,
    )


def main() -> int:
    t0 = time.perf_counter()
    enable_exact_sparse_solver(min_nit=50)
    RUNS_DIR.mkdir(parents=True, exist_ok=True)

    print("=" * 84)
    print("FINAL HIGH-ROI SCIENCE & STATISTICS SANITY CHECKS")
    print("=" * 84)

    # ------------------------------------------------------------------
    # SECTION 1: Independent Stamnes (1988) Eigen-DISORT Cross-Code Check
    # ------------------------------------------------------------------
    print("\n[1] Standalone Stamnes et al. (1988) Eigen-DISORT vs. Sparse Direct LU (ng1=8)...")
    ext_solvers = {}
    for mod in ("pyarts", "disort", "pydisort", "pysdisort", "libRadtran", "sasktran2"):
        try:
            __import__(mod)
            ext_solvers[mod] = True
        except ImportError:
            ext_solvers[mod] = False

    disort_cases = []
    for e_deg in (2.0, 28.0, 50.0):
        res = _run_pair(1.02, S0_OP, e_deg, strat_kind="standard", ng1=8, dtau_max=0.30)
        disort_cases.append(res)
        print(f"  1.02um s={S0_OP:.4f} e={e_deg:4.1f}° (3-mode): I_sp={res['I_sparse_um']:.6f}, I_di={res['I_eigen_disort_um']:.6f} ({res['rel_diff_I_pct']:+.4f}%) | dJeps={res['rel_diff_Jeps_pct']:+.3f}%, dJc={res['rel_diff_Jc_pct']:+.3f}%")

    # Also test 1.02 um at ultra-fine dtau_max=0.05 to verify splitting residual disappears
    res_fine = _run_pair(1.02, S0_OP, 28.0, strat_kind="standard", ng1=8, dtau_max=0.05)
    disort_cases.append(res_fine)
    print(f"  1.02um s={S0_OP:.4f} e=28.0° (dt=0.05): I_sp={res_fine['I_sparse_um']:.6f}, I_di={res_fine['I_eigen_disort_um']:.6f} ({res_fine['rel_diff_I_pct']:+.4f}%)")

    for st_k in ("standard", "haus2014"):
        res = _run_pair(1.74, 0.50, 28.0, strat_kind=st_k, ng1=8, dtau_max=0.30)
        disort_cases.append(res)
        print(f"  1.74um s=0.5000 e=28.0° ({st_k:8s}): I_sp={res['I_sparse_um']:.6f}, I_di={res['I_eigen_disort_um']:.6f} ({res['rel_diff_I_pct']:+.4f}%) | dJeps={res['rel_diff_Jeps_pct']:+.3f}%, dJc={res['rel_diff_Jc_pct']:+.3f}%")

    # 1.74 um fine dtau_max=0.05
    res_174_fine = _run_pair(1.74, 0.50, 28.0, strat_kind="standard", ng1=8, dtau_max=0.05)
    disort_cases.append(res_174_fine)
    print(f"  1.74um s=0.5000 e=28.0° (dt=0.05): I_sp={res_174_fine['I_sparse_um']:.6f}, I_di={res_174_fine['I_eigen_disort_um']:.6f} ({res_174_fine['rel_diff_I_pct']:+.4f}%)")

    # Isothermal slabs: pure absorption (w0=0) and conservative scattering (w0=0.9999)
    slab_checks = {}
    for label, tau_tot, w0_val, eps_v, g_val, dt_m in [
        ("pure_abs_eps1.0", 10.0, 0.0, 1.0, 0.0, 0.30),
        ("pure_abs_eps0.5", 10.0, 0.0, 0.5, 0.0, 0.30),
        ("cons_w0_0.9999_dt0.30", 22.4, 0.9999, 1.0, 0.70, 0.30),
        ("cons_w0_0.9999_dt0.05", 22.4, 0.9999, 1.0, 0.70, 0.05),
    ]:
        n_lay = 20
        dt_arr = np.full(n_lay, tau_tot / n_lay)
        w0_arr = np.full(n_lay, w0_val)
        pm_list = [np.array([(2 * l + 1) * (g_val ** l) for l in range(16)], dtype=np.float64) if w0_val > 0 else np.array([1.0]) for _ in range(n_lay)]
        B_val = 1.0
        lp_arr = np.full(n_lay, B_val)
        r_sp = solve_multilayer_thermal_exact_sparse(dt_arr, w0_arr, pm_list, lp_arr, B_val, eps_v, mu_toa=-np.cos(np.radians(28.0)), ng1=8, nit=400, dtau_max=dt_m)
        i_sp = float(r_sp.toa_radiance[0])
        i_di = solve_disort_eigen_thermal(dt_arr, w0_arr, pm_list, lp_arr, B_val, eps_v, mu_toa_deg=28.0, ng1=8)
        slab_checks[label] = {
            "I_sparse": i_sp, "I_eigen_disort": i_di,
            "rel_diff_pct": float(100.0 * (i_sp - i_di) / i_di),
        }
        print(f"  Slab {label:22s}: I_sp={i_sp:.8f}, I_di={i_di:.8f} ({slab_checks[label]['rel_diff_pct']:+.5f}%)")

    # Export exact layer-profile CSV for local PyARTS cross-check
    c102 = _build_column_arrays(1.02, S0_OP, strat_kind="standard", ng1=8)
    c174 = _build_column_arrays(1.74, 0.50, strat_kind="standard", ng1=8)
    with open(OUT_CSV, "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["z_km", "T_k", "dtau_102", "w0_102", "g_102", "dtau_174", "w0_174", "g_174"])
        for i in range(len(c102["z_mid_km"])):
            w.writerow([
                f"{c102['z_mid_km'][i]:.4f}", f"{c102['T_mid_k'][i]:.4f}",
                f"{c102['dtau'][i]:.8e}", f"{c102['w0'][i]:.8f}", f"{c102['g'][i]:.6f}",
                f"{c174['dtau'][i]:.8e}", f"{c174['w0'][i]:.8f}", f"{c174['g'][i]:.6f}",
            ])
    print(f"  Exported {OUT_CSV.relative_to(REPO_ROOT)} ({len(c102['z_mid_km'])} layers)")

    # ------------------------------------------------------------------
    # SECTION 2: sigma_c Consistency, Matched Scatter & s_0 Sensitivity
    # ------------------------------------------------------------------
    print("\n[2] sigma_c Consistency, Matched Residual Scatter & s_0 Sensitivity...")
    d420 = np.load(RUNS_DIR / "t420_multi_window_mosaic_data.npz", allow_pickle=True)
    d470 = np.load(RUNS_DIR / "t470_monte_carlo_data.npz", allow_pickle=True)
    d560 = np.load(RUNS_DIR / "t560_ten_cube_expansion_data.npz", allow_pickle=True)
    s500 = json.loads((RUNS_DIR / "t500_route_a_summary.json").read_text(encoding="utf-8"))
    with open(RUNS_DIR / "t470_surrogates_1.02um.pkl", "rb") as f:
        surr_nom = pickle.load(f)

    idx3 = d470["support_indices"]
    supp_alts = d470["support_alts_km"]
    supp_G = (d470["support_units"] == "Regional Volcanic Plains").astype(float)
    dist_all_3 = compute_pairwise_distances(d420["latitudes"], d420["longitudes"])

    sigma_c_audit = {
        "obs_unsequential_1.02um_t420": {"prior_ln_cloud_std": 0.50, "mu_c": 0.0, "prior_eps_std": 0.20, "ner_floor": 1e-3, "rel_err": 0.10},
        "route_a_Rcal800_t500": {"prior_ln_cloud_std": float(SIGMA_CLOUD_PRIOR_ATM), "mu_c_noise_sd": float(SIGMA_CLOUD_PRIOR_ATM), "CLOUD_SIGMA_field_gen": float(CLOUD_SIGMA), "prior_eps_std": 0.20, "ner_floor": 1e-3, "rel_err": 0.10},
        "table3_sigma_cloud_sweep_ref_audit": "Changes BOTH prior_ln_cloud_std=sigma_cloud AND mu_c noise N(0, sigma_cloud); leaves spatial cloud-field generator fixed at CLOUD_SIGMA=0.06.",
    }

    # 2a-2c: Run all independent cal ensembles in parallel across 4 vCPUs (~2 min total)
    deltas_4 = (-0.06, 0.00, 0.03, 0.06)
    cal_files_3 = [VIRTIS_DIR / f"{c}.CAL" for c in ORBITS_3]
    import rasterio
    with rasterio.open(DEFAULT_MAGELLAN_TIF) as src:
        tasks_3 = extract_multi_window_tasks_from_cubes(cal_files_3, src, src.read(1))
    supp_tasks = [tasks_3[int(i)] for i in idx3]
    supp_units = d470["support_units"]

    s0_surrs = {S0_OP: surr_nom}
    for s0_v in (0.25, 0.40):
        items = [(supp_tasks[i], str(supp_units[i]), float(supp_alts[i]), s0_v) for i in range(len(idx3))]
        with mp.Pool(processes=min(4, os.cpu_count() or 1), initializer=_init_s0_worker) as pool:
            s0_surrs[s0_v] = pool.map(_s0_surr_worker, items, chunksize=4)

    cal_jobs = [
        ("sc050_unseq_cal", surr_nom, supp_G, supp_alts, dist_all_3, idx3, 0.85, 0.50, CLOUD_SIGMA, 0.0, 1e-3, 0.10, 300.0, 50, deltas_4, 910000, None),
        ("sc050_noisy_cal", surr_nom, supp_G, supp_alts, dist_all_3, idx3, 0.85, 0.50, CLOUD_SIGMA, 0.08, 1e-3, 0.10, 300.0, 50, deltas_4, 930000, None),
        ("match_cal", surr_nom, supp_G, supp_alts, dist_all_3, idx3, 0.85, 0.08, 0.015, 0.02, 2.5e-4, 0.025, 300.0, 50, deltas_4, 940000, None),
        ("match_0.18x_cal", surr_nom, supp_G, supp_alts, dist_all_3, idx3, 0.85, 0.08, 0.0108, 0.0144, 1.8e-4, 0.018, 300.0, 50, deltas_4, 945000, None),
        ("s0_0.2500", s0_surrs[0.25], supp_G, supp_alts, dist_all_3, idx3, 0.85, 0.08, CLOUD_SIGMA, 0.08, 1e-3, 0.10, 300.0, 50, deltas_4, 960025, None),
        ("s0_0.3254", s0_surrs[S0_OP], supp_G, supp_alts, dist_all_3, idx3, 0.85, 0.08, CLOUD_SIGMA, 0.08, 1e-3, 0.10, 300.0, 50, deltas_4, 960032, None),
        ("s0_0.4000", s0_surrs[0.40], supp_G, supp_alts, dist_all_3, idx3, 0.85, 0.08, CLOUD_SIGMA, 0.08, 1e-3, 0.10, 300.0, 50, deltas_4, 960040, None),
    ]
    with mp.Pool(processes=min(4, os.cpu_count() or 1)) as pool:
        cal_out = dict(pool.map(_mc_job_worker, cal_jobs))

    cal_sc050_unseq = cal_out["sc050_unseq_cal"]
    cal_sc050_noisy = cal_out["sc050_noisy_cal"]
    cal_match = cal_out["match_cal"]
    cal_match_018 = cal_out["match_0.18x_cal"]
    s0_sens = {k: cal_out[k] for k in ("s0_0.2500", "s0_0.3254", "s0_0.4000")}

    val_jobs = [
        ("sc050_unseq_val", surr_nom, supp_G, supp_alts, dist_all_3, idx3, 0.85, 0.50, CLOUD_SIGMA, 0.0, 1e-3, 0.10, 300.0, 50, deltas_4, 920000, (cal_sc050_unseq["a_hat"], cal_sc050_unseq["b_hat"], np.array(cal_sc050_unseq["cov_ab"]))),
        ("match_val", surr_nom, supp_G, supp_alts, dist_all_3, idx3, 0.85, 0.08, 0.015, 0.02, 2.5e-4, 0.025, 300.0, 50, deltas_4, 950000, (cal_match["a_hat"], cal_match["b_hat"], np.array(cal_match["cov_ab"]))),
        ("match_0.18x_val", surr_nom, supp_G, supp_alts, dist_all_3, idx3, 0.85, 0.08, 0.0108, 0.0144, 1.8e-4, 0.018, 300.0, 50, deltas_4, 955000, (cal_match_018["a_hat"], cal_match_018["b_hat"], np.array(cal_match_018["cov_ab"]))),
    ]
    with mp.Pool(processes=min(3, os.cpu_count() or 1)) as pool:
        val_out = dict(pool.map(_mc_job_worker, val_jobs))

    val_sc050_unseq = val_out["sc050_unseq_val"]
    val_match = val_out["match_val"]
    val_match_018 = val_out["match_0.18x_val"]

    print(f"  sigma_c=0.50 (unseq mu_c=0): cal b={cal_sc050_unseq['b_hat']:.4f}±{cal_sc050_unseq['se_b_hat']:.4f}, atten={cal_sc050_unseq['attenuation_pct']:.1f}%, s_res={cal_sc050_unseq['median_residual_sd']:.4f} | val cov={val_sc050_unseq['coverage_95_pct']:.1f}%, width={val_sc050_unseq['median_ci_width']:.4f}")
    print(f"  sigma_c=0.50 (mu_c N(0,0.08)): cal b={cal_sc050_noisy['b_hat']:.4f}±{cal_sc050_noisy['se_b_hat']:.4f}, atten={cal_sc050_noisy['attenuation_pct']:.1f}%, s_res={cal_sc050_noisy['median_residual_sd']:.4f}")
    print(f"  Matched scatter (0.25x noise): s_res={cal_match['median_residual_sd']:.4f}, cal b={cal_match['b_hat']:.4f}±{cal_match['se_b_hat']:.4f} | val cov={val_match['coverage_95_pct']:.1f}%, width={val_match['median_ci_width']:.4f}, bias={val_match['median_bias']:+.4f}")
    print(f"  Matched scatter (0.18x noise): s_res={cal_match_018['median_residual_sd']:.4f}, cal b={cal_match_018['b_hat']:.4f}±{cal_match_018['se_b_hat']:.4f} | val cov={val_match_018['coverage_95_pct']:.1f}%, width={val_match_018['median_ci_width']:.4f}, bias={val_match_018['median_bias']:+.4f}")
    for k_s, r_s in s0_sens.items():
        print(f"  {k_s}: a={r_s['a_hat']:+.5f}, b={r_s['b_hat']:.4f}±{r_s['se_b_hat']:.4f}, atten={r_s['attenuation_pct']:.1f}%, s_res={r_s['median_residual_sd']:.4f}")

    # Seed provenance of Table 3's three nominal rows
    ref_audit = json.loads((RUNS_DIR / "referee_response_audit.json").read_text(encoding="utf-8"))
    nom_seed_reconciliation = {
        "t500_R800_nominal": {"a_hat": s500["calibration"]["a_hat"], "b_hat": s500["calibration"]["b_hat"], "se_b": s500["calibration"]["se_b_hat"], "seed_scheme": "100000 + grid_idx*1000 (R_cal=800, 8 nodes)"},
        "table3_eps_prior_0.85_R200": next(r for r in ref_audit["sensitivity_sweep_b_hat"] if r["name"] == "eps_prior_0.85") | {"seed_base": 830000},
        "table3_L_corr_300km_R200": next(r for r in ref_audit["sensitivity_sweep_b_hat"] if r["name"] == "L_corr_300km") | {"seed_base": 880000},
        "z_diff_0.453_vs_0.409": float((0.4533 - 0.4092) / np.sqrt(0.0400**2 + 0.0409**2)),
        "note": "Identical model settings; 0.453 vs 0.409 differs by 0.77 sigma due to independent R=200 Monte Carlo seeds (830000 vs 880000).",
    }

    # ------------------------------------------------------------------
    # SECTION 3: Conley HAC vs OLS SE Diagnostic (PSD & Kernel Checks)
    # ------------------------------------------------------------------
    print("\n[3] Conley HAC vs. OLS / HC3 / PSD Kernels / N_eff / CR1 Diagnostics...")
    a_hat = float(s500["calibration"]["a_hat"])
    b_hat = float(s500["calibration"]["b_hat"])
    cov_ab = np.array(s500["calibration"]["cov_ab"], dtype=np.float64)

    orbs3 = d420["orbit_ids"][idx3]
    lats3 = d420["latitudes"][idx3]
    lons3 = d420["longitudes"][idx3]
    eps3 = d420["emissivity_102"][idx3]
    dist3 = compute_pairwise_distances(lats3, lons3)

    orbs10 = d560["supp_orbits"]
    lats10 = d560["supp_lats"]
    lons10 = d560["supp_lons"]
    alts10 = d560["supp_alts"]
    eps10 = d560["supp_eps"]
    G10 = d560["supp_G"]
    dist10 = compute_pairwise_distances(lats10, lons10)

    m8 = ~np.isin(orbs10, OUTLIER_ORBITS)
    dist8 = dist10[np.ix_(m8, m8)]

    X3_pool = np.column_stack([np.ones(len(eps3)), supp_G, supp_alts])
    X3_fe, gc3, cid3 = _build_fe_design(orbs3, supp_G, supp_alts)
    X10_fe, gc10, cid10 = _build_fe_design(orbs10, G10, alts10)
    X8_fe, gc8, cid8 = _build_fe_design(orbs10[m8], G10[m8], alts10[m8])

    hac_diag = {
        "3orbit_pooled_oe": _hac_suite("3orbit_pooled_oe", X3_pool, eps3, 1, dist3, cid3, a_hat, b_hat, cov_ab, supp_G),
        "3orbit_fe": _hac_suite("3orbit_fe", X3_fe, eps3, gc3, dist3, cid3, a_hat, b_hat, cov_ab, supp_G),
        "10cube_fe": _hac_suite("10cube_fe", X10_fe, eps10, gc10, dist10, cid10, a_hat, b_hat, cov_ab, G10),
        "8cube_fe": _hac_suite("8cube_fe", X8_fe, eps10[m8], gc8, dist8, cid8, a_hat, b_hat, cov_ab, G10[m8]),
    }
    for nm, hd in hac_diag.items():
        print(
            f"  {nm:16s} | OLS SE_B={hd['OLS']['se_B']:.5f} | HC3={hd['HC3']['se_B']:.5f} | "
            f"Exp100={hd['exp_conley']['L_100km']['se_B']:.5f} (p={hd['exp_conley']['L_100km']['p_two_sided']:.2e}, minλK={hd['exp_conley']['L_100km']['min_eig_K']:.2e}) | "
            f"Gauss100={hd['gaussian_100km']['se_B']:.5f} (p={hd['gaussian_100km']['p_two_sided']:.2e}) | "
            f"Exp300={hd['exp_conley']['L_300km']['se_B']:.5f} (p={hd['exp_conley']['L_300km']['p_two_sided']:.2e}) | "
            f"CR1={hd['CR1_orbit']['se_B']:.5f} (p={hd['CR1_orbit']['p_two_sided']:.3f})"
        )

    # ------------------------------------------------------------------
    # SECTION 4: Reconcile 1,096 vs 1,042 & Haus (2014) Literature Bands
    # ------------------------------------------------------------------
    print("\n[4] Reconciling 1.74 um |Jc/Jeps| (ng1=4 vs ng1=8) & Haus (2014) Repo Bands...")
    rec_174 = {}
    for ng in (4, 8):
        r = _run_pair(1.74, 0.50, 28.0, strat_kind="standard", ng1=ng, dtau_max=0.30)
        rec_174[f"ng1_{ng}"] = r
        print(f"  1.74um s=0.50 e=28° ng1={ng}: sparse |Jc/Jeps|={r['tradeoff_abs_sparse']:.2f} (Jeps={r['dlnI_deps_sparse']:.6f}, Jc={r['dlnI_dlns_sparse']:.5f}) | eigen-DISORT={r['tradeoff_abs_eigen_disort']:.2f}")

    payload = {
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "section_1_independent_thermal_rt": {
            "external_solvers_installed": ext_solvers,
            "standalone_solver": "Stamnes et al. (1988) m=0 eigenvalue-eigenvector DISORT-style thermal solver (pure NumPy/SciPy, ng1=8, 16 streams, exact analytical source-function integration)",
            "venus_column_comparisons": disort_cases,
            "isothermal_slab_comparisons": slab_checks,
            "pure_abs_eps05_note": "ORIG_SOLVER pure-absorption fast path returns 1.0000000000 while standalone Eigen-DISORT returns exact analytical 1 - 0.5*exp(-10/cos 28 deg) = 0.9999939705 (diff 6.03e-6, 0.00060%).",
            "exported_profile_csv": str(OUT_CSV.relative_to(REPO_ROOT)),
        },
        "section_2_sigma_c_and_s0_audit": {
            "sigma_c_audit": sigma_c_audit,
            "matched_sigma_c_0.50_unseq_mu0": {"calibration": cal_sc050_unseq, "validation": val_sc050_unseq},
            "matched_sigma_c_0.50_noisy_prior": {"calibration": cal_sc050_noisy},
            "matched_empirical_scatter_0.25x": {"calibration": cal_match, "validation": val_match},
            "matched_empirical_scatter_0.18x": {"calibration": cal_match_018, "validation": val_match_018},
            "s0_sensitivity": s0_sens,
            "table3_nominal_seed_reconciliation": nom_seed_reconciliation,
        },
        "section_3_conley_hac_diagnostics": hac_diag,
        "section_4_minor_reconciliations": {
            "tradeoff_174_ng1_4_vs_8": rec_174,
            "haus2014_encoded_literature_bands": {
                k: {"min": v[0], "max": v[1]} for k, v in HAUS2014_TYPICAL_BANDS_UM.items()
            },
            "haus2014_bands_note": "Encoded in experiments/scripts/run_haus2014_benchmark.py lines 174-180 as qualitative order-of-magnitude typical VIRTIS-M nightside window peak ranges (W m^-2 sr^-1 um^-1).",
        },
        "runtime_seconds": float(time.perf_counter() - t0),
    }
    OUT_JSON.write_text(json.dumps(payload, indent=2), encoding="utf-8")
    print(f"\nSaved {OUT_JSON.relative_to(REPO_ROOT)} in {payload['runtime_seconds']:.1f}s")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
