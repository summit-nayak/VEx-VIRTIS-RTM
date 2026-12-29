#!/usr/bin/env python3
"""Task T500: Route A - Simulation-Calibrated Retrieval & Independent Validation.

Overhauls the quantitative retrieval to:
1. Implement Sequential Atmospheric Uncertainty Propagation:
   - 1.74 µm atmospheric retrieval provides posterior cloud mean (mu_c) and variance (sigma^2_c).
   - This posterior is passed as the informative prior into 1.02 µm surface emissivity retrieval.
   - Cloud opacity is NOT locked; residual atmospheric uncertainty propagates into surface regression.
2. Generate Split Synthetic Ensembles across an expanded physical grid:
   - Contrasts Delta: [-0.06, 0.00, +0.03, +0.06]
   - Baselines eps_base: [0.75, 0.85] (8 grid points)
   - Calibration Ensemble (R_cal = 100 datasets per grid point = 800 datasets)
   - Independent Validation Ensemble (R_val = 100 datasets per grid point = 800 datasets)
   - Exponential cloud covariance (L_corr = 300 km) and bounded thermal perturbation (Delta T = -2.5 K/km for h <= 12 km).
3. Compute Calibration Parameters on Calibration Ensemble:
   - Fit linear response model: B = a + b * Delta + eta.
   - Extract estimates a_hat, b_hat, and covariance matrix Cov(a_hat, b_hat).
4. Evaluate Calibration on Independent Validation Ensemble:
   - Delta_corr = (B_val - a_hat) / b_hat.
   - Delta method variance: Var(Delta_corr) = grad_g^T Cov(B_val, a_hat, b_hat) grad_g.
   - Quantify Bias, 95% CI Coverage %, Median Interval Width, and Rejection Frequency.
5. Apply to Themis Regio Observational Data (89 common-support footprints):
   - Calculate bias-corrected physical contrast Delta_corr,obs and Delta-method 95% CI.
6. Render Publication Figure 14 (results/runs/fig14_simulation_calibrated_retrieval.png).

Usage:
    python experiments/scripts/run_t500_route_a_calibration.py
"""

from __future__ import annotations

import argparse
from datetime import datetime, timezone
import json
import multiprocessing as mp
import os
from pathlib import Path
import pickle
import sys
import time
from typing import Any, Dict, List, Tuple

os.environ["MPLCONFIGDIR"] = "/tmp/matplotlib_cache"
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import matplotlib.ticker as ticker
import numpy as np
import rasterio
from scipy import stats

REPO_ROOT = Path(__file__).resolve().parents[2]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from experiments.scripts.run_t420_multi_window_mosaic import extract_multi_window_tasks_from_cubes
from experiments.scripts.run_t470_monte_carlo import (
    FootprintSurrogateModel,
    compute_pairwise_distances,
    generate_spatially_correlated_cloud_fields,
    CLOUD_BASE_PERTURBATION,
    CLOUD_CORRELATION_LENGTH_KM,
    CLOUD_SIGMA,
    DEFAULT_CAL_FILES,
    DEFAULT_MAGELLAN_TIF,
    LAPSE_RATE_PERTURBATION_K_PER_KM,
    NOMINAL_SURFACE_TEMP_K,
    SUPPORT_Z_MAX_KM,
    SUPPORT_Z_MIN_KM,
)
from venus_rt.pds.virtis_cube import load_virtis_m_cube
from venus_rt.retrieval import (
    RetrievalConfig,
    RetrievalResult,
    RetrievalState,
    solve_optimal_estimation,
)

# Ensure pickle compatibility
sys.modules["__main__"].FootprintSurrogateModel = FootprintSurrogateModel

DEFAULT_RUNS_DIR = REPO_ROOT / "results" / "runs"
DEFAULT_SURROGATES_PKL = DEFAULT_RUNS_DIR / "t470_surrogates_1.02um.pkl"
DEFAULT_T450_NPZ = DEFAULT_RUNS_DIR / "t450_geological_polygons_data.npz"
DEFAULT_T470_NPZ = DEFAULT_RUNS_DIR / "t470_monte_carlo_data.npz"

GRID_DELTAS = [-0.06, 0.00, +0.03, +0.06]
GRID_BASELINES = [0.75, 0.85]
R_PER_GRID = 100
SIGMA_CLOUD_PRIOR_ATM = 0.08  # Propagated 1.74 um cloud posterior std


def fit_elevation_adjusted_ols(
    emissivities: np.ndarray,
    geological_indicators: np.ndarray,
    altitudes_km: np.ndarray,
) -> Tuple[float, float, float, float, float]:
    """Fit OLS regression: eps = alpha + B * G + beta_z * z + u.

    Returns:
        alpha, B, beta_z, se_B, s_residual
    """
    y = np.asarray(emissivities, dtype=np.float64)
    G = np.asarray(geological_indicators, dtype=np.float64)
    z = np.asarray(altitudes_km, dtype=np.float64)

    X = np.column_stack([np.ones_like(y), G, z])
    df = len(y) - X.shape[1]

    beta, _, _, _ = np.linalg.lstsq(X, y, rcond=None)
    y_pred = X @ beta
    residuals = y - y_pred
    s_sq = float(np.sum(residuals**2) / df)
    s_residual = float(np.sqrt(s_sq))

    inv_XtX = np.linalg.inv(X.T @ X)
    se_B = float(np.sqrt(s_sq * inv_XtX[1, 1]))

    return float(beta[0]), float(beta[1]), float(beta[2]), se_B, s_residual


def run_sequential_inversion(
    surr: FootprintSurrogateModel,
    y_meas: np.ndarray,
    mu_c: float,
    sigma_c: float,
) -> float:
    """Run sequential 1.02 um optimal estimation using 1.74 um cloud prior."""
    class _Eval:
        def __init__(self, parent):
            self.parent = parent
        def evaluate(self, state: RetrievalState) -> np.ndarray:
            return self.parent.evaluate_nominal(state)

    cfg = RetrievalConfig(
        prior_state=RetrievalState(emissivity=0.85, ln_cloud_scale=mu_c),
        prior_emissivity_std=0.20,
        prior_ln_cloud_std=sigma_c,
        ner_floor=1.0e-3,
        relative_radiometric_err=0.10,
        max_iterations=5,
        initial_gamma=1.0,
        convergence_step_tol=0.01,
        convergence_cost_tol=0.01,
    )
    res = solve_optimal_estimation(_Eval(surr), y_meas, cfg)
    return float(res.retrieved_state.emissivity)


def evaluate_grid_worker(args_tuple: Tuple) -> Dict[str, Any]:
    """Worker task evaluating one grid point for Calibration or Validation."""
    (
        split_name,
        delta_true,
        base_eps,
        seed_base,
        surrogates_pkl_path,
        support_indices,
        support_G,
        support_alts,
        cloud_fields_support,
    ) = args_tuple

    # Load surrogates inside worker
    with open(surrogates_pkl_path, "rb") as f:
        surrogates = pickle.load(f)

    n_support = len(support_indices)
    b_values = np.zeros(R_PER_GRID)
    se_b_values = np.zeros(R_PER_GRID)
    alpha_values = np.zeros(R_PER_GRID)
    beta_z_values = np.zeros(R_PER_GRID)

    for r in range(R_PER_GRID):
        rng = np.random.default_rng(seed=seed_base + r * 701)
        eps_ret = np.zeros(n_support)

        for i in range(n_support):
            surr = surrogates[i]
            cloud_pert = cloud_fields_support[i, r]
            cloud_mult = CLOUD_BASE_PERTURBATION + cloud_pert

            # True emissivity for this footprint
            eps_true = (base_eps + delta_true) if support_G[i] == 1.0 else base_eps
            eps_true = float(np.clip(eps_true, 0.05, 1.0))

            # Forward radiance in Nature
            y_nat = surr.evaluate_nature(eps_true, cloud_mult)
            sig_meas = 1.0e-3 + 0.10 * y_nat
            y_syn = y_nat + rng.normal(0.0, sig_meas)

            # Sequential 1.74 um cloud sounding:
            # Measures c_true = ln(cloud_mult) with atmospheric posterior uncertainty sigma_c
            c_true = float(np.log(max(cloud_mult, 1e-4)))
            mu_c = float(c_true + rng.normal(0.0, SIGMA_CLOUD_PRIOR_ATM))
            sigma_c = SIGMA_CLOUD_PRIOR_ATM

            # 1.02 um surface retrieval with informative atmospheric prior
            eps_ret[i] = run_sequential_inversion(surr, y_syn, mu_c, sigma_c)

        a, b, b_z, se_b, _ = fit_elevation_adjusted_ols(eps_ret, support_G, support_alts)
        alpha_values[r] = a
        b_values[r] = b
        beta_z_values[r] = b_z
        se_b_values[r] = se_b

    return {
        "split": split_name,
        "delta_true": delta_true,
        "base_eps": base_eps,
        "b_values": b_values,
        "se_b_values": se_b_values,
        "alpha_values": alpha_values,
        "beta_z_values": beta_z_values,
    }


def compute_delta_method_variance(
    b_val: float,
    var_b_val: float,
    a_hat: float,
    b_hat: float,
    cov_ab: np.ndarray,
) -> float:
    """Calculate variance of Delta_corr = (B - a_hat) / b_hat using first-order Delta method.

    nabla g = (1 / b_hat, -1 / b_hat, -(B - a_hat) / b_hat^2)^T
    Var(Delta_corr) = grad_g^T Cov(B, a_hat, b_hat) grad_g
    """
    var_a = cov_ab[0, 0]
    var_b = cov_ab[1, 1]
    cov_a_b = cov_ab[0, 1]

    term1 = (var_b_val + var_a) / (b_hat ** 2)
    diff = b_val - a_hat
    term2 = (diff ** 2) / (b_hat ** 4) * var_b
    term3 = (2.0 * diff) / (b_hat ** 3) * cov_a_b

    var_delta = term1 + term2 + term3
    return float(max(var_delta, 1e-12))


def plot_figure_14_route_a(
    cal_deltas: np.ndarray,
    cal_b_values: np.ndarray,
    a_hat: float,
    b_hat: float,
    val_results: List[Dict[str, Any]],
    val_metrics: Dict[str, Any],
    obs_b_raw: float,
    obs_se_raw: float,
    obs_delta_corr: float,
    obs_ci_95: Tuple[float, float],
    output_path: Path,
) -> None:
    """Publication Figure 14: Route A Simulation-Calibrated Retrieval and Validation."""
    fig = plt.figure(figsize=(15.5, 10.5))
    gs = fig.add_gridspec(2, 2, height_ratios=[1.1, 1.0], hspace=0.30, wspace=0.25)

    # -------------------------------------------------------------
    # Panel A: Calibration Response Model (B vs Delta_true)
    # -------------------------------------------------------------
    ax_a = fig.add_subplot(gs[0, 0])
    ax_a.scatter(
        cal_deltas,
        cal_b_values,
        color="#2b5c8f",
        alpha=0.35,
        s=20,
        edgecolors="none",
        label=f"Calibration Datasets ($R_{{cal}}={len(cal_b_values)}$)",
    )

    delta_line = np.linspace(-0.08, 0.08, 100)
    b_line = a_hat + b_hat * delta_line
    ax_a.plot(
        delta_line,
        b_line,
        color="#d9381e",
        linewidth=2.5,
        label=f"Fitted Calibration Response:\n$B = ({a_hat:+.4f}) + {b_hat:.3f}\\Delta$ (Atten: {100*(1-b_hat):.1f}%)",
    )
    ax_a.axhline(0, color="gray", linestyle=":", linewidth=0.8)
    ax_a.axvline(0, color="gray", linestyle=":", linewidth=0.8)
    ax_a.set_xlabel("True Injected Contrast ($\\Delta_{\\mathrm{true}}$)", fontsize=11, fontweight="bold")
    ax_a.set_ylabel("Retrieved Elevation-Adjusted Contrast ($B$)", fontsize=11, fontweight="bold")
    ax_a.set_title("Panel A: Calibration Response Model ($R_{\\mathrm{cal}} = 800$)", fontsize=12, fontweight="bold")
    ax_a.grid(True, linestyle="--", alpha=0.5)
    ax_a.legend(loc="upper left", fontsize=9.5, framealpha=0.95)

    # -------------------------------------------------------------
    # Panel B: Independent Validation Recovery (Delta_corr vs Delta_true)
    # -------------------------------------------------------------
    ax_b = fig.add_subplot(gs[0, 1])
    grid_unique = sorted(list(set(GRID_DELTAS)))

    # Collect validation medians and 95% percentiles
    val_true_list = []
    val_median_corr = []
    val_p025_corr = []
    val_p975_corr = []

    for d_val in grid_unique:
        matched = [res for res in val_results if res["delta_true"] == d_val]
        all_d_corr = np.concatenate([m["delta_corr_values"] for m in matched])
        val_true_list.append(d_val)
        val_median_corr.append(np.median(all_d_corr))
        val_p025_corr.append(np.percentile(all_d_corr, 2.5))
        val_p975_corr.append(np.percentile(all_d_corr, 97.5))

    val_true_arr = np.array(val_true_list)
    val_med_arr = np.array(val_median_corr)
    yerr = np.array([val_med_arr - np.array(val_p025_corr), np.array(val_p975_corr) - val_med_arr])

    ax_b.errorbar(
        val_true_arr,
        val_med_arr,
        yerr=yerr,
        fmt="o",
        color="#007a3d",
        ecolor="#007a3d",
        elinewidth=2.0,
        capsize=5,
        capthick=1.5,
        markersize=8,
        label="Validation Median & 95% Interval",
    )
    ax_b.plot(delta_line, delta_line, color="black", linestyle="--", linewidth=1.8, label="Ideal 1:1 Unbiased Recovery")
    ax_b.axhline(0, color="gray", linestyle=":", linewidth=0.8)
    ax_b.axvline(0, color="gray", linestyle=":", linewidth=0.8)
    ax_b.set_xlabel("True Injected Contrast ($\\Delta_{\\mathrm{true}}$)", fontsize=11, fontweight="bold")
    ax_b.set_ylabel("Calibrated Contrast ($\\hat{\\Delta}_{\\mathrm{corr}}$)", fontsize=11, fontweight="bold")
    ax_b.set_title("Panel B: Validation Recovery & Linearity ($R_{\\mathrm{val}} = 800$)", fontsize=12, fontweight="bold")
    ax_b.grid(True, linestyle="--", alpha=0.5)
    ax_b.legend(loc="upper left", fontsize=9.5, framealpha=0.95)

    # -------------------------------------------------------------
    # Panel C: Delta-Method 95% Confidence Interval Coverage
    # -------------------------------------------------------------
    ax_c = fig.add_subplot(gs[1, 0])
    labels = []
    coverages = []
    widths = []

    for item in val_metrics["by_grid_point"]:
        d_val = item["delta_true"]
        b_val = item["base_eps"]
        labels.append(f"$\\Delta$={d_val:+.2f}\n$\\epsilon_0$={b_val:.2f}")
        coverages.append(item["coverage_fraction"] * 100.0)
        widths.append(item["median_interval_width"])

    x_idx = np.arange(len(labels))
    bars = ax_c.bar(x_idx, coverages, color="#3470a3", alpha=0.85, width=0.55, edgecolor="black")
    ax_c.axhline(95.0, color="#d9381e", linestyle="--", linewidth=2.0, label="Nominal 95.0% Target")
    ax_c.set_xticks(x_idx)
    ax_c.set_xticklabels(labels, fontsize=8.5)
    ax_c.set_ylabel("95% CI Coverage (%)", fontsize=11, fontweight="bold")
    ax_c.set_ylim(80, 102)
    ax_c.set_title(
        f"Panel C: Validation Coverage (Overall: {val_metrics['overall']['coverage_fraction']*100:.1f}%)",
        fontsize=12,
        fontweight="bold",
    )
    ax_c.grid(True, linestyle="--", alpha=0.5, axis="y")
    ax_c.legend(loc="lower right", fontsize=9.5)

    # Annotate bar percentages
    for bar in bars:
        h = bar.get_height()
        ax_c.text(bar.get_x() + bar.get_width() / 2.0, h + 0.6, f"{h:.1f}%", ha="center", va="bottom", fontsize=8.5)

    # -------------------------------------------------------------
    # Panel D: Observational Application to Themis Regio
    # -------------------------------------------------------------
    ax_d = fig.add_subplot(gs[1, 1])

    # Plot raw vs calibrated observational contrast distributions
    # Raw observed
    x_d = np.linspace(-0.02, 0.20, 500)
    pdf_raw = stats.norm.pdf(x_d, loc=obs_b_raw, scale=obs_se_raw)
    se_corr = (obs_ci_95[1] - obs_ci_95[0]) / (2.0 * 1.96)
    pdf_corr = stats.norm.pdf(x_d, loc=obs_delta_corr, scale=se_corr)

    ax_d.plot(x_d, pdf_raw, color="#7f7f7f", linestyle="--", linewidth=2.0, label=f"Raw Retrieved $B_{{\\mathrm{{obs}}}}$:\n$+{obs_b_raw:.4f} \\pm {obs_se_raw:.4f}$ (Damped)")
    ax_d.fill_between(x_d, 0, pdf_raw, color="#7f7f7f", alpha=0.15)

    ax_d.plot(x_d, pdf_corr, color="#d9381e", linewidth=2.5, label=f"Simulation-Calibrated $\\hat{{\\Delta}}_{{\\mathrm{{corr}}}}$:\n$\\mathbf{{{obs_delta_corr:+.4f}}}$ [95% CI: ${obs_ci_95[0]:+.4f}, {obs_ci_95[1]:+.4f}$]")
    ax_d.fill_between(x_d, 0, pdf_corr, color="#d9381e", alpha=0.25)
    ax_d.axvline(0, color="black", linestyle=":", linewidth=1.0)

    ax_d.set_xlabel("Plains $-$ Tesserae Emissivity Contrast", fontsize=11, fontweight="bold")
    ax_d.set_ylabel("Posterior Probability Density", fontsize=11, fontweight="bold")
    ax_d.set_title("Panel D: Themis Regio Observational Calibration ($N=89$)", fontsize=12, fontweight="bold")
    ax_d.grid(True, linestyle="--", alpha=0.5)
    ax_d.legend(loc="upper right", fontsize=9.5, framealpha=0.95)

    fig.tight_layout()
    output_path.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(output_path, dpi=300)
    plt.close(fig)


def main() -> int:
    parser = argparse.ArgumentParser(description="Run Task T500 Route A Simulation Calibration.")
    parser.add_argument("--output-dir", type=Path, default=DEFAULT_RUNS_DIR)
    parser.add_argument("--num-workers", type=int, default=8)
    args = parser.parse_args()

    t0 = time.perf_counter()
    print("=" * 80)
    print("TASK T500: Route A - Simulation-Calibrated Retrieval & Independent Validation")
    print(f"Timestamp:       {datetime.now(timezone.utc).isoformat()}")
    print(f"Parallel Workers: {args.num_workers}")
    print("=" * 80)

    # 1. Load Common Elevation Support Datasets
    print("\n[1/6] Ingesting Topography and Filtering Common Support Footprints...")
    if not DEFAULT_T470_NPZ.exists():
        raise FileNotFoundError(f"Missing T470 dataset: {DEFAULT_T470_NPZ}")
    if not DEFAULT_T450_NPZ.exists():
        raise FileNotFoundError(f"Missing T450 dataset: {DEFAULT_T450_NPZ}")

    t470_data = np.load(DEFAULT_T470_NPZ)
    t450_data = np.load(DEFAULT_T450_NPZ)

    support_indices = t470_data["support_indices"]
    support_units = t470_data["support_units"]
    support_alts = t470_data["support_alts_km"]
    n_support = len(support_indices)

    support_G = (support_units == "Regional Volcanic Plains").astype(float)
    n_plains = int(np.sum(support_G == 1.0))
    n_tess = int(np.sum(support_G == 0.0))
    print(f"  Common elevation support: {n_support} footprints ({n_plains} Plains, {n_tess} Tesserae)")

    # Compute pairwise distances for cloud field generation
    with rasterio.open(DEFAULT_MAGELLAN_TIF) as src:
        mag_data = src.read(1)
        base_tasks_all = extract_multi_window_tasks_from_cubes(
            cal_files=DEFAULT_CAL_FILES,
            magellan_src=src,
            magellan_data=mag_data,
        )
    lats_all = np.array([t["lat"] for t in base_tasks_all])
    lons_all = np.array([t["lon"] for t in base_tasks_all])
    dist_km_all = compute_pairwise_distances(lats_all, lons_all)

    # 2. Build Split Ensembles across the 8 Grid Points
    grid_tasks_cal = []
    grid_tasks_val = []

    print("\n[2/6] Generating Split Synthetic Ensembles across Physical Grid...")
    print(f"  Contrasts (Delta): {GRID_DELTAS}")
    print(f"  Baselines (eps_0): {GRID_BASELINES}")
    print(f"  Datasets per grid: R_cal = {R_PER_GRID}, R_val = {R_PER_GRID}")

    grid_idx = 0
    for delta in GRID_DELTAS:
        for base_eps in GRID_BASELINES:
            # Generate distinct cloud fields for Calibration and Validation
            cloud_cal = generate_spatially_correlated_cloud_fields(
                dist_km=dist_km_all,
                n_realizations=R_PER_GRID,
                correlation_length_km=CLOUD_CORRELATION_LENGTH_KM,
                sigma=CLOUD_SIGMA,
                seed=100000 + grid_idx * 1000,
            )[support_indices, :]

            cloud_val = generate_spatially_correlated_cloud_fields(
                dist_km=dist_km_all,
                n_realizations=R_PER_GRID,
                correlation_length_km=CLOUD_CORRELATION_LENGTH_KM,
                sigma=CLOUD_SIGMA,
                seed=500000 + grid_idx * 1000,
            )[support_indices, :]

            grid_tasks_cal.append((
                "Calibration",
                delta,
                base_eps,
                110000 + grid_idx * 2000,
                DEFAULT_SURROGATES_PKL,
                support_indices,
                support_G,
                support_alts,
                cloud_cal,
            ))

            grid_tasks_val.append((
                "Validation",
                delta,
                base_eps,
                550000 + grid_idx * 2000,
                DEFAULT_SURROGATES_PKL,
                support_indices,
                support_G,
                support_alts,
                cloud_val,
            ))
            grid_idx += 1

    # 3. Execute Calibration Ensemble
    print(f"\n[3/6] Running Inversion on Calibration Ensemble (8 grid points x {R_PER_GRID} = 800 datasets)...")
    t_cal_start = time.perf_counter()
    with mp.Pool(processes=args.num_workers) as pool:
        cal_results = pool.map(evaluate_grid_worker, grid_tasks_cal)
    print(f"  Calibration ensemble completed in {time.perf_counter() - t_cal_start:.1f}s.")

    # Flatten calibration data
    cal_deltas_all = []
    cal_b_all = []
    cal_se_b_all = []

    for res in cal_results:
        d = res["delta_true"]
        b_vals = res["b_values"]
        se_vals = res["se_b_values"]
        for b_v, se_v in zip(b_vals, se_vals):
            cal_deltas_all.append(d)
            cal_b_all.append(b_v)
            cal_se_b_all.append(se_v)

    cal_deltas_arr = np.array(cal_deltas_all, dtype=np.float64)
    cal_b_arr = np.array(cal_b_all, dtype=np.float64)
    cal_se_b_arr = np.array(cal_se_b_all, dtype=np.float64)

    # Fit Linear Calibration Response Model: B = a + b * Delta + eta
    X_cal = np.column_stack([np.ones_like(cal_deltas_arr), cal_deltas_arr])
    beta_cal, _, _, _ = np.linalg.lstsq(X_cal, cal_b_arr, rcond=None)
    a_hat = float(beta_cal[0])
    b_hat = float(beta_cal[1])

    y_cal_pred = X_cal @ beta_cal
    res_cal = cal_b_arr - y_cal_pred
    df_cal = len(cal_b_arr) - 2
    s_sq_cal = float(np.sum(res_cal**2) / df_cal)
    cov_ab = s_sq_cal * np.linalg.inv(X_cal.T @ X_cal)
    se_a_hat = float(np.sqrt(cov_ab[0, 0]))
    se_b_hat = float(np.sqrt(cov_ab[1, 1]))

    attenuation_cal = float(1.0 - b_hat)

    print("\n---------------- CALIBRATION RESPONSE MODEL ----------------")
    print(f"  Linear Response: B = a_hat + b_hat * Delta")
    print(f"  Intercept (a_hat):   {a_hat:+.6f} +/- {se_a_hat:.6f}")
    print(f"  Slope (b_hat):       {b_hat:.6f} +/- {se_b_hat:.6f}")
    print(f"  Cov(a_hat, b_hat):   {cov_ab[0, 1]:.6e}")
    print(f"  Amplitude Attenuation: {attenuation_cal * 100:.2f}%")
    print("------------------------------------------------------------")

    # 4. Execute Independent Validation Ensemble
    print(f"\n[4/6] Running Inversion on Validation Ensemble (8 grid points x {R_PER_GRID} = 800 datasets)...")
    t_val_start = time.perf_counter()
    with mp.Pool(processes=args.num_workers) as pool:
        val_results = pool.map(evaluate_grid_worker, grid_tasks_val)
    print(f"  Validation ensemble completed in {time.perf_counter() - t_val_start:.1f}s.")

    # Evaluate Validation Performance using Delta Method
    print("\n[5/6] Evaluating Calibration Performance on Independent Validation Ensemble...")
    val_metrics_by_grid = []
    all_val_biases = []
    all_val_covered = []
    all_val_widths = []

    for res in val_results:
        d_true = res["delta_true"]
        b_base = res["base_eps"]
        b_vals = res["b_values"]
        se_b_vals = res["se_b_values"]

        d_corr_list = []
        var_d_corr_list = []
        covered_list = []
        width_list = []
        reject_null_list = []

        for b_v, se_b_v in zip(b_vals, se_b_vals):
            # Apply frozen correction
            d_corr = float((b_v - a_hat) / b_hat)
            var_d_corr = compute_delta_method_variance(
                b_val=b_v,
                var_b_val=float(se_b_v ** 2),
                a_hat=a_hat,
                b_hat=b_hat,
                cov_ab=cov_ab,
            )
            se_d_corr = float(np.sqrt(var_d_corr))

            # 95% Confidence Interval using Delta method
            ci_low = d_corr - 1.96 * se_d_corr
            ci_high = d_corr + 1.96 * se_d_corr
            width = ci_high - ci_low

            d_corr_list.append(d_corr)
            var_d_corr_list.append(var_d_corr)
            width_list.append(width)

            is_covered = bool(ci_low <= d_true <= ci_high)
            covered_list.append(is_covered)

            # Hypothesis test
            if d_true > 0:
                reject_null_list.append(ci_low > 0.0)  # Power
            elif d_true == 0:
                reject_null_list.append(ci_low > 0.0 or ci_high < 0.0)  # FPR
            else:
                reject_null_list.append(ci_high < 0.0)

        res["delta_corr_values"] = np.array(d_corr_list)
        res["var_delta_corr_values"] = np.array(var_d_corr_list)

        median_bias = float(np.median(np.array(d_corr_list) - d_true))
        coverage_frac = float(np.mean(covered_list))
        median_width = float(np.median(width_list))
        rejection_frac = float(np.mean(reject_null_list))

        val_metrics_by_grid.append({
            "delta_true": d_true,
            "base_eps": b_base,
            "median_bias": median_bias,
            "coverage_fraction": coverage_frac,
            "coverage_percentage": coverage_frac * 100.0,
            "median_interval_width": median_width,
            "rejection_frequency": rejection_frac,
        })

        all_val_biases.extend([dc - d_true for dc in d_corr_list])
        all_val_covered.extend(covered_list)
        all_val_widths.extend(width_list)

    overall_bias = float(np.median(all_val_biases))
    overall_coverage = float(np.mean(all_val_covered))
    overall_width = float(np.median(all_val_widths))

    print("\n---------------- VALIDATION PERFORMANCE METRICS ----------------")
    print(f"Overall Validation Summary ($R_{{val}} = 800$ independent datasets):")
    print(f"  - Overall Median Bias:           {overall_bias:+.6f}")
    print(f"  - Overall 95% CI Coverage:       {overall_coverage * 100:.1f}% (Nominal: 95.0%)")
    print(f"  - Overall Median Interval Width: {overall_width:.4f}")
    print("\nBreakdown by Physical Grid Point:")
    for item in val_metrics_by_grid:
        d = item["delta_true"]
        b = item["base_eps"]
        bias = item["median_bias"]
        cov = item["coverage_percentage"]
        wid = item["median_interval_width"]
        rej = item["rejection_frequency"] * 100.0
        rej_label = "Power" if d > 0 else ("FPR" if d == 0 else "Neg Power")
        print(f"  Delta={d:+.2f}, eps_0={b:.2f} | Bias: {bias:+.4f} | Coverage: {cov:5.1f}% | Width: {wid:.4f} | {rej_label}: {rej:5.1f}%")
    print("----------------------------------------------------------------")

    # 5. Observational Application to Themis Regio
    print("\n[6/6] Applying Simulation-Calibrated Sequential Estimator to Themis Regio...")
    eps_real_102 = t450_data["emissivity_102"][support_indices]

    # In Themis Regio, extract 1.74 um cloud posterior for each footprint
    cubes = {cal.stem: load_virtis_m_cube(cal) for cal in DEFAULT_CAL_FILES}
    supp_tasks = [base_tasks_all[i] for i in support_indices]

    rads_174 = []
    for t in supp_tasks:
        c = cubes[t["orbit_id"]]
        waves = c.spectral_calibration.wavelengths_um
        m174 = (waves >= 1.70) & (waves <= 1.78)
        spectrum_174 = c.radiance[t["line"], t["sample"], m174]
        rads_174.append(float(np.nanmean(spectrum_174)))

    rads_174_arr = np.array(rads_174)
    mean_rad_174 = float(np.mean(rads_174_arr))

    # Sequential cloud prior for real footprints: mu_c = -ln(I / I_bar) / 1.5
    # with 1-sigma uncertainty 0.08
    with open(DEFAULT_SURROGATES_PKL, "rb") as f:
        surrogates = pickle.load(f)

    eps_real_seq = np.zeros(n_support)
    for i in range(n_support):
        surr = surrogates[i]
        mu_c_i = float(-np.log(max(rads_174_arr[i] / mean_rad_174, 0.1)) / 1.5)
        # Invert with observed 1.02 um radiance
        y_obs_102 = np.array(supp_tasks[i]["y_obs_1.02um"], dtype=np.float64)
        eps_real_seq[i] = run_sequential_inversion(surr, y_obs_102, mu_c_i, SIGMA_CLOUD_PRIOR_ATM)

    # Fit observational elevation-adjusted regression
    real_alpha, real_b_raw, real_beta_z, real_se_b_raw, _ = fit_elevation_adjusted_ols(
        eps_real_seq, support_G, support_alts
    )

    # Apply frozen calibration to observational contrast
    obs_delta_corr = float((real_b_raw - a_hat) / b_hat)
    obs_var_delta_corr = compute_delta_method_variance(
        b_val=real_b_raw,
        var_b_val=float(real_se_b_raw ** 2),
        a_hat=a_hat,
        b_hat=b_hat,
        cov_ab=cov_ab,
    )
    obs_se_delta_corr = float(np.sqrt(obs_var_delta_corr))
    obs_ci_95 = (
        float(obs_delta_corr - 1.96 * obs_se_delta_corr),
        float(obs_delta_corr + 1.96 * obs_se_delta_corr),
    )

    print("\n================== THEMIS REGIO FINAL ESTIMATES ==================")
    print(f"  Raw Retrieved Geological Contrast (B_obs): +{real_b_raw:.4f} +/- {real_se_b_raw:.4f}")
    print(f"  Calibration Parameters:                    a_hat = {a_hat:+.4f}, b_hat = {b_hat:.4f}")
    print(f"  Bias-Corrected Geological Contrast (Delta_corr,obs): +{obs_delta_corr:.4f}")
    print(f"  Delta-Method Standard Error:               +/- {obs_se_delta_corr:.4f}")
    print(f"  Delta-Method 95% Confidence Interval:      [{obs_ci_95[0]:+.4f}, {obs_ci_95[1]:+.4f}]")
    print("==================================================================")

    # 6. Save Data Artifacts
    args.output_dir.mkdir(parents=True, exist_ok=True)
    val_summary = {
        "overall": {
            "num_datasets": len(all_val_biases),
            "median_bias": overall_bias,
            "coverage_fraction": overall_coverage,
            "coverage_percentage": overall_coverage * 100.0,
            "median_interval_width": overall_width,
        },
        "by_grid_point": val_metrics_by_grid,
    }

    summary_data = {
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "task": "T500 (Route A: Simulation-Calibrated Retrieval)",
        "calibration": {
            "num_datasets": len(cal_b_arr),
            "a_hat": a_hat,
            "se_a_hat": se_a_hat,
            "b_hat": b_hat,
            "se_b_hat": se_b_hat,
            "cov_ab": [[float(cov_ab[0, 0]), float(cov_ab[0, 1])], [float(cov_ab[1, 0]), float(cov_ab[1, 1])]],
            "amplitude_attenuation_percentage": attenuation_cal * 100.0,
        },
        "validation": val_summary,
        "observational_themis_regio": {
            "n_footprints": n_support,
            "n_plains": n_plains,
            "n_tesserae": n_tess,
            "raw_retrieved_contrast_B": real_b_raw,
            "raw_standard_error_B": real_se_b_raw,
            "corrected_contrast_delta": obs_delta_corr,
            "delta_method_standard_error": obs_se_delta_corr,
            "delta_method_ci_95": list(obs_ci_95),
            "elevation_slope_beta_z": real_beta_z,
            "intercept_alpha": real_alpha,
        },
    }

    summary_json_path = args.output_dir / "t500_route_a_summary.json"
    with open(summary_json_path, "w", encoding="utf-8") as f:
        json.dump(summary_data, f, indent=2)
    print(f"\nSaved summary JSON to: {summary_json_path}")

    npz_path = args.output_dir / "t500_route_a_data.npz"
    np.savez_compressed(
        npz_path,
        cal_deltas=cal_deltas_arr,
        cal_b_values=cal_b_arr,
        cal_se_b_values=cal_se_b_arr,
        cov_ab=cov_ab,
        obs_eps_seq=eps_real_seq,
    )
    print(f"Saved dataset NPZ to: {npz_path}")

    # 7. Render Publication Figure 14
    fig14_path = args.output_dir / "fig14_simulation_calibrated_retrieval.png"
    print(f"\nRendering Publication Figure 14 to: {fig14_path}...")
    plot_figure_14_route_a(
        cal_deltas=cal_deltas_arr,
        cal_b_values=cal_b_arr,
        a_hat=a_hat,
        b_hat=b_hat,
        val_results=val_results,
        val_metrics=val_summary,
        obs_b_raw=real_b_raw,
        obs_se_raw=real_se_b_raw,
        obs_delta_corr=obs_delta_corr,
        obs_ci_95=obs_ci_95,
        output_path=fig14_path,
    )
    print(f"Figure 14 rendered at 300 DPI.")
    print(f"\nTask T500 completed in {time.perf_counter() - t0:.1f}s.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
