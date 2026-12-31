#!/usr/bin/env python3
"""Final polish checks closing remaining items from manuscript_review2.pdf.

Outputs: results/runs/final_polish_checks.json
  1. K_eff = 8 denser-cube 1.02 um OE check (7 small cubes at stride=5 combined
     with existing stride=20 3-orbit core VI0112_01--114).
  2. Dark-band straylight sensitivity check (1.05 um reference matching
     run_mueller2019_benchmark.py) on the N = 152 1.02 um sample.
  3. Exact script provenance confirmations: (lambda, e, z_s) anchor for s_0=0.3254,
     frozen (a_hat, b_hat) reference for 0.18x matched-scatter coverage values,
     and relative-tolerance WCB verification for K = 3, 8, 10.
"""

from __future__ import annotations

from datetime import datetime, timezone
import itertools
import json
from pathlib import Path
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
from experiments.scripts.run_t450_geopolygons import classify_footprints_by_polygon
from experiments.scripts.run_referee_response_audit import (
    BLUR_SCALE_KM,
    _fit_conley_hac,
)
from experiments.scripts.run_t470_monte_carlo import (
    NOMINAL_SURFACE_TEMP_K,
    ScaledAerosolModel,
    WINDOW_CONFIGS,
    build_venus_atmosphere,
    compute_pairwise_distances,
)
from venus_rt.aerosol import (
    ModalSizeDistribution,
    SulfuricAcidRefractiveIndex,
    VenusAerosolModel,
    generate_aerosol_lookup_table,
)
from venus_rt.forward import VenusNightsideForwardConfig, VenusNightsideForwardModel
from venus_rt.pds.virtis_cube import load_virtis_m_cube
from venus_rt.retrieval import RetrievalConfig, RetrievalState, solve_optimal_estimation
from venus_rt.retrieval.forward_wrapper import VIRTISForwardModelWrapper, VIRTISPixelGeometry
from venus_rt.spectroscopy import (
    Bezard2011ContinuumModel,
    CalibratedWindowContinuumModel,
    compute_continuum_optical_depth,
)

RUNS_DIR = REPO_ROOT / "results" / "runs"
VIRTIS_DIR = REPO_ROOT / "data" / "virtis"
OUT_JSON = RUNS_DIR / "final_polish_checks.json"

ORBITS_10 = [
    "VI0106_01", "VI0107_01", "VI0110_01", "VI0111_01", "VI0112_01",
    "VI0113_01", "VI0114_01", "VI0115_01", "VI0116_01", "VI0117_01",
]
ORBITS_3 = ["VI0112_01", "VI0113_01", "VI0114_01"]
SMALL_7 = [o for o in ORBITS_10 if o not in ORBITS_3]
S0_OP = float(WINDOW_CONFIGS["1.02um"].default_aerosol_scale)  # 0.3254
ALT_LO, ALT_HI = 0.52, 1.84


def _build_102_models(n_radii: int = 30):
    atm = build_venus_atmosphere()
    cont = CalibratedWindowContinuumModel.for_window("1.02um")
    pw = SulfuricAcidRefractiveIndex.from_palmer_williams_1975()
    modes = [
        ModalSizeDistribution.mode_1(),
        ModalSizeDistribution.mode_2(),
        ModalSizeDistribution.mode_3(),
    ]
    lut = generate_aerosol_lookup_table(
        np.linspace(8000.0, 10000.0, 11), pw, modes, n_radii=n_radii, n_moments=8
    )
    aer = VenusAerosolModel(lookup_table=lut)
    return atm, cont, aer


def _retrieve_102_oe(
    task: dict,
    atm,
    bez,
    aer,
    s0: float = S0_OP,
    y_override: np.ndarray | None = None,
) -> float:
    ch_waves = np.array(task["channels_1.02um"], dtype=np.float64)
    ch_wns = 10000.0 / ch_waves
    y_obs = np.array(task["y_obs_1.02um"], dtype=np.float64) if y_override is None else y_override
    gas_tau = compute_continuum_optical_depth(atm.layers, ch_wns, model=bez)
    geom = VIRTISPixelGeometry(
        emission_angle_deg=task["emission_angle"],
        incidence_angle_deg=task["incidence_angle"],
        phase_angle_deg=task["phase_angle"],
        latitude_deg=task["lat"],
        longitude_deg=task["lon"],
        surface_elevation_m=task["virtis_elevation_m"],
    )
    fc = VenusNightsideForwardConfig(
        atmosphere=atm,
        aerosol_model=ScaledAerosolModel(aer, scale_factor=s0),
        surface_emissivity=0.85,
        emission_angle_deg=task["emission_angle"],
        ng1=4,
        nit=100,
        dtau_max=0.30,
    )
    wrapper = VIRTISForwardModelWrapper(
        VenusNightsideForwardModel(fc),
        ch_waves,
        geometry=geom,
        gas_optical_depth=gas_tau,
    )
    cfg = RetrievalConfig(
        prior_state=RetrievalState(emissivity=0.85, ln_cloud_scale=0.0),
        prior_emissivity_std=0.20,
        prior_ln_cloud_std=0.50,
        ner_floor=1.0e-3,
        relative_radiometric_err=0.10,
        max_iterations=4,
        initial_gamma=1.0,
        convergence_step_tol=0.01,
        convergence_cost_tol=0.01,
    )
    res = solve_optimal_estimation(wrapper, y_obs, cfg)
    return float(res.retrieved_state.emissivity)


def _raw_hac_fit(X: np.ndarray, y: np.ndarray, dist_km: np.ndarray, g_col: int, lat_col: int | None = None) -> Dict[str, Any]:
    beta, _, s_sq, se_ols, se_hac, _ = _fit_conley_hac(X, y, dist_km, BLUR_SCALE_KM)
    bv = float(beta[g_col])
    se = float(se_hac[g_col])
    p = float(2.0 * stats.norm.sf(abs(bv / se)))
    out = {
        "n": int(len(y)),
        "raw_B": bv,
        "se_B_ols": float(se_ols[g_col]),
        "se_B_hac": se,
        "ci_95_B_hac": [bv - 1.96 * se, bv + 1.96 * se],
        "p_B_hac": p,
        "s_res": float(np.sqrt(s_sq)),
    }
    if lat_col is not None:
        bl = float(beta[lat_col])
        sel = float(se_hac[lat_col])
        out["beta_lat_per_deg"] = bl
        out["se_beta_lat_hac"] = sel
        out["p_beta_lat_hac"] = float(2.0 * stats.norm.sf(abs(bl / sel)))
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


def _wcb_reltol(
    orbits: np.ndarray,
    alts: np.ndarray,
    eps: np.ndarray,
    G: np.ndarray,
    b0_grid: np.ndarray,
    webb_draws: int = 20000,
    seed: int = 2026,
) -> Dict[str, Any]:
    u_orbs = [o for o in ORBITS_10 if np.any(orbits == o)]
    K = len(u_orbs)
    n = len(orbits)
    cids = np.array([u_orbs.index(o) for o in orbits], dtype=np.int64)
    D = np.column_stack([(orbits == o).astype(float) for o in u_orbs])
    X_r = np.column_stack([D, alts])
    X = np.column_stack([D, G, alts])
    g_col = K
    p = X.shape[1]

    beta, _, _, _ = np.linalg.lstsq(X, eps, rcond=None)
    B_obs = float(beta[g_col])
    resid_u = eps - X @ beta
    se_cl = _cluster_se(X, resid_u, cids, K, g_col)

    inv_XrTXr = np.linalg.pinv(X_r.T @ X_r)
    u_r0 = eps - X_r @ (inv_XrTXr @ (X_r.T @ eps))
    r_G = G - X_r @ (inv_XrTXr @ (X_r.T @ G))
    inv_XtX = np.linalg.pinv(X.T @ X)
    M_row = (inv_XtX @ X.T)[g_col, :]
    dof_scale = (K / max(K - 1, 1)) * ((n - 1) / max(n - p, 1))
    v_row = np.sqrt(dof_scale) * inv_XtX[g_col, :]

    def _wV(r_base: np.ndarray) -> Tuple[np.ndarray, np.ndarray]:
        w = np.array([float(np.dot(M_row[cids == k], r_base[cids == k])) for k in range(K)])
        R_bas = np.zeros((n, K), dtype=np.float64)
        for m in range(K):
            mm = cids == m
            R_bas[mm, m] = r_base[mm]
        R_bas_u = R_bas - X @ (inv_XtX @ (X.T @ R_bas))
        C = np.zeros((K, p, K), dtype=np.float64)
        for k in range(K):
            mk = cids == k
            C[k] = X[mk].T @ R_bas_u[mk]
        V = np.einsum("p,kpm->km", v_row, C)
        return w, V

    w0, V0 = _wV(u_r0)
    wG, VG = _wV(r_G)

    def _p_vec(b0: float, G_mat: np.ndarray) -> float:
        w = w0 - b0 * wG
        V = V0 - b0 * VG
        b_sh = G_mat @ w
        sc = G_mat @ V.T
        se_s = np.sqrt(np.maximum(np.sum(sc**2, axis=1), 1e-16))
        t_s = b_sh / se_s
        t_o = (B_obs - b0) / se_cl
        tol_t = 1e-12 * max(1.0, abs(t_o))
        return float(np.mean(np.abs(t_s) >= abs(t_o) - tol_t))

    G_rad = np.array(list(itertools.product([-1.0, 1.0], repeat=K)), dtype=np.float64)
    p_rad_0 = _p_vec(0.0, G_rad)
    p_rad_grid = np.array([_p_vec(float(b0), G_rad) for b0 in b0_grid])
    ins_r = np.where(p_rad_grid >= 0.05)[0]
    ci_rad = [float(b0_grid[ins_r[0]]), float(b0_grid[ins_r[-1]])] if len(ins_r) else [None, None]
    rad_edges = [bool(ins_r[0] == 0), bool(ins_r[-1] == len(b0_grid) - 1)] if len(ins_r) else [False, False]

    webb_pts = np.array([-np.sqrt(1.5), -1.0, -np.sqrt(0.5), np.sqrt(0.5), 1.0, np.sqrt(1.5)], dtype=np.float64)
    if K == 3:
        G_webb = np.array(list(itertools.product(webb_pts, repeat=K)), dtype=np.float64)
        webb_mode = "exact_216"
    else:
        rng = np.random.default_rng(seed)
        G_webb = rng.choice(webb_pts, size=(webb_draws, K))
        webb_mode = f"mc_{webb_draws}"
    p_webb_0 = _p_vec(0.0, G_webb)
    p_webb_grid = np.array([_p_vec(float(b0), G_webb) for b0 in b0_grid])
    ins_w = np.where(p_webb_grid >= 0.05)[0]
    ci_webb = [float(b0_grid[ins_w[0]]), float(b0_grid[ins_w[-1]])] if len(ins_w) else [None, None]
    webb_edges = [bool(ins_w[0] == 0), bool(ins_w[-1] == len(b0_grid) - 1)] if len(ins_w) else [False, False]

    return {
        "K": int(K),
        "raw_B": B_obs,
        "se_CR1": se_cl,
        "t_obs_null": float(B_obs / se_cl),
        "rademacher_exact_n": int(len(G_rad)),
        "rademacher_p_t_null": p_rad_0,
        "rademacher_ci_95_B0": ci_rad,
        "rademacher_hit_edges": rad_edges,
        "webb6_mode": webb_mode,
        "webb6_p_t_null": p_webb_0,
        "webb6_ci_95_B0": ci_webb,
        "webb6_hit_edges": webb_edges,
    }


def _fe_design(orbs: np.ndarray, G: np.ndarray, alts: np.ndarray, lats: np.ndarray | None = None):
    u_o = [o for o in ORBITS_10 if np.any(orbs == o)]
    D = np.column_stack([(orbs == o).astype(float) for o in u_o])
    cols = [D, G, alts]
    g_col = len(u_o)
    lat_col = None
    if lats is not None:
        cols.append(lats)
        lat_col = g_col + 2
    return np.column_stack(cols), g_col, lat_col


def main() -> int:
    t0 = time.perf_counter()
    enable_exact_sparse_solver(min_nit=50)
    print("=" * 82)
    print("FINAL POLISH CHECKS (K_eff=8 stride=5 OE, straylight, provenance & rel-tol WCB)")
    print("=" * 82)

    d420 = np.load(RUNS_DIR / "t420_multi_window_mosaic_data.npz", allow_pickle=True)
    d470 = np.load(RUNS_DIR / "t470_monte_carlo_data.npz", allow_pickle=True)
    d560 = np.load(RUNS_DIR / "t560_ten_cube_expansion_data.npz", allow_pickle=True)
    idx3 = d470["support_indices"]

    atm, bez, aer30 = _build_102_models(n_radii=30)
    _, _, aer50 = _build_102_models(n_radii=50)

    # ------------------------------------------------------------------
    # 1. K_eff = 8 Denser-Cube 1.02 um OE Check (7 small cubes stride=5 + 3-orb core stride=20)
    # ------------------------------------------------------------------
    print("\n[1] K_eff = 8 denser-cube 1.02 um OE (7 small cubes stride=5 + 3-orb core stride=20)...")
    small_7_files = [VIRTIS_DIR / f"{o}.CAL" for o in SMALL_7]
    with rasterio.open(DEFAULT_MAGELLAN_TIF) as src:
        mag_data = src.read(1)
        tasks_s5 = extract_multi_window_tasks_from_cubes(small_7_files, src, mag_data, line_stride=5, sample_stride=5)
    lats_s5 = np.array([t["lat"] for t in tasks_s5], dtype=np.float64)
    lons_s5 = np.array([t["lon"] for t in tasks_s5], dtype=np.float64)
    alts_s5 = np.array([t["magellan_alt_km"] for t in tasks_s5], dtype=np.float64)
    units_s5, _ = classify_footprints_by_polygon(lons_s5, lats_s5)

    keep_s5 = [
        i for i in range(len(tasks_s5))
        if (ALT_LO <= alts_s5[i] <= ALT_HI) and (units_s5[i] in ("Regional Volcanic Plains", "Highland Tesserae"))
    ]
    print(f"  Running operational 1.02 um OE (sigma_c=0.50, s_0={S0_OP}) on {len(keep_s5)} small-cube support footprints...")
    eps_s5 = np.array([_retrieve_102_oe(tasks_s5[i], atm, bez, aer30, s0=S0_OP) for i in keep_s5], dtype=np.float64)
    orbs_s5 = np.array([tasks_s5[i]["orbit_id"] for i in keep_s5])
    lats_s5k = lats_s5[keep_s5]
    lons_s5k = lons_s5[keep_s5]
    alts_s5k = alts_s5[keep_s5]
    G_s5k = (units_s5[keep_s5] == "Regional Volcanic Plains").astype(np.float64)

    # Existing stride=20 3-orbit core (N=137)
    orbs3 = np.array([str(x) for x in d420["orbit_ids"][idx3]])
    lats3 = np.asarray(d420["latitudes"][idx3], dtype=np.float64)
    lons3 = np.asarray(d420["longitudes"][idx3], dtype=np.float64)
    alts3 = np.asarray(d470["support_alts_km"], dtype=np.float64)
    eps3 = np.asarray(d420["emissivity_102"][idx3], dtype=np.float64)
    G3 = (d470["support_units"] == "Regional Volcanic Plains").astype(np.float64)

    # Combine
    orbs_k8 = np.concatenate([orbs_s5, orbs3])
    lats_k8 = np.concatenate([lats_s5k, lats3])
    lons_k8 = np.concatenate([lons_s5k, lons3])
    alts_k8 = np.concatenate([alts_s5k, alts3])
    eps_k8 = np.concatenate([eps_s5, eps3])
    G_k8 = np.concatenate([G_s5k, G3])
    dist_k8 = compute_pairwise_distances(lats_k8, lons_k8)

    per_cube = {}
    k_eff = 0
    for o in ORBITS_10:
        mo = orbs_k8 == o
        np_p = int(np.sum(G_k8[mo] > 0.5))
        np_t = int(np.sum(G_k8[mo] < 0.5))
        if np_p > 0 and np_t > 0:
            k_eff += 1
        per_cube[o] = {"N": int(mo.sum()), "P": np_p, "T": np_t, "multi_unit": bool(np_p > 0 and np_t > 0)}
    total_T = int(np.sum(G_k8 < 0.5))
    total_P = int(np.sum(G_k8 > 0.5))
    v112_T = per_cube["VI0112_01"]["T"]

    X_base, g_c, _ = _fe_design(orbs_k8, G_k8, alts_k8)
    X_lat, g_l, lc = _fe_design(orbs_k8, G_k8, alts_k8, lats_k8)
    mc = (lats_k8 >= -47.94) & (lats_k8 <= -36.27)
    X_cm, g_cm, _ = _fe_design(orbs_k8[mc], G_k8[mc], alts_k8[mc])

    fe_base = _raw_hac_fit(X_base, eps_k8, dist_k8, g_c)
    fe_lat = _raw_hac_fit(X_lat, eps_k8, dist_k8, g_l, lat_col=lc)
    fe_comlat = _raw_hac_fit(X_cm, eps_k8[mc], dist_k8[np.ix_(mc, mc)], g_cm)

    b0_grid = np.linspace(-0.25, 0.25, 501)
    wcb_keff8 = _wcb_reltol(orbs_k8, alts_k8, eps_k8, G_k8, b0_grid, webb_draws=20000, seed=2026)

    print(f"  Combined N={len(eps_k8)} (P={total_P}, T={total_T}), K_eff={k_eff}, VI0112_01 T-share={v112_T}/{total_T} ({100*v112_T/total_T:.1f}%)")
    print(f"  Base FE   : B={fe_base['raw_B']:+.5f}±{fe_base['se_B_hac']:.5f} (p={fe_base['p_B_hac']:.3e}, s_res={fe_base['s_res']:.4f})")
    print(f"  +beta_lat : B={fe_lat['raw_B']:+.5f}±{fe_lat['se_B_hac']:.5f} (p={fe_lat['p_B_hac']:.3f}, beta_lat={fe_lat['beta_lat_per_deg']:+.5f}, p_lat={fe_lat['p_beta_lat_hac']:.3e})")
    print(f"  Common-lat: N={fe_comlat['n']} (P={int(np.sum(G_k8[mc]>0.5))}, T={int(np.sum(G_k8[mc]<0.5))}) B={fe_comlat['raw_B']:+.5f}±{fe_comlat['se_B_hac']:.5f} (p={fe_comlat['p_B_hac']:.3f})")
    print(f"  WCB K=10 (K_eff=8): Rad p_t={wcb_keff8['rademacher_p_t_null']:.4f} CI={wcb_keff8['rademacher_ci_95_B0']} | Webb6 p_t={wcb_keff8['webb6_p_t_null']:.4f} CI={wcb_keff8['webb6_ci_95_B0']}")

    # ------------------------------------------------------------------
    # 2. Dark-Band Straylight Sensitivity Check (1.05 um reference) on N=152
    # ------------------------------------------------------------------
    print("\n[2] Dark-band straylight sensitivity check (1.05 um band, N=152)...")
    all_10_files = [VIRTIS_DIR / f"{o}.CAL" for o in ORBITS_10]
    with rasterio.open(DEFAULT_MAGELLAN_TIF) as src:
        tasks_10 = extract_multi_window_tasks_from_cubes(all_10_files, src, src.read(1))
    # Map (orbit_id, line, sample) -> task
    tmap = {(t["orbit_id"], int(t["line"]), int(t["sample"])): t for t in tasks_10}
    orbs10 = np.array([str(x) for x in d560["supp_orbits"]])
    lats10 = np.asarray(d560["supp_lats"], dtype=np.float64)
    lons10 = np.asarray(d560["supp_lons"], dtype=np.float64)
    alts10 = np.asarray(d560["supp_alts"], dtype=np.float64)
    eps10_raw = np.asarray(d560["supp_eps"], dtype=np.float64)
    G10 = np.asarray(d560["supp_G"], dtype=np.float64)
    lines10 = np.asarray(d560["supp_lines"], dtype=int) if "supp_lines" in d560 else None
    samps10 = np.asarray(d560["supp_samples"], dtype=int) if "supp_samples" in d560 else None

    # Match N=152 footprints by (orbit, lat, lon) if lines/samples not saved in d560
    cubes_10 = {o: load_virtis_m_cube(VIRTIS_DIR / f"{o}.CAL") for o in ORBITS_10}
    supp_tasks_152: List[dict] = []
    if lines10 is not None and samps10 is not None:
        for i in range(len(orbs10)):
            supp_tasks_152.append(tmap[(orbs10[i], int(lines10[i]), int(samps10[i]))])
    else:
        for i in range(len(orbs10)):
            cands = [t for t in tasks_10 if t["orbit_id"] == orbs10[i]]
            best = min(cands, key=lambda t: (t["lat"] - lats10[i]) ** 2 + (t["lon"] - lons10[i]) ** 2)
            supp_tasks_152.append(best)

    rad_raw_med, rad_sub_med, dark_105 = [], [], []
    eps10_sub = np.zeros(len(supp_tasks_152), dtype=np.float64)
    n_floored = 0
    for i, t in enumerate(supp_tasks_152):
        cube = cubes_10[t["orbit_id"]]
        waves = cube.spectral_calibration.wavelengths_um
        spec = cube.radiance[int(t["line"]), int(t["sample"]), :]
        m_dark = (waves >= 1.045) & (waves <= 1.065)
        dval = float(np.nanmedian(spec[m_dark]))
        d_nn = max(dval, 0.0) if np.isfinite(dval) else 0.0
        y_raw = np.array(t["y_obs_1.02um"], dtype=np.float64)
        y_sub = y_raw - d_nn
        if np.any(y_sub <= 0.0):
            n_floored += 1
            y_sub = np.maximum(y_sub, 1.0e-5)
        dark_105.append(d_nn)
        rad_raw_med.append(float(np.median(y_raw)))
        rad_sub_med.append(float(np.median(y_sub)))
        eps10_sub[i] = _retrieve_102_oe(t, atm, bez, aer30, s0=S0_OP, y_override=y_sub)

    dist10 = compute_pairwise_distances(lats10, lons10)
    X10b, g10b, _ = _fe_design(orbs10, G10, alts10)
    X10l, g10l, lc10 = _fe_design(orbs10, G10, alts10, lats10)
    raw_fe_b = _raw_hac_fit(X10b, eps10_raw, dist10, g10b)
    raw_fe_l = _raw_hac_fit(X10l, eps10_raw, dist10, g10l, lat_col=lc10)
    sub_fe_b = _raw_hac_fit(X10b, eps10_sub, dist10, g10b)
    sub_fe_l = _raw_hac_fit(X10l, eps10_sub, dist10, g10l, lat_col=lc10)

    # Estimate re-tuned s_0 shift matching straylight-subtracted median radiance
    med_raw = float(np.median(rad_raw_med))
    med_sub = float(np.median(rad_sub_med))
    from scipy.optimize import brentq
    def _mod_102(sc: float, wl_um: float = 1.024, e_deg: float = 28.0, z_s: float = 0.0, aer_m=aer30) -> float:
        wn = np.array([10000.0 / wl_um], dtype=np.float64)
        atm_use = atm if z_s == 0.0 else build_venus_atmosphere(surface_altitude_km=z_s)
        gt = compute_continuum_optical_depth(atm_use.layers, wn, model=bez)
        gt_1d = gt[:, 0] if gt.ndim == 2 and gt.shape[1] == 1 else gt[0]
        fc = VenusNightsideForwardConfig(
            atmosphere=atm_use, aerosol_model=ScaledAerosolModel(aer_m, sc),
            surface_emissivity=0.80, surface_temperature_k=atm_use.surface_temperature_k,
            emission_angle_deg=e_deg, ng1=4, nit=100, dtau_max=0.30,
        )
        m = VenusNightsideForwardModel(fc)
        return float(m.compute_channel(float(wn[0]), gt_1d) * (wn[0] ** 2 / 10000.0))

    s0_retuned_sub = float(brentq(lambda sc: _mod_102(sc) - med_sub, 0.05, 5.0, xtol=1e-4))
    print(f"  1.05um dark band median={np.median(dark_105):.5f} (p10={np.percentile(dark_105,10):.5f}, p90={np.percentile(dark_105,90):.5f}, floored={n_floored}/152)")
    print(f"  1.02um median rad: raw={med_raw:.5f} -> sub={med_sub:.5f} ({100*(med_sub-med_raw)/med_raw:+.2f}%) | est s_0 (at 1.024um, e=28°, z=0): {s0_retuned_sub:.4f} (vs {S0_OP:.4f})")
    print(f"  Raw  FE base B={raw_fe_b['raw_B']:+.5f}±{raw_fe_b['se_B_hac']:.5f} (p={raw_fe_b['p_B_hac']:.3e}) | +lat B={raw_fe_l['raw_B']:+.5f}±{raw_fe_l['se_B_hac']:.5f} (beta_lat={raw_fe_l['beta_lat_per_deg']:+.5f})")
    print(f"  Sub  FE base B={sub_fe_b['raw_B']:+.5f}±{sub_fe_b['se_B_hac']:.5f} (p={sub_fe_b['p_B_hac']:.3e}) | +lat B={sub_fe_l['raw_B']:+.5f}±{sub_fe_l['se_B_hac']:.5f} (beta_lat={sub_fe_l['beta_lat_per_deg']:+.5f})")

    # Also verify parity of _retrieve_102_oe vs cached d560 on first 5 matching footprints
    max_parity_err = 0.0
    for i in range(min(5, len(supp_tasks_152))):
        ep_chk = _retrieve_102_oe(supp_tasks_152[i], atm, bez, aer30, s0=S0_OP)
        max_parity_err = max(max_parity_err, abs(ep_chk - float(eps10_raw[i])))
    print(f"  Parity check vs d560 (first 5 footprints): max |eps - d560| = {max_parity_err:.3e}")

    # ------------------------------------------------------------------
    # 3. Confirm 3 Small Script Details + Relative-Tol WCB Check
    # ------------------------------------------------------------------
    print("\n[3] Confirming s_0=0.3254 anchor, 0.18x frozen ref, and rel-tol WCB (K=3,8,10)...")
    anchor_grid = []
    for wl in (1.020, 1.022, 1.024):
        for e_d in (26.59, 28.0):
            for zs in (0.0, 1.0):
                for nr, aer_m in ((30, aer30), (50, aer50)):
                    rad = _mod_102(S0_OP, wl_um=wl, e_deg=e_d, z_s=zs, aer_m=aer_m)
                    anchor_grid.append({"wl_um": wl, "e_deg": e_d, "z_s_km": zs, "n_radii": nr, "rad": rad, "err_vs_0.05615_pct": 100.0 * (rad - 0.05615) / 0.05615})
    best_anchor = min(anchor_grid, key=lambda r: abs(r["rad"] - 0.05615))
    # Also report exact (1.024, 28.0, 0.0, n_radii=30/50) and (1.020, 28.0, 0.0, 30/50)
    print(f"  Closest anchor to 0.05615: {best_anchor}")

    rev2 = json.loads((RUNS_DIR / "review2_fixes.json").read_text(encoding="utf-8"))
    cal_018 = rev2["section_6_tighter_stress_tests_and_detrended_174"]["0.18x_baseline_cal_R200"]
    print(f"  0.18x frozen ref = cal_018_ab: a_hat={cal_018['a_hat']:+.6f}, b_hat={cal_018['b_hat']:.4f}±{cal_018['se_b_hat']:.4f}, s_res={cal_018['median_residual_sd']:.4f}")

    m8 = np.array([o not in {"VI0110_01", "VI0111_01"} for o in orbs10], dtype=bool)
    wcb_k3 = _wcb_reltol(orbs3, alts3, eps3, G3, b0_grid)
    wcb_k10 = _wcb_reltol(orbs10, alts10, eps10_raw, G10, b0_grid)
    wcb_k8 = _wcb_reltol(orbs10[m8], alts10[m8], eps10_raw[m8], G10[m8], b0_grid)
    for lbl, w in (("K3 (3-orb FE)", wcb_k3), ("K10 (10-cube FE)", wcb_k10), ("K8 (8-cube FE)", wcb_k8)):
        print(f"  {lbl:16s}: Rad p={w['rademacher_p_t_null']:.4f} CI={w['rademacher_ci_95_B0']} edges={w['rademacher_hit_edges']} | Webb6 p={w['webb6_p_t_null']:.4f} CI={w['webb6_ci_95_B0']} edges={w['webb6_hit_edges']}")

    payload = {
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "step1_keff8_stride5": {
            "n_total": int(len(eps_k8)),
            "n_plains": total_P,
            "n_tesserae": total_T,
            "k_eff_multi_unit_orbits": k_eff,
            "vi0112_tesserae_share": {"T_112": v112_T, "T_total": total_T, "pct": 100.0 * v112_T / total_T},
            "per_cube": per_cube,
            "orbit_fe_base": fe_base,
            "orbit_fe_plus_lat": fe_lat,
            "orbit_fe_common_lat_47.94_36.27S": {**fe_comlat, "n_plains": int(np.sum(G_k8[mc] > 0.5)), "n_tesserae": int(np.sum(G_k8[mc] < 0.5))},
            "wcb_reltol": wcb_keff8,
        },
        "step2_straylight_sensitivity_N152": {
            "dark_band_um": [1.045, 1.065],
            "dark_105_median": float(np.median(dark_105)),
            "dark_105_p10_p90": [float(np.percentile(dark_105, 10)), float(np.percentile(dark_105, 90))],
            "n_channels_floored_to_1e5": n_floored,
            "median_102_raw": med_raw,
            "median_102_sub": med_sub,
            "median_102_shift_pct": float(100.0 * (med_sub - med_raw) / med_raw),
            "s0_operational": S0_OP,
            "s0_retuned_for_sub_at_1.024um_28deg_0km": s0_retuned_sub,
            "raw_fe_base": raw_fe_b,
            "raw_fe_plus_lat": raw_fe_l,
            "sub_fe_base": sub_fe_b,
            "sub_fe_plus_lat": sub_fe_l,
        },
        "step3_provenance_and_reltol_wcb": {
            "s0_anchor_closest": best_anchor,
            "s0_anchor_grid": anchor_grid,
            "0.18x_frozen_cal_reference": {
                "source": "cal_018_ab (0.18x_baseline_cal_R200, NOT 0.464)",
                "a_hat": cal_018["a_hat"],
                "b_hat": cal_018["b_hat"],
                "se_b_hat": cal_018["se_b_hat"],
                "median_residual_sd": cal_018["median_residual_sd"],
            },
            "wcb_reltol_K3_K10_K8": {"K3": wcb_k3, "K10": wcb_k10, "K8": wcb_k8},
        },
        "runtime_seconds": float(time.perf_counter() - t0),
    }
    OUT_JSON.write_text(json.dumps(payload, indent=2), encoding="utf-8")
    print(f"\nSaved {OUT_JSON.relative_to(REPO_ROOT)} ({OUT_JSON.stat().st_size/1024:.1f} KB) in {payload['runtime_seconds']:.1f}s")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
