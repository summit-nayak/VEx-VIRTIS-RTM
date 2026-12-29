#!/usr/bin/env python3
"""Multi-Window Expansion & Topographic Correlation Pipeline (T420).

Expands the optimal estimation inversion pipeline to process the 1.02 µm (Band 0, ~1.024 µm)
and 1.10 µm (Band 8, ~1.101 µm) atmospheric transparency windows alongside the nominal 1.18 µm
window across multi-orbit VIRTIS-M observations (VI0112_01, VI0113_01, VI0114_01).

Correlates retrieved surface emissivity against Magellan radar topography across all three
windows to provide multi-spectral confirmation of the Themis Regio highland anomaly.

Generates:
1. Data product: results/runs/t420_multi_window_mosaic_data.npz
2. Publication Figure 8: results/runs/fig8_multi_window_correlation.png (3-panel side-by-side
   correlation plot with linear regression trendlines, Pearson r, p-values, and slopes).

Usage:
    python experiments/scripts/run_t420_multi_window_mosaic.py --num-workers 8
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
from venus_rt.pds.virtis_cube import load_virtis_m_cube, VIRTISObservationCube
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

REPO_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_DATA_DIR = REPO_ROOT / "data"
DEFAULT_RUNS_DIR = REPO_ROOT / "results" / "runs"
DEFAULT_MAGELLAN_TIF = (
    DEFAULT_DATA_DIR / "magellan" / "Venus_Magellan_Topography_Global_4641m_v02.tif"
)
DEFAULT_ORBITS = ["VI0112_01", "VI0113_01", "VI0114_01"]


# Worker global state for multiprocessing
_WORKER_ATMOSPHERE = None
_WORKER_RAW_AEROSOL = None
_WORKER_NIT = 2
_WORKER_DTAU_MAX = 0.30
_WORKER_CONTINUUM_MODELS = {}


def _init_multi_window_worker(
    nit: int,
    dtau_max: float,
) -> None:
    """Initialize forward model static structures once per worker process."""
    global _WORKER_ATMOSPHERE, _WORKER_RAW_AEROSOL, _WORKER_CONTINUUM_MODELS
    global _WORKER_NIT, _WORKER_DTAU_MAX

    _WORKER_NIT = nit
    _WORKER_DTAU_MAX = dtau_max
    if nit >= 50:
        from experiments.scripts.fast_thermal_solver import enable_exact_sparse_solver
        enable_exact_sparse_solver(min_nit=50)
    _WORKER_ATMOSPHERE = build_venus_atmosphere()

    # Pre-instantiate continuum models for each window
    _WORKER_CONTINUUM_MODELS = {
        wkey: CalibratedWindowContinuumModel.for_window(cfg.continuum_window)
        for wkey, cfg in WINDOW_CONFIGS.items()
    }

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


def _process_multi_window_pixel(task: dict) -> dict:
    """Execute optimal estimation retrieval across 1.02, 1.10, and 1.18 um for a pixel."""
    global _WORKER_ATMOSPHERE, _WORKER_RAW_AEROSOL, _WORKER_CONTINUUM_MODELS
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
        "success": True,
    }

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
        y_obs = np.array(task[f"y_obs_{wkey}"], dtype=np.float64)
        aerosol_scale = WINDOW_CONFIGS[wkey].default_aerosol_scale

        cont_model = _WORKER_CONTINUUM_MODELS[wkey]
        gas_tau = compute_continuum_optical_depth(_WORKER_ATMOSPHERE.layers, ch_wns, model=cont_model)

        scaled_aerosol = ScaledAerosolModel(_WORKER_RAW_AEROSOL, scale_factor=aerosol_scale)

        forward_config = VenusNightsideForwardConfig(
            atmosphere=_WORKER_ATMOSPHERE,
            aerosol_model=scaled_aerosol,
            surface_emissivity=0.85,
            emission_angle_deg=em,
            ng1=4,
            nit=_WORKER_NIT,
            dtau_max=_WORKER_DTAU_MAX,
        )
        base_model = VenusNightsideForwardModel(forward_config)
        wrapper = VIRTISForwardModelWrapper(
            base_model,
            ch_waves,
            geometry=geom,
            gas_optical_depth=gas_tau,
        )

        try:
            res: RetrievalResult = solve_optimal_estimation(wrapper, y_obs, config)
            result_entry[f"emissivity_{wkey}"] = float(res.retrieved_state.emissivity)
            result_entry[f"emissivity_err_{wkey}"] = float(res.emissivity_uncertainty)
            result_entry[f"cloud_scale_{wkey}"] = float(res.retrieved_state.cloud_scale)
            result_entry[f"final_cost_{wkey}"] = float(res.final_cost)
            result_entry[f"dofs_{wkey}"] = float(res.dofs)
            result_entry[f"converged_{wkey}"] = bool(res.converged)
        except Exception:
            result_entry[f"emissivity_{wkey}"] = np.nan
            result_entry[f"emissivity_err_{wkey}"] = np.nan
            result_entry[f"cloud_scale_{wkey}"] = np.nan
            result_entry[f"final_cost_{wkey}"] = np.nan
            result_entry[f"dofs_{wkey}"] = np.nan
            result_entry[f"converged_{wkey}"] = False
            result_entry["success"] = False

    return result_entry


def extract_multi_window_tasks_from_cubes(
    cal_files: List[Path],
    magellan_src: rasterio.io.DatasetReader,
    magellan_data: np.ndarray,
    line_stride: int = 20,
    sample_stride: int = 20,
    min_incidence_deg: float = 95.0,
    max_emission_deg: float = 75.0,
    lat_bounds: Tuple[float, float] = (-85.0, -35.0),
    lon_bounds: Tuple[float, float] = (180.0, 345.0),
) -> List[dict]:
    """Extract multi-window pixel radiance vectors across orbits."""
    tasks = []

    for cal_path in cal_files:
        geo_path = cal_path.with_suffix(".GEO")
        orbit_id = cal_path.stem
        print(f"  Ingesting {orbit_id}...")
        cube = load_virtis_m_cube(cal_path, geo_path, use_memmap=True)

        all_waves = cube.spectral_calibration.wavelengths_um

        # Define channel masks for this specific orbit's spectral calibration
        masks = {
            "1.02um": (all_waves >= WINDOW_CONFIGS["1.02um"].wavelength_min_um)
            & (all_waves <= WINDOW_CONFIGS["1.02um"].wavelength_max_um),
            "1.10um": (all_waves >= WINDOW_CONFIGS["1.10um"].wavelength_min_um)
            & (all_waves <= WINDOW_CONFIGS["1.10um"].wavelength_max_um),
            "1.18um": (all_waves >= WINDOW_CONFIGS["1.18um"].wavelength_min_um)
            & (all_waves <= WINDOW_CONFIGS["1.18um"].wavelength_max_um),
        }

        orbit_channels = {wkey: all_waves[m].tolist() for wkey, m in masks.items()}

        n_lines, n_samples = cube.latitude.shape
        inc = cube.incidence_angle
        em = cube.emission_angle
        lat = cube.latitude
        lon = cube.longitude

        valid_mask = (
            (inc >= min_incidence_deg)
            & (em <= max_emission_deg)
            & cube.quality_mask
            & (lat >= lat_bounds[0])
            & (lat <= lat_bounds[1])
            & (lon >= lon_bounds[0])
            & (lon <= lon_bounds[1])
        )

        line_indices = np.arange(0, n_lines, line_stride)
        sample_indices = np.arange(0, n_samples, sample_stride)
        L, S = np.meshgrid(line_indices, sample_indices, indexing="ij")
        grid_valid = valid_mask[L, S]

        sel_lines = L[grid_valid]
        sel_samples = S[grid_valid]

        # Batch query Magellan
        R = 6051000.0
        lats_sel = lat[sel_lines, sel_samples]
        lons_sel = lon[sel_lines, sel_samples]
        lons_180 = (lons_sel + 180.0) % 360.0 - 180.0
        X = np.radians(lons_180) * R
        Y = np.radians(lats_sel) * R

        rows, cols = rasterio.transform.rowcol(magellan_src.transform, X, Y)
        rows = np.clip(np.array(rows), 0, magellan_src.height - 1)
        cols = np.clip(np.array(cols), 0, magellan_src.width - 1)
        magellan_alts = magellan_data[rows, cols]

        for i in range(len(sel_lines)):
            alt_m = magellan_alts[i]
            if alt_m == magellan_src.nodata or alt_m < -10000:
                continue

            l_idx = int(sel_lines[i])
            s_idx = int(sel_samples[i])
            spec = cube.radiance[l_idx, s_idx, :]

            y_102 = spec[masks["1.02um"]]
            y_110 = spec[masks["1.10um"]]
            y_118 = spec[masks["1.18um"]]

            if (
                np.any(np.isnan(y_102))
                or np.any(np.isnan(y_110))
                or np.any(np.isnan(y_118))
                or np.all(y_102 <= 0.0)
                or np.all(y_110 <= 0.0)
                or np.all(y_118 <= 0.0)
            ):
                continue

            tasks.append(
                {
                    "orbit_id": orbit_id,
                    "line": l_idx,
                    "sample": s_idx,
                    "lat": float(lats_sel[i]),
                    "lon": float(lons_sel[i]),
                    "emission_angle": float(em[l_idx, s_idx]),
                    "incidence_angle": float(inc[l_idx, s_idx]),
                    "phase_angle": float(cube.phase_angle[l_idx, s_idx]),
                    "virtis_elevation_m": float(cube.surface_elevation[l_idx, s_idx]),
                    "magellan_alt_km": float(alt_m) / 1000.0,
                    "channels_1.02um": orbit_channels["1.02um"],
                    "channels_1.10um": orbit_channels["1.10um"],
                    "channels_1.18um": orbit_channels["1.18um"],
                    "y_obs_1.02um": y_102.tolist(),
                    "y_obs_1.10um": y_110.tolist(),
                    "y_obs_1.18um": y_118.tolist(),
                }
            )

        print(f"    Extracted {len(tasks)} valid tasks so far.")

    return tasks


def plot_figure_8_multi_window_correlation(
    altitudes: np.ndarray,
    emissivities_by_window: Dict[str, np.ndarray],
    emissivity_errs_by_window: Dict[str, np.ndarray],
    orbits: List[str],
    output_path: Path,
) -> Dict[str, Dict[str, float]]:
    """Figure 8: 3-panel publication figure showing Emissivity vs. Magellan Altitude for 1.02, 1.10, and 1.18 um."""
    window_keys = ["1.02um", "1.10um", "1.18um"]
    titles = [
        "(a) 1.02 µm Transparency Window\n(Band 0, $\\lambda = 1.024\\ \\mu\\mathrm{m}$)",
        "(b) 1.10 µm Transparency Window\n(Band 8, $\\lambda = 1.101\\ \\mu\\mathrm{m}$)",
        "(c) 1.18 µm Transparency Window\n(Bands 16–17, $\\lambda = 1.188\\ \\mu\\mathrm{m}$)",
    ]
    colors = {
        "VI0112_01": "#1f77b4",  # Steel Blue
        "VI0113_01": "#ff7f0e",  # Amber Orange
        "VI0114_01": "#2ca02c",  # Forest Green
    }
    trend_color = "#d62728"

    fig, axes = plt.subplots(1, 3, figsize=(18, 6.2), sharey=True)
    plt.subplots_adjust(wspace=0.14, bottom=0.12, top=0.80, left=0.07, right=0.97)

    stats_summary = {}

    for ax, wkey, title in zip(axes, window_keys, titles):
        eps = emissivities_by_window[wkey]
        eps_err = emissivity_errs_by_window[wkey]
        valid = np.isfinite(altitudes) & np.isfinite(eps) & (eps >= 0.50) & (eps <= 1.0)
        x = altitudes[valid]
        y = eps[valid]
        yerr = eps_err[valid]
        orb = np.array(orbits)[valid]
        n_pts = len(x)

        # Linear regression
        slope, intercept, r_val, p_val, std_err = stats.linregress(x, y)
        spearman_rho, spearman_p = stats.spearmanr(x, y)

        stats_summary[wkey] = {
            "pearson_r": float(r_val),
            "p_value": float(p_val),
            "slope": float(slope),
            "intercept": float(intercept),
            "spearman_rho": float(spearman_rho),
            "n_points": int(n_pts),
            "plains_mean": float(np.mean(y[x < 0])),
            "highlands_mean": float(np.mean(y[x > 1])),
        }

        # Plot scatter points per orbit
        for o_name in np.unique(orb):
            mask_o = (orb == o_name)
            ax.errorbar(
                x[mask_o],
                y[mask_o],
                yerr=yerr[mask_o],
                fmt="o",
                color=colors.get(o_name, "#7f7f7f"),
                ecolor=colors.get(o_name, "#7f7f7f"),
                elinewidth=0.7,
                capsize=1.8,
                alpha=0.60,
                markersize=4.8,
                label=f"Orbit {o_name} ($N={np.sum(mask_o)}$)",
                zorder=3,
            )

        # Plot linear regression trendline
        x_trend = np.linspace(np.min(x) - 0.2, np.max(x) + 0.2, 100)
        y_trend = slope * x_trend + intercept
        ax.plot(
            x_trend,
            y_trend,
            color=trend_color,
            linewidth=2.2,
            linestyle="-",
            label=f"Fit: $\\epsilon(z) = {slope:+.4f}z + {intercept:.3f}$",
            zorder=5,
        )

        # 95% Confidence Band
        mean_x = np.mean(x)
        ss_x = np.sum((x - mean_x) ** 2)
        s_err = np.sqrt(np.sum((y - (slope * x + intercept)) ** 2) / max(n_pts - 2, 1))
        ci = 1.96 * s_err * np.sqrt(1.0 / n_pts + (x_trend - mean_x) ** 2 / max(ss_x, 1e-6))
        ax.fill_between(
            x_trend,
            y_trend - ci,
            y_trend + ci,
            color=trend_color,
            alpha=0.15,
            label="95% Conf. Int.",
            zorder=2,
        )

        # Background regime annotations
        ax.axvspan(-0.8, 0.0, color="#aec7e8", alpha=0.18, zorder=1)
        ax.axvspan(1.0, 2.5, color="#ffbb78", alpha=0.18, zorder=1)

        # Callout statistics box
        stats_text = (
            f"$N = {n_pts}$\n"
            f"Pearson $r$: {r_val:.3f} ($p = {p_val:.2e}$)\n"
            f"Slope $\\partial\\epsilon/\\partial z$: {slope:+.4f} km$^{{-1}}$\n"
            f"Plains ($z<0$ km): $\\epsilon = {np.mean(y[x < 0]):.3f}$\n"
            f"Highlands ($z>1$ km): $\\epsilon = {np.mean(y[x > 1]):.3f}$"
        )
        ax.text(
            0.04,
            0.96,
            stats_text,
            transform=ax.transAxes,
            verticalalignment="top",
            fontsize=9.0,
            family="monospace",
            bbox=dict(boxstyle="round,pad=0.45", fc="white", ec="#888888", alpha=0.92),
            zorder=10,
        )

        ax.set_title(title, fontsize=11.5, fontweight="bold", pad=8)
        ax.set_xlabel("Magellan Radar Altitude (km)", fontsize=11)
        ax.set_xlim(-0.8, 2.5)
        ax.set_ylim(0.55, 0.98)
        ax.grid(True, linestyle=":", alpha=0.55)
        ax.legend(loc="lower left", framealpha=0.90, fontsize=8.2)

    axes[0].set_ylabel("Retrieved Surface Emissivity ($\\epsilon_{\\mathrm{surf}}$)", fontsize=11.5)

    fig.suptitle(
        "Multi-Window Topographic Correlation across Themis Regio & Surrounding Plains\n"
        "VIRTIS-M Nightside Observations (Orbits 112, 113, 114) vs. Magellan Topography",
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
        description="Multi-window VIRTIS-M mosaic and Magellan topography correlation pipeline (T420)."
    )
    parser.add_argument(
        "--cal-files",
        type=Path,
        nargs="+",
        default=[
            DEFAULT_DATA_DIR / "virtis" / "VI0112_01.CAL",
            DEFAULT_DATA_DIR / "virtis" / "VI0113_01.CAL",
            DEFAULT_DATA_DIR / "virtis" / "VI0114_01.CAL",
        ],
        help="List of VIRTIS .CAL observation files.",
    )
    parser.add_argument(
        "--magellan-tif",
        type=Path,
        default=DEFAULT_MAGELLAN_TIF,
        help="Path to global Magellan topography GeoTIFF.",
    )
    parser.add_argument(
        "--output-dir",
        type=Path,
        default=DEFAULT_RUNS_DIR,
        help="Directory to store figures and data products.",
    )
    parser.add_argument(
        "--num-workers",
        type=int,
        default=min(8, os.cpu_count() or 4),
        help="Number of parallel worker processes (default: 8).",
    )
    parser.add_argument(
        "--line-stride",
        type=int,
        default=20,
        help="Spatial stride along pushbroom lines (default: 20).",
    )
    parser.add_argument(
        "--sample-stride",
        type=int,
        default=20,
        help="Spatial stride along detector samples (default: 20).",
    )
    parser.add_argument(
        "--nit",
        type=int,
        default=100,
        help="Number of Gauss-Seidel iterations per forward evaluation (default: 100).",
    )
    parser.add_argument(
        "--dtau-max",
        type=float,
        default=0.30,
        help="Maximum layer optical depth subdivision threshold (default: 0.30).",
    )
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    timestamp_str = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    run_dir = args.output_dir
    run_dir.mkdir(parents=True, exist_ok=True)

    print("=" * 78)
    print("Venus-RT Multi-Window Expansion & Topographic Correlation (T420)")
    print(f"Timestamp:       {timestamp_str}")
    print(f"Magellan GeoTIFF: {args.magellan_tif}")
    print(f"VIRTIS Orbits:   {[p.name for p in args.cal_files]}")
    print(f"Multiprocessing: {args.num_workers} parallel workers")
    print(f"Spatial Strides: line={args.line_stride}, sample={args.sample_stride}")
    print(f"Output Dir:      {run_dir}")
    print("=" * 78)

    t0 = time.perf_counter()

    # 1. Ingest Magellan Topography
    print("\n[1/4] Ingesting Magellan Radar Topography GeoTIFF...")
    if not args.magellan_tif.exists():
        raise FileNotFoundError(f"Magellan GeoTIFF not found: {args.magellan_tif}")

    with rasterio.open(args.magellan_tif) as magellan_src:
        magellan_data = magellan_src.read(1)
        print(f"  Loaded Magellan raster: {magellan_src.shape}, CRS: {magellan_src.crs.to_string()[:30]}...")

        # 2. Extract Tasks Across All Three Orbits for all three windows
        print("\n[2/4] Ingesting VIRTIS Orbits & Sampling Multi-Window Radiances...")
        all_tasks = extract_multi_window_tasks_from_cubes(
            cal_files=args.cal_files,
            magellan_src=magellan_src,
            magellan_data=magellan_data,
            line_stride=args.line_stride,
            sample_stride=args.sample_stride,
        )

    n_total_tasks = len(all_tasks)
    print(f"\n  Total aggregated pixels for retrieval: {n_total_tasks}")

    # 3. Execute Multiprocessing Parallel Inversions across all 3 windows
    print(f"\n[3/4] Executing Multi-Window Inversions across {args.num_workers} workers...")
    t_ret_start = time.perf_counter()

    results: List[dict] = []
    with mp.Pool(
        processes=args.num_workers,
        initializer=_init_multi_window_worker,
        initargs=(args.nit, args.dtau_max),
    ) as pool:
        for idx, res in enumerate(pool.imap_unordered(_process_multi_window_pixel, all_tasks, chunksize=4)):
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
    print(f"\n  Multi-window retrievals complete: {n_success}/{n_total_tasks} successful ({n_success/n_total_tasks*100:.1f}%).")

    # Save aggregated tabular dataset to NPZ
    mosaic_data_file = run_dir / "t420_multi_window_mosaic_data.npz"
    np.savez_compressed(
        mosaic_data_file,
        orbit_ids=np.array([r["orbit_id"] for r in successful]),
        lines=np.array([r["line"] for r in successful], dtype=int),
        samples=np.array([r["sample"] for r in successful], dtype=int),
        latitudes=np.array([r["latitude"] for r in successful]),
        longitudes=np.array([r["longitude"] for r in successful]),
        magellan_alt_km=np.array([r["magellan_alt_km"] for r in successful]),
        virtis_elev_km=np.array([r["virtis_elev_km"] for r in successful]),
        emissivity_102=np.array([r["emissivity_1.02um"] for r in successful]),
        emissivity_err_102=np.array([r["emissivity_err_1.02um"] for r in successful]),
        emissivity_110=np.array([r["emissivity_1.10um"] for r in successful]),
        emissivity_err_110=np.array([r["emissivity_err_1.10um"] for r in successful]),
        emissivity_118=np.array([r["emissivity_1.18um"] for r in successful]),
        emissivity_err_118=np.array([r["emissivity_err_1.18um"] for r in successful]),
        cloud_scale_102=np.array([r["cloud_scale_1.02um"] for r in successful]),
        cloud_scale_110=np.array([r["cloud_scale_1.10um"] for r in successful]),
        cloud_scale_118=np.array([r["cloud_scale_1.18um"] for r in successful]),
    )
    print(f"  Saved multi-window tabular dataset to: {mosaic_data_file}")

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

    # 4. Generate Figure 8: Multi-Window Topographic Correlation
    print("\n[4/4] Generating Publication Figure 8...")
    fig8_path = run_dir / "fig8_multi_window_correlation.png"
    stats_results = plot_figure_8_multi_window_correlation(
        altitudes=alts,
        emissivities_by_window=eps_dict,
        emissivity_errs_by_window=eps_err_dict,
        orbits=orbs,
        output_path=fig8_path,
    )
    print(f"  Saved Figure 8 to: {fig8_path}")

    # Display summary statistics
    print("\n" + "=" * 78)
    print("Multi-Window Retrieval Summary Statistics:")
    for wkey, s in stats_results.items():
        print(f"  [{wkey} Window]:")
        print(f"    Pearson r: {s['pearson_r']:+.4f} (p = {s['p_value']:.2e})")
        print(f"    Slope:     {s['slope']:+.4f} km^-1")
        print(f"    Intercept: {s['intercept']:.4f}")
        print(f"    Plains:    {s['plains_mean']:.3f} | Highlands: {s['highlands_mean']:.3f}")

    total_elapsed = time.perf_counter() - t0
    print("=" * 78)
    print(f"Task T420 Pipeline Complete in {total_elapsed:.1f}s")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
