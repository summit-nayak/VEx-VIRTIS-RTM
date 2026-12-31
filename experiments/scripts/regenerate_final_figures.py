#!/usr/bin/env python3
"""Regenerate fig_jacobian_degeneracy.png and fig_contrast_forest_summary.png (300 DPI).

Uses finalized locked JSONs:
  - results/runs/chatgpt_review_upgrades.json
  - results/runs/review2_fixes.json
  - results/runs/final_polish_checks.json

Updates:
  1. fig_jacobian_degeneracy.png: matched single-column s_0 = 0.3254 (3-mode at
     both 1.02 and 1.74 um, N=137: theta_1win=162.94 deg, theta_2win=121.92 deg,
     |Jc/Je|_1.74=752.0, kappa_1=77.1 -> kappa_2=21.9); removes "rank-1 singular".
  2. fig_contrast_forest_summary.png: primary raw B (H_0: B = 0) across baseline,
     +beta_lat*lat, common-lat, lat^2, lat x orbit, polygon shifts (no lat),
     K_eff=8 denser-cube FE (stride=5 on 7 smaller cubes), and finite Webb-6
     95% CIs (K=3, 8, 10) with footnote noting Rademacher p_min=0.250 at K=3.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import List, Tuple

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np

REPO_ROOT = Path(__file__).resolve().parents[2]
RUNS_DIR = REPO_ROOT / "results" / "runs"
FIG_DIR = REPO_ROOT / "manuscript" / "figures"

plt.rcParams.update({
    "font.family": "DejaVu Sans",
    "font.size": 9.0,
    "axes.titlesize": 10.2,
    "axes.titleweight": "bold",
    "axes.labelsize": 9.2,
    "xtick.labelsize": 8.2,
    "ytick.labelsize": 8.2,
    "grid.alpha": 0.28,
    "grid.linewidth": 0.6,
})


def plot_jacobian_degeneracy(upg: dict, rev2: dict, out_path: Path) -> None:
    """4-panel Jacobian degeneracy figure using matched s_0 = 0.3254 (3-mode)."""
    jac_spec = upg["multi_window_jacobian_spectrum"]
    m_s0 = rev2["section_3_theta_and_matched_2win"]["matched_scale_2win_N137"]["matched_s0.3254_both"]
    m_s50 = rev2["section_3_theta_and_matched_2win"]["matched_scale_2win_N137"]["matched_s0.50_both"]

    fig, axes = plt.subplots(2, 2, figsize=(13.2, 9.6), dpi=300)
    ax_a, ax_b, ax_c, ax_d = axes.ravel()

    wls = np.array(jac_spec["wavelengths_um"])
    je_op = np.array(jac_spec["dlnI_deps_s03254"])
    je_nom = np.array(jac_spec["dlnI_deps_s050_haus"])
    jc_op = np.array(jac_spec["dlnI_dlns_s03254"])
    jc_nom = np.array(jac_spec["dlnI_dlns_s050_haus"])

    ax_a.plot(wls, je_op, "o-", color="#059669", lw=2.1, ms=7, label=r"Operational 3-mode ($s_0 = 0.3254$)")
    ax_a.plot(wls, je_nom, "s--", color="#2563eb", lw=1.9, ms=6.5, label=r"Haus 2014 4-mode ($s = 0.50$)")
    ax_a.set_yscale("log")
    ax_a.set_xticks(wls)
    ax_a.set_xticklabels([f"{w:.2f}" for w in wls])
    ax_a.set_xlabel(r"Window Wavelength [$\mu$m]")
    ax_a.set_ylabel(r"$\partial \ln I / \partial \epsilon$")
    ax_a.set_title("(a) Surface Emissivity Sensitivity by Window")
    ax_a.legend(fontsize=7.8)
    ax_a.grid(True, which="both")

    ax_b.plot(wls, np.abs(jc_op), "o-", color="#059669", lw=2.1, ms=7, label=r"Operational 3-mode ($s_0 = 0.3254$)")
    ax_b.plot(wls, np.abs(jc_nom), "s--", color="#2563eb", lw=1.9, ms=6.5, label=r"Haus 2014 4-mode ($s = 0.50$)")
    ax_b.set_xticks(wls)
    ax_b.set_xticklabels([f"{w:.2f}" for w in wls])
    ax_b.set_xlabel(r"Window Wavelength [$\mu$m]")
    ax_b.set_ylabel(r"$|\partial \ln I / \partial \ln s_{\mathrm{cloud}}|$")
    ax_b.set_title("(b) Cloud-Opacity Sensitivity by Window")
    ax_b.legend(fontsize=7.8)
    ax_b.grid(True)

    # Panel (c): Exact N=137 median & p05-p95 collinearity angle ranges (matched 3-mode cloud column)
    c_specs = [
        (r"1.02 $\mu$m alone" "\n" r"($s_0 = 0.3254$)", m_s0["theta_1win_med_deg"], m_s0["theta_1win_p05_p95"], "#dc2626", "o"),
        (r"1.02 $\mu$m alone" "\n" r"($s = 0.50$)", m_s50["theta_1win_med_deg"], m_s50["theta_1win_p05_p95"], "#f97316", "s"),
        (r"1.02 + 1.74 $\mu$m" "\n" r"($s_0 = 0.3254$)", m_s0["theta_2win_med_deg"], m_s0["theta_2win_p05_p95"], "#2563eb", "D"),
        (r"1.02 + 1.74 $\mu$m" "\n" r"($s = 0.50$)", m_s50["theta_2win_med_deg"], m_s50["theta_2win_p05_p95"], "#7c3aed", "^"),
    ]
    ys_c = np.arange(len(c_specs))
    ax_c.axvline(180.0, color="#111827", ls="--", lw=1.2, label=r"Anti-parallel ($180^\circ$)")
    ax_c.axvline(90.0, color="#059669", ls=":", lw=1.3, label=r"Orthogonal ($90^\circ$)")
    for yi, (lbl, med, (lo, hi), col, mk) in enumerate(c_specs):
        ax_c.plot([lo, hi], [yi, yi], color=col, lw=4.0, solid_capstyle="round", alpha=0.85, zorder=2)
        ax_c.scatter([med], [yi], color=col, marker=mk, s=95, edgecolor="white", lw=0.8, zorder=3)
        ha_lbl = "right" if yi == 0 else "center"
        x_lbl = 178.5 if yi == 0 else med
        ax_c.text(x_lbl, yi - 0.25, f"{med:.2f}° (p05–p95: {lo:.2f}°–{hi:.2f}°)", ha=ha_lbl, va="bottom", fontsize=7.5, fontweight="bold", color="#0f172a")
    ax_c.set_yticks(ys_c)
    ax_c.set_yticklabels([c[0] for c in c_specs], fontsize=8.2)
    ax_c.invert_yaxis()
    ax_c.set_xlim(85, 185)
    ax_c.set_ylim(len(c_specs) - 0.4, -0.68)
    ax_c.set_xlabel(r"Jacobian Collinearity Angle $\theta$ [deg] (Median & p05–p95)")
    ax_c.set_title("(c) Multi-Footprint Collinearity Angle (N = 137, 3-Mode)")
    ax_c.legend(fontsize=7.4, loc="lower left", framealpha=0.92)
    ax_c.grid(True, axis="x")

    # Panel (d): Matched single-column s_0=0.3254 (3-mode) selectivity & Fisher condition number
    labels_d = [
        r"$1.02\ \mu$m" "\n" r"$|J_c/J_\epsilon|$",
        r"$1.74\ \mu$m" "\n" r"$|J_c/J_\epsilon|$",
        r"1-window" "\n" r"$\kappa(J^\top J)$",
        r"2-window" "\n" r"$\kappa(J^\top J)$",
    ]
    meds = [
        m_s0["tradeoff_102_med"],
        m_s0["tradeoff_174_med"],
        m_s0["fisher_cond_1win_med"],
        m_s0["fisher_cond_2win_med"],
    ]
    p05s = [None, None, m_s0["fisher_cond_1win_p05_p95"][0], m_s0["fisher_cond_2win_p05_p95"][0]]
    p95s = [None, None, m_s0["fisher_cond_1win_p05_p95"][1], m_s0["fisher_cond_2win_p05_p95"][1]]
    colors_d = ["#fb923c", "#60a5fa", "#f87171", "#34d399"]
    xs = np.arange(4)
    ax_d.bar(xs, meds, width=0.54, color=colors_d, alpha=0.84, edgecolor="#334155", linewidth=0.8, zorder=2)
    for i in range(4):
        top = meds[i]
        if p05s[i] is not None and p95s[i] is not None and p95s[i] > p05s[i]:
            ax_d.plot([xs[i], xs[i]], [p05s[i], p95s[i]], color="#0f172a", lw=1.8, zorder=3)
            ax_d.plot([xs[i] - 0.12, xs[i] + 0.12], [p05s[i], p05s[i]], color="#0f172a", lw=1.5, zorder=3)
            ax_d.plot([xs[i] - 0.12, xs[i] + 0.12], [p95s[i], p95s[i]], color="#0f172a", lw=1.5, zorder=3)
            top = max(top, p95s[i])
        ax_d.text(xs[i], top * 1.22, f"{meds[i]:.1f}", ha="center", va="bottom", fontsize=8.2, fontweight="bold", color="#0f172a")
    ax_d.set_yscale("log")
    ax_d.set_ylim(1.0, 32000.0)
    ax_d.set_xticks(xs)
    ax_d.set_xticklabels(labels_d, fontsize=8.3)
    ax_d.set_ylabel("Magnitude (log scale; median and p05–p95)")
    ax_d.set_title(r"(d) Matched $s_0=0.3254$ Selectivity & Fisher Conditioning")
    ax_d.text(
        0.97, 0.96,
        (
            "1-win (rank = 2, ill-conditioned):\n"
            f"  $\\kappa_1$ med = {m_s0['fisher_cond_1win_med']:.1f} (p05–p95: {m_s0['fisher_cond_1win_p05_p95'][0]:.1f}–{m_s0['fisher_cond_1win_p05_p95'][1]:.1f})\n"
            f"2-win ($s_0=0.3254$, 3-mode): $\\kappa_2$ = {m_s0['fisher_cond_2win_med']:.1f}\n"
            f"2-win ($s=0.50$, 3-mode): $\\kappa_2$ = {m_s50['fisher_cond_2win_med']:.1f}, $|J_c/J_\\epsilon|_{{1.74}}$ = {m_s50['tradeoff_174_med']:.0f}"
        ),
        transform=ax_d.transAxes,
        fontsize=7.3,
        ha="right",
        va="top",
        bbox=dict(boxstyle="round,pad=0.35", facecolor="#f8fafc", edgecolor="#cbd5e1"),
    )
    ax_d.grid(True, axis="y")

    fig.suptitle(
        r"Multi-Window Jacobian Degeneracy and Cloud-Selectivity Diagnostic ($N = 137$, Matched 3-Mode Column)",
        fontsize=12.2, fontweight="bold", y=0.985,
    )
    fig.tight_layout(rect=[0, 0, 1, 0.965])
    fig.savefig(out_path, dpi=300)
    plt.close(fig)
    print(f"Saved {out_path.relative_to(REPO_ROOT)}")


def plot_contrast_forest(rev2: dict, polish: dict, upg: dict, out_path: Path) -> None:
    """Consolidated forest plot of primary RAW B contrasts (H_0: B = 0) + Webb-6 95% CIs."""
    rb = rev2["section_4_wcb_raw_b_mueller"]["raw_B_tables_4_and_5"]
    obs_conf = upg["part_b6_obs_confounding_and_polygons"]
    k8p = polish["step1_keff8_stride5"]
    wcb_all = polish["step3_provenance_and_reltol_wcb"]["wcb_reltol_K3_K10_K8"]

    rows: List[Tuple[str, float, float, float, str, str]] = []

    def _add_raw(lbl: str, d: dict, col: str, mk: str):
        rows.append((lbl, float(d["raw_B"]), float(d["ci_95_B_hac"][0]), float(d["ci_95_B_hac"][1]), col, mk))

    # 1. Baseline (no lat control)
    _add_raw("3-orbit OE Baseline (N=137)", rb["3orb_oe_base"], "#1d4ed8", "o")
    _add_raw("3-orbit FE Baseline (N=137, K_eff=3)", rb["3orb_fe_base"], "#1d4ed8", "o")
    _add_raw("10-cube FE Baseline (N=152, K_eff=3)", rb["10cube_fe_base"], "#1d4ed8", "o")
    _add_raw("8-cube FE Baseline (N=149, K_eff=3)", rb["8cube_fe_base"], "#1d4ed8", "o")
    _add_raw(f"Denser-cube FE Baseline (N={k8p['n_total']}, K_eff={k8p['k_eff_multi_unit_orbits']})", k8p["orbit_fe_base"], "#0284c7", "o")

    # 2. Latitude controls & common-lat
    _add_raw(r"3-orbit OE + $\beta_{\mathrm{lat}}\cdot\mathrm{lat}$ (N=137)", rb["3orb_oe_lat"], "#dc2626", "s")
    _add_raw(r"3-orbit FE + $\beta_{\mathrm{lat}}\cdot\mathrm{lat}$ (N=137)", rb["3orb_fe_lat"], "#dc2626", "s")
    _add_raw(r"10-cube FE + $\beta_{\mathrm{lat}}\cdot\mathrm{lat}$ (N=152)", rb["10cube_fe_lat"], "#dc2626", "s")
    _add_raw(r"8-cube FE + $\beta_{\mathrm{lat}}\cdot\mathrm{lat}$ (N=149)", rb["8cube_fe_lat"], "#dc2626", "s")
    _add_raw(f"Denser-cube FE + $\\beta_{{\\mathrm{{lat}}}}\\cdot\\mathrm{{lat}}$ (N={k8p['n_total']}, K_eff=8)", k8p["orbit_fe_plus_lat"], "#b91c1c", "s")
    _add_raw("3-orbit OE Common Lat (N=49)", rb["3orb_oe_comlat"], "#b91c1c", "D")
    _add_raw("10-cube FE Common Lat (N=53)", rb["10cube_fe_comlat"], "#b91c1c", "D")
    _add_raw(f"Denser-cube FE Common Lat (N={k8p['orbit_fe_common_lat_47.94_36.27S']['n']})", k8p["orbit_fe_common_lat_47.94_36.27S"], "#991b1b", "D")

    # 3. Quadratic lat & lat x orbit
    _add_raw(r"10-cube FE + lat + lat$^2$ (N=152)", rb["10cube_fe_lat2"], "#d97706", "^")
    _add_raw(r"10-cube FE + lat $\times$ orbit (N=152)", rb["10cube_fe_latxorb"], "#d97706", "^")

    # 4. Polygon shifts (baseline Orbit-FE, no lat; exact raw B)
    for k_p in ("dlat_-2", "dlat_+2", "dlon_-2", "dlon_+2", "expand_+2", "expand_-2"):
        rp = obs_conf["polygon_perturbations"][k_p]["baseline_fe"]
        if np.isfinite(rp.get("raw_B", np.nan)):
            bv = float(rp["raw_B"])
            seb = float(rp["se_B_hac"])
            rows.append((f"Poly shift {k_p}° (N={rp['n']}, {rp['n_plains']}P/{rp['n_tesserae']}T)", bv, bv - 1.96 * seb, bv + 1.96 * seb, "#059669", "v"))

    # 5. Finite test-inverted Webb-6 95% CIs (relative tie tolerance)
    for lbl_w, wobj in [
        ("3-orbit FE Webb-6* (K=3, exact 216)", wcb_all["K3"]),
        ("10-cube FE Webb-6* (K=10, K_eff=3)", wcb_all["K10"]),
        ("8-cube FE Webb-6* (K=8, K_eff=3)", wcb_all["K8"]),
        ("Denser-cube FE Webb-6* (K=10, K_eff=8)", k8p["wcb_reltol"]),
    ]:
        lo, hi = wobj["webb6_ci_95_B0"]
        rows.append((lbl_w, float(wobj["raw_B"]), float(lo), float(hi), "#7c3aed", "P"))

    fig, (ax_l, ax_r) = plt.subplots(
        1, 2, figsize=(14.2, 9.6), dpi=300, sharey=True,
        gridspec_kw={"width_ratios": [2.15, 1.05]},
    )
    ys = np.arange(len(rows))
    ax_l.axvline(0.0, color="#111827", ls="--", lw=1.2, zorder=1)
    ax_r.axvline(0.0, color="#111827", ls="--", lw=1.2, zorder=1)

    for yi, (lbl, est, lo, hi, col, mk) in enumerate(rows):
        ax_l.plot([lo, hi], [yi, yi], color=col, lw=1.8, alpha=0.92, zorder=2)
        ax_l.scatter([est], [yi], color=col, marker=mk, s=46, edgecolor="white", lw=0.45, zorder=3)
        ax_r.plot([lo, hi], [yi, yi], color=col, lw=1.6, alpha=0.92, zorder=2)
        ax_r.scatter([est], [yi], color=col, marker=mk, s=34, edgecolor="white", lw=0.45, zorder=3)

    ax_l.set_xlim(-0.025, 0.042)
    ax_r.set_xlim(-0.13, 0.16)
    ax_l.set_yticks(ys)
    ax_l.set_yticklabels([r[0] for r in rows], fontsize=7.9)
    ax_l.invert_yaxis()
    ax_l.set_xlabel(r"Raw Retrieved Plains $-$ Tesserae Contrast $B$ (Zoomed; $\sigma_c = 0.50$)")
    ax_r.set_xlabel(r"Full Scale (incl. Finite Webb-6* CIs)")
    ax_l.set_title("(a) Conley HAC 95% CIs ($H_0: B = 0$) & Sensitivity")
    ax_r.set_title("(b) Full-Scale View incl. Webb-6 95% CIs")
    ax_l.grid(True, axis="x")
    ax_r.grid(True, axis="x")

    for sep in (4.5, 12.5, 14.5, len(rows) - 4.5):
        ax_l.axhline(sep, color="#cbd5e1", ls="-", lw=0.85)
        ax_r.axhline(sep, color="#cbd5e1", ls="-", lw=0.85)

    handles = [
        plt.Line2D([0], [0], color="#1d4ed8", marker="o", lw=1.8, label="Baseline (no lat control)"),
        plt.Line2D([0], [0], color="#dc2626", marker="s", lw=1.8, label="Linear lat / common-lat band"),
        plt.Line2D([0], [0], color="#d97706", marker="^", lw=1.8, label=r"lat$^2$ / lat$\times$orbit"),
        plt.Line2D([0], [0], color="#059669", marker="v", lw=1.8, label=r"Polygon shift ($\pm 2^\circ$, no lat)"),
        plt.Line2D([0], [0], color="#7c3aed", marker="P", lw=1.8, label="Test-inv. Webb-6 95% CI*"),
    ]
    fig.legend(handles=handles, loc="upper center", bbox_to_anchor=(0.56, 0.942), ncol=5, fontsize=7.9, frameon=True, edgecolor="#cbd5e1")
    fig.suptitle(
        r"Primary Raw 1.02 $\mu$m Plains $-$ Tesserae Contrast $B$ Across Model Specifications",
        fontsize=12.2, fontweight="bold", y=0.982,
    )
    fig.text(
        0.52, 0.012,
        r"*Finite null-restricted studentized Webb-6 wild-cluster bootstrap 95% CIs (relative tie tol. $10^{-12}\max(1,|t_{\mathrm{obs}}|)$). "
        r"Exact Rademacher WCB has $p_{\min} = 2/2^3 = 0.250$ everywhere at $K = 3$ (unbounded CI).",
        ha="center", fontsize=7.5, color="#334155",
    )
    fig.tight_layout(rect=[0, 0.032, 1, 0.91])
    fig.savefig(out_path, dpi=300)
    plt.close(fig)
    print(f"Saved {out_path.relative_to(REPO_ROOT)}")


def main() -> int:
    upg = json.loads((RUNS_DIR / "chatgpt_review_upgrades.json").read_text(encoding="utf-8"))
    rev2 = json.loads((RUNS_DIR / "review2_fixes.json").read_text(encoding="utf-8"))
    polish = json.loads((RUNS_DIR / "final_polish_checks.json").read_text(encoding="utf-8"))
    FIG_DIR.mkdir(parents=True, exist_ok=True)
    plot_jacobian_degeneracy(upg, rev2, FIG_DIR / "fig_jacobian_degeneracy.png")
    plot_contrast_forest(rev2, polish, upg, FIG_DIR / "fig_contrast_forest_summary.png")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
