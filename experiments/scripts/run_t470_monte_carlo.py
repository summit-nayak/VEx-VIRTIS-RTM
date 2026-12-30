#!/usr/bin/env python3
"""True Monte Carlo Ensemble & Elevation-Adjusted Regression (T470).

Addresses planetary editor/reviewer critiques by:
1. Restricting footprints strictly to the common elevation support range (+0.52 km to +1.84 km)
   and fitting an elevation-adjusted spatial regression model:
       eps_hat_i = alpha + beta_geo * G_i + beta_z * z_i + u_i
   where G_i is a binary geological indicator (Plains = 1, Tesserae = 0) and z_i is Magellan altitude.
2. Generating a True Monte Carlo Ensemble of R = 100 independent synthetic datasets for:
   - Structured Null (epsilon_true = 0.80 globally)
   - Nonzero Injection (epsilon_true = 0.86 Plains, 0.80 Tesserae, Delta eps_true = 0.060)
   Each with:
   - Elevation-dependent thermal perturbation: Delta T_surf(z) = -2.5 K/km * z
   - Elevation-dependent continuum opacity scaling: k_core(z) = k_core,nom * (1.08 + 0.015 * z)
   - Spatially correlated cloud fields (L_corr = 300 km, sigma_cloud = 0.06) via Cholesky decomposition
   - 10% VIRTIS radiometric Gaussian noise.
3. Quantifying:
   - Real data elevation-adjusted geological contrast (beta_geo)
   - Exact amplitude attenuation fraction from the nonzero ensemble
   - One-sided Monte Carlo p-value: p_hat = (1 + sum(beta_geo,null >= beta_geo,obs)) / (R + 1)
4. Generating Publication Figure 13 (results/runs/fig13_monte_carlo_ensemble.png).

Usage:
    python experiments/scripts/run_t470_monte_carlo.py --num-realizations 100 --num-workers 8
"""

from __future__ import annotations

import argparse
from datetime import datetime, timezone
import json
import multiprocessing as mp
import os
from pathlib import Path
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
from scipy.interpolate import RegularGridInterpolator

from venus_rt.aerosol import (
    ModalSizeDistribution,
    SulfuricAcidRefractiveIndex,
    VenusAerosolModel,
    generate_aerosol_lookup_table,
)
from venus_rt.atmosphere import build_venus_atmosphere
from venus_rt.forward import (
    VenusNightsideForwardConfig,
    VenusNightsideForwardModel,
)
from venus_rt.pds.data_models import VIRTISPixelGeometry
from venus_rt.retrieval import (
    RetrievalConfig,
    RetrievalResult,
    RetrievalState,
    ScaledAerosolModel,
    VIRTISForwardModelWrapper,
    WINDOW_CONFIGS,
    solve_optimal_estimation,
)
from venus_rt.spectroscopy import (
    CalibratedWindowContinuumModel,
    compute_continuum_optical_depth,
)

import sys
REPO_ROOT = Path(__file__).resolve().parents[2]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from experiments.scripts.run_t420_multi_window_mosaic import (
    extract_multi_window_tasks_from_cubes,
)

DEFAULT_DATA_DIR = REPO_ROOT / "data"
DEFAULT_RUNS_DIR = REPO_ROOT / "results" / "runs"
DEFAULT_MAGELLAN_TIF = (
    DEFAULT_DATA_DIR / "magellan" / "Venus_Magellan_Topography_Global_4641m_v02.tif"
)
DEFAULT_CAL_FILES = [
    DEFAULT_DATA_DIR / "virtis" / "VI0112_01.CAL",
    DEFAULT_DATA_DIR / "virtis" / "VI0113_01.CAL",
    DEFAULT_DATA_DIR / "virtis" / "VI0114_01.CAL",
]
DEFAULT_T450_DATA = DEFAULT_RUNS_DIR / "t450_geological_polygons_data.npz"

VENUS_RADIUS_KM = 6051.8
NOMINAL_SURFACE_TEMP_K = 735.3
LAPSE_RATE_PERTURBATION_K_PER_KM = -2.5
CONTINUUM_BASE_PERTURBATION = 1.08
CONTINUUM_ALT_SLOPE_PER_KM = 0.015
CLOUD_BASE_PERTURBATION = 1.05
CLOUD_CORRELATION_LENGTH_KM = 300.0
CLOUD_SIGMA = 0.06

# True emissivities for T470
TRUE_EPS_NULL = 0.800
TRUE_EPS_INJ_PLAINS = 0.860
TRUE_EPS_INJ_TESSERAE = 0.800
TRUE_INJECTED_CONTRAST = TRUE_EPS_INJ_PLAINS - TRUE_EPS_INJ_TESSERAE  # 0.0600

# Common elevation support range
SUPPORT_Z_MIN_KM = 0.52
SUPPORT_Z_MAX_KM = 1.84


def compute_pairwise_distances(lats_deg: np.ndarray, lons_deg: np.ndarray) -> np.ndarray:
    """Compute spherical great-circle distances (km) on Venus sphere."""
    lats_rad = np.radians(lats_deg)
    lons_rad = np.radians(lons_deg)
    dlat = lats_rad[:, None] - lats_rad[None, :]
    dlon = lons_rad[:, None] - lons_rad[None, :]
    a = (
        np.sin(dlat / 2.0) ** 2
        + np.cos(lats_rad[:, None]) * np.cos(lats_rad[None, :]) * np.sin(dlon / 2.0) ** 2
    )
    dist_km = 2.0 * VENUS_RADIUS_KM * np.arcsin(np.sqrt(np.clip(a, 0.0, 1.0)))
    return dist_km


def generate_spatially_correlated_cloud_fields(
    dist_km: np.ndarray,
    n_realizations: int,
    correlation_length_km: float = CLOUD_CORRELATION_LENGTH_KM,
    sigma: float = CLOUD_SIGMA,
    seed: int = 101,
) -> np.ndarray:
    """Generate R realizations of spatially correlated cloud perturbations across N points.

    Returns array of shape (N, R).
    """
    n = len(dist_km)
    cov = np.exp(-dist_km / correlation_length_km) + np.eye(n) * 1.0e-4
    chol_l = np.linalg.cholesky(cov)

    rng = np.random.default_rng(seed)
    white_noise = rng.normal(size=(n, n_realizations))
    correlated_fields = sigma * (chol_l @ white_noise)
    return correlated_fields


def fit_elevation_adjusted_regression(
    emissivities: np.ndarray,
    geological_indicators: np.ndarray,
    altitudes_km: np.ndarray,
) -> Tuple[float, float, float, float]:
    """Fit OLS regression: eps = alpha + beta_geo * G + beta_z * z + u.

    Returns:
        alpha, beta_geo, beta_z, unadjusted_difference
    """
    y = np.asarray(emissivities, dtype=np.float64)
    G = np.asarray(geological_indicators, dtype=np.float64)
    z = np.asarray(altitudes_km, dtype=np.float64)

    X = np.column_stack([np.ones_like(y), G, z])
    beta, residuals, rank, s = np.linalg.lstsq(X, y, rcond=None)
    alpha = float(beta[0])
    beta_geo = float(beta[1])
    beta_z = float(beta[2])

    # Unadjusted difference
    plains_mask = G == 1.0
    tess_mask = G == 0.0
    unadj = float(np.mean(y[plains_mask]) - np.mean(y[tess_mask]))

    return alpha, beta_geo, beta_z, unadj


class FootprintSurrogateModel:
    """High-precision surrogate forward model and optimal estimation evaluator for one footprint."""

    def __init__(
        self,
        nominal_wrapper: VIRTISForwardModelWrapper,
        nature_wrapper_builder: Any,
        ch_waves: np.ndarray,
        z_km: float,
        unit: str,
    ) -> None:
        self.ch_waves = ch_waves
        self.z_km = z_km
        self.unit = unit

        # 1. Build nominal retrieval surrogate grid
        # Emissivity [0.30, 1.00] (spacing 0.10), ln_s [-0.40, +0.40]
        self.eps_grid = np.linspace(0.30, 1.00, 8)
        self.ln_s_grid = np.linspace(-0.40, 0.40, 5)

        nom_vals = np.zeros((len(self.eps_grid), len(self.ln_s_grid), len(ch_waves)))
        for i, ep in enumerate(self.eps_grid):
            for j, lns in enumerate(self.ln_s_grid):
                nom_vals[i, j, :] = nominal_wrapper.evaluate(
                    RetrievalState(emissivity=ep, ln_cloud_scale=lns)
                )

        self._nom_interp = RegularGridInterpolator(
            (self.eps_grid, self.ln_s_grid), nom_vals, method="cubic"
        )

        # 2. Build Nature surrogate grid
        # In Nature: cloud_mult = CLOUD_BASE_PERTURBATION + cloud_pert (nominally ~1.05)
        self.cloud_mult_grid = np.linspace(0.80, 1.30, 5)
        nat_vals = np.zeros((len(self.eps_grid), len(self.cloud_mult_grid), len(ch_waves)))

        for i, ep in enumerate(self.eps_grid):
            for j, cmult in enumerate(self.cloud_mult_grid):
                nat_wrapper = nature_wrapper_builder(cmult)
                nat_vals[i, j, :] = nat_wrapper.evaluate(
                    RetrievalState(emissivity=ep, ln_cloud_scale=0.0)
                )

        self._nat_interp = RegularGridInterpolator(
            (self.eps_grid, self.cloud_mult_grid), nat_vals, method="cubic"
        )

    def evaluate_nominal(self, state: RetrievalState) -> np.ndarray:
        ep_lo, ep_hi = float(self.eps_grid[0]), float(self.eps_grid[-1])
        ep = np.clip(float(state.emissivity), ep_lo, ep_hi)
        lns = np.clip(float(state.ln_cloud_scale), -0.40, 0.40)
        return self._nom_interp([ep, lns])[0]

    def evaluate_nature(self, eps_true: float, cloud_mult: float) -> np.ndarray:
        ep_lo, ep_hi = float(self.eps_grid[0]), float(self.eps_grid[-1])
        ep = np.clip(float(eps_true), ep_lo, ep_hi)
        cm = np.clip(float(cloud_mult), 0.80, 1.30)
        return self._nat_interp([ep, cm])[0]

    def invert(self, y_obs: np.ndarray, config: RetrievalConfig) -> float:
        """Run standard Bayesian optimal estimation on synthetic measurement."""
        class _Evaluator:
            def __init__(self, parent):
                self.parent = parent
            def evaluate(self, state: RetrievalState) -> np.ndarray:
                return self.parent.evaluate_nominal(state)

        evaluator = _Evaluator(self)
        res = solve_optimal_estimation(evaluator, y_obs, config)
        return float(res.retrieved_state.emissivity)


def _init_surrogate_worker(task_data: dict) -> FootprintSurrogateModel:
    """Build surrogate model for one footprint."""
    wkey = task_data["window"]
    task = task_data["task"]
    unit = task_data["unit"]
    z_km = task_data["magellan_alt_km"]
    nit_val = int(task_data.get("nit", 100))
    if nit_val >= 50:
        from experiments.scripts.fast_thermal_solver import enable_exact_sparse_solver
        enable_exact_sparse_solver(min_nit=50)
    em = task["emission_angle"]
    inc = task["incidence_angle"]
    lat = task["lat"]
    lon = task["lon"]

    ch_waves = np.array(task[f"channels_{wkey}"], dtype=np.float64)
    ch_wns = 10000.0 / ch_waves
    nom_cloud_scale = WINDOW_CONFIGS[wkey].default_aerosol_scale

    geom = VIRTISPixelGeometry(
        latitude_deg=lat,
        longitude_deg=lon,
        incidence_angle_deg=inc,
        emission_angle_deg=em,
        phase_angle_deg=task["phase_angle"],
        surface_elevation_m=task["virtis_elevation_m"],
    )

    atm = build_venus_atmosphere()
    cont_nom = CalibratedWindowContinuumModel.for_window(WINDOW_CONFIGS[wkey].continuum_window)
    gas_tau_nom = compute_continuum_optical_depth(atm.layers, ch_wns, model=cont_nom)

    pw = SulfuricAcidRefractiveIndex.from_palmer_williams_1975()
    lut_grid = np.linspace(8000.0, 10000.0, 11)
    modes = [
        ModalSizeDistribution.mode_1(),
        ModalSizeDistribution.mode_2(),
        ModalSizeDistribution.mode_3(),
    ]
    table = generate_aerosol_lookup_table(
        wavenumbers_cm_inv=lut_grid,
        refractive_index=pw,
        modes=modes,
        n_radii=30,
        n_moments=8,
    )
    raw_aer = VenusAerosolModel(lookup_table=table)

    # Nominal forward model wrapper
    scaled_aer_nom = ScaledAerosolModel(raw_aer, scale_factor=nom_cloud_scale)
    fc_nom = VenusNightsideForwardConfig(
        atmosphere=atm,
        aerosol_model=scaled_aer_nom,
        surface_emissivity=0.85,
        surface_temperature_k=NOMINAL_SURFACE_TEMP_K,
        emission_angle_deg=em,
        ng1=4,
        nit=nit_val,
        dtau_max=0.30,
    )
    wrapper_nom = VIRTISForwardModelWrapper(
        VenusNightsideForwardModel(fc_nom),
        ch_waves,
        geometry=geom,
        gas_optical_depth=gas_tau_nom,
    )

    # Nature builder
    t_surf_nature = NOMINAL_SURFACE_TEMP_K + LAPSE_RATE_PERTURBATION_K_PER_KM * z_km
    cont_scaling_nature = CONTINUUM_BASE_PERTURBATION + CONTINUUM_ALT_SLOPE_PER_KM * z_km
    gas_tau_nature = gas_tau_nom * cont_scaling_nature

    def nature_wrapper_builder(cloud_mult: float) -> VIRTISForwardModelWrapper:
        scaled_aer_nat = ScaledAerosolModel(raw_aer, scale_factor=nom_cloud_scale * cloud_mult)
        fc_nat = VenusNightsideForwardConfig(
            atmosphere=atm,
            aerosol_model=scaled_aer_nat,
            surface_emissivity=0.80,
            surface_temperature_k=t_surf_nature,
            emission_angle_deg=em,
            ng1=4,
            nit=nit_val,
            dtau_max=0.30,
        )
        return VIRTISForwardModelWrapper(
            VenusNightsideForwardModel(fc_nat),
            ch_waves,
            geometry=geom,
            gas_optical_depth=gas_tau_nature,
        )

    surrogate = FootprintSurrogateModel(
        nominal_wrapper=wrapper_nom,
        nature_wrapper_builder=nature_wrapper_builder,
        ch_waves=ch_waves,
        z_km=z_km,
        unit=unit,
    )
    return surrogate


def plot_figure_13_monte_carlo_ensemble(
    real_alts_km: np.ndarray,
    real_eps_obs: np.ndarray,
    real_units: np.ndarray,
    real_alpha: float,
    real_beta_geo: float,
    real_beta_z: float,
    real_unadj_diff: float,
    null_beta_geos: np.ndarray,
    inj_beta_geos: np.ndarray,
    p_value: float,
    attenuation_fraction: float,
    output_path: Path,
) -> None:
    """Publication Figure 13: Monte Carlo Null Ensemble, Injected Recovery, and Elevation-Adjusted Regression."""
    fig = plt.figure(figsize=(15.0, 9.2))
    gs = fig.add_gridspec(2, 2, height_ratios=[1.15, 1.0], hspace=0.32, wspace=0.25)

    # -------------------------------------------------------------
    # Panel A: Real Data Elevation-Adjusted Regression in Common Support
    # -------------------------------------------------------------
    ax_a = fig.add_subplot(gs[0, :])
    plains_mask = real_units == "Regional Volcanic Plains"
    tess_mask = real_units == "Highland Tesserae"

    ax_a.scatter(
        real_alts_km[plains_mask],
        real_eps_obs[plains_mask],
        color="#2b5c8f",
        alpha=0.85,
        s=65,
        edgecolors="white",
        linewidth=0.8,
        label=f"Regional Volcanic Plains ($N={np.sum(plains_mask)}$, $G_i=1$)",
        zorder=4,
    )
    ax_a.scatter(
        real_alts_km[tess_mask],
        real_eps_obs[tess_mask],
        color="#d95f02",
        marker="^",
        alpha=0.90,
        s=85,
        edgecolors="black",
        linewidth=0.9,
        label=f"Highland Tesserae ($N={np.sum(tess_mask)}$, $G_i=0$)",
        zorder=5,
    )

    z_line = np.linspace(SUPPORT_Z_MIN_KM, SUPPORT_Z_MAX_KM, 100)
    eps_plains_fit = real_alpha + real_beta_geo * 1.0 + real_beta_z * z_line
    eps_tess_fit = real_alpha + real_beta_geo * 0.0 + real_beta_z * z_line

    ax_a.plot(z_line, eps_plains_fit, color="#2b5c8f", linestyle="-", linewidth=2.5,
              label=f"Plains Adjusted Fit: $\\hat{{\\epsilon}} = {real_alpha + real_beta_geo:.3f} + ({real_beta_z:.4f}) z$")
    ax_a.plot(z_line, eps_tess_fit, color="#d95f02", linestyle="-", linewidth=2.5,
              label=f"Tesserae Adjusted Fit: $\\hat{{\\epsilon}} = {real_alpha:.3f} + ({real_beta_z:.4f}) z$")

    # Annotate delta_geo gap
    mid_z = 1.18
    y_p = real_alpha + real_beta_geo * 1.0 + real_beta_z * mid_z
    y_t = real_alpha + real_beta_geo * 0.0 + real_beta_z * mid_z
    ax_a.annotate(
        "",
        xy=(mid_z, y_p),
        xytext=(mid_z, y_t),
        arrowprops=dict(arrowstyle="<->", color="#b2182b", lw=2.2),
    )
    ax_a.text(
        mid_z + 0.03,
        (y_p + y_t) / 2.0,
        f"Elevation-Adjusted Geological Contrast\n$\\beta_{{\\mathrm{{geo}}}} = +{real_beta_geo:.4f}$\n(Unadjusted $\\Delta\\epsilon = +{real_unadj_diff:.4f}$)",
        fontsize=9.8,
        fontweight="bold",
        color="#b2182b",
        va="center",
        bbox=dict(boxstyle="round,pad=0.35", facecolor="#ffffff", edgecolor="#b2182b", alpha=0.92),
    )

    ax_a.set_xlabel("Magellan Topographic Altitude ($z$, km)", fontsize=11, fontweight="bold")
    ax_a.set_ylabel("Retrieved 1.02 µm Surface Emissivity ($\\hat{\\epsilon}$)", fontsize=11, fontweight="bold")
    ax_a.set_xlim(0.45, 1.90)
    ax_a.set_ylim(0.70, 0.95)
    ax_a.grid(True, linestyle="--", alpha=0.45)
    ax_a.legend(loc="upper right", fontsize=9.2, framealpha=0.92)
    ax_a.set_title(
        "Panel A: Elevation-Adjusted Spatial Regression Model within Common Support $[+0.52, +1.84]\\ \\mathrm{km}$\n"
        "$\\hat{\\epsilon}_i = \\alpha + \\beta_{\\mathrm{geo}} G_i + \\beta_z z_i + u_i$  |  Decoupling Topographic Confounding from Geological Contrast",
        fontsize=11.5,
        fontweight="bold",
        loc="left",
    )

    # -------------------------------------------------------------
    # Panel B: Monte Carlo Null Ensemble vs. Real Observed Contrast
    # -------------------------------------------------------------
    ax_b = fig.add_subplot(gs[1, 0])
    counts_null, bins_null, _ = ax_b.hist(
        null_beta_geos,
        bins=15,
        color="#2b5c8f",
        alpha=0.65,
        edgecolor="black",
        density=True,
        label=f"Null Ensemble ($R={len(null_beta_geos)}$)\n$\\epsilon_{{\\mathrm{{true}}}} = 0.80$ flat",
    )

    # KDE fit
    kde_null = stats.gaussian_kde(null_beta_geos)
    x_k_null = np.linspace(np.min(null_beta_geos) - 0.01, np.max(null_beta_geos) + 0.01, 200)
    ax_b.plot(x_k_null, kde_null(x_k_null), color="#1b3c5f", lw=2.5)

    # Observed beta_geo marker
    ax_b.axvline(
        real_beta_geo,
        color="#b2182b",
        linestyle="--",
        linewidth=2.5,
        label=f"Observed $\\beta_{{\\mathrm{{geo}}}} = +{real_beta_geo:.4f}$\nMonte Carlo $\\hat{{p}} = {p_value:.4f}$",
    )
    ax_b.axvline(0.0, color="#444444", linestyle=":", linewidth=1.5, alpha=0.8)

    null_median = np.median(null_beta_geos)
    null_ci = np.percentile(null_beta_geos, [2.5, 97.5])
    ax_b.text(
        0.05,
        0.82,
        f"Structured Null Ensemble:\n"
        f"Median: ${null_median:+.4f}$\n"
        f"95% CI: [{null_ci[0]:+.4f}, {null_ci[1]:+.4f}]\n"
        f"Exceedances $\\geq \\beta_{{\\mathrm{{geo}}}}$: {np.sum(null_beta_geos >= real_beta_geo)} / {len(null_beta_geos)}\n"
        f"Monte Carlo $\\hat{{p}} = {p_value:.4f}$",
        transform=ax_b.transAxes,
        fontsize=9.2,
        bbox=dict(boxstyle="round,pad=0.4", facecolor="#ffffff", edgecolor="#aaaaaa", alpha=0.92),
    )

    ax_b.set_xlabel("Elevation-Adjusted False Contrast ($\\beta_{\\mathrm{geo, null}}$)", fontsize=10.5, fontweight="bold")
    ax_b.set_ylabel("Probability Density", fontsize=10.5, fontweight="bold")
    ax_b.grid(True, linestyle="--", alpha=0.45)
    ax_b.legend(loc="upper right", fontsize=8.8, framealpha=0.92)
    ax_b.set_title(
        f"Panel B: Monte Carlo Null Distribution ($R={len(null_beta_geos)}$)\n"
        f"Statistical Significance: $\\hat{{p}} = (1 + \\sum I) / (R+1) = {p_value:.4f}$",
        fontsize=11.0,
        fontweight="bold",
        loc="left",
    )

    # -------------------------------------------------------------
    # Panel C: Nonzero Contrast Recovery and Amplitude Attenuation
    # -------------------------------------------------------------
    ax_c = fig.add_subplot(gs[1, 1])
    counts_inj, bins_inj, _ = ax_c.hist(
        inj_beta_geos,
        bins=15,
        color="#d95f02",
        alpha=0.65,
        edgecolor="black",
        density=True,
        label=f"Nonzero Ensemble ($R={len(inj_beta_geos)}$)\nTrue $\\Delta\\epsilon = +0.060$",
    )

    kde_inj = stats.gaussian_kde(inj_beta_geos)
    x_k_inj = np.linspace(np.min(inj_beta_geos) - 0.01, np.max(inj_beta_geos) + 0.01, 200)
    ax_c.plot(x_k_inj, kde_inj(x_k_inj), color="#993f00", lw=2.5)

    # True contrast line
    ax_c.axvline(
        TRUE_INJECTED_CONTRAST,
        color="#008837",
        linestyle="-.",
        linewidth=2.2,
        label=f"True Injected Contrast ($\\Delta\\epsilon = +{TRUE_INJECTED_CONTRAST:.3f}$)",
    )

    inj_median = np.median(inj_beta_geos)
    inj_ci = np.percentile(inj_beta_geos, [2.5, 97.5])
    ax_c.axvline(
        inj_median,
        color="#993f00",
        linestyle="--",
        linewidth=2.0,
        label=f"Ensemble Median ($\\hat{{\\beta}}_{{\\mathrm{{geo}}}} = +{inj_median:.4f}$)",
    )

    ax_c.text(
        0.05,
        0.82,
        f"Nonzero Recovery Ensemble:\n"
        f"True Contrast: $+{TRUE_INJECTED_CONTRAST:.4f}$\n"
        f"Recovered Median: $+{inj_median:.4f}$\n"
        f"95% CI: [{inj_ci[0]:+.4f}, {inj_ci[1]:+.4f}]\n"
        f"Amplitude Attenuation: {attenuation_fraction * 100:.1f}%\n"
        f"(Due to prior damping & $r \\approx 0.96$)",
        transform=ax_c.transAxes,
        fontsize=9.2,
        bbox=dict(boxstyle="round,pad=0.4", facecolor="#ffffff", edgecolor="#aaaaaa", alpha=0.92),
    )

    ax_c.set_xlabel("Recovered Elevation-Adjusted Contrast ($\\beta_{\\mathrm{geo, inj}}$)", fontsize=10.5, fontweight="bold")
    ax_c.set_ylabel("Probability Density", fontsize=10.5, fontweight="bold")
    ax_c.grid(True, linestyle="--", alpha=0.45)
    ax_c.legend(loc="upper right", fontsize=8.8, framealpha=0.92)
    ax_c.set_title(
        f"Panel C: Nonzero Contrast Recovery & Attenuation\n"
        f"Quantified Regularization Attenuation: {attenuation_fraction * 100:.1f}%",
        fontsize=11.0,
        fontweight="bold",
        loc="left",
    )

    fig.suptitle(
        "Validation of Geological Emissivity Contrast via True Monte Carlo Ensemble (T470)\n"
        "$R=100$ Realizations | Spatially Correlated Clouds ($L_{\\mathrm{corr}} = 300\\ \\mathrm{km}$) | "
        "Elevation Bias ($\\Delta T(z) = -2.5\\ \\mathrm{K/km}$) | Magellan Support $[+0.52, +1.84]\\ \\mathrm{km}$",
        fontsize=13.0,
        fontweight="bold",
        y=0.98,
    )

    output_path.parent.mkdir(parents=True, exist_ok=True)
    plt.savefig(output_path, dpi=300)
    plt.close()


def main() -> int:
    parser = argparse.ArgumentParser(description="T470 True Monte Carlo Ensemble & Elevation-Adjusted Regression")
    parser.add_argument("--num-realizations", type=int, default=100, help="Number of Monte Carlo realizations")
    parser.add_argument("--num-workers", type=int, default=8, help="Number of parallel worker processes")
    parser.add_argument("--window", type=str, default="1.02um", help="Target spectral window")
    parser.add_argument("--nit", type=int, default=100, help="Gauss-Seidel iterations for surrogate RT builds (default: 100)")
    parser.add_argument("--magellan-tif", type=Path, default=DEFAULT_MAGELLAN_TIF, help="Path to Magellan GeoTIFF")
    parser.add_argument("--output-dir", type=Path, default=DEFAULT_RUNS_DIR, help="Output directory")
    args = parser.parse_args()

    t0 = time.perf_counter()
    print("=" * 80)
    print("TASK T470: TRUE MONTE CARLO ENSEMBLE & ELEVATION-ADJUSTED REGRESSION")
    print("=" * 80)
    print(f"Timestamp:              {datetime.now(timezone.utc).isoformat()}")
    print(f"Window:                 {args.window}")
    print(f"RT nit:                 {args.nit}")
    print(f"Monte Carlo R:          {args.num_realizations} realizations")
    print(f"Elevation Support:      [{SUPPORT_Z_MIN_KM}, {SUPPORT_Z_MAX_KM}] km")
    print(f"Elevation Error:        Delta T(z) = {LAPSE_RATE_PERTURBATION_K_PER_KM} K/km * z")
    print(f"Cloud Perturbation:     L_corr = {CLOUD_CORRELATION_LENGTH_KM} km, sigma = {CLOUD_SIGMA}")
    print(f"Multiprocessing:        {args.num_workers} parallel workers")
    print("=" * 80)

    # 1. Ingest Data and Filter Common Elevation Support
    print("\n[1/5] Ingesting Footprints and Filtering Common Elevation Support...")
    if not args.magellan_tif.exists():
        raise FileNotFoundError(f"Missing Magellan GeoTIFF: {args.magellan_tif}")
    if not DEFAULT_T450_DATA.exists():
        raise FileNotFoundError(f"Missing T450 data: {DEFAULT_T450_DATA}")

    t450_data = np.load(DEFAULT_T450_DATA)
    geological_units_all = t450_data["geological_units"]
    alts_all = t450_data["magellan_alt_km"]
    eps_real_102 = t450_data["emissivity_102"]
    eps_real_110 = t450_data["emissivity_110"]
    eps_real_118 = t450_data["emissivity_118"]

    with rasterio.open(args.magellan_tif) as magellan_src:
        magellan_data = magellan_src.read(1)
        base_tasks_all = extract_multi_window_tasks_from_cubes(
            cal_files=DEFAULT_CAL_FILES,
            magellan_src=magellan_src,
            magellan_data=magellan_data,
        )

    n_all = len(base_tasks_all)
    assert n_all == 315

    # Filter to common elevation support for Plains and Tesserae
    support_mask = (
        (alts_all >= SUPPORT_Z_MIN_KM)
        & (alts_all <= SUPPORT_Z_MAX_KM)
        & np.isin(geological_units_all, ["Regional Volcanic Plains", "Highland Tesserae"])
    )
    support_indices = np.where(support_mask)[0]
    n_support = len(support_indices)

    support_units = geological_units_all[support_indices]
    support_alts = alts_all[support_indices]
    support_tasks = [base_tasks_all[i] for i in support_indices]
    support_G = (support_units == "Regional Volcanic Plains").astype(float)

    n_plains = int(np.sum(support_G == 1.0))
    n_tess = int(np.sum(support_G == 0.0))
    print(f"  Extracted {n_support} footprints in common elevation support range [{SUPPORT_Z_MIN_KM}, {SUPPORT_Z_MAX_KM}] km:")
    print(f"    - Regional Volcanic Plains: {n_plains} soundings (G_i = 1)")
    print(f"    - Highland Tesserae Massifs: {n_tess} soundings (G_i = 0)")

    # 2. Fit Elevation-Adjusted Regression on Real VIRTIS Observations
    print("\n[2/5] Evaluating Real Data Elevation-Adjusted Spatial Regression...")
    if args.window == "1.02um":
        eps_obs_support = eps_real_102[support_indices]
    elif args.window == "1.10um":
        eps_obs_support = eps_real_110[support_indices]
    else:
        eps_obs_support = eps_real_118[support_indices]

    real_alpha, real_beta_geo, real_beta_z, real_unadj = fit_elevation_adjusted_regression(
        emissivities=eps_obs_support,
        geological_indicators=support_G,
        altitudes_km=support_alts,
    )
    print(f"  Unadjusted Plains - Tesserae Difference in Support: +{real_unadj:.4f}")
    print(f"  Elevation-Adjusted Model: eps_hat = {real_alpha:.4f} + ({real_beta_geo:+.4f})*G + ({real_beta_z:+.4f})*z")
    print(f"  -> Elevation-Adjusted Geological Contrast beta_geo = +{real_beta_geo:.4f}")

    # 3. Precompute Surrogate Radiative Transfer Models for Support Footprints
    cache_path = args.output_dir / f"t470_surrogates_{args.window}.pkl"
    if cache_path.exists():
        import pickle
        with open(cache_path, "rb") as f:
            surrogate_models = pickle.load(f)
        print(f"  Loaded {len(surrogate_models)} cached surrogate models from {cache_path}.")
    else:
        t_surr_start = time.perf_counter()
        worker_tasks = [
            {
                "window": args.window,
                "task": support_tasks[i],
                "unit": str(support_units[i]),
                "magellan_alt_km": float(support_alts[i]),
                "nit": args.nit,
            }
            for i in range(n_support)
        ]

        with mp.Pool(processes=args.num_workers) as pool:
            surrogate_models = pool.map(_init_surrogate_worker, worker_tasks)

        import pickle
        with open(cache_path, "wb") as f:
            pickle.dump(surrogate_models, f)
        print(f"  Built and cached {len(surrogate_models)} surrogate models in {time.perf_counter() - t_surr_start:.1f}s.")

    # 4. Synthesize Spatially Correlated Cloud Perturbation Fields
    print(f"\n[4/5] Generating {args.num_realizations} Monte Carlo Realizations...")
    lats_all = np.array([t["lat"] for t in base_tasks_all])
    lons_all = np.array([t["lon"] for t in base_tasks_all])
    dist_km_all = compute_pairwise_distances(lats_all, lons_all)

    # Generate cloud perturbations for all 315 points, then slice to support footprints
    cloud_fields_all = generate_spatially_correlated_cloud_fields(
        dist_km=dist_km_all,
        n_realizations=args.num_realizations,
        correlation_length_km=CLOUD_CORRELATION_LENGTH_KM,
        sigma=CLOUD_SIGMA,
        seed=2026,
    )
    cloud_fields_support = cloud_fields_all[support_indices, :]  # shape (N_support, R)

    retrieval_config = RetrievalConfig(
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

    null_beta_geos = np.zeros(args.num_realizations)
    null_beta_zs = np.zeros(args.num_realizations)
    null_alphas = np.zeros(args.num_realizations)

    inj_beta_geos = np.zeros(args.num_realizations)
    inj_beta_zs = np.zeros(args.num_realizations)
    inj_alphas = np.zeros(args.num_realizations)

    nom_cloud_scale = WINDOW_CONFIGS[args.window].default_aerosol_scale

    t_mc_start = time.perf_counter()
    for r in range(args.num_realizations):
        rng = np.random.default_rng(seed=10007 + r * 503)

        eps_ret_null = np.zeros(n_support)
        eps_ret_inj = np.zeros(n_support)

        for i in range(n_support):
            surr = surrogate_models[i]
            cloud_pert = cloud_fields_support[i, r]
            cloud_mult = CLOUD_BASE_PERTURBATION + cloud_pert

            # --- Null Scenario (eps = 0.80) ---
            y_nat_null = surr.evaluate_nature(TRUE_EPS_NULL, cloud_mult)
            sig_null = 1.0e-3 + 0.10 * y_nat_null
            y_syn_null = y_nat_null + rng.normal(0.0, sig_null)
            eps_ret_null[i] = surr.invert(y_syn_null, retrieval_config)

            # --- Nonzero Injected Scenario (Plains=0.86, Tesserae=0.80) ---
            eps_true_inj = TRUE_EPS_INJ_PLAINS if support_G[i] == 1.0 else TRUE_EPS_INJ_TESSERAE
            y_nat_inj = surr.evaluate_nature(eps_true_inj, cloud_mult)
            sig_inj = 1.0e-3 + 0.10 * y_nat_inj
            y_syn_inj = y_nat_inj + rng.normal(0.0, sig_inj)
            eps_ret_inj[i] = surr.invert(y_syn_inj, retrieval_config)

        # Fit elevation-adjusted regression for realization r
        a_n, b_geo_n, b_z_n, _ = fit_elevation_adjusted_regression(
            eps_ret_null, support_G, support_alts
        )
        null_alphas[r] = a_n
        null_beta_geos[r] = b_geo_n
        null_beta_zs[r] = b_z_n

        a_i, b_geo_i, b_z_i, _ = fit_elevation_adjusted_regression(
            eps_ret_inj, support_G, support_alts
        )
        inj_alphas[r] = a_i
        inj_beta_geos[r] = b_geo_i
        inj_beta_zs[r] = b_z_i

        if (r + 1) % 25 == 0 or (r + 1) == args.num_realizations:
            elapsed = time.perf_counter() - t_mc_start
            print(f"    Completed {r + 1}/{args.num_realizations} realizations ({elapsed:.1f}s)...")

    # 5. Extract Statistical Metrics and Attenuation
    print("\n[5/5] Extracting Ensemble Statistics and Significance Metrics...")
    null_median = float(np.median(null_beta_geos))
    null_mean = float(np.mean(null_beta_geos))
    null_ci = np.percentile(null_beta_geos, [2.5, 97.5])

    inj_median = float(np.median(inj_beta_geos))
    inj_mean = float(np.mean(inj_beta_geos))
    inj_ci = np.percentile(inj_beta_geos, [2.5, 97.5])

    attenuation_fraction = float(1.0 - (inj_median / TRUE_INJECTED_CONTRAST))
    exceedances = int(np.sum(null_beta_geos >= real_beta_geo))
    p_value = float((1.0 + exceedances) / (args.num_realizations + 1))

    print(f"\n==================== RESULTS FOR {args.window} ====================")
    print(f"  Observed Elevation-Adjusted Contrast (beta_geo): +{real_beta_geo:.4f}")
    print(f"  Observed Topographic Slope (beta_z):            {real_beta_z:.4f} km^-1")
    print(f"  -------------------------------------------------------------")
    print(f"  Structured Null False Contrast Ensemble (R={args.num_realizations}):")
    print(f"    - Median: {null_median:+.4f}, Mean: {null_mean:+.4f}")
    print(f"    - 95% CI: [{null_ci[0]:+.4f}, {null_ci[1]:+.4f}]")
    print(f"    - Max False Contrast: {np.max(null_beta_geos):+.4f}")
    print(f"  -------------------------------------------------------------")
    print(f"  Nonzero Injected Recovery Ensemble (True Contrast = +{TRUE_INJECTED_CONTRAST:.4f}):")
    print(f"    - Recovered Median: {inj_median:+.4f}, Mean: {inj_mean:+.4f}")
    print(f"    - 95% CI: [{inj_ci[0]:+.4f}, {inj_ci[1]:+.4f}]")
    print(f"    - Quantified Attenuation Fraction: {attenuation_fraction * 100:.2f}%")
    print(f"  -------------------------------------------------------------")
    print(f"  Statistical Significance:")
    print(f"    - Null Realizations Exceeding Observed beta_geo: {exceedances} / {args.num_realizations}")
    print(f"    - One-Sided Monte Carlo p-value: p_hat = {p_value:.4f}")
    print("================================================================")

    # 6. Save Data Artifacts
    args.output_dir.mkdir(parents=True, exist_ok=True)
    summary_data = {
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "target_window": args.window,
        "n_footprints_common_support": n_support,
        "n_plains": n_plains,
        "n_tesserae": n_tess,
        "support_elevation_range_km": [SUPPORT_Z_MIN_KM, SUPPORT_Z_MAX_KM],
        "temperature_lapse_rate_k_per_km": LAPSE_RATE_PERTURBATION_K_PER_KM,
        "cloud_correlation_length_km": CLOUD_CORRELATION_LENGTH_KM,
        "cloud_sigma": CLOUD_SIGMA,
        "num_monte_carlo_realizations": args.num_realizations,
        "observed_regression": {
            "alpha": real_alpha,
            "beta_geo": real_beta_geo,
            "beta_z": real_beta_z,
            "unadjusted_contrast_in_support": real_unadj,
        },
        "structured_null_ensemble": {
            "true_contrast": 0.000,
            "median": null_median,
            "mean": null_mean,
            "std": float(np.std(null_beta_geos)),
            "ci_95_low": float(null_ci[0]),
            "ci_95_high": float(null_ci[1]),
            "max": float(np.max(null_beta_geos)),
            "min": float(np.min(null_beta_geos)),
        },
        "nonzero_recovery_ensemble": {
            "true_contrast": TRUE_INJECTED_CONTRAST,
            "median": inj_median,
            "mean": inj_mean,
            "std": float(np.std(inj_beta_geos)),
            "ci_95_low": float(inj_ci[0]),
            "ci_95_high": float(inj_ci[1]),
            "attenuation_fraction": attenuation_fraction,
            "attenuation_percentage": attenuation_fraction * 100.0,
        },
        "significance": {
            "null_exceedances": exceedances,
            "monte_carlo_p_value": p_value,
        },
    }

    summary_json_path = args.output_dir / "t470_monte_carlo_summary.json"
    with open(summary_json_path, "w", encoding="utf-8") as f:
        json.dump(summary_data, f, indent=2)
    print(f"\nSaved summary JSON to: {summary_json_path}")

    npz_path = args.output_dir / "t470_monte_carlo_data.npz"
    np.savez_compressed(
        npz_path,
        support_indices=support_indices,
        support_units=support_units,
        support_alts_km=support_alts,
        null_beta_geos=null_beta_geos,
        null_beta_zs=null_beta_zs,
        null_alphas=null_alphas,
        inj_beta_geos=inj_beta_geos,
        inj_beta_zs=inj_beta_zs,
        inj_alphas=inj_alphas,
    )
    print(f"Saved Monte Carlo dataset to: {npz_path}")

    # 7. Render Figure 13
    fig13_path = args.output_dir / "fig13_monte_carlo_ensemble.png"
    print(f"\nRendering Publication Figure 13 to: {fig13_path}...")
    plot_figure_13_monte_carlo_ensemble(
        real_alts_km=support_alts,
        real_eps_obs=eps_obs_support,
        real_units=support_units,
        real_alpha=real_alpha,
        real_beta_geo=real_beta_geo,
        real_beta_z=real_beta_z,
        real_unadj_diff=real_unadj,
        null_beta_geos=null_beta_geos,
        inj_beta_geos=inj_beta_geos,
        p_value=p_value,
        attenuation_fraction=attenuation_fraction,
        output_path=fig13_path,
    )
    print("Figure 13 successfully rendered at 300 DPI.")
    print(f"\nTask T470 completed in {time.perf_counter() - t0:.1f}s.")
    return 0


if __name__ == "__main__":
    main()
