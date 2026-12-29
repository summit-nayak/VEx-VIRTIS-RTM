#!/usr/bin/env python3
"""Null-Surface Injection-Recovery Experiment (T440).

Addresses reviewer critiques regarding potential false topographic emissivity trends generated
by shared atmospheric, elevation, or forward-model systematic errors.

Simulates a Venus with a perfectly flat, uniform surface (epsilon_true = 0.80 globally across all
spectral windows) evaluated at the exact 315 multi-window observation footprints and viewing
geometries of the VIRTIS-M mosaic (Orbits 112, 113, 114).

Injects shared systematic errors into Nature (perturbed CO2 continuum opacity +8%, perturbed
cloud optical depth +5%, 10% VIRTIS radiometric noise), runs the unperturbed nominal inversion
pipeline, extracts the posterior correlation matrix r(eps, ln_s), and computes the artificial
regional contrast (Delta eps_false) and slope (partial eps / partial z)_false.

Generates:
1. Data product: results/runs/t440_null_surface_data.npz
2. Summary report: results/runs/t440_null_surface_summary.json
3. Publication Figure 10: results/runs/fig10_null_surface.png (3-panel side-by-side plot
   comparing retrieved null-surface emissivity vs. Magellan altitude against the true flat surface).

Usage:
    python experiments/scripts/run_t440_null_surface.py --num-workers 8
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

TRUE_SURFACE_EMISSIVITY = 0.80
CONTINUUM_PERTURBATION = 1.08  # +8% systematic continuum opacity
AEROSOL_PERTURBATION = 1.05    # +5% systematic cloud extinction


# Worker global state for multiprocessing
_WORKER_ATMOSPHERE = None
_WORKER_RAW_AEROSOL = None
_WORKER_CONTINUUM_MODELS_RETRIEVAL = {}
_WORKER_CONTINUUM_MODELS_NATURE = {}
_WORKER_NIT = 2
_WORKER_DTAU_MAX = 0.30


def _init_null_worker(
    nit: int,
    dtau_max: float,
    continuum_perturbation: float,
) -> None:
    """Initialize forward model static structures once per worker process."""
    global _WORKER_ATMOSPHERE, _WORKER_RAW_AEROSOL
    global _WORKER_CONTINUUM_MODELS_RETRIEVAL, _WORKER_CONTINUUM_MODELS_NATURE
    global _WORKER_NIT, _WORKER_DTAU_MAX

    _WORKER_NIT = nit
    _WORKER_DTAU_MAX = dtau_max
    _WORKER_ATMOSPHERE = build_venus_atmosphere()

    # Pre-instantiate retrieval (nominal) and nature (perturbed) continuum models
    _WORKER_CONTINUUM_MODELS_RETRIEVAL = {
        wkey: CalibratedWindowContinuumModel.for_window(cfg.continuum_window)
        for wkey, cfg in WINDOW_CONFIGS.items()
    }
    _WORKER_CONTINUUM_MODELS_NATURE = {}
    for wkey, cfg in WINDOW_CONFIGS.items():
        m_nat = CalibratedWindowContinuumModel.for_window(cfg.continuum_window)
        m_nat.k_core *= continuum_perturbation
        _WORKER_CONTINUUM_MODELS_NATURE[wkey] = m_nat

    # Reconstruct broadband aerosol model covering 1.0 - 1.25 um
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
    _WORKER_RAW_AEROSOL = VenusAerosolModel(lookup_table=table)


def _process_null_pixel(task: dict) -> dict:
    """Generate perturbed synthetic spectrum for flat null surface and run standard inversion."""
    global _WORKER_ATMOSPHERE, _WORKER_RAW_AEROSOL
    global _WORKER_CONTINUUM_MODELS_RETRIEVAL, _WORKER_CONTINUUM_MODELS_NATURE
    global _WORKER_NIT, _WORKER_DTAU_MAX

    orbit_id = task["orbit_id"]
    line = task["line"]
    sample = task["sample"]
    lat = task["lat"]
    lon = task["lon"]
    em = task["emission_angle"]
    inc = task["incidence_angle"]
    magellan_alt_km = task["magellan_alt_km"]
    virtis_elev_km = task["virtis_elevation_m"] / 1000.0

    geom = VIRTISPixelGeometry(
        latitude_deg=lat,
        longitude_deg=lon,
        incidence_angle_deg=inc,
        emission_angle_deg=em,
        phase_angle_deg=task["phase_angle"],
        surface_elevation_m=task["virtis_elevation_m"],
    )

    result_entry = {
        "orbit_id": orbit_id,
        "line": line,
        "sample": sample,
        "latitude": lat,
        "longitude": lon,
        "emission_angle": em,
        "incidence_angle": inc,
        "magellan_alt_km": magellan_alt_km,
        "virtis_elev_km": virtis_elev_km,
        "true_emissivity": TRUE_SURFACE_EMISSIVITY,
        "success": True,
    }

    # Deterministic seed per pixel based on coordinates
    seed = int((abs(lat) * 1000.0 + abs(lon) * 10.0 + line * 3 + sample) % 2147483647)
    rng = np.random.default_rng(seed)

    config = RetrievalConfig(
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

    for wkey in ["1.02um", "1.10um", "1.18um"]:
        ch_waves = np.array(task[f"channels_{wkey}"], dtype=np.float64)
        ch_wns = 10000.0 / ch_waves
        nominal_aerosol_scale = WINDOW_CONFIGS[wkey].default_aerosol_scale

        # 1. Forward model "Nature": perturbed continuum + perturbed cloud + true flat emissivity
        cont_nature = _WORKER_CONTINUUM_MODELS_NATURE[wkey]
        gas_tau_nature = compute_continuum_optical_depth(
            _WORKER_ATMOSPHERE.layers, ch_wns, model=cont_nature
        )
        nature_aerosol_scale = nominal_aerosol_scale * AEROSOL_PERTURBATION
        scaled_aer_nature = ScaledAerosolModel(_WORKER_RAW_AEROSOL, scale_factor=nature_aerosol_scale)

        fc_nature = VenusNightsideForwardConfig(
            atmosphere=_WORKER_ATMOSPHERE,
            aerosol_model=scaled_aer_nature,
            surface_emissivity=TRUE_SURFACE_EMISSIVITY,
            emission_angle_deg=em,
            ng1=4,
            nit=_WORKER_NIT,
            dtau_max=_WORKER_DTAU_MAX,
        )
        base_model_nature = VenusNightsideForwardModel(fc_nature)
        wrapper_nature = VIRTISForwardModelWrapper(
            base_model_nature,
            ch_waves,
            geometry=geom,
            gas_optical_depth=gas_tau_nature,
        )
        # Compute true TOA radiance for flat surface
        y_nature = wrapper_nature.evaluate(RetrievalState(emissivity=TRUE_SURFACE_EMISSIVITY, ln_cloud_scale=0.0))

        # Add realistic 10% VIRTIS radiometric Gaussian noise
        sigma_noise = 1.0e-3 + 0.10 * y_nature
        y_syn = y_nature + rng.normal(0.0, sigma_noise)

        # 2. Retrieval: nominal unperturbed forward model
        cont_ret = _WORKER_CONTINUUM_MODELS_RETRIEVAL[wkey]
        gas_tau_ret = compute_continuum_optical_depth(
            _WORKER_ATMOSPHERE.layers, ch_wns, model=cont_ret
        )
        scaled_aer_ret = ScaledAerosolModel(_WORKER_RAW_AEROSOL, scale_factor=nominal_aerosol_scale)

        fc_ret = VenusNightsideForwardConfig(
            atmosphere=_WORKER_ATMOSPHERE,
            aerosol_model=scaled_aer_ret,
            surface_emissivity=0.85,
            emission_angle_deg=em,
            ng1=4,
            nit=_WORKER_NIT,
            dtau_max=_WORKER_DTAU_MAX,
        )
        base_model_ret = VenusNightsideForwardModel(fc_ret)
        wrapper_ret = VIRTISForwardModelWrapper(
            base_model_ret,
            ch_waves,
            geometry=geom,
            gas_optical_depth=gas_tau_ret,
        )

        try:
            res: RetrievalResult = solve_optimal_estimation(wrapper_ret, y_syn, config)
            result_entry[f"emissivity_{wkey}"] = float(res.retrieved_state.emissivity)
            result_entry[f"emissivity_err_{wkey}"] = float(res.emissivity_uncertainty)
            result_entry[f"cloud_scale_{wkey}"] = float(res.retrieved_state.cloud_scale)
            result_entry[f"posterior_corr_{wkey}"] = float(res.posterior_correlation)
            result_entry[f"final_cost_{wkey}"] = float(res.final_cost)
            result_entry[f"converged_{wkey}"] = bool(res.converged)
        except Exception:
            result_entry[f"emissivity_{wkey}"] = np.nan
            result_entry[f"emissivity_err_{wkey}"] = np.nan
            result_entry[f"cloud_scale_{wkey}"] = np.nan
            result_entry[f"posterior_corr_{wkey}"] = np.nan
            result_entry[f"final_cost_{wkey}"] = np.nan
            result_entry[f"converged_{wkey}"] = False
            result_entry["success"] = False

    return result_entry


def plot_figure_10_null_surface(
    altitudes: np.ndarray,
    emissivities_by_window: Dict[str, np.ndarray],
    emissivity_errs_by_window: Dict[str, np.ndarray],
    posterior_corrs_by_window: Dict[str, np.ndarray],
    orbits: List[str],
    observed_slopes: Dict[str, float],
    output_path: Path,
) -> Dict[str, Dict[str, float]]:
    """Figure 10: 3-panel publication figure showing Retrieved Null-Surface Emissivity vs. Magellan Altitude."""
    window_keys = ["1.02um", "1.10um", "1.18um"]
    titles = [
        "(a) 1.02 µm Window (Null-Surface)\n(Band 0, $\\lambda = 1.024\\ \\mu\\mathrm{m}$)",
        "(b) 1.10 µm Window (Null-Surface)\n(Band 8, $\\lambda = 1.101\\ \\mu\\mathrm{m}$)",
        "(c) 1.18 µm Window (Null-Surface)\n(Bands 16–17, $\\lambda = 1.188\\ \\mu\\mathrm{m}$)",
    ]
    colors = {
        "VI0112_01": "#1f77b4",  # Steel Blue
        "VI0113_01": "#ff7f0e",  # Amber Orange
        "VI0114_01": "#2ca02c",  # Forest Green
    }
    null_trend_color = "#990000"

    fig, axes = plt.subplots(1, 3, figsize=(18, 6.2), sharey=True)
    plt.subplots_adjust(wspace=0.14, bottom=0.12, top=0.80, left=0.07, right=0.97)

    stats_summary = {}

    for ax, wkey, title in zip(axes, window_keys, titles):
        eps = emissivities_by_window[wkey]
        eps_err = emissivity_errs_by_window[wkey]
        p_corrs = posterior_corrs_by_window[wkey]
        valid = np.isfinite(altitudes) & np.isfinite(eps) & (eps >= 0.50) & (eps <= 1.0)
        x = altitudes[valid]
        y = eps[valid]
        yerr = eps_err[valid]
        orb = np.array(orbits)[valid]
        n_pts = len(x)

        # Linear regression on null-surface retrievals
        slope_false, intercept_false, r_val_false, p_val_false, _ = stats.linregress(x, y)

        # False regional contrast between Lowland Plains (z < 0) and Highland Tesserae (z > 1)
        plains_mask = x < 0.0
        highlands_mask = x > 1.0
        plains_mean = float(np.mean(y[plains_mask]))
        highlands_mean = float(np.mean(y[highlands_mask]))
        delta_eps_false = plains_mean - highlands_mean

        avg_post_corr = float(np.mean(p_corrs[valid]))
        obs_slope = observed_slopes.get(wkey, -0.033)

        stats_summary[wkey] = {
            "slope_false": float(slope_false),
            "intercept_false": float(intercept_false),
            "pearson_r_false": float(r_val_false),
            "p_val_false": float(p_val_false),
            "delta_eps_false": float(delta_eps_false),
            "plains_mean": plains_mean,
            "highlands_mean": highlands_mean,
            "avg_posterior_corr": avg_post_corr,
            "observed_slope": obs_slope,
            "n_points": int(n_pts),
        }

        # 1. Ground truth horizontal line at epsilon = 0.80
        ax.axhline(
            TRUE_SURFACE_EMISSIVITY,
            color="black",
            linestyle="--",
            linewidth=2.0,
            label=f"True Surface $\\epsilon_{{\\mathrm{{true}}}} = {TRUE_SURFACE_EMISSIVITY:.2f}$ (Uniform)",
            zorder=4,
        )

        # 2. Scatter points per orbit
        for o_name in np.unique(orb):
            mask_o = (orb == o_name)
            ax.errorbar(
                x[mask_o],
                y[mask_o],
                yerr=yerr[mask_o],
                fmt="o",
                color=colors.get(o_name, "#7f7f7f"),
                ecolor=colors.get(o_name, "#7f7f7f"),
                elinewidth=0.6,
                capsize=1.6,
                alpha=0.55,
                markersize=4.6,
                label=f"Orbit {o_name} ($N={np.sum(mask_o)}$)",
                zorder=3,
            )

        # 3. False trendline from null surface
        x_trend = np.linspace(np.min(x) - 0.2, np.max(x) + 0.2, 100)
        y_trend = slope_false * x_trend + intercept_false
        ax.plot(
            x_trend,
            y_trend,
            color=null_trend_color,
            linewidth=2.2,
            linestyle="-",
            label=f"Null Fit: $\\hat{{\\epsilon}}(z) = {slope_false:+.4f}z + {intercept_false:.3f}$",
            zorder=5,
        )

        # 4. Reference: Observed real data slope (demonstrating discrepancy)
        y_obs_trend = obs_slope * (x_trend - np.mean(x)) + TRUE_SURFACE_EMISSIVITY
        ax.plot(
            x_trend,
            y_obs_trend,
            color="#7f7f7f",
            linewidth=1.8,
            linestyle=":",
            label=f"Observed Real Slope: ${obs_slope:+.4f}\\ \\mathrm{{km^{{-1}}}}$",
            zorder=2,
        )

        # Background regimes
        ax.axvspan(-0.8, 0.0, color="#aec7e8", alpha=0.18, zorder=1)
        ax.axvspan(1.0, 2.5, color="#ffbb78", alpha=0.18, zorder=1)

        # Statistical Callout Box
        callout_text = (
            f"Null-Surface Validation ($N = {n_pts}$):\n"
            f"  True State: $\\epsilon_{{\\mathrm{{true}}}} = {TRUE_SURFACE_EMISSIVITY:.2f}$ (Flat)\n"
            f"  False Slope: {slope_false:+.4f} km$^{{-1}}$\n"
            f"  Observed Slope: {obs_slope:+.4f} km$^{{-1}}$\n"
            f"  False Contrast $\\Delta\\epsilon_{{\\mathrm{{false}}}}$: {delta_eps_false:+.4f}\n"
            f"  Posterior Corr $\\langle r(\\epsilon, \\ln s)\\rangle$: {avg_post_corr:+.3f}\n"
            f"  Null Pearson $r$: {r_val_false:+.3f} ($p = {p_val_false:.2f}$)"
        )
        ax.text(
            0.04,
            0.96,
            callout_text,
            transform=ax.transAxes,
            verticalalignment="top",
            fontsize=8.6,
            family="monospace",
            bbox=dict(boxstyle="round,pad=0.45", fc="white", ec="#888888", alpha=0.92),
            zorder=10,
        )

        ax.set_title(title, fontsize=11.5, fontweight="bold", pad=8)
        ax.set_xlabel("Magellan Radar Altitude (km)", fontsize=11)
        ax.set_xlim(-0.8, 2.5)
        ax.set_ylim(0.55, 0.98)
        ax.grid(True, linestyle=":", alpha=0.55)
        ax.legend(loc="lower left", framealpha=0.90, fontsize=8.0)

    axes[0].set_ylabel("Retrieved Surface Emissivity ($\\hat{\\epsilon}$)", fontsize=11.5)

    fig.suptitle(
        "Null-Surface Injection-Recovery Experiment: Rejection of Atmospheric Artifacts\n"
        "Uniform $\\epsilon_{\\mathrm{true}} = 0.80$ Surface with +8% CO2 Continuum and +5% Cloud Systematic Perturbations",
        fontsize=13.0,
        fontweight="bold",
        y=0.95,
    )

    output_path.parent.mkdir(parents=True, exist_ok=True)
    plt.savefig(output_path, dpi=300, bbox_inches="tight")
    plt.close()

    return stats_summary


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Null-Surface Injection-Recovery Experiment (T440)."
    )
    parser.add_argument(
        "--cal-files",
        type=Path,
        nargs="+",
        default=DEFAULT_CAL_FILES,
        help="List of VIRTIS .CAL files.",
    )
    parser.add_argument(
        "--magellan-tif",
        type=Path,
        default=DEFAULT_MAGELLAN_TIF,
        help="Path to Magellan topography GeoTIFF.",
    )
    parser.add_argument(
        "--output-dir",
        type=Path,
        default=DEFAULT_RUNS_DIR,
        help="Directory to save figures and datasets.",
    )
    parser.add_argument(
        "--num-workers",
        type=int,
        default=min(8, os.cpu_count() or 4),
        help="Number of parallel worker processes (default: 8).",
    )
    parser.add_argument(
        "--nit",
        type=int,
        default=2,
        help="Number of Gauss-Seidel iterations per evaluation (default: 2).",
    )
    parser.add_argument(
        "--dtau-max",
        type=float,
        default=0.30,
        help="Maximum layer optical depth threshold (default: 0.30).",
    )
    parser.add_argument(
        "--continuum-perturbation",
        type=float,
        default=CONTINUUM_PERTURBATION,
        help="CO2 continuum scaling factor in Nature (default: 1.08).",
    )
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    timestamp_str = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    run_dir = args.output_dir
    run_dir.mkdir(parents=True, exist_ok=True)

    print("=" * 78)
    print("Venus-RT Null-Surface Injection-Recovery Experiment (T440)")
    print(f"Timestamp:              {timestamp_str}")
    print(f"True Surface Emissivity: {TRUE_SURFACE_EMISSIVITY:.2f} (Uniform Globally)")
    print(f"Continuum Perturbation:  +{int((args.continuum_perturbation - 1.0) * 100)}% CO2 Continuum in Nature")
    print(f"Cloud Perturbation:      +{int((AEROSOL_PERTURBATION - 1.0) * 100)}% Cloud Extinction in Nature")
    print(f"VIRTIS Orbits:          {[p.name for p in args.cal_files]}")
    print(f"Multiprocessing:        {args.num_workers} parallel workers")
    print(f"Output Dir:             {run_dir}")
    print("=" * 78)

    t0 = time.perf_counter()

    # 1. Ingest Footprints and Viewing Geometries from VIRTIS Cubes
    print("\n[1/4] Ingesting Magellan Topography & VIRTIS Footprint Geometries...")
    if not args.magellan_tif.exists():
        raise FileNotFoundError(f"Magellan GeoTIFF not found: {args.magellan_tif}")

    with rasterio.open(args.magellan_tif) as magellan_src:
        magellan_data = magellan_src.read(1)
        tasks = extract_multi_window_tasks_from_cubes(
            cal_files=args.cal_files,
            magellan_src=magellan_src,
            magellan_data=magellan_data,
        )

    n_total_tasks = len(tasks)
    print(f"  Aggregated {n_total_tasks} valid footprint geometries for null-surface inversion.")

    # 2. Execute Multiprocessing Null-Surface Forward Modeling & Inversion
    print(f"\n[2/4] Executing Null-Surface Inversions across {args.num_workers} parallel workers...")
    t_ret_start = time.perf_counter()

    results: List[dict] = []
    with mp.Pool(
        processes=args.num_workers,
        initializer=_init_null_worker,
        initargs=(args.nit, args.dtau_max, args.continuum_perturbation),
    ) as pool:
        for idx, res in enumerate(pool.imap_unordered(_process_null_pixel, tasks, chunksize=4)):
            results.append(res)
            if (idx + 1) % 50 == 0 or (idx + 1) == n_total_tasks:
                elapsed = time.perf_counter() - t_ret_start
                rate = (idx + 1) / max(elapsed, 1e-3)
                print(f"  Processed {idx + 1}/{n_total_tasks} pixels ({rate:.2f} px/s, elapsed {elapsed:.1f}s)...")

    # Filter successful retrievals across windows
    successful = [
        r for r in results
        if r["success"]
        and np.isfinite(r["emissivity_1.02um"])
        and np.isfinite(r["emissivity_1.10um"])
        and np.isfinite(r["emissivity_1.18um"])
    ]
    n_success = len(successful)
    print(f"\n  Null-surface retrievals complete: {n_success}/{n_total_tasks} successful ({n_success/n_total_tasks*100:.1f}%).")

    # 3. Save Tabular Dataset to NPZ
    mosaic_data_file = run_dir / "t440_null_surface_data.npz"
    np.savez_compressed(
        mosaic_data_file,
        orbit_ids=np.array([r["orbit_id"] for r in successful]),
        lines=np.array([r["line"] for r in successful], dtype=int),
        samples=np.array([r["sample"] for r in successful], dtype=int),
        latitudes=np.array([r["latitude"] for r in successful]),
        longitudes=np.array([r["longitude"] for r in successful]),
        magellan_alt_km=np.array([r["magellan_alt_km"] for r in successful]),
        virtis_elev_km=np.array([r["virtis_elev_km"] for r in successful]),
        true_emissivity=np.full(len(successful), TRUE_SURFACE_EMISSIVITY),
        emissivity_102=np.array([r["emissivity_1.02um"] for r in successful]),
        emissivity_err_102=np.array([r["emissivity_err_1.02um"] for r in successful]),
        posterior_corr_102=np.array([r["posterior_corr_1.02um"] for r in successful]),
        emissivity_110=np.array([r["emissivity_1.10um"] for r in successful]),
        emissivity_err_110=np.array([r["emissivity_err_1.10um"] for r in successful]),
        posterior_corr_110=np.array([r["posterior_corr_1.10um"] for r in successful]),
        emissivity_118=np.array([r["emissivity_1.18um"] for r in successful]),
        emissivity_err_118=np.array([r["emissivity_err_1.18um"] for r in successful]),
        posterior_corr_118=np.array([r["posterior_corr_1.18um"] for r in successful]),
        cloud_scale_102=np.array([r["cloud_scale_1.02um"] for r in successful]),
        cloud_scale_110=np.array([r["cloud_scale_1.10um"] for r in successful]),
        cloud_scale_118=np.array([r["cloud_scale_1.18um"] for r in successful]),
    )
    print(f"  Saved null-surface tabular dataset to: {mosaic_data_file}")

    # Extract arrays for plotting
    alts = np.array([r["magellan_alt_km"] for r in successful])
    orbs = [r["orbit_id"] for r in successful]
    eps_dict = {
        "1.02um": np.array([r["emissivity_1.02um"] for r in successful]),
        "1.10um": np.array([r["emissivity_1.10um"] for r in successful]),
        "1.18um": np.array([r["emissivity_1.18um"] for r in successful]),
    }
    eps_err_dict = {
        "1.02um": np.array([r["emissivity_err_1.02um"] for r in successful]),
        "1.10um": np.array([r["emissivity_err_1.10um"] for r in successful]),
        "1.18um": np.array([r["emissivity_err_1.18um"] for r in successful]),
    }
    post_corr_dict = {
        "1.02um": np.array([r["posterior_corr_1.02um"] for r in successful]),
        "1.10um": np.array([r["posterior_corr_1.10um"] for r in successful]),
        "1.18um": np.array([r["posterior_corr_1.18um"] for r in successful]),
    }

    observed_slopes = {
        "1.02um": -0.0365,
        "1.10um": -0.0210,
        "1.18um": -0.0326,
    }

    # 4. Generate Figure 10: Null-Surface Topographic Correlation
    print("\n[3/4] Generating Publication Figure 10...")
    fig10_path = run_dir / "fig10_null_surface.png"
    stats_results = plot_figure_10_null_surface(
        altitudes=alts,
        emissivities_by_window=eps_dict,
        emissivity_errs_by_window=eps_err_dict,
        posterior_corrs_by_window=post_corr_dict,
        orbits=orbs,
        observed_slopes=observed_slopes,
        output_path=fig10_path,
    )
    print(f"  Saved Figure 10 to: {fig10_path}")

    # Save summary report JSON
    summary_data = {
        "timestamp": timestamp_str,
        "true_emissivity": TRUE_SURFACE_EMISSIVITY,
        "n_soundings": n_success,
        "systematic_perturbations": {
            "co2_continuum_scaling": args.continuum_perturbation,
            "cloud_extinction_scaling": AEROSOL_PERTURBATION,
            "radiometric_noise": "10% VIRTIS-M noise model",
        },
        "windows": stats_results,
    }
    json_path = run_dir / "t440_null_surface_summary.json"
    with open(json_path, "w") as f:
        json.dump(summary_data, f, indent=2)
    print(f"  Saved null-surface summary to: {json_path}")

    # Display summary statistics
    print("\n" + "=" * 78)
    print("Null-Surface Experiment Summary:")
    for wkey, s in stats_results.items():
        print(f"  [{wkey} Window]:")
        print(f"    False Slope:        {s['slope_false']:+.4f} km^-1 (vs Observed: {s['observed_slope']:+.4f} km^-1)")
        print(f"    False Contrast:     Delta eps_false = {s['delta_eps_false']:+.4f}")
        print(f"    Null Pearson r:     {s['pearson_r_false']:+.4f} (p = {s['p_val_false']:.3f})")
        print(f"    Avg Posterior Corr: <r(eps, ln_s)> = {s['avg_posterior_corr']:+.4f}")

    total_elapsed = time.perf_counter() - t0
    print("=" * 78)
    print(f"Task T440 Pipeline Complete in {total_elapsed:.1f}s")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
