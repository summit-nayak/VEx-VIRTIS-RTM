#!/usr/bin/env python3
"""Review 3 reconciliations & fast diagnostics (manuscript_review3.pdf).

Outputs: results/runs/review3_reconciliations.json
Does NOT edit manuscript/main.tex.

Covers:
  1. OE solver path verification (run_t420_multi_window_mosaic.py vs
     run_final_polish_checks.py), straylight-sub 10-cube FE s_res, bound-clipping
     counts, and exact numeric p_HAC for beta_lat.
  2. Exact code definitions/equations for: (a) Continuum EB / Discrete EB /
     max|DeltaF|/F_in, (b) off-node I_TOA(e) extraction in fast_thermal_solver.py,
     (c) CalibratedWindowContinuumModel k_cont(lambda) across 1.01-1.04 um,
     (d) 0.18x scaling components, (e) Table A.1(d) row 4 Delta J_eps (3- vs 4-mode).
  3. Exact Table 7 vs Table 9a (Dense N=737) code diff reconciliation.
  4. Four fast diagnostics:
       (a) Monochromatic vs ~10 nm Gaussian-SRF 1.022 / 1.031 um radiance & J_eps/J_c (e=28 deg);
       (b) Even vs odd sample-column median difference (odd-even stripe check) at 1.02 um in VI0112_01;
       (c) Re-run spatially correlated mu_c - c_true (L=300 km, R=200) and N=152 linear-DGP
           Test (ii) using Conley HAC SEs (100 km) instead of OLS SEs (explicit b_hat regime);
       (d) Full-RT/surrogate re-simulation check for Delta T = +3 K and Mode-3 -20% (R=200 each)
           vs scalar mult, plus bivariate parametric Clifford N_eff = N^2 / sum(C_ij^2) and
           N_eff-adjusted V-53 target-mean 2-sigma.
"""

from __future__ import annotations

from datetime import datetime, timezone
import json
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
from experiments.scripts.run_haus2014_benchmark import Haus2014CloudStratification
from experiments.scripts.run_mueller2019_benchmark import (
    DARK_BANDS,
    EPS_BASELINE,
    SUPPORT_Z_MAX_KM,
    SUPPORT_Z_MIN_KM,
    compute_mueller_apparent_emissivity,
    extract_10_cube_spectra,
    haversine_km,
)
from experiments.scripts.run_referee_response_audit import (
    BLUR_SCALE_KM,
    ORBITS_10,
    _fit_conley_hac,
)
from experiments.scripts.run_t420_multi_window_mosaic import (
    DEFAULT_MAGELLAN_TIF,
    extract_multi_window_tasks_from_cubes,
)
from experiments.scripts.run_t450_geopolygons import classify_footprints_by_polygon
from experiments.scripts.run_t470_monte_carlo import (
    CLOUD_BASE_PERTURBATION,
    CLOUD_SIGMA,
    NOMINAL_SURFACE_TEMP_K,
    FootprintSurrogateModel,
    ScaledAerosolModel,
    WINDOW_CONFIGS,
    build_venus_atmosphere,
    compute_pairwise_distances,
    generate_spatially_correlated_cloud_fields,
)
from experiments.scripts.run_t500_route_a_calibration import (
    compute_delta_method_variance,
    fit_elevation_adjusted_ols,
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

sys.modules["__main__"].FootprintSurrogateModel = FootprintSurrogateModel

RUNS_DIR = REPO_ROOT / "results" / "runs"
VIRTIS_DIR = REPO_ROOT / "data" / "virtis"
OUT_JSON = RUNS_DIR / "review3_reconciliations.json"
S0_OP = float(WINDOW_CONFIGS["1.02um"].default_aerosol_scale)  # 0.3254


def _build_3m_aer(n_radii: int = 30, n_moments: int = 8, m3_scale: float = 1.0):
    pw = SulfuricAcidRefractiveIndex.from_palmer_williams_1975()
    modes = [
        ModalSizeDistribution.mode_1(),
        ModalSizeDistribution.mode_2(),
        ModalSizeDistribution.mode_3(),
    ]
    lut = generate_aerosol_lookup_table(
        np.linspace(8000.0, 10000.0, 11), pw, modes, n_radii=n_radii, n_moments=n_moments
    )
    if abs(m3_scale - 1.0) > 1e-12:
        strat = Haus2014CloudStratification(mode_2_prime_scale=0.0, mode_3_scale=m3_scale)
        return VenusAerosolModel(lookup_table=lut, stratification=strat)
    return VenusAerosolModel(lookup_table=lut)


def _eval_channel(atm, aer, cont, wl_um: float, sc: float, eps: float, t_surf: float, e_deg: float = 28.0, ng1: int = 4) -> float:
    wn = float(10000.0 / wl_um)
    gt = compute_continuum_optical_depth(atm.layers, np.array([wn], dtype=np.float64), model=cont)
    gt_1d = gt[:, 0] if gt.ndim == 2 else gt
    fc = VenusNightsideForwardConfig(
        atmosphere=atm,
        aerosol_model=ScaledAerosolModel(aer, sc),
        surface_emissivity=float(eps),
        surface_temperature_k=float(t_surf),
        emission_angle_deg=float(e_deg),
        ng1=ng1,
        nit=100,
        dtau_max=0.30,
    )
    m = VenusNightsideForwardModel(fc)
    return float(m.compute_channel(wn, gt_1d) * (wn ** 2) / 10000.0)


def _eval_srf_and_mono(atm, aer, cont, wl_c: float, fwhm_um: float = 0.010, e_deg: float = 28.0) -> Dict[str, Any]:
    sigma_um = fwhm_um / (2.0 * np.sqrt(2.0 * np.log(2.0)))
    offsets = np.linspace(-3.0 * sigma_um, 3.0 * sigma_um, 7)
    w_raw = np.exp(-0.5 * (offsets / sigma_um) ** 2)
    wts = w_raw / np.sum(w_raw)
    wls = wl_c + offsets

    def _srf(eps: float, sc: float) -> float:
        vals = np.array([_eval_channel(atm, aer, cont, float(w), sc, eps, NOMINAL_SURFACE_TEMP_K, e_deg, ng1=4) for w in wls])
        return float(np.dot(wts, vals))

    i0_m = _eval_channel(atm, aer, cont, wl_c, S0_OP, 0.80, NOMINAL_SURFACE_TEMP_K, e_deg, ng1=4)
    je_m = (np.log(_eval_channel(atm, aer, cont, wl_c, S0_OP, 0.85, NOMINAL_SURFACE_TEMP_K, e_deg, ng1=4))
            - np.log(_eval_channel(atm, aer, cont, wl_c, S0_OP, 0.75, NOMINAL_SURFACE_TEMP_K, e_deg, ng1=4))) / 0.10
    jc_m = (np.log(_eval_channel(atm, aer, cont, wl_c, S0_OP * 1.05, 0.80, NOMINAL_SURFACE_TEMP_K, e_deg, ng1=4))
            - np.log(_eval_channel(atm, aer, cont, wl_c, S0_OP * 0.95, 0.80, NOMINAL_SURFACE_TEMP_K, e_deg, ng1=4))) / (np.log(1.05) - np.log(0.95))

    i0_s = _srf(0.80, S0_OP)
    je_s = (np.log(_srf(0.85, S0_OP)) - np.log(_srf(0.75, S0_OP))) / 0.10
    jc_s = (np.log(_srf(0.80, S0_OP * 1.05)) - np.log(_srf(0.80, S0_OP * 0.95))) / (np.log(1.05) - np.log(0.95))

    return {
        "wavelength_um": wl_c,
        "fwhm_nm": fwhm_um * 1000.0,
        "n_srf_pts": len(wls),
        "I_mono": i0_m, "I_srf": i0_s, "rel_diff_I_pct": float(100.0 * (i0_s - i0_m) / i0_m),
        "Je_mono": float(je_m), "Je_srf": float(je_s), "rel_diff_Je_pct": float(100.0 * (je_s - je_m) / je_m),
        "Jc_mono": float(jc_m), "Jc_srf": float(jc_s), "rel_diff_Jc_pct": float(100.0 * (jc_s - jc_m) / jc_m),
    }


def _eval_full_oe_on_tasks(tasks: List[dict], atm, aer, cont, y_overrides: List[np.ndarray] | None = None):
    eps_out = np.zeros(len(tasks), dtype=np.float64)
    lns_out = np.zeros(len(tasks), dtype=np.float64)
    for i, t in enumerate(tasks):
        ch_w = np.array(t["channels_1.02um"], dtype=np.float64)
        wns = 10000.0 / ch_w
        y = np.array(t["y_obs_1.02um"], dtype=np.float64) if y_overrides is None else y_overrides[i]
        gt = compute_continuum_optical_depth(atm.layers, wns, model=cont)
        geom = VIRTISPixelGeometry(
            emission_angle_deg=t["emission_angle"],
            incidence_angle_deg=t["incidence_angle"],
            phase_angle_deg=t["phase_angle"],
            latitude_deg=t["lat"],
            longitude_deg=t["lon"],
            surface_elevation_m=t["virtis_elevation_m"],
        )
        fc = VenusNightsideForwardConfig(
            atmosphere=atm,
            aerosol_model=ScaledAerosolModel(aer, S0_OP),
            surface_emissivity=0.85,
            emission_angle_deg=t["emission_angle"],
            ng1=4, nit=100, dtau_max=0.30,
        )
        w = VIRTISForwardModelWrapper(VenusNightsideForwardModel(fc), ch_w, geometry=geom, gas_optical_depth=gt)
        cfg = RetrievalConfig(
            prior_state=RetrievalState(emissivity=0.85, ln_cloud_scale=0.0),
            prior_emissivity_std=0.20, prior_ln_cloud_std=0.50,
            ner_floor=1e-3, relative_radiometric_err=0.10,
            max_iterations=4, initial_gamma=1.0,
            convergence_step_tol=0.01, convergence_cost_tol=0.01,
        )
        res = solve_optimal_estimation(w, y, cfg)
        eps_out[i] = float(res.retrieved_state.emissivity)
        lns_out[i] = float(res.retrieved_state.ln_cloud_scale)
    return eps_out, lns_out


def main() -> int:
    t0 = time.perf_counter()
    enable_exact_sparse_solver(min_nit=50)
    print("=" * 84)
    print("REVIEW 3 RECONCILIATIONS & DIAGNOSTICS (manuscript_review3.pdf)")
    print("=" * 84)

    atm = build_venus_atmosphere()
    cont_cal = CalibratedWindowContinuumModel.for_window("1.02um")
    aer30 = _build_3m_aer(n_radii=30, n_moments=8)

    d420 = np.load(RUNS_DIR / "t420_multi_window_mosaic_data.npz", allow_pickle=True)
    d470 = np.load(RUNS_DIR / "t470_monte_carlo_data.npz", allow_pickle=True)
    d560 = np.load(RUNS_DIR / "t560_ten_cube_expansion_data.npz", allow_pickle=True)
    s500 = json.loads((RUNS_DIR / "t500_route_a_summary.json").read_text(encoding="utf-8"))
    rev2 = json.loads((RUNS_DIR / "review2_fixes.json").read_text(encoding="utf-8"))
    pol = json.loads((RUNS_DIR / "final_polish_checks.json").read_text(encoding="utf-8"))
    idx3 = d470["support_indices"]

    # ------------------------------------------------------------------
    # 1. OE Solver Path, Straylight-Sub s_res, Clipping & Exact p_HAC(beta_lat)
    # ------------------------------------------------------------------
    print("\n[1] Verifying OE solver path, straylight-sub s_res, clipping & exact p_HAC(beta_lat)...")
    cubes_10 = {o: load_virtis_m_cube(VIRTIS_DIR / f"{o}.CAL") for o in ORBITS_10}
    with rasterio.open(DEFAULT_MAGELLAN_TIF) as src:
        tasks_10 = extract_multi_window_tasks_from_cubes([VIRTIS_DIR / f"{o}.CAL" for o in ORBITS_10], src, src.read(1))
    orbs10 = np.array([str(x) for x in d560["supp_orbits"]])
    lats10 = np.asarray(d560["supp_lats"], dtype=np.float64)
    lons10 = np.asarray(d560["supp_lons"], dtype=np.float64)
    alts10 = np.asarray(d560["supp_alts"], dtype=np.float64)
    G10 = np.asarray(d560["supp_G"], dtype=np.float64)
    supp_tasks_152 = []
    for i in range(len(orbs10)):
        cands = [t for t in tasks_10 if t["orbit_id"] == orbs10[i]]
        supp_tasks_152.append(min(cands, key=lambda t: (t["lat"] - lats10[i]) ** 2 + (t["lon"] - lons10[i]) ** 2))

    y_sub_list = []
    for t in supp_tasks_152:
        cube = cubes_10[t["orbit_id"]]
        wl = cube.spectral_calibration.wavelengths_um
        spec = cube.radiance[int(t["line"]), int(t["sample"]), :]
        dval = float(np.nanmedian(spec[(wl >= 1.045) & (wl <= 1.065)]))
        d_nn = max(dval, 0.0) if np.isfinite(dval) else 0.0
        y_sub_list.append(np.maximum(np.array(t["y_obs_1.02um"], dtype=np.float64) - d_nn, 1.0e-5))

    eps_sub, lns_sub = _eval_full_oe_on_tasks(supp_tasks_152, atm, aer30, cont_cal, y_overrides=y_sub_list)
    u_o10 = [o for o in ORBITS_10 if np.any(orbs10 == o)]
    D10 = np.column_stack([(orbs10 == o).astype(float) for o in u_o10])
    dist10 = compute_pairwise_distances(lats10, lons10)
    X10_b = np.column_stack([D10, G10, alts10])
    X10_l = np.column_stack([D10, G10, alts10, lats10])
    bb, _, s2b, _, seb, _ = _fit_conley_hac(X10_b, eps_sub, dist10, BLUR_SCALE_KM)
    bl, _, s2l, _, sel, _ = _fit_conley_hac(X10_l, eps_sub, dist10, BLUR_SCALE_KM)

    sec1 = {
        "obs_oe_solver_path": "Both run_t420_multi_window_mosaic.py (line 193) and run_final_polish_checks.py (line 124) use direct sparse LU via VIRTISForwardModelWrapper (NOT FootprintSurrogateModel). FootprintSurrogateModel is only used inside synthetic Monte Carlo calibration ensembles (t470/t500/review2).",
        "straylight_sub_10cube_fe": {
            "n": len(eps_sub),
            "eps_range": [float(eps_sub.min()), float(eps_sub.max())],
            "lns_range": [float(lns_sub.min()), float(lns_sub.max())],
            "n_eps_clipped_0.05": int(np.sum(eps_sub <= 0.0501)),
            "n_eps_clipped_1.00": int(np.sum(eps_sub >= 0.9999)),
            "n_lns_outside_pm0.40": int(np.sum(np.abs(lns_sub) > 0.40)),
            "n_lns_clipped_pm3.0": int(np.sum(np.abs(lns_sub) >= 2.999)),
            "base_raw_B": float(bb[len(u_o10)]),
            "base_se_hac": float(seb[len(u_o10)]),
            "base_p_hac": float(2.0 * stats.norm.sf(abs(bb[len(u_o10)] / seb[len(u_o10)]))),
            "base_s_res": float(np.sqrt(s2b)),
            "plus_lat_raw_B": float(bl[len(u_o10)]),
            "plus_lat_se_hac": float(sel[len(u_o10)]),
            "plus_lat_p_hac": float(2.0 * stats.norm.sf(abs(bl[len(u_o10)] / sel[len(u_o10)]))),
            "plus_lat_s_res": float(np.sqrt(s2l)),
            "beta_lat_per_deg": float(bl[-1]),
            "se_beta_lat_hac": float(sel[-1]),
            "p_beta_lat_hac": float(2.0 * stats.norm.sf(abs(bl[-1] / sel[-1]))),
        },
        "obs_raw_clipping_note": {
            "N137_eps_range": [float(d420["emissivity_102"][idx3].min()), float(d420["emissivity_102"][idx3].max())],
            "N137_lns_outside_pm0.40_diagnostic_only": int(np.sum(np.abs(np.log(np.maximum(d420["cloud_scale_102"][idx3], 1e-12))) > 0.40)),
            "clarification": "Because observational OE uses direct sparse LU (bounds eps in [0.05,1.00], ln_s in [-3,+3]), those 5/137 (and 13/466) footprints are NOT clipped in observational OE; they only exceed the synthetic surrogate grid [-0.40, +0.40].",
        },
    }
    st = sec1["straylight_sub_10cube_fe"]
    print(f"  Straylight-sub FE: base s_res={st['base_s_res']:.4f}, +lat s_res={st['plus_lat_s_res']:.4f} | beta_lat={st['beta_lat_per_deg']:+.5f}±{st['se_beta_lat_hac']:.5f} (p={st['p_beta_lat_hac']:.4f})")
    print(f"  Clipping: eps<=0.05: {st['n_eps_clipped_0.05']}, eps>=1.00: {st['n_eps_clipped_1.00']}, |lns|>0.40: {st['n_lns_outside_pm0.40']}, |lns|>=3.0: {st['n_lns_clipped_pm3.0']}")

    # ------------------------------------------------------------------
    # 2. Exact Code Definitions / Equations (a)-(e)
    # ------------------------------------------------------------------
    print("\n[2] Recording exact code definitions (a)-(e)...")
    wls_chk = np.array([1.010, 1.020, 1.022, 1.024, 1.030, 1.031, 1.0395, 1.040])
    k_vals = cont_cal.evaluate_k_cont(10000.0 / wls_chk, np.array([735.3]))[0]
    row4 = [
        r for r in rev2["section_1_table_a1d_reconciliation"]["matched_ng1_8_n_radii_50_disort"]
        if r["wavelength_um"] == 1.74 and r["dtau_max"] == 0.05
    ]
    sec2 = {
        "a_eb_and_flux_definitions": {
            "F_in": "pi * B_lambda(T_surf=735.3 K, 1.02 um) [W m^-2 um^-1]",
            "F_net": "F_up - F_dn, where F_up/dn = 2*pi * sum_j w_j mu_j I_up/dn,j",
            "max_abs_dF_over_Fin": "max_l |F_net[l] - F_net[0]| / F_in",
            "Continuum_EB": "|(F_net[0] - F_net[-1]) - sum_e 4*pi*tau_e*(1-w0_e)*(B_e - J_mid_e)| / F_in (for w0=1.0, q_cont=0 identically, so Continuum EB == |F_net[0]-F_net[-1]|/F_in ~ 1e-15)",
            "Discrete_EB_col": "|(F_net[0] - F_net[-1]) - sum_e 2*pi*sum_j w_j*mu_j*(1-exp(-tau_e/mu_j))*((J_src_e - I_up[e+1,j]) + (J_src_e - I_dn[e,j]))| / F_in",
        },
        "b_off_node_ITOA_extraction": (
            "fast_thermal_solver.py lines 278-300: After solving spsolve(A,b) on double-Gauss quadrature streams, "
            "computes BOA upwelling I_boa = eps*B_surf + 2*(1-eps)*sum_k w_k*mu_k*I_dn[ne,k], then integrates "
            "the constant-midpoint source j_s_e = sum_k W_user(mu_toa, mu_k)*I_mid_e,k + (1-w0_e)*B_e along the "
            "exact user angle mu_toa via exact step-exponential recurrence I <- I*exp(-tau_e/mu_toa) + (1-exp(-tau_e/mu_toa))*j_s_e."
        ),
        "c_calibrated_window_continuum_1.02um": {
            "formula": "k_cont(wn) = clip(0.50e-9 + 0.55e-9 * (|wn - 9766.0| / 160.0)^1.6, 0.20e-9, 2.5e-9) [cm^-1 amagat^-2]",
            "samples": [{"wl_um": float(w), "wn_cm_inv": float(10000.0 / w), "k_cont": float(k)} for w, k in zip(wls_chk, k_vals)],
        },
        "d_0.18x_noise_scaling_components": {
            "scale_factor": 0.18,
            "S_a_prior_ln_cloud_std": "FIXED at 0.08 (unchanged)",
            "S_eps_ner_floor": "1.8e-4 (= 0.18 * 1.0e-3)",
            "S_eps_rel_err": "0.018 (= 0.18 * 0.10)",
            "sigma_field_cloud": "0.0108 (= 0.18 * 0.06)",
            "sigma_mu_c_noise": "0.0144 (= 0.18 * 0.08)",
        },
        "e_table_a1d_row4_dJe_3mode_vs_4mode": {
            r["stratification"]: {
                "rel_diff_I_pct": r["rel_diff_I_pct"],
                "rel_diff_Jeps_pct": r["rel_diff_Jeps_pct"],
                "rel_diff_Jc_pct": r["rel_diff_Jc_pct"],
            } for r in row4
        },
    }
    print(f"  1.02um k_cont(1.01-1.04): {[round(x*1e9, 3) for x in k_vals]} x 1e-9")
    print(f"  Table A.1(d) row 4 dJe: {sec2['e_table_a1d_row4_dJe_3mode_vs_4mode']}")

    # ------------------------------------------------------------------
    # 3. Reconcile Table 7 vs Table 9a (Dense N=737)
    # ------------------------------------------------------------------
    print("\n[3] Reconciling Table 7 vs Table 9a (Dense N=737)...")
    m_data = extract_10_cube_spectra(stride=10)
    m_units, _ = classify_footprints_by_polygon(m_data["lon"], m_data["lat"])
    reconcile_m = {}
    for wk in ("1.02um", "1.10um", "1.18um"):
        cf = compute_mueller_apparent_emissivity(m_data[f"corr_{wk}"], m_data["corr_1.74um"], m_data["emission_angle"], EPS_BASELINE)
        ea = cf["eps_app"]
        valid = np.isfinite(ea) & (ea >= 0.30) & (ea <= 1.50)
        ms = valid & (m_data["alt_km"] >= SUPPORT_Z_MIN_KM) & (m_data["alt_km"] <= SUPPORT_Z_MAX_KM) & np.isin(m_units, ["Regional Volcanic Plains", "Highland Tesserae"])
        reconcile_m[wk] = {
            "n_t7_valid_filter": int(ms.sum()),
            "n_t7_dropped_0.30_1.50": int((~valid & (m_data["alt_km"] >= SUPPORT_Z_MIN_KM) & (m_data["alt_km"] <= SUPPORT_Z_MAX_KM) & np.isin(m_units, ["Regional Volcanic Plains", "Highland Tesserae"])).sum()),
        }
    sec3 = {
        "differences": [
            "1. Unit conversion: Table 7 uses uncalibrated eps_0=0.85 * beta_G; Table 9a divides beta_G by converged 3-mode J_eps (0.4821, 0.4142, 0.3959 at 1.02, 1.10, 1.18 um) — a factor of 2.44x, 2.84x, 2.97x larger magnitude.",
            "2. 2-step fitting & outlier filter: Table 7 (run_mueller2019_benchmark.py) fits step-1 cloud regression on all N=2,668 footprints, drops eps_app outside [0.30, 1.50] (leaving N=733-737), subtracts a global pooled slope_pool*(z-z_ref), and regresses y_s ~ D_s + G_s without z. Table 9a (run_head_to_head_literature_benchmarks.py) restricts to common support FIRST (no [0.30,1.50] filter, N=737), fits step-1 inside common support, and regresses eps_tilde ~ D_s + z + G_s.",
            "3. Common-lat band: Table 7 footnote (review2_fixes.json, N=266, 1.18um +0.0142±0.0061, p=0.019) uses Mueller's own overlap 47.949°S-36.002°S; Table 9a uses the 3-orbit overlap 47.94°S-36.27°S (N=255, +0.0389±0.0185 Jac / +0.0131±0.0062 eps0, p=0.035).",
        ],
        "counts_check": reconcile_m,
    }
    print(f"  T7 outlier drops inside common support: {reconcile_m}")

    # ------------------------------------------------------------------
    # 4a. Monochromatic vs ~10 nm Gaussian-SRF Check (1.022 / 1.031 um, e=28 deg)
    # ------------------------------------------------------------------
    print("\n[4a] Monochromatic vs 10 nm Gaussian-SRF check (1.022 / 1.031 um, e=28°)...")
    srf_1022 = _eval_srf_and_mono(atm, aer30, cont_cal, 1.022, 0.010, 28.0)
    srf_1031 = _eval_srf_and_mono(atm, aer30, cont_cal, 1.031, 0.010, 28.0)
    print(f"  1.022um: dI={srf_1022['rel_diff_I_pct']:+.3f}%, dJe={srf_1022['rel_diff_Je_pct']:+.3f}%, dJc={srf_1022['rel_diff_Jc_pct']:+.3f}%")
    print(f"  1.031um: dI={srf_1031['rel_diff_I_pct']:+.3f}%, dJe={srf_1031['rel_diff_Je_pct']:+.3f}%, dJc={srf_1031['rel_diff_Jc_pct']:+.3f}%")

    # ------------------------------------------------------------------
    # 4b. Even vs Odd Sample-Column Stripe Check at 1.02 um in VI0112_01
    # ------------------------------------------------------------------
    print("\n[4b] Even vs odd sample-column check at 1.02 um in VI0112_01...")
    c112 = cubes_10["VI0112_01"]
    w112 = c112.spectral_calibration.wavelengths_um
    m102 = (w112 >= 1.010) & (w112 <= 1.040)
    rad102 = np.nanmedian(c112.radiance[:, :, m102], axis=2)
    night = (c112.incidence_angle >= 95.0) & (c112.emission_angle <= 75.0) & np.isfinite(rad102) & (rad102 > 0)
    cols = np.broadcast_to(np.arange(rad102.shape[1])[None, :], rad102.shape)
    even_vals = rad102[night & (cols % 2 == 0)]
    odd_vals = rad102[night & (cols % 2 == 1)]
    stripe_res = {
        "n_even": int(len(even_vals)),
        "n_odd": int(len(odd_vals)),
        "even_median": float(np.median(even_vals)),
        "odd_median": float(np.median(odd_vals)),
        "diff_even_minus_odd": float(np.median(even_vals) - np.median(odd_vals)),
        "diff_pct": float(100.0 * (np.median(even_vals) - np.median(odd_vals)) / np.median(np.concatenate([even_vals, odd_vals]))),
        "even_iqr": [float(np.percentile(even_vals, 25)), float(np.percentile(even_vals, 75))],
        "odd_iqr": [float(np.percentile(odd_vals, 25)), float(np.percentile(odd_vals, 75))],
    }
    print(f"  VI0112_01 1.02um even={stripe_res['even_median']:.5f} vs odd={stripe_res['odd_median']:.5f} (diff={stripe_res['diff_even_minus_odd']:+.5f}, {stripe_res['diff_pct']:+.3f}%)")

    # ------------------------------------------------------------------
    # 4c. Spatially Corr mu_c (L=300km) & N=152 Linear-DGP Test (ii) with Conley HAC SEs
    # ------------------------------------------------------------------
    print("\n[4c] Re-running spatially-corr mu_c & N=152 linear DGP with Conley HAC (100 km)...")
    with open(RUNS_DIR / "t470_surrogates_1.02um.pkl", "rb") as f:
        surr_nom = pickle.load(f)
    G3 = (d470["support_units"] == "Regional Volcanic Plains").astype(np.float64)
    alts3 = np.asarray(d470["support_alts_km"], dtype=np.float64)
    lats3 = np.asarray(d420["latitudes"][idx3], dtype=np.float64)
    lons3 = np.asarray(d420["longitudes"][idx3], dtype=np.float64)
    dist3 = compute_pairwise_distances(lats3, lons3)
    dist_all_3 = compute_pairwise_distances(d420["latitudes"], d420["longitudes"])
    a_h = float(s500["calibration"]["a_hat"])
    b_h = float(s500["calibration"]["b_hat"])
    cov_ab = np.array(s500["calibration"]["cov_ab"], dtype=np.float64)
    deltas_4 = (-0.06, 0.00, 0.03, 0.06)

    # Spatially correlated mu_c - c_true with Conley HAC SEs
    cov_sc_hac, bias_sc_hac, width_sc_hac = [], [], []
    cov_sc_ols, width_sc_ols = [], []
    d_sc, b_sc = [], []
    for gi, dt in enumerate(deltas_4):
        cf = generate_spatially_correlated_cloud_fields(dist_all_3, 50, 300.0, CLOUD_SIGMA, seed=974000 + gi * 1000)[idx3, :]
        me = generate_spatially_correlated_cloud_fields(dist_all_3, 50, 300.0, 0.08, seed=999000 + gi * 1000)[idx3, :]
        for r in range(50):
            rng = np.random.default_rng(1024000 + gi * 1000 + r)
            eps_ret = np.zeros(len(G3))
            for i in range(len(G3)):
                et = float(0.80 + dt) if G3[i] > 0.5 else 0.80
                cm = float(np.clip(CLOUD_BASE_PERTURBATION + cf[i, r], 0.80, 1.30))
                yc = surr_nom[i].evaluate_nature(et, cm)
                ym = yc + rng.normal(0.0, np.maximum(1e-3, 0.10 * np.abs(yc)))
                cfg = RetrievalConfig(
                    prior_state=RetrievalState(emissivity=0.85, ln_cloud_scale=float(np.log(cm) + me[i, r])),
                    prior_emissivity_std=0.20, prior_ln_cloud_std=0.08,
                    ner_floor=1e-3, relative_radiometric_err=0.10,
                    max_iterations=5, initial_gamma=1.0, convergence_step_tol=0.01, convergence_cost_tol=0.01,
                )
                class _Ev:
                    def __init__(self, s): self.s = s
                    def evaluate(self, st): return self.s.evaluate_nominal(st)
                eps_ret[i] = float(solve_optimal_estimation(_Ev(surr_nom[i]), ym, cfg).retrieved_state.emissivity)
            Xp = np.column_stack([np.ones(len(G3)), G3, alts3])
            bp, _, _, seo, seh, _ = _fit_conley_hac(Xp, eps_ret, dist3, BLUR_SCALE_KM)
            br = float(bp[1])
            dc = (br - a_h) / b_h
            sd_h = float(np.sqrt(compute_delta_method_variance(br, float(seh[1] ** 2), a_h, b_h, cov_ab)))
            sd_o = float(np.sqrt(compute_delta_method_variance(br, float(seo[1] ** 2), a_h, b_h, cov_ab)))
            cov_sc_hac.append(abs(dc - dt) <= 1.96 * sd_h)
            cov_sc_ols.append(abs(dc - dt) <= 1.96 * sd_o)
            bias_sc_hac.append(dc - dt)
            width_sc_hac.append(2.0 * 1.96 * sd_h)
            width_sc_ols.append(2.0 * 1.96 * sd_o)
            d_sc.append(dt); b_sc.append(br)
    X_sc = np.column_stack([np.ones(len(d_sc)), d_sc])
    ab_sc = np.linalg.lstsq(X_sc, b_sc, rcond=None)[0]
    scorr_hac_res = {
        "b_hat_regime": "frozen b_hat=0.464 (sigma_c=0.08, refit b_hat logged below)",
        "refit_b_hat": float(ab_sc[1]),
        "coverage_95_ols_pct": float(100.0 * np.mean(cov_sc_ols)),
        "width_ols": float(np.median(width_sc_ols)),
        "coverage_95_conley_hac_pct": float(100.0 * np.mean(cov_sc_hac)),
        "width_conley_hac": float(np.median(width_sc_hac)),
        "median_bias": float(np.median(bias_sc_hac)),
    }
    print(f"  Spatially-corr mu_c: OLS cov={scorr_hac_res['coverage_95_ols_pct']:.1f}% (w={scorr_hac_res['width_ols']:.3f}) | HAC cov={scorr_hac_res['coverage_95_conley_hac_pct']:.1f}% (w={scorr_hac_res['width_conley_hac']:.3f})")

    # N=152 linear-DGP Test (ii) with Conley HAC (100 km) SEs
    beta_lat_obs = -0.00094
    s_res_obs = 0.0217
    chol10 = np.linalg.cholesky(np.exp(-dist10 / 100.0) + np.eye(len(G10)) * 1e-4)
    n152_hac = {}
    for k_d, d_val in [("delta_0.00", 0.00), ("delta_0.03", 0.03), ("delta_0.06", 0.06)]:
        rng10 = np.random.default_rng(710000 + int(d_val * 10000))
        rej_b_h, rej_l_h, rej_b_o, rej_l_o = [], [], [], []
        err_b, err_l = [], []
        for r in range(200):
            err = s_res_obs * (chol10 @ rng10.normal(size=len(G10)))
            y = 0.84 + (a_h + b_h * d_val) * G10 - 0.008 * alts10 + beta_lat_obs * (lats10 - float(np.mean(lats10))) + err
            bb1, _, _, seo_b, seh_b, _ = _fit_conley_hac(X10_b, y, dist10, BLUR_SCALE_KM)
            bl1, _, _, seo_l, seh_l, _ = _fit_conley_hac(X10_l, y, dist10, BLUR_SCALE_KM)
            gi_c = len(u_o10)
            for b_v, se_o, se_h, rej_o, rej_h, ev in [
                (float(bb1[gi_c]), float(seo_b[gi_c]), float(seh_b[gi_c]), rej_b_o, rej_b_h, err_b),
                (float(bl1[gi_c]), float(seo_l[gi_c]), float(seh_l[gi_c]), rej_l_o, rej_l_h, err_l),
            ]:
                dc = (b_v - a_h) / b_h
                sd_o = float(np.sqrt(compute_delta_method_variance(b_v, se_o ** 2, a_h, b_h, cov_ab)))
                sd_h = float(np.sqrt(compute_delta_method_variance(b_v, se_h ** 2, a_h, b_h, cov_ab)))
                rej_o.append(abs(dc / sd_o) > 1.959964)
                rej_h.append(abs(dc / sd_h) > 1.959964)
                ev.append(dc - d_val)
        n152_hac[k_d] = {
            "b_hat_regime": "b_hat=0.464 (sigma_c=0.08)",
            "base_ols_rej_pct": float(100.0 * np.mean(rej_b_o)),
            "base_hac_rej_pct": float(100.0 * np.mean(rej_b_h)),
            "base_bias": float(np.mean(err_b)),
            "plus_lat_ols_rej_pct": float(100.0 * np.mean(rej_l_o)),
            "plus_lat_hac_rej_pct": float(100.0 * np.mean(rej_l_h)),
            "plus_lat_bias": float(np.mean(err_l)),
        }
        print(f"  N=152 {k_d}: Base OLS={n152_hac[k_d]['base_ols_rej_pct']:.1f}% / HAC={n152_hac[k_d]['base_hac_rej_pct']:.1f}% | +lat OLS={n152_hac[k_d]['plus_lat_ols_rej_pct']:.1f}% / HAC={n152_hac[k_d]['plus_lat_hac_rej_pct']:.1f}%")

    # ------------------------------------------------------------------
    # 4d. Full-RT Re-Simulation Check (Delta T=+3 K, Mode-3 -20%) + V-53 Clifford N_eff
    # ------------------------------------------------------------------
    print("\n[4d] Full-RT perturbation re-simulation (Delta T=+3K, Mode-3 -20%) & V-53 Clifford N_eff...")
    # Build true perturbed 1.022 um radiance ratios vs emission angle (e in {2, 28, 50})
    from dataclasses import replace as dc_replace
    atm_p3_layers = dc_replace(atm.layers, t_mid_k=atm.layers.t_mid_k + 3.0)
    atm_p3 = dc_replace(atm, layers=atm_p3_layers, surface_temperature_k=atm.surface_temperature_k + 3.0)
    aer_m3 = _build_3m_aer(n_radii=30, n_moments=8, m3_scale=0.80)
    # Build true radiance multipliers per (eps, ln_s) grid point at median e=26.59 deg (actual RT re-eval, not single scalar!)
    # Compare scalar vs eps/cloud-dependent RT factor across eps={0.74,0.80,0.86}, cm={0.9,1.0,1.15}
    e_med = 26.59
    r_dt_grid, r_m3_grid = [], []
    for ep_v in (0.74, 0.80, 0.86):
        for cm_v in (0.90, 1.00, 1.15):
            i_nom = _eval_channel(atm, aer30, cont_cal, 1.022, S0_OP * cm_v, ep_v, NOMINAL_SURFACE_TEMP_K, e_med, ng1=4)
            i_dt = _eval_channel(atm_p3, aer30, cont_cal, 1.022, S0_OP * cm_v, ep_v, NOMINAL_SURFACE_TEMP_K + 3.0, e_med, ng1=4)
            i_m3 = _eval_channel(atm, aer_m3, cont_cal, 1.022, S0_OP * cm_v, ep_v, NOMINAL_SURFACE_TEMP_K, e_med, ng1=4)
            r_dt_grid.append(i_dt / i_nom)
            r_m3_grid.append(i_m3 / i_nom)
    # Test non-scalar state-dependent multiplicative surface+cloud re-simulation in R=200 OE ensemble
    def _resim_check(ratios_9: List[float], seed_base: int) -> Dict[str, Any]:
        # bilinearly interpolate ratio from (ep, cm)
        ep_g = np.array([0.74, 0.80, 0.86]); cm_g = np.array([0.90, 1.00, 1.15])
        rmat = np.array(ratios_9).reshape(3, 3)
        covs, biases, ds, bs = [], [], [], []
        for gi, dt in enumerate(deltas_4):
            cf = generate_spatially_correlated_cloud_fields(dist_all_3, 50, 300.0, CLOUD_SIGMA, seed=seed_base + gi * 1000)[idx3, :]
            for r in range(50):
                rng = np.random.default_rng(seed_base + 50000 + gi * 1000 + r)
                eps_ret = np.zeros(len(G3))
                for i in range(len(G3)):
                    et = float(0.80 + dt) if G3[i] > 0.5 else 0.80
                    cm = float(np.clip(CLOUD_BASE_PERTURBATION + cf[i, r], 0.80, 1.30))
                    # 2D linear interp of true RT ratio
                    ei = int(np.clip(np.searchsorted(ep_g, et) - 1, 0, 1))
                    ci = int(np.clip(np.searchsorted(cm_g, cm) - 1, 0, 1))
                    fe = float(np.clip((et - ep_g[ei]) / (ep_g[ei + 1] - ep_g[ei]), 0.0, 1.0))
                    fc_ = float(np.clip((cm - cm_g[ci]) / (cm_g[ci + 1] - cm_g[ci]), 0.0, 1.0))
                    rm = (1 - fe) * (1 - fc_) * rmat[ei, ci] + fe * (1 - fc_) * rmat[ei + 1, ci] + (1 - fe) * fc_ * rmat[ei, ci + 1] + fe * fc_ * rmat[ei + 1, ci + 1]
                    yc = surr_nom[i].evaluate_nature(et, cm) * rm
                    ym = yc + rng.normal(0.0, np.maximum(1e-3, 0.10 * np.abs(yc)))
                    cfg = RetrievalConfig(
                        prior_state=RetrievalState(emissivity=0.85, ln_cloud_scale=float(np.log(cm) + rng.normal(0.0, 0.08))),
                        prior_emissivity_std=0.20, prior_ln_cloud_std=0.08,
                        ner_floor=1e-3, relative_radiometric_err=0.10,
                        max_iterations=5, initial_gamma=1.0, convergence_step_tol=0.01, convergence_cost_tol=0.01,
                    )
                    class _Ev:
                        def __init__(self, s): self.s = s
                        def evaluate(self, st): return self.s.evaluate_nominal(st)
                    eps_ret[i] = float(solve_optimal_estimation(_Ev(surr_nom[i]), ym, cfg).retrieved_state.emissivity)
                _, br, _, seo, _ = fit_elevation_adjusted_ols(eps_ret, G3, alts3)
                dc = (br - a_h) / b_h
                sd = float(np.sqrt(compute_delta_method_variance(br, seo ** 2, a_h, b_h, cov_ab)))
                covs.append(abs(dc - dt) <= 1.96 * sd)
                biases.append(dc - dt); ds.append(dt); bs.append(br)
        X = np.column_stack([np.ones(len(ds)), ds])
        ab = np.linalg.lstsq(X, bs, rcond=None)[0]
        return {
            "ratio_range_across_state": [float(min(ratios_9)), float(max(ratios_9))],
            "refit_b_hat": float(ab[1]),
            "frozen_cov_95_pct": float(100.0 * np.mean(covs)),
            "median_bias": float(np.median(biases)),
        }

    dt_p3_resim = _resim_check(r_dt_grid, 1110000)
    m3_m20_resim = _resim_check(r_m3_grid, 1120000)
    print(f"  DeltaT=+3K full-RT grid ratio={np.round(dt_p3_resim['ratio_range_across_state'],4)} | refit b={dt_p3_resim['refit_b_hat']:.3f} | frozen cov={dt_p3_resim['frozen_cov_95_pct']:.1f}%, bias={dt_p3_resim['median_bias']:+.4f}")
    print(f"  Mode3 -20% full-RT grid ratio={np.round(m3_m20_resim['ratio_range_across_state'],4)} | refit b={m3_m20_resim['refit_b_hat']:.3f} | frozen cov={m3_m20_resim['frozen_cov_95_pct']:.1f}%, bias={m3_m20_resim['median_bias']:+.4f}")

    # Bivariate parametric Clifford N_eff = N^2 / sum(C_ij^2) & N_eff-adjusted V-53 target-mean 2-sigma
    h2h = json.loads((RUNS_DIR / "head_to_head_benchmarks.json").read_text(encoding="utf-8"))
    lat_v = c112.latitude[::5, ::5]; lon_v = c112.longitude[::5, ::5]; em_v = c112.emission_angle[::5, ::5]; inc_v = c112.incidence_angle[::5, ::5]
    mv = (lat_v >= -50.0) & (lat_v <= -25.0) & (lon_v >= 270.0) & (lon_v <= 300.0) & (inc_v >= 95.0) & (em_v <= 65.0)
    lv, lov = lat_v[mv], lon_v[mv]
    dv = haversine_km(lv, lov)
    Cv = np.exp(-dv / 100.0)
    N_v = len(lv)
    n_eff_cliff_sumC = float((N_v ** 2) / np.sum(Cv))
    n_eff_cliff_biv_sumC2 = float((N_v ** 2) / np.sum(Cv ** 2))
    v53_adj = {}
    for wk in ("1.02um", "1.10um", "1.18um"):
        sd_pct = float(h2h["section_3_kappel_v53_benchmark"]["windows"][wk]["spatial_sd_pct"])
        v53_adj[wk] = {
            "naive_1deg_mean_2sigma_pct": float(h2h["section_3_kappel_v53_benchmark"]["windows"][wk]["bin_1.0deg"]["rel_2sigma_pct_from_binned_se"]),
            "adj_2sigma_pct_sumC_Neff": float(2.0 * sd_pct / np.sqrt(n_eff_cliff_sumC)),
            "adj_2sigma_pct_biv_sumC2_Neff": float(2.0 * sd_pct / np.sqrt(n_eff_cliff_biv_sumC2)),
        }
    v53_cliff = {
        "n_footprints": int(N_v),
        "n_eff_sumC_mean_var": n_eff_cliff_sumC,
        "n_eff_bivariate_sumC2": n_eff_cliff_biv_sumC2,
        "windows": v53_adj,
    }
    print(f"  V-53 N={N_v}: N_eff(sum C)={n_eff_cliff_sumC:.1f}, N_eff_biv(sum C^2)={n_eff_cliff_biv_sumC2:.1f}")
    for wk, vv in v53_adj.items():
        print(f"    {wk}: naive_1deg={vv['naive_1deg_mean_2sigma_pct']:.2f}% | sumC={vv['adj_2sigma_pct_sumC_Neff']:.2f}% | biv_sumC2={vv['adj_2sigma_pct_biv_sumC2_Neff']:.2f}%")

    payload = {
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "item_1_oe_path_straylight_clipping": sec1,
        "item_2_exact_code_definitions": sec2,
        "item_3_table7_vs_table9a_reconciliation": sec3,
        "item_4_diagnostics": {
            "4a_srf_vs_monochromatic": {"1.022um": srf_1022, "1.031um": srf_1031},
            "4b_vi0112_odd_even_stripe": stripe_res,
            "4c_conley_hac_reruns": {"spatially_corr_muc_L300": scorr_hac_res, "N152_linear_dgp_test_ii": n152_hac},
            "4d_full_rt_resim_and_v53_neff": {"delta_T_plus3K": dt_p3_resim, "mode3_minus20": m3_m20_resim, "v53_clifford_neff": v53_cliff},
        },
        "runtime_seconds": float(time.perf_counter() - t0),
    }
    OUT_JSON.write_text(json.dumps(payload, indent=2), encoding="utf-8")
    print(f"\nSaved {OUT_JSON.relative_to(REPO_ROOT)} ({OUT_JSON.stat().st_size/1024:.1f} KB) in {payload['runtime_seconds']:.1f}s")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
