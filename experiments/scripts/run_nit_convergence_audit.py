#!/usr/bin/env python3
"""Formal Gauss-Seidel Iteration (nit) & Quadrature Stream (ng1) Convergence Audit.

Supports Section 3.1 of the manuscript by quantifying solver convergence across
nit = [2, 5, 10, 25, 50, 100, 200, 400, 800] for both ng1 = 4 (8 streams) and
ng1 = 8 (16 streams) at 1.02 um and 1.74 um on the nominal VIRA-1985 atmosphere
(z_s = 0 km, T_surf = 735.3 K, epsilon = 0.80, emission angle e = 28 deg).

Audits TWO regimes:
  1. Nominal Venus cloud opacity (cloud_scale = 0.50, tau_aer ~ 37-40, dtau_max = 0.30,
     Bezard2011ContinuumModel) at 1.02 um and 1.74 um:
       - Absolute TOA radiances I(1.02), I(1.74), and the 1.74 / 1.02 ratio
       - Fractional error relative to (nit = 800, ng1 = 8)
       - Central finite-difference Jacobians at nit = 2, 10, 400:
           d ln I / d eps           (Delta eps = +/-0.05)
           d ln I / d ln s_cloud    (+/-5% cloud scaling)
         plus 2-window Jacobian collinearity angle theta [deg] and per-window
         cloud-to-emissivity trade-off ratio |d ln I / d ln s| / |d ln I / d eps|.
  2. T470 / T500 operational 1.02 um regime (cloud_scale = 0.105, tau_aer ~ 7.8,
     dtau_max = 0.30, CalibratedWindowContinuumModel('1.02um')):
       - Same nit & ng1 convergence sweep and finite-difference Jacobians at
         nit = 2, 10, 400 to test directly whether nit = 2 biases the T470/T500
         relative contrast sensitivity or only absolute radiance scaling.

Outputs:
  - results/runs/nit_convergence_audit.json
  - results/runs/fig_nit_convergence_audit.png
"""

from __future__ import annotations

import argparse
from concurrent.futures import ProcessPoolExecutor
from datetime import datetime, timezone
import json
import math
import os
from pathlib import Path
import time
from typing import Dict, List, Tuple

os.environ.setdefault("MPLCONFIGDIR", "/tmp/matplotlib_cache")

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np

from venus_rt.aerosol import (
    ModalSizeDistribution,
    SulfuricAcidRefractiveIndex,
    VenusAerosolModel,
    generate_aerosol_lookup_table,
)
from venus_rt.atmosphere import build_venus_atmosphere
from venus_rt.forward import VenusNightsideForwardConfig, VenusNightsideForwardModel
from venus_rt.retrieval.forward_wrapper import ScaledAerosolModel, WINDOW_CONFIGS
from venus_rt.spectroscopy.continuum import (
    Bezard2011ContinuumModel,
    CalibratedWindowContinuumModel,
    compute_continuum_optical_depth,
)

REPO_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_RUNS_DIR = REPO_ROOT / "results" / "runs"

NIT_GRID = [2, 5, 10, 25, 50, 100, 200, 400, 800]
NG1_GRID = [4, 8]
JACOBIAN_NITS = [2, 10, 400]

NOMINAL_EPS = 0.80
DELTA_EPS = 0.05
CLOUD_PERT_FRAC = 0.05
EMISSION_ANGLE_DEG = 28.0
SURFACE_TEMP_K = 735.3
DEFAULT_DTAU_MAX = 0.30
NOMINAL_CLOUD_SCALE = 0.50
T470_102_CLOUD_SCALE = float(WINDOW_CONFIGS["1.02um"].default_aerosol_scale)  # 0.105

WL_102 = 1.02
WL_174 = 1.74


def _solve_point(task: Dict[str, object]) -> Dict[str, object]:
    """Worker solving a single monochromatic VenusNightsideForwardModel point."""
    t0 = time.perf_counter()
    wl_um = float(task["wavelength_um"])
    wn = 1.0e4 / wl_um
    ng1 = int(task["ng1"])
    nit = int(task["nit"])
    dtau_max = float(task["dtau_max"])
    cloud_scale = float(task["cloud_scale"])
    eps = float(task["surface_emissivity"])
    cont_kind = str(task["continuum_kind"])

    atm = build_venus_atmosphere()
    pw = SulfuricAcidRefractiveIndex.from_palmer_williams_1975()
    modes = [
        ModalSizeDistribution.mode_1(),
        ModalSizeDistribution.mode_2(),
        ModalSizeDistribution.mode_3(),
    ]
    lut = generate_aerosol_lookup_table(
        wavenumbers_cm_inv=np.array([wn], dtype=np.float64),
        refractive_index=pw,
        modes=modes,
        n_radii=50 if ng1 >= 8 else 30,
        n_moments=2 * ng1,
    )
    aerosol = ScaledAerosolModel(VenusAerosolModel(lookup_table=lut), scale_factor=cloud_scale)

    if cont_kind == "bezard2011":
        cont_model = Bezard2011ContinuumModel()
    elif cont_kind == "calibrated_1.02um":
        cont_model = CalibratedWindowContinuumModel.for_window("1.02um")
    else:
        raise ValueError(f"Unknown continuum_kind: {cont_kind}")

    gas_tau = compute_continuum_optical_depth(
        atm.layers,
        np.array([wn], dtype=np.float64),
        model=cont_model,
    )

    cfg = VenusNightsideForwardConfig(
        atmosphere=atm,
        aerosol_model=aerosol,
        surface_emissivity=eps,
        surface_temperature_k=SURFACE_TEMP_K,
        emission_angle_deg=EMISSION_ANGLE_DEG,
        ng1=ng1,
        nit=nit,
        dtau_max=dtau_max,
    )
    res = VenusNightsideForwardModel(cfg).compute_spectrum(
        np.array([wn], dtype=np.float64),
        gas_optical_depth=gas_tau,
    )
    return {
        "key": task["key"],
        "radiance_um": float(res.toa_radiance_w_m2_sr_um[0]),
        "radiance_cm": float(res.toa_radiance_w_m2_sr_cm[0]),
        "tau_total": float(res.total_column_optical_depth[0]),
        "tau_gas": float(res.total_gas_optical_depth[0]),
        "tau_aerosol": float(res.total_aerosol_optical_depth[0]),
        "elapsed_s": float(time.perf_counter() - t0),
    }


def _collinearity_angle_deg(v1: np.ndarray, v2: np.ndarray) -> float:
    """Angle in [0, 180] deg between two non-zero Jacobian vectors."""
    n1 = float(np.linalg.norm(v1))
    n2 = float(np.linalg.norm(v2))
    if n1 == 0.0 or n2 == 0.0:
        return float("nan")
    cos_t = float(np.clip(np.dot(v1, v2) / (n1 * n2), -1.0, 1.0))
    return float(np.degrees(np.arccos(cos_t)))


def make_figure(audit: Dict[str, object], output_path: Path) -> None:
    """Create a 2-panel 300 DPI nit & ng1 convergence audit figure."""
    fig, (ax1, ax2) = plt.subplots(1, 2, figsize=(13.6, 5.4), dpi=300)
    fig.patch.set_facecolor("white")

    nits = np.array(NIT_GRID, dtype=float)
    nom_sweep = audit["nominal_cloud_scale_0_50"]["sweep"]
    t470_sweep = audit["t470_operational_1_02um_scale_0_105"]["sweep"]

    # Panel (a): Fractional error relative to (nit=800, ng1=8) reference
    styles = [
        ("ng1_4", "1.02um", "#2563eb", "o", "--", "1.02 µm, scale=0.50, ng1=4 (8 str)"),
        ("ng1_8", "1.02um", "#1d4ed8", "o", "-",  "1.02 µm, scale=0.50, ng1=8 (16 str)"),
        ("ng1_4", "1.74um", "#dc2626", "s", "--", "1.74 µm, scale=0.50, ng1=4 (8 str)"),
        ("ng1_8", "1.74um", "#b91c1c", "s", "-",  "1.74 µm, scale=0.50, ng1=8 (16 str)"),
    ]
    for ng_key, wkey, color, marker, ls, label in styles:
        errs = [
            max(abs(nom_sweep[ng_key][str(int(n))][f"frac_err_{wkey}"]), 1.0e-6)
            for n in nits
        ]
        ax1.plot(nits, errs, color=color, marker=marker, linestyle=ls, linewidth=1.9, markersize=5.5, label=label)

    # Overlay T470/T500 operational 1.02 um (cloud_scale = 0.105)
    for ng_key, ls, lbl_suffix in [("ng1_4", "--", "ng1=4 (T470 exact)"), ("ng1_8", "-", "ng1=8")]:
        errs_t470 = [
            max(abs(t470_sweep[ng_key][str(int(n))]["frac_err_1.02um"]), 1.0e-6)
            for n in nits
        ]
        ax1.plot(
            nits,
            errs_t470,
            color="#059669",
            marker="^",
            linestyle=ls,
            linewidth=1.8,
            markersize=5.5,
            label=f"1.02 µm, scale=0.105, {lbl_suffix}",
        )

    ax1.axhline(0.01, color="#64748b", linestyle=":", linewidth=1.1, label="1% tolerance")
    ax1.axvspan(1.8, 10.5, color="#fef3c7", alpha=0.55, zorder=0)
    ax1.text(4.3, 1.85, "T470/T500\n(nit = 2)", fontsize=7.6, color="#92400e", ha="center", va="bottom", fontweight="bold")
    ax1.set_xscale("log")
    ax1.set_yscale("log")
    ax1.set_xticks(NIT_GRID)
    ax1.set_xticklabels([str(n) for n in NIT_GRID], fontsize=8.5)
    ax1.set_ylim(1.0e-6, 4.5)
    ax1.set_xlabel("Gauss-Seidel Iterations (nit)", fontsize=10.5)
    ax1.set_ylabel(r"$|I(\mathrm{nit}, n_{g1}) - I(800, 8)|\,/\,I(800, 8)$", fontsize=10.5)
    ax1.set_title("(a) Absolute Radiance Convergence vs. (nit=800, ng1=8)", fontsize=11, fontweight="bold")
    ax1.grid(True, which="both", linestyle=":", linewidth=0.55, alpha=0.6)
    ax1.legend(fontsize=7.2, loc="lower left", frameon=True, framealpha=0.92)

    # Panel (b): Jacobian trade-off ratio |d ln I / d ln s| / |d ln I / d eps| & collinearity angle
    x = np.arange(len(JACOBIAN_NITS))
    width = 0.25
    j_nom = audit["nominal_cloud_scale_0_50"]["jacobians"]["ng1_8"]
    j_t470 = audit["t470_operational_1_02um_scale_0_105"]["jacobians"]["ng1_4"]

    r_102_nom = [j_nom[str(n)]["1.02um"]["tradeoff_ratio_abs_cloud_over_eps"] for n in JACOBIAN_NITS]
    r_174_nom = [j_nom[str(n)]["1.74um"]["tradeoff_ratio_abs_cloud_over_eps"] for n in JACOBIAN_NITS]
    r_102_t470 = [j_t470[str(n)]["1.02um"]["tradeoff_ratio_abs_cloud_over_eps"] for n in JACOBIAN_NITS]

    b1 = ax2.bar(x - width, r_102_t470, width=width, color="#10b981", edgecolor="#1f2937", linewidth=0.6, label="1.02 µm (T470: scale=0.105, ng1=4)")
    b2 = ax2.bar(x, r_102_nom, width=width, color="#2563eb", edgecolor="#1f2937", linewidth=0.6, label="1.02 µm (scale=0.50, ng1=8)")
    b3 = ax2.bar(x + width, r_174_nom, width=width, color="#dc2626", edgecolor="#1f2937", linewidth=0.6, label="1.74 µm (scale=0.50, ng1=8)")

    ax2.set_yscale("log")
    for bars in (b1, b2, b3):
        for rect in bars:
            h = rect.get_height()
            label_str = f"{h:.0f}" if h >= 100 else f"{h:.2f}"
            ax2.text(
                rect.get_x() + rect.get_width() / 2.0,
                h * 1.15,
                label_str,
                ha="center",
                va="bottom",
                fontsize=7.6,
                fontweight="bold" if h >= 100 else "normal",
            )

    # Annotate 2-window collinearity angle theta (1.02 + 1.74 um, scale=0.50, ng1=8)
    theta_lines = [
        f"nit={n}: θ = {j_nom[str(n)]['two_window_collinearity_angle_deg']:.2f}°"
        for n in JACOBIAN_NITS
    ]
    ax2.text(
        0.03,
        0.96,
        "2-window Jacobian angle θ (scale=0.50, ng1=8):\n  " + "\n  ".join(theta_lines),
        transform=ax2.transAxes,
        va="top",
        fontsize=7.8,
        bbox=dict(boxstyle="round,pad=0.35", facecolor="#f8fafc", edgecolor="#cbd5e1"),
    )

    ax2.set_xticks(x)
    ax2.set_xticklabels([f"nit = {n}" for n in JACOBIAN_NITS], fontsize=10)
    ax2.set_ylabel(r"Trade-off Ratio $|\partial\ln I / \partial\ln s_{\mathrm{cloud}}|\,/\,|\partial\ln I / \partial\epsilon|$ (log)", fontsize=10)
    ax2.set_title("(b) Cloud–Emissivity Trade-off & Collinearity vs. nit", fontsize=11, fontweight="bold")
    ax2.set_ylim(0.4, 5000.0)
    ax2.grid(True, which="both", axis="y", linestyle=":", linewidth=0.55, alpha=0.6)
    ax2.legend(fontsize=7.6, loc="upper left", bbox_to_anchor=(0.01, 0.77), frameon=True, framealpha=0.92)

    fig.suptitle(
        "Gauss-Seidel Iteration (nit) & Stream (ng1) Convergence Audit — "
        f"VIRA-1985 (T_surf={SURFACE_TEMP_K:.1f} K, ε={NOMINAL_EPS:.2f}, e={EMISSION_ANGLE_DEG:.0f}°, dtau_max={DEFAULT_DTAU_MAX:.2f})",
        fontsize=11.5,
        fontweight="bold",
        y=0.985,
    )
    plt.tight_layout(rect=[0.0, 0.0, 1.0, 0.94])
    output_path.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(output_path, dpi=300)
    plt.close(fig)


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Run nit & ng1 convergence audit.")
    parser.add_argument("--workers", type=int, default=min(os.cpu_count() or 1, 4))
    parser.add_argument("--output-json", type=Path, default=DEFAULT_RUNS_DIR / "nit_convergence_audit.json")
    parser.add_argument("--output-plot", type=Path, default=DEFAULT_RUNS_DIR / "fig_nit_convergence_audit.png")
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    t0 = time.perf_counter()
    timestamp_str = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")

    print("=" * 84)
    print("Formal Gauss-Seidel Iteration (nit) & Stream (ng1) Convergence Audit")
    print(f"Timestamp:  {timestamp_str}")
    print(f"Atmosphere: VIRA-1985 (z_s = 0 km, T_surf = {SURFACE_TEMP_K:.1f} K, eps = {NOMINAL_EPS:.2f}, e = {EMISSION_ANGLE_DEG:.0f}°)")
    print(f"nit grid:   {NIT_GRID}")
    print(f"ng1 grid:   {NG1_GRID} (streams = {[2*g for g in NG1_GRID]})")
    print(f"Jacobians:  nit = {JACOBIAN_NITS} (deps = ±{DELTA_EPS}, cloud = ±{int(CLOUD_PERT_FRAC*100)}%)")
    print("=" * 84)

    tasks: List[Dict[str, object]] = []

    def add_task(key: Tuple, wl: float, ng1: int, nit: int, scale: float, eps: float, cont_kind: str) -> None:
        tasks.append(
            {
                "key": key,
                "wavelength_um": wl,
                "ng1": ng1,
                "nit": nit,
                "dtau_max": DEFAULT_DTAU_MAX,
                "cloud_scale": scale,
                "surface_emissivity": eps,
                "continuum_kind": cont_kind,
            }
        )

    # Regime 1: Nominal Venus cloud (cloud_scale = 0.50, Bezard2011) at 1.02 & 1.74 um
    for ng1 in NG1_GRID:
        for nit in NIT_GRID:
            for wname, wl in (("1.02um", WL_102), ("1.74um", WL_174)):
                add_task(("nom", "sweep", ng1, nit, wname), wl, ng1, nit, NOMINAL_CLOUD_SCALE, NOMINAL_EPS, "bezard2011")
        for nit in JACOBIAN_NITS:
            for wname, wl in (("1.02um", WL_102), ("1.74um", WL_174)):
                add_task(("nom", "jac", ng1, nit, wname, "eps_m"), wl, ng1, nit, NOMINAL_CLOUD_SCALE, NOMINAL_EPS - DELTA_EPS, "bezard2011")
                add_task(("nom", "jac", ng1, nit, wname, "eps_p"), wl, ng1, nit, NOMINAL_CLOUD_SCALE, NOMINAL_EPS + DELTA_EPS, "bezard2011")
                add_task(("nom", "jac", ng1, nit, wname, "cld_m"), wl, ng1, nit, NOMINAL_CLOUD_SCALE * (1.0 - CLOUD_PERT_FRAC), NOMINAL_EPS, "bezard2011")
                add_task(("nom", "jac", ng1, nit, wname, "cld_p"), wl, ng1, nit, NOMINAL_CLOUD_SCALE * (1.0 + CLOUD_PERT_FRAC), NOMINAL_EPS, "bezard2011")

    # Regime 2: T470/T500 operational 1.02 um (cloud_scale = 0.105, CalibratedWindowContinuumModel)
    for ng1 in NG1_GRID:
        for nit in NIT_GRID:
            add_task(("t470", "sweep", ng1, nit, "1.02um"), WL_102, ng1, nit, T470_102_CLOUD_SCALE, NOMINAL_EPS, "calibrated_1.02um")
        for nit in JACOBIAN_NITS:
            add_task(("t470", "jac", ng1, nit, "1.02um", "eps_m"), WL_102, ng1, nit, T470_102_CLOUD_SCALE, NOMINAL_EPS - DELTA_EPS, "calibrated_1.02um")
            add_task(("t470", "jac", ng1, nit, "1.02um", "eps_p"), WL_102, ng1, nit, T470_102_CLOUD_SCALE, NOMINAL_EPS + DELTA_EPS, "calibrated_1.02um")
            add_task(("t470", "jac", ng1, nit, "1.02um", "cld_m"), WL_102, ng1, nit, T470_102_CLOUD_SCALE * (1.0 - CLOUD_PERT_FRAC), NOMINAL_EPS, "calibrated_1.02um")
            add_task(("t470", "jac", ng1, nit, "1.02um", "cld_p"), WL_102, ng1, nit, T470_102_CLOUD_SCALE * (1.0 + CLOUD_PERT_FRAC), NOMINAL_EPS, "calibrated_1.02um")

    # Sort descending by expected cost (nit * ng1) so the longest solves start immediately
    tasks.sort(key=lambda t: -(int(t["nit"]) * int(t["ng1"]) * (1.0 if float(t["cloud_scale"]) > 0.2 else 0.25)))
    print(f"\nDispatching {len(tasks)} RT solves across {args.workers} workers...")

    res_map: Dict[Tuple, Dict[str, object]] = {}
    with ProcessPoolExecutor(max_workers=args.workers) as pool:
        for idx, r in enumerate(pool.map(_solve_point, tasks), 1):
            res_map[r["key"]] = r
            if idx % 20 == 0 or idx == len(tasks):
                print(f"  Progress: {idx}/{len(tasks)} solves done ({time.perf_counter() - t0:.1f}s)")

    # Assemble Regime 1 (nominal cloud_scale = 0.50)
    ref_102 = res_map[("nom", "sweep", 8, 800, "1.02um")]["radiance_um"]
    ref_174 = res_map[("nom", "sweep", 8, 800, "1.74um")]["radiance_um"]
    ref_ratio = ref_174 / ref_102

    nom_sweep_out: Dict[str, Dict[str, Dict[str, float]]] = {}
    for ng1 in NG1_GRID:
        ng_key = f"ng1_{ng1}"
        nom_sweep_out[ng_key] = {}
        for nit in NIT_GRID:
            r102 = res_map[("nom", "sweep", ng1, nit, "1.02um")]
            r174 = res_map[("nom", "sweep", ng1, nit, "1.74um")]
            i102 = r102["radiance_um"]
            i174 = r174["radiance_um"]
            ratio = i174 / i102
            nom_sweep_out[ng_key][str(nit)] = {
                "I_1.02um_w_m2_sr_um": i102,
                "I_1.74um_w_m2_sr_um": i174,
                "ratio_1.74_over_1.02": float(ratio),
                "frac_err_1.02um": float((i102 - ref_102) / ref_102),
                "frac_err_1.74um": float((i174 - ref_174) / ref_174),
                "frac_err_ratio": float((ratio - ref_ratio) / ref_ratio),
                "tau_aer_1.02um": r102["tau_aerosol"],
                "tau_gas_1.02um": r102["tau_gas"],
                "tau_aer_1.74um": r174["tau_aerosol"],
                "tau_gas_1.74um": r174["tau_gas"],
            }

    d_ln_s = math.log((1.0 + CLOUD_PERT_FRAC) / (1.0 - CLOUD_PERT_FRAC))
    d_eps_span = 2.0 * DELTA_EPS

    nom_jac_out: Dict[str, Dict[str, Dict[str, object]]] = {}
    for ng1 in NG1_GRID:
        ng_key = f"ng1_{ng1}"
        nom_jac_out[ng_key] = {}
        for nit in JACOBIAN_NITS:
            entry: Dict[str, object] = {}
            j_eps_vec = []
            j_cld_vec = []
            for wname in ("1.02um", "1.74um"):
                i_em = res_map[("nom", "jac", ng1, nit, wname, "eps_m")]["radiance_um"]
                i_ep = res_map[("nom", "jac", ng1, nit, wname, "eps_p")]["radiance_um"]
                i_cm = res_map[("nom", "jac", ng1, nit, wname, "cld_m")]["radiance_um"]
                i_cp = res_map[("nom", "jac", ng1, nit, wname, "cld_p")]["radiance_um"]
                j_eps = (math.log(i_ep) - math.log(i_em)) / d_eps_span
                j_cld = (math.log(i_cp) - math.log(i_cm)) / d_ln_s
                ratio_tr = abs(j_cld) / max(abs(j_eps), 1.0e-15)
                j_eps_vec.append(j_eps)
                j_cld_vec.append(j_cld)
                entry[wname] = {
                    "dlnI_deps": float(j_eps),
                    "dlnI_dln_s_cloud": float(j_cld),
                    "tradeoff_ratio_abs_cloud_over_eps": float(ratio_tr),
                    "dI_pct_per_0p05_eps": float(100.0 * (i_ep - i_em) / (i_ep + i_em)),
                    "dI_pct_per_5pct_cloud": float(100.0 * (i_cp - i_cm) / (i_cp + i_cm)),
                }
            # Collinearity angle between J_eps and J_cld in 2-window (1.02, 1.74) space
            # Use (-J_cld) so antiparallel vectors report angle near 0 or raw angle near 180 deg
            raw_angle = _collinearity_angle_deg(np.array(j_eps_vec), np.array(j_cld_vec))
            entry["two_window_collinearity_angle_deg"] = raw_angle
            entry["two_window_acute_separation_deg"] = float(min(raw_angle, 180.0 - raw_angle))
            nom_jac_out[ng_key][str(nit)] = entry

    # Assemble Regime 2 (T470/T500 operational 1.02 um, cloud_scale = 0.105)
    t470_ref_102 = res_map[("t470", "sweep", 8, 800, "1.02um")]["radiance_um"]
    t470_sweep_out: Dict[str, Dict[str, Dict[str, float]]] = {}
    for ng1 in NG1_GRID:
        ng_key = f"ng1_{ng1}"
        t470_sweep_out[ng_key] = {}
        for nit in NIT_GRID:
            r102 = res_map[("t470", "sweep", ng1, nit, "1.02um")]
            i102 = r102["radiance_um"]
            t470_sweep_out[ng_key][str(nit)] = {
                "I_1.02um_w_m2_sr_um": i102,
                "frac_err_1.02um": float((i102 - t470_ref_102) / t470_ref_102),
                "tau_aer_1.02um": r102["tau_aerosol"],
                "tau_gas_1.02um": r102["tau_gas"],
            }

    t470_jac_out: Dict[str, Dict[str, Dict[str, object]]] = {}
    for ng1 in NG1_GRID:
        ng_key = f"ng1_{ng1}"
        t470_jac_out[ng_key] = {}
        for nit in JACOBIAN_NITS:
            i_em = res_map[("t470", "jac", ng1, nit, "1.02um", "eps_m")]["radiance_um"]
            i_ep = res_map[("t470", "jac", ng1, nit, "1.02um", "eps_p")]["radiance_um"]
            i_cm = res_map[("t470", "jac", ng1, nit, "1.02um", "cld_m")]["radiance_um"]
            i_cp = res_map[("t470", "jac", ng1, nit, "1.02um", "cld_p")]["radiance_um"]
            j_eps = (math.log(i_ep) - math.log(i_em)) / d_eps_span
            j_cld = (math.log(i_cp) - math.log(i_cm)) / d_ln_s
            t470_jac_out[ng_key][str(nit)] = {
                "1.02um": {
                    "dlnI_deps": float(j_eps),
                    "dlnI_dln_s_cloud": float(j_cld),
                    "tradeoff_ratio_abs_cloud_over_eps": float(abs(j_cld) / max(abs(j_eps), 1.0e-15)),
                    "dI_pct_per_0p05_eps": float(100.0 * (i_ep - i_em) / (i_ep + i_em)),
                    "dI_pct_per_5pct_cloud": float(100.0 * (i_cp - i_cm) / (i_cp + i_cm)),
                }
            }

    audit = {
        "audit": "Gauss-Seidel iteration (nit) & double-Gauss stream (ng1) convergence audit",
        "timestamp": timestamp_str,
        "config": {
            "atmosphere": "VIRA-1985 (z_s = 0.0 km, 100 layers)",
            "surface_temperature_k": SURFACE_TEMP_K,
            "surface_emissivity": NOMINAL_EPS,
            "emission_angle_deg": EMISSION_ANGLE_DEG,
            "dtau_max": DEFAULT_DTAU_MAX,
            "nit_grid": NIT_GRID,
            "ng1_grid": NG1_GRID,
            "jacobian_nits": JACOBIAN_NITS,
            "delta_eps": DELTA_EPS,
            "cloud_pert_frac": CLOUD_PERT_FRAC,
            "reference": "nit = 800, ng1 = 8 (16 streams)",
        },
        "t470_t500_repo_settings": {
            "run_t470_monte_carlo.py": {
                "ng1": 4,
                "n_streams": 8,
                "nit": 2,
                "dtau_max": 0.30,
                "n_radii": 30,
                "n_moments": 8,
                "continuum_model": "CalibratedWindowContinuumModel",
                "cloud_scale_1.02um": T470_102_CLOUD_SCALE,
            },
            "run_t500_route_a_calibration.py": {
                "note": "Loads precomputed t470_surrogates_1.02um.pkl built by T470 with the exact settings above."
            },
            "forward_wrapper.py_WINDOW_CONFIGS": {
                k: v.default_aerosol_scale for k, v in WINDOW_CONFIGS.items()
            },
        },
        "nominal_cloud_scale_0_50": {
            "cloud_scale": NOMINAL_CLOUD_SCALE,
            "continuum_model": "Bezard2011ContinuumModel",
            "reference_nit800_ng1_8": {
                "I_1.02um_w_m2_sr_um": ref_102,
                "I_1.74um_w_m2_sr_um": ref_174,
                "ratio_1.74_over_1.02": float(ref_ratio),
            },
            "sweep": nom_sweep_out,
            "jacobians": nom_jac_out,
        },
        "t470_operational_1_02um_scale_0_105": {
            "cloud_scale": T470_102_CLOUD_SCALE,
            "continuum_model": "CalibratedWindowContinuumModel('1.02um')",
            "reference_nit800_ng1_8": {
                "I_1.02um_w_m2_sr_um": t470_ref_102,
            },
            "sweep": t470_sweep_out,
            "jacobians": t470_jac_out,
        },
        "runtime_seconds": float(time.perf_counter() - t0),
    }

    args.output_json.parent.mkdir(parents=True, exist_ok=True)
    with open(args.output_json, "w") as f:
        json.dump(audit, f, indent=2)

    make_figure(audit, args.output_plot)

    # Console summary tables
    print("\n--- Regime 1: Nominal cloud_scale=0.50 (ng1=8, 16 streams) ---")
    print(f"{'nit':>4} | {'I(1.02)':>10} | {'err102':>8} | {'I(1.74)':>10} | {'err174':>8} | {'1.74/1.02':>9}")
    print("-" * 64)
    for nit in NIT_GRID:
        d = nom_sweep_out["ng1_8"][str(nit)]
        print(
            f"{nit:4d} | {d['I_1.02um_w_m2_sr_um']:10.4e} | {100*d['frac_err_1.02um']:+7.2f}% | "
            f"{d['I_1.74um_w_m2_sr_um']:10.4e} | {100*d['frac_err_1.74um']:+7.2f}% | {d['ratio_1.74_over_1.02']:9.3f}"
        )

    print("\n--- Regime 2: T470/T500 operational 1.02 um (cloud_scale=0.105, ng1=4 vs 8) ---")
    print(f"{'nit':>4} | {'I(ng1=4)':>10} | {'err(ng1=4)':>10} | {'I(ng1=8)':>10} | {'err(ng1=8)':>10}")
    print("-" * 58)
    for nit in NIT_GRID:
        d4 = t470_sweep_out["ng1_4"][str(nit)]
        d8 = t470_sweep_out["ng1_8"][str(nit)]
        print(
            f"{nit:4d} | {d4['I_1.02um_w_m2_sr_um']:10.4e} | {100*d4['frac_err_1.02um']:+9.2f}% | "
            f"{d8['I_1.02um_w_m2_sr_um']:10.4e} | {100*d8['frac_err_1.02um']:+9.2f}%"
        )

    print("\n--- Jacobian Comparison (nominal scale=0.50, ng1=8) ---")
    print(f"{'nit':>4} | {'J_eps(1.02)':>11} | {'J_cld(1.02)':>11} | {'|Jc/Je|1.02':>11} | {'J_eps(1.74)':>11} | {'J_cld(1.74)':>11} | {'|Jc/Je|1.74':>11} | {'theta':>7}")
    print("-" * 102)
    for nit in JACOBIAN_NITS:
        j = nom_jac_out["ng1_8"][str(nit)]
        j1, j2 = j["1.02um"], j["1.74um"]
        print(
            f"{nit:4d} | {j1['dlnI_deps']:+11.4f} | {j1['dlnI_dln_s_cloud']:+11.4f} | {j1['tradeoff_ratio_abs_cloud_over_eps']:11.3f} | "
            f"{j2['dlnI_deps']:+11.4f} | {j2['dlnI_dln_s_cloud']:+11.4f} | {j2['tradeoff_ratio_abs_cloud_over_eps']:11.3f} | "
            f"{j['two_window_collinearity_angle_deg']:6.2f}°"
        )

    print("\n--- Jacobian Comparison (T470 exact 1.02 um: scale=0.105, ng1=4) ---")
    print(f"{'nit':>4} | {'J_eps(1.02)':>11} | {'J_cld(1.02)':>11} | {'|Jc/Je|1.02':>11}")
    print("-" * 46)
    for nit in JACOBIAN_NITS:
        j1 = t470_jac_out["ng1_4"][str(nit)]["1.02um"]
        print(f"{nit:4d} | {j1['dlnI_deps']:+11.4f} | {j1['dlnI_dln_s_cloud']:+11.4f} | {j1['tradeoff_ratio_abs_cloud_over_eps']:11.3f}")

    print(f"\nSaved JSON: {args.output_json}")
    print(f"Saved Plot: {args.output_plot}")
    print(f"Total runtime: {time.perf_counter() - t0:.2f} s")
    print("=" * 84)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
