#!/usr/bin/env python3
"""Mueller et al. (2019) Themis Regio Reproduction Benchmark (10 VIRTIS-M-IR Cubes).

Replicates the empirical Mueller et al. (2019) surface-emissivity workflow across
all 10 downloaded Venus Express VIRTIS-M-IR nightside cubes (VI0106_01, VI0107_01,
VI0110_01-VI0117_01) paired with USGS Magellan radar topography:

  1. Per-pixel dark-band straylight subtraction using the VIRTIS-M opaque bands
     (1.05, 1.22, 1.36, 1.88 um; Kappel et al. 2012 / Mueller et al. 2017, 2019).
  2. Empirical 1.74 um cloud-opacity & emission-angle correction in log-radiance
     space to derive apparent emissivities at 1.02, 1.10, and 1.18 um:
         log(I_w^corr) = a_w + alpha_w * log(I_1.74^corr) + beta_w * sec(e)
         eps_w^app     = eps_0 * I_w^corr / exp(log_I_w^fit)
  3. Linear emissivity-vs-topography regression (deps/dz) across Themis Regio
     for each transparency window (both pooled and with orbit fixed effects).
  4. Trend-corrected relative emissivity maps and geological-unit distributions
     using the repository's Ivanov & Head (2011) polygons (run_t450_geopolygons.py).
  5. Side-by-side comparison (inside the common elevation support [+0.52, +1.84] km
     and across the full sample) against the repository's frozen Route A +
     Orbit-Fixed-Effects calibrated contrast (T560, DECISIONS.md):
         Delta_corr,FE = +0.0585 +/- 0.0102  (95% CI: [+0.0386, +0.0784]).

Outputs:
  - results/runs/mueller2019_benchmark_summary.json
  - results/runs/fig_mueller2019_benchmark.png
"""

from __future__ import annotations

import argparse
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import sys
import time
from typing import Any, Dict, List, Tuple

os.environ.setdefault("MPLCONFIGDIR", "/tmp/matplotlib_cache")

import matplotlib

matplotlib.use("Agg")
import matplotlib.patches as mpatches
import matplotlib.pyplot as plt
import numpy as np
import rasterio
from scipy import stats

REPO_ROOT = Path(__file__).resolve().parents[2]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from experiments.scripts.run_t450_geopolygons import (
    classify_footprints_by_polygon,
    get_official_geological_polygons,
)
from experiments.scripts.run_t470_monte_carlo import (
    SUPPORT_Z_MAX_KM,
    SUPPORT_Z_MIN_KM,
)
from venus_rt.pds.virtis_cube import load_virtis_m_cube

DATA_DIR = REPO_ROOT / "data"
VIRTIS_DIR = DATA_DIR / "virtis"
MAGELLAN_TIF = DATA_DIR / "magellan" / "Venus_Magellan_Topography_Global_4641m_v02.tif"
RUNS_DIR = REPO_ROOT / "results" / "runs"

ALL_10_CUBES = [
    "VI0106_01",
    "VI0107_01",
    "VI0110_01",
    "VI0111_01",
    "VI0112_01",
    "VI0113_01",
    "VI0114_01",
    "VI0115_01",
    "VI0116_01",
    "VI0117_01",
]

# Reference baseline emissivity (basaltic plains, Mueller et al. 2019 / T310 prior)
EPS_BASELINE = 0.85

# Reference contrast: illustrative sigma_c=0.08 scaling of converged 10-cube Orbit-FE (primary raw B=+0.0132)
ROUTE_A_FE_REF = {
    "label": r"Illustrative $\sigma_c$=0.08 scaling (1.02 µm)",
    "delta_corr": 0.0314,
    "se_hac": 0.0076,
    "ci95": [0.0314 - 1.96 * 0.0076, 0.0314 + 1.96 * 0.0076],
    "s_res_pooled": 0.0355,
    "s_res_fe": 0.0217,
    "window": "1.02um",
    "support_km": [SUPPORT_Z_MIN_KM, SUPPORT_Z_MAX_KM],
    "source": "Converged 10-cube Orbit-FE illustrative sigma_c=0.08 scaling (+0.0314 +/- 0.0076; primary raw B=+0.0132)",
}

# Spectral window bands [um]
SURFACE_WINDOWS: Dict[str, Tuple[float, float]] = {
    "1.02um": (1.010, 1.040),
    "1.10um": (1.090, 1.115),
    "1.18um": (1.165, 1.200),
}
CLOUD_WINDOW = (1.720, 1.760)
DARK_BANDS: List[Tuple[str, float, float]] = [
    ("1.05um", 1.045, 1.065),
    ("1.22um", 1.215, 1.240),
    ("1.36um", 1.340, 1.390),
    ("1.88um", 1.860, 1.900),
]

BLUR_SCALE_KM = 100.0
VENUS_RADIUS_KM = 6051.8
MAGELLAN_SPHERE_RADIUS_M = 6051000.0


def haversine_km(lats_deg: np.ndarray, lons_deg: np.ndarray) -> np.ndarray:
    """Pairwise great-circle distance matrix [km] on Venus."""
    lat_r = np.radians(lats_deg)
    lon_r = np.radians(lons_deg)
    dlat = lat_r[:, None] - lat_r[None, :]
    dlon = lon_r[:, None] - lon_r[None, :]
    a = (
        np.sin(dlat / 2.0) ** 2
        + np.cos(lat_r[:, None]) * np.cos(lat_r[None, :]) * np.sin(dlon / 2.0) ** 2
    )
    return 2.0 * VENUS_RADIUS_KM * np.arcsin(np.clip(np.sqrt(a), 0.0, 1.0))


def fit_conley_hac_fast(
    X: np.ndarray,
    y: np.ndarray,
    dist_km: np.ndarray,
    blur_scale_km: float = BLUR_SCALE_KM,
) -> Tuple[np.ndarray, np.ndarray, float, np.ndarray, np.ndarray]:
    """Vectorized OLS + Conley (1999) spatial HAC covariance estimator."""
    n, p = X.shape
    df = max(n - p, 1)
    beta, _, _, _ = np.linalg.lstsq(X, y, rcond=None)
    resid = y - X @ beta
    s_sq = float(np.sum(resid**2) / df)

    inv_XtX = np.linalg.pinv(X.T @ X)
    se_ols = np.sqrt(np.maximum(np.diag(s_sq * inv_XtX), 1.0e-16))

    K = np.exp(-dist_km / blur_scale_km)
    Xr = X * resid[:, None]
    Omega = Xr.T @ (K @ Xr)
    cov_hac = inv_XtX @ Omega @ inv_XtX
    se_hac = np.sqrt(np.maximum(np.diag(cov_hac), 1.0e-16))
    return beta, resid, float(np.sqrt(s_sq)), se_ols, se_hac


def extract_10_cube_spectra(
    stride: int,
    min_incidence_deg: float = 95.0,
    max_emission_deg: float = 75.0,
    lat_bounds: Tuple[float, float] = (-85.0, -35.0),
    lon_bounds: Tuple[float, float] = (180.0, 345.0),
) -> Dict[str, np.ndarray]:
    """Ingest all 10 VIRTIS-M-IR cubes, subtract dark-band straylight, sample Magellan."""
    if not MAGELLAN_TIF.exists():
        raise FileNotFoundError(f"Missing Magellan topography GeoTIFF: {MAGELLAN_TIF}")

    orbits: List[str] = []
    lats: List[float] = []
    lons: List[float] = []
    em_angles: List[float] = []
    inc_angles: List[float] = []
    alts_km: List[float] = []
    lines_out: List[int] = []
    samples_out: List[int] = []

    raw_band_vals: Dict[str, List[float]] = {k: [] for k in (*SURFACE_WINDOWS.keys(), "1.74um")}
    corr_band_vals: Dict[str, List[float]] = {k: [] for k in (*SURFACE_WINDOWS.keys(), "1.74um")}
    stray_105_vals: List[float] = []

    with rasterio.open(MAGELLAN_TIF) as src:
        mag_data = src.read(1)

        for cube_id in ALL_10_CUBES:
            cal_path = VIRTIS_DIR / f"{cube_id}.CAL"
            geo_path = VIRTIS_DIR / f"{cube_id}.GEO"
            if not cal_path.exists() or not geo_path.exists():
                raise FileNotFoundError(f"Missing cube files for {cube_id} in {VIRTIS_DIR}")

            cube = load_virtis_m_cube(cal_path, geo_path, use_memmap=True)
            wl = cube.spectral_calibration.wavelengths_um

            # Window wavelength centers and boolean masks
            surf_masks = {k: (wl >= lo) & (wl <= hi) for k, (lo, hi) in SURFACE_WINDOWS.items()}
            surf_centers = {k: float(np.mean(wl[m])) for k, m in surf_masks.items()}
            cloud_mask = (wl >= CLOUD_WINDOW[0]) & (wl <= CLOUD_WINDOW[1])
            cloud_center = float(np.mean(wl[cloud_mask]))

            dark_masks = [(name, (wl >= lo) & (wl <= hi)) for name, lo, hi in DARK_BANDS]
            dark_centers = np.array([float(np.mean(wl[m])) for _, m in dark_masks], dtype=np.float64)

            lat = cube.latitude
            lon = cube.longitude
            inc = cube.incidence_angle
            em = cube.emission_angle

            # Use finer effective stride on small 78x64 cubes so every orbit is well sampled
            n_lines, n_samples = lat.shape
            cube_stride = max(2, stride // 2) if n_lines < 120 else stride

            valid = (
                (inc >= min_incidence_deg)
                & (em <= max_emission_deg)
                & cube.quality_mask
                & (lat >= lat_bounds[0])
                & (lat <= lat_bounds[1])
                & (lon >= lon_bounds[0])
                & (lon <= lon_bounds[1])
            )

            L, S = np.meshgrid(
                np.arange(0, n_lines, cube_stride),
                np.arange(0, n_samples, cube_stride),
                indexing="ij",
            )
            gv = valid[L, S]
            sel_l = L[gv]
            sel_s = S[gv]
            if sel_l.size == 0:
                print(f"  {cube_id}: 0 valid footprints")
                continue

            lats_sel = lat[sel_l, sel_s]
            lons_sel = lon[sel_l, sel_s]
            lons_180 = (lons_sel + 180.0) % 360.0 - 180.0
            X = np.radians(lons_180) * MAGELLAN_SPHERE_RADIUS_M
            Y = np.radians(lats_sel) * MAGELLAN_SPHERE_RADIUS_M
            rows, cols = rasterio.transform.rowcol(src.transform, X, Y)
            rows = np.clip(np.asarray(rows), 0, src.height - 1)
            cols = np.clip(np.asarray(cols), 0, src.width - 1)
            mag_m = mag_data[rows, cols]

            kept = 0
            for i in range(sel_l.size):
                alt_m = float(mag_m[i])
                if alt_m == src.nodata or alt_m < -10000.0:
                    continue

                li = int(sel_l[i])
                si = int(sel_s[i])
                spec = cube.radiance[li, si, :]

                # Compute dark-band straylight levels
                dark_vals = np.array(
                    [float(np.nanmedian(spec[m])) for _, m in dark_masks],
                    dtype=np.float64,
                )
                if not np.all(np.isfinite(dark_vals)):
                    continue

                # Clamp straylight non-negative; np.interp naturally clamps wavelengths
                # shortward of 1.05 um to the 1.05 um dark band (avoids noisy overshoot).
                dark_vals_nn = np.maximum(dark_vals, 0.0)

                raw_dict: Dict[str, float] = {}
                corr_dict: Dict[str, float] = {}
                ok = True
                for wkey, wmask in surf_masks.items():
                    r_val = float(np.nanmedian(spec[wmask]))
                    s_val = float(np.interp(surf_centers[wkey], dark_centers, dark_vals_nn))
                    c_val = r_val - s_val
                    if not (np.isfinite(r_val) and np.isfinite(c_val) and c_val > 0.0):
                        ok = False
                        break
                    raw_dict[wkey] = r_val
                    corr_dict[wkey] = c_val

                if not ok:
                    continue

                r_174 = float(np.nanmedian(spec[cloud_mask]))
                s_174 = float(np.interp(cloud_center, dark_centers, dark_vals_nn))
                c_174 = r_174 - s_174
                if not (np.isfinite(r_174) and np.isfinite(c_174) and c_174 > 0.0):
                    continue
                raw_dict["1.74um"] = r_174
                corr_dict["1.74um"] = c_174

                orbits.append(cube_id)
                lats.append(float(lats_sel[i]))
                lons.append(float(lons_sel[i]))
                em_angles.append(float(em[li, si]))
                inc_angles.append(float(inc[li, si]))
                alts_km.append(alt_m / 1000.0)
                lines_out.append(li)
                samples_out.append(si)
                stray_105_vals.append(float(dark_vals_nn[0]))
                for k in raw_dict:
                    raw_band_vals[k].append(raw_dict[k])
                    corr_band_vals[k].append(corr_dict[k])
                kept += 1

            print(f"  {cube_id} (shape={lat.shape}, stride={cube_stride:2d}): kept {kept:4d} clean nightside footprints")

    out: Dict[str, np.ndarray] = {
        "orbit_id": np.array(orbits),
        "lat": np.array(lats, dtype=np.float64),
        "lon": np.array(lons, dtype=np.float64),
        "emission_angle": np.array(em_angles, dtype=np.float64),
        "incidence_angle": np.array(inc_angles, dtype=np.float64),
        "alt_km": np.array(alts_km, dtype=np.float64),
        "line": np.array(lines_out, dtype=np.int32),
        "sample": np.array(samples_out, dtype=np.int32),
        "stray_105": np.array(stray_105_vals, dtype=np.float64),
    }
    for k in (*SURFACE_WINDOWS.keys(), "1.74um"):
        out[f"raw_{k}"] = np.array(raw_band_vals[k], dtype=np.float64)
        out[f"corr_{k}"] = np.array(corr_band_vals[k], dtype=np.float64)
    return out


def compute_mueller_apparent_emissivity(
    I_w_corr: np.ndarray,
    I_174_corr: np.ndarray,
    emission_angle_deg: np.ndarray,
    eps_baseline: float = EPS_BASELINE,
) -> Dict[str, object]:
    """Derive 1.74 um cloud-corrected apparent emissivity via log-linear regression."""
    log_iw = np.log(I_w_corr)
    log_i174 = np.log(I_174_corr)
    sec_e = 1.0 / np.clip(np.cos(np.radians(emission_angle_deg)), 0.15, 1.0)

    X = np.column_stack([np.ones_like(log_iw), log_i174, sec_e])
    beta, _, _, _ = np.linalg.lstsq(X, log_iw, rcond=None)
    log_pred = X @ beta
    ss_res = float(np.sum((log_iw - log_pred) ** 2))
    ss_tot = float(np.sum((log_iw - np.mean(log_iw)) ** 2))
    r2_cloud = float(1.0 - ss_res / max(ss_tot, 1.0e-12))

    # Ratio removes 1.74 um cloud attenuation and viewing-angle limb darkening
    eps_app = eps_baseline * np.exp(log_iw - log_pred)
    return {
        "eps_app": eps_app,
        "a_intercept": float(beta[0]),
        "alpha_174": float(beta[1]),
        "beta_sec_e": float(beta[2]),
        "r2_cloud_model": r2_cloud,
    }


def make_figure(
    data: Dict[str, np.ndarray],
    units: np.ndarray,
    window_results: Dict[str, Dict[str, object]],
    output_path: Path,
) -> None:
    """Create a 2x2 300 DPI Mueller et al. (2019) vs. Route A + Orbit-FE comparison figure."""
    fig, axes = plt.subplots(2, 2, figsize=(14.8, 11.2), dpi=300)
    fig.patch.set_facecolor("white")
    ax_a, ax_b, ax_c, ax_d = axes[0, 0], axes[0, 1], axes[1, 0], axes[1, 1]

    win_keys = ["1.02um", "1.10um", "1.18um"]
    win_colors = {"1.02um": "#1d4ed8", "1.10um": "#047857", "1.18um": "#b45309"}
    win_labels = {"1.02um": "1.02 µm", "1.10um": "1.10 µm", "1.18um": "1.18 µm"}

    # Panel (a): Apparent emissivity vs. Magellan altitude with linear deps/dz trends
    z_all = data["alt_km"]
    z_grid = np.linspace(float(np.percentile(z_all, 1)), float(np.percentile(z_all, 99)), 100)
    offsets = {"1.02um": 0.0, "1.10um": 0.0, "1.18um": 0.0}
    for wk in win_keys:
        wr = window_results[wk]
        valid = wr["_valid_mask"]
        zv = z_all[valid]
        ev = wr["_eps_app"][valid] + offsets[wk]
        tr = wr["elevation_trend_pooled"]
        ax_a.scatter(zv, ev, s=8, alpha=0.14, color=win_colors[wk], edgecolors="none")
        ax_a.plot(
            z_grid,
            tr["intercept"] + tr["slope_per_km"] * z_grid,
            color=win_colors[wk],
            linewidth=2.3,
            label=(
                f"{win_labels[wk]}: ∂ε/∂z = {tr['slope_per_km']:+.4f} ± {tr['se_slope']:.4f} km⁻¹ "
                f"(r={tr['pearson_r']:+.2f})"
            ),
        )
    ax_a.axvspan(SUPPORT_Z_MIN_KM, SUPPORT_Z_MAX_KM, color="#e2e8f0", alpha=0.55, zorder=0, label="Common support [0.52, 1.84] km")
    ax_a.set_xlim(float(np.percentile(z_all, 0.5)), float(np.percentile(z_all, 99.5)))
    ax_a.set_ylim(0.55, 1.15)
    ax_a.set_xlabel("Magellan Radar Altitude [km]", fontsize=10)
    ax_a.set_ylabel("1.74 µm-Corrected Apparent Emissivity", fontsize=10)
    ax_a.set_title("(a) Empirical Emissivity-vs-Topography Trends (∂ε/∂z)", fontsize=11, fontweight="bold")
    ax_a.grid(True, linestyle=":", linewidth=0.6, alpha=0.65)
    ax_a.legend(fontsize=7.8, loc="lower left", frameon=True, framealpha=0.92)

    # Panel (b): Trend-corrected relative emissivity map (1.02 um) with Ivanov & Head polygons
    wr102 = window_results["1.02um"]
    v102 = wr102["_valid_mask"]
    eps_rel_102 = wr102["_eps_rel"][v102]
    vmin, vmax = np.percentile(eps_rel_102, [5, 95])
    sc = ax_b.scatter(
        data["lon"][v102],
        data["lat"][v102],
        c=eps_rel_102,
        cmap="RdYlBu_r",
        vmin=vmin,
        vmax=vmax,
        s=14,
        alpha=0.82,
        edgecolors="none",
    )
    polys = get_official_geological_polygons()
    for poly in polys["Highland Tesserae"]:
        ax_b.add_patch(
            mpatches.Polygon(poly, closed=True, fill=False, edgecolor="#111827", linewidth=1.8, linestyle="-")
        )
    for poly in polys["Themis Corona / Rift Complex"]:
        ax_b.add_patch(
            mpatches.Polygon(poly, closed=True, fill=False, edgecolor="#7e22ce", linewidth=1.5, linestyle="--")
        )
    cbar = fig.colorbar(sc, ax=ax_b, pad=0.02, fraction=0.046)
    cbar.set_label("Trend-Corrected Relative Emissivity (1.02 µm)", fontsize=9)
    legend_handles = [
        mpatches.Patch(edgecolor="#111827", facecolor="none", linewidth=1.8, label="Highland Tesserae (t)"),
        mpatches.Patch(edgecolor="#7e22ce", facecolor="none", linewidth=1.5, linestyle="--", label="Corona / Rift (c/rz)"),
    ]
    ax_b.legend(handles=legend_handles, fontsize=8, loc="lower left", frameon=True, framealpha=0.9)
    ax_b.set_xlim(180, 345)
    ax_b.set_ylim(-85, -35)
    ax_b.set_yticks([-85, -75, -65, -55, -45, -35])
    ax_b.set_yticklabels(["85°S", "75°S", "65°S", "55°S", "45°S", "35°S"])
    ax_b.set_xlabel("East Longitude [°E]", fontsize=10)
    ax_b.set_ylabel("Latitude [°S]", fontsize=10)
    ax_b.set_title("(b) Mueller-Style 1.02 µm Trend-Corrected Map (10 Cubes)", fontsize=11, fontweight="bold")
    ax_b.grid(True, linestyle=":", linewidth=0.6, alpha=0.55)

    # Panel (c): Trend-corrected relative emissivity distributions by geological unit (common support)
    unit_order = ["Regional Volcanic Plains", "Themis Corona / Rift Complex", "Highland Tesserae"]
    unit_short = ["Plains", "Corona/Rift", "Tesserae"]
    positions = []
    box_data = []
    box_colors = []
    x_ticks = []
    x_labels = []
    for w_idx, wk in enumerate(win_keys):
        wr = window_results[wk]
        v = wr["_valid_mask"]
        supp = v & (data["alt_km"] >= SUPPORT_Z_MIN_KM) & (data["alt_km"] <= SUPPORT_Z_MAX_KM)
        base_x = w_idx * 3.6
        x_ticks.append(base_x + 1.0)
        x_labels.append(win_labels[wk])
        for u_idx, uname in enumerate(unit_order):
            um = supp & (units == uname)
            positions.append(base_x + u_idx * 1.0)
            box_data.append(wr["_eps_rel"][um])
            box_colors.append(["#60a5fa", "#c084fc", "#f97316"][u_idx])

    bp = ax_c.boxplot(
        box_data,
        positions=positions,
        widths=0.72,
        patch_artist=True,
        showfliers=False,
        medianprops={"color": "#111827", "linewidth": 1.6},
    )
    for patch, color in zip(bp["boxes"], box_colors):
        patch.set_facecolor(color)
        patch.set_alpha(0.75)
        patch.set_edgecolor("#1f2937")
    ax_c.axhline(EPS_BASELINE, color="#475569", linestyle="--", linewidth=0.9, alpha=0.75)
    ax_c.set_xticks(x_ticks)
    ax_c.set_xticklabels(x_labels, fontsize=10)
    ax_c.set_ylabel("Trend-Corrected Relative Emissivity", fontsize=10)
    ax_c.set_title("(c) Distributions by Unit (Common Support [0.52, 1.84] km)", fontsize=11, fontweight="bold")
    ax_c.grid(True, axis="y", linestyle=":", linewidth=0.6, alpha=0.65)
    u_handles = [
        mpatches.Patch(facecolor="#60a5fa", alpha=0.75, edgecolor="#1f2937", label="Volcanic Plains"),
        mpatches.Patch(facecolor="#c084fc", alpha=0.75, edgecolor="#1f2937", label="Corona / Rift"),
        mpatches.Patch(facecolor="#f97316", alpha=0.75, edgecolor="#1f2937", label="Highland Tesserae"),
    ]
    ax_c.legend(handles=u_handles, fontsize=8, loc="upper right", frameon=True, framealpha=0.9)

    # Panel (d): Side-by-side forest plot of Plains - Tesserae contrast vs illustrative sigma_c=0.08 scaling
    rows_labels: List[str] = []
    est_vals: List[float] = []
    err_vals: List[float] = []
    row_colors: List[str] = []

    for wk in win_keys:
        c_supp = window_results[wk]["contrast_common_support"]
        rows_labels.append(f"Mueller 2-step {win_labels[wk]} (Pooled)")
        est_vals.append(c_supp["pooled"]["delta_plains_minus_tess"])
        err_vals.append(1.96 * c_supp["pooled"]["se_hac"])
        row_colors.append("#94a3b8")

        rows_labels.append(f"Mueller 2-step {win_labels[wk]} (+Orbit-FE)")
        est_vals.append(c_supp["orbit_fe"]["delta_plains_minus_tess"])
        err_vals.append(1.96 * c_supp["orbit_fe"]["se_hac"])
        row_colors.append("#475569")

        rows_labels.append(f"Mueller Joint {win_labels[wk]} (+Orbit-FE)")
        est_vals.append(c_supp["joint_log_orbit_fe"]["delta_plains_minus_tess"])
        err_vals.append(1.96 * c_supp["joint_log_orbit_fe"]["se_hac"])
        row_colors.append(win_colors[wk])

    rows_labels.append(r"Illustrative $\sigma_c$=0.08 scaling (1.02 µm)")
    est_vals.append(ROUTE_A_FE_REF["delta_corr"])
    err_vals.append(1.96 * ROUTE_A_FE_REF["se_hac"])
    row_colors.append("#dc2626")

    y_pos = np.arange(len(rows_labels))
    ax_d.axvline(0.0, color="#111827", linestyle="--", linewidth=1.0, zorder=1)
    ax_d.axvspan(
        ROUTE_A_FE_REF["ci95"][0],
        ROUTE_A_FE_REF["ci95"][1],
        color="#fee2e2",
        alpha=0.75,
        zorder=0,
        label=r"Illustrative $\sigma_c$=0.08 scaling (+0.0314)",
    )
    ax_d.axvline(ROUTE_A_FE_REF["delta_corr"], color="#dc2626", linestyle=":", linewidth=1.2, zorder=1)

    for yi, ev, er, rc in zip(y_pos, est_vals, err_vals, row_colors):
        ax_d.errorbar(
            ev,
            yi,
            xerr=er,
            fmt="o",
            color=rc,
            markersize=7.5 if rc == "#dc2626" else 6.0,
            capsize=3.5,
            linewidth=2.0 if rc == "#dc2626" else 1.5,
            zorder=3,
        )

    ax_d.set_yticks(y_pos)
    ax_d.set_yticklabels(rows_labels, fontsize=8.0)
    ax_d.set_xlabel("Plains − Tesserae Emissivity Contrast (Δε, 95% Conley HAC CI)", fontsize=10)
    ax_d.set_title(r"(d) Contrast Comparison: Mueller (2019) vs. Illustrative $\sigma_c$=0.08 Scaling", fontsize=10.5, fontweight="bold")
    ax_d.grid(True, axis="x", linestyle=":", linewidth=0.6, alpha=0.65)
    ax_d.legend(fontsize=7.8, loc="lower right", frameon=True, framealpha=0.92)

    fig.suptitle(
        "Mueller et al. (2019) Themis Regio Reproduction Benchmark — 10 VIRTIS-M-IR Cubes (VI0106–VI0117)\n"
        r"1.74 µm Cloud Correction + Topography Detrending vs. Illustrative $\sigma_c$=0.08 Scaling (+0.0314 ± 0.0076)",
        fontsize=12,
        fontweight="bold",
        y=0.985,
    )
    plt.tight_layout(rect=[0.0, 0.0, 1.0, 0.94])
    output_path.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(output_path, dpi=300)
    plt.close(fig)


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Run Mueller et al. (2019) 10-cube Themis Regio reproduction benchmark."
    )
    parser.add_argument("--stride", type=int, default=10, help="Spatial sampling stride on large cubes (default: 10).")
    parser.add_argument(
        "--output-json",
        type=Path,
        default=RUNS_DIR / "mueller2019_benchmark_summary.json",
    )
    parser.add_argument(
        "--output-plot",
        type=Path,
        default=RUNS_DIR / "fig_mueller2019_benchmark.png",
    )
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    t0 = time.perf_counter()
    timestamp_str = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")

    print("=" * 82)
    print("Mueller et al. (2019) Themis Regio 10-Cube Reproduction Benchmark")
    print(f"Timestamp:  {timestamp_str}")
    print(f"Cubes:      {len(ALL_10_CUBES)} VIRTIS-M-IR cubes (VI0106_01–VI0117_01)")
    print(f"Stride:     {args.stride} (halved automatically on 78x64 cubes)")
    print("=" * 82)

    print("\n[1/4] Ingesting 10 VIRTIS-M-IR cubes, subtracting dark-band straylight & sampling Magellan...")
    data = extract_10_cube_spectra(stride=args.stride)
    n_total = len(data["orbit_id"])
    print(f"  Total clean nightside footprints extracted: N = {n_total}")

    print("\n[2/4] Classifying footprints with Ivanov & Head (2011) geological polygons...")
    units, _ = classify_footprints_by_polygon(data["lon"], data["lat"])
    for uname in ["Regional Volcanic Plains", "Themis Corona / Rift Complex", "Highland Tesserae"]:
        cnt = int(np.sum(units == uname))
        supp_cnt = int(
            np.sum(
                (units == uname)
                & (data["alt_km"] >= SUPPORT_Z_MIN_KM)
                & (data["alt_km"] <= SUPPORT_Z_MAX_KM)
            )
        )
        print(f"  {uname:<30}: {cnt:4d} total | {supp_cnt:4d} in common support [{SUPPORT_Z_MIN_KM:.2f}, {SUPPORT_Z_MAX_KM:.2f}] km")

    print("\n[3/4] Fitting 1.74 um cloud corrections, deps/dz trends & Plains-Tesserae contrasts...")
    z_all = data["alt_km"]
    z_ref = float(np.median(z_all))
    window_results: Dict[str, Dict[str, object]] = {}

    for wk in ("1.02um", "1.10um", "1.18um"):
        cloud_fit = compute_mueller_apparent_emissivity(
            I_w_corr=data[f"corr_{wk}"],
            I_174_corr=data["corr_1.74um"],
            emission_angle_deg=data["emission_angle"],
            eps_baseline=EPS_BASELINE,
        )
        eps_app = cloud_fit["eps_app"]
        valid = np.isfinite(eps_app) & (eps_app >= 0.30) & (eps_app <= 1.50)

        zv = z_all[valid]
        ev = eps_app[valid]
        orbs_v = data["orbit_id"][valid]
        lat_v = data["lat"][valid]
        lon_v = data["lon"][valid]
        units_v = units[valid]

        # Pooled linear emissivity-vs-topography fit (deps/dz)
        lr = stats.linregress(zv, ev)
        slope_pool = float(lr.slope)
        intercept_pool = float(lr.intercept)
        se_slope_pool = float(lr.stderr)
        r_pool = float(lr.rvalue)
        p_pool = float(lr.pvalue)

        # Orbit-fixed-effects linear emissivity-vs-topography fit
        uniq_orbs = [o for o in ALL_10_CUBES if np.any(orbs_v == o)]
        D_v = np.column_stack([(orbs_v == o).astype(float) for o in uniq_orbs])
        X_z_fe = np.column_stack([D_v, zv])
        dist_v = haversine_km(lat_v, lon_v)
        beta_z_fe, _, s_res_z_fe, se_ols_z_fe, se_hac_z_fe = fit_conley_hac_fast(X_z_fe, ev, dist_v)
        slope_fe = float(beta_z_fe[-1])
        se_slope_fe_hac = float(se_hac_z_fe[-1])

        # Trend-corrected relative emissivity (Mueller-style)
        eps_rel = eps_app - slope_pool * (z_all - z_ref)

        # Contrast evaluation: common support ([0.52, 1.84] km) AND full sample
        contrasts: Dict[str, Dict[str, object]] = {}
        for scope_name, mask_scope in [
            (
                "contrast_common_support",
                valid
                & (z_all >= SUPPORT_Z_MIN_KM)
                & (z_all <= SUPPORT_Z_MAX_KM)
                & np.isin(units, ["Regional Volcanic Plains", "Highland Tesserae"]),
            ),
            (
                "contrast_full_sample",
                valid & np.isin(units, ["Regional Volcanic Plains", "Highland Tesserae"]),
            ),
        ]:
            y_s = eps_rel[mask_scope]
            G_s = (units[mask_scope] == "Regional Volcanic Plains").astype(float)
            o_s = data["orbit_id"][mask_scope]
            dist_s = haversine_km(data["lat"][mask_scope], data["lon"][mask_scope])
            n_pl = int(np.sum(G_s == 1.0))
            n_ts = int(np.sum(G_s == 0.0))

            # Pooled OLS + Conley HAC
            X_p = np.column_stack([np.ones(len(y_s)), G_s])
            b_p, _, s_p, se_o_p, se_h_p = fit_conley_hac_fast(X_p, y_s, dist_s)
            d_p = float(b_p[1])
            se_h_dp = float(se_h_p[1])

            # Orbit-Fixed-Effects + Conley HAC (2-step detrended apparent emissivity)
            u_orbs = [o for o in ALL_10_CUBES if np.any(o_s == o)]
            D_s = np.column_stack([(o_s == o).astype(float) for o in u_orbs])
            X_f = np.column_stack([D_s, G_s])
            b_f, _, s_f, se_o_f, se_h_f = fit_conley_hac_fast(X_f, y_s, dist_s)
            d_f = float(b_f[-1])
            se_h_df = float(se_h_f[-1])

            # Joint log-radiance Orbit-FE regression (avoids 2-step omitted-variable bias):
            # log(I_w^corr) = alpha_k + alpha_1.74 * log(I_1.74^corr) + beta_e * sec(e) + beta_z * z + beta_G * G
            log_iw_s = np.log(data[f"corr_{wk}"][mask_scope])
            log_i174_s = np.log(data["corr_1.74um"][mask_scope])
            sec_e_s = 1.0 / np.clip(np.cos(np.radians(data["emission_angle"][mask_scope])), 0.15, 1.0)
            z_s = z_all[mask_scope]
            X_j = np.column_stack([D_s, log_i174_s, sec_e_s, z_s, G_s])
            b_j, _, s_j, se_o_j, se_h_j = fit_conley_hac_fast(X_j, log_iw_s, dist_s)
            d_j = float(EPS_BASELINE * b_j[-1])
            se_o_dj = float(EPS_BASELINE * se_o_j[-1])
            se_h_dj = float(EPS_BASELINE * se_h_j[-1])

            mw_u, mw_p = stats.mannwhitneyu(y_s[G_s == 1.0], y_s[G_s == 0.0], alternative="two-sided")

            contrasts[scope_name] = {
                "n_total": int(len(y_s)),
                "n_plains": n_pl,
                "n_tesserae": n_ts,
                "n_orbits_present": len(u_orbs),
                "mann_whitney_p": float(mw_p),
                "pooled": {
                    "delta_plains_minus_tess": d_p,
                    "se_ols": float(se_o_p[1]),
                    "se_hac": se_h_dp,
                    "ci95_hac": [float(d_p - 1.96 * se_h_dp), float(d_p + 1.96 * se_h_dp)],
                    "p_hac": float(2.0 * stats.norm.sf(abs(d_p / se_h_dp))),
                    "s_res": s_p,
                },
                "orbit_fe": {
                    "delta_plains_minus_tess": d_f,
                    "se_ols": float(se_o_f[-1]),
                    "se_hac": se_h_df,
                    "ci95_hac": [float(d_f - 1.96 * se_h_df), float(d_f + 1.96 * se_h_df)],
                    "p_hac": float(2.0 * stats.norm.sf(abs(d_f / se_h_df))),
                    "s_res": s_f,
                    "s_res_reduction_pct": float(100.0 * (s_p - s_f) / max(s_p, 1.0e-12)),
                },
                "joint_log_orbit_fe": {
                    "delta_plains_minus_tess": d_j,
                    "se_ols": se_o_dj,
                    "se_hac": se_h_dj,
                    "ci95_hac": [float(d_j - 1.96 * se_h_dj), float(d_j + 1.96 * se_h_dj)],
                    "p_hac": float(2.0 * stats.norm.sf(abs(d_j / se_h_dj))),
                    "alpha_log_1_74um": float(b_j[-4]),
                    "beta_sec_emission": float(b_j[-3]),
                    "beta_z_per_km": float(b_j[-2]),
                    "beta_G_log": float(b_j[-1]),
                    "s_res_log": s_j,
                },
            }

        window_results[wk] = {
            "n_valid": int(np.sum(valid)),
            "n_dropped_outliers": int(np.sum(~valid)),
            "cloud_correction_model": {
                "a_intercept": cloud_fit["a_intercept"],
                "alpha_log_1_74um": cloud_fit["alpha_174"],
                "beta_sec_emission": cloud_fit["beta_sec_e"],
                "r2_log_radiance": cloud_fit["r2_cloud_model"],
            },
            "elevation_trend_pooled": {
                "slope_per_km": slope_pool,
                "se_slope": se_slope_pool,
                "intercept": intercept_pool,
                "pearson_r": r_pool,
                "r_squared": float(r_pool**2),
                "p_value": p_pool,
            },
            "elevation_trend_orbit_fe": {
                "slope_per_km": slope_fe,
                "se_hac": se_slope_fe_hac,
                "s_res": s_res_z_fe,
            },
            "z_reference_km": z_ref,
            "unit_medians_trend_corrected": {
                uname: float(np.median(eps_rel[valid & (units == uname)]))
                for uname in ["Regional Volcanic Plains", "Themis Corona / Rift Complex", "Highland Tesserae"]
            },
            "contrast_common_support": contrasts["contrast_common_support"],
            "contrast_full_sample": contrasts["contrast_full_sample"],
            # Internal arrays stripped before JSON serialization
            "_valid_mask": valid,
            "_eps_app": eps_app,
            "_eps_rel": eps_rel,
        }

        cs = contrasts["contrast_common_support"]
        print(
            f"\n  [{wk}] N_valid={int(np.sum(valid))}, R2_cloud={cloud_fit['r2_cloud_model']:.3f}, "
            f"alpha_1.74={cloud_fit['alpha_174']:.3f}"
        )
        print(
            f"    deps/dz (pooled):   {slope_pool:+.5f} ± {se_slope_pool:.5f} km^-1 "
            f"(r={r_pool:+.3f}, p={p_pool:.2e})"
        )
        print(
            f"    deps/dz (Orbit-FE): {slope_fe:+.5f} ± {se_slope_fe_hac:.5f} km^-1 (HAC)"
        )
        print(
            f"    Common-support contrast (N={cs['n_total']}, P={cs['n_plains']}, T={cs['n_tesserae']}):"
        )
        print(
            f"      2-step Pooled:   {cs['pooled']['delta_plains_minus_tess']:+.4f} ± {cs['pooled']['se_hac']:.4f} "
            f"(95% CI [{cs['pooled']['ci95_hac'][0]:+.4f}, {cs['pooled']['ci95_hac'][1]:+.4f}], s_res={cs['pooled']['s_res']:.4f})"
        )
        print(
            f"      2-step Orbit-FE: {cs['orbit_fe']['delta_plains_minus_tess']:+.4f} ± {cs['orbit_fe']['se_hac']:.4f} "
            f"(95% CI [{cs['orbit_fe']['ci95_hac'][0]:+.4f}, {cs['orbit_fe']['ci95_hac'][1]:+.4f}], s_res={cs['orbit_fe']['s_res']:.4f}, "
            f"reduction={cs['orbit_fe']['s_res_reduction_pct']:.1f}%)"
        )
        print(
            f"      Joint Orbit-FE:  {cs['joint_log_orbit_fe']['delta_plains_minus_tess']:+.4f} ± {cs['joint_log_orbit_fe']['se_hac']:.4f} "
            f"(95% CI [{cs['joint_log_orbit_fe']['ci95_hac'][0]:+.4f}, {cs['joint_log_orbit_fe']['ci95_hac'][1]:+.4f}], "
            f"alpha_1.74={cs['joint_log_orbit_fe']['alpha_log_1_74um']:+.3f}, beta_z={cs['joint_log_orbit_fe']['beta_z_per_km']:+.3f}/km)"
        )

    print(f"\n  [Reference] {ROUTE_A_FE_REF['label']}: {ROUTE_A_FE_REF['delta_corr']:+.4f} ± {ROUTE_A_FE_REF['se_hac']:.4f} "
          f"(95% CI [{ROUTE_A_FE_REF['ci95'][0]:+.4f}, {ROUTE_A_FE_REF['ci95'][1]:+.4f}])")

    print("\n[4/4] Generating comparison figure and saving JSON summary...")
    make_figure(data, units, window_results, args.output_plot)

    # Strip numpy internal arrays for JSON
    clean_windows = {
        wk: {k: v for k, v in wr.items() if not k.startswith("_")}
        for wk, wr in window_results.items()
    }
    orbit_counts = {
        cid: int(np.sum(data["orbit_id"] == cid)) for cid in ALL_10_CUBES
    }
    summary = {
        "benchmark": "Mueller et al. (2019) Themis Regio 10-Cube Reproduction Benchmark",
        "timestamp": timestamp_str,
        "dataset": {
            "cubes": ALL_10_CUBES,
            "n_cubes": len(ALL_10_CUBES),
            "n_footprints_total": n_total,
            "orbit_counts": orbit_counts,
            "stride": args.stride,
            "lat_bounds_deg": [-85.0, -35.0],
            "lon_bounds_deg": [180.0, 345.0],
            "common_elevation_support_km": [SUPPORT_Z_MIN_KM, SUPPORT_Z_MAX_KM],
            "magellan_raster": str(MAGELLAN_TIF.relative_to(REPO_ROOT)),
        },
        "method": {
            "straylight_subtraction": "Per-pixel dark-band median subtraction (1.05, 1.22, 1.36, 1.88 um) with non-negative clamp",
            "cloud_correction": "log(I_w^corr) = a + alpha * log(I_1.74^corr) + beta * sec(e)",
            "baseline_emissivity": EPS_BASELINE,
            "geological_classification": "Ivanov & Head (2011) polygons (experiments/scripts/run_t450_geopolygons.py)",
            "spatial_hac_kernel_km": BLUR_SCALE_KM,
        },
        "windows": clean_windows,
        "route_a_orbit_fe_reference": ROUTE_A_FE_REF,
        "runtime_seconds": float(time.perf_counter() - t0),
    }

    args.output_json.parent.mkdir(parents=True, exist_ok=True)
    with open(args.output_json, "w") as f:
        json.dump(summary, f, indent=2)

    print(f"Saved JSON: {args.output_json}")
    print(f"Saved Plot: {args.output_plot}")
    print(f"Total runtime: {time.perf_counter() - t0:.2f} s")
    print("=" * 82)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
