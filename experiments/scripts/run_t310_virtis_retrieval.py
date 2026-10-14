#!/usr/bin/env python3
"""Optimal Estimation Retrieval against Venus Express VIRTIS-M Orbit 112 (T310).

Retrieves surface emissivity and cloud optical depth scaling factor from real
VIRTIS-M-IR nightside spectral radiance data over Themis Regio.

Usage:
    python experiments/scripts/run_t310_virtis_retrieval.py
"""

from __future__ import annotations

import argparse
from datetime import datetime, timezone
import json
from pathlib import Path
import time
import numpy as np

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
from venus_rt.pds.virtis_cube import load_virtis_m_cube
from venus_rt.retrieval import (
    RetrievalConfig,
    RetrievalResult,
    RetrievalState,
    VIRTISForwardModelWrapper,
    solve_optimal_estimation,
)

REPO_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_RUNS_DIR = REPO_ROOT / "results" / "runs"


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Run optimal estimation retrieval on VIRTIS Orbit 112 data."
    )
    parser.add_argument(
        "--cal-file",
        type=Path,
        default=REPO_ROOT / "data" / "virtis" / "VI0112_01.CAL",
        help="Path to VIRTIS .CAL data file.",
    )
    parser.add_argument(
        "--geo-file",
        type=Path,
        default=REPO_ROOT / "data" / "virtis" / "VI0112_01.GEO",
        help="Path to VIRTIS .GEO geometry file.",
    )
    parser.add_argument(
        "--line",
        type=int,
        default=0,
        help="Pixel line index (default: 0).",
    )
    parser.add_argument(
        "--sample",
        type=int,
        default=195,
        help="Pixel sample index (default: 195).",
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
    run_dir = args.output_dir or (DEFAULT_RUNS_DIR / f"T310_virtis_retrieval_{timestamp_str}")
    run_dir.mkdir(parents=True, exist_ok=True)

    print("=" * 78)
    print("Venus-RT Optimal Estimation Retrieval Benchmark (T310)")
    print(f"Timestamp:    {timestamp_str}")
    print(f"Target Data:  {args.cal_file.name}")
    print(f"Target Pixel: Line {args.line}, Sample {args.sample}")
    print("=" * 78)

    t_start = time.perf_counter()

    # 1. Ingest VIRTIS Observation Cube
    print("\n[1/5] Ingesting VIRTIS Orbit 112 Observation Cube...")
    cube = load_virtis_m_cube(args.cal_file, args.geo_file, use_memmap=True)
    spectrum, geom = cube.get_pixel_spectrum(args.line, args.sample)

    print(f"  Coordinates:       Lat {geom.latitude_deg:.2f}°, Lon {geom.longitude_deg:.2f}°")
    print(f"  Viewing Geometry:  Emission {geom.emission_angle_deg:.2f}°, Incidence {geom.incidence_angle_deg:.2f}°")
    print(f"  Surface Elevation: {geom.surface_elevation_m:.0f} m")

    # 2. Filter Spectral Channels (1.15 to 1.21 µm)
    print("\n[2/5] Filtering Spectral Channels to 1.15 - 1.21 µm Window...")
    all_wavelengths = cube.spectral_calibration.wavelengths_um
    window_mask = (all_wavelengths >= 1.15) & (all_wavelengths <= 1.21)
    channel_wavelengths = all_wavelengths[window_mask]
    y_obs = spectrum[window_mask]

    print(f"  Channels extracted: {len(channel_wavelengths)}")
    print(f"  Wavelengths (µm):   {np.round(channel_wavelengths, 4)}")
    print(f"  Observed Radiance:  {np.round(y_obs, 5)} W m^-2 sr^-1 µm^-1")

    # 3. Setup Aerosol Model and Coupled Forward Model
    print("\n[3/5] Setting up Multimodal Aerosol Model & Forward Model...")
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
    aerosol_model = VenusAerosolModel(lookup_table=table)
    atmosphere = build_venus_atmosphere()

    # Base configuration: 8 streams (ng1=4), 5 iterations for fast forward model evaluations
    forward_config = VenusNightsideForwardConfig(
        atmosphere=atmosphere,
        aerosol_model=aerosol_model,
        surface_emissivity=0.85,
        emission_angle_deg=geom.emission_angle_deg,
        ng1=4,
        nit=5,
        dtau_max=0.05,
    )
    base_model = VenusNightsideForwardModel(forward_config)
    wrapper = VIRTISForwardModelWrapper(base_model, channel_wavelengths, geometry=geom)

    # 4. Configure Optimal Estimation Inversion
    print("\n[4/5] Executing Levenberg-Marquardt Optimal Estimation Retrieval...")
    prior_state = RetrievalState(emissivity=0.85, ln_cloud_scale=0.0)
    retrieval_config = RetrievalConfig(
        prior_state=prior_state,
        prior_emissivity_std=0.20,
        prior_ln_cloud_std=0.50,
        ner_floor=1.0e-3,
        relative_radiometric_err=0.03,
        max_iterations=10,
        initial_gamma=1.0,
        convergence_step_tol=0.01,
        convergence_cost_tol=0.01,
    )

    t_ret_start = time.perf_counter()
    result: RetrievalResult = solve_optimal_estimation(wrapper, y_obs, retrieval_config)
    t_ret_elapsed = time.perf_counter() - t_ret_start

    # 5. Extract and Report Results
    ret_eps = result.retrieved_state.emissivity
    ret_ln_cloud = result.retrieved_state.ln_cloud_scale
    ret_cloud_scale = result.retrieved_state.cloud_scale
    eps_err = result.emissivity_uncertainty
    cloud_err = result.ln_cloud_uncertainty

    print("\n[5/5] Inversion Diagnostics & Posterior Results:")
    print("-" * 55)
    print(f"  Convergence Status:         {'CONVERGED' if result.converged else 'FAILED'}")
    print(f"  Iterations Run:             {result.iterations_run}")
    print(f"  Initial Cost (chi^2):       {result.initial_cost:.4f}")
    print(f"  Final Cost (chi^2):         {result.final_cost:.4f}")
    print(f"  Degrees of Freedom (DOFS):  {result.dofs:.4f}")
    print(f"  Retrieved Emissivity:       {ret_eps:.4f} ± {eps_err:.4f}")
    print(f"  Retrieved ln(s_cloud):      {ret_ln_cloud:.4f} ± {cloud_err:.4f}")
    print(f"  Retrieved Cloud Scale:      {ret_cloud_scale:.4f}")
    print("-" * 55)
    print(f"  Channel Wavelengths (µm):   {np.round(channel_wavelengths, 4)}")
    print(f"  Observed Radiance:          {np.round(y_obs, 5)}")
    print(f"  Modeled Radiance:           {np.round(result.modeled_radiance, 5)}")
    print(f"  Residuals:                  {np.round(result.residuals, 5)}")
    print("-" * 55)

    # Save summary and artifacts
    summary = {
        "timestamp": timestamp_str,
        "pixel": {"line": args.line, "sample": args.sample},
        "geometry": {
            "latitude_deg": geom.latitude_deg,
            "longitude_deg": geom.longitude_deg,
            "emission_angle_deg": geom.emission_angle_deg,
            "incidence_angle_deg": geom.incidence_angle_deg,
            "surface_elevation_m": geom.surface_elevation_m,
        },
        "wavelengths_um": channel_wavelengths.tolist(),
        "observed_radiance": y_obs.tolist(),
        "modeled_radiance": result.modeled_radiance.tolist(),
        "residuals": result.residuals.tolist(),
        "initial_cost": result.initial_cost,
        "final_cost": result.final_cost,
        "iterations_run": result.iterations_run,
        "converged": result.converged,
        "dofs": result.dofs,
        "retrieved_state": {
            "emissivity": ret_eps,
            "emissivity_std": eps_err,
            "ln_cloud_scale": ret_ln_cloud,
            "ln_cloud_scale_std": cloud_err,
            "cloud_scale": ret_cloud_scale,
        },
        "chi2_history": result.chi2_history,
        "posterior_covariance": result.posterior_covariance.tolist(),
        "averaging_kernel": result.averaging_kernel.tolist(),
        "retrieval_time_s": t_ret_elapsed,
        "total_time_s": time.perf_counter() - t_start,
    }

    with open(run_dir / "summary.json", "w") as f:
        json.dump(summary, f, indent=2)

    print(f"\nArtifacts saved to {run_dir}")
    print("=" * 78)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
