#!/usr/bin/env python3
"""Synthetic Injection-Recovery Validation for Optimal Estimation Engine (T410).

Quantifies the bias, precision, degeneracy, and failure rate of the Levenberg-Marquardt
optimal estimation inversion engine under realistic noise conditions (10% radiometric error floor)
and unmodeled forward-model systematic perturbations (+5% CO2 continuum opacity).

Produces:
- Validation Figure: results/runs/fig7_synthetic_recovery.png
- Numerical Dataset: results/runs/t410_synthetic_recovery_data.npz

Usage:
    python experiments/scripts/run_t410_synthetic_tests.py
"""

from __future__ import annotations

import argparse
from datetime import datetime, timezone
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
    VIRTISForwardModelWrapper,
    solve_optimal_estimation,
)
from venus_rt.retrieval.forward_wrapper import ScaledAerosolModel
from venus_rt.spectroscopy import (
    CalibratedWindowContinuumModel,
    compute_continuum_optical_depth,
)

REPO_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_RUNS_DIR = REPO_ROOT / "results" / "runs"
DEFAULT_CHANNELS = np.array([1.15925754, 1.16891879, 1.17858005, 1.1882413, 1.19790255, 1.20756381])

# Global state for worker processes
_WORKER_RETRIEVAL_WRAPPER: VIRTISForwardModelWrapper | None = None
_WORKER_RETRIEVAL_CONFIG: RetrievalConfig | None = None


def _init_worker(
    channel_wavelengths: np.ndarray,
    gas_tau_retrieval: np.ndarray,
    emission_angle_deg: float,
    nit: int,
    dtau_max: float,
) -> None:
    """Initialize worker process with reusable forward model and retrieval configuration."""
    global _WORKER_RETRIEVAL_WRAPPER, _WORKER_RETRIEVAL_CONFIG

    atmosphere = build_venus_atmosphere()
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
    aerosol_model = ScaledAerosolModel(raw_aerosol, scale_factor=0.52)

    geom = VIRTISPixelGeometry(
        latitude_deg=-70.0,
        longitude_deg=320.0,
        incidence_angle_deg=160.0,
        emission_angle_deg=emission_angle_deg,
        phase_angle_deg=145.0,
        surface_elevation_m=0.0,
    )

    forward_config = VenusNightsideForwardConfig(
        atmosphere=atmosphere,
        aerosol_model=aerosol_model,
        surface_emissivity=0.85,
        emission_angle_deg=emission_angle_deg,
        ng1=4,
        nit=nit,
        dtau_max=dtau_max,
    )
    base_model = VenusNightsideForwardModel(forward_config)
    _WORKER_RETRIEVAL_WRAPPER = VIRTISForwardModelWrapper(
        base_model,
        channel_wavelengths,
        geometry=geom,
        gas_optical_depth=gas_tau_retrieval,
    )

    prior_state = RetrievalState(emissivity=0.85, ln_cloud_scale=0.0)
    _WORKER_RETRIEVAL_CONFIG = RetrievalConfig(
        prior_state=prior_state,
        prior_emissivity_std=0.20,
        prior_ln_cloud_std=0.50,
        ner_floor=1.0e-3,
        relative_radiometric_err=0.10,
        max_iterations=8,
        initial_gamma=1.0,
        convergence_step_tol=0.02,
        convergence_cost_tol=0.02,
    )


def _process_synthetic_injection(task: Dict[str, Any]) -> Dict[str, Any]:
    """Execute optimal estimation inversion for a single noisy synthetic observation."""
    global _WORKER_RETRIEVAL_WRAPPER, _WORKER_RETRIEVAL_CONFIG
    assert _WORKER_RETRIEVAL_WRAPPER is not None
    assert _WORKER_RETRIEVAL_CONFIG is not None

    case_id = task["case_id"]
    eps_true = task["eps_true"]
    s_cloud_true = task["s_cloud_true"]
    y_noisy = np.array(task["y_noisy"], dtype=np.float64)

    try:
        res: RetrievalResult = solve_optimal_estimation(
            _WORKER_RETRIEVAL_WRAPPER, y_noisy, _WORKER_RETRIEVAL_CONFIG
        )
        eps_ret = float(res.retrieved_state.emissivity)
        s_ret = float(res.retrieved_state.cloud_scale)
        eps_err = float(res.emissivity_uncertainty)
        converged = bool(res.converged)

        # Boundary clipping check (physical guards in optimizer)
        hit_boundary = bool(eps_ret <= 0.051 or eps_ret >= 0.999 or abs(res.retrieved_state.ln_cloud_scale) >= 2.99)
        failed = bool((not converged) or hit_boundary)

        return {
            "case_id": case_id,
            "eps_true": eps_true,
            "s_cloud_true": s_cloud_true,
            "eps_retrieved": eps_ret,
            "s_cloud_retrieved": s_ret,
            "eps_err": eps_err,
            "converged": converged,
            "hit_boundary": hit_boundary,
            "failed": failed,
            "iterations": res.iterations_run,
            "initial_cost": float(res.initial_cost),
            "final_cost": float(res.final_cost),
            "dofs": float(res.dofs),
            "status": "OK",
        }
    except Exception as exc:
        return {
            "case_id": case_id,
            "eps_true": eps_true,
            "s_cloud_true": s_cloud_true,
            "eps_retrieved": float("nan"),
            "s_cloud_retrieved": float("nan"),
            "eps_err": float("nan"),
            "converged": False,
            "hit_boundary": False,
            "failed": True,
            "iterations": 0,
            "initial_cost": float("nan"),
            "final_cost": float("nan"),
            "dofs": float("nan"),
            "status": f"ERROR: {exc}",
        }


def generate_synthetic_truth_spectra(
    eps_values: np.ndarray,
    s_cloud_values: np.ndarray,
    channel_wavelengths: np.ndarray,
    emission_angle_deg: float = 15.0,
    continuum_perturbation_factor: float = 1.05,
    relative_noise_floor: float = 0.10,
    ner_floor: float = 1.0e-3,
    random_seed: int = 42,
) -> Tuple[List[Dict[str, Any]], np.ndarray]:
    """Generate synthetic true spectra with systematic forward-model perturbation and 10% radiometric noise.

    Parameters
    ----------
    eps_values : np.ndarray
        Array of true surface emissivity values.
    s_cloud_values : np.ndarray
        Array of true cloud scaling factors.
    channel_wavelengths : np.ndarray
        Spectral channel wavelengths in µm.
    emission_angle_deg : float
        Emission angle in degrees (default: 15.0°).
    continuum_perturbation_factor : float
        Systematic scaling factor for Nature's gaseous continuum optical depth (default: 1.05, +5% opacity).
    relative_noise_floor : float
        VIRTIS-M relative radiometric error floor (default: 0.10, 10%).
    ner_floor : float
        Absolute noise equivalent radiance floor (default: 1.0e-3 W m^-2 sr^-1 µm^-1).
    random_seed : int
        Seed for reproducible Gaussian noise generation.

    Returns
    -------
    tasks : List[Dict[str, Any]]
        List of injection tasks containing true states and noisy synthetic observations.
    gas_tau_retrieval : np.ndarray
        Nominal unperturbed gas continuum optical depth used by retrieval engine.
    """
    atmosphere = build_venus_atmosphere()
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
    aerosol_model = ScaledAerosolModel(raw_aerosol, scale_factor=0.52)

    geom = VIRTISPixelGeometry(
        latitude_deg=-70.0,
        longitude_deg=320.0,
        incidence_angle_deg=160.0,
        emission_angle_deg=emission_angle_deg,
        phase_angle_deg=145.0,
        surface_elevation_m=0.0,
    )

    wavenumbers_window = 10000.0 / channel_wavelengths
    calibrated_continuum = CalibratedWindowContinuumModel()
    gas_tau_nominal = compute_continuum_optical_depth(
        atmosphere.layers, wavenumbers_window, model=calibrated_continuum
    )

    # Nature's truth includes systematic perturbation (+5% unmodeled continuum opacity)
    gas_tau_nature = gas_tau_nominal * continuum_perturbation_factor

    forward_config = VenusNightsideForwardConfig(
        atmosphere=atmosphere,
        aerosol_model=aerosol_model,
        surface_emissivity=0.85,
        emission_angle_deg=emission_angle_deg,
        ng1=4,
        nit=4,
        dtau_max=0.10,
    )
    base_model = VenusNightsideForwardModel(forward_config)
    nature_wrapper = VIRTISForwardModelWrapper(
        base_model,
        channel_wavelengths,
        geometry=geom,
        gas_optical_depth=gas_tau_nature,
    )

    rng = np.random.default_rng(random_seed)
    tasks: List[Dict[str, Any]] = []
    case_idx = 0

    print(f"Generating synthetic nature spectra for {len(eps_values) * len(s_cloud_values)} state vectors...")
    for eps_true in eps_values:
        for s_true in s_cloud_values:
            true_state = RetrievalState(emissivity=float(eps_true), ln_cloud_scale=float(np.log(s_true)))
            y_clean = nature_wrapper.evaluate(true_state)

            # Realistic VIRTIS-M noise model: sigma = ner_floor + 10% * y_clean
            sigma_noise = ner_floor + relative_noise_floor * y_clean
            noise = rng.normal(0.0, sigma_noise)
            y_noisy = np.maximum(y_clean + noise, 1.0e-5)

            tasks.append({
                "case_id": case_idx,
                "eps_true": float(eps_true),
                "s_cloud_true": float(s_true),
                "y_clean": y_clean.tolist(),
                "y_noisy": y_noisy.tolist(),
                "sigma_noise": sigma_noise.tolist(),
            })
            case_idx += 1

    return tasks, gas_tau_nominal


def plot_figure_7_synthetic_recovery(
    results: List[Dict[str, Any]],
    output_path: Path,
    systematic_note: str = "+5% Unmodeled CO2 Continuum",
) -> Tuple[float, float, float]:
    """Figure 7: 1D Synthetic Injection-Recovery Scatter Plot with Error Bars.

    Returns
    -------
    bias : float
        Mean emissivity offset (Retrieved - True).
    precision : float
        Standard deviation of emissivity offset.
    failure_rate : float
        Percentage of failed / boundary-clipped inversions.
    """
    valid_results = [r for r in results if r["status"] == "OK" and np.isfinite(r["eps_retrieved"])]
    n_total = len(results)
    n_valid = len(valid_results)
    n_failed = sum(1 for r in results if r["failed"])
    failure_rate = (n_failed / max(n_total, 1)) * 100.0

    eps_true = np.array([r["eps_true"] for r in valid_results])
    eps_ret = np.array([r["eps_retrieved"] for r in valid_results])
    eps_err = np.array([r["eps_err"] for r in valid_results])
    s_cloud = np.array([r["s_cloud_true"] for r in valid_results])

    offsets = eps_ret - eps_true
    bias = float(np.mean(offsets))
    precision = float(np.std(offsets, ddof=1))
    mean_sigma = float(np.mean(eps_err))

    # Linear regression
    slope, intercept, r_value, p_value, std_err = stats.linregress(eps_true, eps_ret)
    r_squared = r_value ** 2

    fig, ax = plt.subplots(figsize=(9.2, 7.8))

    # 1:1 Identity reference line
    x_ideal = np.linspace(0.55, 0.95, 100)
    ax.plot(
        x_ideal,
        x_ideal,
        color="#333333",
        linestyle="--",
        linewidth=2.0,
        label="1:1 Ideal Recovery ($y = x$)",
        zorder=2,
    )

    # Linear trendline
    y_fit = slope * x_ideal + intercept
    ax.plot(
        x_ideal,
        y_fit,
        color="#d95f02",
        linestyle="-",
        linewidth=2.2,
        label=f"Linear Fit: $y = {slope:.3f}x + {intercept:+.3f}$ ($R^2 = {r_squared:.3f}$)",
        zorder=3,
    )

    # 1-sigma empirical scatter envelope around trendline
    ax.fill_between(
        x_ideal,
        x_ideal - precision,
        x_ideal + precision,
        color="#d95f02",
        alpha=0.10,
        label=f"Empirical 1$\\sigma$ Precision Envelope ($\\pm {precision:.3f}$)",
        zorder=1,
    )

    # Colorbar mapping for Cloud Scaling Factor (s_cloud)
    cmap = plt.cm.viridis
    norm = matplotlib.colors.Normalize(vmin=0.5, vmax=1.5)

    # Plot error bars
    for x_t, y_r, y_e, s_c in zip(eps_true, eps_ret, eps_err, s_cloud):
        color = cmap(norm(s_c))
        ax.errorbar(
            x_t,
            y_r,
            yerr=y_e,
            fmt="none",
            ecolor=color,
            elinewidth=1.6,
            capsize=3.5,
            capthick=1.4,
            alpha=0.85,
            zorder=4,
        )

    # Plot scatter points
    scatter = ax.scatter(
        eps_true,
        eps_ret,
        c=s_cloud,
        cmap=cmap,
        norm=norm,
        s=65,
        edgecolors="black",
        linewidths=1.0,
        zorder=5,
    )

    cbar = plt.colorbar(scatter, ax=ax, orientation="vertical", pad=0.03, shrink=0.88)
    cbar.set_label("True Cloud Optical Depth Scaling ($s_{\\mathrm{cloud}}$)", fontsize=11, fontweight="bold")
    cbar.ax.tick_params(labelsize=10)

    # Physical upper boundary
    ax.axhline(1.0, color="#aa0000", linestyle=":", linewidth=1.5, zorder=2, label="Physical Bound ($\\epsilon = 1.00$)")

    # Inset Statistical Metrics Box (positioned in the lower-right quadrant)
    stats_text = (
        f"Inversion Validation (N={n_total}):\n"
        f"  Convergence Rate: {100.0 - failure_rate:.1f}%\n"
        f"  Failure Rate:     {failure_rate:.1f}%\n"
        f"  ──────────────────────────\n"
        f"  Systematic Bias:  {bias:+.4f}\n"
        f"  Precision (1σ):   {precision:.4f}\n"
        f"  Mean Post. Error: ±{mean_sigma:.4f}\n"
        f"  Pearson r:        {r_value:.3f} (p={p_value:.2f})\n"
        f"  Linear Slope:     {slope:.3f}\n"
        f"  ──────────────────────────\n"
        f"  Noise: 10% Radiometric (1σ)\n"
        f"  Model Error: {systematic_note}"
    )
    ax.text(
        0.49,
        0.035,
        stats_text,
        transform=ax.transAxes,
        fontsize=8.0,
        family="monospace",
        verticalalignment="bottom",
        bbox=dict(boxstyle="round,pad=0.45", fc="white", ec="#555555", alpha=0.95),
        zorder=6,
    )

    ax.set_xlim(0.55, 0.95)
    ax.set_ylim(0.52, 1.05)
    ax.set_xlabel("True Surface Emissivity ($\\epsilon_{\\mathrm{true}}$)", fontsize=12, fontweight="bold")
    ax.set_ylabel("Retrieved Surface Emissivity ($\\hat{\\epsilon}$)", fontsize=12, fontweight="bold")
    ax.xaxis.set_major_locator(ticker.MultipleLocator(0.05))
    ax.yaxis.set_major_locator(ticker.MultipleLocator(0.05))
    ax.xaxis.set_minor_locator(ticker.MultipleLocator(0.01))
    ax.yaxis.set_minor_locator(ticker.MultipleLocator(0.01))
    ax.grid(True, linestyle=":", alpha=0.6)

    ax.set_title(
        "Optimal Estimation Synthetic Injection-Recovery Validation (1.18 µm)\n"
        "Assessment of Bias, Precision, and Decoupling Under 10% Noise & Unmodeled Opacity",
        fontsize=12,
        fontweight="bold",
        pad=12,
    )
    ax.legend(loc="upper left", framealpha=0.92, fontsize=9.2)

    output_path.parent.mkdir(parents=True, exist_ok=True)
    plt.savefig(output_path, dpi=300, bbox_inches="tight")
    plt.close()

    return bias, precision, failure_rate


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Run synthetic injection-recovery tests for Venus-RT retrieval engine (T410)."
    )
    parser.add_argument(
        "--output-dir",
        type=Path,
        default=DEFAULT_RUNS_DIR,
        help="Directory to save generated figures and datasets.",
    )
    parser.add_argument(
        "--workers",
        type=int,
        default=min(os.cpu_count() or 4, 8),
        help="Number of parallel worker processes (default: up to 8).",
    )
    parser.add_argument(
        "--n-eps",
        type=int,
        default=7,
        help="Number of emissivity grid points between 0.60 and 0.90 (default: 7).",
    )
    parser.add_argument(
        "--n-cloud",
        type=int,
        default=4,
        help="Number of cloud scaling grid points between 0.60 and 1.40 (default: 4).",
    )
    parser.add_argument(
        "--seed",
        type=int,
        default=42,
        help="Random seed for Gaussian noise injection (default: 42).",
    )
    parser.add_argument(
        "--from-cache",
        action="store_true",
        help="Load previously saved .npz dataset and regenerate Figure 7 immediately.",
    )
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    timestamp_str = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    run_dir = args.output_dir
    run_dir.mkdir(parents=True, exist_ok=True)
    dataset_path = run_dir / "t410_synthetic_recovery_data.npz"

    print("=" * 78)
    print("Venus-RT Synthetic Injection-Recovery Validation Suite (T410)")
    print(f"Timestamp:         {timestamp_str}")
    print(f"Output Directory:  {run_dir}")
    print("=" * 78)

    t0 = time.perf_counter()

    if args.from_cache and dataset_path.exists():
        print(f"\n[1/2] Loading cached synthetic recovery dataset from: {dataset_path}")
        data = np.load(dataset_path)
        results = [
            {
                "case_id": int(data["case_id"][i]),
                "eps_true": float(data["eps_true"][i]),
                "s_cloud_true": float(data["s_cloud_true"][i]),
                "eps_retrieved": float(data["eps_retrieved"][i]),
                "s_cloud_retrieved": float(data["s_cloud_retrieved"][i]),
                "eps_err": float(data["eps_err"][i]),
                "converged": bool(data["converged"][i]),
                "failed": bool(data["failed"][i]),
                "initial_cost": float(data["initial_cost"][i]),
                "final_cost": float(data["final_cost"][i]),
                "dofs": float(data["dofs"][i]),
                "status": "OK",
            }
            for i in range(len(data["case_id"]))
        ]
    else:
        # 1. Build Truth Grid
        eps_grid = np.linspace(0.60, 0.90, args.n_eps)
        s_cloud_grid = np.linspace(0.60, 1.40, args.n_cloud)

        tasks, gas_tau_retrieval = generate_synthetic_truth_spectra(
            eps_values=eps_grid,
            s_cloud_values=s_cloud_grid,
            channel_wavelengths=DEFAULT_CHANNELS,
            emission_angle_deg=15.0,
            continuum_perturbation_factor=1.05,  # 5% unmodeled continuum mismatch
            relative_noise_floor=0.10,          # 10% radiometric error floor
            ner_floor=1.0e-3,
            random_seed=args.seed,
        )

        # 2. Parallel Optimal Estimation Inversion
        print(f"\n[2/4] Executing Optimal Estimation Retrievals Across {args.workers} Workers...")
        t_ret_start = time.perf_counter()

        worker_init_args = (
            DEFAULT_CHANNELS,
            gas_tau_retrieval,
            15.0,   # emission angle deg
            3,      # nit for solver
            0.20,   # dtau_max
        )

        with mp.Pool(
            processes=args.workers,
            initializer=_init_worker,
            initargs=worker_init_args,
        ) as pool:
            results = pool.map(_process_synthetic_injection, tasks)

        t_ret_elapsed = time.perf_counter() - t_ret_start
        print(f"  All {len(results)} retrievals completed in {t_ret_elapsed:.2f}s "
              f"({t_ret_elapsed / len(results):.2f}s per case).")

        # 3. Save Tabular Dataset
        np.savez_compressed(
            dataset_path,
            case_id=np.array([r["case_id"] for r in results]),
            eps_true=np.array([r["eps_true"] for r in results]),
            s_cloud_true=np.array([r["s_cloud_true"] for r in results]),
            eps_retrieved=np.array([r["eps_retrieved"] for r in results]),
            s_cloud_retrieved=np.array([r["s_cloud_retrieved"] for r in results]),
            eps_err=np.array([r["eps_err"] for r in results]),
            converged=np.array([r["converged"] for r in results]),
            failed=np.array([r["failed"] for r in results]),
            initial_cost=np.array([r["initial_cost"] for r in results]),
            final_cost=np.array([r["final_cost"] for r in results]),
            dofs=np.array([r["dofs"] for r in results]),
        )
        print(f"\n[3/4] Saved Synthetic Recovery Dataset to: {dataset_path}")


    # 4. Generate Figure 7
    print("\n[4/4] Generating Figure 7: Synthetic Recovery Scatter Plot...")
    fig7_path = run_dir / "fig7_synthetic_recovery.png"
    bias, precision, failure_rate = plot_figure_7_synthetic_recovery(
        results, fig7_path, systematic_note="+5% Unmodeled CO2 Continuum"
    )
    print(f"  Saved Figure 7 to: {fig7_path}")

    total_elapsed = time.perf_counter() - t0
    print("\n" + "=" * 78)
    print("T410 Synthetic Injection-Recovery Pipeline Summary:")
    print(f"  Total Inverted Cases:     {len(results)}")
    print(f"  Retrieval Failure Rate:   {failure_rate:.1f}%")
    print(f"  Surface Emissivity Bias:  {bias:+.4f}")
    print(f"  Retrieval Precision (1σ): {precision:.4f}")
    print(f"  Wallclock Execution Time: {total_elapsed:.2f}s")
    print("=" * 78)

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
