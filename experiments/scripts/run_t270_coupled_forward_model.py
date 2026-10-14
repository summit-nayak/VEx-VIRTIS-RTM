#!/usr/bin/env python3
"""Coupled Venus nightside 1.18 µm window emission forward model benchmark (T270).

Couples:
- VIRA-1985 100-layer thermodynamic atmosphere profile (T200);
- Gas absorption (Bézard et al. 2011 CO2-CO2 CIA continuum + line opacity);
- Multimodal sulfuric acid aerosol and cloud scattering (T260, Modes 1, 2, 3);
- High-order multilayer Gauss-Seidel multiple-scattering solver (T250/T270).

Usage:
    python experiments/scripts/run_t270_coupled_forward_model.py [--n-points N] [--ng1 NG1] [--nit NIT]
"""

from __future__ import annotations

import argparse
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import resource
import time
import numpy as np

from venus_rt.aerosol import (
    AerosolLookupTable,
    ModalSizeDistribution,
    SulfuricAcidRefractiveIndex,
    VenusAerosolModel,
    generate_aerosol_lookup_table,
)
from venus_rt.atmosphere import build_venus_atmosphere
from venus_rt.forward import (
    VenusNightsideForwardConfig,
    VenusNightsideForwardModel,
    VenusNightsideForwardResult,
)

REPO_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_RUNS_DIR = REPO_ROOT / "results" / "runs"


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Run coupled Venus nightside 1.18 µm forward model benchmark."
    )
    parser.add_argument(
        "--n-points",
        type=int,
        default=51,
        help="Number of spectral points across 8400-8600 cm^-1 window (default: 51).",
    )
    parser.add_argument(
        "--ng1",
        type=int,
        default=8,
        help="Double-Gauss quadrature nodes per hemisphere (default: 8 -> 16 streams).",
    )
    parser.add_argument(
        "--nit",
        type=int,
        default=10,
        help="Number of Gauss-Seidel sweeps (default: 10).",
    )
    parser.add_argument(
        "--dtau-max",
        type=float,
        default=0.02,
        help="Maximum element optical thickness (default: 0.02).",
    )
    parser.add_argument(
        "--output-dir",
        type=Path,
        default=None,
        help="Custom output run directory.",
    )
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    timestamp_str = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    run_dir = args.output_dir or (DEFAULT_RUNS_DIR / f"T270_coupled_forward_model_{timestamp_str}")
    run_dir.mkdir(parents=True, exist_ok=True)

    print("=" * 78)
    print("Venus-RT Coupled Nightside Emission Forward Model Benchmark (T270)")
    print(f"Timestamp:  {timestamp_str}")
    print(f"Run dir:    {run_dir}")
    print(f"Spectral:   8400 - 8600 cm^-1 ({args.n_points} points)")
    print(f"Solver:     ng1={args.ng1} (2*ng1={2*args.ng1} streams), nit={args.nit}, dtau_max={args.dtau_max}")
    print("=" * 78)

    t_start = time.perf_counter()

    # 1. Build Atmosphere Profile
    print("\n[1/5] Building VIRA-1985 nominal atmosphere profile (100 layers)...")
    atm = build_venus_atmosphere()
    print(f"  Surface Temperature: {atm.surface_temperature_k:.1f} K")
    print(f"  Surface Pressure:    {atm.surface_pressure_bar:.2f} bar")
    print(f"  Layers count:        {atm.layers.n_layers}")

    # 2. Setup Aerosol Lookup Table
    print("\n[2/5] Initializing Palmer & Williams (1975) multimodal aerosol lookup table...")
    t_aero_start = time.perf_counter()
    pw = SulfuricAcidRefractiveIndex.from_palmer_williams_1975()
    lut_path = run_dir / "aerosol_lut_1_18um.npz"

    # Wavenumber anchor grid for lookup table covering the window
    lut_grid = np.linspace(8350.0, 8650.0, 7)
    modes = [
        ModalSizeDistribution.mode_1(),
        ModalSizeDistribution.mode_2(),
        ModalSizeDistribution.mode_3(),
    ]
    table = generate_aerosol_lookup_table(
        wavenumbers_cm_inv=lut_grid,
        refractive_index=pw,
        modes=modes,
        output_path=lut_path,
        n_radii=50,
        n_moments=2 * args.ng1,
    )
    aerosol_model = VenusAerosolModel(lookup_table=table)
    t_aero_elapsed = time.perf_counter() - t_aero_start
    print(f"  Aerosol LUT generated in {t_aero_elapsed:.2f} s")

    # 3. Configure Forward Model
    print("\n[3/5] Configuring VenusNightsideForwardModel...")
    config = VenusNightsideForwardConfig(
        atmosphere=atm,
        aerosol_model=aerosol_model,
        surface_emissivity=1.0,
        surface_temperature_k=atm.surface_temperature_k,
        emission_angle_deg=0.0,  # nadir
        ng1=args.ng1,
        nit=args.nit,
        dtau_max=args.dtau_max,
    )
    forward_model = VenusNightsideForwardModel(config)

    # 4. Execute Forward Model Across Grid
    print(f"\n[4/5] Executing forward simulation across {args.n_points} spectral channels...")
    wavenumbers = np.linspace(8400.0, 8600.0, args.n_points)
    t_sim_start = time.perf_counter()
    result: VenusNightsideForwardResult = forward_model.compute_spectrum(wavenumbers)
    t_sim_elapsed = time.perf_counter() - t_sim_start
    print(f"  Forward simulation completed in {t_sim_elapsed:.2f} s ({t_sim_elapsed / args.n_points * 1000.0:.1f} ms/channel)")

    # 5. Extract Spectral Diagnostics
    print("\n[5/5] Extracting Spectral Diagnostics & Physical Bounds...")
    i_toa_nu = result.toa_radiance_w_m2_sr_cm
    i_toa_um = result.toa_radiance_w_m2_sr_um

    peak_idx = int(np.argmax(i_toa_nu))
    peak_wn = float(wavenumbers[peak_idx])
    peak_lam = float(result.wavelengths_um[peak_idx])
    peak_rad_nu = float(i_toa_nu[peak_idx])
    peak_rad_um = float(i_toa_um[peak_idx])

    integrated_radiance = float(np.trapezoid(i_toa_nu, wavenumbers))
    integrated_flux = float(np.pi * integrated_radiance)

    mean_col_tau = float(np.mean(result.total_column_optical_depth))
    mean_aer_tau = float(np.mean(result.total_aerosol_optical_depth))
    mean_gas_tau = float(np.mean(result.total_gas_optical_depth))

    # Literature range check: 1e-4 to 1e-3 W m^-2 sr^-1 (cm^-1)^-1
    lit_valid = 1.0e-4 <= peak_rad_nu <= 1.0e-3

    print(f"\n--- Benchmark Results ---")
    print(f"  Peak Wavenumber:         {peak_wn:.2f} cm^-1")
    print(f"  Peak Wavelength:         {peak_lam:.4f} µm")
    print(f"  Peak Radiance (nu):      {peak_rad_nu:.4e} W m^-2 sr^-1 (cm^-1)^-1")
    print(f"  Peak Radiance (lambda):  {peak_rad_um:.4e} W m^-2 sr^-1 µm^-1")
    print(f"  Literature Range Check:  {'PASS (within 1e-4 .. 1e-3)' if lit_valid else 'FAIL'}")
    print(f"  Integrated Window Radiance: {integrated_radiance:.4e} W m^-2 sr^-1")
    print(f"  Integrated Window Flux:     {integrated_flux:.4e} W m^-2")
    print(f"  Mean Column Optical Depth:  {mean_col_tau:.2f} (aerosol: {mean_aer_tau:.2f}, gas: {mean_gas_tau:.2f})")

    # Memory and execution stats
    t_total = time.perf_counter() - t_start
    peak_rss_mib = float(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024.0)
    print(f"\n--- Resource Profiling ---")
    print(f"  Total Execution Time:    {t_total:.2f} s")
    print(f"  Simulation Loop Time:    {t_sim_elapsed:.2f} s")
    print(f"  Peak RSS Memory:         {peak_rss_mib:.2f} MiB")

    # Save summary and arrays
    npz_out = run_dir / "t270_coupled_spectrum.npz"
    np.savez_compressed(
        npz_out,
        wavenumbers_cm_inv=wavenumbers,
        wavelengths_um=result.wavelengths_um,
        toa_radiance_w_m2_sr_cm=i_toa_nu,
        toa_radiance_w_m2_sr_um=i_toa_um,
        total_column_optical_depth=result.total_column_optical_depth,
        total_gas_optical_depth=result.total_gas_optical_depth,
        total_aerosol_optical_depth=result.total_aerosol_optical_depth,
    )

    summary = {
        "timestamp": timestamp_str,
        "n_points": args.n_points,
        "ng1": args.ng1,
        "nit": args.nit,
        "dtau_max": args.dtau_max,
        "peak_wavenumber_cm_inv": peak_wn,
        "peak_wavelength_um": peak_lam,
        "peak_radiance_w_m2_sr_cm": peak_rad_nu,
        "peak_radiance_w_m2_sr_um": peak_rad_um,
        "literature_range_valid": lit_valid,
        "integrated_radiance_w_m2_sr": integrated_radiance,
        "integrated_flux_w_m2": integrated_flux,
        "mean_column_optical_depth": mean_col_tau,
        "mean_aerosol_optical_depth": mean_aer_tau,
        "mean_gas_optical_depth": mean_gas_tau,
        "simulation_time_s": t_sim_elapsed,
        "total_time_s": t_total,
        "peak_rss_mib": peak_rss_mib,
    }
    with open(run_dir / "summary.json", "w") as f:
        json.dump(summary, f, indent=2)

    print(f"\nArtifacts saved to {run_dir}")
    print("=" * 78)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
