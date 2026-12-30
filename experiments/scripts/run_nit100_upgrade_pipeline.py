#!/usr/bin/env python3
"""Converged (nit=100) 1.02 um Pipeline Upgrade: T420/T450/T470/T500/T520/T560.

Executes the complete converged multiple-scattering 1.02 um retrieval and
statistical validation pipeline on this cloud VM using the exact sparse
fixed-point solver (exact nit -> inf; 8.2e-6 vs GSIT nit=400 at cloud_scale=0.3254):

  1. 1.02 um OE retrievals across all 10 VIRTIS-M-IR cubes (514 footprints,
     including the 466 3-orbit T420 footprints) at nit=100, ng1=4, dtau_max=0.30.
  2. T450 Ivanov & Head (2011) geological polygon classification on 3-orbit data.
  3. T470 1.02 um FootprintSurrogateModel rebuild (t470_surrogates_1.02um.pkl) and
     R=100 Monte Carlo audit inside common elevation support [+0.52, +1.84] km.
  4. T500 Route A split-ensemble Calibration (R=800) & Independent Validation (R=800)
     across Delta in [-0.06, 0.00, +0.03, +0.06] and eps_base in [0.75, 0.85],
     with sequential 1.74 um cloud prior (sigma_c = 0.08) and Delta-method 95% CI.
  5. T520 Spatial HAC SE (Conley 1999, L=100 km), Moran's I, N_eff, linear vs.
     quadratic calibration check, and M=1,000,000 empirical posterior CI draws.
  6. T560 10-cube Orbit-Fixed-Effects hierarchical spatial regression applying the
     NEW nit=100 Route A (a_hat, b_hat, Cov_ab) parameters.
  7. Side-by-side comparison JSON (nit100_vs_nit2_comparison.json) and 2-panel
     figure (fig_nit100_vs_nit2_comparison.png) against frozen nit=2 results
     recorded in TASK_QUEUE.md / DECISIONS.md.

Note on sample size: The full ESA PSA EPN-TAP V3.0 cubes yield 466 3-orbit
footprints (137 common support) and 514 10-cube footprints (152 common support),
vs. 315 / 89 / 104 in the earlier local WSL2 snapshot. Both sample sizes are
reported explicitly in the comparison output.
"""

from __future__ import annotations

import argparse
from concurrent.futures import ProcessPoolExecutor
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import pickle
import sys
import time
from typing import Any, Dict, List, Tuple

os.environ.setdefault("MPLCONFIGDIR", "/tmp/matplotlib_cache")

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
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
from experiments.scripts.run_t470_monte_carlo import (
    CLOUD_BASE_PERTURBATION,
    CLOUD_CORRELATION_LENGTH_KM,
    CLOUD_SIGMA,
    CONTINUUM_ALT_SLOPE_PER_KM,
    CONTINUUM_BASE_PERTURBATION,
    LAPSE_RATE_PERTURBATION_K_PER_KM,
    NOMINAL_SURFACE_TEMP_K,
    SUPPORT_Z_MAX_KM,
    SUPPORT_Z_MIN_KM,
    FootprintSurrogateModel,
    compute_pairwise_distances,
    generate_spatially_correlated_cloud_fields,
)
from experiments.scripts.run_t500_route_a_calibration import (
    GRID_BASELINES,
    GRID_DELTAS,
    R_PER_GRID,
    SIGMA_CLOUD_PRIOR_ATM,
    compute_delta_method_variance,
    fit_elevation_adjusted_ols,
    run_sequential_inversion,
)
from experiments.scripts.run_t520_statistical_patching import compute_spatial_ess_and_moran
from venus_rt.aerosol import (
    ModalSizeDistribution,
    SulfuricAcidRefractiveIndex,
    VenusAerosolModel,
    generate_aerosol_lookup_table,
)
from venus_rt.atmosphere import build_venus_atmosphere
from venus_rt.forward import VenusNightsideForwardConfig, VenusNightsideForwardModel
from venus_rt.pds import load_virtis_m_cube
from venus_rt.pds.data_models import VIRTISPixelGeometry
from venus_rt.retrieval import (
    RetrievalConfig,
    RetrievalState,
    ScaledAerosolModel,
    VIRTISForwardModelWrapper,
    WINDOW_CONFIGS,
    solve_optimal_estimation,
)
from venus_rt.spectroscopy import CalibratedWindowContinuumModel, compute_continuum_optical_depth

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
BLUR_SCALE_KM = 100.0
NIT_TARGET = 100

# Ensure pickle compatibility with run_t470_monte_carlo
sys.modules["__main__"].FootprintSurrogateModel = FootprintSurrogateModel

# Frozen nit=2 reference values from TASK_QUEUE.md / DECISIONS.md
OLD_NIT2_REF = {
    "nit": 2,
    "n_3orbit_support": 89,
    "n_10cube_support": 104,
    "a_hat": 0.000561,
    "se_a_hat": 0.000754,
    "b_hat": 0.622065,
    "se_b_hat": 0.016756,
    "val_coverage_pct": 95.1,
    "val_median_bias": 0.00284,
    "val_median_width": 0.1338,
    "obs_3orbit_delta_corr": 0.0454,
    "obs_3orbit_se_delta_method": 0.0647,
    "obs_3orbit_ci95_delta": [-0.0814, 0.1722],
    "obs_3orbit_ci95_hac": [-0.0876, 0.1787],
    "obs_3orbit_se_b_hac": 0.0422,
    "obs_10cube_fe_delta_corr": 0.0585,
    "obs_10cube_fe_se_hac": 0.0102,
    "obs_10cube_fe_ci95_hac": [0.0386, 0.0784],
    "obs_10cube_fe_p_hac": 0.0000,
    "source": "TASK_QUEUE.md / DECISIONS.md (T500, T520, T560 frozen nit=2 runs)",
}

# Worker globals
_W_ATM = None
_W_RAW_AER = None
_W_CONT_102 = None


def _init_rt_worker(nit: int = NIT_TARGET) -> None:
    global _W_ATM, _W_RAW_AER, _W_CONT_102
    if nit >= 50:
        enable_exact_sparse_solver(min_nit=50)
    _W_ATM = build_venus_atmosphere()
    _W_CONT_102 = CalibratedWindowContinuumModel.for_window("1.02um")
    pw = SulfuricAcidRefractiveIndex.from_palmer_williams_1975()
    lut = generate_aerosol_lookup_table(
        wavenumbers_cm_inv=np.linspace(8000.0, 10000.0, 11),
        refractive_index=pw,
        modes=[
            ModalSizeDistribution.mode_1(),
            ModalSizeDistribution.mode_2(),
            ModalSizeDistribution.mode_3(),
        ],
        n_radii=30,
        n_moments=8,
    )
    _W_RAW_AER = VenusAerosolModel(lookup_table=lut)


def _oe_102_worker(task: dict) -> dict:
    ch_waves = np.array(task["channels_1.02um"], dtype=np.float64)
    ch_wns = 10000.0 / ch_waves
    y_obs = np.array(task["y_obs_1.02um"], dtype=np.float64)
    gas_tau = compute_continuum_optical_depth(_W_ATM.layers, ch_wns, model=_W_CONT_102)
    aer = ScaledAerosolModel(_W_RAW_AER, WINDOW_CONFIGS["1.02um"].default_aerosol_scale)
    geom = VIRTISPixelGeometry(
        latitude_deg=task["lat"],
        longitude_deg=task["lon"],
        incidence_angle_deg=task["incidence_angle"],
        emission_angle_deg=task["emission_angle"],
        phase_angle_deg=task["phase_angle"],
        surface_elevation_m=task["virtis_elevation_m"],
    )
    fc = VenusNightsideForwardConfig(
        atmosphere=_W_ATM,
        aerosol_model=aer,
        surface_emissivity=0.85,
        emission_angle_deg=task["emission_angle"],
        ng1=4,
        nit=NIT_TARGET,
        dtau_max=0.30,
    )
    wrapper = VIRTISForwardModelWrapper(
        VenusNightsideForwardModel(fc), ch_waves, geometry=geom, gas_optical_depth=gas_tau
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
    return {
        "orbit_id": task["orbit_id"],
        "line": int(task["line"]),
        "sample": int(task["sample"]),
        "emissivity_102": float(res.retrieved_state.emissivity),
        "emissivity_err_102": float(res.emissivity_uncertainty),
        "cloud_scale_102": float(res.retrieved_state.cloud_scale),
        "converged": bool(res.converged),
    }


def _surrogate_worker(item: Tuple[dict, str, float]) -> FootprintSurrogateModel:
    task, unit, z_km = item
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
    gas_tau_nom = compute_continuum_optical_depth(_W_ATM.layers, ch_wns, model=_W_CONT_102)
    fc_nom = VenusNightsideForwardConfig(
        atmosphere=_W_ATM,
        aerosol_model=ScaledAerosolModel(_W_RAW_AER, nom_scale),
        surface_emissivity=0.85,
        surface_temperature_k=NOMINAL_SURFACE_TEMP_K,
        emission_angle_deg=task["emission_angle"],
        ng1=4,
        nit=NIT_TARGET,
        dtau_max=0.30,
    )
    wrapper_nom = VIRTISForwardModelWrapper(
        VenusNightsideForwardModel(fc_nom), ch_waves, geometry=geom, gas_optical_depth=gas_tau_nom
    )

    t_surf_nat = NOMINAL_SURFACE_TEMP_K + LAPSE_RATE_PERTURBATION_K_PER_KM * z_km
    cont_nat = CONTINUUM_BASE_PERTURBATION + CONTINUUM_ALT_SLOPE_PER_KM * z_km
    gas_tau_nat = gas_tau_nom * cont_nat

    def nat_builder(cloud_mult: float) -> VIRTISForwardModelWrapper:
        fc_nat = VenusNightsideForwardConfig(
            atmosphere=_W_ATM,
            aerosol_model=ScaledAerosolModel(_W_RAW_AER, nom_scale * cloud_mult),
            surface_emissivity=0.80,
            surface_temperature_k=t_surf_nat,
            emission_angle_deg=task["emission_angle"],
            ng1=4,
            nit=NIT_TARGET,
            dtau_max=0.30,
        )
        return VIRTISForwardModelWrapper(
            VenusNightsideForwardModel(fc_nat), ch_waves, geometry=geom, gas_optical_depth=gas_tau_nat
        )

    return FootprintSurrogateModel(
        nominal_wrapper=wrapper_nom,
        nature_wrapper_builder=nat_builder,
        ch_waves=ch_waves,
        z_km=z_km,
        unit=unit,
    )


def _fit_conley_hac_fast(
    X: np.ndarray,
    y: np.ndarray,
    dist_km: np.ndarray,
    blur_scale_km: float = BLUR_SCALE_KM,
) -> Tuple[np.ndarray, np.ndarray, float, np.ndarray, np.ndarray, np.ndarray]:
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


def _t500_grid_worker(args_tuple: Tuple) -> Dict[str, Any]:
    (split_name, delta_true, base_eps, seed_base, surr_pkl, supp_G, supp_alts, cloud_fields) = args_tuple
    with open(surr_pkl, "rb") as f:
        surrogates = pickle.load(f)
    n_supp = len(supp_G)
    R = cloud_fields.shape[1]
    b_vals = np.zeros(R)
    se_vals = np.zeros(R)
    for r in range(R):
        rng = np.random.default_rng(seed_base + r)
        eps_ret = np.zeros(n_supp)
        for i in range(n_supp):
            eps_true = float(base_eps + delta_true) if supp_G[i] > 0.5 else float(base_eps)
            c_pert = float(cloud_fields[i, r])
            c_mult = float(np.clip(CLOUD_BASE_PERTURBATION + c_pert, 0.80, 1.30))
            y_clean = surrogates[i].evaluate_nature(eps_true, c_mult)
            noise_std = np.maximum(1.0e-3, 0.10 * np.abs(y_clean))
            y_meas = y_clean + rng.normal(0.0, noise_std)
            # Propagated 1.74 um cloud posterior mean (noisy unbiased draw around true ln(c_mult))
            mu_c = float(np.log(c_mult) + rng.normal(0.0, SIGMA_CLOUD_PRIOR_ATM))
            eps_ret[i] = run_sequential_inversion(surrogates[i], y_meas, mu_c, SIGMA_CLOUD_PRIOR_ATM)
        _, b_est, _, se_b, _ = fit_elevation_adjusted_ols(eps_ret, supp_G, supp_alts)
        b_vals[r] = b_est
        se_vals[r] = se_b
    return {
        "split": split_name,
        "delta_true": float(delta_true),
        "base_eps": float(base_eps),
        "b_values": b_vals,
        "se_b_values": se_vals,
    }


def make_comparison_plot(comp: Dict[str, Any], out_path: Path) -> None:
    """2-panel side-by-side figure comparing nit=2 vs converged nit=100 pipeline."""
    fig, (ax1, ax2) = plt.subplots(1, 2, figsize=(13.6, 5.2), dpi=300)
    fig.patch.set_facecolor("white")

    # Panel (a): Calibration slope b_hat & validation coverage
    metrics = ["Slope b̂", "Attenuation", "Val. 95% Cov."]
    old_vals = [
        comp["nit_2"]["b_hat"],
        1.0 - comp["nit_2"]["b_hat"],
        comp["nit_2"]["val_coverage_pct"] / 100.0,
    ]
    new_vals = [
        comp["nit_100"]["b_hat"],
        1.0 - comp["nit_100"]["b_hat"],
        comp["nit_100"]["val_coverage_pct"] / 100.0,
    ]
    x = np.arange(len(metrics))
    w = 0.34
    n3_old = comp["nit_2"]["n_3orbit_support"]
    n10_old = comp["nit_2"]["n_10cube_support"]
    n3_new = comp["nit_100"]["n_3orbit_support"]
    n10_new = comp["nit_100"]["n_10cube_support"]

    bars1 = ax1.bar(x - w / 2, old_vals, w, color="#94a3b8", edgecolor="#1f2937", label=f"Old (nit = 2, N={n3_old}/{n10_old})")
    bars2 = ax1.bar(x + w / 2, new_vals, w, color="#1d4ed8", edgecolor="#1f2937", label=f"Converged (nit = 100, N={n3_new}/{n10_new})")
    for bars in (bars1, bars2):
        for r in bars:
            h = r.get_height()
            ax1.text(r.get_x() + r.get_width() / 2, h + 0.02, f"{h:.3f}", ha="center", va="bottom", fontsize=8.2)
    ax1.axhline(0.95, color="#dc2626", linestyle=":", linewidth=1.0, alpha=0.8)
    ax1.set_xticks(x)
    ax1.set_xticklabels(metrics, fontsize=10)
    ax1.set_ylim(0.0, 1.15)
    ax1.set_ylabel("Value (fraction)", fontsize=10)
    ax1.set_title("(a) Route A Calibration & Validation Coverage", fontsize=11, fontweight="bold")
    ax1.grid(True, axis="y", linestyle=":", linewidth=0.55, alpha=0.6)
    ax1.legend(fontsize=8.2, loc="upper left", frameon=True, framealpha=0.92)

    # Panel (b): Observational Plains - Tesserae calibrated contrast forest plot
    # Note: for nit=100 3-orbit, plot the clean unsequential 1.02 um OE contrast
    # rather than the raw un-detrended 1.74 um-prior sequential contrast.
    labels = [
        f"3-Orbit Delta (nit = 2, N={n3_old})",
        f"3-Orbit HAC (nit = 2, N={n3_old})",
        f"3-Orbit OE Delta (nit = 100, N={n3_new})",
        f"3-Orbit OE HAC (nit = 100, N={n3_new})",
        f"10-Cube Orbit-FE (nit = 2, N={n10_old})",
        f"10-Cube Orbit-FE (nit = 100, N={n10_new})",
    ]
    pts = [
        comp["nit_2"]["obs_3orbit_delta_corr"],
        comp["nit_2"]["obs_3orbit_delta_corr"],
        comp["nit_100"]["obs_3orbit_unseq_delta_corr"],
        comp["nit_100"]["obs_3orbit_unseq_delta_corr"],
        comp["nit_2"]["obs_10cube_fe_delta_corr"],
        comp["nit_100"]["obs_10cube_fe_delta_corr"],
    ]
    ci_lo = [
        comp["nit_2"]["obs_3orbit_ci95_delta"][0],
        comp["nit_2"]["obs_3orbit_ci95_hac"][0],
        comp["nit_100"]["obs_3orbit_unseq_ci95_delta"][0],
        comp["nit_100"]["obs_3orbit_unseq_ci95_hac"][0],
        comp["nit_2"]["obs_10cube_fe_ci95_hac"][0],
        comp["nit_100"]["obs_10cube_fe_ci95_hac"][0],
    ]
    ci_hi = [
        comp["nit_2"]["obs_3orbit_ci95_delta"][1],
        comp["nit_2"]["obs_3orbit_ci95_hac"][1],
        comp["nit_100"]["obs_3orbit_unseq_ci95_delta"][1],
        comp["nit_100"]["obs_3orbit_unseq_ci95_hac"][1],
        comp["nit_2"]["obs_10cube_fe_ci95_hac"][1],
        comp["nit_100"]["obs_10cube_fe_ci95_hac"][1],
    ]
    colors = ["#94a3b8", "#64748b", "#3b82f6", "#1d4ed8", "#f87171", "#dc2626"]
    y = np.arange(len(labels))
    ax2.axvline(0.0, color="#111827", linestyle="--", linewidth=1.0)
    for yi, p, lo, hi, c in zip(y, pts, ci_lo, ci_hi, colors):
        ax2.errorbar(p, yi, xerr=[[p - lo], [hi - p]], fmt="o", color=c, markersize=7.5, capsize=4, linewidth=2.0)
    ax2.set_yticks(y)
    ax2.set_yticklabels(labels, fontsize=8.6)
    ax2.set_xlabel("Calibrated Plains − Tesserae Contrast (Δ̂_corr, 95% CI)", fontsize=10)
    ax2.set_title("(b) Observational Contrast: nit = 2 vs. nit = 100", fontsize=11, fontweight="bold")
    ax2.grid(True, axis="x", linestyle=":", linewidth=0.55, alpha=0.6)

    fig.suptitle(
        "Converged Multiple-Scattering Upgrade (nit = 100 vs. nit = 2) — T470 / T500 / T520 / T560 (1.02 µm)",
        fontsize=11.8,
        fontweight="bold",
        y=0.985,
    )
    plt.tight_layout(rect=[0.0, 0.0, 1.0, 0.94])
    out_path.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(out_path, dpi=300)
    plt.close(fig)


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--workers", type=int, default=min(os.cpu_count() or 1, 4))
    args = parser.parse_args()

    t_start = time.perf_counter()
    RUNS_DIR.mkdir(parents=True, exist_ok=True)

    print("=" * 84)
    print("CONVERGED (nit=100) 1.02 um PIPELINE UPGRADE: T420/T450/T470/T500/T520/T560")
    print(f"Workers: {args.workers} | Solver: exact sparse fixed-point (2.7e-7 vs GSIT nit=100)")
    print("=" * 84)

    # 1. Extract all 10 cubes (514 tasks)
    print("\n[1/6] Extracting 10-cube tasks & Magellan altitudes...")
    cal_files_10 = [VIRTIS_DIR / f"{c}.CAL" for c in ORBITS_10]
    with rasterio.open(DEFAULT_MAGELLAN_TIF) as src:
        mag = src.read(1)
        tasks_10 = extract_multi_window_tasks_from_cubes(cal_files_10, src, mag)
    print(f"  Total 10-cube tasks: {len(tasks_10)}")

    # 2. Run 1.02 um OE retrievals at nit=100 for all 514 tasks ONCE
    print(f"\n[2/6] Running {len(tasks_10)} converged (nit=100) 1.02 um OE retrievals across {args.workers} workers...")
    t_oe = time.perf_counter()
    import multiprocessing as mp
    with mp.Pool(processes=args.workers, initializer=_init_rt_worker, initargs=(NIT_TARGET,)) as pool:
        oe_list = []
        for idx, res in enumerate(pool.imap_unordered(_oe_102_worker, tasks_10, chunksize=4), 1):
            oe_list.append(res)
            if idx % 50 == 0 or idx == len(tasks_10):
                print(f"    OE progress: {idx}/{len(tasks_10)} ({time.perf_counter() - t_oe:.1f}s)", flush=True)
    oe_map = {(r["orbit_id"], r["line"], r["sample"]): r for r in oe_list}
    print(f"  Completed {len(oe_list)} retrievals in {time.perf_counter() - t_oe:.1f}s", flush=True)

    # Separate 3-orbit dataset (T420/T450)
    idx_3 = [i for i, t in enumerate(tasks_10) if t["orbit_id"] in ORBITS_3]
    tasks_3 = [tasks_10[i] for i in idx_3]
    n_3 = len(tasks_3)
    orbs_3 = np.array([t["orbit_id"] for t in tasks_3])
    lines_3 = np.array([int(t["line"]) for t in tasks_3])
    samples_3 = np.array([int(t["sample"]) for t in tasks_3])
    lats_3 = np.array([t["lat"] for t in tasks_3])
    lons_3 = np.array([t["lon"] for t in tasks_3])
    alts_3 = np.array([t["magellan_alt_km"] for t in tasks_3])
    velev_3 = np.array([t["virtis_elevation_m"] / 1000.0 for t in tasks_3])
    eps102_3 = np.array([oe_map[(t["orbit_id"], int(t["line"]), int(t["sample"]))]["emissivity_102"] for t in tasks_3])
    err102_3 = np.array([oe_map[(t["orbit_id"], int(t["line"]), int(t["sample"]))]["emissivity_err_102"] for t in tasks_3])
    cld102_3 = np.array([oe_map[(t["orbit_id"], int(t["line"]), int(t["sample"]))]["cloud_scale_102"] for t in tasks_3])
    units_3, _ = classify_footprints_by_polygon(lons_3, lats_3)

    nans_3 = np.full(n_3, np.nan)
    np.savez_compressed(
        RUNS_DIR / "t420_multi_window_mosaic_data.npz",
        orbit_ids=orbs_3, lines=lines_3, samples=samples_3, latitudes=lats_3, longitudes=lons_3,
        magellan_alt_km=alts_3, virtis_elev_km=velev_3,
        emissivity_102=eps102_3, emissivity_err_102=err102_3, cloud_scale_102=cld102_3,
        emissivity_110=nans_3, emissivity_err_110=nans_3, cloud_scale_110=nans_3,
        emissivity_118=nans_3, emissivity_err_118=nans_3, cloud_scale_118=nans_3,
    )
    np.savez_compressed(
        RUNS_DIR / "t450_geological_polygons_data.npz",
        orbit_ids=orbs_3, lines=lines_3, samples=samples_3, latitudes=lats_3, longitudes=lons_3,
        magellan_alt_km=alts_3, geological_units=units_3,
        emissivity_102=eps102_3, emissivity_110=nans_3, emissivity_118=nans_3,
    )

    # 3. Rebuild T470 1.02 um surrogates at nit=100 + R=100 Monte Carlo audit
    supp_mask_3 = (
        (alts_3 >= SUPPORT_Z_MIN_KM)
        & (alts_3 <= SUPPORT_Z_MAX_KM)
        & np.isin(units_3, ["Regional Volcanic Plains", "Highland Tesserae"])
    )
    supp_idx_3 = np.where(supp_mask_3)[0]
    n_supp_3 = len(supp_idx_3)
    supp_units_3 = units_3[supp_idx_3]
    supp_alts_3 = alts_3[supp_idx_3]
    supp_G_3 = (supp_units_3 == "Regional Volcanic Plains").astype(float)
    supp_eps_3 = eps102_3[supp_idx_3]
    supp_tasks_3 = [tasks_3[i] for i in supp_idx_3]
    n_p3, n_t3 = int(np.sum(supp_G_3 == 1.0)), int(np.sum(supp_G_3 == 0.0))

    print(f"\n[3/6] Rebuilding {n_supp_3} T470 1.02 um surrogates (P={n_p3}, T={n_t3}) at nit=100...")
    t_surr = time.perf_counter()
    surr_items = [(supp_tasks_3[i], str(supp_units_3[i]), float(supp_alts_3[i])) for i in range(n_supp_3)]
    with mp.Pool(processes=args.workers, initializer=_init_rt_worker, initargs=(NIT_TARGET,)) as pool:
        surrogates = []
        for done_cnt, s in enumerate(pool.imap(_surrogate_worker, surr_items, chunksize=2), 1):
            surrogates.append(s)
            if done_cnt % 25 == 0 or done_cnt == n_supp_3:
                print(f"    Surrogate progress: {done_cnt}/{n_supp_3} ({time.perf_counter() - t_surr:.1f}s)", flush=True)
    surr_pkl = RUNS_DIR / "t470_surrogates_1.02um.pkl"
    with open(surr_pkl, "wb") as f:
        pickle.dump(surrogates, f)
    print(f"  Built & saved {surr_pkl.name} in {time.perf_counter() - t_surr:.1f}s")

    # T470 R=100 Null & Nonzero (Delta=0.06) audit
    dist_all_3 = compute_pairwise_distances(lats_3, lons_3)
    dist_supp_3 = compute_pairwise_distances(lats_3[supp_idx_3], lons_3[supp_idx_3])
    obs_alpha_3, obs_B_3_unseq, obs_bz_3, obs_se_B_3, obs_sres_3 = fit_elevation_adjusted_ols(
        supp_eps_3, supp_G_3, supp_alts_3
    )
    _, _, _, _, se_B_3_hac_arr, _ = _fit_conley_hac_fast(
        np.column_stack([np.ones(n_supp_3), supp_G_3, supp_alts_3]), supp_eps_3, dist_supp_3
    )
    obs_se_B_3_hac = float(se_B_3_hac_arr[1])

    cfg_t470 = RetrievalConfig(
        prior_state=RetrievalState(emissivity=0.85, ln_cloud_scale=0.0),
        prior_emissivity_std=0.20,
        prior_ln_cloud_std=0.50,
        ner_floor=1.0e-3,
        relative_radiometric_err=0.10,
        max_iterations=5,
        initial_gamma=1.0,
        convergence_step_tol=0.01,
        convergence_cost_tol=0.01,
    )
    null_b = np.zeros(100)
    nz_b = np.zeros(100)
    rng_mc = np.random.default_rng(20261015)
    cf_null = generate_spatially_correlated_cloud_fields(dist_all_3, 100, CLOUD_CORRELATION_LENGTH_KM, CLOUD_SIGMA, seed=11111)[supp_idx_3, :]
    cf_nz = generate_spatially_correlated_cloud_fields(dist_all_3, 100, CLOUD_CORRELATION_LENGTH_KM, CLOUD_SIGMA, seed=22222)[supp_idx_3, :]
    for r in range(100):
        en = np.zeros(n_supp_3)
        ez = np.zeros(n_supp_3)
        for i in range(n_supp_3):
            cn = float(np.clip(CLOUD_BASE_PERTURBATION + cf_null[i, r], 0.80, 1.30))
            cz = float(np.clip(CLOUD_BASE_PERTURBATION + cf_nz[i, r], 0.80, 1.30))
            yn = surrogates[i].evaluate_nature(0.80, cn)
            yn += rng_mc.normal(0.0, np.maximum(1e-3, 0.10 * np.abs(yn)))
            en[i] = surrogates[i].invert(yn, cfg_t470)
            et = 0.86 if supp_G_3[i] > 0.5 else 0.80
            yz = surrogates[i].evaluate_nature(et, cz)
            yz += rng_mc.normal(0.0, np.maximum(1e-3, 0.10 * np.abs(yz)))
            ez[i] = surrogates[i].invert(yz, cfg_t470)
        null_b[r] = fit_elevation_adjusted_ols(en, supp_G_3, supp_alts_3)[1]
        nz_b[r] = fit_elevation_adjusted_ols(ez, supp_G_3, supp_alts_3)[1]

    np.savez_compressed(
        RUNS_DIR / "t470_monte_carlo_data.npz",
        support_indices=supp_idx_3,
        support_units=supp_units_3,
        support_alts_km=supp_alts_3,
        null_b=null_b,
        nonzero_b=nz_b,
    )
    t470_summary = {
        "nit": NIT_TARGET,
        "n_support": n_supp_3,
        "n_plains": n_p3,
        "n_tesserae": n_t3,
        "obs_raw_B": obs_B_3_unseq,
        "obs_se_B_ols": obs_se_B_3,
        "obs_se_B_hac": obs_se_B_3_hac,
        "null_b_mean": float(np.mean(null_b)),
        "null_b_std": float(np.std(null_b, ddof=1)),
        "nonzero_b_mean": float(np.mean(nz_b)),
        "nonzero_b_std": float(np.std(nz_b, ddof=1)),
        "nonzero_attenuation_pct": float(100.0 * (1.0 - np.mean(nz_b) / 0.06)),
    }
    with open(RUNS_DIR / "t470_monte_carlo_summary.json", "w") as f:
        json.dump(t470_summary, f, indent=2)
    print(f"  T470 done: obs_B={obs_B_3_unseq:+.4f} ± {obs_se_B_3_hac:.4f} (HAC), nz_mean={np.mean(nz_b):+.4f} (atten={t470_summary['nonzero_attenuation_pct']:.1f}%)")

    # 4. T500 Route A split ensembles (R_cal = 800, R_val = 800)
    print(f"\n[4/6] Running T500 Route A calibration & validation (R=1,600) across {args.workers} workers...")
    t_500 = time.perf_counter()
    grid_tasks = []
    g_idx = 0
    for delta in GRID_DELTAS:
        for base_eps in GRID_BASELINES:
            c_cal = generate_spatially_correlated_cloud_fields(dist_all_3, R_PER_GRID, CLOUD_CORRELATION_LENGTH_KM, CLOUD_SIGMA, seed=100000 + g_idx * 1000)[supp_idx_3, :]
            c_val = generate_spatially_correlated_cloud_fields(dist_all_3, R_PER_GRID, CLOUD_CORRELATION_LENGTH_KM, CLOUD_SIGMA, seed=200000 + g_idx * 1000)[supp_idx_3, :]
            grid_tasks.append(("cal", delta, base_eps, 300000 + g_idx * 1000, str(surr_pkl), supp_G_3, supp_alts_3, c_cal))
            grid_tasks.append(("val", delta, base_eps, 400000 + g_idx * 1000, str(surr_pkl), supp_G_3, supp_alts_3, c_val))
            g_idx += 1

    with mp.Pool(processes=args.workers) as pool:
        grid_res = pool.map(_t500_grid_worker, grid_tasks)

    cal_deltas_list, cal_b_list, cal_se_list = [], [], []
    val_items = []
    for gr in grid_res:
        if gr["split"] == "cal":
            cal_deltas_list.append(np.full(len(gr["b_values"]), gr["delta_true"]))
            cal_b_list.append(gr["b_values"])
            cal_se_list.append(gr["se_b_values"])
        else:
            val_items.append(gr)

    cal_d = np.concatenate(cal_deltas_list)
    cal_b = np.concatenate(cal_b_list)
    cal_se = np.concatenate(cal_se_list)

    # Fit linear calibration B = a + b * Delta
    X_cal = np.column_stack([np.ones_like(cal_d), cal_d])
    ab, _, _, _ = np.linalg.lstsq(X_cal, cal_b, rcond=None)
    a_hat, b_hat = float(ab[0]), float(ab[1])
    res_cal = cal_b - X_cal @ ab
    s2_cal = float(np.sum(res_cal**2) / (len(cal_b) - 2))
    cov_ab = s2_cal * np.linalg.inv(X_cal.T @ X_cal)
    se_a = float(np.sqrt(cov_ab[0, 0]))
    se_b = float(np.sqrt(cov_ab[1, 1]))

    # Independent validation coverage
    all_biases, all_cov, all_widths = [], [], []
    val_by_grid = []
    for vi in val_items:
        dt = vi["delta_true"]
        bv = vi["b_values"]
        sv = vi["se_b_values"]
        dc = (bv - a_hat) / b_hat
        vd = np.array([compute_delta_method_variance(bv[r], sv[r]**2, a_hat, b_hat, cov_ab) for r in range(len(bv))])
        sed = np.sqrt(vd)
        lo, hi = dc - 1.96 * sed, dc + 1.96 * sed
        covered = (lo <= dt) & (dt <= hi)
        all_biases.append(dc - dt)
        all_cov.append(covered)
        all_widths.append(hi - lo)
        val_by_grid.append({
            "delta_true": dt,
            "base_eps": vi["base_eps"],
            "coverage_pct": float(100.0 * np.mean(covered)),
            "median_bias": float(np.median(dc - dt)),
            "median_width": float(np.median(hi - lo)),
        })
    val_cov_pct = float(100.0 * np.mean(np.concatenate(all_cov)))
    val_med_bias = float(np.median(np.concatenate(all_biases)))
    val_med_width = float(np.median(np.concatenate(all_widths)))

    # Apply to 3-orbit observational data using the exact T500 sequential 1.74 um cloud-prior inversion
    cubes_3 = {o: load_virtis_m_cube(VIRTIS_DIR / f"{o}.CAL") for o in ORBITS_3}
    rads_174_3 = np.array([
        float(np.nanmean(
            cubes_3[t["orbit_id"]].radiance[
                int(t["line"]),
                int(t["sample"]),
                (cubes_3[t["orbit_id"]].spectral_calibration.wavelengths_um >= 1.70)
                & (cubes_3[t["orbit_id"]].spectral_calibration.wavelengths_um <= 1.78),
            ]
        ))
        for t in supp_tasks_3
    ], dtype=np.float64)
    mean_rad_174_3 = float(np.mean(rads_174_3))
    obs_eps_seq_3 = np.zeros(n_supp_3, dtype=np.float64)
    for i in range(n_supp_3):
        mu_c_i = float(-np.log(max(rads_174_3[i] / mean_rad_174_3, 0.1)) / 1.5)
        y_obs_102 = np.array(supp_tasks_3[i]["y_obs_1.02um"], dtype=np.float64)
        obs_eps_seq_3[i] = run_sequential_inversion(surrogates[i], y_obs_102, mu_c_i, SIGMA_CLOUD_PRIOR_ATM)

    obs_alpha_3_seq, obs_B_3_seq, obs_bz_3_seq, obs_se_B_3_seq, _ = fit_elevation_adjusted_ols(
        obs_eps_seq_3, supp_G_3, supp_alts_3
    )
    _, _, _, _, se_B_3_seq_hac_arr, _ = _fit_conley_hac_fast(
        np.column_stack([np.ones(n_supp_3), supp_G_3, supp_alts_3]), obs_eps_seq_3, dist_supp_3
    )
    obs_se_B_3_seq_hac = float(se_B_3_seq_hac_arr[1])

    delta_corr_3 = float((obs_B_3_seq - a_hat) / b_hat)
    se_delta_3_ols = float(np.sqrt(compute_delta_method_variance(obs_B_3_seq, obs_se_B_3_seq**2, a_hat, b_hat, cov_ab)))
    se_delta_3_hac = float(np.sqrt(compute_delta_method_variance(obs_B_3_seq, obs_se_B_3_seq_hac**2, a_hat, b_hat, cov_ab)))
    ci95_3_delta = [float(delta_corr_3 - 1.96 * se_delta_3_ols), float(delta_corr_3 + 1.96 * se_delta_3_ols)]
    ci95_3_hac = [float(delta_corr_3 - 1.96 * se_delta_3_hac), float(delta_corr_3 + 1.96 * se_delta_3_hac)]

    # Diagnostic: unsequential 1.02 um OE contrast
    delta_corr_3_unseq = float((obs_B_3_unseq - a_hat) / b_hat)
    se_delta_3_unseq_ols = float(np.sqrt(compute_delta_method_variance(obs_B_3_unseq, obs_se_B_3**2, a_hat, b_hat, cov_ab)))
    se_delta_3_unseq_hac = float(np.sqrt(compute_delta_method_variance(obs_B_3_unseq, obs_se_B_3_hac**2, a_hat, b_hat, cov_ab)))
    ci95_3_unseq_delta = [float(delta_corr_3_unseq - 1.96 * se_delta_3_unseq_ols), float(delta_corr_3_unseq + 1.96 * se_delta_3_unseq_ols)]
    ci95_3_unseq_hac = [float(delta_corr_3_unseq - 1.96 * se_delta_3_unseq_hac), float(delta_corr_3_unseq + 1.96 * se_delta_3_unseq_hac)]

    t500_summary = {
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "task": "T500 (Route A converged nit=100)",
        "nit": NIT_TARGET,
        "aerosol_scale_102": float(WINDOW_CONFIGS["1.02um"].default_aerosol_scale),
        "surrogate_eps_grid": [float(v) for v in surrogates[0].eps_grid],
        "calibration": {
            "num_datasets": int(len(cal_b)),
            "a_hat": a_hat,
            "se_a_hat": se_a,
            "b_hat": b_hat,
            "se_b_hat": se_b,
            "cov_ab": cov_ab.tolist(),
            "amplitude_attenuation_percentage": float(100.0 * (1.0 - b_hat)),
        },
        "validation": {
            "overall": {
                "num_datasets": int(len(np.concatenate(all_cov))),
                "median_bias": val_med_bias,
                "coverage_fraction": val_cov_pct / 100.0,
                "coverage_percentage": val_cov_pct,
                "median_interval_width": val_med_width,
            },
            "by_grid_point": val_by_grid,
        },
        "observational_themis_regio": {
            "n_footprints": n_supp_3,
            "n_plains": n_p3,
            "n_tesserae": n_t3,
            "estimator": "sequential_1.74um_prior",
            "eps_seq_min": float(np.min(obs_eps_seq_3)),
            "eps_seq_p05": float(np.percentile(obs_eps_seq_3, 5)),
            "eps_seq_median": float(np.median(obs_eps_seq_3)),
            "eps_seq_p95": float(np.percentile(obs_eps_seq_3, 95)),
            "eps_seq_max": float(np.max(obs_eps_seq_3)),
            "n_oob_low_0.30": int(np.sum(obs_eps_seq_3 <= 0.301)),
            "n_oob_high_1.00": int(np.sum(obs_eps_seq_3 >= 0.999)),
            "raw_retrieved_contrast_B": obs_B_3_seq,
            "raw_standard_error_B": obs_se_B_3_seq,
            "raw_standard_error_B_hac": obs_se_B_3_seq_hac,
            "corrected_contrast_delta": delta_corr_3,
            "delta_method_standard_error": se_delta_3_ols,
            "delta_method_ci_95": ci95_3_delta,
            "hac_standard_error": se_delta_3_hac,
            "hac_ci_95": ci95_3_hac,
            "elevation_slope_beta_z": obs_bz_3_seq,
            "intercept_alpha": obs_alpha_3_seq,
            "unsequential_diagnostic": {
                "raw_B": obs_B_3_unseq,
                "raw_se_B_ols": obs_se_B_3,
                "raw_se_B_hac": obs_se_B_3_hac,
                "delta_corr": delta_corr_3_unseq,
                "se_delta_ols": se_delta_3_unseq_ols,
                "ci_95_delta": ci95_3_unseq_delta,
                "se_delta_hac": se_delta_3_unseq_hac,
                "ci_95_hac": ci95_3_unseq_hac,
            },
        },
    }
    with open(RUNS_DIR / "t500_route_a_summary.json", "w") as f:
        json.dump(t500_summary, f, indent=2)
    np.savez_compressed(
        RUNS_DIR / "t500_route_a_data.npz",
        cal_deltas=cal_d, cal_b_values=cal_b, cal_se_b_values=cal_se, cov_ab=cov_ab, obs_eps_seq=obs_eps_seq_3
    )
    print(f"  T500 done in {time.perf_counter() - t_500:.1f}s: a={a_hat:+.6f}±{se_a:.6f}, b={b_hat:.6f}±{se_b:.6f}, cov={val_cov_pct:.1f}%, Delta_3orb_seq={delta_corr_3:+.4f}±{se_delta_3_hac:.4f} (HAC), unseq={delta_corr_3_unseq:+.4f}", flush=True)

    # 5. T520 Statistical Patching (quadratic check + spatial ESS/Moran + M=1,000,000 draws)
    print("\n[5/6] Running T520 spatial HAC, linearity check & M=1,000,000 posterior draws...")
    X_quad = np.column_stack([np.ones_like(cal_d), cal_d, cal_d**2])
    abc, _, _, _ = np.linalg.lstsq(X_quad, cal_b, rcond=None)
    res_q = cal_b - X_quad @ abc
    s2_q = float(np.sum(res_q**2) / (len(cal_b) - 3))
    cov_q = s2_q * np.linalg.inv(X_quad.T @ X_quad)
    c_hat = float(abc[2])
    se_c = float(np.sqrt(cov_q[2, 2]))
    t_c = float(c_hat / se_c)
    p_c = float(2.0 * stats.t.sf(abs(t_c), df=len(cal_b) - 3))

    spatial_stats = compute_spatial_ess_and_moran(obs_eps_seq_3, supp_G_3, supp_alts_3, dist_supp_3, BLUR_SCALE_KM)

    rng_m = np.random.default_rng(520100)
    M = 1_000_000
    ab_draws = rng_m.multivariate_normal([a_hat, b_hat], cov_ab, size=M)
    b_draws_g = rng_m.normal(obs_B_3_seq, obs_se_B_3_seq, size=M)
    b_draws_hac = rng_m.normal(obs_B_3_seq, obs_se_B_3_seq_hac, size=M)
    d_draws_g = (b_draws_g - ab_draws[:, 0]) / ab_draws[:, 1]
    d_draws_hac = (b_draws_hac - ab_draws[:, 0]) / ab_draws[:, 1]
    ci_mc_g = [float(np.percentile(d_draws_g, 2.5)), float(np.percentile(d_draws_g, 97.5))]
    ci_mc_hac = [float(np.percentile(d_draws_hac, 2.5)), float(np.percentile(d_draws_hac, 97.5))]

    t520_summary = {
        "nit": NIT_TARGET,
        "nonlinear_check": {"c_hat": c_hat, "se_c": se_c, "t_stat": t_c, "p_value": p_c},
        "spatial_diagnostics": spatial_stats,
        "empirical_mc_1e6": {
            "gaussian_ci95": ci_mc_g,
            "spatial_hac_ci95": ci_mc_hac,
            "spatial_hac_width": float(ci_mc_hac[1] - ci_mc_hac[0]),
            "delta_method_ci95": ci95_3_delta,
        },
    }
    with open(RUNS_DIR / "t520_statistical_patching_summary.json", "w") as f:
        json.dump(t520_summary, f, indent=2)
    print(f"  T520 done: c={c_hat:+.4f}±{se_c:.4f} (p={p_c:.3f}), MC HAC 95% CI=[{ci_mc_hac[0]:+.4f}, {ci_mc_hac[1]:+.4f}]")

    # 6. T560 10-Cube Orbit-Fixed-Effects Expansion using NEW nit=100 Route A parameters
    print("\n[6/6] Running T560 10-Cube Orbit-Fixed-Effects expansion with nit=100 Route A...")
    orbs_10 = np.array([t["orbit_id"] for t in tasks_10])
    lats_10 = np.array([t["lat"] for t in tasks_10])
    lons_10 = np.array([t["lon"] for t in tasks_10])
    alts_10 = np.array([t["magellan_alt_km"] for t in tasks_10])
    eps_10 = np.array([oe_map[(t["orbit_id"], int(t["line"]), int(t["sample"]))]["emissivity_102"] for t in tasks_10])
    units_10, _ = classify_footprints_by_polygon(lons_10, lats_10)

    sm10 = (
        (alts_10 >= SUPPORT_Z_MIN_KM)
        & (alts_10 <= SUPPORT_Z_MAX_KM)
        & np.isin(units_10, ["Regional Volcanic Plains", "Highland Tesserae"])
        & np.isfinite(eps_10)
    )
    so, sl, slo, sa, se10, su = orbs_10[sm10], lats_10[sm10], lons_10[sm10], alts_10[sm10], eps_10[sm10], units_10[sm10]
    sG = (su == "Regional Volcanic Plains").astype(float)
    dist_10 = compute_pairwise_distances(sl, slo)
    n_10_s, n_10_p, n_10_t = len(so), int(np.sum(sG == 1.0)), int(np.sum(sG == 0.0))

    # Test A: Pooled
    Xp = np.column_stack([np.ones(n_10_s), sG, sa])
    bp, _, s2p, se_op, se_hp, _ = _fit_conley_hac_fast(Xp, se10, dist_10)
    Bp = float(bp[1])
    dc_p = float((Bp - a_hat) / b_hat)
    sed_p_hac = float(np.sqrt(compute_delta_method_variance(Bp, se_hp[1]**2, a_hat, b_hat, cov_ab)))
    ci_p_hac = [float(dc_p - 1.96 * sed_p_hac), float(dc_p + 1.96 * sed_p_hac)]
    p_p_hac = float(2.0 * stats.norm.sf(abs(dc_p / sed_p_hac)))

    # Test B: Orbit Fixed Effects
    u_orbs = [o for o in ORBITS_10 if np.any(so == o)]
    D10 = np.column_stack([(so == o).astype(float) for o in u_orbs])
    Xfe = np.column_stack([D10, sG, sa])
    bfe, _, s2fe, se_ofe, se_hfe, _ = _fit_conley_hac_fast(Xfe, se10, dist_10)
    K = len(u_orbs)
    Bfe = float(bfe[K])
    dc_fe = float((Bfe - a_hat) / b_hat)
    sed_fe_ols = float(np.sqrt(compute_delta_method_variance(Bfe, se_ofe[K]**2, a_hat, b_hat, cov_ab)))
    sed_fe_hac = float(np.sqrt(compute_delta_method_variance(Bfe, se_hfe[K]**2, a_hat, b_hat, cov_ab)))
    ci_fe_hac = [float(dc_fe - 1.96 * sed_fe_hac), float(dc_fe + 1.96 * sed_fe_hac)]
    p_fe_hac = float(2.0 * stats.norm.sf(abs(dc_fe / sed_fe_hac)))
    s_red_pct = float(100.0 * (np.sqrt(s2p) - np.sqrt(s2fe)) / np.sqrt(s2p))

    t560_summary = {
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "task": "T560 (10-Cube Orbit-FE, converged nit=100)",
        "nit": NIT_TARGET,
        "dataset": {
            "n_cubes": len(ORBITS_10),
            "n_orbits_in_support": K,
            "n_support_footprints": n_10_s,
            "n_plains": n_10_p,
            "n_tesserae": n_10_t,
        },
        "route_a_calibration_used": {"a_hat": a_hat, "b_hat": b_hat, "cov_ab": cov_ab.tolist()},
        "test_a_pooled": {
            "B_pool": Bp,
            "se_B_pool_hac": float(se_hp[1]),
            "residual_std": float(np.sqrt(s2p)),
            "delta_corr": dc_p,
            "se_delta_corr_hac": sed_p_hac,
            "ci_95_hac": ci_p_hac,
            "p_value_hac": p_p_hac,
        },
        "test_b_orbit_fixed_effects": {
            "B_FE": Bfe,
            "se_B_fe_ols": float(se_ofe[K]),
            "se_B_fe_hac": float(se_hfe[K]),
            "beta_z_km_inv": float(bfe[K + 1]),
            "residual_std": float(np.sqrt(s2fe)),
            "residual_std_reduction_pct": s_red_pct,
            "delta_corr_fe": dc_fe,
            "se_delta_corr_fe_ols": sed_fe_ols,
            "se_delta_corr_fe_hac": sed_fe_hac,
            "ci_95_fe_hac": ci_fe_hac,
            "p_value_fe_hac": p_fe_hac,
        },
    }
    with open(RUNS_DIR / "t560_ten_cube_expansion_summary.json", "w") as f:
        json.dump(t560_summary, f, indent=2)
    np.savez_compressed(
        RUNS_DIR / "t560_ten_cube_expansion_data.npz",
        all_orbits=orbs_10, all_lats=lats_10, all_lons=lons_10, all_alts=alts_10,
        all_eps102=eps_10, all_units=units_10,
        supp_orbits=so, supp_lats=sl, supp_lons=slo, supp_alts=sa,
        supp_eps=se10, supp_units=su, supp_G=sG,
    )

    # Save side-by-side comparison JSON & figure
    new_summary = {
        "nit": NIT_TARGET,
        "n_3orbit_support": n_supp_3,
        "n_10cube_support": n_10_s,
        "a_hat": a_hat,
        "se_a_hat": se_a,
        "b_hat": b_hat,
        "se_b_hat": se_b,
        "val_coverage_pct": val_cov_pct,
        "val_median_bias": val_med_bias,
        "val_median_width": val_med_width,
        "obs_3orbit_raw_B": obs_B_3_seq,
        "obs_3orbit_delta_corr": delta_corr_3,
        "obs_3orbit_se_delta_method": se_delta_3_ols,
        "obs_3orbit_ci95_delta": ci95_3_delta,
        "obs_3orbit_se_hac": se_delta_3_hac,
        "obs_3orbit_ci95_hac": ci95_3_hac,
        "obs_3orbit_mc1e6_ci95_hac": ci_mc_hac,
        "obs_3orbit_unseq_raw_B": obs_B_3_unseq,
        "obs_3orbit_unseq_delta_corr": delta_corr_3_unseq,
        "obs_3orbit_unseq_se_delta_method": se_delta_3_unseq_ols,
        "obs_3orbit_unseq_ci95_delta": ci95_3_unseq_delta,
        "obs_3orbit_unseq_se_hac": se_delta_3_unseq_hac,
        "obs_3orbit_unseq_ci95_hac": ci95_3_unseq_hac,
        "obs_10cube_fe_raw_B": Bfe,
        "obs_10cube_fe_delta_corr": dc_fe,
        "obs_10cube_fe_se_hac": sed_fe_hac,
        "obs_10cube_fe_ci95_hac": ci_fe_hac,
        "obs_10cube_fe_p_hac": p_fe_hac,
        "obs_10cube_fe_s_res": float(np.sqrt(s2fe)),
        "obs_10cube_s_res_reduction_pct": s_red_pct,
    }
    comparison = {
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "nit_2": OLD_NIT2_REF,
        "nit_100": new_summary,
        "runtime_seconds": float(time.perf_counter() - t_start),
    }
    with open(RUNS_DIR / "nit100_vs_nit2_comparison.json", "w") as f:
        json.dump(comparison, f, indent=2)
    make_comparison_plot(comparison, RUNS_DIR / "fig_nit100_vs_nit2_comparison.png")

    print("\n" + "=" * 84)
    print("SIDE-BY-SIDE COMPARISON: nit = 2 (OLD) vs. nit = 100 (CONVERGED)")
    print("=" * 84)
    print(f"  Calibration a_hat:       {OLD_NIT2_REF['a_hat']:+.6f}  -->  {a_hat:+.6f} (±{se_a:.6f})")
    print(f"  Calibration b_hat:       {OLD_NIT2_REF['b_hat']:.6f}  -->  {b_hat:.6f} (±{se_b:.6f})")
    print(f"  Val 95% CI coverage:     {OLD_NIT2_REF['val_coverage_pct']:.1f}%       -->  {val_cov_pct:.1f}%")
    print(f"  3-orbit OE Delta_corr:   {OLD_NIT2_REF['obs_3orbit_delta_corr']:+.4f}     -->  {delta_corr_3_unseq:+.4f} (unseq. 1.02 um OE)")
    print(f"    3-orbit OE HAC 95% CI: {OLD_NIT2_REF['obs_3orbit_ci95_hac']}  -->  [{ci95_3_unseq_hac[0]:+.4f}, {ci95_3_unseq_hac[1]:+.4f}] (N={n_supp_3})")
    print(f"  10-cube FE Delta_corr:   {OLD_NIT2_REF['obs_10cube_fe_delta_corr']:+.4f}     -->  {dc_fe:+.4f}")
    print(f"    10-cube FE SE_HAC:     {OLD_NIT2_REF['obs_10cube_fe_se_hac']:.4f}      -->  {sed_fe_hac:.4f}")
    print(f"    10-cube FE 95% CI:     {OLD_NIT2_REF['obs_10cube_fe_ci95_hac']}  -->  [{ci_fe_hac[0]:+.4f}, {ci_fe_hac[1]:+.4f}] (N={n_10_s})")
    print(f"    10-cube FE p-value:    {OLD_NIT2_REF['obs_10cube_fe_p_hac']:.4f}      -->  {p_fe_hac:.4e}")
    print(f"Total runtime: {time.perf_counter() - t_start:.1f}s")
    print("=" * 84)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
