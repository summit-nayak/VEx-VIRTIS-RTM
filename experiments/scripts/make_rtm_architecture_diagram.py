#!/usr/bin/env python3
"""Generate publication-grade vector schematic of the Venus nightside RTM and retrieval pipeline.

Outputs:
  - manuscript/figures/fig_rtm_architecture.png (300 DPI)
  - manuscript/figures/fig_rtm_architecture.pdf
"""

from __future__ import annotations

import os
from pathlib import Path

os.environ.setdefault("MPLCONFIGDIR", "/tmp/matplotlib_cache")

import matplotlib

matplotlib.use("Agg")
import matplotlib.patches as mpatches
from matplotlib.patches import FancyArrowPatch, FancyBboxPatch, Polygon, Rectangle
import matplotlib.pyplot as plt
import numpy as np

REPO_ROOT = Path(__file__).resolve().parents[2]
FIGS_DIR = REPO_ROOT / "manuscript" / "figures"


def _box(ax, x, y, w, h, fc, ec, lw=1.2, radius=0.015, z=2, ls="-"):
    p = FancyBboxPatch(
        (x, y),
        w,
        h,
        boxstyle=f"round,pad=0.004,rounding_size={radius}",
        facecolor=fc,
        edgecolor=ec,
        linewidth=lw,
        linestyle=ls,
        zorder=z,
    )
    ax.add_patch(p)
    return p


def _arrow(ax, x0, y0, x1, y1, color="#1e293b", lw=1.4, style="-|>", ms=11, z=5, rad=0.0, ls="-"):
    arr = FancyArrowPatch(
        (x0, y0),
        (x1, y1),
        arrowstyle=style,
        mutation_scale=ms,
        linewidth=lw,
        linestyle=ls,
        color=color,
        connectionstyle=f"arc3,rad={rad}",
        zorder=z,
    )
    ax.add_patch(arr)
    return arr


def build_diagram() -> None:
    FIGS_DIR.mkdir(parents=True, exist_ok=True)

    plt.rcParams.update({
        "font.family": "DejaVu Sans",
        "axes.facecolor": "white",
        "figure.facecolor": "white",
        "savefig.facecolor": "white",
    })

    fig, (ax_a, ax_b) = plt.subplots(
        1, 2, figsize=(13.6, 6.7), dpi=300, gridspec_kw={"width_ratios": [1.02, 1.18]}
    )

    for ax in (ax_a, ax_b):
        ax.set_xlim(0, 1)
        ax.set_ylim(0, 1)
        ax.axis("off")

    # =========================================================================
    # PANEL (a): Plane-Parallel Venus Column (0 - 100 km)
    # =========================================================================
    ax_a.text(
        0.50, 0.968,
        r"(a) Plane-Parallel Venus Column (0–100 km, $\Delta\tau_{\max} \leq 0.30$)",
        ha="center", va="center", fontsize=11.0, fontweight="bold", color="#0f172a",
    )

    # Column geometry
    cx, cw = 0.22, 0.44
    y_bot, y_top = 0.14, 0.81
    z_to_y = lambda z: y_bot + (z / 100.0) * (y_top - y_bot)

    # Background atmosphere gradient (warm deep CO2 to cool upper mesosphere)
    grad = np.linspace(0.0, 1.0, 256).reshape(-1, 1)
    cmap_atm = matplotlib.colors.LinearSegmentedColormap.from_list(
        "venus_atm", ["#fed7aa", "#fef3c7", "#e0f2fe", "#dbeafe"]
    )
    ax_a.imshow(
        grad, aspect="auto", origin="lower", cmap=cmap_atm,
        extent=(cx, cx + cw, y_bot, y_top), zorder=1, alpha=0.88,
    )

    # Horizontal subtle layer gridlines (100 layers -> show representative strata)
    for z in np.linspace(10, 90, 9):
        ax_a.plot([cx, cx + cw], [z_to_y(z), z_to_y(z)], color="#94a3b8", lw=0.45, ls=":", zorder=2)

    # Stratified H2SO4 cloud decks (47.5 - 70 km)
    cloud_bands = [
        (47.5, 50.5, "#64748b", 0.55, "Lower cloud (Modes 1, 2, 2′, 3)"),
        (50.5, 56.5, "#475569", 0.62, "Middle cloud (Modes 1, 2′, 3)"),
        (56.5, 70.0, "#94a3b8", 0.48, "Upper cloud (Modes 1, 2)"),
    ]
    for z0, z1, col, al, lbl in cloud_bands:
        rect = Rectangle(
            (cx, z_to_y(z0)), cw, z_to_y(z1) - z_to_y(z0),
            facecolor=col, edgecolor="#334155", linewidth=0.8, alpha=al, zorder=2.5,
        )
        ax_a.add_patch(rect)
        # Compact centered label inside or to the right
        ym = 0.5 * (z_to_y(z0) + z_to_y(z1))
        ax_a.annotate(
            lbl,
            xy=(cx + cw, ym),
            xytext=(cx + cw + 0.03, ym + (0.015 if z0 == 56.5 else (0.0 if z0 == 50.5 else -0.022))),
            fontsize=6.9, color="#1e293b", va="center", ha="left",
            arrowprops=dict(arrowstyle="-", color="#64748b", lw=0.7),
            zorder=6,
        )

    # CO2 continuum / lower atmosphere annotation (above arrows in zorder so text is clean & crisp)
    ax_a.text(
        cx + 0.5 * cw, z_to_y(23.5),
        "Deep CO₂ Continuum\n& Thermal Emission\n(Bézard et al., 2011;\nFedorova et al., 2015)",
        ha="center", va="center", fontsize=6.9, color="#7c2d12", fontweight="bold",
        bbox=dict(boxstyle="round,pad=0.28", fc="#fff7ed", ec="#fdba74", lw=0.9, alpha=0.98),
        zorder=7,
    )

    # Column outer frame
    ax_a.add_patch(Rectangle((cx, y_bot), cw, y_top - y_bot, fill=False, ec="#0f172a", lw=1.4, zorder=4))

    # Altitude axis ticks on left
    for z in (0, 20, 47.5, 70, 100):
        yz = z_to_y(z)
        ax_a.plot([cx - 0.016, cx], [yz, yz], color="#0f172a", lw=1.0, zorder=5)
        ax_a.text(cx - 0.025, yz, f"{z:g} km", ha="right", va="center", fontsize=7.4, color="#0f172a")
    ax_a.text(0.055, 0.48, "Altitude $z$ (100 layers)", rotation=90, ha="center", va="center", fontsize=8.3, color="#334155")

    # Surface slab (Lambertian)
    surf_h = 0.048
    ax_a.add_patch(Rectangle((cx - 0.015, y_bot - surf_h), cw + 0.03, surf_h, fc="#78350f", ec="#451a03", lw=1.2, zorder=4))
    ax_a.text(
        cx + 0.5 * cw, y_bot - 0.5 * surf_h,
        r"Lambertian Surface: $T_{\mathrm{surf}}$, $\epsilon_\lambda$, $z_s$ (Magellan)",
        ha="center", va="center", fontsize=6.9, color="white", fontweight="bold", zorder=5,
    )
    ax_a.text(
        cx + 0.5 * cw, y_bot - surf_h - 0.033,
        r"$I^+(0, +\mu_j) = \epsilon_\lambda B_\lambda(T_{\mathrm{surf}}) + 2(1-\epsilon_\lambda)\sum_k w_k \mu_k I^-(0, -\mu_k)$",
        ha="center", va="center", fontsize=6.5, color="#334155",
    )

    # Discrete-ordinate upward/downward streams inside upper/middle atmosphere
    # Upward (+mu_j) streams (routed along left side of column so CO2 box stays clean)
    _arrow(ax_a, cx + 0.075, y_bot + 0.008, cx + 0.145, y_top + 0.058, color="#dc2626", lw=1.6, ms=10, z=4.5)
    _arrow(ax_a, cx + 0.165, y_bot + 0.008, cx + 0.215, y_top + 0.068, color="#b91c1c", lw=1.9, ms=11, z=4.5)
    # Downward (-mu_j) diffuse / cold-space BC
    _arrow(ax_a, cx + 0.34, y_top + 0.058, cx + 0.30, z_to_y(66.0), color="#2563eb", lw=1.5, ms=10, z=4.5)
    _arrow(ax_a, cx + 0.38, z_to_y(54.0), cx + 0.33, z_to_y(30.0), color="#2563eb", lw=1.3, ms=9, ls="--", z=4.5)
    ax_a.text(cx + 0.32, z_to_y(79.0), r"$I^\downarrow(\tau\!=\!0)=0$", fontsize=6.9, color="#1d4ed8", ha="left", va="center", fontweight="bold")
    ax_a.text(cx + 0.19, y_top + 0.078, r"$I_{\mathrm{TOA}}(1.02\text{–}1.74\;\mu\mathrm{m})$", fontsize=7.8, color="#b91c1c", ha="center", va="bottom", fontweight="bold")
    ax_a.text(cx + 0.032, z_to_y(85.0), r"$+\mu_j$", fontsize=7.3, color="#b91c1c", fontweight="bold")
    ax_a.text(cx + 0.285, z_to_y(85.0), r"$-\mu_j$", fontsize=7.3, color="#1d4ed8", fontweight="bold")
    ax_a.text(cx + 0.015, z_to_y(96.5), r"$m=0$ azimuthal mode" + "\n" + r"$n_{g1}\in\{4,8,12,16\}$", fontsize=6.4, color="#334155", va="top", bbox=dict(boxstyle="round,pad=0.15", fc="#dbeafe", ec="none", alpha=0.92), zorder=7)

    # Right-side callout for Mie + VIRA
    _box(ax_a, cx + cw + 0.025, z_to_y(6.0), 0.295, 0.19, "#f8fafc", "#cbd5e1", lw=0.9, radius=0.012)
    ax_a.text(
        cx + cw + 0.04, z_to_y(15.5),
        "Atmospheric & Cloud Inputs\n"
        "• VIRA-1985 $T(z), P(z)$\n"
        "• 75% H₂SO₄ Mie LUTs\n"
        "• Operational 3-mode $s_0=0.3254$\n"
        "• Sub-layered $\\Delta\\tau \\leq 0.30$",
        fontsize=6.5, color="#1e293b", va="center", ha="left", linespacing=1.42,
    )

    # Panel (a) bounding divider
    ax_a.plot([0.995, 0.995], [0.04, 0.94], color="#e2e8f0", lw=1.2)

    # =========================================================================
    # PANEL (b): Sparse Direct LU Block Structure & Validation/Inference Loop
    # =========================================================================
    ax_b.text(
        0.50, 0.968,
        "(b) Sparse Direct LU Structure & Synthetic Validation Pipeline",
        ha="center", va="center", fontsize=11.0, fontweight="bold", color="#0f172a",
    )

    # --- Top row: Sparse block matrix A x = b ---
    mx, my, ms_sz = 0.055, 0.565, 0.255
    _box(ax_b, 0.03, 0.515, 0.935, 0.41, "#f8fafc", "#cbd5e1", lw=1.0, radius=0.018, z=1)
    ax_b.text(0.50, 0.900, r"Discretized Fixed-Point Linear System  $\mathbf{A}\mathbf{x} = \mathbf{b}$  (scipy.sparse.linalg.spsolve)",
              ha="center", va="center", fontsize=8.4, fontweight="bold", color="#0f172a", zorder=3)

    # Matrix box
    ax_b.add_patch(Rectangle((mx, my), ms_sz, ms_sz, fc="white", ec="#1e293b", lw=1.2, zorder=3))
    n_blk = 6
    b_sz = ms_sz / n_blk
    for i in range(n_blk):
        bx = mx + i * b_sz
        by = my + (n_blk - 1 - i) * b_sz
        # Diagonal self-scattering block
        ax_b.add_patch(Rectangle((bx, by), b_sz, b_sz, fc="#1d4ed8", ec="white", lw=0.6, alpha=0.88, zorder=4))
        # Sub-diagonal upward stream transmission
        if i > 0:
            ax_b.add_patch(Rectangle((bx - b_sz, by), b_sz, b_sz, fc="#ef4444", ec="white", lw=0.5, alpha=0.72, zorder=4))
        # Super-diagonal downward stream transmission
        if i < n_blk - 1:
            ax_b.add_patch(Rectangle((bx + b_sz, by), b_sz, b_sz, fc="#60a5fa", ec="white", lw=0.5, alpha=0.72, zorder=4))
    # Surface Lambertian reflection coupling along bottom row
    for j in range(n_blk - 1):
        ax_b.add_patch(Rectangle((mx + j * b_sz, my), b_sz, b_sz * 0.45, fc="#d97706", ec="white", lw=0.4, alpha=0.80, zorder=4.5))
    ax_b.text(mx + 0.5 * ms_sz, my - 0.024, r"$\mathbf{A}$ (layer $\times$ stream blocks)", ha="center", va="center", fontsize=6.8, color="#334155")

    # x vector
    xx = mx + ms_sz + 0.024
    ax_b.add_patch(Rectangle((xx, my), 0.036, ms_sz, fc="#e0f2fe", ec="#0284c7", lw=1.0, zorder=3))
    ax_b.text(xx + 0.018, my + 0.5 * ms_sz, r"$I^\pm$" + "\n" + r"$(z_l,\mu_j)$", ha="center", va="center", fontsize=6.4, color="#0c4a6e")
    ax_b.text(xx + 0.018, my - 0.024, r"$\mathbf{x}$", ha="center", va="center", fontsize=7.5, color="#334155")

    ax_b.text(xx + 0.056, my + 0.5 * ms_sz, "=", ha="center", va="center", fontsize=11, fontweight="bold", color="#1e293b")

    # b vector
    bx_v = xx + 0.076
    ax_b.add_patch(Rectangle((bx_v, my), 0.036, ms_sz, fc="#fee2e2", ec="#b91c1c", lw=1.0, zorder=3))
    ax_b.text(bx_v + 0.018, my + 0.5 * ms_sz, r"$S_{\mathrm{th}}$" + "\n" + r"$+\epsilon B_s$", ha="center", va="center", fontsize=6.2, color="#7f1d1d")
    ax_b.text(bx_v + 0.018, my - 0.024, r"$\mathbf{b}$", ha="center", va="center", fontsize=7.5, color="#334155")

    # Sparse matrix color legend + verified metrics
    lx = bx_v + 0.068
    leg_items = [
        ("#1d4ed8", "Within-layer phase coupling"),
        ("#ef4444", "Upward propagation (+μⱼ)"),
        ("#60a5fa", "Downward propagation (−μⱼ)"),
        ("#d97706", "Lambertian surface BC"),
    ]
    for k, (col, txt) in enumerate(leg_items):
        yk = 0.822 - k * 0.036
        ax_b.add_patch(Rectangle((lx, yk - 0.009), 0.020, 0.018, fc=col, ec="none", alpha=0.85, zorder=4))
        ax_b.text(lx + 0.028, yk, txt, va="center", ha="left", fontsize=6.8, color="#1e293b")

    _box(ax_b, lx - 0.004, 0.545, 0.415, 0.140, "#ffffff", "#94a3b8", lw=0.8, radius=0.012, z=3)
    ax_b.text(
        lx + 0.012, 0.615,
        "Verified Sparse LU Diagnostics (ng1 = 4, ε = 0.80)\n"
        r"• $n_{\mathrm{dof}} = 936\text{–}1,760$,   $\mathrm{nnz} = 14.9\text{k–}28.1\text{k}$" + "\n"
        r"• $\kappa_1(\mathbf{A}) \approx 305\text{–}1,660$" + "\n"
        r"• $\|\mathbf{A}\mathbf{x}-\mathbf{b}\|_2 / \|\mathbf{b}\|_2 \leq 1.4 \times 10^{-15}$" + "\n"
        r"• 584× faster than GSIT(400) (cold); 2,369× cached",
        fontsize=6.5, color="#0f172a", va="center", ha="left", linespacing=1.42, zorder=4,
    )

    # --- Bottom section: End-to-End Retrieval, Calibration & Inference Flow ---
    # Arrow down from Sparse LU box to Retrieval Stage
    _arrow(ax_b, 0.25, 0.515, 0.25, 0.455, color="#059669", lw=1.9, ms=12)
    _arrow(ax_b, 0.72, 0.515, 0.72, 0.455, color="#2563eb", lw=1.9, ms=12)

    # Left-middle box: Cubic-Spline Surrogate & OE Inversion
    _box(ax_b, 0.03, 0.275, 0.435, 0.172, "#ecfdf5", "#059669", lw=1.3, radius=0.015, z=2)
    ax_b.text(0.2475, 0.415, "1.02 µm Surrogate & OE Retrieval", ha="center", va="center", fontsize=8.3, fontweight="bold", color="#065f46", zorder=4)
    ax_b.text(
        0.2475, 0.340,
        "• Monochromatic VIRTIS channels (2–3 / pixel)\n"
        r"• Grid: $\epsilon \in [0.30, 1.00]$, $\ln s \in [-0.40, +0.40]$" + "\n"
        r"• Max spline error: 0.26% (median 0.16%)" + "\n"
        r"• OE bounds: $\epsilon \in [0.05, 1.00]$, $\ln s \in [-3, +3]$",
        ha="center", va="center", fontsize=6.6, color="#064e3b", linespacing=1.40, zorder=4,
    )

    # Right-middle box: Synthetic Nature Ensemble & Route A Calibration
    _box(ax_b, 0.515, 0.275, 0.450, 0.172, "#eff6ff", "#2563eb", lw=1.3, radius=0.015, z=2)
    ax_b.text(0.740, 0.415, "Synthetic Attenuation Calibration", ha="center", va="center", fontsize=8.3, fontweight="bold", color="#1e3a8a", zorder=4)
    ax_b.text(
        0.740, 0.340,
        r"• $R_{\mathrm{cal}}=800$ (fit), $R_{\mathrm{val}}=800$ (independent)" + "\n"
        r"• Linear transfer: $B = \hat{a} + \hat{b}\,\Delta$, $\hat{b}=0.464 \pm 0.021$" + "\n"
        r"• Cross-model Fed2015: 95.0–97.0% cov." + "\n"
        r"• Perturbations ($\pm 3$ K, Mode 3, aniso): 91.0–96.5%",
        ha="center", va="center", fontsize=6.6, color="#1e3a8a", linespacing=1.40, zorder=4,
    )

    # Horizontal arrow connecting Retrieval -> Calibration
    _arrow(ax_b, 0.468, 0.360, 0.512, 0.360, color="#334155", lw=1.5, ms=10)

    # Arrows down to bottom statistical inference box
    _arrow(ax_b, 0.2475, 0.272, 0.34, 0.205, color="#059669", lw=1.6, ms=11)
    _arrow(ax_b, 0.740, 0.272, 0.65, 0.205, color="#2563eb", lw=1.6, ms=11)

    # Bottom spanning box: Statistical Inference & Confounding Controls
    _box(ax_b, 0.03, 0.045, 0.935, 0.155, "#faf5ff", "#7c3aed", lw=1.3, radius=0.015, z=2)
    ax_b.text(0.50, 0.168, "Post-Retrieval Statistical Inference & Robustness Suite", ha="center", va="center", fontsize=8.6, fontweight="bold", color="#5b21b6", zorder=4)

    sub_boxes = [
        (0.055, "Orbit-FE (K = 3, 8, 10)", "Post-retrieval analogue\nof coupled MSR;\nDelta-method variance", "#f3e8ff", "#6d28d9"),
        (0.362, "Conley HAC + WCB*", "Spatial correlation SE;\nnull-restricted Rademacher\ntest-inverted 95% CIs", "#f3e8ff", "#6d28d9"),
        (0.669, "Latitude & Edge Tests", r"$+\beta_{\mathrm{lat}}\cdot\mathrm{lat}$, common lat," + "\n" + r"$\mathrm{lat}^2$, $\mathrm{lat}\times\mathrm{orbit}$, $\pm 2^\circ$ shifts", "#fef2f2", "#b91c1c"),
    ]
    for sx, stitle, sbody, sfc, sec in sub_boxes:
        _box(ax_b, sx, 0.062, 0.275, 0.088, sfc, sec, lw=0.85, radius=0.010, z=3)
        ax_b.text(sx + 0.1375, 0.131, stitle, ha="center", va="center", fontsize=7.0, fontweight="bold", color=sec, zorder=4)
        ax_b.text(sx + 0.1375, 0.092, sbody, ha="center", va="center", fontsize=6.1, color="#1e293b", linespacing=1.28, zorder=4)

    fig.suptitle(
        "Venus Nightside Discrete-Ordinates RTM Architecture and Validation Pipeline",
        fontsize=12.6, fontweight="bold", y=0.985, color="#0f172a",
    )
    fig.tight_layout(rect=[0, 0.005, 1, 0.960])

    png_path = FIGS_DIR / "fig_rtm_architecture.png"
    pdf_path = FIGS_DIR / "fig_rtm_architecture.pdf"
    fig.savefig(png_path, dpi=300)
    fig.savefig(pdf_path)
    plt.close(fig)
    print(f"Saved {png_path} ({png_path.stat().st_size / 1024:.0f} KB)")
    print(f"Saved {pdf_path} ({pdf_path.stat().st_size / 1024:.0f} KB)")


if __name__ == "__main__":
    build_diagram()
