#!/usr/bin/env python3
"""Comprehensive peer-review upgrade verification suite and publication figures.

Generates:
  - results/runs/chatgpt_review_upgrades.json
  - manuscript/figures/fig_themis_context_and_map.png
  - manuscript/figures/fig_solver_convergence_extended.png
  - manuscript/figures/fig_jacobian_degeneracy.png
  - manuscript/figures/fig_calibration_recovery.png
  - manuscript/figures/fig_contrast_forest_summary.png

Does NOT modify manuscript/main.tex or commit anything.
"""

from __future__ import annotations

from dataclasses import replace
from datetime import datetime, timezone
import json
import multiprocessing as mp
import os
from pathlib import Path
import pickle
import platform
import subprocess
import sys
import time
from typing import Any, Dict, List, Tuple

os.environ.setdefault("MPLCONFIGDIR", "/tmp/matplotlib_cache")

import matplotlib

matplotlib.use("Agg")
import matplotlib.patches as mpatches
import matplotlib.path as mpath
import matplotlib.pyplot as plt
import matplotlib.ticker as mticker
import numpy as np
import rasterio
import scipy
from scipy import sparse, stats
from scipy.sparse.linalg import LinearOperator, onenormest, splu, spsolve

REPO_ROOT = Path(__file__).resolve().parents[2]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from experiments.scripts.fast_thermal_solver import (
    _ORIG_SOLVER,
    _build_xk_rt_matrix,
    _get_q_full,
    _get_quad_and_indices,
    enable_exact_sparse_solver,
    solve_multilayer_thermal_exact_sparse,
)
from experiments.scripts.run_haus2014_benchmark import Haus2014CloudStratification
from experiments.scripts.run_referee_response_audit import (
    BLUR_SCALE_KM,
    ORBITS_3,
    ORBITS_10,
    OUTLIER_ORBITS,
    _fit_conley_hac,
    _init_worker as _init_jac_worker,
    _jacobian_worker as _exact_jac_worker,
)
from experiments.scripts.run_t420_multi_window_mosaic import (
    DEFAULT_MAGELLAN_TIF,
    extract_multi_window_tasks_from_cubes,
)
from experiments.scripts.run_t450_geopolygons import get_official_geological_polygons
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
from venus_rt.atmosphere import build_venus_atmosphere
from venus_rt.forward import VenusNightsideForwardConfig, VenusNightsideForwardModel
from venus_rt.forward.coupled_layer import compute_coupled_layer_properties
from venus_rt.forward.thermal_source import (
    compute_layer_planck_radiance,
    compute_surface_planck_radiance,
)
from venus_rt.pds.virtis_cube import load_virtis_m_cube
from venus_rt.retrieval.forward_wrapper import ScaledAerosolModel, WINDOW_CONFIGS
from venus_rt.retrieval.data_models import RetrievalState
from venus_rt.rt.multilayer.element_grid import multilayer_element_grid
from venus_rt.rt.multilayer.solver import _build_vertical_profile
from venus_rt.rt.thermal.planck import planck_wavelength_um
from venus_rt.spectroscopy import Bezard2011ContinuumModel, compute_continuum_optical_depth

# Pickle compatibility for t470_surrogates_1.02um.pkl
sys.modules["__main__"].FootprintSurrogateModel = FootprintSurrogateModel

RUNS_DIR = REPO_ROOT / "results" / "runs"
FIGS_DIR = REPO_ROOT / "manuscript" / "figures"
MAGELLAN_TIF = REPO_ROOT / "data" / "magellan" / "Venus_Magellan_Topography_Global_4641m_v02.tif"
OUT_JSON = RUNS_DIR / "chatgpt_review_upgrades.json"

S0_OP = float(WINDOW_CONFIGS["1.02um"].default_aerosol_scale)  # 0.3254
T_SURF_NOM = 735.3
EPS_NOM = 0.80
SUPPORT_Z_MIN = 0.52
SUPPORT_Z_MAX = 1.84
VENUS_RADIUS_KM = 6051.8
MAGELLAN_RADIUS_M = 6051000.0

# Published styling helpers
plt.rcParams.update({
    "font.family": "DejaVu Sans",
    "font.size": 9.5,
    "axes.titlesize": 10.5,
    "axes.titleweight": "bold",
    "axes.labelsize": 9.5,
    "xtick.labelsize": 8.5,
    "ytick.labelsize": 8.5,
    "legend.fontsize": 8.0,
    "figure.facecolor": "white",
    "axes.facecolor": "white",
    "savefig.facecolor": "white",
    "grid.alpha": 0.45,
    "grid.linestyle": ":",
    "grid.linewidth": 0.65,
})


def _fmt_south_ticks(ax, axis="y"):
    def _lbl(val, _pos):
        if val < 0:
            return f"{abs(val):.0f}°S"
        if val > 0:
            return f"{val:.0f}°N"
        return "0°"
    if axis == "y":
        ax.yaxis.set_major_formatter(mticker.FuncFormatter(_lbl))
    else:
        ax.xaxis.set_major_formatter(mticker.FuncFormatter(_lbl))


def _fmt_east_ticks(ax, axis="x"):
    def _lbl(val, _pos):
        return f"{val:.0f}°E"
    if axis == "x":
        ax.xaxis.set_major_formatter(mticker.FuncFormatter(_lbl))
    else:
        ax.yaxis.set_major_formatter(mticker.FuncFormatter(_lbl))


def _get_cpu_model() -> str:
    try:
        out = subprocess.check_output(["lscpu"], text=True, stderr=subprocess.DEVNULL)
        for line in out.splitlines():
            if line.lower().startswith("model name"):
                return line.split(":", 1)[1].strip()
    except Exception:
        pass
    return platform.processor() or platform.machine()


_LUT_CACHE: Dict[tuple, Any] = {}


def _build_venus_column_inputs(
    wl_um: float,
    cloud_scale: float,
    ng1: int,
    strat_kind: str = "standard",
    n_radii: int = 30,
    mode_3_scale: float = 1.0,
    delta_t_k: float = 0.0,
    isothermal_temp_k: float | None = None,
    k_cont_override: float | None = None,
):
    wn = 1.0e4 / wl_um
    atm = build_venus_atmosphere()
    t_surf = float(atm.surface_temperature_k)
    if isothermal_temp_k is not None:
        atm = replace(
            atm,
            layers=replace(atm.layers, t_mid_k=np.full_like(atm.layers.t_mid_k, isothermal_temp_k)),
            levels=replace(atm.levels, t_k=np.full_like(atm.levels.t_k, isothermal_temp_k)),
            surface_temperature_k=float(isothermal_temp_k),
        )
        t_surf = float(isothermal_temp_k)
    elif delta_t_k != 0.0:
        # Perturb surface and lower atmosphere (h <= 12 km) uniformly by delta_t_k
        z_mid_km = atm.layers.z_mid_km
        z_lvl_km = atm.levels.z_km
        dt_mid = np.where(z_mid_km <= 12.0, delta_t_k, 0.0)
        dt_lvl = np.where(z_lvl_km <= 12.0, delta_t_k, 0.0)
        atm = replace(
            atm,
            layers=replace(atm.layers, t_mid_k=atm.layers.t_mid_k + dt_mid),
            levels=replace(atm.levels, t_k=atm.levels.t_k + dt_lvl),
            surface_temperature_k=t_surf + delta_t_k,
        )
        t_surf = t_surf + delta_t_k

    effective_strat = "haus2014" if (strat_kind == "haus2014" or mode_3_scale != 1.0) else "standard"
    if effective_strat == "standard":
        modes = [
            ModalSizeDistribution.mode_1(),
            ModalSizeDistribution.mode_2(),
            ModalSizeDistribution.mode_3(),
        ]
        strat = VenusCloudStratification()
    else:
        modes = [
            ModalSizeDistribution.mode_1(),
            ModalSizeDistribution.mode_2(),
            ModalSizeDistribution.mode_2_prime(),
            ModalSizeDistribution.mode_3(),
        ]
        strat = Haus2014CloudStratification(mode_2_prime_scale=1.0, mode_3_scale=mode_3_scale)

    lut_key = (round(wn, 6), int(ng1), effective_strat, int(n_radii))
    lut = _LUT_CACHE.get(lut_key)
    if lut is None:
        pw = SulfuricAcidRefractiveIndex.from_palmer_williams_1975()
        lut = generate_aerosol_lookup_table(
            wavenumbers_cm_inv=np.array([wn], dtype=np.float64),
            refractive_index=pw,
            modes=modes,
            n_radii=n_radii,
            n_moments=2 * ng1,
        )
        _LUT_CACHE[lut_key] = lut
    aerosol = ScaledAerosolModel(
        VenusAerosolModel(lookup_table=lut, stratification=strat),
        scale_factor=cloud_scale,
    )
    aer_props = aerosol.compute_layer_properties(atm.layers, wavenumber_cm_inv=wn)
    if k_cont_override is not None:
        # Scale standard 1.74 um continuum proportionally to k_cont_override
        gt_ref = compute_continuum_optical_depth(
            atm.layers, np.array([1.0e4 / 1.74], dtype=np.float64), model=Bezard2011ContinuumModel()
        )[:, 0]
        gas_tau = gt_ref * (k_cont_override / 5.50e-9)
    else:
        gas_tau = compute_continuum_optical_depth(
            atm.layers, np.array([wn], dtype=np.float64), model=Bezard2011ContinuumModel()
        )[:, 0]
    coupled = compute_coupled_layer_properties(gas_tau, aer_props)
    layer_planck = compute_layer_planck_radiance(atm.layers, wn)
    surf_planck = compute_surface_planck_radiance(t_surf, wn)

    # Reverse to TOA->BOA order matching fast_thermal_solver / solve_multilayer_thermal_gsit
    return (
        coupled.delta_tau[::-1],
        coupled.omega0[::-1],
        coupled.phase_moments[::-1],
        layer_planck[::-1],
        float(surf_planck),
        float(np.sum(gas_tau)),
        float(np.sum(aer_props.delta_tau_ext)),
        atm,
        t_surf,
        wn,
    )


def _assemble_sparse_system(
    delta_tau: np.ndarray,
    omega0: np.ndarray,
    phase_moments: List[np.ndarray],
    layer_planck: np.ndarray,
    b_surf: float,
    eps: float,
    ng1: int,
    dtau_max: float = 0.30,
):
    """Assemble exact CSC matrix A and RHS b identical to fast_thermal_solver.py."""
    quad, up_idx, dn_idx = _get_quad_and_indices(ng1)
    prof = _build_vertical_profile(delta_tau, omega0, phase_moments, 0.0)
    grid = multilayer_element_grid(prof, dtau_max)
    ne = grid.n_elements
    pl = np.asarray(grid.element_parent_layer, dtype=np.int64)
    tau_e = np.asarray(grid.element_delta_tau_ext, dtype=np.float64)
    mu_h = quad.mu_hemisphere
    w_h = quad.w_hemisphere
    att = np.exp(-tau_e[:, None] / mu_h[None, :])
    oma = 1.0 - att

    xk_rt_mat, k_max = _build_xk_rt_matrix(prof, ng1)
    q_full = _get_q_full(ng1, k_max)
    W_layers = np.einsum("lk,ki,kj->lij", xk_rt_mat, q_full, q_full) * quad.w_full[None, None, :]

    c_diag = (0.5 * oma)[:, :, None]
    cW_uu = c_diag * W_layers[:, up_idx, :][:, :, up_idx][pl]
    cW_ud = c_diag * W_layers[:, up_idx, :][:, :, dn_idx][pl]
    cW_du = c_diag * W_layers[:, dn_idx, :][:, :, up_idx][pl]
    cW_dd = c_diag * W_layers[:, dn_idx, :][:, :, dn_idx][pl]

    stride = 2 * ng1
    g_rng = np.arange(ng1, dtype=np.int64)
    eye_g = np.eye(ng1, dtype=np.float64)
    e_idx = np.arange(ne, dtype=np.int64)
    i0 = e_idx * stride
    i1 = (e_idx + 1) * stride
    r_dn = i1 + ng1
    r_up = i0
    rr_blk = np.repeat(g_rng, ng1)[None, :]
    cc_blk = np.tile(g_rng, ng1)[None, :]
    att_d = np.zeros((ne, ng1, ng1), dtype=np.float64)
    att_d[:, g_rng, g_rng] = att

    rho = 1.0 - eps
    r_boa = ne * stride
    rows = np.concatenate([
        (rr_blk + ng1).ravel(),
        (r_dn[:, None] + rr_blk).ravel(),
        (r_dn[:, None] + rr_blk).ravel(),
        (r_dn[:, None] + rr_blk).ravel(),
        (r_dn[:, None] + rr_blk).ravel(),
        (r_up[:, None] + rr_blk).ravel(),
        (r_up[:, None] + rr_blk).ravel(),
        (r_up[:, None] + rr_blk).ravel(),
        (r_up[:, None] + rr_blk).ravel(),
        np.repeat(g_rng + r_boa, ng1),
        np.repeat(g_rng + r_boa, ng1),
    ])
    cols = np.concatenate([
        (cc_blk + ng1).ravel(),
        (i0[:, None] + cc_blk).ravel(),
        (i0[:, None] + ng1 + cc_blk).ravel(),
        (i1[:, None] + cc_blk).ravel(),
        (i1[:, None] + ng1 + cc_blk).ravel(),
        (i0[:, None] + cc_blk).ravel(),
        (i0[:, None] + ng1 + cc_blk).ravel(),
        (i1[:, None] + cc_blk).ravel(),
        (i1[:, None] + ng1 + cc_blk).ravel(),
        np.tile(g_rng + r_boa, ng1),
        np.tile(g_rng + r_boa + ng1, ng1),
    ])
    bc_vec = -2.0 * rho * (w_h * mu_h)
    vals = np.concatenate([
        eye_g.ravel(),
        (-cW_du).ravel(),
        (-att_d - cW_dd).ravel(),
        (-cW_du).ravel(),
        (eye_g[None, :, :] - cW_dd).ravel(),
        (eye_g[None, :, :] - cW_uu).ravel(),
        (-cW_ud).ravel(),
        (-att_d - cW_uu).ravel(),
        (-cW_ud).ravel(),
        eye_g.ravel(),
        np.tile(bc_vec, (ng1, 1)).ravel(),
    ])
    n_tot = (ne + 1) * stride
    A = sparse.csc_matrix((vals, (rows, cols)), shape=(n_tot, n_tot))

    s_e = (1.0 - omega0[pl]) * layer_planck[pl]
    b = np.zeros(n_tot, dtype=np.float64)
    b[r_boa : r_boa + ng1] = eps * b_surf
    rhs_e = oma * s_e[:, None]
    bv = b.reshape(ne + 1, 2, ng1)
    bv[1:, 1, :] = rhs_e
    bv[:-1, 0, :] = rhs_e
    return A, b, ne, pl, tau_e, quad, s_e, xk_rt_mat, k_max, up_idx, dn_idx


def _solve_rt_wl_cm_to_um(
    wl_um: float,
    cloud_scale: float,
    eps: float,
    em_deg: float,
    ng1: int,
    dtau_max: float = 0.30,
    strat_kind: str = "standard",
    n_radii: int = 30,
    mode_3_scale: float = 1.0,
    delta_t_k: float = 0.0,
    k_cont_override: float | None = None,
) -> Dict[str, Any]:
    dtau, w0, pm, lp, b_surf, tg, ta, _atm, _ts, wn = _build_venus_column_inputs(
        wl_um, cloud_scale, ng1, strat_kind, n_radii, mode_3_scale, delta_t_k, None, k_cont_override
    )
    mu_toa = -float(np.cos(np.radians(em_deg)))
    res = solve_multilayer_thermal_exact_sparse(
        dtau, w0, pm, lp, b_surf, eps, mu_toa=mu_toa, ng1=ng1, nit=100, dtau_max=dtau_max
    )
    rad_um = float(res.toa_radiance[0]) * (wn * wn / 1.0e4)
    return {"I_um": rad_um, "I_cm": float(res.toa_radiance[0]), "tau_gas": tg, "tau_aer": ta, "n_elem": int(res.n_elements)}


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


def _fit_linear_ab(deltas: np.ndarray, b_vals: np.ndarray) -> Dict[str, Any]:
    X = np.column_stack([np.ones_like(deltas), deltas])
    beta = np.linalg.lstsq(X, b_vals, rcond=None)[0]
    resid = b_vals - X @ beta
    s2 = float(np.sum(resid**2) / max(len(deltas) - 2, 1))
    cov = s2 * np.linalg.inv(X.T @ X)
    return {
        "a_hat": float(beta[0]),
        "se_a_hat": float(np.sqrt(cov[0, 0])),
        "b_hat": float(beta[1]),
        "se_b_hat": float(np.sqrt(cov[1, 1])),
        "cov_ab": cov.tolist(),
        "attenuation_pct": float(100.0 * (1.0 - beta[1])),
    }


def _classify_shifted_polygons(
    lons_deg: np.ndarray,
    lats_deg: np.ndarray,
    dlat: float = 0.0,
    dlon: float = 0.0,
    expand_deg: float = 0.0,
) -> np.ndarray:
    """Shift or expand/shrink the digitized Ivanov & Head (2011) bounding boxes."""
    polys = get_official_geological_polygons()
    pts = np.column_stack([lons_deg, lats_deg])
    n = len(pts)

    def _transform(arr: np.ndarray) -> np.ndarray:
        lo_x, hi_x = float(arr[:, 0].min()), float(arr[:, 0].max())
        lo_y, hi_y = float(arr[:, 1].min()), float(arr[:, 1].max())
        lo_x = lo_x + dlon - expand_deg
        hi_x = hi_x + dlon + expand_deg
        lo_y = lo_y + dlat - expand_deg
        hi_y = hi_y + dlat + expand_deg
        return np.array([[lo_x, lo_y], [hi_x, lo_y], [hi_x, hi_y], [lo_x, hi_y]])

    is_t = np.zeros(n, dtype=bool)
    for p_arr in polys["Highland Tesserae"]:
        is_t |= mpath.Path(_transform(p_arr)).contains_points(pts)
    is_cr = np.zeros(n, dtype=bool)
    for p_arr in polys["Themis Corona / Rift Complex"]:
        is_cr |= mpath.Path(_transform(p_arr)).contains_points(pts)

    out = np.full(n, "Regional Volcanic Plains", dtype="<U32")
    out[is_cr] = "Themis Corona / Rift Complex"
    out[is_t] = "Highland Tesserae"
    return out


def _generate_anisotropic_cloud_fields(
    lats_deg: np.ndarray,
    lons_deg: np.ndarray,
    n_real: int,
    L_lon_km: float,
    L_lat_km: float,
    sigma: float,
    seed: int,
) -> np.ndarray:
    """Generate 2:1 zonal:meridional anisotropic exponential Gaussian cloud fields."""
    lat_r = np.radians(lats_deg)
    lon_r = np.radians(lons_deg)
    dy_km = (lat_r[:, None] - lat_r[None, :]) * VENUS_RADIUS_KM
    cos_mid = np.cos(0.5 * (lat_r[:, None] + lat_r[None, :]))
    dx_km = (lon_r[:, None] - lon_r[None, :]) * VENUS_RADIUS_KM * cos_mid
    d_eff = np.sqrt((dx_km / L_lon_km) ** 2 + (dy_km / L_lat_km) ** 2)
    cov = np.exp(-d_eff) + np.eye(len(lats_deg)) * 1.0e-4
    L = np.linalg.cholesky(cov)
    rng = np.random.default_rng(seed)
    return sigma * (L @ rng.normal(size=(len(lats_deg), n_real)))


def _run_oe_ensemble(
    surrogates: List[FootprintSurrogateModel],
    supp_G: np.ndarray,
    supp_alts: np.ndarray,
    supp_orbs: np.ndarray,
    cloud_fields: np.ndarray,
    deltas: List[float],
    baselines: List[float],
    seed_base: int,
    rad_scale_fn=None,
    supp_lats: np.ndarray | None = None,
    lat_ln_s_slope: float = 0.0,
    lat_ref: float = 0.0,
    use_fe: bool = False,
) -> Dict[str, Any]:
    """Run synthetic optimal-estimation calibration/perturbation ensemble."""
    n = len(supp_G)
    R_total = cloud_fields.shape[1]
    u_orbs = [o for o in ORBITS_10 if np.any(supp_orbs == o)]
    D = np.column_stack([(supp_orbs == o).astype(float) for o in u_orbs])
    X_base = np.column_stack([D, supp_G, supp_alts]) if use_fe else np.column_stack([np.ones(n), supp_G, supp_alts])
    g_col = len(u_orbs) if use_fe else 1
    X_lat = np.column_stack([X_base, supp_lats]) if supp_lats is not None else None

    all_deltas = np.zeros(R_total)
    all_b = np.zeros(R_total)
    all_se_b = np.zeros(R_total)
    all_b_lat = np.zeros(R_total) if supp_lats is not None else None
    all_se_b_lat = np.zeros(R_total) if supp_lats is not None else None

    n_combos = len(deltas) * len(baselines)
    for r in range(R_total):
        c_idx = r % n_combos
        delta_true = deltas[c_idx // len(baselines)]
        base_eps = baselines[c_idx % len(baselines)]
        rng = np.random.default_rng(seed_base + r)
        eps_ret = np.zeros(n)
        for i in range(n):
            eps_true = float(base_eps + delta_true) if supp_G[i] > 0.5 else float(base_eps)
            lat_shift = lat_ln_s_slope * (float(supp_lats[i]) - lat_ref) if (supp_lats is not None and lat_ln_s_slope != 0.0) else 0.0
            c_mult = float(np.clip(CLOUD_BASE_PERTURBATION * np.exp(lat_shift) + float(cloud_fields[i, r]), 0.80, 1.30))
            y_clean = surrogates[i].evaluate_nature(eps_true, c_mult)
            if rad_scale_fn is not None:
                y_clean = y_clean * rad_scale_fn(i, eps_true, c_mult)
            sig_m = np.maximum(1.0e-3, 0.10 * np.abs(y_clean))
            y_meas = y_clean + rng.normal(0.0, sig_m)
            # In latitude-confounding test, cloud prior does NOT know the unmodeled lat gradient
            c_prior_true = CLOUD_BASE_PERTURBATION + float(cloud_fields[i, r])
            if lat_ln_s_slope != 0.0:
                mu_c = float(np.log(max(c_prior_true, 1e-4)) + rng.normal(0.0, SIGMA_CLOUD_PRIOR_ATM))
            else:
                mu_c = float(np.log(max(c_mult, 1e-4)) + rng.normal(0.0, SIGMA_CLOUD_PRIOR_ATM))
            eps_ret[i] = run_sequential_inversion(surrogates[i], y_meas, mu_c, SIGMA_CLOUD_PRIOR_ATM)

        beta = np.linalg.lstsq(X_base, eps_ret, rcond=None)[0]
        res = eps_ret - X_base @ beta
        s2 = float(np.sum(res**2) / max(n - X_base.shape[1], 1))
        invX = np.linalg.pinv(X_base.T @ X_base)
        all_deltas[r] = delta_true
        all_b[r] = float(beta[g_col])
        all_se_b[r] = float(np.sqrt(max(s2 * invX[g_col, g_col], 1e-16)))

        if X_lat is not None:
            bl = np.linalg.lstsq(X_lat, eps_ret, rcond=None)[0]
            rl = eps_ret - X_lat @ bl
            s2l = float(np.sum(rl**2) / max(n - X_lat.shape[1], 1))
            invXl = np.linalg.pinv(X_lat.T @ X_lat)
            all_b_lat[r] = float(bl[g_col])
            all_se_b_lat[r] = float(np.sqrt(max(s2l * invXl[g_col, g_col], 1e-16)))

    out = {"deltas": all_deltas, "b_vals": all_b, "se_b_vals": all_se_b}
    if all_b_lat is not None:
        out["b_lat_vals"] = all_b_lat
        out["se_b_lat_vals"] = all_se_b_lat
    return out


def _eval_frozen_cal(deltas: np.ndarray, b_vals: np.ndarray, se_b_vals: np.ndarray, a_hat: float, b_hat: float, cov_ab: np.ndarray) -> Dict[str, Any]:
    d_corr = (b_vals - a_hat) / b_hat
    se_dc = np.array([
        np.sqrt(compute_delta_method_variance(float(b), float(sb**2), a_hat, b_hat, cov_ab))
        for b, sb in zip(b_vals, se_b_vals)
    ])
    covered = (deltas >= d_corr - 1.96 * se_dc) & (deltas <= d_corr + 1.96 * se_dc)
    reject_zero = np.abs(d_corr / se_dc) > 1.959964
    err = d_corr - deltas
    return {
        "n_datasets": int(len(deltas)),
        "mean_bias": float(np.mean(err)),
        "median_bias": float(np.median(err)),
        "rmse": float(np.sqrt(np.mean(err**2))),
        "coverage_95_pct": float(100.0 * np.mean(covered)),
        "reject_zero_rate_pct": float(100.0 * np.mean(reject_zero)),
        "median_ci_width": float(np.median(2.0 * 1.96 * se_dc)),
    }


def _parallel_oe_worker(args: Tuple) -> Tuple[str, Dict[str, Any]]:
    """Run one OE ensemble job in a worker process (loads pickled surrogates locally)."""
    key, surr_pkl, sub_indices, supp_G, supp_alts, supp_orbs, cloud_fields, deltas, baselines, seed_base, rad_mult, supp_lats, lat_ln_s_slope, lat_ref, use_fe = args
    with open(surr_pkl, "rb") as f:
        surrs_all = pickle.load(f)
    surrs = [surrs_all[int(i)] for i in sub_indices] if sub_indices is not None else surrs_all
    fn_scale = (lambda _i, _e, _c, m=rad_mult: m) if rad_mult != 1.0 else None
    ens = _run_oe_ensemble(
        surrs, supp_G, supp_alts, supp_orbs, cloud_fields, deltas, baselines, seed_base,
        rad_scale_fn=fn_scale, supp_lats=supp_lats, lat_ln_s_slope=lat_ln_s_slope, lat_ref=lat_ref, use_fe=use_fe,
    )
    return key, ens


# ============================================================================
# FIGURE BUILDERS (300 DPI, clean labels, °S, zero task IDs)
# ============================================================================

def _plot_fig_themis_context_and_map(d420, d560, out_path: Path):
    """4-panel context & retrieval map figure."""
    fig, axes = plt.subplots(2, 2, figsize=(13.6, 10.2), dpi=300)
    ax_a, ax_b, ax_c, ax_d = axes.ravel()

    # Load Magellan subset for Panel (a)
    with rasterio.open(MAGELLAN_TIF) as src:
        # Subsample every 6 px globally and mask to 175-345E, 85S-33S
        lon_g = np.linspace(175.0, 345.0, 340)
        lat_g = np.linspace(-85.0, -33.0, 160)
        LL, AA = np.meshgrid(lon_g, lat_g)
        lon180 = (LL + 180.0) % 360.0 - 180.0
        X = np.radians(lon180) * MAGELLAN_RADIUS_M
        Y = np.radians(AA) * MAGELLAN_RADIUS_M
        rows, cols = rasterio.transform.rowcol(src.transform, X.ravel(), Y.ravel())
        rows = np.clip(np.asarray(rows), 0, src.height - 1)
        cols = np.clip(np.asarray(cols), 0, src.width - 1)
        mag = src.read(1)[rows, cols].reshape(LL.shape).astype(float) / 1000.0
        mag[mag < -10.0] = np.nan

    im_a = ax_a.pcolormesh(lon_g, lat_g, mag, cmap="terrain", vmin=-2.0, vmax=3.5, shading="auto", alpha=0.88)
    polys = get_official_geological_polygons()
    for p_arr in polys["Highland Tesserae"]:
        ax_a.add_patch(mpatches.Polygon(p_arr, closed=True, fill=False, edgecolor="#111827", linewidth=1.7, label=None))
    for p_arr in polys["Themis Corona / Rift Complex"]:
        ax_a.add_patch(mpatches.Polygon(p_arr, closed=True, fill=False, edgecolor="#7e22ce", linewidth=1.5, linestyle="--", label=None))

    all_lons = d560["all_lons"]
    all_lats = d560["all_lats"]
    all_units = d560["all_units"]
    u_colors = {
        "Regional Volcanic Plains": "#2563eb",
        "Highland Tesserae": "#dc2626",
        "Themis Corona / Rift Complex": "#9333ea",
    }
    for uname, col in u_colors.items():
        m = all_units == uname
        if np.any(m):
            ax_a.scatter(all_lons[m], all_lats[m], s=14, c=col, alpha=0.78, edgecolors="white", linewidths=0.25, label=f"{uname} (n={int(m.sum())})")
    cb_a = fig.colorbar(im_a, ax=ax_a, pad=0.02, fraction=0.046)
    cb_a.set_label("Magellan Altitude [km]", fontsize=8.5)
    ax_a.legend(loc="lower left", fontsize=6.9, frameon=True, framealpha=0.92)
    ax_a.set_title("(a) Magellan Topography, Polygons & 10-Cube Sample (N=514)")

    # Panel (b): 1.02 um OE emissivity (all 10 cubes, N=514)
    sc_b = ax_b.scatter(all_lons, all_lats, c=d560["all_eps102"], cmap="viridis", vmin=0.80, vmax=0.95, s=22, edgecolors="k", linewidths=0.2, alpha=0.9)
    for p_arr in polys["Highland Tesserae"]:
        ax_b.add_patch(mpatches.Polygon(p_arr, closed=True, fill=False, edgecolor="#111827", linewidth=1.4))
    cb_b = fig.colorbar(sc_b, ax=ax_b, pad=0.02, fraction=0.046)
    cb_b.set_label("Retrieved 1.02 µm Emissivity", fontsize=8.5)
    ax_b.set_title("(b) Unsequential 1.02 µm OE Emissivity (N=514)")

    # Panel (c): Retrieved cloud-scale multiplier (3-orbit core, N=466)
    c_lons = d420["longitudes"]
    c_lats = d420["latitudes"]
    c_scale = d420["cloud_scale_102"]
    sc_c = ax_c.scatter(c_lons, c_lats, c=c_scale, cmap="PuOr_r", vmin=0.7, vmax=1.5, s=22, edgecolors="k", linewidths=0.2, alpha=0.9)
    for p_arr in polys["Highland Tesserae"]:
        ax_c.add_patch(mpatches.Polygon(p_arr, closed=True, fill=False, edgecolor="#111827", linewidth=1.4))
    cb_c = fig.colorbar(sc_c, ax=ax_c, pad=0.02, fraction=0.046)
    cb_c.set_label("Retrieved Cloud-Scale Multiplier", fontsize=8.5)
    ax_c.set_title("(c) Retrieved 1.02 µm Cloud-Scale Multiplier (N=466)")

    # Panel (d): 1-sigma posterior retrieval uncertainty (3-orbit core, N=466)
    c_err = d420["emissivity_err_102"]
    sc_d = ax_d.scatter(c_lons, c_lats, c=c_err, cmap="magma_r", vmin=float(np.percentile(c_err, 2)), vmax=float(np.percentile(c_err, 98)), s=22, edgecolors="k", linewidths=0.2, alpha=0.9)
    for p_arr in polys["Highland Tesserae"]:
        ax_d.add_patch(mpatches.Polygon(p_arr, closed=True, fill=False, edgecolor="#111827", linewidth=1.4))
    cb_d = fig.colorbar(sc_d, ax=ax_d, pad=0.02, fraction=0.046)
    cb_d.set_label("1σ Posterior Emissivity Uncertainty", fontsize=8.5)
    ax_d.set_title("(d) Footprint Retrieval Uncertainty (1σ Posterior, N=466)")

    for ax in axes.ravel():
        ax.set_xlim(178, 345)
        ax.set_ylim(-84, -34)
        ax.set_xlabel("East Longitude")
        ax.set_ylabel("Latitude")
        _fmt_east_ticks(ax, "x")
        _fmt_south_ticks(ax, "y")
        ax.grid(True)

    fig.suptitle("Themis Regio Geological Context and Converged 1.02 µm Optimal-Estimation Maps", fontsize=12.5, fontweight="bold", y=0.985)
    fig.tight_layout(rect=[0, 0, 1, 0.965])
    fig.savefig(out_path, dpi=300)
    plt.close(fig)


def _plot_fig_solver_convergence_extended(nit_audit: dict, stream_conv: dict, runtime_bench: dict, out_path: Path):
    """4-panel extended solver convergence & runtime benchmark figure."""
    fig, axes = plt.subplots(2, 2, figsize=(13.2, 9.6), dpi=300)
    ax_a, ax_b, ax_c, ax_d = axes.ravel()

    nits = np.array([2, 5, 10, 25, 50, 100, 200, 400, 800], dtype=float)
    # Panel (a): Fractional radiance error vs nit
    leg = nit_audit["t470_operational_1_02um_scale_0_105"]["sweep"]["ng1_4"]
    nom = nit_audit["nominal_cloud_scale_0_50"]["sweep"]["ng1_8"]
    e_leg_102 = [abs(leg[str(int(n))]["frac_err_1.02um"]) * 100 for n in nits]
    e_nom_102 = [abs(nom[str(int(n))]["frac_err_1.02um"]) * 100 for n in nits]
    e_nom_174 = [abs(nom[str(int(n))]["frac_err_1.74um"]) * 100 for n in nits]
    ax_a.loglog(nits, np.maximum(e_leg_102, 1e-3), "o-", color="#059669", lw=2.0, label="s = 0.105, 1.02 µm (n_g1=4)")
    ax_a.loglog(nits[:-1], e_nom_102[:-1], "s-", color="#2563eb", lw=2.0, label="s = 0.50, 1.02 µm (n_g1=8)")
    ax_a.loglog(nits[:-1], e_nom_174[:-1], "^-", color="#dc2626", lw=2.0, label="s = 0.50, 1.74 µm (n_g1=8)")
    ax_a.axhline(0.2, color="#64748b", ls="--", lw=1.0, label="0.2% reference line")
    ax_a.set_xlabel("Gauss-Seidel Iterations (nit)")
    ax_a.set_ylabel("|TOA Radiance Error| vs. nit=800 [%]")
    ax_a.set_title("(a) TOA Radiance Error vs. Iteration Count")
    ax_a.legend(fontsize=7.6, loc="lower left")
    ax_a.grid(True, which="both")

    # Panel (b): dlnI/deps vs nit (exact values from nit_convergence_audit.json)
    j_nits = [2, 10, 400]
    j_leg = nit_audit["t470_operational_1_02um_scale_0_105"]["jacobians"]["ng1_4"]
    j_nom = nit_audit["nominal_cloud_scale_0_50"]["jacobians"]["ng1_8"]
    x_pos = np.arange(len(j_nits))
    w = 0.25
    ax_b.bar(x_pos - w, [j_leg[str(n)]["1.02um"]["dlnI_deps"] for n in j_nits], w, color="#059669", label="s=0.105, 1.02 µm")
    ax_b.bar(x_pos, [j_nom[str(n)]["1.02um"]["dlnI_deps"] for n in j_nits], w, color="#2563eb", label="s=0.50, 1.02 µm")
    ax_b.bar(x_pos + w, [j_nom[str(n)]["1.74um"]["dlnI_deps"] for n in j_nits], w, color="#dc2626", label="s=0.50, 1.74 µm")
    for i, n in enumerate(j_nits):
        v0 = j_leg[str(n)]["1.02um"]["dlnI_deps"]
        ax_b.text(i - w, v0 + 0.025, f"{v0:.2f}", ha="center", va="bottom", fontsize=7.0)
        v2 = j_nom[str(n)]["1.74um"]["dlnI_deps"]
        ax_b.text(i + w, v2 + 0.025, f"{v2:.3f}" if v2 < 0.05 else f"{v2:.2f}", ha="center", va="bottom", fontsize=7.0)
    ax_b.set_xticks(x_pos)
    ax_b.set_xticklabels([f"nit = {n}" for n in j_nits])
    ax_b.set_ylim(0, 1.48)
    ax_b.set_ylabel("∂ ln I / ∂ ε")
    ax_b.set_title("(b) Surface Emissivity Jacobian vs. Iteration Count")
    ax_b.legend(fontsize=7.6)
    ax_b.grid(True, axis="y")

    # Panel (c): Cloud Jacobian |dlnI/dlns| & selectivity |Jc/Jeps|
    ax_c.bar(x_pos - 0.18, [abs(j_nom[str(n)]["1.02um"]["dlnI_dln_s_cloud"]) for n in j_nits], 0.34, color="#2563eb", alpha=0.88, label="1.02 µm |∂lnI/∂lns|")
    ax_c.bar(x_pos + 0.18, [abs(j_nom[str(n)]["1.74um"]["dlnI_dln_s_cloud"]) for n in j_nits], 0.34, color="#dc2626", alpha=0.88, label="1.74 µm |∂lnI/∂lns|")
    ax_c2 = ax_c.twinx()
    sel_174 = [j_nom[str(n)]["1.74um"]["tradeoff_ratio_abs_cloud_over_eps"] for n in j_nits]
    ax_c2.plot(x_pos, sel_174, "D--", color="#111827", lw=1.8, ms=6, label="1.74 µm |Jc/Jε| (right axis)")
    ax_c2.set_yscale("log")
    ax_c2.set_ylabel("1.74 µm Cloud Selectivity |Jc / Jε|")
    ax_c.set_xticks(x_pos)
    ax_c.set_xticklabels([f"nit = {n}" for n in j_nits])
    ax_c.set_ylabel("|∂ ln I / ∂ ln s_cloud|")
    ax_c.set_title("(c) Cloud Jacobian & 1.74 µm Selectivity (s = 0.50)")
    h1, l1 = ax_c.get_legend_handles_labels()
    h2, l2 = ax_c2.get_legend_handles_labels()
    ax_c.legend(h1 + h2, l1 + l2, fontsize=7.3, loc="upper left")
    ax_c.grid(True, axis="y")

    # Panel (d): Runtime GSIT vs Sparse LU + inset for 8/16/24/32-stream convergence
    b_labels = ["GSIT\nnit=100\n(n_g1=4)", "GSIT\nnit=400\n(n_g1=4)", "Sparse LU\nn_g1=4\n(s=0.3254)", "GSIT\nnit=100\n(n_g1=8)", "Sparse LU\nn_g1=8\n(s=0.50)"]
    b_keys = ["gsit_nit100_ng1_4_s03254", "gsit_nit400_ng1_4_s03254", "sparse_lu_ng1_4_s03254", "gsit_nit100_ng1_8_s050", "sparse_lu_ng1_8_s050"]
    b_vals = [runtime_bench["timings_ms"][k]["median_ms"] for k in b_keys]
    b_cols = ["#94a3b8", "#475569", "#059669", "#f87171", "#2563eb"]
    xb = np.arange(len(b_labels))
    bars = ax_d.bar(xb, b_vals, color=b_cols, edgecolor="#1f2937", lw=0.6)
    ax_d.set_yscale("log")
    for bar, v in zip(bars, b_vals):
        ax_d.text(bar.get_x() + bar.get_width() / 2, v * 1.18, f"{v:.1f} ms", ha="center", va="bottom", fontsize=7.0)
    ax_d.set_xticks(xb)
    ax_d.set_xticklabels(b_labels, fontsize=7.4)
    ax_d.set_ylabel("Median Wall-Clock Runtime [ms]")
    ax_d.set_ylim(1.0, max(b_vals) * 360.0)
    ax_d.set_title("(d) Solver Runtime: GSIT vs. Converged Sparse Direct LU")
    ax_d.grid(True, axis="y")

    # Inset: stream-order convergence vs ng1=16 (32 streams), cleanly above all bars
    ax_in = ax_d.inset_axes([0.55, 0.72, 0.42, 0.25])
    ngs = [4, 8, 12]
    st_lbl = [8, 16, 24]
    err_op = [abs(stream_conv["operational_s03254_1.02um"][f"ng1_{n}"]["rel_diff_I_vs_ng1_16_pct"]) for n in ngs]
    err_174 = [abs(stream_conv["nominal_s050_1.74um"][f"ng1_{n}"]["rel_diff_I_vs_ng1_16_pct"]) for n in ngs]
    ax_in.semilogy(st_lbl, np.maximum(err_op, 1e-4), "o-", color="#059669", lw=1.4, ms=4, label=r"$s_0$, 1.02 µm")
    ax_in.semilogy(st_lbl, np.maximum(err_174, 1e-4), "^-", color="#dc2626", lw=1.4, ms=4, label="0.50, 1.74 µm")
    ax_in.set_xticks(st_lbl)
    ax_in.set_xlabel(r"Streams ($2\,n_{g1}$)", fontsize=6.5, labelpad=1.5)
    ax_in.set_ylabel("|ΔI| vs. 32-str [%]", fontsize=6.5)
    ax_in.tick_params(labelsize=6.0)
    ax_in.legend(fontsize=5.8, loc="upper right")
    ax_in.grid(True, alpha=0.4)

    fig.suptitle("Discrete-Ordinates Convergence, Jacobians, and Sparse Direct LU Speedup", fontsize=12.5, fontweight="bold", y=0.985)
    fig.tight_layout(rect=[0, 0, 1, 0.965])
    fig.savefig(out_path, dpi=300)
    plt.close(fig)


def _plot_fig_jacobian_degeneracy(jac_spec: dict, fp_jac: dict, out_path: Path):
    """4-panel Jacobian degeneracy & Fisher-information diagnostic figure."""
    fig, axes = plt.subplots(2, 2, figsize=(13.0, 9.5), dpi=300)
    ax_a, ax_b, ax_c, ax_d = axes.ravel()

    wls = np.array(jac_spec["wavelengths_um"])
    je_op = np.array(jac_spec["dlnI_deps_s03254"])
    je_nom = np.array(jac_spec["dlnI_deps_s050_haus"])
    jc_op = np.array(jac_spec["dlnI_dlns_s03254"])
    jc_nom = np.array(jac_spec["dlnI_dlns_s050_haus"])

    ax_a.plot(wls, je_op, "o-", color="#059669", lw=2.1, ms=7, label="Operational 3-mode (s=0.3254)")
    ax_a.plot(wls, je_nom, "s--", color="#2563eb", lw=1.9, ms=6.5, label="Haus 2014 4-mode (s=0.50)")
    ax_a.set_yscale("log")
    ax_a.set_xticks(wls)
    ax_a.set_xticklabels([f"{w:.2f}" for w in wls])
    ax_a.set_xlabel("Window Wavelength [µm]")
    ax_a.set_ylabel("∂ ln I / ∂ ε")
    ax_a.set_title("(a) Surface Emissivity Sensitivity by Window")
    ax_a.legend(fontsize=7.8)
    ax_a.grid(True, which="both")

    ax_b.plot(wls, np.abs(jc_op), "o-", color="#059669", lw=2.1, ms=7, label="Operational 3-mode (s=0.3254)")
    ax_b.plot(wls, np.abs(jc_nom), "s--", color="#2563eb", lw=1.9, ms=6.5, label="Haus 2014 4-mode (s=0.50)")
    ax_b.set_xticks(wls)
    ax_b.set_xticklabels([f"{w:.2f}" for w in wls])
    ax_b.set_xlabel("Window Wavelength [µm]")
    ax_b.set_ylabel("|∂ ln I / ∂ ln s_cloud|")
    ax_b.set_title("(b) Cloud-Opacity Sensitivity by Window")
    ax_b.legend(fontsize=7.8)
    ax_b.grid(True)

    # Panel (c): N=137 collinearity angle histogram
    th1 = np.array(fp_jac["theta_1win_arr"])
    th2 = np.array(fp_jac["theta_2win_arr"])
    ax_c.hist(th1, bins=18, color="#ef4444", alpha=0.72, edgecolor="#7f1d1d", label=f"1.02 µm alone (med {np.median(th1):.2f}°)")
    ax_c.hist(th2, bins=18, color="#2563eb", alpha=0.72, edgecolor="#1e3a8a", label=f"1.02 + 1.74 µm (med {np.median(th2):.2f}°)")
    ax_c.axvline(180.0, color="#111827", ls="--", lw=1.2, label="Exact anti-parallel (180°)")
    ax_c.axvline(90.0, color="#059669", ls=":", lw=1.3, label="Orthogonal (90°)")
    ax_c.set_xlabel("Jacobian Collinearity Angle θ [deg]")
    ax_c.set_ylabel("Footprint Count (N = 137)")
    ax_c.set_title("(c) Multi-Footprint Collinearity Angle Distribution")
    ax_c.set_xlim(85, 185)
    ax_c.set_ylim(0, max(np.histogram(th1, bins=18)[0].max(), np.histogram(th2, bins=18)[0].max()) * 1.25)
    ax_c.legend(fontsize=7.3, loc="upper left")
    ax_c.grid(True, axis="y")

    # Panel (d): Fisher information condition number & trade-off ratio across N=137
    k1 = np.array(fp_jac["fisher_cond_1win_arr"])
    k2 = np.array(fp_jac["fisher_cond_2win_arr"])
    tr1 = np.array(fp_jac["tradeoff_102_arr"])
    tr2 = np.array(fp_jac["tradeoff_174_arr"])
    parts = ax_d.boxplot(
        [tr1, tr2, k2],
        tick_labels=["1.02 µm\n|Jc/Jε|", "1.74 µm\n|Jc/Jε|", "2-window\nFisher κ(JᵀJ)"],
        patch_artist=True,
        showfliers=True,
        widths=0.52,
    )
    for patch, col in zip(parts["boxes"], ["#fb923c", "#60a5fa", "#34d399"]):
        patch.set_facecolor(col)
        patch.set_alpha(0.78)
    ax_d.set_yscale("log")
    ax_d.set_ylabel("Magnitude (log scale)")
    ax_d.set_title("(d) Selectivity Ratio & 2-Window Fisher Condition Number")
    ax_d.text(
        0.04, 0.92,
        f"1-win Fisher κ: rank-1 singular (1-channel dir.)\n2-win median κ(JᵀJ) = {np.median(k2):.1f}",
        transform=ax_d.transAxes,
        fontsize=7.6,
        va="top",
        bbox=dict(boxstyle="round,pad=0.35", facecolor="#f8fafc", edgecolor="#cbd5e1"),
    )
    ax_d.grid(True, axis="y")

    fig.suptitle("Multi-Window Jacobian Degeneracy and Cloud-Selectivity Diagnostic (N = 137)", fontsize=12.5, fontweight="bold", y=0.985)
    fig.tight_layout(rect=[0, 0, 1, 0.965])
    fig.savefig(out_path, dpi=300)
    plt.close(fig)


def _plot_fig_calibration_recovery(s500: dict, d500, ref_audit: dict, ext_cal: dict, lat_sim: dict, out_path: Path):
    """4-panel attenuation calibration, validation, sensitivity & synthetic lat-confounding figure."""
    fig, axes = plt.subplots(2, 2, figsize=(13.6, 10.0), dpi=300)
    ax_a, ax_b, ax_c, ax_d = axes.ravel()

    # Panel (a): True vs Retrieved calibration scatter + linear fit + 95% band
    cal_d = d500["cal_deltas"]
    cal_b = d500["cal_b_values"]
    a_hat = float(s500["calibration"]["a_hat"])
    b_hat = float(s500["calibration"]["b_hat"])
    cov_ab = np.array(s500["calibration"]["cov_ab"])
    rng = np.random.default_rng(7)
    jitter = rng.normal(0, 0.0022, size=len(cal_d))
    ax_a.scatter(cal_d + jitter, cal_b, s=11, alpha=0.22, color="#2563eb", edgecolors="none", label=r"Calibration draws ($R_{\mathrm{cal}}=800$)")
    xg = np.linspace(-0.08, 0.08, 100)
    yg = a_hat + b_hat * xg
    # Prediction 95% residual band from synthetic residual SD of B around fit
    resid_sd = float(np.std(cal_b - (a_hat + b_hat * cal_d), ddof=2))
    ax_a.plot(xg, xg, "k--", lw=1.2, label="1:1 unattenuated")
    a_sign = "−" if a_hat < 0 else "+"
    ax_a.plot(xg, yg, color="#dc2626", lw=2.2, label=rf"Fit: $B = {a_sign}{abs(a_hat):.4f} + {b_hat:.3f}\,\Delta$")
    ax_a.fill_between(xg, yg - 1.96 * resid_sd, yg + 1.96 * resid_sd, color="#fecaca", alpha=0.45, label="95% scatter band")
    # Overlay independent validation grid means
    val_pts = s500["validation"]["by_grid_point"]
    vx = [p["delta_true"] for p in val_pts]
    vy = [a_hat + b_hat * (p["delta_true"] + p["median_bias"]) for p in val_pts]
    ax_a.scatter(vx, vy, s=46, marker="D", color="#059669", edgecolor="#064e3b", lw=0.7, zorder=5, label=r"Validation medians ($R_{\mathrm{val}}=800$)")
    ax_a.set_xlabel(r"True Contrast $\Delta_{\mathrm{true}}$")
    ax_a.set_ylabel("Raw Retrieved Contrast $B$")
    ax_a.set_title(r"(a) Attenuation Calibration ($R_{\mathrm{cal}}=800$, $R_{\mathrm{val}}=800$)")
    ax_a.legend(fontsize=7.3, loc="upper left")
    ax_a.grid(True)

    # Panel (b): Validation bias & 95% CI coverage by node
    node_lbls = [
        ("0.00" if abs(p["delta_true"]) < 1e-12 else rf"{p['delta_true']:+.2f}")
        + "\n"
        + rf"($\epsilon_0$={p['base_eps']:.2f})"
        for p in val_pts
    ]
    covs = [p["coverage_pct"] for p in val_pts]
    biases = [p["median_bias"] for p in val_pts]
    xn = np.arange(len(val_pts))
    bars_b = ax_b.bar(xn, covs, color="#3b82f6", alpha=0.80, edgecolor="#1e3a8a", lw=0.6, width=0.62, label="Empirical 95% coverage")
    ax_b.axhline(95.0, color="#dc2626", ls="--", lw=1.3, label="Nominal 95% target")
    ax_b.set_ylim(78, 102)
    ax_b.set_ylabel("95% CI Coverage [%]")
    ax_b2 = ax_b.twinx()
    ax_b2.plot(xn, biases, "o-", color="#111827", lw=1.6, ms=5, label="Median bias (right axis)")
    ax_b2.axhline(0.0, color="#64748b", ls=":", lw=1.0)
    ax_b2.set_ylim(-0.025, 0.025)
    ax_b2.set_ylabel(r"Median Bias in $\Delta_{\mathrm{corr}}$")
    ax_b.set_xticks(xn)
    ax_b.set_xticklabels(node_lbls, fontsize=6.7)
    ax_b.set_title("(b) Validation Coverage & Bias by Grid Node")
    h1, l1 = ax_b.get_legend_handles_labels()
    h2, l2 = ax_b2.get_legend_handles_labels()
    ax_b.legend(h1 + h2, l1 + l2, fontsize=7.0, loc="lower left")
    ax_b.grid(True, axis="y")

    # Panel (c): Sensitivity sweep of b_hat
    _pretty_sweep = {
        "eps_prior_0.75": r"$\epsilon_{\mathrm{prior}}=0.75$",
        "eps_prior_0.80": r"$\epsilon_{\mathrm{prior}}=0.80$",
        "eps_prior_0.85": r"$\epsilon_{\mathrm{prior}}=0.85$",
        "sigma_cloud_0.04": r"$\sigma_{\mathrm{cloud}}=0.04$",
        "sigma_cloud_0.06": r"$\sigma_{\mathrm{cloud}}=0.06$",
        "sigma_cloud_0.10": r"$\sigma_{\mathrm{cloud}}=0.10$",
        "L_corr_150km": r"$L_{\mathrm{corr}}=150$ km",
        "L_corr_300km": r"$L_{\mathrm{corr}}=300$ km",
        "L_corr_500km": r"$L_{\mathrm{corr}}=500$ km",
    }
    s_labels, s_b, s_se, s_cols = [], [], [], []
    # Existing prior/cloud/L_corr & cross-model
    for row in ref_audit["sensitivity_sweep_b_hat"]:
        s_labels.append(_pretty_sweep.get(row["name"], row["name"].replace("_", " ")))
        s_b.append(row["b_hat"])
        s_se.append(row["se_b_hat"])
        s_cols.append("#64748b")
    for k_cm, lbl_cm in [("fedorova_1.00x", "Fed2015 1.00×"), ("fedorova_0.80x", "Fed2015 0.80×"), ("fedorova_1.25x", "Fed2015 1.25×")]:
        r_cm = ref_audit["cross_model_validation"]["ensembles"][k_cm]
        s_labels.append(lbl_cm)
        s_b.append(r_cm["b_hat"])
        s_se.append(r_cm["se_b_hat"])
        s_cols.append("#059669")
    # New extended checks
    for k_ext, lbl_ext, col_ext in [
        ("holdout_VI0112_cal", "VI0112_01 cal", "#7c3aed"),
        ("temp_minus3K", r"$\Delta T = -3$ K", "#d97706"),
        ("temp_plus3K", r"$\Delta T = +3$ K", "#d97706"),
        ("mode3_minus20", "Mode 3 −20%", "#dc2626"),
        ("mode3_plus20", "Mode 3 +20%", "#dc2626"),
        ("aniso_2to1", "Aniso 2:1 (300 km)", "#0284c7"),
    ]:
        r_e = ext_cal["perturbations_fit_ab"][k_ext]
        s_labels.append(lbl_ext)
        s_b.append(r_e["b_hat"])
        s_se.append(r_e["se_b_hat"])
        s_cols.append(col_ext)

    ys = np.arange(len(s_labels))
    ax_c.axvline(b_hat, color="#dc2626", ls="--", lw=1.2, label=rf"Nominal $\hat{{b}} = {b_hat:.3f}$")
    ax_c.axvspan(b_hat - 1.96 * float(s500["calibration"]["se_b_hat"]), b_hat + 1.96 * float(s500["calibration"]["se_b_hat"]), color="#fee2e2", alpha=0.6)
    for yi, bv, se, col in zip(ys, s_b, s_se, s_cols):
        ax_c.errorbar(bv, yi, xerr=1.96 * se, fmt="o", color=col, ecolor=col, elinewidth=1.4, capsize=2.5, ms=4.5)
    ax_c.set_yticks(ys)
    ax_c.set_yticklabels(s_labels, fontsize=6.9)
    ax_c.set_xlim(right=0.60)
    ax_c.invert_yaxis()
    ax_c.set_xlabel(r"Attenuation Transfer Slope $\hat{b}$ ($\pm 1.96$ SE)")
    ax_c.set_title("(c) Calibration Slope Sensitivity & Stress Tests")
    ax_c.legend(fontsize=7.3, loc="lower left")
    ax_c.grid(True, axis="x")

    # Panel (d): Synthetic latitude-confounding test (N=137 full OE & N=152)
    sim137 = lat_sim["N137_full_oe"]
    cats = [r"$\Delta_{\mathrm{true}} = 0.00$" + "\n(Null FPR %)", r"$\Delta_{\mathrm{true}} = +0.03$" + "\n(Power %)", r"$\Delta_{\mathrm{true}} = +0.06$" + "\n(Power %)"]
    base_rates = [sim137[k]["baseline_fe"]["reject_zero_rate_pct"] for k in ("delta_0.00", "delta_0.03", "delta_0.06")]
    lat_rates = [sim137[k]["plus_lat_fe"]["reject_zero_rate_pct"] for k in ("delta_0.00", "delta_0.03", "delta_0.06")]
    xc = np.arange(len(cats))
    b1 = ax_d.bar(xc - 0.18, base_rates, 0.34, color="#ef4444", alpha=0.85, edgecolor="#7f1d1d", label="Baseline Orbit-FE (no lat)")
    b2 = ax_d.bar(xc + 0.18, lat_rates, 0.34, color="#059669", alpha=0.85, edgecolor="#064e3b", label=r"Orbit-FE + $\beta_{\mathrm{lat}}\cdot\mathrm{lat}$")
    ax_d.axhline(5.0, color="#111827", ls="--", lw=1.1, label=r"Nominal $\alpha = 5\%$")
    for bar, v in zip(list(b1) + list(b2), base_rates + lat_rates):
        ax_d.text(bar.get_x() + bar.get_width() / 2, v + 1.5, f"{v:.1f}%", ha="center", va="bottom", fontsize=7.4)
    ax_d.set_xticks(xc)
    ax_d.set_xticklabels(cats, fontsize=8.2)
    ax_d.set_ylim(0, 108)
    ax_d.set_ylabel(r"$H_0: \Delta = 0$ Rejection Rate [%]")
    ax_d.set_title("(d) Synthetic Latitude-Confounding Test ($N=137$, $R=200$ each)")
    ax_d.legend(fontsize=7.3, loc="upper left")
    ax_d.grid(True, axis="y")

    fig.suptitle("Attenuation Calibration, Validation, Stress Tests, and Latitude Confounding", fontsize=12.5, fontweight="bold", y=0.985)
    fig.tight_layout(rect=[0, 0, 1, 0.965])
    fig.savefig(out_path, dpi=300)
    plt.close(fig)


def _plot_fig_contrast_forest_summary(deep_fix: dict, obs_conf: dict, out_path: Path):
    """Consolidated publication forest plot comparing all specifications & WCB CIs."""
    rows: List[Tuple[str, float, float, float, str, str]] = []
    # (label, est, lo, hi, color, marker)
    c1 = deep_fix["check_1_latitude_confounding"]
    c2 = deep_fix["check_2_3orbit_fe_and_test_inverted_wcb"]

    def _add_hac(lbl, d, col="#2563eb", mk="o"):
        rows.append((lbl, d["delta_corr"], d["ci_95_hac"][0], d["ci_95_hac"][1], col, mk))

    # Baseline (no lat control)
    _add_hac("3-orbit OE Baseline (N=137)", c1["3orbit_pooled_oe"]["baseline_no_lat"], "#1d4ed8", "o")
    _add_hac("3-orbit Orbit-FE Baseline (N=137)", c1["3orbit_fe_oe"]["baseline_no_lat"], "#1d4ed8", "o")
    _add_hac("10-cube Orbit-FE Baseline (N=152)", c1["10cube_fe"]["baseline_no_lat"], "#1d4ed8", "o")
    _add_hac("8-cube Clean FE Baseline (N=149)", c1["8cube_fe"]["baseline_no_lat"], "#1d4ed8", "o")

    # Latitude controls
    _add_hac("3-orbit OE + β_lat·lat (N=137)", c1["3orbit_pooled_oe"]["with_linear_lat"], "#dc2626", "s")
    _add_hac("3-orbit FE + β_lat·lat (N=137)", c1["3orbit_fe_oe"]["with_linear_lat"], "#dc2626", "s")
    _add_hac("10-cube FE + β_lat·lat (N=152)", c1["10cube_fe"]["with_linear_lat"], "#dc2626", "s")
    _add_hac("8-cube FE + β_lat·lat (N=149)", c1["8cube_fe"]["with_linear_lat"], "#dc2626", "s")
    _add_hac("3-orbit OE Common Lat 47.9°S–36.3°S (N=49)", c1["3orbit_pooled_oe"]["common_lat_subset"], "#b91c1c", "D")
    _add_hac("10-cube FE Common Lat 47.9°S–36.3°S (N=53)", c1["10cube_fe"]["common_lat_subset"], "#b91c1c", "D")

    # Quadratic lat & lat x orbit
    _add_hac("10-cube FE + lat + lat² (N=152)", obs_conf["quadratic_lat_10cube_fe"], "#d97706", "^")
    _add_hac("10-cube FE + lat × orbit (N=152)", obs_conf["lat_x_orbit_10cube_fe"], "#d97706", "^")

    # Polygon shifts (baseline Orbit-FE)
    for k_p in ("dlat_-2", "dlat_+2", "dlon_-2", "dlon_+2", "expand_+2", "expand_-2"):
        r_p = obs_conf["polygon_perturbations"][k_p]["baseline_fe"]
        if np.isfinite(r_p["delta_corr"]):
            rows.append((f"Poly shift {k_p}° (N={r_p['n']}, {r_p['n_plains']}P/{r_p['n_tesserae']}T)", r_p["delta_corr"], r_p["ci_95_hac"][0], r_p["ci_95_hac"][1], "#059669", "v"))

    # Test-inverted null-restricted WCB 95% CIs (annotated where clipped)
    for k_w, lbl_w in [("3orbit_fe", "3-orbit FE Test-Inv. WCB* (K=3)"), ("10cube_fe", "10-cube FE Test-Inv. WCB* (K=10)"), ("8cube_fe", "8-cube FE Test-Inv. WCB* (K=8)")]:
        rw = c2[k_w]
        ti = rw["test_inverted_wcb"]
        rows.append((lbl_w, rw["delta_corr"], ti["ci_95_delta_corr_studentized"][0], ti["ci_95_delta_corr_studentized"][1], "#7c3aed", "P"))

    fig, (ax_l, ax_r) = plt.subplots(1, 2, figsize=(13.8, 8.6), dpi=300, sharey=True, gridspec_kw={"width_ratios": [2.2, 1.0]})
    ys = np.arange(len(rows))
    ax_l.axvline(0.0, color="#111827", ls="--", lw=1.2, zorder=1)
    ax_r.axvline(0.0, color="#111827", ls="--", lw=1.2, zorder=1)

    for yi, (lbl, est, lo, hi, col, mk) in enumerate(rows):
        # Left zoomed panel [-0.08, +0.10]
        ax_l.plot([lo, hi], [yi, yi], color=col, lw=1.8, alpha=0.9, zorder=2)
        ax_l.scatter([est], [yi], color=col, marker=mk, s=46, edgecolor="white", lw=0.4, zorder=3)
        # Right full-scale panel showing wide test-inverted WCB intervals
        ax_r.plot([lo, hi], [yi, yi], color=col, lw=1.6, alpha=0.9, zorder=2)
        ax_r.scatter([est], [yi], color=col, marker=mk, s=34, edgecolor="white", lw=0.4, zorder=3)

    ax_l.set_xlim(-0.075, 0.105)
    ax_r.set_xlim(-0.48, 0.60)
    ax_l.set_yticks(ys)
    ax_l.set_yticklabels([r[0] for r in rows], fontsize=8.0)
    ax_l.invert_yaxis()
    ax_l.set_xlabel("Calibrated Plains − Tesserae Contrast Δ_corr (Zoomed)")
    ax_r.set_xlabel("Full Scale (incl. WCB* CIs)")
    ax_l.set_title("(a) HAC 95% CIs & Confounding Sensitivity")
    ax_r.set_title("(b) Full-Scale View")
    ax_l.grid(True, axis="x")
    ax_r.grid(True, axis="x")

    # Visual separator lines
    for sep in (3.5, 9.5, 11.5, len(rows) - 3.5):
        ax_l.axhline(sep, color="#cbd5e1", ls="-", lw=0.8)
        ax_r.axhline(sep, color="#cbd5e1", ls="-", lw=0.8)

    handles = [
        plt.Line2D([0], [0], color="#1d4ed8", marker="o", lw=1.8, label="Baseline (no lat control)"),
        plt.Line2D([0], [0], color="#dc2626", marker="s", lw=1.8, label="Linear lat / common-lat band"),
        plt.Line2D([0], [0], color="#d97706", marker="^", lw=1.8, label="lat² / lat×orbit"),
        plt.Line2D([0], [0], color="#059669", marker="v", lw=1.8, label="Polygon shift (±2°, no lat)"),
        plt.Line2D([0], [0], color="#7c3aed", marker="P", lw=1.8, label="Test-inv. WCB 95% CI*"),
    ]
    fig.legend(
        handles=handles,
        loc="upper center",
        bbox_to_anchor=(0.54, 0.945),
        ncol=5,
        fontsize=7.7,
        frameon=True,
        framealpha=0.96,
        edgecolor="#cbd5e1",
    )
    fig.text(0.5, 0.01, "*Test-inverted null-restricted Rademacher WCB 95% CIs (MacKinnon & Webb 2017) hit the search-grid bounds (B₀ = −0.20 for K=8,10; +0.25 for K=3).", ha="center", fontsize=7.6, color="#475569")
    fig.suptitle("Consolidated Themis Regio 1.02 µm Contrast Forest Plot (All Robustness Checks)", fontsize=12.5, fontweight="bold", y=0.985)
    fig.tight_layout(rect=[0, 0.028, 1, 0.905])
    fig.savefig(out_path, dpi=300)
    plt.close(fig)


# ============================================================================
# MAIN
# ============================================================================

def main() -> int:
    t_start = time.perf_counter()
    timestamp = datetime.now(timezone.utc).isoformat()
    enable_exact_sparse_solver(min_nit=50)
    FIGS_DIR.mkdir(parents=True, exist_ok=True)
    RUNS_DIR.mkdir(parents=True, exist_ok=True)

    # Load locked reference artifacts
    s500 = json.loads((RUNS_DIR / "t500_route_a_summary.json").read_text(encoding="utf-8"))
    nit_audit = json.loads((RUNS_DIR / "nit_convergence_audit.json").read_text(encoding="utf-8"))
    ref_audit = json.loads((RUNS_DIR / "referee_response_audit.json").read_text(encoding="utf-8"))
    deep_fix = json.loads((RUNS_DIR / "deep_review_fixes.json").read_text(encoding="utf-8"))
    a_hat = float(s500["calibration"]["a_hat"])
    b_hat = float(s500["calibration"]["b_hat"])
    cov_ab = np.array(s500["calibration"]["cov_ab"], dtype=np.float64)

    d420 = np.load(RUNS_DIR / "t420_multi_window_mosaic_data.npz", allow_pickle=True)
    d470 = np.load(RUNS_DIR / "t470_monte_carlo_data.npz", allow_pickle=True)
    d500 = np.load(RUNS_DIR / "t500_route_a_data.npz", allow_pickle=True)
    d560 = np.load(RUNS_DIR / "t560_ten_cube_expansion_data.npz", allow_pickle=True)
    with open(RUNS_DIR / "t470_surrogates_1.02um.pkl", "rb") as f:
        surrogates = pickle.load(f)

    idx3 = d470["support_indices"]
    orbs3 = d420["orbit_ids"][idx3]
    lats3 = d420["latitudes"][idx3]
    lons3 = d420["longitudes"][idx3]
    alts3 = d470["support_alts_km"]
    eps3 = d420["emissivity_102"][idx3]
    G3 = (d470["support_units"] == "Regional Volcanic Plains").astype(float)

    orbs10 = d560["supp_orbits"]
    lats10 = d560["supp_lats"]
    lons10 = d560["supp_lons"]
    alts10 = d560["supp_alts"]
    eps10 = d560["supp_eps"]
    G10 = d560["supp_G"]

    print("=" * 84)
    print("PEER-REVIEW UPGRADE VERIFICATION SUITE & 5 PUBLICATION FIGURES")
    print(f"Timestamp: {timestamp} | s_0={S0_OP}")
    print("=" * 84)

    # ------------------------------------------------------------------
    # PART A.1: Sparse LU Diagnostics
    # ------------------------------------------------------------------
    print("\n[A.1] Sparse LU residual & condition-number diagnostics...")
    sparse_lu_diag: List[Dict[str, Any]] = []
    for wl in (1.02, 1.74):
        for sc in (0.105, 0.3254, 0.50):
            dtau, w0, pm, lp, b_surf, tg, ta, _a, _ts, _wn = _build_venus_column_inputs(wl, sc, ng1=4, strat_kind="standard", n_radii=30)
            for ep in (0.6, 0.8, 1.0):
                A, b, ne, *_ = _assemble_sparse_system(dtau, w0, pm, lp, b_surf, ep, ng1=4, dtau_max=0.30)
                x = spsolve(A, b)
                rel_res = float(np.linalg.norm(A @ x - b) / max(np.linalg.norm(b), 1e-30))
                # Estimate 1-norm condition number kappa_1(A) = ||A||_1 * ||A^-1||_1
                lu = splu(A)
                inv_op = LinearOperator(A.shape, matvec=lu.solve, rmatvec=lambda v: lu.solve(v, trans="T"), dtype=np.float64)
                norm_a = float(sparse.linalg.norm(A, ord=1))
                norm_ainv = float(onenormest(inv_op, t=2))
                kappa_1 = float(norm_a * norm_ainv)
                row = {
                    "wavelength_um": wl,
                    "cloud_scale": sc,
                    "eps": ep,
                    "ng1": 4,
                    "n_elements": int(ne),
                    "n_dof": int(A.shape[0]),
                    "nnz": int(A.nnz),
                    "rel_residual_l2": rel_res,
                    "norm_1_A": norm_a,
                    "norm_1_Ainv_est": norm_ainv,
                    "kappa_1_est": kappa_1,
                }
                sparse_lu_diag.append(row)
                if ep == 0.8:
                    print(f"  {wl:.2f}um s={sc:.4f} eps={ep:.1f} | N={A.shape[0]:4d}, nnz={A.nnz:6d} | rel_res={rel_res:.2e} | kappa_1={kappa_1:.2e}")

    # ------------------------------------------------------------------
    # PART A.2: Stream-Order Convergence (ng1 = 4, 8, 12, 16)
    # ------------------------------------------------------------------
    print("\n[A.2] Stream-order convergence (8, 16, 24, 32 streams)...")
    stream_conv: Dict[str, Any] = {}
    for label, wl, sc in [
        ("operational_s03254_1.02um", 1.02, S0_OP),
        ("nominal_s050_1.02um", 1.02, 0.50),
        ("nominal_s050_1.74um", 1.74, 0.50),
    ]:
        block: Dict[str, Any] = {}
        for ng1 in (4, 8, 12, 16):
            nr = 30 if ng1 == 4 else 50
            r0 = _solve_rt_wl_cm_to_um(wl, sc, EPS_NOM, 28.0, ng1, 0.30, "standard", nr)
            rep = _solve_rt_wl_cm_to_um(wl, sc, EPS_NOM + 0.05, 28.0, ng1, 0.30, "standard", nr)
            rem = _solve_rt_wl_cm_to_um(wl, sc, EPS_NOM - 0.05, 28.0, ng1, 0.30, "standard", nr)
            rcp = _solve_rt_wl_cm_to_um(wl, sc * 1.05, EPS_NOM, 28.0, ng1, 0.30, "standard", nr)
            rcm = _solve_rt_wl_cm_to_um(wl, sc * 0.95, EPS_NOM, 28.0, ng1, 0.30, "standard", nr)
            j_eps = float((np.log(rep["I_um"]) - np.log(rem["I_um"])) / 0.10)
            j_c = float((np.log(rcp["I_um"]) - np.log(rcm["I_um"])) / (np.log(1.05) - np.log(0.95)))
            block[f"ng1_{ng1}"] = {
                "n_streams": 2 * ng1,
                "I_um": r0["I_um"],
                "tau_aer": r0["tau_aer"],
                "dlnI_deps": j_eps,
                "dlnI_dlns": j_c,
                "tradeoff_abs": float(abs(j_c / j_eps)),
            }
        ref16 = block["ng1_16"]
        for ng1 in (4, 8, 12, 16):
            b = block[f"ng1_{ng1}"]
            b["rel_diff_I_vs_ng1_16_pct"] = float(100.0 * (b["I_um"] - ref16["I_um"]) / ref16["I_um"])
            b["rel_diff_jeps_vs_ng1_16_pct"] = float(100.0 * (b["dlnI_deps"] - ref16["dlnI_deps"]) / ref16["dlnI_deps"])
            b["rel_diff_jc_vs_ng1_16_pct"] = float(100.0 * (b["dlnI_dlns"] - ref16["dlnI_dlns"]) / ref16["dlnI_dlns"])
            print(f"  {label:<26} n_str={2*ng1:2d} | I={b['I_um']:.6f} ({b['rel_diff_I_vs_ng1_16_pct']:+.4f}%) | Jε={b['dlnI_deps']:.5f} | Jc={b['dlnI_dlns']:.5f}")
        stream_conv[label] = block

    # ------------------------------------------------------------------
    # PART A.3: Energy / Flux Conservation Check
    # ------------------------------------------------------------------
    print("\n[A.3] Net flux conservation check...")
    b_iso = float(planck_wavelength_um(T_SURF_NOM, np.array([1.02]))[0])
    f_in = float(np.pi * b_iso)
    flux_checks: Dict[str, Any] = {}
    for cname, w0_val, tau_tot, eps_val, dt_max in [
        ("conservative_scattering_w0_1.0_tau10_dt0.30", 1.0, 10.0, 1.0, 0.30),
        ("conservative_scattering_w0_1.0_tau10_dt0.05", 1.0, 10.0, 1.0, 0.05),
        ("near_conservative_w0_0.9999_tau22.4_dt0.30", 0.9999, 22.4, 1.0, 0.30),
        ("pure_absorption_w0_0.0_tau10_dt0.30", 0.0, 10.0, 1.0, 0.30),
    ]:
        n_lay = 20
        dtau_c = np.full(n_lay, tau_tot / n_lay, dtype=np.float64)
        w0_c = np.full(n_lay, w0_val, dtype=np.float64)
        pm_c = [np.array([1.0], dtype=np.float64) for _ in range(n_lay)]
        lp_c = np.full(n_lay, b_iso, dtype=np.float64)
        A_c, b_c, ne_c, pl_c, tau_ec, quad_c, s_ec, *_ = _assemble_sparse_system(dtau_c, w0_c, pm_c, lp_c, b_iso, eps_val, ng1=4, dtau_max=dt_max)
        x_c = spsolve(A_c, b_c).reshape(ne_c + 1, 2, 4)
        i_up = x_c[:, 0, :]
        i_dn = x_c[:, 1, :]
        w_h = quad_c.w_hemisphere
        mu_h = quad_c.mu_hemisphere
        wmu = w_h * mu_h
        f_up = 2.0 * np.pi * (i_up @ wmu)
        f_dn = 2.0 * np.pi * (i_dn @ wmu)
        f_net = f_up - f_dn
        max_div_raw = float(np.max(np.abs(f_net - f_net[0])) / f_in)
        # Continuum energy balance (midpoint J)
        j_mid = 0.25 * ((i_up[:-1] + i_up[1:]) @ w_h + (i_dn[:-1] + i_dn[1:]) @ w_h)
        q_cont = 4.0 * np.pi * tau_ec * (1.0 - w0_c[pl_c]) * (lp_c[pl_c] - j_mid)
        df_net = f_net[:-1] - f_net[1:]
        tot_eb_cont = float(abs((f_net[0] - f_net[-1]) - np.sum(q_cont)) / f_in)
        # Exact discrete-element energy balance for the solved constant-source step scheme
        # (for isotropic phase function: J_scat = omega0 * j_mid; source = J_scat + (1 - omega0)*B)
        j_src = w0_c[pl_c][:, None] * j_mid[:, None] + s_ec[:, None]
        oma_c = 1.0 - np.exp(-tau_ec[:, None] / mu_h[None, :])
        df_net_disc = 2.0 * np.pi * np.sum(
            wmu[None, :] * oma_c * ((j_src - i_up[1:]) + (j_src - i_dn[:-1])),
            axis=1,
        )
        max_eb_disc = float(np.max(np.abs(df_net - df_net_disc)) / f_in)
        tot_eb_disc = float(abs((f_net[0] - f_net[-1]) - np.sum(df_net_disc)) / f_in)
        flux_checks[cname] = {
            "omega0": w0_val,
            "tau_total": tau_tot,
            "dtau_max": dt_max,
            "n_elements": int(ne_c),
            "F_in": f_in,
            "F_net_TOA": float(f_net[0]),
            "F_net_BOA": float(f_net[-1]),
            "max_flux_divergence_over_Fin": max_div_raw,
            "total_column_EB_continuum_err_over_Fin": tot_eb_cont,
            "max_element_EB_discrete_err_over_Fin": max_eb_disc,
            "total_column_EB_discrete_err_over_Fin": tot_eb_disc,
        }
        print(f"  {cname:<44} | max|ΔF|/F_in={max_div_raw:.2e} | cont_EB={tot_eb_cont:.2e} | disc_EB={tot_eb_disc:.2e}")

    # ------------------------------------------------------------------
    # PART A.4: Runtime Benchmark Protocol & Leftover Audit Specs
    # ------------------------------------------------------------------
    print("\n[A.4] Runtime benchmarks (5 repeats) & leftover audit specs...")
    dt4, w04, pm4, lp4, bs4, *_ = _build_venus_column_inputs(1.02, S0_OP, 4, "standard", 30)
    dt8, w08, pm8, lp8, bs8, *_ = _build_venus_column_inputs(1.02, 0.50, 8, "standard", 50)
    mu28 = -float(np.cos(np.radians(28.0)))

    def _bench(fn, repeats=5):
        # Warm-up 1 call
        fn()
        times_ms = []
        for _ in range(repeats):
            t0 = time.perf_counter()
            fn()
            times_ms.append((time.perf_counter() - t0) * 1000.0)
        return {
            "repeats": repeats,
            "median_ms": float(np.median(times_ms)),
            "min_ms": float(np.min(times_ms)),
            "max_ms": float(np.max(times_ms)),
            "all_ms": [float(v) for v in times_ms],
        }

    # Clear operator cache inside timing comparisons for cold-start honesty
    import experiments.scripts.fast_thermal_solver as fts_mod
    timings = {
        "gsit_nit100_ng1_4_s03254": _bench(lambda: _ORIG_SOLVER(dt4, w04, pm4, lp4, bs4, EPS_NOM, mu_toa=mu28, ng1=4, nit=100, dtau_max=0.30), 5),
        "gsit_nit400_ng1_4_s03254": _bench(lambda: _ORIG_SOLVER(dt4, w04, pm4, lp4, bs4, EPS_NOM, mu_toa=mu28, ng1=4, nit=400, dtau_max=0.30), 5),
        "sparse_lu_ng1_4_s03254": _bench(lambda: (fts_mod._OPLIB_CACHE.clear(), solve_multilayer_thermal_exact_sparse(dt4, w04, pm4, lp4, bs4, EPS_NOM, mu_toa=mu28, ng1=4, nit=100, dtau_max=0.30)), 5),
        "sparse_lu_ng1_4_s03254_cached": _bench(lambda: solve_multilayer_thermal_exact_sparse(dt4, w04, pm4, lp4, bs4, EPS_NOM, mu_toa=mu28, ng1=4, nit=100, dtau_max=0.30), 5),
        "gsit_nit100_ng1_8_s050": _bench(lambda: _ORIG_SOLVER(dt8, w08, pm8, lp8, bs8, EPS_NOM, mu_toa=mu28, ng1=8, nit=100, dtau_max=0.30), 5),
        "sparse_lu_ng1_8_s050": _bench(lambda: (fts_mod._OPLIB_CACHE.clear(), solve_multilayer_thermal_exact_sparse(dt8, w08, pm8, lp8, bs8, EPS_NOM, mu_toa=mu28, ng1=8, nit=100, dtau_max=0.30)), 5),
    }
    runtime_bench = {
        "cpu_model": _get_cpu_model(),
        "cpu_count": int(os.cpu_count() or 1),
        "python_version": platform.python_version(),
        "numpy_version": np.__version__,
        "scipy_version": scipy.__version__,
        "timings_ms": timings,
        "speedup_ng1_4_nit400_cold": float(timings["gsit_nit400_ng1_4_s03254"]["median_ms"] / timings["sparse_lu_ng1_4_s03254"]["median_ms"]),
        "speedup_ng1_4_nit400_cached": float(timings["gsit_nit400_ng1_4_s03254"]["median_ms"] / timings["sparse_lu_ng1_4_s03254_cached"]["median_ms"]),
    }
    print(f"  CPU: {runtime_bench['cpu_model']} ({runtime_bench['cpu_count']} vCPUs) | Py {runtime_bench['python_version']} | NP {np.__version__} | SP {scipy.__version__}")
    print(f"  ng1=4: GSIT(400)={timings['gsit_nit400_ng1_4_s03254']['median_ms']:.1f} ms | Sparse LU cold={timings['sparse_lu_ng1_4_s03254']['median_ms']:.1f} ms ({runtime_bench['speedup_ng1_4_nit400_cold']:.1f}x) | cached={timings['sparse_lu_ng1_4_s03254_cached']['median_ms']:.2f} ms ({runtime_bench['speedup_ng1_4_nit400_cached']:.0f}x)")

    # (b) Cubic-spline surrogate max interpolation error vs direct exact sparse LU
    # Reconstruct forward wrapper for 5 representative support footprints using cube headers
    print("  Checking cubic-spline surrogate error vs. direct exact sparse LU...")
    atm_base = build_venus_atmosphere()
    pw_base = SulfuricAcidRefractiveIndex.from_palmer_williams_1975()
    lut_base = generate_aerosol_lookup_table(
        wavenumbers_cm_inv=np.linspace(8000.0, 10000.0, 11),
        refractive_index=pw_base,
        modes=[ModalSizeDistribution.mode_1(), ModalSizeDistribution.mode_2(), ModalSizeDistribution.mode_3()],
        n_radii=30,
        n_moments=8,
    )
    raw_aer = VenusAerosolModel(lookup_table=lut_base)
    from venus_rt.spectroscopy import CalibratedWindowContinuumModel
    cont_102 = CalibratedWindowContinuumModel.for_window("1.02um")
    # Pick 5 spread-out footprints across VI0112_01
    m112 = np.where((orbs3 == "VI0112_01"))[0]
    pick_local = m112[np.linspace(0, len(m112) - 1, 5, dtype=int)]
    cube112 = load_virtis_m_cube(REPO_ROOT / "data/virtis/VI0112_01.CAL", REPO_ROOT / "data/virtis/VI0112_01.GEO", use_memmap=True)
    off_eps = np.array([0.35, 0.45, 0.55, 0.65, 0.75, 0.85, 0.95])
    off_lns = np.array([-0.30, -0.10, 0.10, 0.30])
    rel_errs_spline = []
    for li_s in pick_local:
        gi = int(idx3[li_s])
        ln_i = int(d420["lines"][gi])
        sa_i = int(d420["samples"][gi])
        surr_i = surrogates[li_s]
        from venus_rt.pds.data_models import VIRTISPixelGeometry
        from venus_rt.retrieval import VIRTISForwardModelWrapper
        geom_i = VIRTISPixelGeometry(
            latitude_deg=float(d420["latitudes"][gi]),
            longitude_deg=float(d420["longitudes"][gi]),
            incidence_angle_deg=float(cube112.incidence_angle[ln_i, sa_i]),
            emission_angle_deg=float(cube112.emission_angle[ln_i, sa_i]),
            phase_angle_deg=float(cube112.phase_angle[ln_i, sa_i]),
            surface_elevation_m=float(d420["virtis_elev_km"][gi] * 1000.0),
        )
        ch_wns = 1.0e4 / surr_i.ch_waves
        gt_i = compute_continuum_optical_depth(atm_base.layers, ch_wns, model=cont_102)
        fm_i = VenusNightsideForwardModel(VenusNightsideForwardConfig(
            atmosphere=atm_base,
            aerosol_model=ScaledAerosolModel(raw_aer, scale_factor=S0_OP),
            surface_emissivity=0.85,
            emission_angle_deg=geom_i.emission_angle_deg,
            ng1=4, nit=100, dtau_max=0.30,
        ))
        wr_i = VIRTISForwardModelWrapper(fm_i, surr_i.ch_waves, geometry=geom_i, gas_optical_depth=gt_i)
        for ep in off_eps:
            for lns in off_lns:
                y_dir = wr_i.evaluate(RetrievalState(emissivity=float(ep), ln_cloud_scale=float(lns)))
                y_sur = surr_i.evaluate_nominal(RetrievalState(emissivity=float(ep), ln_cloud_scale=float(lns)))
                rel_errs_spline.append(float(np.max(np.abs(y_sur - y_dir) / np.maximum(np.abs(y_dir), 1e-30))))
    spline_err = {
        "n_footprints": 5,
        "n_offgrid_points_per_footprint": int(len(off_eps) * len(off_lns)),
        "offgrid_eps": off_eps.tolist(),
        "offgrid_ln_s": off_lns.tolist(),
        "max_rel_err": float(np.max(rel_errs_spline)),
        "median_rel_err": float(np.median(rel_errs_spline)),
        "p95_rel_err": float(np.percentile(rel_errs_spline, 95)),
    }
    print(f"  Spline vs. direct sparse LU: max={spline_err['max_rel_err']:.3e}, med={spline_err['median_rel_err']:.3e}")

    # (d) Digitized polygons formatted cleanly in °S / °E
    polys_raw = get_official_geological_polygons()
    poly_boxes: Dict[str, List[Dict[str, float]]] = {}
    for uname, plist in polys_raw.items():
        poly_boxes[uname] = [
            {
                "lon_min_E": float(p[:, 0].min()),
                "lon_max_E": float(p[:, 0].max()),
                "lat_south_max_S": float(abs(p[:, 1].min())),
                "lat_south_min_S": float(abs(p[:, 1].max())),
            }
            for p in plist
        ]

    leftover_specs = {
        "korkin_validation_solar_only_scope": {
            "scope_note": "Published solar-only (no thermal emission) benchmarks reproduced at 2-decimal precision (VALIDATION_MATRIX.md V2/V3 PASS).",
            "V2_single_layer_CPC_Table3_vs_IPOL": {
                "rayleigh_max_mean_pct": {"TOA": [0.02, 0.02], "BOA": [0.02, 0.02]},
                "aerosol_max_mean_pct": {"TOA": [0.10, 0.07], "BOA": [0.12, 0.06]},
            },
            "V3_multilayer_IPRT_MYSTIC": {
                "Case1_B1": {"TOA": [0.05, 0.02], "LOA": [0.24, 0.06], "BOA": [0.05, 0.02]},
                "Case2_B2": {"TOA": [0.03, 0.01], "LOA": [0.09, 0.02], "BOA": [0.05, 0.01]},
                "Case3_B3": {"TOA": [0.05, 0.01], "LOA": [0.27, 0.05], "BOA": [0.39, 0.06]},
                "Case4_B3_Lambert": {"TOA": [0.05, 0.01], "LOA": [0.20, 0.03], "BOA": [0.33, 0.05]},
            },
        },
        "cubic_spline_interpolation_error": spline_err,
        "optimization_bounds": {
            "oe_emissivity_bounds": [0.05, 1.00],
            "oe_ln_cloud_scale_bounds": [-3.0, 3.0],
            "surrogate_eps_grid_bounds": [0.30, 1.00],
            "surrogate_ln_cloud_grid_bounds": [-0.40, 0.40],
            "nature_cloud_mult_bounds": [0.80, 1.30],
        },
        "digitized_polygon_boxes_ivanov_head_2011": poly_boxes,
        "spectral_bandpass_evaluation": {
            "operational_1.02um_mode": "monochromatic_per_VIRTIS_channel_center",
            "srf_convolution_applied_in_retrieval": False,
            "channels_per_footprint_1.02um": sorted(set(len(s.ch_waves) for s in surrogates)),
            "example_channel_wavelengths_um": [float(w) for w in surrogates[0].ch_waves],
        },
    }

    # ------------------------------------------------------------------
    # PART B.5: Experiment 3 - Synthetic Latitude-Confounding Test
    # ------------------------------------------------------------------
    print("\n[B.5] Experiment 3: Synthetic latitude-confounding test (R=200 each)...")
    # Choose latitude cloud-opacity slope producing retrieved beta_lat ~ -0.00075 deg^-1
    # Note: dlnI/deps ~ 0.364, dlnI/dlns ~ -0.83 => deps/dlns ~ -0.44 => dlns/dlat ~ +0.0017..0.0040 deg^-1
    # We use +0.0040 deg^-1 (gives ~ -0.00075 to -0.00090 after OE attenuation b_hat ~ 0.46!)
    lat_ref3 = float(np.median(lats3))
    lat_ln_s_slope = 0.0040
    m3_all = np.isin(d420["orbit_ids"], ORBITS_3)
    dist_all_3 = compute_pairwise_distances(d420["latitudes"][m3_all], d420["longitudes"][m3_all])
    surr_pkl_str = str(RUNS_DIR / "t470_surrogates_1.02um.pkl")
    n_workers = min(os.cpu_count() or 1, 4)
    b5_jobs = []
    for k_d, d_val in [("delta_0.00", 0.00), ("delta_0.03", 0.03), ("delta_0.06", 0.06)]:
        cf = generate_spatially_correlated_cloud_fields(dist_all_3, 200, CLOUD_CORRELATION_LENGTH_KM, CLOUD_SIGMA, seed=510000 + int(d_val * 10000))[idx3, :]
        b5_jobs.append((k_d, surr_pkl_str, None, G3, alts3, orbs3, cf, [d_val], [0.80], 610000 + int(d_val * 10000), 1.0, lats3, lat_ln_s_slope, lat_ref3, True))
    with mp.Pool(processes=n_workers) as pool:
        b5_out = dict(pool.map(_parallel_oe_worker, b5_jobs))
    lat_sim_137: Dict[str, Any] = {}
    for k_d, d_val in [("delta_0.00", 0.00), ("delta_0.03", 0.03), ("delta_0.06", 0.06)]:
        ens = b5_out[k_d]
        r_base = _eval_frozen_cal(ens["deltas"], ens["b_vals"], ens["se_b_vals"], a_hat, b_hat, cov_ab)
        r_lat = _eval_frozen_cal(ens["deltas"], ens["b_lat_vals"], ens["se_b_lat_vals"], a_hat, b_hat, cov_ab)
        lat_sim_137[k_d] = {"baseline_fe": r_base, "plus_lat_fe": r_lat}
        print(f"  N=137 Δ={d_val:+.2f} | Base FE: bias={r_base['mean_bias']:+.4f}, RMSE={r_base['rmse']:.4f}, rej={r_base['reject_zero_rate_pct']:5.1f}% | +lat FE: bias={r_lat['mean_bias']:+.4f}, RMSE={r_lat['rmse']:.4f}, rej={r_lat['reject_zero_rate_pct']:5.1f}%")

    # Also N=152 geometry (attenuated linear DGP matching observed b_hat=0.464, beta_lat=-0.00094, s_res=0.0217)
    dist10 = compute_pairwise_distances(lats10, lons10)
    u_orbs10 = [o for o in ORBITS_10 if np.any(orbs10 == o)]
    D10 = np.column_stack([(orbs10 == o).astype(float) for o in u_orbs10])
    X10_b = np.column_stack([D10, G10, alts10])
    X10_l = np.column_stack([D10, G10, alts10, lats10])
    beta_lat_obs = float(deep_fix["check_1_latitude_confounding"]["10cube_fe"]["with_linear_lat"]["beta_lat_per_deg"])
    s_res_obs = float(deep_fix["check_1_latitude_confounding"]["10cube_fe"]["with_linear_lat"]["residual_std"])
    chol10 = np.linalg.cholesky(np.exp(-dist10 / 100.0) + np.eye(len(G10)) * 1e-4)
    lat_sim_152: Dict[str, Any] = {}
    for k_d, d_val in [("delta_0.00", 0.00), ("delta_0.03", 0.03), ("delta_0.06", 0.06)]:
        rng10 = np.random.default_rng(710000 + int(d_val * 10000))
        b_b, seb_b, b_l, seb_l = np.zeros(200), np.zeros(200), np.zeros(200), np.zeros(200)
        for r in range(200):
            err = s_res_obs * (chol10 @ rng10.normal(size=len(G10)))
            y = 0.84 + (a_hat + b_hat * d_val) * G10 - 0.008 * alts10 + beta_lat_obs * (lats10 - float(np.mean(lats10))) + err
            bb = np.linalg.lstsq(X10_b, y, rcond=None)[0]
            rb = y - X10_b @ bb
            s2b = float(np.sum(rb**2) / (len(G10) - X10_b.shape[1]))
            ixb = np.linalg.pinv(X10_b.T @ X10_b)
            b_b[r], seb_b[r] = float(bb[len(u_orbs10)]), float(np.sqrt(s2b * ixb[len(u_orbs10), len(u_orbs10)]))

            bl = np.linalg.lstsq(X10_l, y, rcond=None)[0]
            rl = y - X10_l @ bl
            s2l = float(np.sum(rl**2) / (len(G10) - X10_l.shape[1]))
            ixl = np.linalg.pinv(X10_l.T @ X10_l)
            b_l[r], seb_l[r] = float(bl[len(u_orbs10)]), float(np.sqrt(s2l * ixl[len(u_orbs10), len(u_orbs10)]))
        dd = np.full(200, d_val)
        r_base = _eval_frozen_cal(dd, b_b, seb_b, a_hat, b_hat, cov_ab)
        r_lat = _eval_frozen_cal(dd, b_l, seb_l, a_hat, b_hat, cov_ab)
        lat_sim_152[k_d] = {"baseline_fe": r_base, "plus_lat_fe": r_lat}
        print(f"  N=152 Δ={d_val:+.2f} | Base FE: bias={r_base['mean_bias']:+.4f}, RMSE={r_base['rmse']:.4f}, rej={r_base['reject_zero_rate_pct']:5.1f}% | +lat FE: bias={r_lat['mean_bias']:+.4f}, RMSE={r_lat['rmse']:.4f}, rej={r_lat['reject_zero_rate_pct']:5.1f}%")

    # ------------------------------------------------------------------
    # PART B.6: Observational Confounding & Polygon-Edge Perturbations
    # ------------------------------------------------------------------
    print("\n[B.6] Observational quadratic lat, lat×orbit, and polygon-edge perturbations...")
    lat_c = lats10 - float(np.mean(lats10))
    # Quadratic lat
    X_q = np.column_stack([D10, G10, alts10, lat_c, lat_c**2])
    bq, rq, s2q, _seq, sehq, _ = _fit_conley_hac(X_q, eps10, dist10, BLUR_SCALE_KM)
    quad_res = {
        "n": int(len(eps10)),
        "raw_B": float(bq[len(u_orbs10)]),
        "se_B_hac": float(sehq[len(u_orbs10)]),
        "beta_lat": float(bq[-2]),
        "beta_lat2": float(bq[-1]),
        "p_beta_lat2_hac": float(2.0 * stats.norm.sf(abs(bq[-1] / sehq[-1]))),
        "residual_std": float(np.sqrt(s2q)),
        **_calibrate_contrast(float(bq[len(u_orbs10)]), float(sehq[len(u_orbs10)]), a_hat, b_hat, cov_ab),
    }

    # lat x orbit interaction (multi-unit orbits VI0112_01, VI0113_01, VI0114_01)
    int_cols = [lat_c * (orbs10 == o).astype(float) for o in ORBITS_3]
    X_i = np.column_stack([D10, G10, alts10, *int_cols])
    bi, ri, s2i, _sei, sehi, _ = _fit_conley_hac(X_i, eps10, dist10, BLUR_SCALE_KM)
    inter_res = {
        "n": int(len(eps10)),
        "raw_B": float(bi[len(u_orbs10)]),
        "se_B_hac": float(sehi[len(u_orbs10)]),
        "beta_lat_by_orbit": {o: float(bi[len(u_orbs10) + 2 + k]) for k, o in enumerate(ORBITS_3)},
        "residual_std": float(np.sqrt(s2i)),
        **_calibrate_contrast(float(bi[len(u_orbs10)]), float(sehi[len(u_orbs10)]), a_hat, b_hat, cov_ab),
    }
    print(f"  Quadratic lat (N=152): Δ={quad_res['delta_corr']:+.4f}±{quad_res['se_delta_hac']:.4f} (p={quad_res['p_hac']:.3f}) | β_lat2={quad_res['beta_lat2']:+.2e} (p={quad_res['p_beta_lat2_hac']:.3f})")
    print(f"  lat×orbit    (N=152): Δ={inter_res['delta_corr']:+.4f}±{inter_res['se_delta_hac']:.4f} (p={inter_res['p_hac']:.3f})")

    # Polygon-edge perturbations on full N=514 -> common support [0.52, 1.84] km
    all_o5 = d560["all_orbits"]
    all_la5 = d560["all_lats"]
    all_lo5 = d560["all_lons"]
    all_z5 = d560["all_alts"]
    all_e5 = d560["all_eps102"]
    supp_z_mask = (all_z5 >= SUPPORT_Z_MIN) & (all_z5 <= SUPPORT_Z_MAX)

    poly_pert: Dict[str, Any] = {}
    for pkey, dlat, dlon, expd in [
        ("nominal_0", 0.0, 0.0, 0.0),
        ("dlat_-2", -2.0, 0.0, 0.0),
        ("dlat_-1", -1.0, 0.0, 0.0),
        ("dlat_+1", 1.0, 0.0, 0.0),
        ("dlat_+2", 2.0, 0.0, 0.0),
        ("dlon_-2", 0.0, -2.0, 0.0),
        ("dlon_-1", 0.0, -1.0, 0.0),
        ("dlon_+1", 0.0, 1.0, 0.0),
        ("dlon_+2", 0.0, 2.0, 0.0),
        ("expand_-2", 0.0, 0.0, -2.0),
        ("expand_-1", 0.0, 0.0, -1.0),
        ("expand_+1", 0.0, 0.0, 1.0),
        ("expand_+2", 0.0, 0.0, 2.0),
    ]:
        u_new = _classify_shifted_polygons(all_lo5, all_la5, dlat=dlat, dlon=dlon, expand_deg=expd)
        m_pt = supp_z_mask & np.isin(u_new, ["Regional Volcanic Plains", "Highland Tesserae"])
        np_c = int(np.sum(u_new[m_pt] == "Regional Volcanic Plains"))
        nt_c = int(np.sum(u_new[m_pt] == "Highland Tesserae"))
        if np_c < 3 or nt_c < 3:
            poly_pert[pkey] = {"baseline_fe": {"n": int(m_pt.sum()), "n_plains": np_c, "n_tesserae": nt_c, "delta_corr": float("nan")}}
            continue
        op = all_o5[m_pt]
        up = [o for o in ORBITS_10 if np.any(op == o)]
        Dp = np.column_stack([(op == o).astype(float) for o in up])
        Gp = (u_new[m_pt] == "Regional Volcanic Plains").astype(float)
        zp = all_z5[m_pt]
        lp_m = all_la5[m_pt]
        ep_m = all_e5[m_pt]
        dp_km = compute_pairwise_distances(lp_m, all_lo5[m_pt])
        Xb = np.column_stack([Dp, Gp, zp])
        bb, _, s2b, _, sehb, _ = _fit_conley_hac(Xb, ep_m, dp_km, BLUR_SCALE_KM)
        res_b = {"n": int(len(ep_m)), "n_plains": np_c, "n_tesserae": nt_c, "raw_B": float(bb[len(up)]), "se_B_hac": float(sehb[len(up)]), **_calibrate_contrast(float(bb[len(up)]), float(sehb[len(up)]), a_hat, b_hat, cov_ab)}
        Xl = np.column_stack([Dp, Gp, zp, lp_m])
        bl, _, s2l, _, sehl, _ = _fit_conley_hac(Xl, ep_m, dp_km, BLUR_SCALE_KM)
        res_l = {"n": int(len(ep_m)), "n_plains": np_c, "n_tesserae": nt_c, "raw_B": float(bl[len(up)]), "se_B_hac": float(sehl[len(up)]), "beta_lat": float(bl[-1]), **_calibrate_contrast(float(bl[len(up)]), float(sehl[len(up)]), a_hat, b_hat, cov_ab)}
        poly_pert[pkey] = {"baseline_fe": res_b, "plus_lat_fe": res_l}
        print(f"  Poly {pkey:<10} N={len(ep_m):3d} ({np_c:3d}P/{nt_c:2d}T) | Base={res_b['delta_corr']:+.4f}±{res_b['se_delta_hac']:.4f} | +lat={res_l['delta_corr']:+.4f}±{res_l['se_delta_hac']:.4f}")

    obs_conf = {
        "quadratic_lat_10cube_fe": quad_res,
        "lat_x_orbit_10cube_fe": inter_res,
        "polygon_perturbations": poly_pert,
    }

    # ------------------------------------------------------------------
    # PART B.7: Extended Calibration Transferability & Perturbations
    # ------------------------------------------------------------------
    print("\n[B.7] Extended calibration transferability & physical perturbations (R=200 each)...")
    # Compute exact sparse RT radiance ratio multipliers for ±3 K and ±20% Mode-3
    r_nom_ref = _solve_rt_wl_cm_to_um(1.02, S0_OP, EPS_NOM, 28.0, 4, 0.30, "standard", 30)["I_um"]
    r_tm3 = _solve_rt_wl_cm_to_um(1.02, S0_OP, EPS_NOM, 28.0, 4, 0.30, "standard", 30, delta_t_k=-3.0)["I_um"] / r_nom_ref
    r_tp3 = _solve_rt_wl_cm_to_um(1.02, S0_OP, EPS_NOM, 28.0, 4, 0.30, "standard", 30, delta_t_k=+3.0)["I_um"] / r_nom_ref
    r_m3_ref = _solve_rt_wl_cm_to_um(1.02, S0_OP, EPS_NOM, 28.0, 4, 0.30, "haus2014", 30, mode_3_scale=1.0)["I_um"]
    r_m3_m20 = _solve_rt_wl_cm_to_um(1.02, S0_OP, EPS_NOM, 28.0, 4, 0.30, "haus2014", 30, mode_3_scale=0.8)["I_um"] / r_m3_ref
    r_m3_p20 = _solve_rt_wl_cm_to_um(1.02, S0_OP, EPS_NOM, 28.0, 4, 0.30, "haus2014", 30, mode_3_scale=1.2)["I_um"] / r_m3_ref

    deltas_grid = [-0.06, 0.00, 0.03, 0.06]
    bases_grid = [0.75, 0.85]
    # 1. Cross-cube hold-out: calibrate on VI0112_01, validate on VI0113_01 + VI0114_01
    m_112 = orbs3 == "VI0112_01"
    m_134 = np.isin(orbs3, ["VI0113_01", "VI0114_01"])
    cf_200 = generate_spatially_correlated_cloud_fields(dist_all_3, 200, CLOUD_CORRELATION_LENGTH_KM, CLOUD_SIGMA, seed=810000)[idx3, :]
    cf_aniso = _generate_anisotropic_cloud_fields(lats3, lons3, 200, L_lon_km=424.26, L_lat_km=212.13, sigma=CLOUD_SIGMA, seed=890000)

    b7_jobs = [
        ("holdout_112", surr_pkl_str, np.where(m_112)[0].tolist(), G3[m_112], alts3[m_112], orbs3[m_112], cf_200[m_112, :], deltas_grid, bases_grid, 820000, 1.0, None, 0.0, 0.0, False),
        ("holdout_134", surr_pkl_str, np.where(m_134)[0].tolist(), G3[m_134], alts3[m_134], orbs3[m_134], cf_200[m_134, :], deltas_grid, bases_grid, 830000, 1.0, None, 0.0, 0.0, False),
        ("temp_minus3K", surr_pkl_str, None, G3, alts3, orbs3, cf_200, deltas_grid, bases_grid, 840000, r_tm3, None, 0.0, 0.0, False),
        ("temp_plus3K", surr_pkl_str, None, G3, alts3, orbs3, cf_200, deltas_grid, bases_grid, 850000, r_tp3, None, 0.0, 0.0, False),
        ("mode3_minus20", surr_pkl_str, None, G3, alts3, orbs3, cf_200, deltas_grid, bases_grid, 860000, r_m3_m20, None, 0.0, 0.0, False),
        ("mode3_plus20", surr_pkl_str, None, G3, alts3, orbs3, cf_200, deltas_grid, bases_grid, 870000, r_m3_p20, None, 0.0, 0.0, False),
        ("aniso_2to1", surr_pkl_str, None, G3, alts3, orbs3, cf_aniso, deltas_grid, bases_grid, 880000, 1.0, None, 0.0, 0.0, False),
    ]
    with mp.Pool(processes=n_workers) as pool:
        b7_out = dict(pool.map(_parallel_oe_worker, b7_jobs))

    ens_112 = b7_out["holdout_112"]
    fit_112 = _fit_linear_ab(ens_112["deltas"], ens_112["b_vals"])
    ens_134 = b7_out["holdout_134"]
    val_134_by_112 = _eval_frozen_cal(ens_134["deltas"], ens_134["b_vals"], ens_134["se_b_vals"], fit_112["a_hat"], fit_112["b_hat"], np.array(fit_112["cov_ab"]))
    val_134_by_full = _eval_frozen_cal(ens_134["deltas"], ens_134["b_vals"], ens_134["se_b_vals"], a_hat, b_hat, cov_ab)
    print(f"  Hold-out VI0112_01 cal: a={fit_112['a_hat']:+.4f}, b={fit_112['b_hat']:.4f}±{fit_112['se_b_hat']:.4f} | on VI0113+114 cov={val_134_by_112['coverage_95_pct']:.1f}% (vs full-cal {val_134_by_full['coverage_95_pct']:.1f}%)")

    pert_fits: Dict[str, Any] = {"holdout_VI0112_cal": fit_112}
    pert_evals: Dict[str, Any] = {}
    for pname, r_mult in [
        ("temp_minus3K", r_tm3),
        ("temp_plus3K", r_tp3),
        ("mode3_minus20", r_m3_m20),
        ("mode3_plus20", r_m3_p20),
        ("aniso_2to1", 1.0),
    ]:
        ens_p = b7_out[pname]
        pert_fits[pname] = _fit_linear_ab(ens_p["deltas"], ens_p["b_vals"])
        pert_evals[pname] = _eval_frozen_cal(ens_p["deltas"], ens_p["b_vals"], ens_p["se_b_vals"], a_hat, b_hat, cov_ab)
        print(f"  {pname:<16} | mult={r_mult:.4f} | fit b={pert_fits[pname]['b_hat']:.4f}±{pert_fits[pname]['se_b_hat']:.4f} | frozen cov={pert_evals[pname]['coverage_95_pct']:.1f}%, bias={pert_evals[pname]['median_bias']:+.4f}")

    ext_cal = {
        "radiance_multipliers": {"temp_minus3K": float(r_tm3), "temp_plus3K": float(r_tp3), "mode3_minus20": float(r_m3_m20), "mode3_plus20": float(r_m3_p20)},
        "cross_cube_holdout": {
            "cal_VI0112_01_fit": fit_112,
            "val_VI0113_114_using_VI0112_cal": val_134_by_112,
            "val_VI0113_114_using_full3_cal": val_134_by_full,
        },
        "perturbations_fit_ab": pert_fits,
        "perturbations_frozen_cal_eval": pert_evals,
    }

    # ------------------------------------------------------------------
    # Multi-window Jacobian spectrum for fig_jacobian_degeneracy.png
    # ------------------------------------------------------------------
    print("\n[C] Computing multi-window Jacobians & rendering 5 publication figures (300 DPI)...")
    wls_5 = [1.02, 1.10, 1.18, 1.74, 2.30]
    k_conts = [None, None, None, None, 1.36e-8]
    je_s0, jc_s0, je_h, jc_h = [], [], [], []
    for wl, kc in zip(wls_5, k_conts):
        for sc_v, st_k, l_je, l_jc in [(S0_OP, "standard", je_s0, jc_s0), (0.50, "haus2014", je_h, jc_h)]:
            rep = _solve_rt_wl_cm_to_um(wl, sc_v, EPS_NOM + 0.05, 28.0, 4, 0.30, st_k, 30, k_cont_override=kc)["I_um"]
            rem = _solve_rt_wl_cm_to_um(wl, sc_v, EPS_NOM - 0.05, 28.0, 4, 0.30, st_k, 30, k_cont_override=kc)["I_um"]
            rcp = _solve_rt_wl_cm_to_um(wl, sc_v * 1.05, EPS_NOM, 28.0, 4, 0.30, st_k, 30, k_cont_override=kc)["I_um"]
            rcm = _solve_rt_wl_cm_to_um(wl, sc_v * 0.95, EPS_NOM, 28.0, 4, 0.30, st_k, 30, k_cont_override=kc)["I_um"]
            l_je.append(float((np.log(rep) - np.log(rem)) / 0.10))
            l_jc.append(float((np.log(rcp) - np.log(rcm)) / (np.log(1.05) - np.log(0.95))))
    jac_spec = {"wavelengths_um": wls_5, "dlnI_deps_s03254": je_s0, "dlnI_dlns_s03254": jc_s0, "dlnI_deps_s050_haus": je_h, "dlnI_dlns_s050_haus": jc_h}

    # Exact N=137 footprint-level collinearity angles & Fisher condition numbers
    # using the exact Bezard2011 1.02 um (s=0.3254) + 1.74 um (s=0.50) worker
    # from run_referee_response_audit.py.
    cal_files_3 = [REPO_ROOT / "data" / "virtis" / f"{c}.CAL" for c in ORBITS_3]
    with rasterio.open(DEFAULT_MAGELLAN_TIF) as src:
        mag_arr = src.read(1)
        tasks_3 = extract_multi_window_tasks_from_cubes(cal_files_3, src, mag_arr)
    supp_tasks = [tasks_3[int(i)] for i in idx3]
    with mp.Pool(processes=min(4, os.cpu_count() or 1), initializer=_init_jac_worker) as pool:
        jac_list = pool.map(_exact_jac_worker, supp_tasks, chunksize=4)

    th1_arr = np.array([j["theta_1win_deg"] for j in jac_list], dtype=np.float64)
    th2_arr = np.array([j["theta_2win_deg"] for j in jac_list], dtype=np.float64)
    tr1_arr = np.array([j["ratio_102"] for j in jac_list], dtype=np.float64)
    tr2_arr = np.array([j["ratio_174"] for j in jac_list], dtype=np.float64)
    k1_arr = np.full(len(jac_list), np.inf, dtype=np.float64)
    k2_arr = np.array([
        float(np.linalg.cond(
            np.array([[j["je_102_mean"], j["jc_102_mean"]], [j["je_174"], j["jc_174"]]], dtype=np.float64).T
            @ np.array([[j["je_102_mean"], j["jc_102_mean"]], [j["je_174"], j["jc_174"]]], dtype=np.float64)
        ))
        for j in jac_list
    ], dtype=np.float64)
    fp_jac = {
        "theta_1win_arr": th1_arr.tolist(), "theta_2win_arr": th2_arr.tolist(),
        "tradeoff_102_arr": tr1_arr.tolist(), "tradeoff_174_arr": tr2_arr.tolist(),
        "fisher_cond_1win_arr": k1_arr.tolist(), "fisher_cond_2win_arr": k2_arr.tolist(),
    }

    fig_paths = {
        "fig_themis_context_and_map": FIGS_DIR / "fig_themis_context_and_map.png",
        "fig_solver_convergence_extended": FIGS_DIR / "fig_solver_convergence_extended.png",
        "fig_jacobian_degeneracy": FIGS_DIR / "fig_jacobian_degeneracy.png",
        "fig_calibration_recovery": FIGS_DIR / "fig_calibration_recovery.png",
        "fig_contrast_forest_summary": FIGS_DIR / "fig_contrast_forest_summary.png",
    }
    payload = {
        "timestamp": timestamp,
        "operational_aerosol_scale": S0_OP,
        "part_a1_sparse_lu_diagnostics": sparse_lu_diag,
        "part_a2_stream_order_convergence": stream_conv,
        "part_a3_flux_conservation": flux_checks,
        "part_a4_runtime_benchmark": runtime_bench,
        "part_a4_leftover_audit_specs": leftover_specs,
        "part_b5_synthetic_latitude_confounding": {"N137_full_oe": lat_sim_137, "N152_linear_dgp": lat_sim_152, "lat_ln_s_slope_deg_inv": lat_ln_s_slope},
        "part_b6_obs_confounding_and_polygons": obs_conf,
        "part_b7_extended_calibration": ext_cal,
        "multi_window_jacobian_spectrum": jac_spec,
        "multi_footprint_fisher_summary": {
            "source": "exact Bezard2011 1.02 um (s=0.3254) + 1.74 um (s=0.50) matching referee_response_audit.json",
            "median_theta_1win_deg": float(np.median(th1_arr)),
            "p05_p95_theta_1win_deg": [float(np.percentile(th1_arr, 5)), float(np.percentile(th1_arr, 95))],
            "median_theta_2win_deg": float(np.median(th2_arr)),
            "p05_p95_theta_2win_deg": [float(np.percentile(th2_arr, 5)), float(np.percentile(th2_arr, 95))],
            "median_tradeoff_102": float(np.median(tr1_arr)),
            "median_tradeoff_174": float(np.median(tr2_arr)),
            "median_fisher_cond_2win": float(np.median(k2_arr)),
            "p05_p95_fisher_cond_2win": [float(np.percentile(k2_arr, 5)), float(np.percentile(k2_arr, 95))],
        },
        "generated_figures": [str(fp.relative_to(REPO_ROOT)) for fp in fig_paths.values()],
        "runtime_seconds": float(time.perf_counter() - t_start),
    }
    OUT_JSON.write_text(json.dumps(payload, indent=2), encoding="utf-8")
    print(f"\nSaved {OUT_JSON.relative_to(REPO_ROOT)} (pre-plot)")

    _plot_fig_themis_context_and_map(d420, d560, fig_paths["fig_themis_context_and_map"])
    _plot_fig_solver_convergence_extended(nit_audit, stream_conv, runtime_bench, fig_paths["fig_solver_convergence_extended"])
    _plot_fig_jacobian_degeneracy(jac_spec, fp_jac, fig_paths["fig_jacobian_degeneracy"])
    _plot_fig_calibration_recovery(s500, d500, ref_audit, ext_cal, {"N137_full_oe": lat_sim_137, "N152": lat_sim_152}, fig_paths["fig_calibration_recovery"])
    _plot_fig_contrast_forest_summary(deep_fix, obs_conf, fig_paths["fig_contrast_forest_summary"])
    for nm, fp in fig_paths.items():
        print(f"  Saved {fp.relative_to(REPO_ROOT)} ({fp.stat().st_size / 1024:.0f} KB)")

    payload["runtime_seconds"] = float(time.perf_counter() - t_start)
    OUT_JSON.write_text(json.dumps(payload, indent=2), encoding="utf-8")
    print(f"\nCompleted in {payload['runtime_seconds']:.1f}s")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
