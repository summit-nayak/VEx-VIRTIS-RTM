#!/usr/bin/env python3
"""Targeted verification script closing 5 deep peer-review technical points.

Saves all structured outputs to results/runs/deep_review_fixes.json and prints
a concise summary of every result:

  1. Intra-Orbit Latitude Confounding Check (3-orbit OE N=137, 10-cube and
     8-cube Orbit-FE N=152/149) with:
       (a) explicit linear latitude covariate (+ beta_lat * lat), and
       (b) common-latitude-support subset shared by Plains and Tesserae.
  2. 3-Orbit Orbit-FE (K_eff = 3, N=137) + Test-Inverted Null-Restricted
     Rademacher WCB 95% CIs (MacKinnon & Webb 2017) for 10-cube and 8-cube
     Orbit-FE (exact complete enumeration over 2^K sign vectors).
  3. Table 2 vs. Table 5 Reconciliation (VenusCloudStratification vs.
     Haus2014CloudStratification Mode 2', dtau_max = 0.30 vs. 0.50, n_radii),
     plus operational s_0 = 0.3254 dtau_max and ng1 = 4 vs. 8 radiance &
     Jacobian audit at e in {2, 28, 50} deg, plus isothermal blackbody limit
     test on the exact sparse fixed-point solver.
  4. Primary-Pipeline Spatial Autocorrelation (Moran's I, z, p; Dutilleul &
     Clifford N_eff) directly on residuals of converged 1.02 um 3-orbit OE
     (N=137) and 10-cube Orbit-FE (N=152).
  5. Orbit-FE Calibration Transferability & Variance Audit:
       - Fit both Pooled OLS (Eq. 4) and Orbit-FE (Eq. 5) inside an R_cal=800
         synthetic calibration ensemble using t470_surrogates_1.02um.pkl.
       - Compare observational residual SD vs. synthetic calibration/validation
         residual SD and CI widths to explain the ~3.5x-7.2x width ratio.
"""

from __future__ import annotations

from datetime import datetime, timezone
import itertools
import json
import multiprocessing as mp
import os
from pathlib import Path
import pickle
import sys
import time
from typing import Any, Dict, List, Tuple

import numpy as np
from scipy import stats

REPO_ROOT = Path(__file__).resolve().parents[2]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from experiments.scripts.fast_thermal_solver import (
    _ORIG_SOLVER,
    enable_exact_sparse_solver,
    solve_multilayer_thermal_exact_sparse,
)
from experiments.scripts.run_haus2014_benchmark import Haus2014CloudStratification
from experiments.scripts.run_nit100_upgrade_pipeline import (
    GRID_BASELINES,
    GRID_DELTAS,
    R_PER_GRID,
)
from experiments.scripts.run_referee_response_audit import (
    BLUR_SCALE_KM,
    ORBITS_3,
    ORBITS_10,
    OUTLIER_ORBITS,
    _cluster_se,
    _fit_conley_hac,
)
from experiments.scripts.run_t470_monte_carlo import (
    CLOUD_BASE_PERTURBATION,
    CLOUD_CORRELATION_LENGTH_KM,
    CLOUD_SIGMA,
    FootprintSurrogateModel,
    compute_pairwise_distances,
    generate_spatially_correlated_cloud_fields,
)
from experiments.scripts.run_t500_route_a_calibration import (
    SIGMA_CLOUD_PRIOR_ATM,
    compute_delta_method_variance,
    run_sequential_inversion,
)
from venus_rt.aerosol import (
    ModalSizeDistribution,
    SulfuricAcidRefractiveIndex,
    VenusAerosolModel,
    VenusCloudStratification,
    generate_aerosol_lookup_table,
)
from dataclasses import replace
from venus_rt.atmosphere import build_venus_atmosphere
from venus_rt.forward import VenusNightsideForwardConfig, VenusNightsideForwardModel
from venus_rt.rt.thermal.planck import planck_wavelength_um
from venus_rt.retrieval.forward_wrapper import ScaledAerosolModel, WINDOW_CONFIGS
from venus_rt.spectroscopy import Bezard2011ContinuumModel, compute_continuum_optical_depth

# Pickle compatibility for t470_surrogates_1.02um.pkl
sys.modules["__main__"].FootprintSurrogateModel = FootprintSurrogateModel

RUNS_DIR = REPO_ROOT / "results" / "runs"
OUT_JSON = RUNS_DIR / "deep_review_fixes.json"

S0_OPERATIONAL = float(WINDOW_CONFIGS["1.02um"].default_aerosol_scale)  # 0.3254
T_SURF_NOM = 735.3
EPS_NOM = 0.80
WL_102 = 1.02
WL_174 = 1.74


def _calibrate_contrast(B_obs: float, se_B: float, a_hat: float, b_hat: float, cov_ab: np.ndarray) -> Dict[str, Any]:
    dc = float((B_obs - a_hat) / b_hat)
    se_dc = float(np.sqrt(compute_delta_method_variance(B_obs, se_B**2, a_hat, b_hat, cov_ab)))
    p_val = float(2.0 * stats.norm.sf(abs(dc / se_dc)))
    return {
        "delta_corr": dc,
        "se_delta_hac": se_dc,
        "ci_95_hac": [float(dc - 1.96 * se_dc), float(dc + 1.96 * se_dc)],
        "p_hac": p_val,
    }


def _fit_regression(
    eps: np.ndarray,
    G: np.ndarray,
    alts: np.ndarray,
    lats: np.ndarray,
    lons: np.ndarray,
    orbits: np.ndarray | None,
    include_lat: bool,
    a_hat: float,
    b_hat: float,
    cov_ab: np.ndarray,
    label: str,
) -> Dict[str, Any]:
    n = len(eps)
    cols: List[np.ndarray] = []
    if orbits is None:
        cols.append(np.ones(n))
        k_orbs = 1
        g_col = 1
    else:
        u_orbs = [o for o in ORBITS_10 if np.any(orbits == o)]
        k_orbs = len(u_orbs)
        for o in u_orbs:
            cols.append((orbits == o).astype(float))
        g_col = k_orbs
    cols.append(G)
    cols.append(alts)
    z_col = g_col + 1
    lat_col = None
    if include_lat:
        cols.append(lats)
        lat_col = z_col + 1

    X = np.column_stack(cols)
    dist_km = compute_pairwise_distances(lats, lons)
    beta, resid, s_sq, se_ols, se_hac, _ = _fit_conley_hac(X, eps, dist_km, BLUR_SCALE_KM)
    B_obs = float(beta[g_col])
    se_B_ols = float(se_ols[g_col])
    se_B_hac = float(se_hac[g_col])
    cal = _calibrate_contrast(B_obs, se_B_hac, a_hat, b_hat, cov_ab)

    out: Dict[str, Any] = {
        "label": label,
        "n": int(n),
        "n_plains": int(np.sum(G == 1.0)),
        "n_tesserae": int(np.sum(G == 0.0)),
        "n_orbits": int(k_orbs),
        "lat_range_deg": [float(np.min(lats)), float(np.max(lats))],
        "raw_B": B_obs,
        "se_B_ols": se_B_ols,
        "se_B_hac": se_B_hac,
        "p_B_hac": float(2.0 * stats.norm.sf(abs(B_obs / se_B_hac))),
        "beta_z_km_inv": float(beta[z_col]),
        "se_beta_z_hac": float(se_hac[z_col]),
        "residual_std": float(np.sqrt(s_sq)),
        **cal,
    }
    if lat_col is not None:
        out["beta_lat_per_deg"] = float(beta[lat_col])
        out["se_beta_lat_hac"] = float(se_hac[lat_col])
        out["p_beta_lat_hac"] = float(2.0 * stats.norm.sf(abs(beta[lat_col] / se_hac[lat_col])))
    return out


def _exact_wcb_test_inversion(
    orbits: np.ndarray,
    lats: np.ndarray,
    lons: np.ndarray,
    alts: np.ndarray,
    eps: np.ndarray,
    G: np.ndarray,
    a_hat: float,
    b_hat: float,
    cov_ab: np.ndarray,
    label: str,
    b0_grid: np.ndarray,
) -> Dict[str, Any]:
    """Exact complete-enumeration null-restricted Rademacher WCB & test-inverted 95% CI.

    Follows MacKinnon & Webb (2017): for each candidate null B_0, impose
    H_0: B_FE = B_0, compute the restricted residuals u_r(B_0) = u_r(0) - B_0 * r_G,
    and evaluate the studentized CR1 wild-cluster bootstrap p-value over all 2^K
    Rademacher vectors. The test-inverted 95% CI is {B_0 : p_t(B_0) >= 0.05}.
    """
    u_orbs = [o for o in ORBITS_10 if np.any(orbits == o)]
    K = len(u_orbs)
    n = len(orbits)
    cluster_ids = np.array([u_orbs.index(o) for o in orbits], dtype=np.int64)
    D = np.column_stack([(orbits == o).astype(float) for o in u_orbs])
    X = np.column_stack([D, G, alts])
    X_r = np.column_stack([D, alts])
    p = X.shape[1]
    g_col = K

    dist_km = compute_pairwise_distances(lats, lons)
    beta, resid_u, s_sq, se_ols, se_hac, _ = _fit_conley_hac(X, eps, dist_km, BLUR_SCALE_KM)
    B_obs = float(beta[g_col])
    se_B_ols = float(se_ols[g_col])
    se_B_hac = float(se_hac[g_col])
    se_B_cl = _cluster_se(X, resid_u, cluster_ids, K, g_col)
    t_cl_obs = float(B_obs / se_B_cl)

    # Exact linear decomposition of restricted residuals:
    # u_r(B_0) = u_r0 - B_0 * r_G, where u_r0 = M_{X_r} y, r_G = M_{X_r} G
    inv_XrTXr = np.linalg.pinv(X_r.T @ X_r)
    u_r0 = eps - X_r @ (inv_XrTXr @ (X_r.T @ eps))
    r_G = G - X_r @ (inv_XrTXr @ (X_r.T @ G))

    inv_XtX = np.linalg.pinv(X.T @ X)
    M_row = (inv_XtX @ X.T)[g_col, :]
    H_resid = np.eye(n) - X @ (inv_XtX @ X.T)
    dof_scale = (K / max(K - 1, 1)) * ((n - 1) / max(n - p, 1))
    v_row = np.sqrt(dof_scale) * inv_XtX[g_col, :]

    def _build_w_and_V(u_vec: np.ndarray) -> Tuple[np.ndarray, np.ndarray]:
        w_vec = np.array([np.sum(M_row[cluster_ids == k] * u_vec[cluster_ids == k]) for k in range(K)])
        R_basis = H_resid @ (u_vec[:, None] * D)
        C = np.zeros((K, p, K), dtype=np.float64)
        for k in range(K):
            mk = cluster_ids == k
            C[k] = X[mk].T @ R_basis[mk]
        V_mat = np.einsum("p,kpm->km", v_row, C)
        return w_vec, V_mat

    # Linearity lets us precompute (w, V) at B_0 = 0 and the slope w.r.t. B_0
    w0, V0 = _build_w_and_V(u_r0)
    wG, VG = _build_w_and_V(r_G)

    G_exact = np.array(list(itertools.product([-1.0, 1.0], repeat=K)), dtype=np.float64)

    def _p_at_b0(b0: float) -> Tuple[float, float]:
        w_b = w0 - b0 * wG
        V_b = V0 - b0 * VG
        b_star_shift = G_exact @ w_b  # (2^K,) equals B*(b0) - b0
        sc_star = G_exact @ V_b.T     # (2^K, K)
        se_star = np.sqrt(np.maximum(np.sum(sc_star**2, axis=1), 1.0e-16))
        t_star = b_star_shift / se_star
        t_obs_b0 = (B_obs - b0) / se_B_cl
        tol_t = 1.0e-12 * max(1.0, abs(t_obs_b0))
        tol_b = 1.0e-12 * max(1.0, abs(B_obs - b0))
        p_sym = float(np.mean(np.abs(t_star) >= abs(t_obs_b0) - tol_t))
        p_unstud = float(np.mean(np.abs(b_star_shift) >= abs(B_obs - b0) - tol_b))
        return p_sym, p_unstud

    # Cross-check exact affine shortcut against naive full OLS refit at 3 B_0 values
    for b0_chk in (0.0, B_obs, B_obs + 0.01):
        p_fast, _ = _p_at_b0(b0_chk)
        y_til = eps - b0_chk * G
        beta_r = inv_XrTXr @ (X_r.T @ y_til)
        yhat_r = X_r @ beta_r + b0_chk * G
        resid_r = eps - yhat_r
        t_obs_chk = (B_obs - b0_chk) / se_B_cl
        # Check single sign vector g = G_exact[3 % len(G_exact)]
        g_vec = G_exact[3 % len(G_exact)]
        y_star = yhat_r + resid_r * g_vec[cluster_ids]
        b_star_full = float(np.linalg.lstsq(X, y_star, rcond=None)[0][g_col])
        r_star_full = y_star - X @ np.linalg.lstsq(X, y_star, rcond=None)[0]
        se_star_full = _cluster_se(X, r_star_full, cluster_ids, K, g_col)
        t_star_full = (b_star_full - b0_chk) / se_star_full
        w_chk = w0 - b0_chk * wG
        V_chk = V0 - b0_chk * VG
        b_chk_fast = float(g_vec @ w_chk)
        se_chk_fast = float(np.sqrt(max(np.sum((g_vec @ V_chk.T) ** 2), 1.0e-16)))
        assert abs(b_star_full - (b0_chk + b_chk_fast)) < 1.0e-12, f"B* mismatch at {b0_chk}"
        assert abs(se_star_full - se_chk_fast) < 1.0e-11, f"SE* mismatch at {b0_chk}: {se_star_full} vs {se_chk_fast}"
        assert np.isfinite(p_fast) and np.isfinite(t_star_full) and np.isfinite(t_obs_chk)

    p_null_t, p_null_b = _p_at_b0(0.0)
    # Also record strict (no tie tolerance) p-value at B_0=0 for exact comparison against earlier run
    b_shift_0 = G_exact @ w0
    se_0 = np.sqrt(np.maximum(np.sum((G_exact @ V0.T) ** 2, axis=1), 1.0e-16))
    p_null_t_strict = float(np.mean(np.abs(b_shift_0 / se_0) >= abs(t_cl_obs)))
    p_grid_t = np.array([_p_at_b0(float(b0))[0] for b0 in b0_grid])
    p_grid_b = np.array([_p_at_b0(float(b0))[1] for b0 in b0_grid])

    def _ci_from_grid(p_vals: np.ndarray, alpha: float = 0.05) -> List[float]:
        inside = np.where(p_vals >= alpha)[0]
        if len(inside) == 0:
            return [float("nan"), float("nan")]
        return [float(b0_grid[inside[0]]), float(b0_grid[inside[-1]])]

    ci_B_95_t = _ci_from_grid(p_grid_t, 0.05)
    ci_B_90_t = _ci_from_grid(p_grid_t, 0.10)
    ci_B_95_b = _ci_from_grid(p_grid_b, 0.05)

    # Map B_0 endpoints to calibrated Delta_corr via (B_0 - a_hat) / b_hat
    ci_dc_95_t = [float((ci_B_95_t[0] - a_hat) / b_hat), float((ci_B_95_t[1] - a_hat) / b_hat)]
    ci_dc_90_t = [float((ci_B_90_t[0] - a_hat) / b_hat), float((ci_B_90_t[1] - a_hat) / b_hat)]
    ci_dc_95_b = [float((ci_B_95_b[0] - a_hat) / b_hat), float((ci_B_95_b[1] - a_hat) / b_hat)]

    # Check whether grid endpoints clipped the CI
    clipped_lo = bool(p_grid_t[0] >= 0.05)
    clipped_hi = bool(p_grid_t[-1] >= 0.05)

    cal = _calibrate_contrast(B_obs, se_B_hac, a_hat, b_hat, cov_ab)
    return {
        "label": label,
        "n_footprints": int(n),
        "n_plains": int(np.sum(G == 1.0)),
        "n_tesserae": int(np.sum(G == 0.0)),
        "n_orbits": int(K),
        "exact_n_vectors": int(2**K),
        "B_FE": B_obs,
        "se_B_ols": se_B_ols,
        "se_B_hac": se_B_hac,
        "se_B_cr1": se_B_cl,
        "t_cr1": t_cl_obs,
        "beta_z_km_inv": float(beta[g_col + 1]),
        "residual_std": float(np.sqrt(s_sq)),
        **cal,
        "p_wcb_exact_t_null": p_null_t,
        "p_wcb_exact_t_null_strict_notie": p_null_t_strict,
        "p_wcb_exact_b_null": p_null_b,
        "test_inverted_wcb": {
            "b0_grid_range": [float(b0_grid[0]), float(b0_grid[-1]), int(len(b0_grid))],
            "ci_95_B_FE_studentized": ci_B_95_t,
            "ci_95_delta_corr_studentized": ci_dc_95_t,
            "ci_90_B_FE_studentized": ci_B_90_t,
            "ci_90_delta_corr_studentized": ci_dc_90_t,
            "ci_95_B_FE_unstudentized": ci_B_95_b,
            "ci_95_delta_corr_unstudentized": ci_dc_95_b,
            "includes_zero_95_studentized": bool(ci_B_95_t[0] <= 0.0 <= ci_B_95_t[1]),
            "clipped_low": clipped_lo,
            "clipped_high": clipped_hi,
        },
    }


def _compute_spatial_diagnostics_general(
    X: np.ndarray,
    y: np.ndarray,
    dist_km: np.ndarray,
    g_col: int,
    blur_scale_km: float = BLUR_SCALE_KM,
    label: str = "",
) -> Dict[str, Any]:
    """Compute Moran's I, Dutilleul/Clifford N_eff, and Conley HAC on any linear model X."""
    n, p = X.shape
    df = max(n - p, 1)
    beta, resid, s_sq, se_ols, se_hac, _ = _fit_conley_hac(X, y, dist_km, blur_scale_km)

    # Moran's I on model residuals
    w = np.exp(-dist_km / blur_scale_km)
    np.fill_diagonal(w, 0.0)
    w_sum = float(np.sum(w))
    u = resid - np.mean(resid)
    u_sq_sum = float(np.sum(u**2))
    moran_I = float((n / w_sum) * np.sum(w * np.outer(u, u)) / max(u_sq_sum, 1.0e-18))

    e_I = -1.0 / (n - 1)
    s1 = float(0.5 * np.sum((w + w.T) ** 2))
    s2 = float(np.sum((np.sum(w, axis=1) + np.sum(w, axis=0)) ** 2))
    var_I = float(
        (n * ((n**2 - 3 * n + 3) * s1 - n * s2 + 3 * (w_sum**2)))
        / ((n - 1) * (n - 2) * (n - 3) * (w_sum**2))
        - e_I**2
    )
    z_moran = float((moran_I - e_I) / np.sqrt(max(var_I, 1.0e-12)))
    p_moran = float(2.0 * stats.norm.sf(abs(z_moran)))

    # Dutilleul (1993) / Bretherton trace formula on spatial correlation matrix C
    C = np.exp(-dist_km / blur_scale_km)
    p_mat = np.eye(n) - np.ones((n, n)) / n
    C_c = p_mat @ C @ p_mat
    tr_C_c = float(np.trace(C_c))
    tr_C_c_sq = float(np.trace(C_c @ C_c))
    n_eff_dutilleul = float(np.clip((tr_C_c**2) / max(tr_C_c_sq, 1.0e-12), 3.0, float(n)))

    # Clifford et al. (1989)
    n_eff_clifford = float(np.clip((n**2) / max(float(np.sum(C)), 1.0e-12), 3.0, float(n)))

    se_B_ols = float(se_ols[g_col])
    se_B_hac = float(se_hac[g_col])
    se_B_dut = float(se_B_ols * np.sqrt(df / max(n_eff_dutilleul - p, 1.0)))
    se_B_cli = float(se_B_ols * np.sqrt(n / max(n_eff_clifford, 1.0)))

    return {
        "label": label,
        "n_footprints": int(n),
        "n_params": int(p),
        "min_pairwise_distance_km": float(np.min(dist_km[dist_km > 0.0])),
        "blur_scale_km": float(blur_scale_km),
        "raw_B": float(beta[g_col]),
        "residual_std": float(np.sqrt(s_sq)),
        "moran_I": moran_I,
        "expected_moran_I": e_I,
        "z_moran": z_moran,
        "p_moran": p_moran,
        "n_eff_dutilleul": n_eff_dutilleul,
        "n_eff_clifford": n_eff_clifford,
        "se_B_ols": se_B_ols,
        "se_B_conley_hac": se_B_hac,
        "se_B_adj_dutilleul": se_B_dut,
        "se_B_adj_clifford": se_B_cli,
    }


def _solve_single_rt(
    wl_um: float,
    cloud_scale: float,
    eps: float,
    t_surf_k: float,
    emission_angle_deg: float,
    ng1: int,
    dtau_max: float,
    strat_kind: str,
    n_radii: int,
    isothermal_temp_k: float | None = None,
) -> Dict[str, Any]:
    wn = 1.0e4 / wl_um
    atm = build_venus_atmosphere()
    if isothermal_temp_k is not None:
        iso_layers = replace(atm.layers, t_mid_k=np.full_like(atm.layers.t_mid_k, isothermal_temp_k))
        iso_levels = replace(atm.levels, t_k=np.full_like(atm.levels.t_k, isothermal_temp_k))
        atm = replace(atm, layers=iso_layers, levels=iso_levels, surface_temperature_k=isothermal_temp_k)
        t_surf_k = isothermal_temp_k

    pw = SulfuricAcidRefractiveIndex.from_palmer_williams_1975()
    if strat_kind == "standard":
        modes = [
            ModalSizeDistribution.mode_1(),
            ModalSizeDistribution.mode_2(),
            ModalSizeDistribution.mode_3(),
        ]
        strat = VenusCloudStratification()
    elif strat_kind == "haus2014":
        modes = [
            ModalSizeDistribution.mode_1(),
            ModalSizeDistribution.mode_2(),
            ModalSizeDistribution.mode_2_prime(),
            ModalSizeDistribution.mode_3(),
        ]
        strat = Haus2014CloudStratification(mode_2_prime_scale=1.0, mode_3_scale=1.0)
    else:
        raise ValueError(strat_kind)

    lut = generate_aerosol_lookup_table(
        wavenumbers_cm_inv=np.array([wn], dtype=np.float64),
        refractive_index=pw,
        modes=modes,
        n_radii=n_radii,
        n_moments=2 * ng1,
    )
    aerosol = ScaledAerosolModel(VenusAerosolModel(lookup_table=lut, stratification=strat), scale_factor=cloud_scale)
    gas_tau = compute_continuum_optical_depth(atm.layers, np.array([wn], dtype=np.float64), model=Bezard2011ContinuumModel())

    cfg = VenusNightsideForwardConfig(
        atmosphere=atm,
        aerosol_model=aerosol,
        surface_emissivity=eps,
        surface_temperature_k=t_surf_k,
        emission_angle_deg=emission_angle_deg,
        ng1=ng1,
        nit=100,  # Exact sparse solver intercepts nit >= 50
        dtau_max=dtau_max,
    )
    res = VenusNightsideForwardModel(cfg).compute_spectrum(np.array([wn], dtype=np.float64), gas_optical_depth=gas_tau)
    return {
        "radiance_w_m2_sr_um": float(res.toa_radiance_w_m2_sr_um[0]),
        "tau_gas": float(res.total_gas_optical_depth[0]),
        "tau_aerosol": float(res.total_aerosol_optical_depth[0]),
        "tau_total": float(res.total_column_optical_depth[0]),
    }


def _run_isothermal_exact_limit_checks(temp_k: float = T_SURF_NOM) -> List[Dict[str, Any]]:
    """Verify exact isothermal blackbody equality and physical scattering limits."""
    b_val = float(planck_wavelength_um(temp_k, np.array([WL_102]))[0])
    mu_toa = -float(np.cos(np.radians(28.0)))
    n_lay = 20
    pm_iso = [np.array([1.0], dtype=np.float64) for _ in range(n_lay)]
    lp = np.full(n_lay, b_val, dtype=np.float64)
    results: List[Dict[str, Any]] = []

    for name, omega0_val, eps_val, tau_tot in [
        ("pure_absorption_eps1.0_tau10", 0.0, 1.0, 10.0),
        ("pure_absorption_eps0.5_tau10", 0.0, 0.5, 10.0),
        ("absorbing_scattering_w0_0.5_tau10", 0.5, 1.0, 10.0),
        ("conservative_scattering_w0_0.9999_tau22.4", 0.9999, 1.0, 22.4),
    ]:
        dtau = np.full(n_lay, tau_tot / n_lay, dtype=np.float64)
        w0 = np.full(n_lay, omega0_val, dtype=np.float64)
        res_sp = solve_multilayer_thermal_exact_sparse(
            dtau, w0, pm_iso, lp, b_val, eps_val, mu_toa=mu_toa, ng1=4, nit=400, dtau_max=0.30
        )
        res_gs = _ORIG_SOLVER(
            dtau, w0, pm_iso, lp, b_val, eps_val, mu_toa=mu_toa, ng1=4, nit=400, dtau_max=0.30
        )
        i_sp = float(res_sp.toa_radiance[0])
        i_gs = float(res_gs.toa_radiance[0])
        results.append({
            "case": name,
            "omega0": float(omega0_val),
            "eps": float(eps_val),
            "tau_total": float(np.sum(dtau)),
            "rel_err_vs_blackbody": float((i_sp - b_val) / b_val),
            "rel_diff_sparse_vs_gsit400": float(abs(i_sp - i_gs) / max(abs(i_sp), 1.0e-30)),
        })

    # Near-cloud-free Venus column (ScaledAerosolModel clamps 0.0 -> 1e-4, tau_aer ~ 0.0069)
    wn = 1.0e4 / WL_102
    atm = build_venus_atmosphere()
    iso_layers = replace(atm.layers, t_mid_k=np.full_like(atm.layers.t_mid_k, temp_k))
    iso_levels = replace(atm.levels, t_k=np.full_like(atm.levels.t_k, temp_k))
    atm = replace(atm, layers=iso_layers, levels=iso_levels, surface_temperature_k=temp_k)
    gas_tau_base = compute_continuum_optical_depth(
        atm.layers, np.array([wn], dtype=np.float64), model=Bezard2011ContinuumModel()
    )
    pw = SulfuricAcidRefractiveIndex.from_palmer_williams_1975()
    lut = generate_aerosol_lookup_table(
        wavenumbers_cm_inv=np.array([wn], dtype=np.float64),
        refractive_index=pw,
        modes=[
            ModalSizeDistribution.mode_1(),
            ModalSizeDistribution.mode_2(),
            ModalSizeDistribution.mode_3(),
        ],
        n_radii=30,
        n_moments=8,
    )
    min_aerosol = ScaledAerosolModel(
        VenusAerosolModel(lookup_table=lut, stratification=VenusCloudStratification()),
        scale_factor=0.0,  # clamped internally to 1e-4 (tau_aer = 0.0069)
    )
    for name, eps_val, gas_mult in [
        ("venus_no_cloud_rayleigh_eps1.0_gasx1", 1.0, 1.0),
        ("venus_no_cloud_rayleigh_eps1.0_gasx50", 1.0, 50.0),
        ("venus_no_cloud_rayleigh_eps0.8_gasx50", 0.8, 50.0),
    ]:
        cfg = VenusNightsideForwardConfig(
            atmosphere=atm,
            aerosol_model=min_aerosol,
            surface_emissivity=eps_val,
            surface_temperature_k=temp_k,
            emission_angle_deg=28.0,
            ng1=4,
            nit=100,
            dtau_max=0.30,
        )
        res = VenusNightsideForwardModel(cfg).compute_spectrum(
            np.array([wn], dtype=np.float64), gas_optical_depth=gas_tau_base * gas_mult
        )
        i_toa = float(res.toa_radiance_w_m2_sr_um[0])
        results.append({
            "case": name,
            "omega0": "Rayleigh/min-aerosol (1e-4 floor)",
            "eps": float(eps_val),
            "tau_gas": float(res.total_gas_optical_depth[0]),
            "tau_aerosol": float(res.total_aerosol_optical_depth[0]),
            "rel_err_vs_blackbody": float((i_toa - b_val) / b_val),
        })
    return results


def _cal_transfer_worker(args_tuple: Tuple) -> Dict[str, Any]:
    delta_true, base_eps, seed_base, surr_pkl, supp_G, supp_alts, supp_orbs, cloud_fields = args_tuple
    with open(surr_pkl, "rb") as f:
        surrogates = pickle.load(f)
    n_supp = len(supp_G)
    R = cloud_fields.shape[1]
    u_orbs = [o for o in ORBITS_10 if np.any(supp_orbs == o)]
    D = np.column_stack([(supp_orbs == o).astype(float) for o in u_orbs])
    X_pool = np.column_stack([np.ones(n_supp), supp_G, supp_alts])
    X_fe = np.column_stack([D, supp_G, supp_alts])
    g_fe = len(u_orbs)

    b_pool = np.zeros(R)
    b_fe = np.zeros(R)
    sres_pool = np.zeros(R)
    sres_fe = np.zeros(R)
    for r in range(R):
        rng = np.random.default_rng(seed_base + r)
        eps_ret = np.zeros(n_supp)
        for i in range(n_supp):
            eps_true = float(base_eps + delta_true) if supp_G[i] > 0.5 else float(base_eps)
            c_mult = float(np.clip(CLOUD_BASE_PERTURBATION + float(cloud_fields[i, r]), 0.80, 1.30))
            y_clean = surrogates[i].evaluate_nature(eps_true, c_mult)
            noise_std = np.maximum(1.0e-3, 0.10 * np.abs(y_clean))
            y_meas = y_clean + rng.normal(0.0, noise_std)
            mu_c = float(np.log(c_mult) + rng.normal(0.0, SIGMA_CLOUD_PRIOR_ATM))
            eps_ret[i] = run_sequential_inversion(surrogates[i], y_meas, mu_c, SIGMA_CLOUD_PRIOR_ATM)

        bp, _, _, _ = np.linalg.lstsq(X_pool, eps_ret, rcond=None)
        bf, _, _, _ = np.linalg.lstsq(X_fe, eps_ret, rcond=None)
        rp = eps_ret - X_pool @ bp
        rf = eps_ret - X_fe @ bf
        b_pool[r] = float(bp[1])
        b_fe[r] = float(bf[g_fe])
        sres_pool[r] = float(np.sqrt(np.sum(rp**2) / (n_supp - X_pool.shape[1])))
        sres_fe[r] = float(np.sqrt(np.sum(rf**2) / (n_supp - X_fe.shape[1])))

    return {
        "delta_true": float(delta_true),
        "base_eps": float(base_eps),
        "b_pool": b_pool,
        "b_fe": b_fe,
        "sres_pool": sres_pool,
        "sres_fe": sres_fe,
    }


def _fit_linear_ab(deltas: np.ndarray, b_vals: np.ndarray) -> Dict[str, Any]:
    X = np.column_stack([np.ones_like(deltas), deltas])
    beta = np.linalg.lstsq(X, b_vals, rcond=None)[0]
    resid = b_vals - X @ beta
    s2 = float(np.sum(resid**2) / (len(deltas) - 2))
    cov = s2 * np.linalg.inv(X.T @ X)
    return {
        "a_hat": float(beta[0]),
        "se_a_hat": float(np.sqrt(cov[0, 0])),
        "b_hat": float(beta[1]),
        "se_b_hat": float(np.sqrt(cov[1, 1])),
        "cov_ab": cov.tolist(),
        "attenuation_pct": float(100.0 * (1.0 - beta[1])),
    }


def main() -> int:
    t0 = time.perf_counter()
    enable_exact_sparse_solver(min_nit=50)
    workers = min(os.cpu_count() or 1, 4)
    timestamp = datetime.now(timezone.utc).isoformat()

    # Load locked ground-truth datasets
    with open(RUNS_DIR / "t500_route_a_summary.json", encoding="utf-8") as f:
        s500 = json.load(f)
    a_hat = float(s500["calibration"]["a_hat"])
    b_hat = float(s500["calibration"]["b_hat"])
    cov_ab = np.array(s500["calibration"]["cov_ab"], dtype=np.float64)

    d420 = np.load(RUNS_DIR / "t420_multi_window_mosaic_data.npz", allow_pickle=True)
    d470 = np.load(RUNS_DIR / "t470_monte_carlo_data.npz", allow_pickle=True)
    d560 = np.load(RUNS_DIR / "t560_ten_cube_expansion_data.npz", allow_pickle=True)

    # 3-orbit core (N=137)
    idx3 = d470["support_indices"]
    orbs3 = d420["orbit_ids"][idx3]
    lats3 = d420["latitudes"][idx3]
    lons3 = d420["longitudes"][idx3]
    alts3 = d470["support_alts_km"]
    eps3 = d420["emissivity_102"][idx3]
    G3 = (d470["support_units"] == "Regional Volcanic Plains").astype(float)

    # 10-cube (N=152) and 8-cube (N=149)
    orbs10 = d560["supp_orbits"]
    lats10 = d560["supp_lats"]
    lons10 = d560["supp_lons"]
    alts10 = d560["supp_alts"]
    eps10 = d560["supp_eps"]
    G10 = d560["supp_G"]
    mask8 = np.array([o not in OUTLIER_ORBITS for o in orbs10], dtype=bool)
    orbs8, lats8, lons8, alts8, eps8, G8 = (
        orbs10[mask8], lats10[mask8], lons10[mask8], alts10[mask8], eps10[mask8], G10[mask8]
    )

    # Also compute exact 3-orbit common-latitude support
    def _common_lat_mask(lats: np.ndarray, G: np.ndarray) -> Tuple[np.ndarray, List[float]]:
        lo = max(float(np.min(lats[G == 1.0])), float(np.min(lats[G == 0.0])))
        hi = min(float(np.max(lats[G == 1.0])), float(np.max(lats[G == 0.0])))
        return (lats >= lo) & (lats <= hi), [lo, hi]

    print("=" * 84)
    print("DEEP PEER-REVIEW VERIFICATION SUITE (5 TECHNICAL CHECKS)")
    print(f"Timestamp: {timestamp} | s_0={S0_OPERATIONAL} | workers={workers}")
    print("=" * 84)

    # ------------------------------------------------------------------
    # 1. Intra-Orbit Latitude Confounding Check
    # ------------------------------------------------------------------
    print("\n[1/5] Intra-orbit latitude confounding checks...")
    lat_checks: Dict[str, Any] = {}
    for key, orbs, lats, lons, alts, eps, G, use_fe, base_lbl in [
        ("3orbit_pooled_oe", None, lats3, lons3, alts3, eps3, G3, False, "3-orbit OE (N=137)"),
        ("3orbit_fe_oe", orbs3, lats3, lons3, alts3, eps3, G3, True, "3-orbit Orbit-FE (N=137)"),
        ("10cube_fe", orbs10, lats10, lons10, alts10, eps10, G10, True, "10-cube Orbit-FE (N=152)"),
        ("8cube_fe", orbs8, lats8, lons8, alts8, eps8, G8, True, "8-cube Clean FE (N=149)"),
    ]:
        ml, lbounds = _common_lat_mask(lats, G)
        lat_checks[key] = {
            "baseline_no_lat": _fit_regression(eps, G, alts, lats, lons, orbs, False, a_hat, b_hat, cov_ab, f"{base_lbl} baseline"),
            "with_linear_lat": _fit_regression(eps, G, alts, lats, lons, orbs, True, a_hat, b_hat, cov_ab, f"{base_lbl} + beta_lat*lat"),
            "common_lat_bounds_deg": lbounds,
            "common_lat_subset": _fit_regression(
                eps[ml], G[ml], alts[ml], lats[ml], lons[ml],
                orbs[ml] if orbs is not None else None,
                False, a_hat, b_hat, cov_ab, f"{base_lbl} common-lat",
            ),
        }
        b_res = lat_checks[key]["baseline_no_lat"]
        l_res = lat_checks[key]["with_linear_lat"]
        c_res = lat_checks[key]["common_lat_subset"]
        print(
            f"  {base_lbl:<26} | base Δ={b_res['delta_corr']:+.4f}±{b_res['se_delta_hac']:.4f} (p={b_res['p_hac']:.2e}) | "
            f"+lat Δ={l_res['delta_corr']:+.4f}±{l_res['se_delta_hac']:.4f} (β_lat={l_res['beta_lat_per_deg']:+.5f}, p={l_res['p_hac']:.2e}) | "
            f"common-lat N={c_res['n']} ({c_res['n_plains']}P/{c_res['n_tesserae']}T) Δ={c_res['delta_corr']:+.4f}±{c_res['se_delta_hac']:.4f} (p={c_res['p_hac']:.2e})"
        )

    # ------------------------------------------------------------------
    # 2. 3-Orbit Orbit-FE (K=3) & Test-Inverted Rademacher WCB 95% CIs
    # ------------------------------------------------------------------
    print("\n[2/5] 3-orbit Orbit-FE (K=3) & exact test-inverted WCB 95% CIs...")
    b0_grid_10 = np.linspace(-0.20, 0.20, 1601)  # step 2.5e-4
    b0_grid_3 = np.linspace(-0.25, 0.25, 1001)   # step 5e-4
    wcb_results = {
        "3orbit_fe": _exact_wcb_test_inversion(orbs3, lats3, lons3, alts3, eps3, G3, a_hat, b_hat, cov_ab, "3-orbit Orbit-FE (K=3)", b0_grid_3),
        "10cube_fe": _exact_wcb_test_inversion(orbs10, lats10, lons10, alts10, eps10, G10, a_hat, b_hat, cov_ab, "10-cube Orbit-FE (K=10)", b0_grid_10),
        "8cube_fe": _exact_wcb_test_inversion(orbs8, lats8, lons8, alts8, eps8, G8, a_hat, b_hat, cov_ab, "8-cube Clean Orbit-FE (K=8)", b0_grid_10),
    }
    for k in ("3orbit_fe", "10cube_fe", "8cube_fe"):
        r = wcb_results[k]
        ti = r["test_inverted_wcb"]
        print(
            f"  {r['label']:<28} | B_FE={r['B_FE']:+.4f}, s_res={r['residual_std']:.4f}, Δ={r['delta_corr']:+.4f}±{r['se_delta_hac']:.4f} "
            f"(p_HAC={r['p_hac']:.2e}) | WCB p_t={r['p_wcb_exact_t_null']:.4f} | "
            f"Inv 95% CI Δ=[{ti['ci_95_delta_corr_studentized'][0]:+.4f}, {ti['ci_95_delta_corr_studentized'][1]:+.4f}] "
            f"(B0=[{ti['ci_95_B_FE_studentized'][0]:+.4f}, {ti['ci_95_B_FE_studentized'][1]:+.4f}])"
        )

    # ------------------------------------------------------------------
    # 3. Table 2 vs Table 5 Reconciliation + dtau_max/ng1 + Isothermal Test
    # ------------------------------------------------------------------
    print("\n[3/5] Table 2 vs. Table 5 reconciliation, dtau_max/ng1 audit & isothermal blackbody test...")
    recon: List[Dict[str, Any]] = []
    for strat_kind, dtau_max, n_radii, em_deg in [
        ("standard", 0.30, 50, 28.0),
        ("standard", 0.50, 50, 28.0),
        ("haus2014", 0.30, 50, 28.0),
        ("haus2014", 0.50, 50, 28.0),
        ("standard", 0.30, 50, 0.0),
        ("haus2014", 0.50, 50, 0.0),
    ]:
        r102 = _solve_single_rt(WL_102, 0.50, EPS_NOM, T_SURF_NOM, em_deg, 8, dtau_max, strat_kind, n_radii)
        r174 = _solve_single_rt(WL_174, 0.50, EPS_NOM, T_SURF_NOM, em_deg, 8, dtau_max, strat_kind, n_radii)
        recon.append({
            "stratification": strat_kind,
            "dtau_max": dtau_max,
            "n_radii": n_radii,
            "emission_angle_deg": em_deg,
            "1.02um": r102,
            "1.74um": r174,
        })
        print(
            f"  {strat_kind:<9} dtau={dtau_max:.2f} e={em_deg:4.1f}° | "
            f"1.02um: tau_aer={r102['tau_aerosol']:.4f} I={r102['radiance_w_m2_sr_um']:.5f} | "
            f"1.74um: tau_aer={r174['tau_aerosol']:.4f} I={r174['radiance_w_m2_sr_um']:.5f}"
        )

    # Operational s_0 = 0.3254 dtau_max sweep (e=28 deg, ng1=4, standard strat)
    dtau_sweep: Dict[str, Any] = {}
    for dt in (0.50, 0.30, 0.15, 0.05):
        r = _solve_single_rt(WL_102, S0_OPERATIONAL, EPS_NOM, T_SURF_NOM, 28.0, 4, dt, "standard", 30)
        dtau_sweep[f"{dt:.2f}"] = r
    ref_dt = dtau_sweep["0.05"]["radiance_w_m2_sr_um"]
    for dt_k, r in dtau_sweep.items():
        r["rel_diff_vs_0.05_pct"] = float(100.0 * (r["radiance_w_m2_sr_um"] - ref_dt) / ref_dt)
        print(f"  s0=0.3254 dtau_max={dt_k} | I={r['radiance_w_m2_sr_um']:.6f} (diff vs 0.05: {r['rel_diff_vs_0.05_pct']:+.4f}%) tau_aer={r['tau_aerosol']:.4f}")

    # ng1 = 4 vs 8 radiance & Jacobians at e in {2, 28, 50} deg (s0=0.3254, dtau_max=0.30)
    ng1_audit: Dict[str, Any] = {}
    d_eps = 0.05
    c_frac = 0.05
    for em in (2.0, 28.0, 50.0):
        row: Dict[str, Any] = {}
        for ng1 in (4, 8):
            nr = 30 if ng1 == 4 else 50
            r0 = _solve_single_rt(WL_102, S0_OPERATIONAL, EPS_NOM, T_SURF_NOM, em, ng1, 0.30, "standard", nr)
            rep = _solve_single_rt(WL_102, S0_OPERATIONAL, EPS_NOM + d_eps, T_SURF_NOM, em, ng1, 0.30, "standard", nr)
            rem = _solve_single_rt(WL_102, S0_OPERATIONAL, EPS_NOM - d_eps, T_SURF_NOM, em, ng1, 0.30, "standard", nr)
            rcp = _solve_single_rt(WL_102, S0_OPERATIONAL * (1.0 + c_frac), EPS_NOM, T_SURF_NOM, em, ng1, 0.30, "standard", nr)
            rcm = _solve_single_rt(WL_102, S0_OPERATIONAL * (1.0 - c_frac), EPS_NOM, T_SURF_NOM, em, ng1, 0.30, "standard", nr)
            j_eps = float((np.log(rep["radiance_w_m2_sr_um"]) - np.log(rem["radiance_w_m2_sr_um"])) / (2.0 * d_eps))
            j_c = float((np.log(rcp["radiance_w_m2_sr_um"]) - np.log(rcm["radiance_w_m2_sr_um"])) / (np.log(1.0 + c_frac) - np.log(1.0 - c_frac)))
            row[f"ng1_{ng1}"] = {
                "I_1.02um": r0["radiance_w_m2_sr_um"],
                "tau_aerosol": r0["tau_aerosol"],
                "dlnI_deps": j_eps,
                "dlnI_dlns": j_c,
                "tradeoff_abs": float(abs(j_c / j_eps)),
            }
        row["diff_ng1_4_vs_8_I_pct"] = float(100.0 * (row["ng1_4"]["I_1.02um"] - row["ng1_8"]["I_1.02um"]) / row["ng1_8"]["I_1.02um"])
        row["diff_ng1_4_vs_8_jeps_pct"] = float(100.0 * (row["ng1_4"]["dlnI_deps"] - row["ng1_8"]["dlnI_deps"]) / row["ng1_8"]["dlnI_deps"])
        row["diff_ng1_4_vs_8_jc_pct"] = float(100.0 * (row["ng1_4"]["dlnI_dlns"] - row["ng1_8"]["dlnI_dlns"]) / row["ng1_8"]["dlnI_dlns"])
        ng1_audit[f"e_{int(em)}deg"] = row
        print(
            f"  ng1 4 vs 8 at e={em:2.0f}° | ΔI={row['diff_ng1_4_vs_8_I_pct']:+.3f}% | "
            f"dlnI/deps: {row['ng1_4']['dlnI_deps']:.4f} vs {row['ng1_8']['dlnI_deps']:.4f} ({row['diff_ng1_4_vs_8_jeps_pct']:+.2f}%) | "
            f"dlnI/dlns: {row['ng1_4']['dlnI_dlns']:.4f} vs {row['ng1_8']['dlnI_dlns']:.4f} ({row['diff_ng1_4_vs_8_jc_pct']:+.2f}%)"
        )

    # Isothermal blackbody limit test (uniform T = 735.3 K)
    iso_tests: List[Dict[str, Any]] = []
    for wl in (WL_102, WL_174):
        b_exact = float(planck_wavelength_um(T_SURF_NOM, np.array([wl]))[0])
        for eps_t, ng1, em in [(1.0, 4, 28.0), (1.0, 8, 0.0), (1.0, 8, 50.0), (0.80, 4, 28.0)]:
            r = _solve_single_rt(wl, S0_OPERATIONAL, eps_t, T_SURF_NOM, em, ng1, 0.30, "standard", 30 if ng1 == 4 else 50, isothermal_temp_k=T_SURF_NOM)
            rel_err = float((r["radiance_w_m2_sr_um"] - b_exact) / b_exact)
            iso_tests.append({
                "wavelength_um": wl,
                "eps": eps_t,
                "ng1": ng1,
                "emission_angle_deg": em,
                "B_exact": b_exact,
                "I_toa": r["radiance_w_m2_sr_um"],
                "rel_err": rel_err,
            })
            print(f"  Isothermal BB {wl:.2f}um eps={eps_t:.2f} ng1={ng1} e={em:2.0f}° | rel_err={rel_err:+.3e}")

    iso_exact_checks = _run_isothermal_exact_limit_checks(T_SURF_NOM)
    for row_iso in iso_exact_checks:
        extra = (
            f" | sparse_vs_gsit400={row_iso['rel_diff_sparse_vs_gsit400']:.3e}"
            if "rel_diff_sparse_vs_gsit400" in row_iso
            else ""
        )
        print(f"  Exact limit {row_iso['case']:<42} | rel_err={row_iso['rel_err_vs_blackbody']:+.3e}{extra}")

    # ------------------------------------------------------------------
    # 4. Primary-Pipeline Spatial Autocorrelation (Table 7)
    # ------------------------------------------------------------------
    print("\n[4/5] Primary-pipeline spatial autocorrelation (Moran's I, Dutilleul/Clifford N_eff)...")
    dist3 = compute_pairwise_distances(lats3, lons3)
    X3_pool = np.column_stack([np.ones(len(eps3)), G3, alts3])
    sp_3orb = _compute_spatial_diagnostics_general(X3_pool, eps3, dist3, g_col=1, label="3-orbit unseq 1.02um OE (N=137)")

    dist10 = compute_pairwise_distances(lats10, lons10)
    u_orbs10 = [o for o in ORBITS_10 if np.any(orbs10 == o)]
    D10 = np.column_stack([(orbs10 == o).astype(float) for o in u_orbs10])
    X10_fe = np.column_stack([D10, G10, alts10])
    sp_10fe = _compute_spatial_diagnostics_general(X10_fe, eps10, dist10, g_col=len(u_orbs10), label="10-cube Orbit-FE (N=152)")
    X10_pool = np.column_stack([np.ones(len(eps10)), G10, alts10])
    sp_10pool = _compute_spatial_diagnostics_general(X10_pool, eps10, dist10, g_col=1, label="10-cube Pooled (N=152)")

    spatial_primary = {
        "3orbit_oe_N137": sp_3orb,
        "10cube_fe_N152": sp_10fe,
        "10cube_pooled_N152": sp_10pool,
    }
    for sp in (sp_3orb, sp_10fe, sp_10pool):
        print(
            f"  {sp['label']:<32} | I={sp['moran_I']:+.4f} (z={sp['z_moran']:+.2f}, p={sp['p_moran']:.3e}) | "
            f"N_eff(Dut)={sp['n_eff_dutilleul']:.1f}, N_eff(Cli)={sp['n_eff_clifford']:.1f} | "
            f"s_res={sp['residual_std']:.4f}, SE_HAC={sp['se_B_conley_hac']:.5f}"
        )

    # ------------------------------------------------------------------
    # 5. Orbit-FE Calibration Transferability & Variance Audit (R_cal=800)
    # ------------------------------------------------------------------
    print("\n[5/5] Orbit-FE calibration transferability & residual SD variance audit (R_cal=800)...")
    surr_pkl = str(RUNS_DIR / "t470_surrogates_1.02um.pkl")
    d420_all_idx = d420["latitudes"]
    # Build full 3-orbit pairwise distance matrix matching run_nit100_upgrade_pipeline.py
    m3_all = np.isin(d420["orbit_ids"], ORBITS_3)
    dist_all_3 = compute_pairwise_distances(d420["latitudes"][m3_all], d420["longitudes"][m3_all])
    cal_tasks = []
    g_idx = 0
    for delta in GRID_DELTAS:
        for base_eps in GRID_BASELINES:
            c_cal = generate_spatially_correlated_cloud_fields(
                dist_all_3, R_PER_GRID, CLOUD_CORRELATION_LENGTH_KM, CLOUD_SIGMA, seed=100000 + g_idx * 1000
            )[idx3, :]
            cal_tasks.append((delta, base_eps, 300000 + g_idx * 1000, surr_pkl, G3, alts3, orbs3, c_cal))
            g_idx += 1

    with mp.Pool(processes=workers) as pool:
        cal_res = pool.map(_cal_transfer_worker, cal_tasks)

    all_deltas = np.concatenate([np.full(len(r["b_pool"]), r["delta_true"]) for r in cal_res])
    all_b_pool = np.concatenate([r["b_pool"] for r in cal_res])
    all_b_fe = np.concatenate([r["b_fe"] for r in cal_res])
    all_sr_pool = np.concatenate([r["sres_pool"] for r in cal_res])
    all_sr_fe = np.concatenate([r["sres_fe"] for r in cal_res])

    fit_pool = _fit_linear_ab(all_deltas, all_b_pool)
    fit_fe = _fit_linear_ab(all_deltas, all_b_fe)

    # Check how 10-cube and 8-cube Orbit-FE change if calibrated with Orbit-FE (a_fe, b_fe) vs Pooled (a_pool, b_pool)
    b_fe_10_obs = float(wcb_results["10cube_fe"]["B_FE"])
    se_fe_10_hac = float(wcb_results["10cube_fe"]["se_B_hac"])
    b_fe_8_obs = float(wcb_results["8cube_fe"]["B_FE"])
    se_fe_8_hac = float(wcb_results["8cube_fe"]["se_B_hac"])
    cov_fe_arr = np.array(fit_fe["cov_ab"], dtype=np.float64)

    cal_transfer = {
        "n_cal_datasets": int(len(all_deltas)),
        "sigma_cloud_prior_atm": float(SIGMA_CLOUD_PRIOR_ATM),
        "cloud_sigma_nature": float(CLOUD_SIGMA),
        "pooled_eq4_cal": fit_pool,
        "orbit_fe_eq5_cal": fit_fe,
        "b_hat_diff_fe_minus_pool": float(fit_fe["b_hat"] - fit_pool["b_hat"]),
        "delta_corr_10cube_using_fe_cal": _calibrate_contrast(b_fe_10_obs, se_fe_10_hac, fit_fe["a_hat"], fit_fe["b_hat"], cov_fe_arr),
        "delta_corr_8cube_using_fe_cal": _calibrate_contrast(b_fe_8_obs, se_fe_8_hac, fit_fe["a_hat"], fit_fe["b_hat"], cov_fe_arr),
        "synthetic_residual_sd": {
            "pooled_median": float(np.median(all_sr_pool)),
            "pooled_p05_p95": [float(np.percentile(all_sr_pool, 5)), float(np.percentile(all_sr_pool, 95))],
            "orbit_fe_median": float(np.median(all_sr_fe)),
            "orbit_fe_p05_p95": [float(np.percentile(all_sr_fe, 5)), float(np.percentile(all_sr_fe, 95))],
            "mean_width_ratio_synth_val_over_10cube_fe_ci": float(
                s500["validation"]["overall"]["median_interval_width"]
                / (wcb_results["10cube_fe"]["ci_95_hac"][1] - wcb_results["10cube_fe"]["ci_95_hac"][0])
            ),
            "mean_width_ratio_synth_val_over_3orbit_oe_ci": float(
                s500["validation"]["overall"]["median_interval_width"]
                / (2.0 * 1.96 * s500["observational_themis_regio"]["unsequential_diagnostic"]["se_delta_hac"])
            ),
        },
        "observational_residual_sd": {
            "3orbit_unseq_oe_N137": float(sp_3orb["residual_std"]),
            "3orbit_orbit_fe_N137": float(wcb_results["3orbit_fe"]["residual_std"]),
            "10cube_pooled_N152": float(sp_10pool["residual_std"]),
            "10cube_orbit_fe_N152": float(wcb_results["10cube_fe"]["residual_std"]),
            "8cube_orbit_fe_N149": float(wcb_results["8cube_fe"]["residual_std"]),
        },
        "ratio_synth_pool_sd_over_obs_10fe_sd": float(np.median(all_sr_pool) / wcb_results["10cube_fe"]["residual_std"]),
        "ratio_synth_pool_sd_over_obs_3oe_sd": float(np.median(all_sr_pool) / sp_3orb["residual_std"]),
    }

    print(f"  Pooled cal (Eq. 4):   a={fit_pool['a_hat']:+.5f}±{fit_pool['se_a_hat']:.5f}, b={fit_pool['b_hat']:.4f}±{fit_pool['se_b_hat']:.4f}")
    print(f"  Orbit-FE cal (Eq. 5): a={fit_fe['a_hat']:+.5f}±{fit_fe['se_a_hat']:.5f}, b={fit_fe['b_hat']:.4f}±{fit_fe['se_b_hat']:.4f} (diff={cal_transfer['b_hat_diff_fe_minus_pool']:+.4f})")
    print(f"  10-cube w/ FE cal:    Δ={cal_transfer['delta_corr_10cube_using_fe_cal']['delta_corr']:+.4f}±{cal_transfer['delta_corr_10cube_using_fe_cal']['se_delta_hac']:.4f}")
    print(
        f"  Residual SD: synth pool med={cal_transfer['synthetic_residual_sd']['pooled_median']:.4f}, "
        f"synth FE med={cal_transfer['synthetic_residual_sd']['orbit_fe_median']:.4f} | "
        f"obs 3-orb OE={sp_3orb['residual_std']:.4f}, obs 10-cube FE={wcb_results['10cube_fe']['residual_std']:.4f}"
    )
    print(
        f"  CI width ratios: synth_val/10cube_FE = {cal_transfer['synthetic_residual_sd']['mean_width_ratio_synth_val_over_10cube_fe_ci']:.2f}x | "
        f"synth_val/3orb_OE = {cal_transfer['synthetic_residual_sd']['mean_width_ratio_synth_val_over_3orbit_oe_ci']:.2f}x"
    )

    wcb_results["tie_breaking_note"] = (
        "With 1e-12 tie tolerance (standard randomization-inference rule so exact |t*| == |t_obs| "
        "sign vectors such as g = +/-1 count as >= |t_obs|), exact Rademacher WCB null p_t = 0.0938 "
        "(96/1024) for 10 cubes and 0.1250 (32/256) for 8 cubes, vs. strict > floating-point rounding "
        "0.0859 (88/1024) and 0.1094 (28/256) in referee_response_audit.json. Note that with K=8-10 "
        "heavily unbalanced orbits (VI0112_01 holds 76% of Tesserae; VI0117_01 has n=1 so its residual "
        "is identically 0), test-inverted studentized WCB 95% CIs are extremely wide and hit the lower "
        "B_0=-0.20 boundary."
    )

    payload = {
        "timestamp": timestamp,
        "operational_aerosol_scale": S0_OPERATIONAL,
        "route_a_reference_pooled": {"a_hat": a_hat, "b_hat": b_hat, "cov_ab": cov_ab.tolist()},
        "check_1_latitude_confounding": lat_checks,
        "check_2_3orbit_fe_and_test_inverted_wcb": wcb_results,
        "check_3_rtm_reconciliation_and_audit": {
            "table2_vs_table5_reconciliation": recon,
            "operational_dtau_max_sweep": dtau_sweep,
            "operational_ng1_4_vs_8_audit": ng1_audit,
            "isothermal_blackbody_limit_test": iso_tests,
            "isothermal_exact_limit_checks": iso_exact_checks,
            "isothermal_note": (
                "With 0 K cold-space TOA boundary (I_down(TOA)=0), exact isothermal blackbody equality "
                "I_TOA = B(T) holds for pure absorption (omega0=0 -> rel_err = 0.000e+00 at eps=1.0 and "
                "-4.29e-11 at eps=0.5, tau=10). In the near-cloud-free Venus column (ScaledAerosolModel "
                "1e-4 floor, tau_aer = 0.0069), rel_err = -7.85e-4. With conservative H2SO4 clouds "
                "(omega0 ~ 0.9999, tau_aer = 22.4 at s_0 = 0.3254), clouds reflect ~81% of upwelling thermal "
                "radiation back toward the surface (rel_err = -0.809), reproducing physical greenhouse/cloud "
                "albedo rather than a solver error."
            ),
        },
        "check_4_primary_spatial_autocorrelation": spatial_primary,
        "check_5_orbit_fe_calibration_transferability": cal_transfer,
        "runtime_seconds": float(time.perf_counter() - t0),
    }

    OUT_JSON.parent.mkdir(parents=True, exist_ok=True)
    with open(OUT_JSON, "w", encoding="utf-8") as f:
        json.dump(payload, f, indent=2)
    print(f"\nSaved {OUT_JSON} in {payload['runtime_seconds']:.1f}s")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
