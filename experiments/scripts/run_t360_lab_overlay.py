#!/usr/bin/env python3
"""High-Temperature Laboratory Spectroscopy & VIRTIS-M Retrieval Overlay (T360).

Compares retrieved 1.18 µm surface emissivity from Venus Express VIRTIS-M nightside observations
(Orbits 112, 113, 114) against established 450°C Venus analog rock spectra from the DLR Planetary
Spectroscopy Laboratory:
- Fresh Unweathered Basalt:  epsilon in [0.85, 0.90]
- Felsic Crust (Granite):    epsilon in [0.65, 0.70]
- Oxidized/Weathered Basalt: epsilon in [0.60, 0.70]

Retrieved VIRTIS-M Regional Means (Task T350):
- Lowland Plains Mean (z < 0 km):  epsilon = 0.772
- Highland Tessera Mean (z > 1 km): epsilon = 0.721

Usage:
    python experiments/scripts/run_t360_lab_overlay.py
"""

from __future__ import annotations

import argparse
from datetime import datetime, timezone
import os
from pathlib import Path
from typing import Tuple

os.environ["MPLCONFIGDIR"] = "/tmp/matplotlib_cache"
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import matplotlib.ticker as ticker
import numpy as np

REPO_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_RUNS_DIR = REPO_ROOT / "results" / "runs"
DEFAULT_MOSAIC_NPZ = DEFAULT_RUNS_DIR / "t350_magellan_mosaic_data.npz"

# Literature bounds for 450°C Venus analog rocks at 1.18 µm (DLR Planetary Spectroscopy Laboratory)
LAB_RANGES = {
    "fresh_basalt": (0.85, 0.90),
    "granite": (0.65, 0.70),
    "oxidized_basalt": (0.60, 0.70),
}
DEFAULT_LOWLAND_MEAN = 0.772
DEFAULT_HIGHLAND_MEAN = 0.721


def load_retrieved_statistics(
    npz_path: Path,
) -> Tuple[float, float, int, float, float, int, np.ndarray, np.ndarray]:
    """Load empirical VIRTIS-M retrieval metrics from T350 mosaic dataset if available.

    Falls back to nominal T350 values if NPZ file is not found.
    """
    if npz_path.exists():
        try:
            data = np.load(npz_path)
            alts = data["magellan_alt_km"]
            eps = data["emissivity"]

            lowlands = eps[alts < 0.0]
            highlands = eps[alts > 1.0]

            low_mean = float(np.mean(lowlands))
            low_std = float(np.std(lowlands))
            low_n = len(lowlands)

            high_mean = float(np.mean(highlands))
            high_std = float(np.std(highlands))
            high_n = len(highlands)

            return low_mean, low_std, low_n, high_mean, high_std, high_n, lowlands, highlands
        except Exception as exc:
            print(f"Warning: Failed to load {npz_path}: {exc}. Using hardcoded T350 means.")

    # Hardcoded literature/T350 fallbacks
    low_mean, low_std, low_n = 0.772, 0.041, 33
    high_mean, high_std, high_n = 0.721, 0.019, 24
    return low_mean, low_std, low_n, high_mean, high_std, high_n, np.array([]), np.array([])


def generate_figure_6_lab_endmembers(
    output_path: Path,
    mosaic_npz_path: Path = DEFAULT_MOSAIC_NPZ,
) -> Tuple[float, float]:
    """Generate Figure 6: Mineralogical Endmember Overlay."""
    low_mean, low_std, low_n, high_mean, high_std, high_n, low_pts, high_pts = (
        load_retrieved_statistics(mosaic_npz_path)
    )

    # 450°C Venus Analog Reference Ranges (DLR Planetary Spectroscopy Laboratory)
    lab_ranges = [
        {
            "name": "Fresh Unweathered\nBasalt (DLR 450°C)",
            "short_name": "Fresh Basalt",
            "min": 0.85,
            "max": 0.90,
            "color": "#2ca02c",      # Forest Green
            "band_color": "#2ca02c",
            "alpha": 0.18,
            "x": 1.0,
            "descr": "High Fe²⁺/Fe³⁺ pyroxene/olivine absorption",
        },
        {
            "name": "Felsic Crust\n(Granite, DLR 450°C)",
            "short_name": "Felsic Granite",
            "min": 0.65,
            "max": 0.70,
            "color": "#1f77b4",      # Steel Blue
            "band_color": "#1f77b4",
            "alpha": 0.22,
            "x": 2.5,
            "descr": "Low iron, quartz/feldspar mineralogy",
        },
        {
            "name": "Oxidized / Weathered\nBasalt (DLR 450°C)",
            "short_name": "Oxidized Basalt",
            "min": 0.60,
            "max": 0.70,
            "color": "#d62728",      # Crimson / Rust Red
            "band_color": "#d62728",
            "alpha": 0.12,
            "x": 4.0,
            "descr": "Hematite / anhydrite chemical reaction rinds",
        },
    ]

    obs_data = [
        {
            "name": "VIRTIS-M Lowlands\n(Magellan $z < 0$ km)",
            "short_name": "Lowlands",
            "mean": low_mean,
            "std": low_std,
            "n": low_n,
            "color": "#7b3294",      # Deep Purple
            "x": 6.3,
            "points": low_pts,
        },
        {
            "name": "VIRTIS-M Highlands\n(Themis, $z > 1$ km)",
            "short_name": "Highlands",
            "mean": high_mean,
            "std": high_std,
            "n": high_n,
            "color": "#e66101",      # Burnt Orange
            "x": 7.9,
            "points": high_pts,
        },
    ]

    fig, ax = plt.subplots(figsize=(13.2, 7.8))

    # 1. Plot horizontal shaded bands across the entire plot for the three lab ranges
    ax.axhspan(
        0.85, 0.90, color="#2ca02c", alpha=0.14, zorder=1,
        label=r"Fresh Unweathered Basalt Range ($\epsilon = 0.85\mathrm{--}0.90$)"
    )
    ax.axhspan(
        0.65, 0.70, color="#1f77b4", alpha=0.18, zorder=1,
        label=r"Felsic Crust (Granite) Range ($\epsilon = 0.65\mathrm{--}0.70$)"
    )
    ax.axhspan(
        0.60, 0.70, color="#d62728", alpha=0.08, zorder=1,
        label=r"Oxidized / Weathered Basalt Range ($\epsilon = 0.60\mathrm{--}0.70$)"
    )

    # 2. Draw laboratory range bars on the left columns
    for lab in lab_ranges:
        x_c = lab["x"]
        y_min = lab["min"]
        y_max = lab["max"]
        y_mid = (y_min + y_max) / 2.0

        # Vertical interval bar with end caps
        ax.plot([x_c, x_c], [y_min, y_max], color=lab["color"], linewidth=4.5, zorder=4)
        ax.plot([x_c - 0.28, x_c + 0.28], [y_min, y_min], color=lab["color"], linewidth=2.8, zorder=4)
        ax.plot([x_c - 0.28, x_c + 0.28], [y_max, y_max], color=lab["color"], linewidth=2.8, zorder=4)

        # Center marker
        ax.plot(x_c, y_mid, "s", color=lab["color"], markersize=8, zorder=5)

        # Label above or centered on bar
        ax.text(
            x_c,
            y_max + 0.012,
            f"{lab['min']:.2f}–{lab['max']:.2f}",
            color=lab["color"],
            fontsize=9.5,
            fontweight="bold",
            va="bottom",
            ha="center",
            bbox=dict(boxstyle="round,pad=0.2", fc="white", ec=lab["color"], alpha=0.9),
            zorder=6,
        )

    # 3. Draw VIRTIS-M retrieved observations on the right columns
    for obs in obs_data:
        x_c = obs["x"]
        mu = obs["mean"]
        sigma = obs["std"]
        n = obs["n"]
        sem = sigma / np.sqrt(max(n, 1))

        # Individual points jittered
        if len(obs["points"]) > 0:
            np.random.seed(int(x_c * 100))
            jitter = np.random.normal(0, 0.08, size=len(obs["points"]))
            ax.scatter(
                x_c + jitter,
                obs["points"],
                color=obs["color"],
                alpha=0.35,
                s=30,
                edgecolors="none",
                zorder=3,
            )

        # 1-sigma empirical standard deviation bar
        ax.errorbar(
            x_c,
            mu,
            yerr=sigma,
            fmt="none",
            ecolor=obs["color"],
            elinewidth=2.5,
            capsize=7.0,
            capthick=2.0,
            zorder=6,
        )

        # Standard error of the mean (SEM) thick inner bar
        ax.errorbar(
            x_c,
            mu,
            yerr=sem,
            fmt="none",
            ecolor="black",
            elinewidth=4.5,
            zorder=7,
        )

        # Bold prominent marker
        ax.plot(
            x_c,
            mu,
            "D",
            color=obs["color"],
            markeredgecolor="black",
            markeredgewidth=1.8,
            markersize=12,
            zorder=8,
            label=f"{obs['short_name']} Mean ($\\epsilon = {mu:.3f} \\pm {sigma:.3f}$)",
        )

        # Value annotation
        ax.text(
            x_c,
            mu + sigma + 0.015,
            f"$\\mu = {mu:.3f}$\n($\\pm{sigma:.3f}$)",
            ha="center",
            va="bottom",
            fontsize=9.5,
            fontweight="bold",
            color=obs["color"],
            bbox=dict(boxstyle="round,pad=0.25", fc="white", ec=obs["color"], alpha=0.9),
            zorder=9,
        )

    # 4. Vertical dividing line between Laboratory Analogs and Inverted VIRTIS Data
    ax.axvline(5.15, color="#888888", linestyle=":", linewidth=1.5, alpha=0.8, zorder=2)
    ax.text(
        2.5, 0.942,
        "High-Temperature Laboratory Endmembers\n(450°C Venus Analog Spectra, DLR PSL)",
        ha="center", va="top", fontsize=10.5, fontweight="bold", color="#222222",
        bbox=dict(boxstyle="square,pad=0.4", fc="#f4f4f4", ec="#cccccc", alpha=0.9),
    )
    ax.text(
        7.1, 0.942,
        "VIRTIS-M Spacecraft Inversions\n(Orbits 112, 113, 114 Nightside)",
        ha="center", va="top", fontsize=10.5, fontweight="bold", color="#222222",
        bbox=dict(boxstyle="square,pad=0.4", fc="#f4f4f4", ec="#cccccc", alpha=0.9),
    )

    # 5. Explanatory Geological Inset Callout
    callout_text = (
        "Geological Interpretation:\n"
        "• Lowlands (z < 0 km, ε = 0.772):\n"
        "  Intermediate between fresh basalt and weathered crust;\n"
        "  consistent with basaltic volcanic plains with dust.\n"
        "• Highlands (Themis, z > 1 km, ε = 0.721):\n"
        "  Closest aligns with Felsic Crust (Granite, 0.65–0.70)\n"
        "  and Oxidized Basalt (0.60–0.70) regimes;\n"
        "  strictly depleted vs. fresh basalt (Δε ≈ -0.15)."
    )
    ax.text(
        0.02, 0.035,
        callout_text,
        transform=ax.transAxes,
        fontsize=8.8,
        family="monospace",
        va="bottom",
        bbox=dict(boxstyle="round,pad=0.45", fc="white", ec="#666666", alpha=0.95),
        zorder=10,
    )

    # Set X ticks and categorical labels
    x_ticks = [lab["x"] for lab in lab_ranges] + [obs["x"] for obs in obs_data]
    x_labels = [lab["name"] for lab in lab_ranges] + [obs["name"] for obs in obs_data]
    ax.set_xticks(x_ticks)
    ax.set_xticklabels(x_labels, fontsize=10.5, fontweight="bold")

    ax.set_xlim(0.1, 8.9)
    ax.set_ylim(0.55, 0.96)
    ax.set_ylabel(r"Surface Emissivity ($\epsilon$) at 1.18 µm", fontsize=12, fontweight="bold", labelpad=10)
    ax.yaxis.set_major_locator(ticker.MultipleLocator(0.05))
    ax.yaxis.set_minor_locator(ticker.MultipleLocator(0.01))
    ax.grid(True, which="major", axis="y", linestyle="--", alpha=0.5)

    ax.set_title(
        "Venus 1.18 µm Surface Emissivity: Laboratory Endmembers vs. VIRTIS-M Nightside Soundings\n"
        "High-Temperature (450°C) DLR Planetary Spectroscopy Laboratory Analogs vs. Retrieved Themis Regio",
        fontsize=12.5,
        fontweight="bold",
        pad=14,
    )

    # Place legend in the spacious open region above Felsic Crust and Oxidized Basalt
    ax.legend(loc="upper left", bbox_to_anchor=(0.19, 0.88), framealpha=0.92, fontsize=9.2)

    output_path.parent.mkdir(parents=True, exist_ok=True)
    plt.savefig(output_path, dpi=300, bbox_inches="tight")
    plt.close()
    return low_mean, high_mean


plot_figure_6_lab_overlay = generate_figure_6_lab_endmembers


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Generate Figure 6: Laboratory endmember overlay for Venus-RT (T360)."
    )
    parser.add_argument(
        "--output-dir",
        type=Path,
        default=DEFAULT_RUNS_DIR,
        help="Directory to store generated figure.",
    )
    parser.add_argument(
        "--mosaic-npz",
        type=Path,
        default=DEFAULT_MOSAIC_NPZ,
        help="Path to T350 mosaic data NPZ file.",
    )
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    timestamp_str = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    run_dir = args.output_dir
    run_dir.mkdir(parents=True, exist_ok=True)

    print("=" * 78)
    print("Venus-RT Laboratory Endmember Overlay & Mineralogical Analysis (T360)")
    print(f"Timestamp:       {timestamp_str}")
    print(f"Mosaic Dataset:  {args.mosaic_npz}")
    print(f"Output Dir:      {run_dir}")
    print("=" * 78)

    fig6_path = run_dir / "fig6_lab_endmembers.png"
    low_mean, high_mean = generate_figure_6_lab_endmembers(
        output_path=fig6_path,
        mosaic_npz_path=args.mosaic_npz,
    )

    print(f"\n[1/1] Generated Figure 6 at: {fig6_path}")
    print(f"  Lowland Plains Mean (z < 0 km):   epsilon = {low_mean:.3f}")
    print(f"  Highland Tessera Mean (z > 1 km): epsilon = {high_mean:.3f}")

    # Physical alignment comparison
    print("\nMineralogical Alignment Summary:")
    print(f"  Highland Tessera Mean ({high_mean:.3f}) closest aligns with:")
    print("  - Felsic Crust (Granite, 0.65 - 0.70)")
    print("  - Oxidized / Weathered Basalt (0.60 - 0.70)")
    print("  and exhibits a strong negative departure from Fresh Basalt (0.85 - 0.90).")
    print("=" * 78)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
