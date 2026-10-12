#!/usr/bin/env python3
"""First End-to-End Integration Experiment: Venus Nightside 1.18 µm Window (T230).

Couples all foundational pillars of the Venus-RT framework into an end-to-end forward model:
  1. Atmosphere (T200): VIRA-1985 reference model (0-100 km, z_boa = 0.0 km).
  2. Continuum (T210): Bézard et al. (2011) CO2-CO2 collision-induced absorption (CIA).
  3. Spectroscopy & Coupling (T170/T220): Streaming HITEMP2024 line-by-line Voigt opacity.
  4. Planck Thermal Sources (T120): Local thermodynamic equilibrium (LTE) emission.
  5. Formal RTE Solver (T100): Thermal absorption-only formal solution (nadir, mu = -1.0).

Simulates the Top-Of-Atmosphere (TOA) spectral radiance in the 1.18 µm near-infrared
transparency window (8400 to 8600 cm^-1 at 0.1 cm^-1 resolution) and generates
publication-grade figures and reproducible data artifacts.

Usage:
    python experiments/scripts/run_t230_first_integration.py
"""

from __future__ import annotations

import argparse
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import platform
import resource
import subprocess
import sys
import time

import numpy as np

# Project imports
from venus_rt.atmosphere import (
    TraceGasScenario,
    build_venus_atmosphere,
)
from venus_rt.rt.thermal.absorption_only import thermal_absorption_upward
from venus_rt.spectroscopy import (
    Bezard2011ContinuumModel,
    compute_total_atmospheric_optical_depth,
)
from venus_rt.spectroscopy.absorption import validate_wavenumber_grid
from venus_rt.spectroscopy.units import wavenumber_cm_inv_to_wavelength_um

REPO_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_CACHE_ROOT = Path("/mnt/d/venus-rt/processed-data/block_cache")
DEFAULT_RUNS_DIR = REPO_ROOT / "results" / "runs"


def git_commit_hash() -> str | None:
    """Retrieve the current HEAD git commit hash."""
    try:
        return (
            subprocess.check_output(
                ["git", "rev-parse", "HEAD"],
                cwd=REPO_ROOT,
                text=True,
                stderr=subprocess.DEVNULL,
            )
            .strip()
        )
    except Exception:
        return None


def git_is_dirty() -> bool | None:
    """Check whether git working directory has uncommitted changes."""
    try:
        out = subprocess.check_output(
            ["git", "status", "--porcelain"],
            cwd=REPO_ROOT,
            text=True,
            stderr=subprocess.DEVNULL,
        )
        return bool(out.strip())
    except Exception:
        return None


def create_publication_plot(
    wavenumber_grid: np.ndarray,
    wavelength_grid: np.ndarray,
    col_tau_total: np.ndarray,
    col_tau_lines: np.ndarray,
    col_tau_cont: np.ndarray,
    i_toa_nu: np.ndarray,
    i_toa_lambda: np.ndarray,
    output_png: Path,
) -> None:
    """Generate a publication-grade multi-panel diagnostic figure.

    Panel 1: Total vertical column optical depth across the window (total, lines, continuum).
    Panel 2: Monochromatic Top-Of-Atmosphere nightside radiance I_TOA(nu) [W m^-2 sr^-1 (cm^-1)^-1].
    Panel 3: Monochromatic Top-Of-Atmosphere nightside radiance I_TOA(lambda) [W m^-2 sr^-1 µm^-1].
    """
    try:
        os.environ.setdefault("MPLCONFIGDIR", "/tmp/matplotlib")
        import matplotlib
        matplotlib.use("Agg")
        import matplotlib.pyplot as plt
    except ImportError as exc:
        raise RuntimeError(
            "matplotlib is required to generate the publication plot. "
            "Please ensure matplotlib is installed in the active environment."
        ) from exc

    fig, axes = plt.subplots(3, 1, figsize=(10, 11), sharex=False, constrained_layout=True)

    # Panel 1: Vertical column optical depths
    ax0 = axes[0]
    ax0.semilogy(wavenumber_grid, col_tau_total, color="black", lw=1.2, label=r"Total $\tau_{\mathrm{col}}$")
    ax0.semilogy(
        wavenumber_grid,
        col_tau_lines,
        color="#1f77b4",
        lw=0.8,
        alpha=0.85,
        label=r"CO$_2$ Line-by-Line (HITEMP2024)",
    )
    ax0.semilogy(
        wavenumber_grid,
        col_tau_cont,
        color="#d62728",
        lw=1.5,
        ls="--",
        label=r"Continuum / CIA (Bézard et al. 2011)",
    )
    ax0.set_ylabel(r"Column Optical Depth $\tau_{\mathrm{col}}$", fontsize=11)
    ax0.set_xlabel(r"Wavenumber $\nu$ [cm$^{-1}$]", fontsize=11)
    ax0.set_title(
        r"Venus 1.18 $\mu$m Window: Vertical Column Optical Depth (0–100 km)",
        fontsize=12,
        fontweight="bold",
    )
    ax0.grid(True, which="both", ls=":", alpha=0.5)
    ax0.legend(loc="upper right", framealpha=0.9, fontsize=9.5)
    ax0.set_xlim(wavenumber_grid.min(), wavenumber_grid.max())

    # Top secondary axis for wavelength
    secax0 = ax0.secondary_xaxis(
        "top",
        functions=(
            lambda nu: 1.0e4 / np.maximum(nu, 1.0e-6),
            lambda lam: 1.0e4 / np.maximum(lam, 1.0e-6),
        ),
    )
    secax0.set_xlabel(r"Wavelength $\lambda$ [$\mu$m]", fontsize=10)

    # Panel 2: TOA Spectral Radiance vs Wavenumber
    ax1 = axes[1]
    ax1.plot(wavenumber_grid, i_toa_nu, color="#2ca02c", lw=1.0)
    ax1.set_ylabel(
        r"$I_{\mathrm{TOA}}(\nu)$ [W m$^{-2}$ sr$^{-1}$ (cm$^{-1}$)$^{-1}$]",
        fontsize=11,
    )
    ax1.set_xlabel(r"Wavenumber $\nu$ [cm$^{-1}$]", fontsize=11)
    ax1.set_title(
        r"Top-Of-Atmosphere Nightside Spectral Radiance $I_{\mathrm{TOA}}(\nu)$",
        fontsize=12,
        fontweight="bold",
    )
    ax1.grid(True, ls=":", alpha=0.5)
    ax1.set_xlim(wavenumber_grid.min(), wavenumber_grid.max())
    ax1.set_ylim(bottom=0.0)

    # Panel 3: TOA Spectral Radiance vs Wavelength
    # Note: wavelength decreases as wavenumber increases, so sort arrays for clean plotting
    sort_idx = np.argsort(wavelength_grid)
    lam_sorted = wavelength_grid[sort_idx]
    i_lambda_sorted = i_toa_lambda[sort_idx]

    ax2 = axes[2]
    ax2.plot(lam_sorted, i_lambda_sorted, color="#9467bd", lw=1.0)
    ax2.set_ylabel(
        r"$I_{\mathrm{TOA}}(\lambda)$ [W m$^{-2}$ sr$^{-1}$ $\mu$m$^{-1}$]",
        fontsize=11,
    )
    ax2.set_xlabel(r"Wavelength $\lambda$ [$\mu$m]", fontsize=11)
    ax2.set_title(
        r"Top-Of-Atmosphere Nightside Spectral Radiance $I_{\mathrm{TOA}}(\lambda)$",
        fontsize=12,
        fontweight="bold",
    )
    ax2.grid(True, ls=":", alpha=0.5)
    ax2.set_xlim(lam_sorted.min(), lam_sorted.max())
    ax2.set_ylim(bottom=0.0)

    plt.savefig(output_png, dpi=300)
    plt.close(fig)


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Execute T230 first end-to-end integration forward model in the 1.18 µm window."
    )
    parser.add_argument(
        "--cache-root",
        type=Path,
        default=DEFAULT_CACHE_ROOT,
        help="Path to T170 production spectroscopy block cache.",
    )
    parser.add_argument(
        "--output-dir",
        type=Path,
        default=None,
        help="Custom output run directory (defaults to results/runs/T230_first_integration_<timestamp>).",
    )
    parser.add_argument(
        "--wavenumber-min",
        type=float,
        default=8400.0,
        help="Lower wavenumber bound in cm^-1 (default: 8400.0).",
    )
    parser.add_argument(
        "--wavenumber-max",
        type=float,
        default=8600.0,
        help="Upper wavenumber bound in cm^-1 (default: 8600.0).",
    )
    parser.add_argument(
        "--delta-nu",
        type=float,
        default=0.1,
        help="Spectral grid spacing in cm^-1 (default: 0.1).",
    )
    parser.add_argument(
        "--wing-cutoff",
        type=float,
        default=25.0,
        help="Line wing cutoff radius W in cm^-1 (default: 25.0).",
    )
    parser.add_argument(
        "--surface-altitude-km",
        type=float,
        default=0.0,
        help="Bottom surface altitude anchor z_boa in km (default: 0.0).",
    )
    parser.add_argument(
        "--surface-emissivity",
        type=float,
        default=1.0,
        help="Surface thermal emissivity epsilon in [0, 1] (default: 1.0).",
    )
    parser.add_argument(
        "--chunk-size",
        type=int,
        default=4096,
        help="Number of lines streamed per memory chunk (default: 4096).",
    )

    args = parser.parse_args()

    t_start = time.perf_counter()
    timestamp_str = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    run_id = f"T230_first_integration_{timestamp_str}"

    if args.output_dir is not None:
        run_dir = args.output_dir
    else:
        run_dir = DEFAULT_RUNS_DIR / run_id
    run_dir.mkdir(parents=True, exist_ok=True)

    print("=" * 80)
    print(f"Venus-RT T230: First End-to-End Integration Experiment")
    print(f"Run ID:        {run_id}")
    print(f"Output Directory: {run_dir}")
    print("=" * 80)

    # 1. Atmospheric Model Construction (T200)
    print("\n--- Step 1: Building Venus Atmosphere (T200) ---")
    scenario = TraceGasScenario()
    atm = build_venus_atmosphere(
        surface_altitude_km=args.surface_altitude_km,
        top_altitude_km=100.0,
        trace_gas_scenario=scenario,
    )
    print(f"  Atmospheric Levels: {atm.n_levels} (z = {atm.levels.z_km[0]:.1f} to {atm.levels.z_km[-1]:.1f} km)")
    print(f"  Atmospheric Layers: {atm.n_layers} layers")
    print(f"  Surface Temperature: {atm.surface_temperature_k:.2f} K")
    print(f"  Surface Pressure:    {atm.surface_pressure_bar:.2f} bar")
    print(f"  Total Column Mass:   {atm.total_column_mass_kg_m2:.2f} kg m^-2")

    # 2. Continuum Absorption Model (T210)
    print("\n--- Step 2: Initializing Continuum Absorption Model (T210) ---")
    continuum_model = Bezard2011ContinuumModel()
    print(f"  Selected Model: {type(continuum_model).__name__}")
    print("  Reference Citation: Bézard et al. (2011, Icarus 216, 173–183)")

    # 3. Spectral Grid Definition
    print("\n--- Step 3: Constructing Monochromatic Spectral Grid ---")
    n_pts = int(round((args.wavenumber_max - args.wavenumber_min) / args.delta_nu)) + 1
    wavenumber_grid = np.linspace(args.wavenumber_min, args.wavenumber_max, n_pts)
    validate_wavenumber_grid(wavenumber_grid)
    wavelength_grid = wavenumber_cm_inv_to_wavelength_um(wavenumber_grid)
    print(
        f"  Spectral Interval: {args.wavenumber_min:.1f} to {args.wavenumber_max:.1f} cm^-1 "
        f"({wavelength_grid.min():.4f} to {wavelength_grid.max():.4f} µm)"
    )
    print(f"  Resolution:        dnu = {args.delta_nu} cm^-1 ({len(wavenumber_grid)} monochromatic points)")
    print(f"  Wing Cutoff (W):   {args.wing_cutoff:.1f} cm^-1")

    # 4. Opacity Coupling (T220)
    print("\n--- Step 4: Coupling Gas and Continuum Opacity (T220) ---")
    if not args.cache_root.exists():
        raise FileNotFoundError(
            f"Production block cache not found at {args.cache_root}. "
            "Please check cache root directory path."
        )

    t_coupling_start = time.perf_counter()
    coupled = compute_total_atmospheric_optical_depth(
        atmosphere=atm,
        wavenumber_grid_cm_inv=wavenumber_grid,
        block_cache_root=args.cache_root,
        wing_cutoff_cm_inv=args.wing_cutoff,
        continuum_model=continuum_model,
        layer_order="toa_to_boa",
        chunk_size=args.chunk_size,
    )
    t_coupling_elapsed = time.perf_counter() - t_coupling_start
    print(f"  Opacity coupling completed in {t_coupling_elapsed:.2f} s")
    print(f"  Lines Processed:   {coupled.n_lines_processed:,}")
    print(f"  Lines Accumulated: {coupled.n_lines_accumulated:,}")

    # Vertical column optical depth components
    col_tau_total = np.sum(coupled.delta_tau_total, axis=0)
    col_tau_lines = np.sum(coupled.delta_tau_lines, axis=0)
    col_tau_cont = np.sum(coupled.delta_tau_continuum, axis=0)
    print(
        f"  Column Optical Depth Range: min = {col_tau_total.min():.4f}, "
        f"mean = {col_tau_total.mean():.4f}, max = {col_tau_total.max():.4f}"
    )
    print(
        f"  Continuum Column Optical Depth: mean = {col_tau_cont.mean():.4f} "
        f"({100.0 * col_tau_cont.mean() / col_tau_total.mean():.1f}% of mean total)"
    )

    # 5. Formal Radiative Transfer Solution (T100)
    print("\n--- Step 5: Executing Formal RTE Solver (T100) ---")
    t_rte_start = time.perf_counter()

    # Surface blackbody emission
    b_surf = atm.planck_surface_cm_inv(wavenumber_grid)
    i_boa = args.surface_emissivity * b_surf

    # Layer atmospheric Planck sources (TOA -> BOA)
    source_radiance = coupled.planck_source_t100(atm)

    # Monochromatic upward formal solution at nadir (mu = -1.0)
    rte_result = thermal_absorption_upward(
        mu=-1.0,
        delta_tau_abs=coupled.delta_tau_t100,
        source_radiance=source_radiance,
        I_boa=i_boa,
    )
    t_rte_elapsed = time.perf_counter() - t_rte_start
    print(f"  Formal RTE solver completed in {t_rte_elapsed * 1000.0:.2f} ms")

    i_toa_nu = rte_result.emergent_radiance

    # 6. Radiance Conversions & Integration
    print("\n--- Step 6: Converting Spectral Units & Integrating Radiance ---")
    # Conversion from per cm^-1 to per µm:
    # I_lambda = I_nu * |dnu/dlambda| = I_nu * (nu^2 / 1.0e4)
    jacobian_nu_to_lambda = (wavenumber_grid**2) / 1.0e4
    i_toa_lambda = i_toa_nu * jacobian_nu_to_lambda

    # Also compute surface emission in wavelength units for metadata
    i_boa_lambda = i_boa * jacobian_nu_to_lambda

    # Numerical integration across the spectral window
    integrated_radiance_w_m2_sr = float(np.trapezoid(i_toa_nu, wavenumber_grid))
    # Upward hemispheric flux for isotropic emission (F = pi * I)
    integrated_flux_w_m2 = float(np.pi * integrated_radiance_w_m2_sr)

    peak_idx_nu = int(np.argmax(i_toa_nu))
    peak_wavenumber = float(wavenumber_grid[peak_idx_nu])
    peak_radiance_nu = float(i_toa_nu[peak_idx_nu])

    peak_idx_lam = int(np.argmax(i_toa_lambda))
    peak_wavelength = float(wavelength_grid[peak_idx_lam])
    peak_radiance_lambda = float(i_toa_lambda[peak_idx_lam])

    print(f"  Peak Radiance (nu):     {peak_radiance_nu:.4e} W m^-2 sr^-1 (cm^-1)^-1 at {peak_wavenumber:.2f} cm^-1")
    print(f"  Peak Radiance (lambda): {peak_radiance_lambda:.4e} W m^-2 sr^-1 µm^-1 at {peak_wavelength:.4f} µm")
    print(f"  Window-Integrated Radiance: {integrated_radiance_w_m2_sr:.4e} W m^-2 sr^-1")
    print(f"  Window-Integrated Flux:     {integrated_flux_w_m2:.4e} W m^-2")

    # 7. Profiling & Environmental Stats
    t_total_elapsed = time.perf_counter() - t_start
    rusage = resource.getrusage(resource.RUSAGE_SELF)
    peak_rss_kib = int(rusage.ru_maxrss)
    peak_rss_mib = float(peak_rss_kib / 1024.0)

    print("\n--- Resource Profiling ---")
    print(f"  Total Elapsed Time: {t_total_elapsed:.2f} s")
    print(f"  Peak RSS Memory:    {peak_rss_mib:.2f} MiB")

    # 8. Save Compressed Spectral Arrays (.npz)
    npz_path = run_dir / "spectral_radiance_t230.npz"
    print(f"\n--- Step 7: Saving Data Products ---")
    print(f"  Saving spectral arrays archive to {npz_path}...")
    np.savez_compressed(
        npz_path,
        wavenumber_grid_cm_inv=wavenumber_grid,
        wavelength_grid_um=wavelength_grid,
        delta_tau_total_layer=coupled.delta_tau_t100,
        delta_tau_lines_layer=coupled.delta_tau_lines,
        delta_tau_continuum_layer=coupled.delta_tau_continuum,
        column_optical_depth_total=col_tau_total,
        column_optical_depth_lines=col_tau_lines,
        column_optical_depth_continuum=col_tau_cont,
        i_toa_wavenumber=i_toa_nu,
        i_toa_wavelength=i_toa_lambda,
        i_boa_wavenumber=i_boa,
        i_boa_wavelength=i_boa_lambda,
        z_mid_km=atm.layers.z_mid_km,
        p_mid_bar=atm.layers.p_mid_bar,
        t_mid_k=atm.layers.t_mid_k,
        z_levels_km=atm.levels.z_km,
        p_levels_bar=atm.levels.p_bar,
        t_levels_k=atm.levels.t_k,
    )

    # 9. Generate Publication Plot (.png)
    png_path = run_dir / "t230_first_integration_1_18um_window.png"
    print(f"  Generating publication plot at {png_path}...")
    create_publication_plot(
        wavenumber_grid=wavenumber_grid,
        wavelength_grid=wavelength_grid,
        col_tau_total=col_tau_total,
        col_tau_lines=col_tau_lines,
        col_tau_cont=col_tau_cont,
        i_toa_nu=i_toa_nu,
        i_toa_lambda=i_toa_lambda,
        output_png=png_path,
    )

    # 10. Write Summary JSON
    summary_path = run_dir / "summary.json"
    summary_data = {
        "run_id": run_id,
        "timestamp_utc": timestamp_str,
        "git_commit": git_commit_hash(),
        "git_dirty": git_is_dirty(),
        "platform": {
            "system": platform.system(),
            "release": platform.release(),
            "machine": platform.machine(),
            "python_version": platform.python_version(),
        },
        "performance": {
            "total_elapsed_seconds": t_total_elapsed,
            "coupling_elapsed_seconds": t_coupling_elapsed,
            "rte_elapsed_seconds": t_rte_elapsed,
            "peak_rss_kib": peak_rss_kib,
            "peak_rss_mib": peak_rss_mib,
        },
        "atmosphere": {
            "model": "VIRA-1985 (Table 1)",
            "surface_altitude_km": args.surface_altitude_km,
            "surface_temperature_k": float(atm.surface_temperature_k),
            "surface_pressure_bar": float(atm.surface_pressure_bar),
            "n_levels": atm.n_levels,
            "n_layers": atm.n_layers,
            "trace_gas_scenario": "nominal",
        },
        "spectroscopy": {
            "window_min_cm_inv": args.wavenumber_min,
            "window_max_cm_inv": args.wavenumber_max,
            "delta_nu_cm_inv": args.delta_nu,
            "n_spectral_points": len(wavenumber_grid),
            "wing_cutoff_cm_inv": args.wing_cutoff,
            "continuum_model": type(continuum_model).__name__,
            "cache_root": str(args.cache_root),
            "n_lines_processed": coupled.n_lines_processed,
            "n_lines_accumulated": coupled.n_lines_accumulated,
        },
        "radiative_transfer": {
            "solver": "thermal_absorption_upward",
            "geometry_mu": -1.0,
            "surface_emissivity": args.surface_emissivity,
            "nadir_observation": True,
        },
        "radiometric_results": {
            "peak_radiance_wavenumber_W_m2_sr_cm": peak_radiance_nu,
            "wavenumber_at_peak_radiance_cm_inv": peak_wavenumber,
            "peak_radiance_wavelength_W_m2_sr_um": peak_radiance_lambda,
            "wavelength_at_peak_radiance_um": peak_wavelength,
            "window_integrated_radiance_W_m2_sr": integrated_radiance_w_m2_sr,
            "window_integrated_flux_W_m2": integrated_flux_w_m2,
            "column_optical_depth_min": float(col_tau_total.min()),
            "column_optical_depth_mean": float(col_tau_total.mean()),
            "column_optical_depth_max": float(col_tau_total.max()),
            "column_continuum_optical_depth_mean": float(col_tau_cont.mean()),
            "column_lines_optical_depth_mean": float(col_tau_lines.mean()),
        },
        "artifacts": {
            "spectral_arrays_npz": str(npz_path),
            "figure_png": str(png_path),
            "summary_json": str(summary_path),
        },
    }

    print(f"  Saving summary metadata to {summary_path}...")
    summary_path.write_text(json.dumps(summary_data, indent=2), encoding="utf-8")

    print("\n" + "=" * 80)
    print("Integration Run Complete!")
    print(f"  Arrays:  {npz_path}")
    print(f"  Figure:  {png_path}")
    print(f"  Summary: {summary_path}")
    print("=" * 80)

    return 0


if __name__ == "__main__":
    sys.exit(main())
