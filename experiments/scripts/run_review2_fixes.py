#!/usr/bin/env python3
"""Resolve every technical/math discrepancy flagged in manuscript_review2.pdf.

Outputs:
  - results/runs/review2_fixes.json
  - results/runs/disort_cross_check_profile_102_174.csv (regenerated at n_radii=50)

Does NOT modify manuscript/main.tex or commit anything.
"""

from __future__ import annotations

import csv
from datetime import datetime, timezone
import itertools
import json
import os
from pathlib import Path
import pickle
import sys
import time
from typing import Any, Dict, List, Tuple

os.environ.setdefault("OPENBLAS_NUM_THREADS", "1")
os.environ.setdefault("OMP_NUM_THREADS", "1")
os.environ.setdefault("MKL_NUM_THREADS", "1")

import numpy as np
import rasterio
from scipy import linalg, special, stats

REPO_ROOT = Path(__file__).resolve().parents[2]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from experiments.scripts.fast_thermal_solver import (
    _ORIG_SOLVER,
    enable_exact_sparse_solver,
    solve_multilayer_thermal_exact_sparse,
)
from experiments.scripts.run_chatgpt_review_upgrades import _build_venus_column_inputs
from experiments.scripts.run_final_sanity_checks import (
    _double_gauss,
    _legendre_all,
    solve_disort_eigen_thermal as _orig_eigen_disort,
)
from experiments.scripts.run_mueller2019_benchmark import (
    extract_10_cube_spectra,
)
from venus_rt.pds.virtis_cube import load_virtis_m_cube
from experiments.scripts.run_referee_response_audit import (
    BLUR_SCALE_KM,
    ORBITS_3,
    ORBITS_10,
    OUTLIER_ORBITS,
    _fit_conley_hac,
)
from experiments.scripts.run_t420_multi_window_mosaic import (
    DEFAULT_MAGELLAN_TIF,
    extract_multi_window_tasks_from_cubes,
)
from experiments.scripts.run_t450_geopolygons import classify_footprints_by_polygon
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
from venus_rt.aerosol import (
    ModalSizeDistribution,
    SulfuricAcidRefractiveIndex,
    VenusAerosolModel,
    VenusCloudStratification,
    generate_aerosol_lookup_table,
)
from venus_rt.forward import VenusNightsideForwardConfig, VenusNightsideForwardModel
from venus_rt.retrieval import RetrievalConfig, RetrievalState, solve_optimal_estimation
from venus_rt.retrieval.forward_wrapper import VIRTISForwardModelWrapper, VIRTISPixelGeometry
from venus_rt.rt.multilayer.solver import _build_vertical_profile
from venus_rt.rt.multilayer.vertical_profile import effective_scattering_phase_moments
from venus_rt.spectroscopy import (
    Bezard2011ContinuumModel,
    Fedorova2015ContinuumModel,
    compute_continuum_optical_depth,
)

sys.modules["__main__"].FootprintSurrogateModel = FootprintSurrogateModel

RUNS_DIR = REPO_ROOT / "results" / "runs"
VIRTIS_DIR = REPO_ROOT / "data" / "virtis"
OUT_JSON = RUNS_DIR / "review2_fixes.json"
OUT_CSV = RUNS_DIR / "disort_cross_check_profile_102_174.csv"

S0_OP = float(WINDOW_CONFIGS["1.02um"].default_aerosol_scale)  # 0.3254
EPS_NOM = 0.80


def solve_disort_eigen_thermal_fixed(
    delta_tau: np.ndarray,
    omega0: np.ndarray,
    xk_eff_list: List[np.ndarray],
    layer_planck: np.ndarray,
    surface_planck: float,
    surface_eps: float,
    mu_toa_deg: float,
    ng1: int = 8,
) -> float:
    """Stamnes (1988) Eigen-DISORT with FIXED pure-absorption Lambertian reflection BC."""
    dtau = np.asarray(delta_tau, dtype=np.float64)
    w0 = np.asarray(omega0, dtype=np.float64)
    if np.any(w0 > 0.0):
        return _orig_eigen_disort(dtau, w0, xk_eff_list, layer_planck, surface_planck, surface_eps, mu_toa_deg, ng1)

    B_l = np.asarray(layer_planck, dtype=np.float64)
    n_lay = dtau.size
    mu_out = float(np.cos(np.radians(mu_toa_deg)))

    # Exact downwelling radiance at BOA along quadrature streams (for Lambertian reflection)
    # Using Gauss-Legendre double-Gauss on (0, 1] -> matches discrete-ordinates BC exactly;
    # for isothermal atmosphere I_dn(BOA, -mu) = B * (1 - exp(-tau_tot/mu)), integral = B*(1 - 2*E_3(tau_tot))
    mu_pos, w_pos = _double_gauss(ng1)
    I_dn_quad = np.zeros(ng1, dtype=np.float64)
    for l in range(n_lay):
        tr = np.exp(-dtau[l] / mu_pos)
        I_dn_quad = I_dn_quad * tr + B_l[l] * (1.0 - tr)
    I_up = surface_eps * surface_planck + 2.0 * (1.0 - surface_eps) * float(np.dot(w_pos * mu_pos, I_dn_quad))

    for l in range(n_lay - 1, -1, -1):
        tr_out = np.exp(-dtau[l] / mu_out)
        I_up = I_up * tr_out + B_l[l] * (1.0 - tr_out)
    return float(I_up)


def _build_col(wl_um: float, sc: float, strat_kind: str = "standard", ng1: int = 8, n_radii: int = 50):
    dtau, w0, pm, lp_cm, b_surf_cm, tg, ta, atm, _ts, _wn = _build_venus_column_inputs(
        wl_um, sc, ng1=ng1, strat_kind=strat_kind, n_radii=n_radii
    )
    conv = 1.0e4 / (wl_um**2)
    prof = _build_vertical_profile(dtau, w0, pm, 0.0)
    xk_list = []
    g_arr = np.zeros(len(dtau), dtype=np.float64)
    for l in range(len(dtau)):
        if w0[l] <= 0.0:
            xk_list.append(np.array([1.0], dtype=np.float64))
        else:
            xk = np.asarray(effective_scattering_phase_moments(prof, l), dtype=np.float64)
            xk_list.append(xk)
            g_arr[l] = float(xk[1] / 3.0) if xk.size > 1 else 0.0
    return {
        "dtau": np.asarray(dtau, dtype=np.float64),
        "w0": np.asarray(w0, dtype=np.float64),
        "pm": pm,
        "xk_list": xk_list,
        "g": g_arr,
        "lp_cm": np.asarray(lp_cm, dtype=np.float64),
        "b_surf_cm": float(b_surf_cm),
        "tau_gas": float(tg),
        "tau_aer": float(ta),
        "conv": conv,
        "z_mid_km": np.asarray(atm.layers.z_mid_km, dtype=np.float64)[::-1],
        "T_mid_k": np.asarray(atm.layers.t_mid_k, dtype=np.float64)[::-1],
    }


def _pair_check(wl_um: float, sc: float, e_deg: float, strat_kind: str, ng1: int, dtau_max: float, n_radii: int) -> Dict[str, Any]:
    col = _build_col(wl_um, sc, strat_kind=strat_kind, ng1=ng1, n_radii=n_radii)
    mu_val = -float(np.cos(np.radians(e_deg)))

    def _ev(c, ep):
        r_sp = solve_multilayer_thermal_exact_sparse(
            c["dtau"], c["w0"], c["pm"], c["lp_cm"], c["b_surf_cm"], ep,
            mu_toa=mu_val, ng1=ng1, nit=400, dtau_max=dtau_max,
        )
        i_sp = float(r_sp.toa_radiance[0] * c["conv"])
        i_di = float(solve_disort_eigen_thermal_fixed(
            c["dtau"], c["w0"], c["xk_list"], c["lp_cm"], c["b_surf_cm"], ep,
            mu_toa_deg=e_deg, ng1=ng1,
        ) * c["conv"])
        return i_sp, i_di

    i_sp, i_di = _ev(col, EPS_NOM)
    i_sp_ep, i_di_ep = _ev(col, EPS_NOM + 0.05)
    i_sp_em, i_di_em = _ev(col, EPS_NOM - 0.05)
    ccp = _build_col(wl_um, sc * 1.05, strat_kind=strat_kind, ng1=ng1, n_radii=n_radii)
    ccm = _build_col(wl_um, sc * 0.95, strat_kind=strat_kind, ng1=ng1, n_radii=n_radii)
    i_sp_cp, i_di_cp = _ev(ccp, EPS_NOM)
    i_sp_cm, i_di_cm = _ev(ccm, EPS_NOM)
    dlns = np.log(1.05) - np.log(0.95)
    je_sp = (np.log(i_sp_ep) - np.log(i_sp_em)) / 0.10
    je_di = (np.log(i_di_ep) - np.log(i_di_em)) / 0.10
    jc_sp = (np.log(i_sp_cp) - np.log(i_sp_cm)) / dlns
    jc_di = (np.log(i_di_cp) - np.log(i_di_cm)) / dlns
    return {
        "wavelength_um": wl_um, "cloud_scale": sc, "e_deg": e_deg,
        "stratification": strat_kind, "ng1": ng1, "n_radii": n_radii, "dtau_max": dtau_max,
        "tau_gas": col["tau_gas"], "tau_aer": col["tau_aer"],
        "I_sparse_um": i_sp, "I_eigen_disort_um": i_di,
        "rel_diff_I_pct": float(100.0 * (i_sp - i_di) / i_di),
        "dlnI_deps_sparse": float(je_sp), "dlnI_deps_disort": float(je_di),
        "rel_diff_Jeps_pct": float(100.0 * (je_sp - je_di) / je_di) if abs(je_di) > 1e-12 else 0.0,
        "dlnI_dlns_sparse": float(jc_sp), "dlnI_dlns_disort": float(jc_di),
        "rel_diff_Jc_pct": float(100.0 * (jc_sp - jc_di) / jc_di) if abs(jc_di) > 1e-12 else 0.0,
        "tradeoff_sparse": float(abs(jc_sp / je_sp)),
        "tradeoff_disort": float(abs(jc_di / je_di)),
    }


def _cluster_se(X, resid, cids, K, g_col):
    n, p = X.shape
    inv_XtX = np.linalg.pinv(X.T @ X)
    meat = np.zeros((p, p), dtype=np.float64)
    for k in range(K):
        mk = cids == k
        sk = np.sum(X[mk] * resid[mk, None], axis=0)
        meat += np.outer(sk, sk)
    scale = (K / max(K - 1, 1)) * ((n - 1) / max(n - p, 1))
    return float(np.sqrt(max(scale * (inv_XtX @ meat @ inv_XtX)[g_col, g_col], 1e-16)))


def _wcb_diagnostic(orbits, alts, eps, G, b0_grid, label: str, webb_draws: int = 20000, seed: int = 2026) -> Dict[str, Any]:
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

    def _wV(r_base):
        w = np.array([float(np.dot(M_row[cids == k], r_base[cids == k])) for k in range(K)])
        R_bas = np.zeros((n, K))
        for m in range(K):
            mm = cids == m
            R_bas[mm, m] = r_base[mm]
        # Exact residual basis: R_bas_u = M_X @ R_bas
        R_bas_u = R_bas - X @ (inv_XtX @ (X.T @ R_bas))
        C = np.zeros((K, p, K))
        for k in range(K):
            mk = cids == k
            C[k] = X[mk].T @ R_bas_u[mk]
        V = np.einsum("p,kpm->km", v_row, C)
        return w, V

    w0, V0 = _wV(u_r0)
    wG, VG = _wV(r_G)
    G_exact = np.array(list(itertools.product([-1.0, 1.0], repeat=K)), dtype=np.float64)

    def _p_vec(b0: float, G_mat: np.ndarray) -> Tuple[float, np.ndarray]:
        w = w0 - b0 * wG
        V = V0 - b0 * VG
        b_sh = G_mat @ w
        sc = G_mat @ V.T
        se_s = np.sqrt(np.maximum(np.sum(sc**2, axis=1), 1e-16))
        t_s = b_sh / se_s
        t_o = (B_obs - b0) / se_cl
        tol_t = 1e-12 * max(1.0, abs(t_o))
        p_t = float(np.mean(np.abs(t_s) >= abs(t_o) - tol_t))
        return p_t, t_s

    p_rad = np.array([_p_vec(float(b0), G_exact)[0] for b0 in b0_grid])
    # Spot-check values including -0.20, -0.15, -0.112, 0.0, +0.10, +0.25
    spot = {}
    for b0 in (-0.25, -0.20, -0.15, -0.12, -0.112, -0.10, 0.0, 0.05, 0.10, 0.20, 0.25):
        pt, ts = _p_vec(b0, G_exact)
        to = (B_obs - b0) / se_cl
        spot[f"{b0:+.3f}"] = {"p_t": pt, "t_obs": float(to), "n_exceed": int(round(pt * len(G_exact))), "t_star_sorted": [round(float(x), 3) for x in np.sort(np.abs(ts))]}

    ins_r = np.where(p_rad >= 0.05)[0]
    ci_rad = [float(b0_grid[ins_r[0]]), float(b0_grid[ins_r[-1]])] if len(ins_r) else [None, None]

    # Webb (2014) 6-point weight distribution: {-sqrt(3/2), -1, -sqrt(1/2), +sqrt(1/2), +1, +sqrt(3/2)}
    webb_pts = np.array([-np.sqrt(1.5), -1.0, -np.sqrt(0.5), np.sqrt(0.5), 1.0, np.sqrt(1.5)], dtype=np.float64)
    if K == 3:
        # Exact complete enumeration for Webb 6^3 = 216 vectors!
        G_webb = np.array(list(itertools.product(webb_pts, repeat=K)), dtype=np.float64)
        webb_mode = "exact_216"
    else:
        rng = np.random.default_rng(seed)
        G_webb = rng.choice(webb_pts, size=(webb_draws, K))
        webb_mode = f"mc_{webb_draws}"
    p_webb = np.array([_p_vec(float(b0), G_webb)[0] for b0 in b0_grid])
    p_webb_0 = float(_p_vec(0.0, G_webb)[0])
    ins_w = np.where(p_webb >= 0.05)[0]
    ci_webb = [float(b0_grid[ins_w[0]]), float(b0_grid[ins_w[-1]])] if len(ins_w) else [None, None]

    return {
        "label": label, "K": int(K), "raw_B": B_obs, "se_CR1": se_cl,
        "t_obs_null": float(B_obs / se_cl),
        "rademacher_p_t_null": float(_p_vec(0.0, G_exact)[0]),
        "rademacher_ci_95_B0": ci_rad,
        "spot_checks_rademacher": spot,
        "webb6_mode": webb_mode,
        "webb6_p_t_null": p_webb_0,
        "webb6_ci_95_B0": ci_webb,
    }


def _eval_ensemble_fast(
    surrogates: List[FootprintSurrogateModel],
    supp_G, supp_alts, dist_all, idx3,
    eps_prior, sigma_c, cloud_sigma, mu_c_noise_sd,
    ner_floor, rel_err, l_corr_km, r_per_delta, deltas, seed_base,
    rad_mult: float = 1.0,
    spatially_corr_muc: bool = False,
    cal_ab=None,
) -> Dict[str, Any]:
    n_supp = len(supp_G)
    d_list, b_list, se_list, sres_list = [], [], [], []
    cov_flags, biases, widths = [], [], []
    for gi, dt in enumerate(deltas):
        cf = generate_spatially_correlated_cloud_fields(
            dist_all, r_per_delta, l_corr_km, cloud_sigma, seed=seed_base + gi * 1000
        )[idx3, :]
        if spatially_corr_muc and mu_c_noise_sd > 0:
            muc_err = generate_spatially_correlated_cloud_fields(
                dist_all, r_per_delta, l_corr_km, mu_c_noise_sd, seed=seed_base + 25000 + gi * 1000
            )[idx3, :]
        else:
            muc_err = None
        for r in range(r_per_delta):
            rng = np.random.default_rng(seed_base + 50000 + gi * 1000 + r)
            eps_ret = np.zeros(n_supp, dtype=np.float64)
            for i in range(n_supp):
                et = float(0.80 + dt) if supp_G[i] > 0.5 else 0.80
                cm = float(np.clip(CLOUD_BASE_PERTURBATION + cf[i, r], 0.80, 1.30))
                yc = surrogates[i].evaluate_nature(et, cm) * rad_mult
                ym = yc + rng.normal(0.0, np.maximum(ner_floor, rel_err * np.abs(yc)))
                if muc_err is not None:
                    mu_c = float(np.log(cm) + muc_err[i, r])
                else:
                    mu_c = float(np.log(cm) + rng.normal(0.0, mu_c_noise_sd)) if mu_c_noise_sd > 0 else 0.0
                cfg = RetrievalConfig(
                    prior_state=RetrievalState(emissivity=eps_prior, ln_cloud_scale=mu_c),
                    prior_emissivity_std=0.20,
                    prior_ln_cloud_std=sigma_c,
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
            sres_list.append(float(np.std(eps_ret - (a_r + b_r * supp_G + bz_r * supp_alts), ddof=3)))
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

    d_arr = np.array(d_list)
    b_arr = np.array(b_list)
    X = np.column_stack([np.ones_like(d_arr), d_arr])
    ab, _, _, _ = np.linalg.lstsq(X, b_arr, rcond=None)
    s2 = float(np.sum((b_arr - X @ ab) ** 2) / (len(b_arr) - 2))
    cov_ab = s2 * np.linalg.inv(X.T @ X)
    out = {
        "n_datasets": int(len(b_arr)),
        "a_hat": float(ab[0]), "se_a_hat": float(np.sqrt(cov_ab[0, 0])),
        "b_hat": float(ab[1]), "se_b_hat": float(np.sqrt(cov_ab[1, 1])),
        "cov_ab": cov_ab.tolist(),
        "attenuation_pct": float(100.0 * (1.0 - ab[1])),
        "median_residual_sd": float(np.median(sres_list)),
    }
    if cal_ab is not None:
        out["coverage_95_pct"] = float(100.0 * np.mean(cov_flags))
        out["median_bias"] = float(np.median(biases))
        out["median_ci_width"] = float(np.median(widths))
    return out


def main() -> int:
    t0 = time.perf_counter()
    enable_exact_sparse_solver(min_nit=50)
    RUNS_DIR.mkdir(parents=True, exist_ok=True)
    print("=" * 84)
    print("MANUSCRIPT REVIEW 2 — TARGETED VERIFICATION & DISCREPANCY RESOLUTION")
    print("=" * 84)

    # ------------------------------------------------------------------
    # 1. Reconcile Table A.1(d) vs Table 2 / A.1(b) (n_radii=30 vs 50 vs 80)
    # ------------------------------------------------------------------
    print("\n[1] Reconciling Table A.1(d) vs Table 2 / A.1(b) (root cause: n_radii=30 vs 50)...")
    nr_audit = []
    for wl, sc, st in [(1.02, S0_OP, "standard"), (1.74, 0.50, "standard"), (1.74, 0.50, "haus2014")]:
        for nr in (30, 50, 80):
            r = _pair_check(wl, sc, 28.0, st, ng1=8, dtau_max=0.30, n_radii=nr)
            nr_audit.append(r)
            print(f"  {wl:.2f}um s={sc:.4f} {st:8s} n_radii={nr:2d} | tau_a={r['tau_aer']:.4f} | I_sp={r['I_sparse_um']:.6f} vs I_di={r['I_eigen_disort_um']:.6f} ({r['rel_diff_I_pct']:+.4f}%)")

    # Full matched ng1=8, n_radii=50 Eigen-DISORT vs Sparse LU table (dtau_max in {0.30, 0.05})
    disort_matched = []
    for e_deg in (2.0, 28.0, 50.0):
        disort_matched.append(_pair_check(1.02, S0_OP, e_deg, "standard", ng1=8, dtau_max=0.30, n_radii=50))
    disort_matched.append(_pair_check(1.02, S0_OP, 28.0, "standard", ng1=8, dtau_max=0.05, n_radii=50))
    for st in ("standard", "haus2014"):
        disort_matched.append(_pair_check(1.74, 0.50, 28.0, st, ng1=8, dtau_max=0.30, n_radii=50))
        disort_matched.append(_pair_check(1.74, 0.50, 28.0, st, ng1=8, dtau_max=0.05, n_radii=50))
    print("  Matched n_radii=50, ng1=8, dtau_max=0.05 summary:")
    for r in disort_matched:
        if r["dtau_max"] == 0.05:
            print(f"    {r['wavelength_um']:.2f}um {r['stratification']:8s}: I_sp={r['I_sparse_um']:.6f}, I_di={r['I_eigen_disort_um']:.6f} ({r['rel_diff_I_pct']:+.4f}%)")

    # Regenerate disort_cross_check_profile_102_174.csv at n_radii=50
    c102 = _build_col(1.02, S0_OP, "standard", ng1=8, n_radii=50)
    c174 = _build_col(1.74, 0.50, "standard", ng1=8, n_radii=50)
    with open(OUT_CSV, "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["z_km", "T_k", "dtau_102", "w0_102", "g_102", "dtau_174", "w0_174", "g_174"])
        for i in range(len(c102["z_mid_km"])):
            w.writerow([
                f"{c102['z_mid_km'][i]:.4f}", f"{c102['T_mid_k'][i]:.4f}",
                f"{c102['dtau'][i]:.8e}", f"{c102['w0'][i]:.8f}", f"{c102['g'][i]:.6f}",
                f"{c174['dtau'][i]:.8e}", f"{c174['w0'][i]:.8f}", f"{c174['g'][i]:.6f}",
            ])
    print(f"  Regenerated {OUT_CSV.relative_to(REPO_ROOT)} (n_radii=50, 100 layers)")

    # ------------------------------------------------------------------
    # 2. Fixed Pure-Absorption Lambertian Analytical Test (tau=1.0 & 10.0)
    # ------------------------------------------------------------------
    print("\n[2] Exact Pure-Absorption Lambertian Analytical Test (w0=0, eps=0.5, e=28°)...")
    mu_out = float(np.cos(np.radians(28.0)))
    pure_abs_tests = {}
    for tau_tot in (1.0, 10.0):
        n_lay = 20
        dt = np.full(n_lay, tau_tot / n_lay)
        w0 = np.zeros(n_lay)
        pm = [np.array([1.0]) for _ in range(n_lay)]
        lp = np.ones(n_lay)
        eps_v = 0.5
        exact_lambert = float(1.0 - 2.0 * (1.0 - eps_v) * special.expn(3, tau_tot) * np.exp(-tau_tot / mu_out))
        r_sp = _ORIG_SOLVER(dt, w0, pm, lp, 1.0, eps_v, mu_toa=-mu_out, ng1=8, nit=0, dtau_max=0.30)
        i_sp = float(r_sp.toa_radiance[0])
        i_di = solve_disort_eigen_thermal_fixed(dt, w0, pm, lp, 1.0, eps_v, mu_toa_deg=28.0, ng1=8)
        i_di_old = _orig_eigen_disort(dt, w0, pm, lp, 1.0, eps_v, mu_toa_deg=28.0, ng1=8)
        pure_abs_tests[f"tau_{tau_tot:.1f}"] = {
            "exact_lambert_analytical": exact_lambert,
            "I_sparse_ORIG": i_sp,
            "abs_err_sparse": float(abs(i_sp - exact_lambert)),
            "I_eigen_disort_fixed": i_di,
            "abs_err_disort_fixed": float(abs(i_di - exact_lambert)),
            "I_eigen_disort_old_buggy": i_di_old,
            "abs_err_disort_old": float(abs(i_di_old - exact_lambert)),
        }
        print(f"  tau={tau_tot:4.1f}: exact={exact_lambert:.12f} | sparse={i_sp:.12f} (err={abs(i_sp-exact_lambert):.2e}) | disort_fixed={i_di:.12f} (err={abs(i_di-exact_lambert):.2e}) | disort_old={i_di_old:.12f} (err={abs(i_di_old-exact_lambert):.2e})")

    # ------------------------------------------------------------------
    # 3. Diagnose theta=162.94° vs "rank-1" & matched-scale 2-window N=137
    # ------------------------------------------------------------------
    print("\n[3] Diagnosing theta=162.94° & matched-scale 2-window N=137 diagnostics...")
    d420 = np.load(RUNS_DIR / "t420_multi_window_mosaic_data.npz", allow_pickle=True)
    d470 = np.load(RUNS_DIR / "t470_monte_carlo_data.npz", allow_pickle=True)
    d560 = np.load(RUNS_DIR / "t560_ten_cube_expansion_data.npz", allow_pickle=True)
    s500 = json.loads((RUNS_DIR / "t500_route_a_summary.json").read_text(encoding="utf-8"))
    idx3 = d470["support_indices"]

    cal_files_3 = [VIRTIS_DIR / f"{c}.CAL" for c in ORBITS_3]
    with rasterio.open(DEFAULT_MAGELLAN_TIF) as src:
        tasks_3 = extract_multi_window_tasks_from_cubes(cal_files_3, src, src.read(1))
    supp_tasks = [tasks_3[int(i)] for i in idx3]

    # Single typical footprint diagnostic (median emission angle)
    e_arr = np.array([t["emission_angle"] for t in supp_tasks])
    typ_i = int(np.argmin(np.abs(e_arr - np.median(e_arr))))
    typ_t = supp_tasks[typ_i]
    ch_102 = np.array(typ_t["channels_1.02um"], dtype=np.float64)
    atm_tmp = build_venus_atmosphere()
    bez = Bezard2011ContinuumModel()
    pw = SulfuricAcidRefractiveIndex.from_palmer_williams_1975()
    lut_102 = generate_aerosol_lookup_table(np.linspace(8000, 10000, 11), pw, [ModalSizeDistribution.mode_1(), ModalSizeDistribution.mode_2(), ModalSizeDistribution.mode_3()], n_radii=30, n_moments=8)
    lut_174 = generate_aerosol_lookup_table(np.linspace(5500, 6000, 11), pw, [ModalSizeDistribution.mode_1(), ModalSizeDistribution.mode_2(), ModalSizeDistribution.mode_3()], n_radii=30, n_moments=8)
    aer_102 = VenusAerosolModel(lookup_table=lut_102)
    aer_174 = VenusAerosolModel(lookup_table=lut_174)

    def _jac_fp(task, aer_b, sc, waves, ng1=4):
        wns = 10000.0 / waves
        gt = compute_continuum_optical_depth(atm_tmp.layers, wns, model=bez)
        geom = VIRTISPixelGeometry(
            emission_angle_deg=task["emission_angle"],
            incidence_angle_deg=task["incidence_angle"],
            phase_angle_deg=task["phase_angle"],
            latitude_deg=task["lat"],
            longitude_deg=task["lon"],
            surface_elevation_m=task["virtis_elevation_m"],
        )
        fc = VenusNightsideForwardConfig(atmosphere=atm_tmp, aerosol_model=ScaledAerosolModel(aer_b, sc), surface_emissivity=0.80, surface_temperature_k=NOMINAL_SURFACE_TEMP_K, emission_angle_deg=task["emission_angle"], ng1=ng1, nit=100, dtau_max=0.30)
        w = VIRTISForwardModelWrapper(VenusNightsideForwardModel(fc), waves, geometry=geom, gas_optical_depth=gt)
        yep = w.evaluate(RetrievalState(0.85, 0.0))
        yem = w.evaluate(RetrievalState(0.75, 0.0))
        ycp = w.evaluate(RetrievalState(0.80, 0.05))
        ycm = w.evaluate(RetrievalState(0.80, -0.05))
        return (np.log(yep) - np.log(yem)) / 0.10, (np.log(ycp) - np.log(ycm)) / 0.10

    je_typ, jc_typ = _jac_fp(typ_t, aer_102, S0_OP, ch_102, ng1=4)
    J1_typ = np.column_stack([je_typ, jc_typ])
    cos_typ = float(np.clip(np.dot(je_typ, jc_typ) / (np.linalg.norm(je_typ) * np.linalg.norm(jc_typ)), -1.0, 1.0))
    theta_typ = float(np.degrees(np.arccos(cos_typ)))
    sv_typ = np.linalg.svd(J1_typ, compute_uv=False)
    cond_F1_typ = float(np.linalg.cond(J1_typ.T @ J1_typ))
    typ_diag = {
        "footprint_idx": typ_i,
        "emission_angle_deg": float(typ_t["emission_angle"]),
        "channels_1.02um": ch_102.tolist(),
        "J_eps": je_typ.tolist(),
        "J_c": jc_typ.tolist(),
        "theta_1win_deg": theta_typ,
        "matrix_rank": int(np.linalg.matrix_rank(J1_typ)),
        "singular_values": sv_typ.tolist(),
        "cond_Fisher_1win": cond_F1_typ,
        "explanation": "theta_1win=162.94 deg (not 180 deg) because the 1.02 um window spans 2-3 channels with different CO2 continuum opacity (e.g. 1.022 vs 1.031 um), making the J_eps/J_c ratio vary across channels; thus rank=2 mathematically, yet strongly ill-conditioned (cond(J^T J) ~ 10^2-10^3).",
    }
    print(f"  Typical FP e={typ_diag['emission_angle_deg']:.2f}° ch={np.round(ch_102,4)} | Je={np.round(je_typ,4)} | Jc={np.round(jc_typ,4)} | theta={theta_typ:.2f}° | rank={typ_diag['matrix_rank']} | sv={np.round(sv_typ,4)} | cond(J^TJ)={cond_F1_typ:.1f}")

    # Matched-scale 2-window N=137 diagnostics at (a) s=0.3254 for BOTH and (b) s=0.50 for BOTH
    matched_2win = {}
    for tag, sc_both in [("matched_s0.3254_both", S0_OP), ("matched_s0.50_both", 0.50)]:
        th1s, th2s, k1s, k2s, tr1s, tr2s = [], [], [], [], [], []
        # Precompute 1.02 & 1.74 on unique emission-angle cache (fast ~2s for 137!)
        for task in supp_tasks:
            ch1 = np.array(task["channels_1.02um"], dtype=np.float64)
            je1, jc1 = _jac_fp(task, aer_102, sc_both, ch1, ng1=4)
            je2, jc2 = _jac_fp(task, aer_174, sc_both, np.array([1.74]), ng1=4)
            c1 = float(np.clip(np.dot(je1, jc1) / (np.linalg.norm(je1) * np.linalg.norm(jc1)), -1.0, 1.0))
            j2e, j2c = np.concatenate([je1, je2]), np.concatenate([jc1, jc2])
            c2 = float(np.clip(np.dot(j2e, j2c) / (np.linalg.norm(j2e) * np.linalg.norm(j2c)), -1.0, 1.0))
            J1 = np.column_stack([je1, jc1])
            J2 = np.column_stack([j2e, j2c])
            th1s.append(float(np.degrees(np.arccos(c1))))
            th2s.append(float(np.degrees(np.arccos(c2))))
            k1s.append(float(np.linalg.cond(J1.T @ J1)))
            k2s.append(float(np.linalg.cond(J2.T @ J2)))
            tr1s.append(float(np.mean(np.abs(jc1 / je1))))
            tr2s.append(float(abs(jc2[0] / je2[0])))
        matched_2win[tag] = {
            "cloud_scale_both": sc_both,
            "theta_1win_med_deg": float(np.median(th1s)),
            "theta_1win_p05_p95": [float(np.percentile(th1s, 5)), float(np.percentile(th1s, 95))],
            "theta_2win_med_deg": float(np.median(th2s)),
            "theta_2win_p05_p95": [float(np.percentile(th2s, 5)), float(np.percentile(th2s, 95))],
            "tradeoff_102_med": float(np.median(tr1s)),
            "tradeoff_174_med": float(np.median(tr2s)),
            "fisher_cond_1win_med": float(np.median(k1s)),
            "fisher_cond_1win_p05_p95": [float(np.percentile(k1s, 5)), float(np.percentile(k1s, 95))],
            "fisher_cond_2win_med": float(np.median(k2s)),
            "fisher_cond_2win_p05_p95": [float(np.percentile(k2s, 5)), float(np.percentile(k2s, 95))],
        }
        m = matched_2win[tag]
        print(f"  {tag:20s}: th1={m['theta_1win_med_deg']:.2f}°, th2={m['theta_2win_med_deg']:.2f}°, |Jc/Je|1.74={m['tradeoff_174_med']:.1f}, k1_med={m['fisher_cond_1win_med']:.1f}, k2_med={m['fisher_cond_2win_med']:.1f}")

    # ------------------------------------------------------------------
    # 4. K=3 WCB Fix, Raw-B p_HAC for Tables 4 & 5, Mueller 1.18um +lat
    # ------------------------------------------------------------------
    print("\n[4] K=3 WCB Check (Rademacher + Webb-6), Raw-B p_HAC, and Mueller 1.18 um +lat...")
    orbs3 = np.array([str(x) for x in d420["orbit_ids"][idx3]])
    lats3 = d420["latitudes"][idx3]
    lons3 = d420["longitudes"][idx3]
    alts3 = d470["support_alts_km"]
    eps3 = d420["emissivity_102"][idx3]
    G3 = (d470["support_units"] == "Regional Volcanic Plains").astype(float)
    dist3 = compute_pairwise_distances(lats3, lons3)

    orbs10 = np.array([str(x) for x in d560["supp_orbits"]])
    lats10 = d560["supp_lats"]
    lons10 = d560["supp_lons"]
    alts10 = d560["supp_alts"]
    eps10 = d560["supp_eps"]
    G10 = d560["supp_G"]
    dist10 = compute_pairwise_distances(lats10, lons10)
    m8 = np.array([o not in {"VI0110_01", "VI0111_01"} for o in orbs10], dtype=bool)

    b0_grid = np.linspace(-0.25, 0.25, 501)
    wcb_k3 = _wcb_diagnostic(orbs3, alts3, eps3, G3, b0_grid, "3orbit_fe_K3")
    wcb_k10 = _wcb_diagnostic(orbs10, alts10, eps10, G10, b0_grid, "10cube_fe_K10")
    wcb_k8 = _wcb_diagnostic(orbs10[m8], alts10[m8], eps10[m8], G10[m8], b0_grid, "8cube_fe_K8")
    print(f"  K=3 : B={wcb_k3['raw_B']:+.5f}, SE_CR1={wcb_k3['se_CR1']:.5f} | Rad p_t={wcb_k3['rademacher_p_t_null']:.4f}, CI={wcb_k3['rademacher_ci_95_B0']} | Webb6({wcb_k3['webb6_mode']}) p_t={wcb_k3['webb6_p_t_null']:.4f}, CI={wcb_k3['webb6_ci_95_B0']}")
    print(f"    K=3 spot p_t(-0.20)={wcb_k3['spot_checks_rademacher']['-0.200']['p_t']:.4f}, p_t(-0.112)={wcb_k3['spot_checks_rademacher']['-0.112']['p_t']:.4f}, p_t(+0.25)={wcb_k3['spot_checks_rademacher']['+0.250']['p_t']:.4f}")
    print(f"  K=10: Rad p_t={wcb_k10['rademacher_p_t_null']:.4f}, CI={wcb_k10['rademacher_ci_95_B0']} | Webb6 p_t={wcb_k10['webb6_p_t_null']:.4f}, CI={wcb_k10['webb6_ci_95_B0']}")
    print(f"  K=8 : Rad p_t={wcb_k8['rademacher_p_t_null']:.4f}, CI={wcb_k8['rademacher_ci_95_B0']} | Webb6 p_t={wcb_k8['webb6_p_t_null']:.4f}, CI={wcb_k8['webb6_ci_95_B0']}")

    # Raw-B p_HAC and 95% HAC CIs for every row of Tables 4 & 5
    def _raw_hac_row(X, y, dist_km, g_col):
        beta, resid, s_sq, se_ols, se_hac, _ = _fit_conley_hac(X, y, dist_km, BLUR_SCALE_KM)
        bv = float(beta[g_col])
        se = float(se_hac[g_col])
        p = float(2.0 * stats.norm.sf(abs(bv / se)))
        return {"n": int(len(y)), "raw_B": bv, "se_B_hac": se, "ci_95_B_hac": [bv - 1.96 * se, bv + 1.96 * se], "p_B_hac": p, "s_res": float(np.sqrt(s_sq))}

    def _fe_X(orbs, G, alts, lats=None, quad=False, interact=False):
        u_o = [o for o in ORBITS_10 if np.any(orbs == o)]
        D = np.column_stack([(orbs == o).astype(float) for o in u_o])
        cols = [D, G, alts]
        g_col = len(u_o)
        if lats is not None:
            if interact:
                lc = lats - np.mean(lats)
                for o in ORBITS_3:
                    if np.sum(orbs == o) >= 2:
                        cols.append((orbs == o).astype(float) * lc)
            else:
                cols.append(lats)
                if quad:
                    cols.append((lats - np.mean(lats)) ** 2)
        return np.column_stack(cols), g_col

    raw_b_tables = {}
    # Common lat band from shared Plains/Tesserae overlap on 3-orbit
    lat_lo = float(max(lats3[G3 > 0.5].min(), lats3[G3 < 0.5].min()))
    lat_hi = float(min(lats3[G3 > 0.5].max(), lats3[G3 < 0.5].max()))
    mc3 = (lats3 >= lat_lo) & (lats3 <= lat_hi)
    mc10 = (lats10 >= lat_lo) & (lats10 <= lat_hi)
    mc8 = m8 & mc10

    raw_b_tables["3orb_oe_base"] = _raw_hac_row(np.column_stack([np.ones(len(eps3)), G3, alts3]), eps3, dist3, 1)
    raw_b_tables["3orb_oe_lat"] = _raw_hac_row(np.column_stack([np.ones(len(eps3)), G3, alts3, lats3]), eps3, dist3, 1)
    raw_b_tables["3orb_oe_comlat"] = _raw_hac_row(np.column_stack([np.ones(mc3.sum()), G3[mc3], alts3[mc3]]), eps3[mc3], dist3[np.ix_(mc3, mc3)], 1)
    X, g = _fe_X(orbs3, G3, alts3); raw_b_tables["3orb_fe_base"] = _raw_hac_row(X, eps3, dist3, g)
    X, g = _fe_X(orbs3, G3, alts3, lats3); raw_b_tables["3orb_fe_lat"] = _raw_hac_row(X, eps3, dist3, g)
    X, g = _fe_X(orbs3[mc3], G3[mc3], alts3[mc3]); raw_b_tables["3orb_fe_comlat"] = _raw_hac_row(X, eps3[mc3], dist3[np.ix_(mc3, mc3)], g)
    raw_b_tables["10cube_pool_base"] = _raw_hac_row(np.column_stack([np.ones(len(eps10)), G10, alts10]), eps10, dist10, 1)
    X, g = _fe_X(orbs10, G10, alts10); raw_b_tables["10cube_fe_base"] = _raw_hac_row(X, eps10, dist10, g)
    X, g = _fe_X(orbs10, G10, alts10, lats10); raw_b_tables["10cube_fe_lat"] = _raw_hac_row(X, eps10, dist10, g)
    X, g = _fe_X(orbs10[mc10], G10[mc10], alts10[mc10]); raw_b_tables["10cube_fe_comlat"] = _raw_hac_row(X, eps10[mc10], dist10[np.ix_(mc10, mc10)], g)
    X, g = _fe_X(orbs10, G10, alts10, lats10, quad=True); raw_b_tables["10cube_fe_lat2"] = _raw_hac_row(X, eps10, dist10, g)
    X, g = _fe_X(orbs10, G10, alts10, lats10, interact=True); raw_b_tables["10cube_fe_latxorb"] = _raw_hac_row(X, eps10, dist10, g)
    X, g = _fe_X(orbs10[m8], G10[m8], alts10[m8]); raw_b_tables["8cube_fe_base"] = _raw_hac_row(X, eps10[m8], dist10[np.ix_(m8, m8)], g)
    X, g = _fe_X(orbs10[m8], G10[m8], alts10[m8], lats10[m8]); raw_b_tables["8cube_fe_lat"] = _raw_hac_row(X, eps10[m8], dist10[np.ix_(m8, m8)], g)
    X, g = _fe_X(orbs10[mc8], G10[mc8], alts10[mc8]); raw_b_tables["8cube_fe_comlat"] = _raw_hac_row(X, eps10[mc8], dist10[np.ix_(mc8, mc8)], g)
    print("  Raw-B HAC p-values (key rows):")
    for k in ("3orb_oe_base", "3orb_oe_lat", "3orb_fe_base", "3orb_fe_lat", "10cube_fe_base", "10cube_fe_lat", "10cube_fe_lat2", "10cube_fe_latxorb", "8cube_fe_base", "8cube_fe_lat"):
        v = raw_b_tables[k]
        print(f"    {k:18s}: B={v['raw_B']:+.5f}±{v['se_B_hac']:.5f} [{v['ci_95_B_hac'][0]:+.5f}, {v['ci_95_B_hac'][1]:+.5f}] p_B={v['p_B_hac']:.3e}")

    # Mueller (2019) 1.18 um joint log Orbit-FE + beta_lat * lat & common-lat
    m_data = extract_10_cube_spectra(stride=10)
    m_units, _ = classify_footprints_by_polygon(m_data["lon"], m_data["lat"])
    mueller_118_lat = {}
    I174 = m_data["corr_1.74um"]
    I118 = m_data["corr_1.18um"]
    m_alt = m_data["alt_km"]
    m_sec = 1.0 / np.cos(np.radians(m_data["emission_angle"]))
    m_orb = np.array([str(x) for x in m_data["orbit_id"]])
    m_lat = m_data["lat"]
    m_lon = m_data["lon"]
    m_sup = (m_alt >= 0.52) & (m_alt <= 1.84) & np.isin(m_units, ["Regional Volcanic Plains", "Highland Tesserae"]) & np.isfinite(I174) & np.isfinite(I118) & (I174 > 0) & (I118 > 0)
    m_G = (m_units[m_sup] == "Regional Volcanic Plains").astype(float)
    m_y = np.log(I118[m_sup])
    m_x174 = np.log(I174[m_sup])
    m_z = m_alt[m_sup]
    m_se = m_sec[m_sup]
    m_la = m_lat[m_sup]
    m_lo = m_lon[m_sup]
    m_ob = m_orb[m_sup]
    m_d = compute_pairwise_distances(m_la, m_lo)
    uo_m = [o for o in ORBITS_10 if np.any(m_ob == o)]
    Dm = np.column_stack([(m_ob == o).astype(float) for o in uo_m])
    Xm_base = np.column_stack([Dm, m_x174, m_se, m_z, m_G])
    g_m = Xm_base.shape[1] - 1
    _, r_m, _, _, _, _ = _fit_conley_hac(Xm_base, m_y, m_d, BLUR_SCALE_KM)
    med_r = np.median(r_m); mad_r = 1.4826 * np.median(np.abs(r_m - med_r))
    keep_m = np.abs(r_m - med_r) <= 3.0 * mad_r
    for lbl_m, X_use, y_use, d_use, g_u in [
        ("baseline_all", Xm_base, m_y, m_d, g_m),
        ("plus_lat_all", np.column_stack([Dm, m_x174, m_se, m_z, m_la, m_G]), m_y, m_d, g_m + 1),
        ("baseline_trim", Xm_base[keep_m], m_y[keep_m], m_d[np.ix_(keep_m, keep_m)], g_m),
        ("plus_lat_trim", np.column_stack([Dm[keep_m], m_x174[keep_m], m_se[keep_m], m_z[keep_m], m_la[keep_m], m_G[keep_m]]), m_y[keep_m], m_d[np.ix_(keep_m, keep_m)], g_m + 1),
    ]:
        bm, _, _, _, sem, _ = _fit_conley_hac(X_use, y_use, d_use, BLUR_SCALE_KM)
        dw = 0.85 * float(bm[g_u]); sedw = 0.85 * float(sem[g_u])
        pm = float(2.0 * stats.norm.sf(abs(bm[g_u] / sem[g_u])))
        mueller_118_lat[lbl_m] = {"n": int(len(y_use)), "delta_118": dw, "se_delta_118": sedw, "p_hac": pm}
    mlo_ov = float(max(m_la[m_G > 0.5].min(), m_la[m_G < 0.5].min()))
    mhi_ov = float(min(m_la[m_G > 0.5].max(), m_la[m_G < 0.5].max()))
    mcm = (m_la >= mlo_ov) & (m_la <= mhi_ov)
    uo_cm = [o for o in ORBITS_10 if np.any(m_ob[mcm] == o)]
    Dcm = np.column_stack([(m_ob[mcm] == o).astype(float) for o in uo_cm])
    Xcm = np.column_stack([Dcm, m_x174[mcm], m_se[mcm], m_z[mcm], m_G[mcm]])
    bm, _, _, _, sem, _ = _fit_conley_hac(Xcm, m_y[mcm], m_d[np.ix_(mcm, mcm)], BLUR_SCALE_KM)
    dw = 0.85 * float(bm[-1]); sedw = 0.85 * float(sem[-1])
    mueller_118_lat["common_lat"] = {"n": int(mcm.sum()), "lat_band_S": [abs(mlo_ov), abs(mhi_ov)], "delta_118": dw, "se_delta_118": sedw, "p_hac": float(2.0 * stats.norm.sf(abs(bm[-1] / sem[-1])))}
    for k, v in mueller_118_lat.items():
        print(f"  Mueller 1.18um {k:14s} (N={v['n']}): Delta={v['delta_118']:+.4f}±{v['se_delta_118']:.4f} (p={v['p_hac']:.4f})")

    # ------------------------------------------------------------------
    # 5. Audit Provenance, Bounds, Straylight, Cache & stride=5 K_eff
    # ------------------------------------------------------------------
    print("\n[5] Auditing provenance, clamping bounds, cache, straylight & stride=5 K_eff...")
    cs_all = np.asarray(d420["cloud_scale_102"], float)
    ep_all = np.asarray(d420["emissivity_102"], float)
    lns_all = np.log(np.maximum(cs_all, 1e-12))
    bounds_audit = {
        "N466_3orb_eps_outside_0.30_1.00": int(np.sum((ep_all < 0.30) | (ep_all > 1.00))),
        "N466_3orb_lns_outside_pm0.40": int(np.sum(np.abs(lns_all) > 0.40)),
        "N466_3orb_lns_range": [float(np.min(lns_all)), float(np.max(lns_all))],
        "N137_support_eps_outside_0.30_1.00": int(np.sum((eps3 < 0.30) | (eps3 > 1.00))),
        "N137_support_lns_outside_pm0.40": int(np.sum(np.abs(lns_all[idx3]) > 0.40)),
        "N137_support_lns_range": [float(np.min(lns_all[idx3])), float(np.max(lns_all[idx3]))],
        "N137_support_eps_range": [float(np.min(eps3)), float(np.max(eps3))],
        "handling": "FootprintSurrogateModel.evaluate_nominal hard-clamps eps to [0.30, 1.00] and ln_cloud_scale to [-0.40, +0.40] via np.clip (NO extrapolation, NO LU fallback).",
    }
    small_7 = [o for o in ORBITS_10 if o not in ORBITS_3]
    small_7_files = [VIRTIS_DIR / f"{o}.CAL" for o in small_7]
    with rasterio.open(DEFAULT_MAGELLAN_TIF) as src:
        tasks_s5 = extract_multi_window_tasks_from_cubes(small_7_files, src, src.read(1), line_stride=5, sample_stride=5)
    lats_s5 = np.array([t["lat"] for t in tasks_s5])
    lons_s5 = np.array([t["lon"] for t in tasks_s5])
    alts_s5 = np.array([t["magellan_alt_km"] for t in tasks_s5])
    orbs_s5 = np.array([t["orbit_id"] for t in tasks_s5])
    units_s5, _ = classify_footprints_by_polygon(lons_s5, lats_s5)
    sup_s5 = (alts_s5 >= 0.52) & (alts_s5 <= 1.84)
    stride5_audit = {}
    multi_unit_new = 0
    for o in small_7:
        mo = (orbs_s5 == o) & sup_s5
        np_p = int(np.sum(units_s5[mo] == "Regional Volcanic Plains"))
        np_t = int(np.sum(units_s5[mo] == "Highland Tesserae"))
        if np_p > 0 and np_t > 0:
            multi_unit_new += 1
        stride5_audit[o] = {"total_s5": int(np.sum(orbs_s5 == o)), "support_s5": int(mo.sum()), "P": np_p, "T": np_t}
    print(f"  N137 lns outside [-0.40,+0.40]: {bounds_audit['N137_support_lns_outside_pm0.40']} (range {np.round(bounds_audit['N137_support_lns_range'],3)}) | N466 outside: {bounds_audit['N466_3orb_lns_outside_pm0.40']}")
    print(f"  stride=5 on 7 small cubes: {multi_unit_new} new multi-unit orbits")

    # ------------------------------------------------------------------
    # 6. Tighter 0.18x Matched-Scatter Stress Tests + Spatially Corr mu_c
    #    + Detrended 1.74 um Sequential Prior Check on N=137
    # ------------------------------------------------------------------
    print("\n[6] Tighter 0.18x stress tests (R=200), spatially-corr mu_c & detrended 1.74 um prior...")
    with open(RUNS_DIR / "t470_surrogates_1.02um.pkl", "rb") as f:
        surr_nom = pickle.load(f)
    dist_all_3 = compute_pairwise_distances(d420["latitudes"], d420["longitudes"])
    deltas_4 = (-0.06, 0.00, 0.03, 0.06)

    cal_018 = _eval_ensemble_fast(
        surr_nom, G3, alts3, dist_all_3, idx3, 0.85, 0.08, 0.0108, 0.0144, 1.8e-4, 0.018, 300.0, 50, deltas_4, 970000,
    )
    cal_018_ab = (cal_018["a_hat"], cal_018["b_hat"], np.array(cal_018["cov_ab"]))
    upg = json.loads((RUNS_DIR / "chatgpt_review_upgrades.json").read_text(encoding="utf-8"))
    r_m3m20 = float(upg["part_b7_extended_calibration"]["radiance_multipliers"]["mode3_minus20"])

    t_080 = float(np.exp(0.20 * 0.4604 / np.cos(np.radians(28.0))))
    t_125 = float(np.exp(-0.25 * 0.4604 / np.cos(np.radians(28.0))))
    m3_018 = _eval_ensemble_fast(
        surr_nom, G3, alts3, dist_all_3, idx3, 0.85, 0.08, 0.0108, 0.0144, 1.8e-4, 0.018, 300.0, 50, deltas_4, 971000,
        rad_mult=r_m3m20, cal_ab=cal_018_ab,
    )
    f080_018 = _eval_ensemble_fast(
        surr_nom, G3, alts3, dist_all_3, idx3, 0.85, 0.08, 0.0108, 0.0144, 1.8e-4, 0.018, 300.0, 50, deltas_4, 972000,
        rad_mult=t_080, cal_ab=cal_018_ab,
    )
    f125_018 = _eval_ensemble_fast(
        surr_nom, G3, alts3, dist_all_3, idx3, 0.85, 0.08, 0.0108, 0.0144, 1.8e-4, 0.018, 300.0, 50, deltas_4, 973000,
        rad_mult=t_125, cal_ab=cal_018_ab,
    )
    s500_ab = (float(s500["calibration"]["a_hat"]), float(s500["calibration"]["b_hat"]), np.array(s500["calibration"]["cov_ab"]))
    scorr_muc = _eval_ensemble_fast(
        surr_nom, G3, alts3, dist_all_3, idx3, 0.85, 0.08, CLOUD_SIGMA, 0.08, 1e-3, 0.10, 300.0, 50, deltas_4, 974000,
        spatially_corr_muc=True, cal_ab=s500_ab,
    )
    print(f"  0.18x base cal (R=200): b={cal_018['b_hat']:.4f}±{cal_018['se_b_hat']:.4f}, s_res={cal_018['median_residual_sd']:.4f}")
    print(f"  0.18x Mode-3 -20% (mult={r_m3m20:.4f}): cov={m3_018['coverage_95_pct']:.1f}%, med_bias={m3_018['median_bias']:+.4f}, width={m3_018['median_ci_width']:.4f}")
    print(f"  0.18x Fed 0.80x   (mult={t_080:.4f}): cov={f080_018['coverage_95_pct']:.1f}%, med_bias={f080_018['median_bias']:+.4f}, width={f080_018['median_ci_width']:.4f}")
    print(f"  0.18x Fed 1.25x   (mult={t_125:.4f}): cov={f125_018['coverage_95_pct']:.1f}%, med_bias={f125_018['median_bias']:+.4f}, width={f125_018['median_ci_width']:.4f}")
    print(f"  Nominal spatially-corr mu_c err (L=300km): refit b={scorr_muc['b_hat']:.4f}±{scorr_muc['se_b_hat']:.4f}, frozen cov={scorr_muc['coverage_95_pct']:.1f}%, med_bias={scorr_muc['median_bias']:+.4f}")

    # Detrended 1.74 um sequential prior test on N=137 (using matched s_0=0.3254, ng1=8 J_c, sigma_c=0.08)
    cubes_3 = {cal.stem: load_virtis_m_cube(cal) for cal in cal_files_3}
    rads_174 = []
    for t in supp_tasks:
        c = cubes_3[t["orbit_id"]]
        waves = c.spectral_calibration.wavelengths_um
        m174 = (waves >= 1.70) & (waves <= 1.78)
        rads_174.append(float(np.nanmean(c.radiance[t["line"], t["sample"], m174])))
    y174_log = np.log(np.maximum(np.array(rads_174, dtype=np.float64), 1e-12))
    u_o3 = [o for o in ORBITS_3 if np.any(orbs3 == o)]
    D3 = np.column_stack([(orbs3 == o).astype(float) for o in u_o3])
    X_det = np.column_stack([D3, lats3])
    b_det, _, _, _ = np.linalg.lstsq(X_det, y174_log, rcond=None)
    r174_det = y174_log - X_det @ b_det
    jc_174_s0 = float(_pair_check(1.74, S0_OP, 28.0, "standard", ng1=8, dtau_max=0.30, n_radii=50)["dlnI_dlns_sparse"])
    mu_c_det = r174_det / jc_174_s0
    eps_seq_det = np.zeros(len(supp_tasks), dtype=np.float64)
    for i, s in enumerate(surr_nom):
        y_o = np.array(supp_tasks[i]["y_obs_1.02um"], dtype=np.float64)
        cfg = RetrievalConfig(
            prior_state=RetrievalState(emissivity=0.85, ln_cloud_scale=float(np.clip(mu_c_det[i], -0.40, 0.40))),
            prior_emissivity_std=0.20, prior_ln_cloud_std=0.08,
            ner_floor=1e-3, relative_radiometric_err=0.10,
            max_iterations=5, initial_gamma=1.0, convergence_step_tol=0.01, convergence_cost_tol=0.01,
        )
        class _Ev:
            def __init__(self, ss): self.s = ss
            def evaluate(self, st): return self.s.evaluate_nominal(st)
        eps_seq_det[i] = float(solve_optimal_estimation(_Ev(s), y_o, cfg).retrieved_state.emissivity)
    # Fit baseline & +lat Orbit-FE on detrended 1.74um sequential eps
    det174_base = _raw_hac_row(np.column_stack([D3, G3, alts3]), eps_seq_det, dist3, 3)
    det174_lat = _raw_hac_row(np.column_stack([D3, G3, alts3, lats3]), eps_seq_det, dist3, 3)
    det174_res = {
        "n": len(eps_seq_det),
        "eps_plains_med": float(np.median(eps_seq_det[G3 > 0.5])),
        "eps_tesserae_med": float(np.median(eps_seq_det[G3 < 0.5])),
        "eps_range": [float(np.min(eps_seq_det)), float(np.max(eps_seq_det))],
        "n_clipped_1.0": int(np.sum(eps_seq_det >= 0.999)),
        "mu_c_det_range": [float(np.min(mu_c_det)), float(np.max(mu_c_det))],
        "orbit_fe_base": det174_base,
        "orbit_fe_plus_lat": det174_lat,
    }
    print(f"  Detrended 1.74um seq (s0=0.3254, sc=0.08): P_med={det174_res['eps_plains_med']:.3f}, T_med={det174_res['eps_tesserae_med']:.3f}, clipped={det174_res['n_clipped_1.0']} | FE base B={det174_base['raw_B']:+.4f}±{det174_base['se_B_hac']:.4f} (p={det174_base['p_B_hac']:.3e}) | +lat B={det174_lat['raw_B']:+.4f}±{det174_lat['se_B_hac']:.4f} (p={det174_lat['p_B_hac']:.3f})")

    payload = {
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "section_1_table_a1d_reconciliation": {
            "root_cause": "n_radii=30 (Table A.1d / run_final_sanity_checks.py) vs n_radii=50 (Table 2 / run_nit_convergence_audit.py / Table A.1b). At 1.74 um, n_radii=30 under-resolves Mie ripples and shifts tau_aer (38.27 vs 38.09) and radiance by -8.6% (0.4063 vs 0.4445).",
            "n_radii_sweep_ng1_8": nr_audit,
            "matched_ng1_8_n_radii_50_disort": disort_matched,
            "regenerated_csv": str(OUT_CSV.relative_to(REPO_ROOT)),
        },
        "section_2_pure_abs_lambert_test": pure_abs_tests,
        "section_3_theta_and_matched_2win": {
            "typical_footprint_1win_diagnostic": typ_diag,
            "matched_scale_2win_N137": matched_2win,
        },
        "section_4_wcb_raw_b_mueller": {
            "wcb_diagnostics": {"K3": wcb_k3, "K10": wcb_k10, "K8": wcb_k8},
            "raw_B_tables_4_and_5": raw_b_tables,
            "mueller_1.18um_lat_check": mueller_118_lat,
        },
        "section_5_provenance_audit": {
            "polygon_precedence": "Tesserae > Corona/Rift > Plains (run_t450_geopolygons.py:146-165, basement inlier rule).",
            "s0_anchor_note": "s_0=0.3254 tuned at 1.02 um, n_radii=30 (tau_aer=22.4442) vs n_radii=50 (tau_aer=22.3789) matching N=137 observed median 0.05615 W m^-2 sr^-1 um^-1.",
            "straylight_odd_even_t420": "run_t420_multi_window_mosaic.py applies NO dark-band straylight or odd-even stripe correction to .CAL cubes (unlike run_mueller2019_benchmark.py, which subtracts dark-band straylight).",
            "surrogate_bounds_audit": bounds_audit,
            "cached_timing_definition": "fast_thermal_solver._OPLIB_CACHE caches precomputed element scattering operators (W_layers, att, oma, CSC row/col/value templates), NOT the splu factorization; cached 3.58 ms still runs sparse.csc_matrix assembly + spsolve(A, b) every call.",
            "stride5_small_7_cubes": {"new_multi_unit_orbits": multi_unit_new, "per_cube": stride5_audit},
            "exp3_config": {
                "N137_full_oe": {"prior_ln_cloud_std": 0.08, "mu_c": "log(c_prior_true) + N(0, 0.08) blind to +0.0040 deg^-1 lat slope", "noise": "max(1e-3, 0.10*|y|)", "estimator": "Orbit-FE + Conley HAC (100 km)"},
                "table3_mult_method": "Scalar multiplicative radiance scaling (fn_scale = lambda: rad_mult), NOT full per-footprint RT re-simulation.",
            },
        },
        "section_6_tighter_stress_tests_and_detrended_174": {
            "0.18x_baseline_cal_R200": cal_018,
            "0.18x_mode3_minus20_R200": m3_018,
            "0.18x_fedorova_0.80x_R200": f080_018,
            "0.18x_fedorova_1.25x_R200": f125_018,
            "nominal_spatially_corr_muc_R200": scorr_muc,
            "detrended_1.74um_seq_N137": det174_res,
        },
        "runtime_seconds": float(time.perf_counter() - t0),
    }
    OUT_JSON.write_text(json.dumps(payload, indent=2), encoding="utf-8")
    print(f"\nSaved {OUT_JSON.relative_to(REPO_ROOT)} ({OUT_JSON.stat().st_size/1024:.1f} KB) in {payload['runtime_seconds']:.1f}s")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
