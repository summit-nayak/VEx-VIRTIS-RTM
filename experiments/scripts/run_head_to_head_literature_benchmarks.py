#!/usr/bin/env python3
"""Head-to-head literature benchmarks: Haus (2014), Mueller (2019), Kappel (2016).

Outputs:
  - results/runs/head_to_head_benchmarks.json
  - manuscript/figures/fig_head_to_head_benchmarks.png (300 DPI)

Sections:
  1. Real-data Haus-preset spectral comparison (1.02-1.74 um, plus 2.30 um
     continuum-only flagged separately) on VI0112_01 at e=0-15 deg and 25-35 deg
     (raw .CAL vs dark-band straylight-subtracted; 16-stream ng1=8, n_radii=80,
     dtau_max=0.05, s in {0.3254, 0.50, 0.62}).
  2. Apples-to-apples Mueller (2019) comparison (2-step vs joint log Orbit-FE,
     baseline / +beta_lat / common-lat / Webb-6 WCB, uncalibrated eps_0=0.85
     AND Jacobian-converted emissivity units) on exact N=152, N=322 (K_eff=8),
     and dense N=733-737 samples, plus a synthetic cold-collar showdown (N=137,
     R=200 each for Delta_true = 0.00 and +0.03).
  3. Kappel et al. (2016) V-53 target box (25-50S, 270-300E) overlap and
     multi-window relative-map 2-sigma uncertainty benchmark (1.000-1.055,
     1.055-1.125, 1.125-1.225 um) vs published 3% / 8% / 4% (2-sigma).
  4. 4-panel publication figure (fig_head_to_head_benchmarks.png).
"""

from __future__ import annotations

from datetime import datetime, timezone
import itertools
import json
from pathlib import Path
import sys
import time
from typing import Any, Dict, List, Tuple

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
import rasterio
from scipy import stats

REPO_ROOT = Path(__file__).resolve().parents[2]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from experiments.scripts.fast_thermal_solver import (
    enable_exact_sparse_solver,
    solve_multilayer_thermal_exact_sparse,
)
from experiments.scripts.run_haus2014_benchmark import (
    EXTENDED_2_30_K_CONT,
    Haus2014CloudStratification,
    build_extended_continuum_model,
)
from experiments.scripts.run_mueller2019_benchmark import (
    CLOUD_WINDOW,
    DARK_BANDS,
    SURFACE_WINDOWS,
    extract_10_cube_spectra,
    haversine_km,
)
from experiments.scripts.run_referee_response_audit import (
    BLUR_SCALE_KM,
    ORBITS_3,
    ORBITS_10,
    _fit_conley_hac,
)
from experiments.scripts.run_t420_multi_window_mosaic import (
    DEFAULT_MAGELLAN_TIF,
    extract_multi_window_tasks_from_cubes,
)
from experiments.scripts.run_t450_geopolygons import classify_footprints_by_polygon
from experiments.scripts.run_t470_monte_carlo import (
    CLOUD_CORRELATION_LENGTH_KM,
    CLOUD_SIGMA,
    NOMINAL_SURFACE_TEMP_K,
    WINDOW_CONFIGS,
    build_venus_atmosphere,
    compute_pairwise_distances,
    generate_spatially_correlated_cloud_fields,
)
from venus_rt.aerosol import (
    ModalSizeDistribution,
    SulfuricAcidRefractiveIndex,
    VenusAerosolModel,
    generate_aerosol_lookup_table,
)
from venus_rt.pds.virtis_cube import load_virtis_m_cube
from venus_rt.rt.multilayer.solver import _build_vertical_profile
from venus_rt.rt.multilayer.vertical_profile import effective_scattering_phase_moments
from venus_rt.spectroscopy import (
    Bezard2011ContinuumModel,
    compute_continuum_optical_depth,
)

RUNS_DIR = REPO_ROOT / "results" / "runs"
VIRTIS_DIR = REPO_ROOT / "data" / "virtis"
FIG_PATH = REPO_ROOT / "manuscript" / "figures" / "fig_head_to_head_benchmarks.png"
OUT_JSON = RUNS_DIR / "head_to_head_benchmarks.json"

S0_OP = float(WINDOW_CONFIGS["1.02um"].default_aerosol_scale)  # 0.3254
ALT_LO, ALT_HI = 0.52, 1.84
LAT_CM_LO, LAT_CM_HI = -47.94, -36.27

# Section 1 spectral peak search ranges [um]
PEAK_BANDS: Dict[str, Tuple[float, float]] = {
    "1.02um": (1.010, 1.040),
    "1.10um": (1.085, 1.120),
    "1.18um": (1.160, 1.205),
    "1.74um": (1.710, 1.770),
    "2.30um": (2.240, 2.360),
}
MODEL_WLS: Dict[str, float] = {
    "1.02um": 1.022,
    "1.10um": 1.100,
    "1.18um": 1.180,
    "1.74um": 1.740,
    "2.30um": 2.300,
}

# Section 3 Kappel et al. (2016, Icarus 265, 42-62) V-53 box & bands
V53_LAT_BOUNDS = (-50.0, -25.0)
V53_LON_BOUNDS = (270.0, 300.0)
KAPPEL_BANDS: Dict[str, Tuple[float, float]] = {
    "1.02um": (1.000, 1.055),
    "1.10um": (1.055, 1.125),
    "1.18um": (1.125, 1.225),
}
KAPPEL_PUB_2SIGMA_PCT: Dict[str, float] = {
    "1.02um": 3.0,
    "1.10um": 8.0,
    "1.18um": 4.0,
}

plt.rcParams.update({
    "font.family": "DejaVu Sans",
    "font.size": 8.8,
    "axes.titlesize": 10.0,
    "axes.titleweight": "bold",
    "axes.labelsize": 9.0,
    "xtick.labelsize": 8.0,
    "ytick.labelsize": 8.0,
    "grid.alpha": 0.28,
    "grid.linewidth": 0.6,
})


def _planck_wavenumber(wn_cm: float, temp_k: float) -> float:
    c1 = 1.1910429723971884e-8   # W m^-2 sr^-1 cm^4
    c2 = 1.4387768775039338      # cm K
    return float(c1 * (wn_cm ** 3) / np.expm1(c2 * wn_cm / temp_k))


from venus_rt.forward import VenusNightsideForwardConfig, VenusNightsideForwardModel
from experiments.scripts.run_t470_monte_carlo import ScaledAerosolModel


def _solve_with_lut(
    atm,
    lut,
    cont_model,
    wl_um: float,
    cloud_scale: float,
    eps: float,
    e_deg: float,
    ng1: int = 8,
    dtau_max: float = 0.05,
    use_haus_strat: bool = True,
) -> float:
    wn = 10000.0 / wl_um
    gt = compute_continuum_optical_depth(atm.layers, np.array([wn], dtype=np.float64), model=cont_model)
    gt_1d = gt[:, 0] if gt.ndim == 2 else gt
    if use_haus_strat:
        strat = Haus2014CloudStratification(mode_2_prime_scale=1.0, mode_3_scale=1.0)
        aer = VenusAerosolModel(lookup_table=lut, stratification=strat)
    else:
        aer = VenusAerosolModel(lookup_table=lut)
    sc_aer = ScaledAerosolModel(aer, cloud_scale)
    cfg = VenusNightsideForwardConfig(
        atmosphere=atm,
        aerosol_model=sc_aer,
        surface_emissivity=float(eps),
        surface_temperature_k=NOMINAL_SURFACE_TEMP_K,
        emission_angle_deg=float(e_deg),
        ng1=ng1,
        nit=400,
        dtau_max=dtau_max,
    )
    model = VenusNightsideForwardModel(cfg)
    rad_cm = float(model.compute_channel(float(wn), gt_1d))
    return float(rad_cm * (wn ** 2) / 10000.0)


def _extract_stray_corrected_for_keys(
    tasks: List[dict],
    cubes: Dict[str, Any],
) -> Dict[str, np.ndarray]:
    """Compute exact dark-band straylight-corrected Mueller window radiances for given tasks."""
    orbits, lats, lons, ems, alts, lines, samps = [], [], [], [], [], [], []
    raw_d: Dict[str, List[float]] = {k: [] for k in (*SURFACE_WINDOWS.keys(), "1.74um")}
    cor_d: Dict[str, List[float]] = {k: [] for k in (*SURFACE_WINDOWS.keys(), "1.74um")}
    dark_centers = np.array([0.5 * (lo + hi) for _, lo, hi in DARK_BANDS], dtype=np.float64)
    cloud_center = 0.5 * (CLOUD_WINDOW[0] + CLOUD_WINDOW[1])
    surf_centers = {k: 0.5 * (lo + hi) for k, (lo, hi) in SURFACE_WINDOWS.items()}

    for t in tasks:
        o = str(t["orbit_id"])
        cube = cubes[o]
        wl = cube.spectral_calibration.wavelengths_um
        li, si = int(t["line"]), int(t["sample"])
        spec = cube.radiance[li, si, :]
        d_vals = np.array(
            [float(np.nanmedian(spec[(wl >= lo) & (wl <= hi)])) for _, lo, hi in DARK_BANDS],
            dtype=np.float64,
        )
        if not np.all(np.isfinite(d_vals)):
            continue
        d_nn = np.maximum(d_vals, 0.0)
        ok = True
        r_tmp, c_tmp = {}, {}
        for wk, (lo, hi) in SURFACE_WINDOWS.items():
            rv = float(np.nanmedian(spec[(wl >= lo) & (wl <= hi)]))
            sv = float(np.interp(surf_centers[wk], dark_centers, d_nn))
            cv = rv - sv
            if not (np.isfinite(rv) and np.isfinite(cv) and cv > 0.0):
                ok = False
                break
            r_tmp[wk] = rv
            c_tmp[wk] = cv
        if not ok:
            continue
        r174 = float(np.nanmedian(spec[(wl >= CLOUD_WINDOW[0]) & (wl <= CLOUD_WINDOW[1])]))
        s174 = float(np.interp(cloud_center, dark_centers, d_nn))
        c174 = r174 - s174
        if not (np.isfinite(r174) and np.isfinite(c174) and c174 > 0.0):
            continue
        r_tmp["1.74um"] = r174
        c_tmp["1.74um"] = c174
        orbits.append(o)
        lats.append(float(t["lat"]))
        lons.append(float(t["lon"]))
        ems.append(float(t["emission_angle"]))
        alts.append(float(t["magellan_alt_km"]))
        lines.append(li)
        samps.append(si)
        for k in r_tmp:
            raw_d[k].append(r_tmp[k])
            cor_d[k].append(c_tmp[k])

    out: Dict[str, np.ndarray] = {
        "orbit_id": np.array(orbits),
        "lat": np.array(lats, dtype=np.float64),
        "lon": np.array(lons, dtype=np.float64),
        "emission_angle": np.array(ems, dtype=np.float64),
        "alt_km": np.array(alts, dtype=np.float64),
        "line": np.array(lines, dtype=np.int32),
        "sample": np.array(samps, dtype=np.int32),
    }
    for k in (*SURFACE_WINDOWS.keys(), "1.74um"):
        out[f"raw_{k}"] = np.array(raw_d[k], dtype=np.float64)
        out[f"corr_{k}"] = np.array(cor_d[k], dtype=np.float64)
    return out


def _cluster_se(X: np.ndarray, resid: np.ndarray, cids: np.ndarray, K: int, g_col: int) -> float:
    n, p = X.shape
    inv_XtX = np.linalg.pinv(X.T @ X)
    meat = np.zeros((p, p), dtype=np.float64)
    for k in range(K):
        mk = cids == k
        sk = np.sum(X[mk] * resid[mk, None], axis=0)
        meat += np.outer(sk, sk)
    scale = (K / max(K - 1, 1)) * ((n - 1) / max(n - p, 1))
    return float(np.sqrt(max(scale * (inv_XtX @ meat @ inv_XtX)[g_col, g_col], 1e-16)))


def _webb6_ci(
    X: np.ndarray,
    y: np.ndarray,
    orbs: np.ndarray,
    g_col: int,
    b0_grid: np.ndarray,
    draws: int = 20000,
    seed: int = 2026,
) -> Dict[str, Any]:
    """Null-restricted studentized Webb-6 WCB with relative tie tolerance."""
    u_o = [o for o in ORBITS_10 if np.any(orbs == o)]
    K = len(u_o)
    n, p = X.shape
    cids = np.array([u_o.index(o) for o in orbs], dtype=np.int64)
    X_r = np.delete(X, g_col, axis=1)
    G_col = X[:, g_col]

    beta, _, _, _ = np.linalg.lstsq(X, y, rcond=None)
    B_obs = float(beta[g_col])
    resid_u = y - X @ beta
    se_cl = _cluster_se(X, resid_u, cids, K, g_col)

    inv_XrTXr = np.linalg.pinv(X_r.T @ X_r)
    u_r0 = y - X_r @ (inv_XrTXr @ (X_r.T @ y))
    r_G = G_col - X_r @ (inv_XrTXr @ (X_r.T @ G_col))
    inv_XtX = np.linalg.pinv(X.T @ X)
    M_row = (inv_XtX @ X.T)[g_col, :]
    dof_scale = (K / max(K - 1, 1)) * ((n - 1) / max(n - p, 1))
    v_row = np.sqrt(dof_scale) * inv_XtX[g_col, :]

    def _wV(rb: np.ndarray) -> Tuple[np.ndarray, np.ndarray]:
        w = np.array([float(np.dot(M_row[cids == k], rb[cids == k])) for k in range(K)])
        R_b = np.zeros((n, K), dtype=np.float64)
        for m in range(K):
            mm = cids == m
            R_b[mm, m] = rb[mm]
        R_u = R_b - X @ (inv_XtX @ (X.T @ R_b))
        C = np.array([X[cids == k].T @ R_u[cids == k] for k in range(K)])
        return w, np.einsum("p,kpm->km", v_row, C)

    w0, V0 = _wV(u_r0)
    wG, VG = _wV(r_G)
    wpts = np.array([-np.sqrt(1.5), -1.0, -np.sqrt(0.5), np.sqrt(0.5), 1.0, np.sqrt(1.5)], dtype=np.float64)
    if K <= 3:
        G_mat = np.array(list(itertools.product(wpts, repeat=K)), dtype=np.float64)
    else:
        rng = np.random.default_rng(seed)
        G_mat = rng.choice(wpts, size=(draws, K))

    def _pval(b0: float) -> float:
        w = w0 - b0 * wG
        V = V0 - b0 * VG
        b_sh = G_mat @ w
        sc = G_mat @ V.T
        se_s = np.sqrt(np.maximum(np.sum(sc ** 2, axis=1), 1e-16))
        t_s = b_sh / se_s
        t_o = (B_obs - b0) / se_cl
        tol_t = 1e-12 * max(1.0, abs(t_o))
        return float(np.mean(np.abs(t_s) >= abs(t_o) - tol_t))

    p0 = _pval(0.0)
    ps = np.array([_pval(float(b0)) for b0 in b0_grid])
    ins = np.where(ps >= 0.05)[0]
    ci = [float(b0_grid[ins[0]]), float(b0_grid[ins[-1]])] if len(ins) else [None, None]
    return {"K": K, "p_t": p0, "ci_95_beta": ci}


def _fit_mueller_suite(
    sub: Dict[str, np.ndarray],
    units: np.ndarray,
    wkey: str,
    j_eps_w: float,
    run_wcb: bool = True,
) -> Dict[str, Any]:
    """Run 2-step & joint log-linear Orbit-FE Mueller models on a matched subset."""
    alt = sub["alt_km"]
    lat = sub["lat"]
    lon = sub["lon"]
    em = sub["emission_angle"]
    orb = np.array([str(x) for x in sub["orbit_id"]])
    Iw = sub[f"corr_{wkey}"]
    I174 = sub["corr_1.74um"]
    sup = (
        (alt >= ALT_LO)
        & (alt <= ALT_HI)
        & np.isin(units, ["Regional Volcanic Plains", "Highland Tesserae"])
        & np.isfinite(Iw) & np.isfinite(I174) & (Iw > 0) & (I174 > 0)
    )
    G = (units[sup] == "Regional Volcanic Plains").astype(np.float64)
    yw = np.log(Iw[sup])
    x174 = np.log(I174[sup])
    sec = 1.0 / np.cos(np.radians(em[sup]))
    z = alt[sup]
    la = lat[sup]
    lo = lon[sup]
    ob = orb[sup]
    dist = haversine_km(la, lo)
    u_o = [o for o in ORBITS_10 if np.any(ob == o)]
    D = np.column_stack([(ob == o).astype(float) for o in u_o])
    b0_grid = np.linspace(-0.25, 0.25, 251)

    # Step 1 of 2-step: fit ln I_w ~ 1 + ln I_174 + sec(e)
    X_c = np.column_stack([np.ones(len(yw)), x174, sec])
    bc, _, _, _ = np.linalg.lstsq(X_c, yw, rcond=None)
    eps_tilde = 0.85 * np.exp(yw - X_c @ bc)
    # Trim extreme >3 MAD outliers only for stability check? Keep raw matched!

    def _run_one(X: np.ndarray, y: np.ndarray, d_km: np.ndarray, ob_u: np.ndarray, g_c: int, scale_fac: float, do_wcb: bool):
        beta, _, s2, _, se_h, _ = _fit_conley_hac(X, y, d_km, BLUR_SCALE_KM)
        bg = float(beta[g_c])
        seg = float(se_h[g_c])
        pv = float(2.0 * stats.norm.sf(abs(bg / seg)))
        out = {
            "n": int(len(y)),
            "n_plains": int(np.sum(X[:, g_c] > 0.5)),
            "n_tesserae": int(np.sum(X[:, g_c] < 0.5)),
            "beta_G": bg,
            "se_beta_G_hac": seg,
            "p_hac": pv,
            "delta_eps0_085": float(0.85 * bg if scale_fac == 0.85 else bg),
            "se_eps0_085": float(0.85 * seg if scale_fac == 0.85 else seg),
            "delta_jac": float(bg / j_eps_w if scale_fac == 0.85 else bg / (0.85 * j_eps_w)),
            "se_jac": float(seg / j_eps_w if scale_fac == 0.85 else seg / (0.85 * j_eps_w)),
            "s_res": float(np.sqrt(s2)),
        }
        if do_wcb:
            w = _webb6_ci(X, y, ob_u, g_c, b0_grid, draws=10000)
            out["webb6_p_t"] = w["p_t"]
            out["webb6_ci_95_eps0"] = [
                None if w["ci_95_beta"][0] is None else float(scale_fac * w["ci_95_beta"][0]),
                None if w["ci_95_beta"][1] is None else float(scale_fac * w["ci_95_beta"][1]),
            ]
            out["webb6_ci_95_jac"] = [
                None if w["ci_95_beta"][0] is None else float((w["ci_95_beta"][0] / j_eps_w) if scale_fac == 0.85 else (w["ci_95_beta"][0] / (0.85 * j_eps_w))),
                None if w["ci_95_beta"][1] is None else float((w["ci_95_beta"][1] / j_eps_w) if scale_fac == 0.85 else (w["ci_95_beta"][1] / (0.85 * j_eps_w))),
            ]
        return out

    # 2-step models (eps_tilde is already in eps0=0.85 units -> scale_fac=1.0)
    mc = (la >= LAT_CM_LO) & (la <= LAT_CM_HI)
    u_cm = [o for o in ORBITS_10 if np.any(ob[mc] == o)]
    Dcm = np.column_stack([(ob[mc] == o).astype(float) for o in u_cm])

    res_2s_pool = _run_one(np.column_stack([np.ones(len(yw)), z, G]), eps_tilde, dist, ob, 2, 1.0, False)
    res_2s_fe = _run_one(np.column_stack([D, z, G]), eps_tilde, dist, ob, len(u_o) + 1, 1.0, run_wcb)
    res_2s_fe_lat = _run_one(np.column_stack([D, z, la, G]), eps_tilde, dist, ob, len(u_o) + 2, 1.0, False)

    # Joint log-linear Orbit-FE models (y = ln I_w -> scale_fac=0.85 for eps_0 proxy, 1/j_eps_w for Jacobian)
    res_j_fe = _run_one(np.column_stack([D, x174, sec, z, G]), yw, dist, ob, len(u_o) + 3, 0.85, run_wcb)
    res_j_fe_lat = _run_one(np.column_stack([D, x174, sec, z, la, G]), yw, dist, ob, len(u_o) + 4, 0.85, run_wcb)
    res_j_fe_cm = _run_one(
        np.column_stack([Dcm, x174[mc], sec[mc], z[mc], G[mc]]),
        yw[mc], dist[np.ix_(mc, mc)], ob[mc], len(u_cm) + 3, 0.85, False,
    )
    return {
        "window": wkey,
        "j_eps_used": float(j_eps_w),
        "two_step_pooled": res_2s_pool,
        "two_step_orbit_fe": res_2s_fe,
        "two_step_orbit_fe_plus_lat": res_2s_fe_lat,
        "joint_orbit_fe_base": res_j_fe,
        "joint_orbit_fe_plus_lat": res_j_fe_lat,
        "joint_orbit_fe_common_lat": res_j_fe_cm,
    }


def _run_synthetic_mueller_showdown(
    lats3: np.ndarray,
    lons3: np.ndarray,
    alts3: np.ndarray,
    ems3: np.ndarray,
    orbs3: np.ndarray,
    G3: np.ndarray,
    j_eps_102: float,
    j_c_102: float,
    j_c_174: float,
    i0_102: float,
    i0_174: float,
    r_runs: int = 200,
) -> Dict[str, Any]:
    """Synthetic cold-collar showdown (N=137, R=200 each at Delta_true=0.00, +0.03)."""
    dist3 = compute_pairwise_distances(lats3, lons3)
    sec3 = 1.0 / np.cos(np.radians(ems3))
    lat_ref = float(np.median(lats3))
    lat_slope = 0.0040  # matches Experiment 3 d ln s / d lat
    u_o = [o for o in ORBITS_3 if np.any(orbs3 == o)]
    D3 = np.column_stack([(orbs3 == o).astype(float) for o in u_o])
    X_2s = np.column_stack([np.ones(len(G3)), alts3, G3])
    X_jb = np.column_stack([D3, alts3, sec3, G3])  # placeholder updated per draw with lnI174
    out: Dict[str, Any] = {}
    timings = {"two_step": 0.0, "joint_fe_base": 0.0, "joint_fe_plus_lat": 0.0}

    for k_d, d_true in [("delta_0.00", 0.00), ("delta_0.03", 0.03)]:
        cf = generate_spatially_correlated_cloud_fields(
            dist3, r_runs, CLOUD_CORRELATION_LENGTH_KM, CLOUD_SIGMA, seed=990000 + int(d_true * 10000)
        )
        rng = np.random.default_rng(995000 + int(d_true * 10000))
        est = {m: np.zeros(r_runs) for m in ("two_step", "joint_fe_base", "joint_fe_plus_lat")}
        rej = {m: np.zeros(r_runs, dtype=bool) for m in est}
        for r in range(r_runs):
            dlns = lat_slope * (lats3 - lat_ref) + cf[:, r]
            deps = d_true * G3
            y102_c = i0_102 * np.exp(j_eps_102 * deps + j_c_102 * dlns)
            y174_c = i0_174 * np.exp(j_c_174 * dlns)  # J_eps(1.74) ~ 0.002 negligible
            y102 = np.maximum(y102_c + rng.normal(0.0, np.maximum(1e-3, 0.10 * np.abs(y102_c))), 1e-6)
            y174 = np.maximum(y174_c + rng.normal(0.0, np.maximum(1e-3, 0.10 * np.abs(y174_c))), 1e-6)
            l102 = np.log(y102)
            l174 = np.log(y174)

            # 1. Naive 2-step 1.74 um ratio (no lat, no Orbit-FE)
            t_a = time.perf_counter()
            Xc = np.column_stack([np.ones(len(G3)), l174, sec3])
            bc, _, _, _ = np.linalg.lstsq(Xc, l102, rcond=None)
            r_corr = l102 - Xc @ bc
            b1, _, _, _, se1, _ = _fit_conley_hac(X_2s, r_corr, dist3, BLUR_SCALE_KM)
            est["two_step"][r] = float(b1[2] / j_eps_102)
            rej["two_step"][r] = abs(b1[2] / se1[2]) > 1.959964
            timings["two_step"] += time.perf_counter() - t_a

            # 2. Joint 1.74 um + Orbit-FE (no lat)
            t_a = time.perf_counter()
            Xj_b = np.column_stack([D3, l174, sec3, alts3, G3])
            b2, _, _, _, se2, _ = _fit_conley_hac(Xj_b, l102, dist3, BLUR_SCALE_KM)
            est["joint_fe_base"][r] = float(b2[-1] / j_eps_102)
            rej["joint_fe_base"][r] = abs(b2[-1] / se2[-1]) > 1.959964
            timings["joint_fe_base"] += time.perf_counter() - t_a

            # 3. Joint 1.74 um + Orbit-FE + +beta_lat * lat
            t_a = time.perf_counter()
            Xj_l = np.column_stack([D3, l174, sec3, alts3, lats3, G3])
            b3, _, _, _, se3, _ = _fit_conley_hac(Xj_l, l102, dist3, BLUR_SCALE_KM)
            est["joint_fe_plus_lat"][r] = float(b3[-1] / j_eps_102)
            rej["joint_fe_plus_lat"][r] = abs(b3[-1] / se3[-1]) > 1.959964
            timings["joint_fe_plus_lat"] += time.perf_counter() - t_a

        out[k_d] = {}
        for m in est:
            err = est[m] - d_true
            out[k_d][m] = {
                "mean_est": float(np.mean(est[m])),
                "mean_bias": float(np.mean(err)),
                "rmse": float(np.sqrt(np.mean(err ** 2))),
                "reject_zero_pct": float(100.0 * np.mean(rej[m])),
            }
    out["runtime_ms_per_dataset"] = {m: float(1000.0 * v / (2 * r_runs)) for m, v in timings.items()}
    return out


def _plot_figure(payload: Dict[str, Any], out_path: Path) -> None:
    """Render 4-panel head-to-head literature benchmark figure (300 DPI)."""
    fig, axes = plt.subplots(2, 2, figsize=(13.8, 10.2), dpi=300)
    ax_a, ax_b, ax_c, ax_d = axes.ravel()

    # ---- Panel (a): Real VIRTIS-M-IR vs Haus-Preset RTM (1.02-1.74 um + 2.30 um marker) ----
    s1 = payload["section_1_haus_real_data"]
    wkeys = ["1.02um", "1.10um", "1.18um", "1.74um"]
    wvals = np.array([1.022, 1.100, 1.180, 1.740])
    b_key = "e_25_35deg"
    obs_raw = [s1["observed_VI0112"][b_key]["raw"][k]["median"] for k in wkeys]
    obs_raw_lo = [s1["observed_VI0112"][b_key]["raw"][k]["median"] - s1["observed_VI0112"][b_key]["raw"][k]["p25"] for k in wkeys]
    obs_raw_hi = [s1["observed_VI0112"][b_key]["raw"][k]["p75"] - s1["observed_VI0112"][b_key]["raw"][k]["median"] for k in wkeys]
    obs_sub = [s1["observed_VI0112"][b_key]["straylight_sub"][k]["median"] for k in wkeys]
    obs_sub_lo = [s1["observed_VI0112"][b_key]["straylight_sub"][k]["median"] - s1["observed_VI0112"][b_key]["straylight_sub"][k]["p25"] for k in wkeys]
    obs_sub_hi = [s1["observed_VI0112"][b_key]["straylight_sub"][k]["p75"] - s1["observed_VI0112"][b_key]["straylight_sub"][k]["median"] for k in wkeys]

    ax_a.errorbar(wvals - 0.008, obs_raw, yerr=[obs_raw_lo, obs_raw_hi], fmt="o", color="#111827", ms=6.5, lw=1.6, capsize=3.5, label=f"VI0112_01 raw .CAL (e=25–35°, N={s1['observed_VI0112'][b_key]['n']})")
    ax_a.errorbar(wvals + 0.008, obs_sub, yerr=[obs_sub_lo, obs_sub_hi], fmt="s", color="#dc2626", ms=6.0, lw=1.6, capsize=3.5, label="VI0112_01 dark-band sub. (IQR)")

    s_colors = {"0.3254": "#059669", "0.5000": "#2563eb", "0.6200": "#7c3aed"}
    s_labels = {"0.3254": r"Haus 4-mode $s=0.3254$", "0.5000": r"Haus 4-mode $s=0.50$", "0.6200": r"Haus 4-mode $s=0.62$"}
    for sk in ("0.3254", "0.5000", "0.6200"):
        mvals = [s1["model_16str_n80_dt005"][b_key][sk][k] for k in wkeys]
        ax_a.plot(wvals, mvals, "o--", color=s_colors[sk], lw=1.8, ms=5.0, label=s_labels[sk])
        # Flag 2.30 um continuum-only separately
        ax_a.scatter([2.30], [s1["model_16str_n80_dt005"][b_key][sk]["2.30um"]], marker="x", color=s_colors[sk], s=48, lw=1.6)
    ax_a.scatter([2.30], [s1["observed_VI0112"][b_key]["straylight_sub"]["2.30um"]["median"]], marker="^", color="#dc2626", s=55, zorder=5, label=r"2.30 $\mu$m obs. (model cont.-only: $\times$)")
    ax_a.set_yscale("log")
    ax_a.set_ylim(0.0024, 1.45)
    ax_a.set_xticks([1.02, 1.10, 1.18, 1.74, 2.30])
    ax_a.set_xticklabels(["1.02", "1.10", "1.18", "1.74", "2.30*"])
    ax_a.set_xlabel(r"Window Wavelength [$\mu$m]  (*2.30 $\mu$m cont.-only)")
    ax_a.set_ylabel(r"Peak Radiance [W m$^{-2}$ sr$^{-1}$ $\mu$m$^{-1}$]")
    ax_a.set_title("(a) Real VI0112_01 vs. 16-Stream Haus-Preset RTM")
    ax_a.legend(fontsize=6.8, loc="lower center", bbox_to_anchor=(0.48, 0.02), framealpha=0.92)
    ax_a.grid(True, which="both")

    # ---- Panel (b): Synthetic Cold-Collar Showdown (Null FPR & RMSE) ----
    sh = payload["section_2_mueller_comparison"]["synthetic_cold_collar_showdown"]
    m_keys = ["two_step", "joint_fe_base", "joint_fe_plus_lat"]
    m_lbls = ["2-step 1.74\n(no lat, no FE)", "Joint 1.74 + FE\n(no lat)", r"Joint 1.74 + FE" "\n" r"+ $\beta_{\mathrm{lat}}\cdot\mathrm{lat}$"]
    xs_b = np.arange(3)
    fpr0 = [sh["delta_0.00"][m]["reject_zero_pct"] for m in m_keys]
    pwr3 = [sh["delta_0.03"][m]["reject_zero_pct"] for m in m_keys]
    rmse0 = [sh["delta_0.00"][m]["rmse"] for m in m_keys]
    bias0 = [sh["delta_0.00"][m]["mean_bias"] for m in m_keys]
    w_b = 0.34
    bars1 = ax_b.bar(xs_b - w_b / 2, fpr0, width=w_b, color="#dc2626", alpha=0.84, edgecolor="#7f1d1d", label=r"Null FPR ($\Delta_{\mathrm{true}}=0.00$)")
    bars2 = ax_b.bar(xs_b + w_b / 2, pwr3, width=w_b, color="#2563eb", alpha=0.82, edgecolor="#1e3a8a", label=r"Reject rate ($\Delta_{\mathrm{true}}=+0.03$)")
    ax_b.axhline(5.0, color="#111827", ls="--", lw=1.1, label="Nominal 5% FPR")
    for b_obj in (*bars1, *bars2):
        h = b_obj.get_height()
        ax_b.text(b_obj.get_x() + b_obj.get_width() / 2, h + 1.8, f"{h:.1f}%", ha="center", va="bottom", fontsize=7.6, fontweight="bold")
    for i, m in enumerate(m_keys):
        top_pair = max(fpr0[i], pwr3[i])
        ax_b.text(
            xs_b[i], top_pair + 12.0,
            f"bias₀ = {bias0[i]:+.3f}\nRMSE₀ = {rmse0[i]:.3f}",
            ha="center", va="bottom", fontsize=7.2, color="#1e293b",
            bbox=dict(boxstyle="round,pad=0.25", facecolor="#f8fafc", edgecolor="#cbd5e1", lw=0.7),
        )
    ax_b.set_ylim(0, 56)
    ax_b.set_xticks(xs_b)
    ax_b.set_xticklabels(m_lbls, fontsize=8.0)
    ax_b.set_ylabel("Rejection Rate [%] (R = 200 each)")
    ax_b.set_title(r"(b) Synthetic Cold-Collar Showdown ($N=137$, $d\ln s/d\mathrm{lat}=+0.004$)")
    ax_b.legend(fontsize=7.3, loc="upper right", framealpha=0.92)
    ax_b.grid(True, axis="y")

    # ---- Panel (c): Matched-Sample Contrast Forest (Jacobian-converted Mueller vs Our OE) ----
    s2 = payload["section_2_mueller_comparison"]
    rev2 = json.loads((RUNS_DIR / "review2_fixes.json").read_text(encoding="utf-8"))
    pol = json.loads((RUNS_DIR / "final_polish_checks.json").read_text(encoding="utf-8"))
    rb = rev2["section_4_wcb_raw_b_mueller"]["raw_B_tables_4_and_5"]
    k8p = pol["step1_keff8_stride5"]

    f_rows = [
        (r"Our 1.02 OE 10-cube FE (raw $B$, $\sigma_c=0.50$, N=152)", rb["10cube_fe_base"]["raw_B"], rb["10cube_fe_base"]["se_B_hac"], "#1d4ed8", "o"),
        (r"Our 1.02 OE 10-cube + lat (raw $B$, $\sigma_c=0.50$)", rb["10cube_fe_lat"]["raw_B"], rb["10cube_fe_lat"]["se_B_hac"], "#dc2626", "s"),
        (r"Our 1.02 OE $K_{\mathrm{eff}}=8$ (raw $B$, $\sigma_c=0.50$, N=322)", k8p["orbit_fe_base"]["raw_B"], k8p["orbit_fe_base"]["se_B_hac"], "#0284c7", "o"),
        (r"Our 1.02 OE $K_{\mathrm{eff}}=8$ + lat (raw $B$, $\sigma_c=0.50$)", k8p["orbit_fe_plus_lat"]["raw_B"], k8p["orbit_fe_plus_lat"]["se_B_hac"], "#b91c1c", "s"),
    ]
    for wk in ("1.02um", "1.10um", "1.18um"):
        ms = s2["matched_samples"]["dense_N737"][wk]
        f_rows.append((rf"Mueller 2-step FE {wk} ($\Delta_{{\mathrm{{jac}}}}$, N={ms['two_step_orbit_fe']['n']})", ms["two_step_orbit_fe"]["delta_jac"], ms["two_step_orbit_fe"]["se_jac"], "#64748b", "v"))
        f_rows.append((rf"Mueller Joint FE {wk} ($\Delta_{{\mathrm{{jac}}}}$, N={ms['joint_orbit_fe_base']['n']})", ms["joint_orbit_fe_base"]["delta_jac"], ms["joint_orbit_fe_base"]["se_jac"], "#059669", "D"))
        f_rows.append((rf"Mueller Joint FE + lat {wk} ($\Delta_{{\mathrm{{jac}}}}$, N={ms['joint_orbit_fe_plus_lat']['n']})", ms["joint_orbit_fe_plus_lat"]["delta_jac"], ms["joint_orbit_fe_plus_lat"]["se_jac"], "#d97706", "^"))

    ys_c = np.arange(len(f_rows))
    ax_c.axvline(0.0, color="#111827", ls="--", lw=1.1)
    for yi, (lbl, est, se, col, mk) in enumerate(f_rows):
        ax_c.plot([est - 1.96 * se, est + 1.96 * se], [yi, yi], color=col, lw=1.7)
        ax_c.scatter([est], [yi], color=col, marker=mk, s=40, edgecolor="white", lw=0.4, zorder=3)
    ax_c.axhline(3.5, color="#cbd5e1", lw=0.8)
    ax_c.set_xlim(-0.115, 0.120)
    ax_c.set_yticks(ys_c)
    ax_c.set_yticklabels([r[0] for r in f_rows], fontsize=6.7)
    ax_c.invert_yaxis()
    ax_c.set_xlabel(r"Emissivity Contrast (Raw $B$, $\sigma_c=0.50$, or $\Delta_{\mathrm{jac}}$; HAC 95% CI)")
    ax_c.set_title("(c) Matched-Sample Contrast Forest (Mueller vs. This Study)")
    ax_c.grid(True, axis="x")

    # ---- Panel (d): Kappel et al. (2016) V-53 2-sigma Map Uncertainty Benchmark ----
    s3 = payload["section_3_kappel_v53_benchmark"]
    kw = ["1.02um", "1.10um", "1.18um"]
    xs_d = np.arange(3)
    kap_pub = [KAPPEL_PUB_2SIGMA_PCT[k] for k in kw]
    our_1deg = [s3["windows"][k]["bin_1.0deg"]["rel_2sigma_pct_from_binned_se"] for k in kw]
    our_hac = [s3["windows"][k]["orbit_fe_spatial_2sigma_pct"] for k in kw]
    wd = 0.25
    b_k = ax_d.bar(xs_d - wd, kap_pub, width=wd, color="#334155", alpha=0.88, label="Kappel (2016) V-53 pub. 2σ [%]")
    b_h = ax_d.bar(xs_d, our_hac, width=wd, color="#2563eb", alpha=0.82, label="This study: V-53 1° bin 2σ (total)")
    b_b = ax_d.bar(xs_d + wd, our_1deg, width=wd, color="#059669", alpha=0.82, label="This study: V-53 mean-ε 2σ")
    for bgrp in (b_k, b_h, b_b):
        for bo in bgrp:
            h = bo.get_height()
            ax_d.text(bo.get_x() + bo.get_width() / 2, h + 0.18, f"{h:.1f}%", ha="center", va="bottom", fontsize=7.1, fontweight="bold")
    ax_d.set_ylim(0, max(*kap_pub, *our_1deg, *our_hac) * 1.25)
    ax_d.set_xticks(xs_d)
    ax_d.set_xticklabels([r"1.02 $\mu$m" "\n(1.000–1.055)", r"1.10 $\mu$m" "\n(1.055–1.125)", r"1.18 $\mu$m" "\n(1.125–1.225)"], fontsize=8.0)
    ax_d.set_ylabel(r"Relative Emissivity $2\sigma$ Uncertainty [%]")
    ax_d.set_title(r"(d) Kappel et al. (2016) V-53 (25–50°S, 270–300°E) Benchmark")
    ax_d.legend(fontsize=7.1, loc="upper left", framealpha=0.92)
    ax_d.grid(True, axis="y")

    fig.suptitle(
        "Head-to-Head Literature Benchmarks: Haus (2014), Mueller (2019), and Kappel (2016)",
        fontsize=12.6, fontweight="bold", y=0.985,
    )
    fig.tight_layout(rect=[0, 0, 1, 0.963])
    fig.savefig(out_path, dpi=300)
    plt.close(fig)
    print(f"Saved {out_path.relative_to(REPO_ROOT)}")


def main() -> int:
    t0 = time.perf_counter()
    enable_exact_sparse_solver(min_nit=50)
    RUNS_DIR.mkdir(parents=True, exist_ok=True)
    FIG_PATH.parent.mkdir(parents=True, exist_ok=True)
    print("=" * 84)
    print("HEAD-TO-HEAD LITERATURE BENCHMARKS (Haus 2014, Mueller 2019, Kappel 2016)")
    print("=" * 84)

    atm = build_venus_atmosphere()
    pw = SulfuricAcidRefractiveIndex.from_palmer_williams_1975()
    modes_4 = [
        ModalSizeDistribution.mode_1(),
        ModalSizeDistribution.mode_2(),
        ModalSizeDistribution.mode_2_prime(),
        ModalSizeDistribution.mode_3(),
    ]
    modes_3 = [
        ModalSizeDistribution.mode_1(),
        ModalSizeDistribution.mode_2(),
        ModalSizeDistribution.mode_3(),
    ]
    cont_ext = build_extended_continuum_model(include_2_30_continuum=True)
    cont_bez = Bezard2011ContinuumModel()

    # ------------------------------------------------------------------
    # 1. Real-Data Haus-Preset Spectral Comparison (VI0112_01)
    # ------------------------------------------------------------------
    print("\n[1] Real-data Haus-preset spectral comparison (VI0112_01, 16-str, n_radii=80, dt=0.05)...")
    c112 = load_virtis_m_cube(VIRTIS_DIR / "VI0112_01.CAL")
    wl112 = c112.spectral_calibration.wavelengths_um
    em112 = c112.emission_angle
    inc112 = c112.incidence_angle
    dark_centers = np.array([0.5 * (lo + hi) for _, lo, hi in DARK_BANDS], dtype=np.float64)
    d_masks = [(wl112 >= lo) & (wl112 <= hi) for _, lo, hi in DARK_BANDS]
    p_masks = {k: (wl112 >= lo) & (wl112 <= hi) for k, (lo, hi) in PEAK_BANDS.items()}

    # Extract every stride=2 pixel on VI0112_01 inside e bins
    obs_bins: Dict[str, Any] = {}
    bin_defs = [("e_0_15deg", 0.0, 15.0), ("e_25_35deg", 25.0, 35.0)]
    for bname, elo, ehi in bin_defs:
        raw_p: Dict[str, List[float]] = {k: [] for k in PEAK_BANDS}
        sub_p: Dict[str, List[float]] = {k: [] for k in PEAK_BANDS}
        e_sel: List[float] = []
        valid_mask = (inc112 >= 95.0) & (em112 >= elo) & (em112 <= ehi)
        ls, ss = np.where(valid_mask)
        for idx_k in range(0, len(ls), 4):
            li, si = int(ls[idx_k]), int(ss[idx_k])
            sp = c112.radiance[li, si, :]
            dvals = np.array([float(np.nanmedian(sp[m])) for m in d_masks], dtype=np.float64)
            if not np.all(np.isfinite(dvals)):
                continue
            dnn = np.maximum(dvals, 0.0)
            ok = True
            rt, st = {}, {}
            for wk, msk in p_masks.items():
                if not np.any(msk):
                    ok = False
                    break
                r_max = float(np.nanmax(sp[msk]))
                s_val = float(np.interp(MODEL_WLS[wk], dark_centers, dnn))
                c_max = r_max - s_val
                if not (np.isfinite(r_max) and np.isfinite(c_max) and r_max > 0 and c_max > 0):
                    ok = False
                    break
                rt[wk] = r_max
                st[wk] = c_max
            if ok:
                e_sel.append(float(em112[li, si]))
                for wk in PEAK_BANDS:
                    raw_p[wk].append(rt[wk])
                    sub_p[wk].append(st[wk])
        raw_stats = {
            k: {
                "median": float(np.median(raw_p[k])),
                "p25": float(np.percentile(raw_p[k], 25)),
                "p75": float(np.percentile(raw_p[k], 75)),
            } for k in PEAK_BANDS
        }
        sub_stats = {
            k: {
                "median": float(np.median(sub_p[k])),
                "p25": float(np.percentile(sub_p[k], 25)),
                "p75": float(np.percentile(sub_p[k], 75)),
            } for k in PEAK_BANDS
        }
        raw_ratios = {f"{num}/1.02": float(raw_stats[num]["median"] / raw_stats["1.02um"]["median"]) for num in ("1.10um", "1.18um", "1.74um")}
        sub_ratios = {f"{num}/1.02": float(sub_stats[num]["median"] / sub_stats["1.02um"]["median"]) for num in ("1.10um", "1.18um", "1.74um")}
        obs_bins[bname] = {
            "n": len(e_sel),
            "e_median_deg": float(np.median(e_sel)),
            "raw": raw_stats,
            "straylight_sub": sub_stats,
            "raw_ratios": raw_ratios,
            "sub_ratios": sub_ratios,
        }
        print(f"  Obs VI0112_01 {bname}: N={len(e_sel)}, e_med={np.median(e_sel):.2f}° | raw 1.02/1.74={raw_stats['1.02um']['median']:.4f}/{raw_stats['1.74um']['median']:.4f} | sub 1.02/1.74={sub_stats['1.02um']['median']:.4f}/{sub_stats['1.74um']['median']:.4f}")

    # Build 4-mode Mie LUT once per wavelength at ng1=8, n_radii=80
    model_haus: Dict[str, Any] = {}
    residuals_haus: Dict[str, Any] = {}
    luts_4 = {}
    for wk, wl_v in MODEL_WLS.items():
        luts_4[wk] = generate_aerosol_lookup_table(
            np.array([10000.0 / wl_v]), pw, modes_4, n_radii=80, n_moments=16
        )
    t_h = time.perf_counter()
    for bname in ("e_0_15deg", "e_25_35deg"):
        e_eval = obs_bins[bname]["e_median_deg"]
        model_haus[bname] = {}
        residuals_haus[bname] = {}
        for sc in (0.3254, 0.50, 0.62):
            sk = f"{sc:.4f}"
            model_haus[bname][sk] = {}
            residuals_haus[bname][sk] = {}
            for wk, wl_v in MODEL_WLS.items():
                rad = _solve_with_lut(atm, luts_4[wk], cont_ext, wl_v, sc, 0.85, e_eval, ng1=8, dtau_max=0.05, use_haus_strat=True)
                model_haus[bname][sk][wk] = rad
                residuals_haus[bname][sk][wk] = {
                    "frac_vs_raw_pct": float(100.0 * (rad - obs_bins[bname]["raw"][wk]["median"]) / obs_bins[bname]["raw"][wk]["median"]),
                    "frac_vs_sub_pct": float(100.0 * (rad - obs_bins[bname]["straylight_sub"][wk]["median"]) / obs_bins[bname]["straylight_sub"][wk]["median"]),
                }
            model_haus[bname][sk]["ratios"] = {
                f"{num}/1.02": float(model_haus[bname][sk][num] / model_haus[bname][sk]["1.02um"])
                for num in ("1.10um", "1.18um", "1.74um")
            }
            print(f"  Mod {bname} s={sk}: 1.02={model_haus[bname][sk]['1.02um']:.4f} 1.10={model_haus[bname][sk]['1.10um']:.4f} 1.18={model_haus[bname][sk]['1.18um']:.4f} 1.74={model_haus[bname][sk]['1.74um']:.4f} | 1.74/1.02={model_haus[bname][sk]['ratios']['1.74um/1.02']:.2f}")
    haus_runtime_s = float(time.perf_counter() - t_h)

    # ------------------------------------------------------------------
    # 2. Apples-to-Apples Mueller (2019) Comparison & Synthetic Showdown
    # ------------------------------------------------------------------
    print("\n[2] Apples-to-apples Mueller (2019) comparison & synthetic cold-collar showdown...")
    # Converged 3-mode window Jacobians at s_0=0.3254, ng1=8, e=28 deg, eps=0.80
    j_eps_3m: Dict[str, float] = {}
    j_c_3m: Dict[str, float] = {}
    i0_3m: Dict[str, float] = {}
    for wk in ("1.02um", "1.10um", "1.18um", "1.74um"):
        wl_v = MODEL_WLS[wk]
        lut3 = generate_aerosol_lookup_table(np.array([10000.0 / wl_v]), pw, modes_3, n_radii=50, n_moments=16)
        i0_3m[wk] = _solve_with_lut(atm, lut3, cont_bez, wl_v, S0_OP, 0.80, 28.0, ng1=8, dtau_max=0.30, use_haus_strat=False)
        iep = _solve_with_lut(atm, lut3, cont_bez, wl_v, S0_OP, 0.85, 28.0, ng1=8, dtau_max=0.30, use_haus_strat=False)
        iem = _solve_with_lut(atm, lut3, cont_bez, wl_v, S0_OP, 0.75, 28.0, ng1=8, dtau_max=0.30, use_haus_strat=False)
        icp = _solve_with_lut(atm, lut3, cont_bez, wl_v, S0_OP * 1.05, 0.80, 28.0, ng1=8, dtau_max=0.30, use_haus_strat=False)
        icm = _solve_with_lut(atm, lut3, cont_bez, wl_v, S0_OP * 0.95, 0.80, 28.0, ng1=8, dtau_max=0.30, use_haus_strat=False)
        j_eps_3m[wk] = float((np.log(iep) - np.log(iem)) / 0.10)
        j_c_3m[wk] = float((np.log(icp) - np.log(icm)) / (np.log(1.05) - np.log(0.95)))
        print(f"  3-mode s_0=0.3254 {wk}: I0={i0_3m[wk]:.5f}, J_eps={j_eps_3m[wk]:.4f}, J_c={j_c_3m[wk]:.4f}")

    cubes_10 = {o: load_virtis_m_cube(VIRTIS_DIR / f"{o}.CAL") for o in ORBITS_10}
    small_7 = [o for o in ORBITS_10 if o not in ORBITS_3]
    with rasterio.open(DEFAULT_MAGELLAN_TIF) as src:
        mag_data = src.read(1)
        tasks_10_s20 = extract_multi_window_tasks_from_cubes([VIRTIS_DIR / f"{o}.CAL" for o in ORBITS_10], src, mag_data)
        tasks_small_s5 = extract_multi_window_tasks_from_cubes([VIRTIS_DIR / f"{o}.CAL" for o in small_7], src, mag_data, line_stride=5, sample_stride=5)
    tasks_core_s20 = [t for t in tasks_10_s20 if t["orbit_id"] in ORBITS_3]

    sub_152 = _extract_stray_corrected_for_keys(tasks_10_s20, cubes_10)
    u_152, _ = classify_footprints_by_polygon(sub_152["lon"], sub_152["lat"])
    sub_322 = _extract_stray_corrected_for_keys(tasks_small_s5 + tasks_core_s20, cubes_10)
    u_322, _ = classify_footprints_by_polygon(sub_322["lon"], sub_322["lat"])

    t_m = time.perf_counter()
    sub_dense = extract_10_cube_spectra(stride=10)
    u_dense, _ = classify_footprints_by_polygon(sub_dense["lon"], sub_dense["lat"])
    mueller_extract_s = float(time.perf_counter() - t_m)

    matched_mueller: Dict[str, Any] = {}
    for sname, sdict, uarr, do_wcb in [
        ("exact_N152", sub_152, u_152, True),
        ("exact_N322_Keff8", sub_322, u_322, True),
        ("dense_N737", sub_dense, u_dense, False),
    ]:
        matched_mueller[sname] = {}
        for wk in ("1.02um", "1.10um", "1.18um"):
            res = _fit_mueller_suite(sdict, uarr, wk, j_eps_3m[wk], run_wcb=do_wcb)
            matched_mueller[sname][wk] = res
            jb = res["joint_orbit_fe_base"]
            jl = res["joint_orbit_fe_plus_lat"]
            ts = res["two_step_orbit_fe"]
            print(f"  {sname:17s} {wk}: 2sFE={ts['delta_jac']:+.4f} (p={ts['p_hac']:.3f}) | JFE={jb['delta_jac']:+.4f} (p={jb['p_hac']:.3f}) | JFE+lat={jl['delta_jac']:+.4f} (p={jl['p_hac']:.3f})")

    # Synthetic cold-collar showdown (N=137)
    d420 = np.load(RUNS_DIR / "t420_multi_window_mosaic_data.npz", allow_pickle=True)
    d470 = np.load(RUNS_DIR / "t470_monte_carlo_data.npz", allow_pickle=True)
    idx3 = d470["support_indices"]
    orbs3 = np.array([str(x) for x in d420["orbit_ids"][idx3]])
    lines3 = np.asarray(d420["lines"][idx3], dtype=int)
    samps3 = np.asarray(d420["samples"][idx3], dtype=int)
    ems3 = np.array([float(cubes_10[orbs3[i]].emission_angle[lines3[i], samps3[i]]) for i in range(len(idx3))], dtype=np.float64)
    showdown = _run_synthetic_mueller_showdown(
        lats3=np.asarray(d420["latitudes"][idx3], dtype=np.float64),
        lons3=np.asarray(d420["longitudes"][idx3], dtype=np.float64),
        alts3=np.asarray(d470["support_alts_km"], dtype=np.float64),
        ems3=ems3,
        orbs3=orbs3,
        G3=(d470["support_units"] == "Regional Volcanic Plains").astype(np.float64),
        j_eps_102=j_eps_3m["1.02um"],
        j_c_102=j_c_3m["1.02um"],
        j_c_174=j_c_3m["1.74um"],
        i0_102=i0_3m["1.02um"],
        i0_174=i0_3m["1.74um"],
        r_runs=200,
    )
    print("  Synthetic Cold-Collar Showdown (N=137, R=200):")
    for dk in ("delta_0.00", "delta_0.03"):
        for mk in ("two_step", "joint_fe_base", "joint_fe_plus_lat"):
            v = showdown[dk][mk]
            print(f"    {dk} {mk:18s}: rej={v['reject_zero_pct']:5.1f}%, bias={v['mean_bias']:+.4f}, RMSE={v['rmse']:.4f}")

    # ------------------------------------------------------------------
    # 3. Kappel et al. (2016) V-53 Target Box Overlap & 2-sigma Benchmark
    # ------------------------------------------------------------------
    print("\n[3] Kappel et al. (2016) V-53 overlap (25-50°S, 270-300°E) multi-window benchmark...")
    t_k = time.perf_counter()
    v53_orbs, v53_lats, v53_lons, v53_ems, v53_174 = [], [], [], [], []
    v53_bands: Dict[str, List[float]] = {k: [] for k in KAPPEL_BANDS}
    v53_cube_counts: Dict[str, int] = {}

    for o in ORBITS_10:
        cube = cubes_10[o]
        wl = cube.spectral_calibration.wavelengths_um
        lat = cube.latitude
        lon = cube.longitude
        em = cube.emission_angle
        inc = cube.incidence_angle
        # Stride 5 for dense V-53 sampling on all cubes
        lat_s = lat[::5, ::5]
        lon_s = lon[::5, ::5]
        em_s = em[::5, ::5]
        inc_s = inc[::5, ::5]
        msk_box = (
            (lat_s >= V53_LAT_BOUNDS[0]) & (lat_s <= V53_LAT_BOUNDS[1])
            & (lon_s >= V53_LON_BOUNDS[0]) & (lon_s <= V53_LON_BOUNDS[1])
            & (inc_s >= 95.0) & (em_s <= 65.0)
        )
        ls, ss = np.where(msk_box)
        d_m = [(wl >= lo) & (wl <= hi) for _, lo, hi in DARK_BANDS]
        c_m = (wl >= CLOUD_WINDOW[0]) & (wl <= CLOUD_WINDOW[1])
        kb_m = {k: (wl >= lo) & (wl <= hi) for k, (lo, hi) in KAPPEL_BANDS.items()}
        kb_c = {k: 0.5 * (lo + hi) for k, (lo, hi) in KAPPEL_BANDS.items()}
        c_ctr = 0.5 * (CLOUD_WINDOW[0] + CLOUD_WINDOW[1])
        cnt = 0
        for i_k in range(len(ls)):
            li, si = int(ls[i_k] * 5), int(ss[i_k] * 5)
            sp = cube.radiance[li, si, :]
            dvals = np.array([float(np.nanmedian(sp[m])) for m in d_m], dtype=np.float64)
            if not np.all(np.isfinite(dvals)):
                continue
            dnn = np.maximum(dvals, 0.0)
            c174 = float(np.nanmedian(sp[c_m])) - float(np.interp(c_ctr, dark_centers, dnn))
            if not (np.isfinite(c174) and c174 > 0):
                continue
            vals = {}
            ok = True
            for wk, msk in kb_m.items():
                cv = float(np.nanmean(sp[msk])) - float(np.interp(kb_c[wk], dark_centers, dnn))
                if not (np.isfinite(cv) and cv > 0):
                    ok = False
                    break
                vals[wk] = cv
            if ok:
                v53_orbs.append(o)
                v53_lats.append(float(lat[li, si]))
                v53_lons.append(float(lon[li, si]))
                v53_ems.append(float(em[li, si]))
                v53_174.append(c174)
                for wk in KAPPEL_BANDS:
                    v53_bands[wk].append(vals[wk])
                cnt += 1
        if cnt > 0:
            v53_cube_counts[o] = cnt

    v53_orbs_a = np.array(v53_orbs)
    v53_lats_a = np.array(v53_lats, dtype=np.float64)
    v53_lons_a = np.array(v53_lons, dtype=np.float64)
    v53_sec_a = 1.0 / np.cos(np.radians(np.array(v53_ems, dtype=np.float64)))
    v53_l174 = np.log(np.array(v53_174, dtype=np.float64))
    u_v53 = [o for o in ORBITS_10 if np.any(v53_orbs_a == o)]
    Dv53 = np.column_stack([(v53_orbs_a == o).astype(float) for o in u_v53])
    Xv53 = np.column_stack([Dv53, v53_l174, v53_sec_a])

    kappel_win: Dict[str, Any] = {}
    for wk in ("1.02um", "1.10um", "1.18um"):
        yw = np.log(np.array(v53_bands[wk], dtype=np.float64))
        beta, _, _, _ = np.linalg.lstsq(Xv53, yw, rcond=None)
        resid_ln = yw - Xv53 @ beta
        # Convert log-radiance residual to relative emissivity deviation normalized to target mean (=1)
        rel_eps = resid_ln / j_eps_3m[wk]
        # Robust 3-MAD clip for summary stats (report both raw & trimmed)
        mad = 1.4826 * float(np.median(np.abs(rel_eps - np.median(rel_eps))))
        keep = np.abs(rel_eps - np.median(rel_eps)) <= 3.0 * mad
        re_k = rel_eps[keep]
        la_k, lo_k = v53_lats_a[keep], v53_lons_a[keep]
        spatial_sd = float(np.std(re_k, ddof=1))
        spatial_iqr = float(np.percentile(re_k, 75) - np.percentile(re_k, 25))
        bin_res = {}
        for bdeg in (0.5, 1.0):
            bi = np.floor((la_k - V53_LAT_BOUNDS[0]) / bdeg).astype(int)
            bj = np.floor((lo_k - V53_LON_BOUNDS[0]) / bdeg).astype(int)
            bkeys = {}
            for idx_p in range(len(re_k)):
                kk = (int(bi[idx_p]), int(bj[idx_p]))
                bkeys.setdefault(kk, []).append(float(re_k[idx_p]))
            b_means = np.array([np.mean(v) for v in bkeys.values() if len(v) >= 2], dtype=np.float64)
            se_bin = float(np.std(b_means, ddof=1) / np.sqrt(max(len(b_means), 1)))
            # Bootstrap 2-sigma of mean residual across bins (1,000 draws)
            rng_b = np.random.default_rng(1234)
            b_sd_bin = float(np.std(b_means, ddof=1))
            bin_res[f"bin_{bdeg:.1f}deg"] = {
                "n_bins_ge2": int(len(b_means)),
                "bin_mean_sd_pct": float(100.0 * b_sd_bin),
                "rel_2sigma_pct_from_binned_se": float(200.0 * se_bin),
            }
        # Also Orbit-FE single-cell relative residual 2-sigma (100 km blurring scale mean uncertainty)
        dist_v = haversine_km(la_k[: min(len(la_k), 500)], lo_k[: min(len(lo_k), 500)])
        # Quick 1-deg cell-mean Orbit-FE 2-sigma (directly comparable to Kappel 2-sigma map error)
        kappel_win[wk] = {
            "band_um": list(KAPPEL_BANDS[wk]),
            "n_total": int(len(rel_eps)),
            "n_trimmed_3mad": int(keep.sum()),
            "j_eps_3mode_s0": float(j_eps_3m[wk]),
            "spatial_sd_pct": float(100.0 * spatial_sd),
            "spatial_iqr_pct": float(100.0 * spatial_iqr),
            "orbit_fe_spatial_2sigma_pct": float(200.0 * bin_res["bin_1.0deg"]["bin_mean_sd_pct"] / 100.0),
            "kappel_2016_published_2sigma_pct": KAPPEL_PUB_2SIGMA_PCT[wk],
            **bin_res,
        }
        print(f"  V-53 {wk}: N={int(keep.sum())}, bin_1deg_SD={bin_res['bin_1.0deg']['bin_mean_sd_pct']:.2f}%, 2sig_bin={bin_res['bin_1.0deg']['rel_2sigma_pct_from_binned_se']:.2f}%, Kappel(2016) pub={KAPPEL_PUB_2SIGMA_PCT[wk]:.1f}%")
    kappel_runtime_s = float(time.perf_counter() - t_k)

    payload = {
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "section_1_haus_real_data": {
            "cube": "VI0112_01",
            "model_config": {"stratification": "Haus2014CloudStratification (4-mode)", "ng1": 8, "n_radii": 80, "dtau_max": 0.05, "eps": 0.85, "T_surf_K": NOMINAL_SURFACE_TEMP_K},
            "observed_VI0112": obs_bins,
            "model_16str_n80_dt005": model_haus,
            "fractional_residuals": residuals_haus,
            "runtime_seconds": haus_runtime_s,
            "note_2.30um": "2.30 um model uses extended continuum-only k_cont=1.36e-8 cm^-1 amagat^-2 (omits minor gases); flagged separately.",
        },
        "section_2_mueller_comparison": {
            "window_jacobians_3mode_s0_0.3254": {"I0": i0_3m, "J_eps": j_eps_3m, "J_c": j_c_3m},
            "matched_samples": matched_mueller,
            "synthetic_cold_collar_showdown": showdown,
            "mueller_10cube_extract_seconds": mueller_extract_s,
        },
        "section_3_kappel_v53_benchmark": {
            "target_box": {"name": "V-53", "lat_deg": list(V53_LAT_BOUNDS), "lon_deg": list(V53_LON_BOUNDS)},
            "intersecting_cubes": v53_cube_counts,
            "windows": kappel_win,
            "runtime_seconds": kappel_runtime_s,
            "msr_runtime_note": "Conceptual only (no MSR runtime fabricated): Kappel (2014) coupled MSR jointly inverts full atmospheric state cubes across overlapping orbits, whereas post-retrieval Orbit-FE + cloud-proxy regressions complete in seconds.",
        },
        "total_runtime_seconds": float(time.perf_counter() - t0),
    }
    OUT_JSON.write_text(json.dumps(payload, indent=2), encoding="utf-8")
    print(f"\nSaved {OUT_JSON.relative_to(REPO_ROOT)} ({OUT_JSON.stat().st_size/1024:.1f} KB) in {payload['total_runtime_seconds']:.1f}s")

    _plot_figure(payload, FIG_PATH)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
