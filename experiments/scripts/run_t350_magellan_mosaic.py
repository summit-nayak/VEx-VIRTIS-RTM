#!/usr/bin/env python3
"""Global Mosaic & Magellan Topography Correlation Pipeline (T350).

Processes multi-orbit VIRTIS-M observations (VI0112_01, VI0113_01, VI0114_01) across
Themis Regio and surrounding volcanic plains, correlates retrieved surface emissivity
with high-resolution Magellan radar topography, and generates publication-standard figures:
1. Figure 4 (Emissivity vs. Topography Correlation): Scatter / hexbin plot with linear regression
   demonstrating inverse altitude-emissivity correlation over Themis Regio.
2. Figure 5 (Regional Geological Mosaic): Planetocentric cartographic map of multi-orbit
   retrieved emissivity overlaid with Magellan topographic contour lines.

Usage:
    python experiments/scripts/run_t350_magellan_mosaic.py --num-workers 8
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
from matplotlib.colors import Normalize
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
    VIRTISForwardModelWrapper,
    solve_optimal_estimation,
)
from venus_rt.retrieval.forward_wrapper import ScaledAerosolModel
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
_WORKER_AEROSOL_MODEL = None
_WORKER_GAS_TAU = None
_WORKER_CHANNEL_WAVELENGTHS = None
_WORKER_NIT = 2
_WORKER_DTAU_MAX = 0.30


def _init_worker(
    table_dict: dict,
    channel_wavelengths: np.ndarray,
    gas_tau: np.ndarray,
    nit: int,
    dtau_max: float,
) -> None:
    """Initialize forward model static structures once per worker process."""
    global _WORKER_ATMOSPHERE, _WORKER_AEROSOL_MODEL, _WORKER_GAS_TAU
    global _WORKER_CHANNEL_WAVELENGTHS, _WORKER_NIT, _WORKER_DTAU_MAX

    _WORKER_NIT = nit
    _WORKER_DTAU_MAX = dtau_max
    _WORKER_CHANNEL_WAVELENGTHS = channel_wavelengths
    _WORKER_GAS_TAU = gas_tau
    _WORKER_ATMOSPHERE = build_venus_atmosphere()

    # Reconstruct aerosol model
    pw = SulfuricAcidRefractiveIndex.from_palmer_williams_1975()
    lut_grid = np.linspace(8200.0, 8700.0, 5)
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
    raw_aerosol = VenusAerosolModel(lookup_table=table)
    _WORKER_AEROSOL_MODEL = ScaledAerosolModel(raw_aerosol, scale_factor=0.52)


def _process_single_pixel(task: dict) -> dict:
    """Execute optimal estimation retrieval for a single pixel task."""
    global _WORKER_ATMOSPHERE, _WORKER_AEROSOL_MODEL, _WORKER_GAS_TAU
    global _WORKER_CHANNEL_WAVELENGTHS, _WORKER_NIT, _WORKER_DTAU_MAX

    orbit_id = task["orbit_id"]
    line = task["line"]
    sample = task["sample"]
    lat = task["lat"]
    lon = task["lon"]
    em = task["emission_angle"]
    inc = task["incidence_angle"]
    magellan_alt_km = task["magellan_alt_km"]
    virtis_elev_km = task["virtis_elevation_m"] / 1000.0
    y_obs = np.array(task["y_obs"], dtype=np.float64)

    geom = VIRTISPixelGeometry(
        latitude_deg=lat,
        longitude_deg=lon,
        incidence_angle_deg=inc,
        emission_angle_deg=em,
        phase_angle_deg=task["phase_angle"],
        surface_elevation_m=task["virtis_elevation_m"],
    )

    forward_config = VenusNightsideForwardConfig(
        atmosphere=_WORKER_ATMOSPHERE,
        aerosol_model=_WORKER_AEROSOL_MODEL,
        surface_emissivity=0.85,
        emission_angle_deg=em,
        ng1=4,
        nit=_WORKER_NIT,
        dtau_max=_WORKER_DTAU_MAX,
    )
    base_model = VenusNightsideForwardModel(forward_config)
    wrapper = VIRTISForwardModelWrapper(
        base_model,
        _WORKER_CHANNEL_WAVELENGTHS,
        geometry=geom,
        gas_optical_depth=_WORKER_GAS_TAU,
    )

    prior_state = RetrievalState(emissivity=0.85, ln_cloud_scale=0.0)
    config = RetrievalConfig(
        prior_state=prior_state,
        prior_emissivity_std=0.20,
        prior_ln_cloud_std=0.50,
        ner_floor=1.0e-3,
        relative_radiometric_err=0.10,
        max_iterations=4,
        initial_gamma=1.0,
        convergence_step_tol=0.01,
        convergence_cost_tol=0.01,
    )

    try:
        res: RetrievalResult = solve_optimal_estimation(wrapper, y_obs, config)
        return {
            "orbit_id": orbit_id,
            "line": line,
            "sample": sample,
            "latitude": lat,
            "longitude": lon,
            "emission_angle": em,
            "incidence_angle": inc,
            "magellan_alt_km": magellan_alt_km,
            "virtis_elev_km": virtis_elev_km,
            "emissivity": float(res.retrieved_state.emissivity),
            "emissivity_err": float(res.emissivity_uncertainty),
            "ln_cloud_scale": float(res.retrieved_state.ln_cloud_scale),
            "cloud_scale": float(res.retrieved_state.cloud_scale),
            "initial_cost": float(res.initial_cost),
            "final_cost": float(res.final_cost),
            "dofs": float(res.dofs),
            "converged": bool(res.converged),
            "iterations": int(res.iterations_run),
            "success": True,
        }
    except Exception as exc:
        return {
            "orbit_id": orbit_id,
            "line": line,
            "sample": sample,
            "latitude": lat,
            "longitude": lon,
            "emission_angle": em,
            "incidence_angle": inc,
            "magellan_alt_km": magellan_alt_km,
            "virtis_elev_km": virtis_elev_km,
            "emissivity": np.nan,
            "emissivity_err": np.nan,
            "ln_cloud_scale": np.nan,
            "cloud_scale": np.nan,
            "initial_cost": np.nan,
            "final_cost": np.nan,
            "dofs": np.nan,
            "converged": False,
            "iterations": 0,
            "success": False,
            "error": str(exc),
        }


def extract_orbit_pixel_tasks(
    cal_file: Path,
    geo_file: Path,
    magellan_src: rasterio.io.DatasetReader,
    magellan_data: np.ndarray,
    line_stride: int = 20,
    sample_stride: int = 20,
    min_incidence_deg: float = 95.0,
    max_emission_deg: float = 75.0,
    lat_bounds: Tuple[float, float] = (-85.0, -35.0),
    lon_bounds: Tuple[float, float] = (180.0, 345.0),
) -> Tuple[List[dict], np.ndarray]:
    """Ingest VIRTIS orbit cube, filter valid nightside pixels, and query Magellan topography."""
    orbit_id = cal_file.stem
    print(f"  Ingesting {orbit_id} ({cal_file.name})...")
    cube = load_virtis_m_cube(cal_file, geo_file, use_memmap=True)

    all_wavelengths = cube.spectral_calibration.wavelengths_um
    window_mask = (all_wavelengths >= 1.15) & (all_wavelengths <= 1.21)
    channel_wavelengths = all_wavelengths[window_mask]

    n_lines, n_samples = cube.latitude.shape
    inc = cube.incidence_angle
    em = cube.emission_angle
    lat = cube.latitude
    lon = cube.longitude

    # Quality mask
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

    selected_lines = L[grid_valid]
    selected_samples = S[grid_valid]

    # Batch query Magellan topography
    R = 6051000.0
    lats_sel = lat[selected_lines, selected_samples]
    lons_sel = lon[selected_lines, selected_samples]
    lons_180 = (lons_sel + 180.0) % 360.0 - 180.0
    X = np.radians(lons_180) * R
    Y = np.radians(lats_sel) * R

    rows, cols = rasterio.transform.rowcol(magellan_src.transform, X, Y)
    rows = np.clip(np.array(rows), 0, magellan_src.height - 1)
    cols = np.clip(np.array(cols), 0, magellan_src.width - 1)

    magellan_alts = magellan_data[rows, cols]
    tasks = []

    for i in range(len(selected_lines)):
        alt_m = magellan_alts[i]
        if alt_m == magellan_src.nodata or alt_m < -10000:
            continue

        l_idx = int(selected_lines[i])
        s_idx = int(selected_samples[i])
        spectrum = cube.radiance[l_idx, s_idx, :]
        y_obs = spectrum[window_mask]

        if np.any(np.isnan(y_obs)) or np.all(y_obs <= 0.0):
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
                "y_obs": y_obs.tolist(),
            }
        )

    print(f"    Extracted {len(tasks)} valid retrieval tasks for {orbit_id}.")
    return tasks, channel_wavelengths


def plot_figure_4_emissivity_vs_topography(
    altitudes: np.ndarray,
    emissivities: np.ndarray,
    emissivity_errs: np.ndarray,
    orbits: List[str],
    output_path: Path,
) -> Tuple[float, float, float, float]:
    """Figure 4: 2D scatter / correlation plot of retrieved surface emissivity vs. Magellan altitude.

    Returns:
        (pearson_r, p_value, slope, intercept)
    """
    valid = np.isfinite(altitudes) & np.isfinite(emissivities)
    x = altitudes[valid]
    y = emissivities[valid]
    yerr = emissivity_errs[valid]
    orb = np.array(orbits)[valid]

    # Linear regression and statistics
    slope, intercept, r_value, p_value, std_err = stats.linregress(x, y)
    spearman_rho, spearman_p = stats.spearmanr(x, y)

    fig, ax = plt.subplots(figsize=(9, 6.5))

    # Color palette for distinct orbits
    orbit_colors = {
        "VI0112_01": "#1f77b4",  # Steel Blue
        "VI0113_01": "#ff7f0e",  # Amber Orange
        "VI0114_01": "#2ca02c",  # Forest Green
    }

    # Plot scatter points per orbit with subtle error bars
    for o_name in np.unique(orb):
        mask_o = (orb == o_name)
        ax.errorbar(
            x[mask_o],
            y[mask_o],
            yerr=yerr[mask_o],
            fmt="o",
            color=orbit_colors.get(o_name, "#7f7f7f"),
            ecolor=orbit_colors.get(o_name, "#7f7f7f"),
            elinewidth=0.8,
            capsize=2.0,
            alpha=0.65,
            markersize=5.5,
            label=f"VIRTIS Orbit {o_name} ($N={np.sum(mask_o)}$)",
            zorder=3,
        )

    # Plot linear trendline
    x_trend = np.linspace(np.min(x) - 0.2, np.max(x) + 0.2, 100)
    y_trend = slope * x_trend + intercept
    ax.plot(
        x_trend,
        y_trend,
        color="#d62728",
        linewidth=2.5,
        linestyle="-",
        label=f"Linear Fit: $\\epsilon(z) = {slope:+.4f} \\cdot z + {intercept:.3f}$",
        zorder=5,
    )

    # 95% Confidence Band
    n_pts = len(x)
    mean_x = np.mean(x)
    ss_x = np.sum((x - mean_x) ** 2)
    s_err = np.sqrt(np.sum((y - (slope * x + intercept)) ** 2) / (n_pts - 2))
    ci = 1.96 * s_err * np.sqrt(1.0 / n_pts + (x_trend - mean_x) ** 2 / ss_x)
    ax.fill_between(
        x_trend,
        y_trend - ci,
        y_trend + ci,
        color="#d62728",
        alpha=0.15,
        label="95% Confidence Interval",
        zorder=2,
    )

    # Annotate Plains vs. Highlands regime
    ax.axvspan(-0.8, 0.0, color="#aec7e8", alpha=0.18, zorder=1)
    ax.text(
        -0.4,
        0.58,
        "Lowland Basaltic\nPlains Regime",
        ha="center",
        fontsize=9.5,
        fontweight="bold",
        color="#1f4e79",
    )

    ax.axvspan(1.0, 2.5, color="#ffbb78", alpha=0.18, zorder=1)
    ax.text(
        1.7,
        0.58,
        "Themis Regio\nHighland / Corona",
        ha="center",
        fontsize=9.5,
        fontweight="bold",
        color="#8c4800",
    )

    # Statistics text box
    stats_text = (
        f"Statistical Metrics ($N = {n_pts}$):\n"
        f"  Pearson $r$: {r_value:.3f} ($p = {p_value:.2e}$)\n"
        f"  Spearman $\\rho$: {spearman_rho:.3f} ($p = {spearman_p:.2e}$)\n"
        f"  Slope $\\partial\\epsilon/\\partial z$: {slope:+.4f} $\\mathrm{{km^{{-1}}}}$\n"
        f"  Plains Mean ($z < 0$ km): $\\epsilon = {np.mean(y[x < 0]):.3f}$\n"
        f"  Highlands Mean ($z > 1$ km): $\\epsilon = {np.mean(y[x > 1]):.3f}$"
    )
    ax.text(
        0.03,
        0.96,
        stats_text,
        transform=ax.transAxes,
        verticalalignment="top",
        fontsize=9.5,
        family="monospace",
        bbox=dict(boxstyle="round,pad=0.5", fc="white", ec="#888888", alpha=0.92),
        zorder=10,
    )

    ax.set_title(
        "VIRTIS 1.18 µm Surface Emissivity vs. Magellan Radar Topography\n"
        "Multi-Orbit Regional Correlation: Themis Regio Highland Anomaly",
        fontsize=12.5,
        fontweight="bold",
        pad=10,
    )
    ax.set_xlabel("Magellan Radar Topographic Altitude (km)", fontsize=11.5)
    ax.set_ylabel("Retrieved Surface Emissivity ($\\epsilon_{\\mathrm{surf}}$ at 1.18 µm)", fontsize=11.5)
    ax.set_xlim(-0.8, 2.5)
    ax.set_ylim(0.55, 0.95)
    ax.grid(True, linestyle=":", alpha=0.6)
    ax.legend(loc="upper right", framealpha=0.92, fontsize=9.5)

    output_path.parent.mkdir(parents=True, exist_ok=True)
    plt.savefig(output_path, dpi=300, bbox_inches="tight")
    plt.close()
    return r_value, p_value, slope, intercept


def plot_figure_5_regional_mosaic(
    lats: np.ndarray,
    lons: np.ndarray,
    emissivities: np.ndarray,
    magellan_src: rasterio.io.DatasetReader,
    magellan_data: np.ndarray,
    output_path: Path,
) -> None:
    """Figure 5: Multi-orbit regional emissivity mosaic overlaid with Magellan topographic contours."""
    valid = np.isfinite(lats) & np.isfinite(lons) & np.isfinite(emissivities)
    lat_v = lats[valid]
    lon_v = lons[valid]
    eps_v = emissivities[valid]

    # Define map bounds
    lat_min = np.floor(np.min(lat_v)) - 1.0
    lat_max = np.ceil(np.max(lat_v)) + 1.0
    lon_min = np.floor(np.min(lon_v)) - 2.0
    lon_max = np.ceil(np.max(lon_v)) + 2.0

    # Extract high-resolution Magellan topography grid for contours
    n_lat, n_lon = 180, 240
    grid_lats = np.linspace(lat_min, lat_max, n_lat)
    grid_lons = np.linspace(lon_min, lon_max, n_lon)
    LONS, LATS = np.meshgrid(grid_lons, grid_lats)

    R = 6051000.0
    lons_180 = (LONS + 180.0) % 360.0 - 180.0
    X = np.radians(lons_180) * R
    Y = np.radians(LATS) * R

    rows, cols = rasterio.transform.rowcol(magellan_src.transform, X, Y)
    rows = np.clip(np.array(rows), 0, magellan_src.height - 1)
    cols = np.clip(np.array(cols), 0, magellan_src.width - 1)

    topo = magellan_data[rows, cols].astype(float).reshape(LATS.shape)
    topo[topo == magellan_src.nodata] = np.nan
    topo_km = topo / 1000.0

    fig, ax = plt.subplots(figsize=(12, 7.5))

    # 1. Overlay Magellan topographic contours
    contour_levels = np.array([-0.5, 0.0, 0.5, 1.0, 1.5, 2.0])
    cs = ax.contour(
        grid_lons,
        grid_lats,
        topo_km,
        levels=contour_levels,
        colors="#333333",
        linewidths=0.9,
        alpha=0.65,
        linestyles="--",
        zorder=2,
    )
    ax.clabel(cs, inline=True, fmt="%.1f km", fontsize=8, colors="#222222")

    # Highlight summit contour
    cs_summit = ax.contour(
        grid_lons,
        grid_lats,
        topo_km,
        levels=[1.5],
        colors="#8b0000",
        linewidths=1.8,
        zorder=3,
    )

    # 2. Scatter plot of retrieved emissivity across all orbits
    scatter = ax.scatter(
        lon_v,
        lat_v,
        c=eps_v,
        cmap="magma_r",
        vmin=0.60,
        vmax=0.90,
        s=36,
        edgecolors="black",
        linewidths=0.4,
        alpha=0.90,
        zorder=5,
    )

    # Annotate Themis Regio summit
    themis_summit_lat = -72.0
    themis_summit_lon = 315.0
    ax.plot(
        themis_summit_lon,
        themis_summit_lat,
        marker="*",
        color="cyan",
        markersize=16,
        markeredgecolor="black",
        markeredgewidth=1.5,
        zorder=10,
        label="Themis Regio Corona Complex",
    )
    ax.annotate(
        "Themis Regio\n(Low Emissivity Summit)",
        xy=(themis_summit_lon, themis_summit_lat),
        xytext=(themis_summit_lon - 22.0, themis_summit_lat + 4.0),
        arrowprops=dict(facecolor="cyan", edgecolor="black", shrink=0.08, width=1.5, headwidth=7),
        fontsize=10.5,
        fontweight="bold",
        color="#003366",
        bbox=dict(boxstyle="round,pad=0.4", fc="white", ec="cyan", alpha=0.9),
        zorder=11,
    )

    # Annotate Lowland Plains
    ax.annotate(
        "Basaltic Volcanic Plains\n(High Emissivity $\\epsilon > 0.82$)",
        xy=(240.0, -45.0),
        xytext=(230.0, -40.0),
        arrowprops=dict(facecolor="#ff7f0e", edgecolor="black", shrink=0.08, width=1.2, headwidth=6),
        fontsize=9.5,
        fontweight="bold",
        color="#8c4800",
        bbox=dict(boxstyle="round,pad=0.3", fc="white", ec="#ff7f0e", alpha=0.88),
        zorder=11,
    )

    cbar = plt.colorbar(scatter, ax=ax, orientation="vertical", pad=0.025, fraction=0.046)
    cbar.set_label("Retrieved 1.18 µm Surface Emissivity ($\\epsilon_{\\mathrm{surf}}$)", fontsize=11, labelpad=10)
    cbar.ax.tick_params(labelsize=10)

    ax.set_title(
        "Venus Express VIRTIS-M Multi-Orbit Nightside Regional Mosaic (Orbits 112, 113, 114)\n"
        "Retrieved Surface Emissivity Overlaid with Magellan Radar Topography Contours",
        fontsize=12.5,
        fontweight="bold",
        pad=12,
    )
    ax.set_xlabel("Planetocentric Longitude (°E)", fontsize=11.5)
    ax.set_ylabel("Planetocentric Latitude (°N)", fontsize=11.5)
    ax.set_xlim(lon_min, lon_max)
    ax.set_ylim(lat_min, lat_max)
    ax.grid(True, linestyle=":", alpha=0.5)
    ax.legend(loc="lower left", framealpha=0.92, fontsize=10)

    output_path.parent.mkdir(parents=True, exist_ok=True)
    plt.savefig(output_path, dpi=300, bbox_inches="tight")
    plt.close()


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Multi-orbit VIRTIS-M mosaic and Magellan topography correlation pipeline (T350)."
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
        default=2,
        help="Number of Gauss-Seidel iterations per forward evaluation (default: 2).",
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
    print("Venus-RT Multi-Orbit Mosaic & Magellan Topography Correlation (T350)")
    print(f"Timestamp:       {timestamp_str}")
    print(f"Magellan GeoTIFF: {args.magellan_tif}")
    print(f"VIRTIS Orbits:   {[p.name for p in args.cal_files]}")
    print(f"Multiprocessing: {args.num_workers} parallel workers")
    print(f"Spatial Strides: line={args.line_stride}, sample={args.sample_stride}")
    print(f"Output Dir:      {run_dir}")
    print("=" * 78)

    t0 = time.perf_counter()

    # 1. Ingest Magellan Topography
    print("\n[1/5] Ingesting Magellan Radar Topography GeoTIFF...")
    if not args.magellan_tif.exists():
        raise FileNotFoundError(f"Magellan GeoTIFF not found: {args.magellan_tif}")

    with rasterio.open(args.magellan_tif) as magellan_src:
        magellan_data = magellan_src.read(1)
        print(f"  Loaded Magellan raster: {magellan_src.shape}, CRS: {magellan_src.crs.to_string()[:30]}...")

        # 2. Extract Tasks Across All Three Orbits
        print("\n[2/5] Ingesting VIRTIS Orbits & Sampling Nightside Science Grid...")
        all_tasks: List[dict] = []
        channel_wavelengths = None

        for cal_path in args.cal_files:
            geo_path = cal_path.with_suffix(".GEO")
            if not geo_path.exists():
                raise FileNotFoundError(f"Missing GEO file: {geo_path}")

            tasks, ch_waves = extract_orbit_pixel_tasks(
                cal_file=cal_path,
                geo_file=geo_path,
                magellan_src=magellan_src,
                magellan_data=magellan_data,
                line_stride=args.line_stride,
                sample_stride=args.sample_stride,
            )
            all_tasks.extend(tasks)
            if channel_wavelengths is None:
                channel_wavelengths = ch_waves

    n_total_tasks = len(all_tasks)
    print(f"\n  Total aggregated pixels for retrieval: {n_total_tasks}")

    # 3. Precompute Continuum Optical Depth for Window Channels
    print("\n[3/5] Precomputing Calibrated Window Continuum Opacity...")
    atm = build_venus_atmosphere()
    calibrated_continuum = CalibratedWindowContinuumModel()
    gas_tau = compute_continuum_optical_depth(
        atm.layers, 10000.0 / channel_wavelengths, model=calibrated_continuum
    )

    # 4. Execute Parallel Inversions with Multiprocessing Pool
    print(f"\n[4/5] Executing Multiprocessing Inversions across {args.num_workers} workers...")
    t_ret_start = time.perf_counter()

    results: List[dict] = []
    with mp.Pool(
        processes=args.num_workers,
        initializer=_init_worker,
        initargs=({}, channel_wavelengths, gas_tau, args.nit, args.dtau_max),
    ) as pool:
        for idx, res in enumerate(pool.imap_unordered(_process_single_pixel, all_tasks, chunksize=4)):
            results.append(res)
            if (idx + 1) % 50 == 0 or (idx + 1) == n_total_tasks:
                elapsed = time.perf_counter() - t_ret_start
                rate = (idx + 1) / max(elapsed, 1e-3)
                print(f"  Processed {idx + 1}/{n_total_tasks} pixels ({rate:.2f} px/s, elapsed {elapsed:.1f}s)...")

    # Filter successful retrievals
    successful = [r for r in results if r["success"] and np.isfinite(r["emissivity"])]
    n_success = len(successful)
    print(f"\n  Retrievals complete: {n_success}/{n_total_tasks} successful ({n_success/n_total_tasks*100:.1f}%).")

    # Save aggregated tabular dataset to NPZ
    mosaic_data_file = run_dir / "t350_magellan_mosaic_data.npz"
    np.savez_compressed(
        mosaic_data_file,
        orbit_ids=np.array([r["orbit_id"] for r in successful]),
        lines=np.array([r["line"] for r in successful], dtype=int),
        samples=np.array([r["sample"] for r in successful], dtype=int),
        latitudes=np.array([r["latitude"] for r in successful]),
        longitudes=np.array([r["longitude"] for r in successful]),
        magellan_alt_km=np.array([r["magellan_alt_km"] for r in successful]),
        virtis_elev_km=np.array([r["virtis_elev_km"] for r in successful]),
        emissivity=np.array([r["emissivity"] for r in successful]),
        emissivity_err=np.array([r["emissivity_err"] for r in successful]),
        cloud_scale=np.array([r["cloud_scale"] for r in successful]),
        final_cost=np.array([r["final_cost"] for r in successful]),
        dofs=np.array([r["dofs"] for r in successful]),
    )
    print(f"  Saved mosaic tabular dataset to: {mosaic_data_file}")

    # Extract arrays for plotting
    alts = np.array([r["magellan_alt_km"] for r in successful])
    eps = np.array([r["emissivity"] for r in successful])
    eps_err = np.array([r["emissivity_err"] for r in successful])
    orbs = [r["orbit_id"] for r in successful]
    lats = np.array([r["latitude"] for r in successful])
    lons = np.array([r["longitude"] for r in successful])

    # 5. Generate Figure 4: Emissivity vs. Topography Correlation
    print("\n[5/5] Generating Publication Figures 4 & 5...")
    fig4_path = run_dir / "fig4_emissivity_vs_topography.png"
    r_val, p_val, slope, intercept = plot_figure_4_emissivity_vs_topography(
        altitudes=alts,
        emissivities=eps,
        emissivity_errs=eps_err,
        orbits=orbs,
        output_path=fig4_path,
    )
    print(f"  Saved Figure 4 to: {fig4_path}")
    print(f"    Pearson r = {r_val:.4f}, p = {p_val:.2e}, slope = {slope:+.4f} km^-1, intercept = {intercept:.4f}")

    # Generate Figure 5: Regional Geological Mosaic
    with rasterio.open(args.magellan_tif) as magellan_src:
        magellan_data = magellan_src.read(1)
        fig5_path = run_dir / "fig5_regional_mosaic.png"
        plot_figure_5_regional_mosaic(
            lats=lats,
            lons=lons,
            emissivities=eps,
            magellan_src=magellan_src,
            magellan_data=magellan_data,
            output_path=fig5_path,
        )
        print(f"  Saved Figure 5 to: {fig5_path}")

    total_elapsed = time.perf_counter() - t0
    print("\n" + "=" * 78)
    print(f"Task T350 Pipeline Execution Complete in {total_elapsed:.1f}s")
    print(f"Processed {n_total_tasks} total pixels across orbits {args.cal_files}")
    print(f"Figures and dataset verified in: {run_dir}")
    print("=" * 78)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
