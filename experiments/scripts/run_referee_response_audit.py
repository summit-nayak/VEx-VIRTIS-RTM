#!/usr/bin/env python3
"""Referee Response Audit on the Converged (nit=100) 1.02 um Pipeline.

Addresses three key peer-review critiques:
  1. Outlier-Orbit Drop (8-cube subset dropping VI0110_01 & VI0111_01) +
     Rademacher Wild-Cluster Bootstrap (clustered by orbit, B=10,000 AND exact
     2^K enumeration) compared directly against Conley Spatial HAC (L=100 km).
  2. Non-Circular (Cross-Model) Validation & Prior/Correlation-Length Sensitivity:
     - Cross-model Route A test: Nature = Fedorova2015ContinuumModel vs.
       Retrieval = Bezard2011ContinuumModel (explicitly noting that both share
       k_cont = 0.50e-9 cm^-1 amagat^-2 at 1.02 um, so we ALSO run 0.80x and
       1.25x 1.02 um continuum-opacity mismatch stress tests and report the
       1.10/1.18 um divergence).
     - Compact sensitivity sweep of Route A calibration slope b_hat across:
         * eps_prior   in {0.75, 0.80, 0.85}
         * sigma_cloud in {0.04, 0.06, 0.10}
         * L_corr      in {150, 300, 500} km
  3. Multi-Footprint Jacobian Diagnostic across all N=137 common-support
     footprints:
     - Single-window (1.02 um) and two-window (1.02 + 1.74 um) collinearity
       angle theta between d(ln I)/d(eps) and d(ln I)/d(ln s_cloud).
     - Reports median and 5th-95th percentile range (plus |J_c/J_eps| ratio).

Saves all results to results/runs/referee_response_audit.json and prints a
concise summary table.
"""

from __future__ import annotations

import argparse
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
import rasterio
from scipy import stats

REPO_ROOT = Path(__file__).resolve().parents[2]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from experiments.scripts.fast_thermal_solver import enable_exact_sparse_solver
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
    compute_pairwise_distances,
    generate_spatially_correlated_cloud_fields,
)
from experiments.scripts.run_t500_route_a_calibration import (
    SIGMA_CLOUD_PRIOR_ATM,
    compute_delta_method_variance,
    fit_elevation_adjusted_ols,
)
from venus_rt.aerosol import (
    ModalSizeDistribution,
    SulfuricAcidRefractiveIndex,
    VenusAerosolModel,
    generate_aerosol_lookup_table,
)
from venus_rt.atmosphere import build_venus_atmosphere
from venus_rt.forward import VenusNightsideForwardConfig, VenusNightsideForwardModel
from venus_rt.pds.data_models import VIRTISPixelGeometry
from venus_rt.retrieval import (
    RetrievalConfig,
    RetrievalState,
    ScaledAerosolModel,
    VIRTISForwardModelWrapper,
    WINDOW_CONFIGS,
    solve_optimal_estimation,
)
from venus_rt.spectroscopy import (
    Bezard2011ContinuumModel,
    Fedorova2015ContinuumModel,
    compute_continuum_optical_depth,
)

# Pickle compatibility
sys.modules["__main__"].FootprintSurrogateModel = FootprintSurrogateModel

DATA_DIR = REPO_ROOT / "data"
VIRTIS_DIR = DATA_DIR / "virtis"
RUNS_DIR = REPO_ROOT / "results" / "runs"

ORBITS_3 = ["VI0112_01", "VI0113_01", "VI0114_01"]
ORBITS_10 = [
    "VI0106_01",
    "VI0107_01",
    "VI0110_01",
    "VI0111_01",
    "VI0112_01",
    "VI0113_01",
    "VI0114_01",
    "VI0115_01",
    "VI0116_01",
    "VI0117_01",
]
OUTLIER_ORBITS = {"VI0110_01", "VI0111_01"}
NIT_TARGET = 100
BLUR_SCALE_KM = 100.0
WCB_DRAWS = 10_000
SWEEP_DELTAS = [-0.06, 0.00, 0.03, 0.06]
SWEEP_BASE_EPS = 0.80


def _fit_conley_hac(X: np.ndarray, y: np.ndarray, dist_km: np.ndarray, blur_scale_km: float = BLUR_SCALE_KM):
    n, p = X.shape
    df = max(n - p, 1)
    beta, _, _, _ = np.linalg.lstsq(X, y, rcond=None)
    resid = y - X @ beta
    s_sq = float(np.sum(resid**2) / df)
    inv_XtX = np.linalg.pinv(X.T @ X)
    se_ols = np.sqrt(np.maximum(np.diag(s_sq * inv_XtX), 1.0e-16))
    K = np.exp(-dist_km / blur_scale_km)
    Xr = X * resid[:, None]
    Omega = Xr.T @ (K @ Xr)
    cov_hac = inv_XtX @ Omega @ inv_XtX
    se_hac = np.sqrt(np.maximum(np.diag(cov_hac), 1.0e-16))
    return beta, resid, s_sq, se_ols, se_hac, cov_hac


def _cluster_se(X: np.ndarray, resid: np.ndarray, cluster_ids: np.ndarray, k_clusters: int, col_idx: int) -> float:
    """CR1-scaled Liang-Zeger cluster-robust standard error for coefficient col_idx."""
    n, p = X.shape
    inv_XtX = np.linalg.pinv(X.T @ X)
    meat = np.zeros((p, p), dtype=np.float64)
    for k in range(k_clusters):
        mk = cluster_ids == k
        s_k = np.sum(X[mk] * resid[mk, None], axis=0)
        meat += np.outer(s_k, s_k)
    dof_scale = (k_clusters / max(k_clusters - 1, 1)) * ((n - 1) / max(n - p, 1))
    cov_cl = dof_scale * (inv_XtX @ meat @ inv_XtX)
    return float(np.sqrt(max(cov_cl[col_idx, col_idx], 1.0e-16)))


def run_orbit_fe_and_wcb(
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
    seed: int = 2026,
) -> Dict[str, Any]:
    """Fit Orbit-FE model + Conley HAC + Rademacher Wild-Cluster Bootstrap (B=10,000 + exact 2^K)."""
    u_orbs = [o for o in ORBITS_10 if np.any(orbits == o)]
    K = len(u_orbs)
    n = len(orbits)
    cluster_ids = np.array([u_orbs.index(o) for o in orbits], dtype=np.int64)
    D = np.column_stack([(orbits == o).astype(float) for o in u_orbs])
    X = np.column_stack([D, G, alts])
    X_r = np.column_stack([D, alts])  # Restricted H0: B_FE = 0
    g_col = K
    dist_km = compute_pairwise_distances(lats, lons)

    beta, resid, s_sq, se_ols, se_hac, _ = _fit_conley_hac(X, eps, dist_km, BLUR_SCALE_KM)
    B_obs = float(beta[g_col])
    se_B_ols = float(se_ols[g_col])
    se_B_hac = float(se_hac[g_col])
    se_B_cl = _cluster_se(X, resid, cluster_ids, K, g_col)
    t_cl_obs = float(B_obs / se_B_cl)

    # Calibrated contrast using Route A (a_hat, b_hat, Cov_ab)
    dc_fe = float((B_obs - a_hat) / b_hat)
    se_dc_hac = float(np.sqrt(compute_delta_method_variance(B_obs, se_B_hac**2, a_hat, b_hat, cov_ab)))
    ci_dc_hac = [float(dc_fe - 1.96 * se_dc_hac), float(dc_fe + 1.96 * se_dc_hac)]
    p_hac = float(2.0 * stats.norm.sf(abs(dc_fe / se_dc_hac)))

    # Restricted fit under H0: B_FE = 0
    beta_r, _, _, _ = np.linalg.lstsq(X_r, eps, rcond=None)
    yhat_r = X_r @ beta_r
    resid_r = eps - yhat_r
    yhat_u = X @ beta

    # Projection matrix onto G_col (vectorized fast OLS for B_FE* across all draws at once!)
    inv_XtX = np.linalg.pinv(X.T @ X)
    M_row = (inv_XtX @ X.T)[g_col, :]  # (n,), B* = M_row @ y*
    # Since M_row @ yhat_r = 0 identically for H0, B_r* = (M_row * resid_r) @ g[cluster_ids]
    w_r = np.array([np.sum(M_row[cluster_ids == k] * resid_r[cluster_ids == k]) for k in range(K)])
    w_u = np.array([np.sum(M_row[cluster_ids == k] * resid[cluster_ids == k]) for k in range(K)])

    # Fast exact cluster-score matrix for studentized t*:
    # For each draw g (K,), e* = resid_r * g_i - X @ (inv_XtX @ X.T @ (resid_r * g_i))
    H_resid = np.eye(n) - X @ (inv_XtX @ X.T)
    # Cluster score matrix of shape (n, K) for restricted and unrestricted residuals
    R_r_basis = H_resid @ (resid_r[:, None] * D)  # col k is residuals after projecting D_k * resid_r
    # Precompute cluster score vectors S_k(g) = sum_m C_{k,m} * g_m
    C_r = np.zeros((K, X.shape[1], K), dtype=np.float64)
    for k in range(K):
        mk = cluster_ids == k
        C_r[k] = X[mk].T @ R_r_basis[mk]  # (p, K)
    dof_scale = (K / max(K - 1, 1)) * ((n - 1) / max(n - X.shape[1], 1))
    # Scalar row vector v = sqrt(dof_scale) * inv_XtX[g_col, :]
    v_row = np.sqrt(dof_scale) * inv_XtX[g_col, :]  # (p,)
    # For draw g, cluster k score projection is (v_row @ C_r[k]) @ g
    V_r = np.einsum("p,kpm->km", v_row, C_r)  # (K, K)

    def _eval_wcb_batch(G_mat: np.ndarray) -> Tuple[np.ndarray, np.ndarray, np.ndarray]:
        # G_mat: (M, K) with entries in {-1, +1}
        b_r = G_mat @ w_r  # (M,)
        sc_r = G_mat @ V_r.T  # (M, K)
        se_r = np.sqrt(np.maximum(np.sum(sc_r**2, axis=1), 1.0e-16))
        t_r = b_r / se_r
        b_u = B_obs + (G_mat @ w_u)
        return b_r, t_r, b_u

    # 1. Monte Carlo Rademacher WCB (B = 10,000)
    rng = np.random.default_rng(seed)
    G_mc = rng.choice([-1.0, 1.0], size=(WCB_DRAWS, K))
    b_r_mc, t_r_mc, b_u_mc = _eval_wcb_batch(G_mc)
    p_wcb_mc_t = float(np.mean(np.abs(t_r_mc) >= abs(t_cl_obs)))
    p_wcb_mc_b = float(np.mean(np.abs(b_r_mc) >= abs(B_obs)))
    ci_B_wcb_raw = [float(np.percentile(b_u_mc, 2.5)), float(np.percentile(b_u_mc, 97.5))]

    # Propagate unrestricted WCB + Route A (a_hat, b_hat) uncertainty into Delta_corr,FE 95% CI
    ab_draws = rng.multivariate_normal([a_hat, b_hat], cov_ab, size=WCB_DRAWS)
    dc_wcb_draws = (b_u_mc - ab_draws[:, 0]) / ab_draws[:, 1]
    ci_dc_wcb = [float(np.percentile(dc_wcb_draws, 2.5)), float(np.percentile(dc_wcb_draws, 97.5))]
    p_wcb_mc_dc = float(2.0 * min(np.mean(dc_wcb_draws <= 0.0), np.mean(dc_wcb_draws >= 0.0)))

    # 2. Exact enumeration over all 2^K Rademacher vectors (since K <= 10 -> 1024 or 256!)
    G_exact = np.array(list(itertools.product([-1.0, 1.0], repeat=K)), dtype=np.float64)
    b_r_ex, t_r_ex, b_u_ex = _eval_wcb_batch(G_exact)
    p_wcb_exact_t = float(np.mean(np.abs(t_r_ex) >= abs(t_cl_obs)))
    p_wcb_exact_b = float(np.mean(np.abs(b_r_ex) >= abs(B_obs)))

    # Cross-check one direct refit against vectorized B* and t*
    y_chk = yhat_r + resid_r * G_exact[0, cluster_ids]
    b_chk = float(np.linalg.lstsq(X, y_chk, rcond=None)[0][g_col])
    assert abs(b_chk - b_r_ex[0]) < 1.0e-12, f"WCB fast B* mismatch: {b_chk} vs {b_r_ex[0]}"

    return {
        "label": label,
        "n_footprints": int(n),
        "n_plains": int(np.sum(G == 1.0)),
        "n_tesserae": int(np.sum(G == 0.0)),
        "n_orbits": int(K),
        "orbits": u_orbs,
        "B_FE": B_obs,
        "se_B_ols": se_B_ols,
        "se_B_hac": se_B_hac,
        "se_B_cluster_cr1": se_B_cl,
        "t_cluster_cr1": t_cl_obs,
        "residual_std": float(np.sqrt(s_sq)),
        "beta_z_km_inv": float(beta[K + 1]),
        "delta_corr_fe": dc_fe,
        "se_delta_corr_hac": se_dc_hac,
        "ci_95_delta_hac": ci_dc_hac,
        "p_value_hac": p_hac,
        "wcb_rademacher": {
            "B_draws": int(WCB_DRAWS),
            "exact_n_vectors": int(G_exact.shape[0]),
            "p_null_studentized_mc": p_wcb_mc_t,
            "p_null_unstudentized_mc": p_wcb_mc_b,
            "p_null_studentized_exact": p_wcb_exact_t,
            "p_null_unstudentized_exact": p_wcb_exact_b,
            "ci_95_B_FE_unrestricted_mc": ci_B_wcb_raw,
            "ci_95_delta_corr_unrestricted_mc": ci_dc_wcb,
            "p_two_sided_delta_corr_mc": p_wcb_mc_dc,
        },
    }


# Worker globals for fast nit=100 surrogate / Jacobian evaluation
_G_ATM = None
_G_AER_102 = None
_G_AER_174 = None
_G_BEZ = None
_G_FED = None


def _init_worker() -> None:
    global _G_ATM, _G_AER_102, _G_AER_174, _G_BEZ, _G_FED
    enable_exact_sparse_solver(min_nit=50)
    _G_ATM = build_venus_atmosphere()
    _G_BEZ = Bezard2011ContinuumModel()
    _G_FED = Fedorova2015ContinuumModel()
    pw = SulfuricAcidRefractiveIndex.from_palmer_williams_1975()
    lut_102 = generate_aerosol_lookup_table(
        wavenumbers_cm_inv=np.linspace(8000.0, 10000.0, 11),
        refractive_index=pw,
        modes=[ModalSizeDistribution.mode_1(), ModalSizeDistribution.mode_2(), ModalSizeDistribution.mode_3()],
        n_radii=30,
        n_moments=8,
    )
    lut_174 = generate_aerosol_lookup_table(
        wavenumbers_cm_inv=np.linspace(5500.0, 6000.0, 11),
        refractive_index=pw,
        modes=[ModalSizeDistribution.mode_1(), ModalSizeDistribution.mode_2(), ModalSizeDistribution.mode_3()],
        n_radii=30,
        n_moments=8,
    )
    _G_AER_102 = VenusAerosolModel(lookup_table=lut_102)
    _G_AER_174 = VenusAerosolModel(lookup_table=lut_174)


def _cross_model_surr_worker(item: Tuple[dict, str, float, float]) -> FootprintSurrogateModel:
    """Build surrogate with Bezard2011 nominal retrieval and Fedorova2015 (*fed_scale) Nature."""
    task, unit, z_km, fed_scale = item
    ch_waves = np.array(task["channels_1.02um"], dtype=np.float64)
    ch_wns = 10000.0 / ch_waves
    nom_scale = WINDOW_CONFIGS["1.02um"].default_aerosol_scale
    geom = VIRTISPixelGeometry(
        latitude_deg=task["lat"],
        longitude_deg=task["lon"],
        incidence_angle_deg=task["incidence_angle"],
        emission_angle_deg=task["emission_angle"],
        phase_angle_deg=task["phase_angle"],
        surface_elevation_m=task["virtis_elevation_m"],
    )
    gas_tau_bez = compute_continuum_optical_depth(_G_ATM.layers, ch_wns, model=_G_BEZ)
    gas_tau_fed = compute_continuum_optical_depth(_G_ATM.layers, ch_wns, model=_G_FED) * fed_scale
    t_surf_nat = NOMINAL_SURFACE_TEMP_K + LAPSE_RATE_PERTURBATION_K_PER_KM * z_km
    cont_nat = CONTINUUM_BASE_PERTURBATION + CONTINUUM_ALT_SLOPE_PER_KM * z_km
    gas_tau_nat = gas_tau_fed * cont_nat

    fc_nom = VenusNightsideForwardConfig(
        atmosphere=_G_ATM,
        aerosol_model=ScaledAerosolModel(_G_AER_102, nom_scale),
        surface_emissivity=0.80,
        surface_temperature_k=NOMINAL_SURFACE_TEMP_K,
        emission_angle_deg=task["emission_angle"],
        ng1=4,
        nit=NIT_TARGET,
        dtau_max=0.30,
    )
    w_nom = VIRTISForwardModelWrapper(VenusNightsideForwardModel(fc_nom), ch_waves, geometry=geom, gas_optical_depth=gas_tau_bez)

    def nat_builder(cloud_mult: float) -> VIRTISForwardModelWrapper:
        fc_nat = VenusNightsideForwardConfig(
            atmosphere=_G_ATM,
            aerosol_model=ScaledAerosolModel(_G_AER_102, nom_scale * cloud_mult),
            surface_emissivity=0.80,
            surface_temperature_k=t_surf_nat,
            emission_angle_deg=task["emission_angle"],
            ng1=4,
            nit=NIT_TARGET,
            dtau_max=0.30,
        )
        return VIRTISForwardModelWrapper(VenusNightsideForwardModel(fc_nat), ch_waves, geometry=geom, gas_optical_depth=gas_tau_nat)

    return FootprintSurrogateModel(w_nom, nat_builder, ch_waves, z_km, unit)


def _eval_seq_ensemble(
    surr_pkl: str,
    supp_G: np.ndarray,
    supp_alts: np.ndarray,
    dist_all: np.ndarray,
    supp_idx: np.ndarray,
    eps_prior: float,
    sigma_cloud: float,
    l_corr_km: float,
    r_per_delta: int,
    seed_base: int,
    cal_ab: Tuple[float, float, np.ndarray] | None = None,
) -> Dict[str, Any]:
    with open(surr_pkl, "rb") as f:
        surrogates = pickle.load(f)
    n_supp = len(supp_G)
    deltas_all, b_all, se_all = [], [], []
    cov_flags, biases = [], []
    for gi, dt in enumerate(SWEEP_DELTAS):
        cf = generate_spatially_correlated_cloud_fields(
            dist_all, r_per_delta, l_corr_km, CLOUD_SIGMA, seed=seed_base + gi * 1000
        )[supp_idx, :]
        for r in range(r_per_delta):
            rng = np.random.default_rng(seed_base + 50000 + gi * 1000 + r)
            eps_ret = np.zeros(n_supp, dtype=np.float64)
            for i in range(n_supp):
                et = float(SWEEP_BASE_EPS + dt) if supp_G[i] > 0.5 else float(SWEEP_BASE_EPS)
                cm = float(np.clip(CLOUD_BASE_PERTURBATION + cf[i, r], 0.80, 1.30))
                yc = surrogates[i].evaluate_nature(et, cm)
                ym = yc + rng.normal(0.0, np.maximum(1.0e-3, 0.10 * np.abs(yc)))
                mu_c = float(np.log(cm) + rng.normal(0.0, sigma_cloud))
                cfg = RetrievalConfig(
                    prior_state=RetrievalState(emissivity=eps_prior, ln_cloud_scale=mu_c),
                    prior_emissivity_std=0.20,
                    prior_ln_cloud_std=sigma_cloud,
                    ner_floor=1.0e-3,
                    relative_radiometric_err=0.10,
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
            _, b_v, _, se_v, _ = fit_elevation_adjusted_ols(eps_ret, supp_G, supp_alts)
            deltas_all.append(dt)
            b_all.append(b_v)
            se_all.append(se_v)
            if cal_ab is not None:
                a0, b0, cov0 = cal_ab
                dc = (b_v - a0) / b0
                sd = float(np.sqrt(compute_delta_method_variance(b_v, se_v**2, a0, b0, cov0)))
                cov_flags.append((dc - 1.96 * sd <= dt) and (dt <= dc + 1.96 * sd))
                biases.append(dc - dt)

    d_arr = np.array(deltas_all, dtype=np.float64)
    b_arr = np.array(b_all, dtype=np.float64)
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
        "attenuation_pct": float(100.0 * (1.0 - ab[1])),
    }
    if cal_ab is not None:
        out["coverage_pct_at_frozen_cal"] = float(100.0 * np.mean(cov_flags))
        out["median_bias_at_frozen_cal"] = float(np.median(biases))
    return out


def _sweep_worker(params: Tuple) -> Dict[str, Any]:
    name, surr_pkl, supp_G, supp_alts, dist_all, supp_idx, eps_prior, sigma_cloud, l_corr_km, r_per_delta, seed_base, cal_ab = params
    res = _eval_seq_ensemble(surr_pkl, supp_G, supp_alts, dist_all, supp_idx, eps_prior, sigma_cloud, l_corr_km, r_per_delta, seed_base, cal_ab)
    res["name"] = name
    res["eps_prior"] = float(eps_prior)
    res["sigma_cloud"] = float(sigma_cloud)
    res["L_corr_km"] = float(l_corr_km)
    return res


def _jacobian_worker(task: dict) -> Dict[str, Any]:
    """Compute central FD Jacobians at 1.02 um and 1.74 um for one footprint at nit=100."""
    ch_102 = np.array(task["channels_1.02um"], dtype=np.float64)
    wn_102 = 10000.0 / ch_102
    ch_174 = np.array([1.740], dtype=np.float64)
    wn_174 = 10000.0 / ch_174

    gtau_102 = compute_continuum_optical_depth(_G_ATM.layers, wn_102, model=_G_BEZ)
    gtau_174 = compute_continuum_optical_depth(_G_ATM.layers, wn_174, model=_G_BEZ)
    geom = VIRTISPixelGeometry(
        latitude_deg=task["lat"],
        longitude_deg=task["lon"],
        incidence_angle_deg=task["incidence_angle"],
        emission_angle_deg=task["emission_angle"],
        phase_angle_deg=task["phase_angle"],
        surface_elevation_m=task["virtis_elevation_m"],
    )

    def _jac_window(aer_base, scale0: float, waves: np.ndarray, gtau: np.ndarray) -> Tuple[np.ndarray, np.ndarray]:
        fc = VenusNightsideForwardConfig(
            atmosphere=_G_ATM,
            aerosol_model=ScaledAerosolModel(aer_base, scale0),
            surface_emissivity=0.80,
            surface_temperature_k=NOMINAL_SURFACE_TEMP_K,
            emission_angle_deg=task["emission_angle"],
            ng1=4,
            nit=NIT_TARGET,
            dtau_max=0.30,
        )
        w = VIRTISForwardModelWrapper(VenusNightsideForwardModel(fc), waves, geometry=geom, gas_optical_depth=gtau)
        deps = 0.05
        dlns = 0.05
        y_ep = w.evaluate(RetrievalState(emissivity=0.80 + deps, ln_cloud_scale=0.0))
        y_em = w.evaluate(RetrievalState(emissivity=0.80 - deps, ln_cloud_scale=0.0))
        y_cp = w.evaluate(RetrievalState(emissivity=0.80, ln_cloud_scale=+dlns))
        y_cm = w.evaluate(RetrievalState(emissivity=0.80, ln_cloud_scale=-dlns))
        j_e = (np.log(y_ep) - np.log(y_em)) / (2.0 * deps)
        j_c = (np.log(y_cp) - np.log(y_cm)) / (2.0 * dlns)
        return j_e, j_c

    je_102, jc_102 = _jac_window(_G_AER_102, WINDOW_CONFIGS["1.02um"].default_aerosol_scale, ch_102, gtau_102)
    je_174, jc_174 = _jac_window(_G_AER_174, 0.50, ch_174, gtau_174)

    def _angle_deg(v1: np.ndarray, v2: np.ndarray) -> float:
        cos_t = float(np.dot(v1, v2) / max(np.linalg.norm(v1) * np.linalg.norm(v2), 1.0e-30))
        return float(np.degrees(np.arccos(np.clip(cos_t, -1.0, 1.0))))

    # Angle between J_eps and J_cloud vectors (180 deg = exact anti-parallel degeneracy!)
    theta_1win = _angle_deg(je_102, jc_102)
    theta_2win = _angle_deg(np.concatenate([je_102, je_174]), np.concatenate([jc_102, jc_174]))
    # Also acute separation angle min(theta, 180-theta) (0 deg = fully collinear)
    sep_1win = float(min(theta_1win, 180.0 - theta_1win))
    sep_2win = float(min(theta_2win, 180.0 - theta_2win))

    return {
        "emission_angle_deg": float(task["emission_angle"]),
        "theta_1win_deg": theta_1win,
        "theta_2win_deg": theta_2win,
        "collinear_sep_1win_deg": sep_1win,
        "collinear_sep_2win_deg": sep_2win,
        "je_102_mean": float(np.mean(je_102)),
        "jc_102_mean": float(np.mean(jc_102)),
        "ratio_102": float(np.mean(np.abs(jc_102 / je_102))),
        "je_174": float(je_174[0]),
        "jc_174": float(jc_174[0]),
        "ratio_174": float(abs(jc_174[0] / je_174[0])),
    }


def _pct_summary(arr: np.ndarray) -> Dict[str, float]:
    return {
        "min": float(np.min(arr)),
        "p05": float(np.percentile(arr, 5)),
        "median": float(np.median(arr)),
        "p95": float(np.percentile(arr, 95)),
        "max": float(np.max(arr)),
    }


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--workers", type=int, default=min(os.cpu_count() or 1, 4))
    parser.add_argument("--r-per-delta", type=int, default=50)
    args = parser.parse_args()

    t0 = time.perf_counter()
    print("=" * 86)
    print("REFEREE RESPONSE AUDIT — CONVERGED (nit=100) 1.02 um PIPELINE")
    print("=" * 86)

    # Load existing nit=100 artifacts
    t500_sum = json.load(open(RUNS_DIR / "t500_route_a_summary.json"))
    t500_data = np.load(RUNS_DIR / "t500_route_a_data.npz", allow_pickle=True)
    t560_data = np.load(RUNS_DIR / "t560_ten_cube_expansion_data.npz", allow_pickle=True)
    t470_data = np.load(RUNS_DIR / "t470_monte_carlo_data.npz", allow_pickle=True)
    t420_data = np.load(RUNS_DIR / "t420_multi_window_mosaic_data.npz", allow_pickle=True)

    a_hat = float(t500_sum["calibration"]["a_hat"])
    b_hat = float(t500_sum["calibration"]["b_hat"])
    cov_ab = np.array(t500_sum["calibration"]["cov_ab"], dtype=np.float64)

    # ------------------------------------------------------------------
    # PART 1: Outlier-Orbit Drop (8-Cube Subset) + Wild-Cluster Bootstrap
    # ------------------------------------------------------------------
    print("\n[1/4] Orbit-FE Outlier Drop (VI0110_01, VI0111_01) & Rademacher WCB (B=10,000 + exact 2^K)...")
    so = t560_data["supp_orbits"]
    sl = t560_data["supp_lats"]
    slo = t560_data["supp_lons"]
    sa = t560_data["supp_alts"]
    se10 = t560_data["supp_eps"]
    sG = t560_data["supp_G"]

    wcb_10 = run_orbit_fe_and_wcb(so, sl, slo, sa, se10, sG, a_hat, b_hat, cov_ab, "10-Cube Orbit-FE", seed=202610)
    m8 = ~np.isin(so, list(OUTLIER_ORBITS))
    wcb_8 = run_orbit_fe_and_wcb(so[m8], sl[m8], slo[m8], sa[m8], se10[m8], sG[m8], a_hat, b_hat, cov_ab, "8-Cube Clean Orbit-FE", seed=202608)

    for w in (wcb_10, wcb_8):
        wc = w["wcb_rademacher"]
        print(
            f"  {w['label']:22s} (N={w['n_footprints']}, K={w['n_orbits']}): "
            f"Delta_FE={w['delta_corr_fe']:+.4f} | HAC 95% CI [{w['ci_95_delta_hac'][0]:+.4f}, {w['ci_95_delta_hac'][1]:+.4f}] (p={w['p_value_hac']:.2e}) | "
            f"WCB 95% CI [{wc['ci_95_delta_corr_unrestricted_mc'][0]:+.4f}, {wc['ci_95_delta_corr_unrestricted_mc'][1]:+.4f}] "
            f"(p_t_mc={wc['p_null_studentized_mc']:.4f}, p_t_exact={wc['p_null_studentized_exact']:.4f}, p_b_exact={wc['p_null_unstudentized_exact']:.4f})"
        )

    # ------------------------------------------------------------------
    # PART 2: Non-Circular Cross-Model Validation (Fedorova2015 vs Bezard2011)
    # ------------------------------------------------------------------
    print("\n[2/4] Cross-Model Validation (Nature=Fedorova2015 vs Retrieval=Bezard2011)...")
    cal_files_3 = [VIRTIS_DIR / f"{c}.CAL" for c in ORBITS_3]
    with rasterio.open(DEFAULT_MAGELLAN_TIF) as src:
        mag = src.read(1)
        tasks_3 = extract_multi_window_tasks_from_cubes(cal_files_3, src, mag)

    supp_idx = t470_data["support_indices"]
    supp_units = t470_data["support_units"]
    supp_alts = t470_data["support_alts_km"]
    supp_G = (supp_units == "Regional Volcanic Plains").astype(float)
    supp_tasks = [tasks_3[i] for i in supp_idx]
    dist_all_3 = compute_pairwise_distances(t420_data["latitudes"], t420_data["longitudes"])

    # Compute column optical depth note
    atm_tmp = build_venus_atmosphere()
    bez_tau = compute_continuum_optical_depth(atm_tmp.layers, np.array([9780.0, 9080.0, 8480.0, 5750.0]), model=Bezard2011ContinuumModel()).sum(0)
    fed_tau = compute_continuum_optical_depth(atm_tmp.layers, np.array([9780.0, 9080.0, 8480.0, 5750.0]), model=Fedorova2015ContinuumModel()).sum(0)

    cross_results = {}
    for tag, fed_scale in [("fedorova_1.00x", 1.00), ("fedorova_0.80x", 0.80), ("fedorova_1.25x", 1.25)]:
        t_cm = time.perf_counter()
        items = [(supp_tasks[i], str(supp_units[i]), float(supp_alts[i]), fed_scale) for i in range(len(supp_idx))]
        with mp.Pool(processes=args.workers, initializer=_init_worker) as pool:
            surrs = list(pool.imap(_cross_model_surr_worker, items, chunksize=2))
        tmp_pkl = RUNS_DIR / f"_tmp_cross_{tag}.pkl"
        with open(tmp_pkl, "wb") as f:
            pickle.dump(surrs, f)
        res = _eval_seq_ensemble(
            str(tmp_pkl), supp_G, supp_alts, dist_all_3, supp_idx,
            eps_prior=0.85, sigma_cloud=SIGMA_CLOUD_PRIOR_ATM, l_corr_km=CLOUD_CORRELATION_LENGTH_KM,
            r_per_delta=args.r_per_delta, seed_base=700000 + int(fed_scale * 100),
            cal_ab=(a_hat, b_hat, cov_ab),
        )
        tmp_pkl.unlink(missing_ok=True)
        cross_results[tag] = res
        print(
            f"  {tag:16s} ({time.perf_counter()-t_cm:.1f}s): a={res['a_hat']:+.5f}, b={res['b_hat']:.4f}±{res['se_b_hat']:.4f}, "
            f"frozen-cal 95% cov={res['coverage_pct_at_frozen_cal']:.1f}%, med_bias={res['median_bias_at_frozen_cal']:+.4f}"
        )

    # ------------------------------------------------------------------
    # PART 3: Prior & Correlation-Length Sensitivity Sweep of b_hat
    # ------------------------------------------------------------------
    print(f"\n[3/4] Sensitivity Sweep of b_hat (R={args.r_per_delta}/delta x 4 deltas = {args.r_per_delta*4} datasets each)...")
    surr_pkl = str(RUNS_DIR / "t470_surrogates_1.02um.pkl")
    sweep_specs = [
        ("eps_prior_0.75", 0.75, 0.08, 300.0, 810000),
        ("eps_prior_0.80", 0.80, 0.08, 300.0, 820000),
        ("eps_prior_0.85", 0.85, 0.08, 300.0, 830000),
        ("sigma_cloud_0.04", 0.85, 0.04, 300.0, 840000),
        ("sigma_cloud_0.06", 0.85, 0.06, 300.0, 850000),
        ("sigma_cloud_0.10", 0.85, 0.10, 300.0, 860000),
        ("L_corr_150km", 0.85, 0.08, 150.0, 870000),
        ("L_corr_300km", 0.85, 0.08, 300.0, 880000),
        ("L_corr_500km", 0.85, 0.08, 500.0, 890000),
    ]
    sweep_tasks = [
        (nm, surr_pkl, supp_G, supp_alts, dist_all_3, supp_idx, ep, sc, lc, args.r_per_delta, sd, None)
        for nm, ep, sc, lc, sd in sweep_specs
    ]
    t_sw = time.perf_counter()
    with mp.Pool(processes=args.workers) as pool:
        sweep_out = pool.map(_sweep_worker, sweep_tasks)
    for r in sweep_out:
        print(f"  {r['name']:18s}: a={r['a_hat']:+.5f}±{r['se_a_hat']:.5f}, b={r['b_hat']:.4f}±{r['se_b_hat']:.4f} (atten={r['attenuation_pct']:.1f}%)")
    print(f"  Sweep finished in {time.perf_counter()-t_sw:.1f}s")

    # ------------------------------------------------------------------
    # PART 4: Multi-Footprint Jacobian Collinearity Diagnostic (N=137)
    # ------------------------------------------------------------------
    print(f"\n[4/4] Multi-Footprint Jacobian Collinearity Diagnostic (N={len(supp_tasks)}, nit=100)...")
    t_j = time.perf_counter()
    with mp.Pool(processes=args.workers, initializer=_init_worker) as pool:
        jac_list = pool.map(_jacobian_worker, supp_tasks, chunksize=4)
    print(f"  Computed {len(jac_list)} footprint Jacobians in {time.perf_counter()-t_j:.1f}s")

    theta_1 = np.array([j["theta_1win_deg"] for j in jac_list])
    theta_2 = np.array([j["theta_2win_deg"] for j in jac_list])
    sep_1 = np.array([j["collinear_sep_1win_deg"] for j in jac_list])
    sep_2 = np.array([j["collinear_sep_2win_deg"] for j in jac_list])
    r102 = np.array([j["ratio_102"] for j in jac_list])
    r174 = np.array([j["ratio_174"] for j in jac_list])
    je102 = np.array([j["je_102_mean"] for j in jac_list])
    je174 = np.array([j["je_174"] for j in jac_list])
    em_arr = np.array([j["emission_angle_deg"] for j in jac_list])

    jac_summary = {
        "n_footprints": len(jac_list),
        "nit": NIT_TARGET,
        "ng1": 4,
        "dtau_max": 0.30,
        "emission_angle_deg": _pct_summary(em_arr),
        "theta_1win_1.02um_deg": _pct_summary(theta_1),
        "theta_2win_1.02_plus_1.74um_deg": _pct_summary(theta_2),
        "collinear_sep_1win_deg": _pct_summary(sep_1),
        "collinear_sep_2win_deg": _pct_summary(sep_2),
        "dlnI_deps_1.02um": _pct_summary(je102),
        "dlnI_deps_1.74um": _pct_summary(je174),
        "tradeoff_abs_Jc_over_Jeps_1.02um": _pct_summary(r102),
        "tradeoff_abs_Jc_over_Jeps_1.74um": _pct_summary(r174),
        "note": "theta is the raw angle between d(ln I)/d(eps) and d(ln I)/d(ln s_cloud) in [0, 180] deg (180 = exact anti-parallel degeneracy); collinear_sep = min(theta, 180-theta).",
    }
    print(f"  1-win (1.02 um)       theta: med={jac_summary['theta_1win_1.02um_deg']['median']:.2f} deg [p05={jac_summary['theta_1win_1.02um_deg']['p05']:.2f}, p95={jac_summary['theta_1win_1.02um_deg']['p95']:.2f}] (sep med={jac_summary['collinear_sep_1win_deg']['median']:.2f} deg)")
    print(f"  2-win (1.02+1.74 um)  theta: med={jac_summary['theta_2win_1.02_plus_1.74um_deg']['median']:.2f} deg [p05={jac_summary['theta_2win_1.02_plus_1.74um_deg']['p05']:.2f}, p95={jac_summary['theta_2win_1.02_plus_1.74um_deg']['p95']:.2f}] (sep med={jac_summary['collinear_sep_2win_deg']['median']:.2f} deg)")

    output = {
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "nit": NIT_TARGET,
        "surrogate_eps_grid": t500_sum.get("surrogate_eps_grid", [0.3, 0.4, 0.5, 0.6, 0.7, 0.8, 0.9, 1.0]),
        "route_a_reference": {"a_hat": a_hat, "b_hat": b_hat, "cov_ab": cov_ab.tolist()},
        "orbit_fe_and_wcb": {"ten_cube": wcb_10, "eight_cube_no_outliers": wcb_8},
        "cross_model_validation": {
            "column_tau_comparison": {
                "wavelengths_um": [1.022, 1.101, 1.179, 1.739],
                "bezard2011_col_tau": bez_tau.tolist(),
                "fedorova2015_col_tau": fed_tau.tolist(),
                "note": "Bezard2011 and Fedorova2015 share identical k_cont at 1.02 um (0.50e-9) and 1.74 um (5.50e-9), differing at 1.10 um (-36%) and 1.18 um (-43%); 0.80x and 1.25x 1.02 um stress tests probe genuine 1.02 um opacity mismatch.",
            },
            "ensembles": cross_results,
        },
        "sensitivity_sweep_b_hat": sweep_out,
        "multi_footprint_jacobian": jac_summary,
        "runtime_seconds": float(time.perf_counter() - t0),
    }

    out_path = RUNS_DIR / "referee_response_audit.json"
    with open(out_path, "w") as f:
        json.dump(output, f, indent=2)
    print(f"\nSaved {out_path} in {time.perf_counter()-t0:.1f}s")
    print("=" * 86)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
