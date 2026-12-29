#!/usr/bin/env python3
"""Haus et al. (2014) Venus Nightside Radiance & Cloud-Mode Sensitivity Benchmark.

Evaluates the nominal VIRA-1985 atmosphere (z_s = 0 km, T_surf = 735.3 K,
surface emissivity epsilon = 0.80) using VenusNightsideForwardModel at
N = 16 double-Gauss streams (ng1 = 8) for emission angles e = 0 deg and 30 deg
across the five Venus nightside transparency windows:
    1.02, 1.10, 1.18, 1.74, and 2.30 um.

Computes:
  - Window peak radiances in W m^-2 sr^-1 um^-1 and W m^-2 sr^-1 (cm^-1)^-1
  - The 1.74 / 1.02 um radiance ratio
  - Limb-darkening ratio I(e = 30 deg) / I(e = 0 deg)
  - Independent +/-20% cloud-mode perturbation curves for Mode 2' and Mode 3
  - Convergence diagnostic comparing nit = 10 (forward_model default) vs
    converged nit (default 400) on 1.02 and 1.74 um at e = 0 deg
  - 2.30 um continuum sensitivity (extended k_cont vs cloud-only k_cont = 0)

Outputs:
  - results/runs/haus2014_benchmark_summary.json
  - results/runs/fig_haus2014_benchmark.png

Important modeling notes (kept explicit for scientific reproducibility):
  1. Mode 2' stratification: src/venus_rt/aerosol/stratification.py only maps
     keys 'mode_1', 'mode_2', and 'mode_3'. This script defines a local subclass
     Haus2014CloudStratification that assigns the middle- and lower-cloud 'mode_2'
     slots (80 and 40 cm^-3) to 'mode_2_prime' (r_g = 1.40 um, sigma_g = 1.23)
     while keeping upper-cloud 'mode_2' (150 cm^-3), 'mode_1', and 'mode_3' at
     the exact CloudDeckNominalDensities values.
  2. Cloud optical depth scaling: Unscaled CloudDeckNominalDensities produces
     tau_aer ~ 68-86, ~2x thicker than Venus's nominal cloud opacity (~30-35).
     Following the repository's own calibration in retrieval/forward_wrapper.py
     (default_aerosol_scale ~ 0.45-0.52), the default --cloud-scale is 0.50
     (tau_aer ~ 34-43).
  3. GSIT iteration count: With conservative scattering (omega0 > 0.999) across
     tau ~ 34-43, the default nit = 10 in VenusNightsideForwardConfig is severely
     unconverged (underestimating 1.74 um by >3000x). Default --nit 400 converges
     both 1.02 and 1.74 um to ~0.1%.
  4. 2.30 um gas continuum: Bezard2011ContinuumModel only defines 1.02, 1.10,
     1.18, and 1.74 um windows (strict masking returns 0 outside them). This
     script extends it for 2.30 um using k_cont = 1.36e-8 cm^-1 amagat^-2
     (literature VIRTIS/archNEMESIS mean estimate; Pollack 1993 / Kappel 2012
     range is higher) and also logs the k_cont = 0.0 cloud-only bound.
  5. Gaseous line wings: No HITEMP line-by-line caches are mounted in this cloud
     environment, so window radiances represent continuum + cloud-scattering
     baselines (expected to sit slightly above line-integrated VIRTIS-M peaks,
     particularly at 1.02 um).
"""

from __future__ import annotations

import argparse
from concurrent.futures import ProcessPoolExecutor
from dataclasses import dataclass, field
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import time
from typing import Dict, List, Sequence, Tuple

os.environ.setdefault("MPLCONFIGDIR", "/tmp/matplotlib_cache")

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np

from venus_rt.aerosol import (
    ModalSizeDistribution,
    SulfuricAcidRefractiveIndex,
    VenusAerosolModel,
    VenusCloudStratification,
    generate_aerosol_lookup_table,
)
from venus_rt.aerosol.stratification import KM_TO_CM
from venus_rt.atmosphere import build_venus_atmosphere
from venus_rt.atmosphere.data_models import AtmosphericLayers
from venus_rt.forward import VenusNightsideForwardConfig, VenusNightsideForwardModel
from venus_rt.retrieval.forward_wrapper import ScaledAerosolModel
from venus_rt.spectroscopy.continuum import (
    Bezard2011ContinuumModel,
    WindowContinuumSpec,
    WindowedEmpiricalContinuumModel,
    compute_continuum_optical_depth,
)

REPO_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_RUNS_DIR = REPO_ROOT / "results" / "runs"

# Five Venus nightside transparency windows (center wavelength -> continuum spec)
# 1.02, 1.10, 1.18, 1.74 um match Bezard2011ContinuumModel exactly.
# 2.30 um is an explicit extension (not in Bezard2011ContinuumModel).
EXTENDED_2_30_K_CONT = 1.36e-8  # cm^-1 amagat^-2 (flagged as literature extension)

WINDOWS: List[Dict[str, object]] = [
    {
        "name": "1.02um",
        "wavelength_um": 1.02,
        "wavenumber_cm_inv": 1.0e4 / 1.02,
        "continuum_source": "Bezard2011ContinuumModel (0.50e-9 cm^-1 amagat^-2)",
        "k_cont_cm_inv_amagat_sq": 0.50e-9,
        "is_extended_window": False,
    },
    {
        "name": "1.10um",
        "wavelength_um": 1.10,
        "wavenumber_cm_inv": 1.0e4 / 1.10,
        "continuum_source": "Bezard2011ContinuumModel (0.70e-9 cm^-1 amagat^-2)",
        "k_cont_cm_inv_amagat_sq": 0.70e-9,
        "is_extended_window": False,
    },
    {
        "name": "1.18um",
        "wavelength_um": 1.18,
        "wavenumber_cm_inv": 1.0e4 / 1.18,
        "continuum_source": "Bezard2011ContinuumModel (0.70e-9 cm^-1 amagat^-2)",
        "k_cont_cm_inv_amagat_sq": 0.70e-9,
        "is_extended_window": False,
    },
    {
        "name": "1.74um",
        "wavelength_um": 1.74,
        "wavenumber_cm_inv": 1.0e4 / 1.74,
        "continuum_source": "Bezard2011ContinuumModel (5.50e-9 cm^-1 amagat^-2)",
        "k_cont_cm_inv_amagat_sq": 5.50e-9,
        "is_extended_window": False,
    },
    {
        "name": "2.30um",
        "wavelength_um": 2.30,
        "wavenumber_cm_inv": 1.0e4 / 2.30,
        "continuum_source": (
            f"Extended literature estimate ({EXTENDED_2_30_K_CONT:.2e} cm^-1 amagat^-2; "
            "absent from Bezard2011ContinuumModel)"
        ),
        "k_cont_cm_inv_amagat_sq": EXTENDED_2_30_K_CONT,
        "is_extended_window": True,
    },
]

SCENARIOS: List[Dict[str, object]] = [
    {"id": "nominal", "label": "Nominal", "mode_2_prime_scale": 1.0, "mode_3_scale": 1.0},
    {
        "id": "mode2p_minus20",
        "label": "Mode 2' -20%",
        "mode_2_prime_scale": 0.8,
        "mode_3_scale": 1.0,
    },
    {
        "id": "mode2p_plus20",
        "label": "Mode 2' +20%",
        "mode_2_prime_scale": 1.2,
        "mode_3_scale": 1.0,
    },
    {
        "id": "mode3_minus20",
        "label": "Mode 3 -20%",
        "mode_2_prime_scale": 1.0,
        "mode_3_scale": 0.8,
    },
    {
        "id": "mode3_plus20",
        "label": "Mode 3 +20%",
        "mode_2_prime_scale": 1.0,
        "mode_3_scale": 1.2,
    },
]

# Reference typical order-of-magnitude VIRTIS-M nightside window peaks
# (W m^-2 sr^-1 um^-1) for qualitative visual context against Haus et al. (2014)
# and Venus Express VIRTIS-M nightside literature.
HAUS2014_TYPICAL_BANDS_UM: Dict[str, Tuple[float, float]] = {
    "1.02um": (0.01, 0.03),
    "1.10um": (0.02, 0.05),
    "1.18um": (0.04, 0.12),
    "1.74um": (0.20, 0.60),
    "2.30um": (1.00, 4.00),
}


@dataclass(frozen=True)
class Haus2014CloudStratification(VenusCloudStratification):
    """Stratification supporting explicit Mode 2' in middle and lower cloud decks."""

    mode_2_prime_scale: float = 1.0
    mode_3_scale: float = 1.0

    def number_densities_cm3(
        self, z_km: float | Sequence[float] | np.ndarray
    ) -> dict[str, float | np.ndarray]:
        is_scalar = np.isscalar(z_km)
        z = np.atleast_1d(np.asarray(z_km, dtype=np.float64))

        n1 = np.zeros_like(z)
        n2 = np.zeros_like(z)
        n2p = np.zeros_like(z)
        n3 = np.zeros_like(z)

        nom = self.nominal_densities

        # 1. Sub-cloud haze: 31.0 <= z < 47.5 km (Mode 1 tapering linearly)
        mask_sub = (z >= self.z_sub_cloud_bottom) & (z < self.z_lower_cloud_bottom)
        if np.any(mask_sub):
            taper = (z[mask_sub] - self.z_sub_cloud_bottom) / (
                self.z_lower_cloud_bottom - self.z_sub_cloud_bottom
            )
            n1[mask_sub] = nom.sub_cloud_n1_top * taper

        # 2. Lower cloud deck: 47.5 <= z < 50.5 km (Modes 1, 2', and 3)
        mask_lower = (z >= self.z_lower_cloud_bottom) & (z < self.z_middle_cloud_bottom)
        if np.any(mask_lower):
            n1[mask_lower] = nom.lower_cloud_n1
            n2p[mask_lower] = nom.lower_cloud_n2 * self.mode_2_prime_scale
            n3[mask_lower] = nom.lower_cloud_n3 * self.mode_3_scale

        # 3. Middle cloud deck: 50.5 <= z < 57.0 km (Modes 1, 2', and 3)
        mask_mid = (z >= self.z_middle_cloud_bottom) & (z < self.z_upper_cloud_bottom)
        if np.any(mask_mid):
            n1[mask_mid] = nom.middle_cloud_n1
            n2p[mask_mid] = nom.middle_cloud_n2 * self.mode_2_prime_scale
            n3[mask_mid] = nom.middle_cloud_n3 * self.mode_3_scale

        # 4. Upper cloud deck: 57.0 <= z <= 70.0 km (Modes 1 and 2)
        mask_upper = (z >= self.z_upper_cloud_bottom) & (z <= self.z_upper_cloud_top)
        if np.any(mask_upper):
            n1[mask_upper] = nom.upper_cloud_n1
            n2[mask_upper] = nom.upper_cloud_n2

        # 5. Upper haze: 70.0 < z <= 90.0 km (Mode 1 exponential decay)
        mask_haze = (z > self.z_upper_cloud_top) & (z <= self.z_upper_haze_top)
        if np.any(mask_haze):
            dz = z[mask_haze] - self.z_upper_cloud_top
            n1[mask_haze] = nom.upper_haze_n1_base * np.exp(
                -dz / nom.upper_haze_scale_height_km
            )

        if is_scalar:
            return {
                "mode_1": float(n1[0]),
                "mode_2": float(n2[0]),
                "mode_2_prime": float(n2p[0]),
                "mode_3": float(n3[0]),
            }
        return {
            "mode_1": n1,
            "mode_2": n2,
            "mode_2_prime": n2p,
            "mode_3": n3,
        }

    def layer_column_densities_cm2(
        self, layers: AtmosphericLayers
    ) -> dict[str, np.ndarray]:
        densities_mid = self.number_densities_cm3(layers.z_mid_km)
        dz_cm = layers.delta_z_km * KM_TO_CM
        return {
            mode: densities_mid[mode] * dz_cm
            for mode in ("mode_1", "mode_2", "mode_2_prime", "mode_3")
        }


def build_extended_continuum_model(
    include_2_30_continuum: bool = True,
) -> WindowedEmpiricalContinuumModel:
    """Return Bezard2011ContinuumModel optionally extended with 2.30 um CO2 continuum."""
    base = Bezard2011ContinuumModel()
    if not include_2_30_continuum:
        return base
    ext_spec = WindowContinuumSpec(
        name="2.30um_ext",
        wavenumber_min_cm_inv=4200.0,
        wavenumber_max_cm_inv=4500.0,
        k_cont_cm_inv_amagat_sq=EXTENDED_2_30_K_CONT,
    )
    return WindowedEmpiricalContinuumModel(
        windows=(*base.windows, ext_spec),
        default_k_cont=0.0,
    )


def _solve_single_case(task: Dict[str, object]) -> Dict[str, object]:
    """Worker function computing one (scenario, emission_angle, window) point."""
    t0 = time.perf_counter()

    wn = float(task["wavenumber_cm_inv"])
    emission_angle_deg = float(task["emission_angle_deg"])
    surface_emissivity = float(task["surface_emissivity"])
    surface_temp_k = float(task["surface_temperature_k"])
    ng1 = int(task["ng1"])
    nit = int(task["nit"])
    dtau_max = float(task["dtau_max"])
    cloud_scale = float(task["cloud_scale"])
    m2p_scale = float(task["mode_2_prime_scale"])
    m3_scale = float(task["mode_3_scale"])
    n_radii = int(task["n_radii"])
    include_2_30_cont = bool(task.get("include_2_30_continuum", True))

    atm = build_venus_atmosphere()
    pw = SulfuricAcidRefractiveIndex.from_palmer_williams_1975()
    modes = [
        ModalSizeDistribution.mode_1(),
        ModalSizeDistribution.mode_2(),
        ModalSizeDistribution.mode_2_prime(),
        ModalSizeDistribution.mode_3(),
    ]
    lut = generate_aerosol_lookup_table(
        wavenumbers_cm_inv=np.array([wn], dtype=np.float64),
        refractive_index=pw,
        modes=modes,
        n_radii=n_radii,
        n_moments=2 * ng1,
    )
    strat = Haus2014CloudStratification(
        mode_2_prime_scale=m2p_scale,
        mode_3_scale=m3_scale,
    )
    base_aerosol = VenusAerosolModel(lookup_table=lut, stratification=strat)
    aerosol_model = (
        base_aerosol
        if np.isclose(cloud_scale, 1.0)
        else ScaledAerosolModel(base_aerosol, cloud_scale)
    )

    cont_model = build_extended_continuum_model(include_2_30_continuum=include_2_30_cont)
    gas_tau = compute_continuum_optical_depth(
        atm.layers,
        np.array([wn], dtype=np.float64),
        model=cont_model,
    )

    cfg = VenusNightsideForwardConfig(
        atmosphere=atm,
        aerosol_model=aerosol_model,
        surface_emissivity=surface_emissivity,
        surface_temperature_k=surface_temp_k,
        emission_angle_deg=emission_angle_deg,
        ng1=ng1,
        nit=nit,
        dtau_max=dtau_max,
    )
    model = VenusNightsideForwardModel(cfg)
    res = model.compute_spectrum(np.array([wn], dtype=np.float64), gas_optical_depth=gas_tau)

    elapsed_s = time.perf_counter() - t0
    return {
        "key": task["key"],
        "scenario_id": task["scenario_id"],
        "emission_angle_deg": emission_angle_deg,
        "window_name": task["window_name"],
        "wavelength_um": float(res.wavelengths_um[0]),
        "wavenumber_cm_inv": float(res.wavenumbers_cm_inv[0]),
        "radiance_w_m2_sr_um": float(res.toa_radiance_w_m2_sr_um[0]),
        "radiance_w_m2_sr_cm": float(res.toa_radiance_w_m2_sr_cm[0]),
        "tau_total": float(res.total_column_optical_depth[0]),
        "tau_gas": float(res.total_gas_optical_depth[0]),
        "tau_aerosol": float(res.total_aerosol_optical_depth[0]),
        "nit": nit,
        "include_2_30_continuum": include_2_30_cont,
        "elapsed_s": elapsed_s,
    }


def make_comparison_plot(summary: Dict[str, object], output_path: Path) -> None:
    """Create a 3-panel 300 DPI Haus (2014) benchmark & sensitivity figure."""
    win_names = [w["name"] for w in WINDOWS]
    x = np.arange(len(win_names))
    x_labels = [
        f"{w['wavelength_um']:.2f} µm" + ("*" if w["is_extended_window"] else "")
        for w in WINDOWS
    ]

    results = summary["results"]
    fig, axes = plt.subplots(1, 3, figsize=(15.8, 5.2), dpi=300)
    fig.patch.set_facecolor("white")

    # Panel (a): Peak window radiances (log scale) with +/-20% Mode 2' & Mode 3 envelopes
    ax = axes[0]
    for w_idx, w_name in enumerate(win_names):
        lo, hi = HAUS2014_TYPICAL_BANDS_UM[w_name]
        ax.fill_between(
            [w_idx - 0.30, w_idx + 0.30],
            [lo, lo],
            [hi, hi],
            color="#d9e2ec",
            alpha=0.85,
            zorder=0,
            label="Typical VIRTIS-M range (lit.)" if w_idx == 0 else None,
        )

    for angle, color, marker, ls in [
        (0.0, "#1d4ed8", "o", "-"),
        (30.0, "#dc2626", "s", "--"),
    ]:
        akey = f"e_{int(angle)}deg"
        nom = np.array([results["nominal"][akey][w]["radiance_w_m2_sr_um"] for w in win_names])
        m2p_lo = np.array(
            [results["mode2p_plus20"][akey][w]["radiance_w_m2_sr_um"] for w in win_names]
        )
        m2p_hi = np.array(
            [results["mode2p_minus20"][akey][w]["radiance_w_m2_sr_um"] for w in win_names]
        )
        m3_lo = np.array(
            [results["mode3_plus20"][akey][w]["radiance_w_m2_sr_um"] for w in win_names]
        )
        m3_hi = np.array(
            [results["mode3_minus20"][akey][w]["radiance_w_m2_sr_um"] for w in win_names]
        )
        ax.plot(
            x,
            nom,
            color=color,
            marker=marker,
            linestyle=ls,
            linewidth=2.0,
            markersize=6.5,
            label=f"Nominal (e = {int(angle)}°)",
            zorder=4,
        )
        env_lo = np.minimum.reduce([m2p_lo, m2p_hi, m3_lo, m3_hi])
        env_hi = np.maximum.reduce([m2p_lo, m2p_hi, m3_lo, m3_hi])
        ax.fill_between(
            x,
            env_lo,
            env_hi,
            color=color,
            alpha=0.14,
            zorder=2,
            label=f"±20% M2'/M3 env. (e = {int(angle)}°)",
        )

    ax.set_yscale("log")
    ax.set_xticks(x)
    ax.set_xticklabels(x_labels, fontsize=9)
    ax.set_ylabel(r"TOA Radiance [$\mathrm{W\,m^{-2}\,sr^{-1}\,\mu m^{-1}}$]", fontsize=10)
    ax.set_title("(a) Window Peak Radiances vs. Lit. Range", fontsize=11, fontweight="bold")
    ax.grid(True, which="both", linestyle=":", linewidth=0.6, alpha=0.65)
    ax.legend(fontsize=7.5, loc="upper left", frameon=True, framealpha=0.9)

    # Panel (b): Independent +/-20% Mode 2' & Mode 3 relative radiance perturbations (e = 0 deg)
    ax = axes[1]
    width = 0.19
    sens = summary["sensitivities"]["e_0deg"]
    series = [
        ("mode2p_minus20", "Mode 2' −20%", "#2563eb"),
        ("mode2p_plus20", "Mode 2' +20%", "#93c5fd"),
        ("mode3_minus20", "Mode 3 −20%", "#b91c1c"),
        ("mode3_plus20", "Mode 3 +20%", "#fca5a5"),
    ]
    for s_idx, (sid, slabel, scolor) in enumerate(series):
        offset = (s_idx - 1.5) * width
        vals = [sens[sid][w]["delta_radiance_pct"] for w in win_names]
        ax.bar(x + offset, vals, width=width, color=scolor, edgecolor="#1f2937", linewidth=0.5, label=slabel)

    ax.axhline(0.0, color="#111827", linewidth=0.9)
    ax.set_xticks(x)
    ax.set_xticklabels(x_labels, fontsize=9)
    ax.set_ylabel(r"$\Delta I / I_{\mathrm{nom}}$ [%]  ($e = 0^\circ$)", fontsize=10)
    ax.set_title("(b) Cloud-Mode ±20% Sensitivity (Nadir)", fontsize=11, fontweight="bold")
    ax.grid(True, axis="y", linestyle=":", linewidth=0.6, alpha=0.65)
    ax.legend(fontsize=8, loc="best", frameon=True, framealpha=0.9)

    # Panel (c): Limb darkening I(30)/I(0) and 1.74/1.02 um ratio annotation
    ax = axes[2]
    limb = summary["limb_darkening_ratio_30_over_0"]
    for sid, slabel, color, marker, ls in [
        ("nominal", "Nominal", "#111827", "o", "-"),
        ("mode2p_minus20", "Mode 2' −20%", "#2563eb", "^", "--"),
        ("mode2p_plus20", "Mode 2' +20%", "#60a5fa", "v", ":"),
        ("mode3_minus20", "Mode 3 −20%", "#dc2626", "s", "--"),
        ("mode3_plus20", "Mode 3 +20%", "#f87171", "D", ":"),
    ]:
        vals = [limb[sid][w] for w in win_names]
        ax.plot(x, vals, color=color, marker=marker, linestyle=ls, linewidth=1.6, markersize=5.5, label=slabel)

    r0 = summary["ratios_1_74_over_1_02"]["nominal"]["e_0deg"]
    r30 = summary["ratios_1_74_over_1_02"]["nominal"]["e_30deg"]
    ax.text(
        0.04,
        0.06,
        f"Nominal 1.74 / 1.02 µm ratio:\n  e = 0°:  {r0:.2f}\n  e = 30°: {r30:.2f}",
        transform=ax.transAxes,
        fontsize=8.5,
        bbox=dict(boxstyle="round,pad=0.35", facecolor="#f8fafc", edgecolor="#cbd5e1"),
    )
    ax.set_xticks(x)
    ax.set_xticklabels(x_labels, fontsize=9)
    ax.set_ylabel(r"$I(e = 30^\circ)\,/\,I(e = 0^\circ)$", fontsize=10)
    ax.set_title("(c) Limb Darkening & Mode Contrast", fontsize=11, fontweight="bold")
    ax.grid(True, linestyle=":", linewidth=0.6, alpha=0.65)
    ax.legend(fontsize=7.8, loc="upper right", frameon=True, framealpha=0.9)

    cfg = summary["config"]
    fig.suptitle(
        "Haus et al. (2014) Benchmark — VenusNightsideForwardModel "
        f"(VIRA-1985, T_surf={cfg['surface_temperature_k']:.1f} K, ε={cfg['surface_emissivity']:.2f}, "
        f"N={2 * cfg['ng1']} streams, nit={cfg['nit']}, cloud_scale={cfg['cloud_scale']:.2f})",
        fontsize=11.5,
        fontweight="bold",
        y=0.99,
    )
    fig.text(
        0.5,
        0.008,
        "*2.30 µm uses extended k_cont = 1.36e-8 cm⁻¹ amagat⁻² (outside Bezard2011ContinuumModel). "
        "Continuum + Mie clouds only (no HITEMP line wings). "
        f"Convergence check (1.74 µm, e=0°): nit=10 → "
        f"{summary['convergence_diagnostic']['nit_10']['1.74um_w_m2_sr_um']:.2e} vs. "
        f"nit={cfg['nit']} → {summary['convergence_diagnostic']['nit_converged']['1.74um_w_m2_sr_um']:.3f} "
        "W m⁻² sr⁻¹ µm⁻¹.",
        ha="center",
        fontsize=7.5,
        color="#475569",
    )

    plt.tight_layout(rect=[0.0, 0.035, 1.0, 0.94])
    output_path.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(output_path, dpi=300)
    plt.close(fig)


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Run Haus et al. (2014) benchmark with VenusNightsideForwardModel."
    )
    parser.add_argument("--ng1", type=int, default=8, help="Quadrature streams per hemisphere (default: 8 -> N=16).")
    parser.add_argument("--nit", type=int, default=400, help="Gauss-Seidel sweeps (default: 400 for ~0.1% convergence).")
    parser.add_argument("--dtau-max", type=float, default=0.5, help="Max element optical depth (default: 0.5).")
    parser.add_argument(
        "--cloud-scale",
        type=float,
        default=0.5,
        help="Bulk cloud optical depth scaling factor (default: 0.5 -> tau_aer ~ 34-43).",
    )
    parser.add_argument("--surface-emissivity", type=float, default=0.80, help="Surface emissivity (default: 0.80).")
    parser.add_argument("--surface-temp-k", type=float, default=735.3, help="Surface temperature [K] (default: 735.3).")
    parser.add_argument("--n-radii", type=int, default=50, help="Mie quadrature radius nodes (default: 50).")
    parser.add_argument(
        "--workers",
        type=int,
        default=min(os.cpu_count() or 1, 4),
        help="Parallel worker processes (default: min(cpu_count, 4)).",
    )
    parser.add_argument(
        "--output-json",
        type=Path,
        default=DEFAULT_RUNS_DIR / "haus2014_benchmark_summary.json",
    )
    parser.add_argument(
        "--output-plot",
        type=Path,
        default=DEFAULT_RUNS_DIR / "fig_haus2014_benchmark.png",
    )
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    t_start = time.perf_counter()
    timestamp_str = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    emission_angles = [0.0, 30.0]

    print("=" * 80)
    print("Haus et al. (2014) Venus Nightside Radiance Benchmark")
    print(f"Timestamp:        {timestamp_str}")
    print(f"Atmosphere:       VIRA-1985 (z_s = 0 km, T_surf = {args.surface_temp_k:.1f} K)")
    print(f"Surface:          epsilon = {args.surface_emissivity:.2f}")
    print(f"Solver:           N = {2 * args.ng1} streams (ng1 = {args.ng1}), nit = {args.nit}, dtau_max = {args.dtau_max}")
    print(f"Cloud scaling:    {args.cloud_scale:.2f}x (with Mode 2' in middle/lower decks)")
    print(f"Emission angles:  {emission_angles}")
    print(f"Windows:          {[w['name'] for w in WINDOWS]}")
    print(f"Workers:          {args.workers}")
    print("=" * 80)

    # Build main benchmark tasks (5 scenarios x 2 angles x 5 windows = 50 solves)
    tasks: List[Dict[str, object]] = []
    for scen in SCENARIOS:
        for angle in emission_angles:
            for win in WINDOWS:
                tasks.append(
                    {
                        "key": ("main", scen["id"], angle, win["name"]),
                        "scenario_id": scen["id"],
                        "emission_angle_deg": angle,
                        "window_name": win["name"],
                        "wavenumber_cm_inv": win["wavenumber_cm_inv"],
                        "surface_emissivity": args.surface_emissivity,
                        "surface_temperature_k": args.surface_temp_k,
                        "ng1": args.ng1,
                        "nit": args.nit,
                        "dtau_max": args.dtau_max,
                        "cloud_scale": args.cloud_scale,
                        "mode_2_prime_scale": scen["mode_2_prime_scale"],
                        "mode_3_scale": scen["mode_3_scale"],
                        "n_radii": args.n_radii,
                        "include_2_30_continuum": True,
                    }
                )

    # Extra diagnostic tasks:
    # (a) nit = 10 check at 1.02 & 1.74 um (e = 0 deg, nominal)
    # (b) 2.30 um cloud-only bound (k_cont = 0.0, e = 0 deg, nominal)
    for win_name in ("1.02um", "1.74um"):
        win = next(w for w in WINDOWS if w["name"] == win_name)
        tasks.append(
            {
                "key": ("diag_nit10", "nominal", 0.0, win_name),
                "scenario_id": "nominal",
                "emission_angle_deg": 0.0,
                "window_name": win_name,
                "wavenumber_cm_inv": win["wavenumber_cm_inv"],
                "surface_emissivity": args.surface_emissivity,
                "surface_temperature_k": args.surface_temp_k,
                "ng1": args.ng1,
                "nit": 10,
                "dtau_max": args.dtau_max,
                "cloud_scale": args.cloud_scale,
                "mode_2_prime_scale": 1.0,
                "mode_3_scale": 1.0,
                "n_radii": args.n_radii,
                "include_2_30_continuum": True,
            }
        )

    win_230 = next(w for w in WINDOWS if w["name"] == "2.30um")
    tasks.append(
        {
            "key": ("diag_230_nocont", "nominal", 0.0, "2.30um"),
            "scenario_id": "nominal",
            "emission_angle_deg": 0.0,
            "window_name": "2.30um",
            "wavenumber_cm_inv": win_230["wavenumber_cm_inv"],
            "surface_emissivity": args.surface_emissivity,
            "surface_temperature_k": args.surface_temp_k,
            "ng1": args.ng1,
            "nit": args.nit,
            "dtau_max": args.dtau_max,
            "cloud_scale": args.cloud_scale,
            "mode_2_prime_scale": 1.0,
            "mode_3_scale": 1.0,
            "n_radii": args.n_radii,
            "include_2_30_continuum": False,
        }
    )

    print(f"\nDispatching {len(tasks)} radiative-transfer solves across {args.workers} workers...")
    completed: List[Dict[str, object]] = []
    if args.workers <= 1:
        for idx, t in enumerate(tasks, 1):
            r = _solve_single_case(t)
            completed.append(r)
            if idx % 10 == 0 or idx == len(tasks):
                print(f"  Progress: {idx}/{len(tasks)} solves done")
    else:
        with ProcessPoolExecutor(max_workers=args.workers) as pool:
            for idx, r in enumerate(pool.map(_solve_single_case, tasks), 1):
                completed.append(r)
                if idx % 10 == 0 or idx == len(tasks):
                    print(f"  Progress: {idx}/{len(tasks)} solves done")

    # Organize results
    results: Dict[str, Dict[str, Dict[str, Dict[str, float]]]] = {
        scen["id"]: {f"e_{int(a)}deg": {} for a in emission_angles} for scen in SCENARIOS
    }
    diag_nit10: Dict[str, Dict[str, float]] = {}
    diag_230_nocont: Dict[str, float] = {}

    for r in completed:
        tag, sid, angle, wname = r["key"]
        entry = {
            "wavelength_um": r["wavelength_um"],
            "wavenumber_cm_inv": r["wavenumber_cm_inv"],
            "radiance_w_m2_sr_um": r["radiance_w_m2_sr_um"],
            "radiance_w_m2_sr_cm": r["radiance_w_m2_sr_cm"],
            "tau_total": r["tau_total"],
            "tau_gas": r["tau_gas"],
            "tau_aerosol": r["tau_aerosol"],
        }
        if tag == "main":
            results[sid][f"e_{int(angle)}deg"][wname] = entry
        elif tag == "diag_nit10":
            diag_nit10[wname] = entry
        elif tag == "diag_230_nocont":
            diag_230_nocont = entry

    # Derived metrics: 1.74 / 1.02 ratio, limb darkening, +/-20% sensitivities
    ratios_174_102: Dict[str, Dict[str, float]] = {}
    for scen in SCENARIOS:
        sid = scen["id"]
        ratios_174_102[sid] = {}
        for angle in emission_angles:
            akey = f"e_{int(angle)}deg"
            i174 = results[sid][akey]["1.74um"]["radiance_w_m2_sr_um"]
            i102 = results[sid][akey]["1.02um"]["radiance_w_m2_sr_um"]
            ratios_174_102[sid][akey] = float(i174 / i102)

    limb_darkening: Dict[str, Dict[str, float]] = {}
    for scen in SCENARIOS:
        sid = scen["id"]
        limb_darkening[sid] = {}
        for win in WINDOWS:
            wn = win["name"]
            i0 = results[sid]["e_0deg"][wn]["radiance_w_m2_sr_um"]
            i30 = results[sid]["e_30deg"][wn]["radiance_w_m2_sr_um"]
            limb_darkening[sid][wn] = float(i30 / i0)

    sensitivities: Dict[str, Dict[str, Dict[str, Dict[str, float]]]] = {}
    for angle in emission_angles:
        akey = f"e_{int(angle)}deg"
        sensitivities[akey] = {}
        for scen in SCENARIOS:
            sid = scen["id"]
            if sid == "nominal":
                continue
            sensitivities[akey][sid] = {}
            for win in WINDOWS:
                wn = win["name"]
                i_nom = results["nominal"][akey][wn]["radiance_w_m2_sr_um"]
                i_pert = results[sid][akey][wn]["radiance_w_m2_sr_um"]
                sensitivities[akey][sid][wn] = {
                    "delta_radiance_w_m2_sr_um": float(i_pert - i_nom),
                    "delta_radiance_pct": float(100.0 * (i_pert - i_nom) / i_nom),
                }

    total_elapsed_s = time.perf_counter() - t_start

    summary = {
        "benchmark": "Haus et al. (2014) Venus nightside transparency windows & cloud sensitivity",
        "timestamp": timestamp_str,
        "config": {
            "atmosphere": "VIRA-1985 (z_s = 0.0 km, 100 layers)",
            "surface_temperature_k": args.surface_temp_k,
            "surface_emissivity": args.surface_emissivity,
            "ng1": args.ng1,
            "n_streams": 2 * args.ng1,
            "nit": args.nit,
            "dtau_max": args.dtau_max,
            "cloud_scale": args.cloud_scale,
            "n_radii": args.n_radii,
            "emission_angles_deg": emission_angles,
            "mode_2_prime_placement": (
                "Middle (50.5-57.0 km, n=80 cm^-3 * scale) and Lower (47.5-50.5 km, "
                "n=40 cm^-3 * scale) decks; Upper cloud (57-70 km) keeps mode_2 (n=150 cm^-3 * scale)."
            ),
        },
        "windows": WINDOWS,
        "scenarios": SCENARIOS,
        "results": results,
        "ratios_1_74_over_1_02": ratios_174_102,
        "limb_darkening_ratio_30_over_0": limb_darkening,
        "sensitivities": sensitivities,
        "literature_reference_bands_w_m2_sr_um": {
            k: {"min": v[0], "max": v[1]} for k, v in HAUS2014_TYPICAL_BANDS_UM.items()
        },
        "convergence_diagnostic": {
            "nit_10": {
                "1.02um_w_m2_sr_um": diag_nit10["1.02um"]["radiance_w_m2_sr_um"],
                "1.74um_w_m2_sr_um": diag_nit10["1.74um"]["radiance_w_m2_sr_um"],
                "ratio_1_74_over_1_02": float(
                    diag_nit10["1.74um"]["radiance_w_m2_sr_um"]
                    / diag_nit10["1.02um"]["radiance_w_m2_sr_um"]
                ),
            },
            "nit_converged": {
                "nit": args.nit,
                "1.02um_w_m2_sr_um": results["nominal"]["e_0deg"]["1.02um"]["radiance_w_m2_sr_um"],
                "1.74um_w_m2_sr_um": results["nominal"]["e_0deg"]["1.74um"]["radiance_w_m2_sr_um"],
                "ratio_1_74_over_1_02": ratios_174_102["nominal"]["e_0deg"],
            },
            "note": (
                "Default nit=10 in VenusNightsideForwardConfig severely underestimates deep "
                "cloud multiple scattering at 1.74 um; nit=400 converges to ~0.1% at cloud_scale=0.5."
            ),
        },
        "window_2_30um_continuum_sensitivity": {
            "extended_k_cont_cm_inv_amagat_sq": EXTENDED_2_30_K_CONT,
            "with_extended_continuum_e0": results["nominal"]["e_0deg"]["2.30um"],
            "cloud_only_zero_gas_continuum_e0": diag_230_nocont,
        },
        "runtime_seconds": total_elapsed_s,
    }

    args.output_json.parent.mkdir(parents=True, exist_ok=True)
    with open(args.output_json, "w") as f:
        json.dump(summary, f, indent=2)

    make_comparison_plot(summary, args.output_plot)

    # Console summary table
    print("\n--- Nominal Window Peak Radiances [W m^-2 sr^-1 um^-1] ---")
    print(f"{'Window':<8} | {'tau_aer':>7} | {'tau_gas':>7} | {'I(0°)':>11} | {'I(30°)':>11} | {'I30/I0':>6} | {'M2p ±20%':>17} | {'M3 ±20%':>17}")
    print("-" * 102)
    for win in WINDOWS:
        wn = win["name"]
        d0 = results["nominal"]["e_0deg"][wn]
        d30 = results["nominal"]["e_30deg"][wn]
        ld = limb_darkening["nominal"][wn]
        m2p_m = sensitivities["e_0deg"]["mode2p_minus20"][wn]["delta_radiance_pct"]
        m2p_p = sensitivities["e_0deg"]["mode2p_plus20"][wn]["delta_radiance_pct"]
        m3_m = sensitivities["e_0deg"]["mode3_minus20"][wn]["delta_radiance_pct"]
        m3_p = sensitivities["e_0deg"]["mode3_plus20"][wn]["delta_radiance_pct"]
        print(
            f"{wn:<8} | {d0['tau_aerosol']:7.2f} | {d0['tau_gas']:7.2f} | "
            f"{d0['radiance_w_m2_sr_um']:11.4e} | {d30['radiance_w_m2_sr_um']:11.4e} | "
            f"{ld:6.3f} | {m2p_m:+6.2f}% / {m2p_p:+6.2f}% | {m3_m:+6.2f}% / {m3_p:+6.2f}%"
        )

    print("\n--- 1.74 / 1.02 um Radiance Ratio (Nominal) ---")
    print(f"  e = 0° : {ratios_174_102['nominal']['e_0deg']:.3f}")
    print(f"  e = 30°: {ratios_174_102['nominal']['e_30deg']:.3f}")
    print(f"\n--- GSIT Convergence Diagnostic (Nominal, e = 0°) ---")
    print(
        f"  nit = 10  : 1.02 um = {diag_nit10['1.02um']['radiance_w_m2_sr_um']:.4e}, "
        f"1.74 um = {diag_nit10['1.74um']['radiance_w_m2_sr_um']:.4e}, "
        f"ratio = {summary['convergence_diagnostic']['nit_10']['ratio_1_74_over_1_02']:.4f}"
    )
    print(
        f"  nit = {args.nit:<4d}: 1.02 um = {results['nominal']['e_0deg']['1.02um']['radiance_w_m2_sr_um']:.4e}, "
        f"1.74 um = {results['nominal']['e_0deg']['1.74um']['radiance_w_m2_sr_um']:.4e}, "
        f"ratio = {ratios_174_102['nominal']['e_0deg']:.3f}"
    )
    print(f"\n--- 2.30 um Continuum Check (Nominal, e = 0°) ---")
    print(f"  Extended k_cont ({EXTENDED_2_30_K_CONT:.2e}): {results['nominal']['e_0deg']['2.30um']['radiance_w_m2_sr_um']:.4e} W m^-2 sr^-1 um^-1 (tau_gas={results['nominal']['e_0deg']['2.30um']['tau_gas']:.2f})")
    print(f"  Zero gas continuum (cloud only):   {diag_230_nocont['radiance_w_m2_sr_um']:.4e} W m^-2 sr^-1 um^-1 (tau_gas=0.00)")

    print(f"\nSaved JSON: {args.output_json}")
    print(f"Saved Plot: {args.output_plot}")
    print(f"Total runtime: {total_elapsed_s:.2f} s")
    print("=" * 80)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
