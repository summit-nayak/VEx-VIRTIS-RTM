#!/usr/bin/env python
"""T140 validation run: independent-line CO2 Voigt absorption kernel
(TASK_QUEUE.md T140, DECISIONS.md D053, SPECTROSCOPY_SPEC.md §15).

Assembles into one artifact:
- the frozen synthetic line definitions;
- partition-interpolation diagnostics;
- the S(T) 50-digit oracle comparison;
- Doppler/Lorentz width checks;
- the Voigt vs independent numerical-convolution comparison, with the
  Gaussian and Lorentz limits;
- untruncated profile area and integrated cross section;
- wing-cutoff and grid convergence;
- number density, alpha/tau checks and the abundance double-count
  negative control;
- the single-line end-to-end oracle, small-line-set superposition and
  the T100 bridge.

Synthetic inputs only; no HITEMP/TIPS data, login or network access.

Usage::

    $HOME/miniforge3/envs/venus-rt/bin/python experiments/scripts/run_t140_co2_voigt_kernel_validation.py

Writes ``results/runs/<run_id>/{manifest.json, config.yaml, metrics.json,
stdout.log}`` per CLAUDE.md §23.
"""

from __future__ import annotations

import hashlib
import json
import math
import platform
import subprocess
import sys
from dataclasses import asdict
from datetime import datetime, timezone
from decimal import Decimal
from pathlib import Path

import numpy as np
import scipy
from scipy.integrate import quad

REPO_ROOT = Path(__file__).resolve().parents[2]

import venus_rt  # noqa: E402
from venus_rt.rt.thermal.absorption_only import thermal_absorption_upward  # noqa: E402
from venus_rt.rt.thermal.planck import planck_wavenumber_cm_inv  # noqa: E402
from venus_rt.spectroscopy.absorption import (  # noqa: E402
    PRESSURE_SHIFT_POLICY,
    SpectralLine,
    absorption_coefficient_cm_inv,
    line_cross_section,
    line_set_cross_section,
    line_state,
    optical_depth_from_alpha_cm_inv,
    optical_depth_from_alpha_m_inv,
    spectral_line_from_par_record,
)
from venus_rt.spectroscopy.broadening import doppler_sigma_cm_inv, lorentz_hwhm_cm_inv  # noqa: E402
from venus_rt.spectroscopy.co2_isotopologues import isotopologue_by_afgl  # noqa: E402
from venus_rt.spectroscopy.hitran_par import parse_par_lines  # noqa: E402
from venus_rt.spectroscopy.line_intensity import line_intensity_ratio  # noqa: E402
from venus_rt.spectroscopy.partition_function import PartitionFunctionTable  # noqa: E402
from venus_rt.spectroscopy.units import (  # noqa: E402
    SECOND_RADIATION_CONSTANT_CM_K,
    absorption_coefficient_cm_inv_to_m_inv,
    ideal_gas_number_density_per_cm3,
)
from venus_rt.spectroscopy.voigt import voigt_profile  # noqa: E402
from venus_rt.validation.spectroscopy_oracle import (  # noqa: E402
    oracle_doppler_sigma_cm_inv,
    oracle_gaussian,
    oracle_linear_interpolation,
    oracle_line_intensity_ratio,
    oracle_lorentz_hwhm_cm_inv,
    oracle_lorentzian,
    oracle_number_density_per_cm3,
    oracle_voigt_convolution,
)

ATM = 101325.0
FIXTURE = REPO_ROOT / "tests" / "spectroscopy" / "fixtures" / "synthetic_co2_hitran160.par"
ISO626 = isotopologue_by_afgl("626")
ISO838 = isotopologue_by_afgl("838")


def synthetic_q(T):
    T = np.asarray(T, dtype=float)
    return 1.0 + 0.9 * T + 2.0e-4 * T**2 + 5.0 * np.sqrt(T)


def synthetic_table(t_min=50.0, t_max=3500.0, step=1.0):
    T = np.arange(t_min, t_max + 0.5 * step, step)
    return PartitionFunctionTable(T, synthetic_q(T))


TABLE = synthetic_table()


def line626(**kw):
    base = dict(nu0_cm_inv=9803.921569, s_ref=1.234e-25, e_lower_cm_inv=1234.5678, gamma_air=0.0712, gamma_self=0.093,
                n_air=0.72, isotopologue_id=1, molar_mass_g_per_mol=ISO626.molar_mass_g_per_mol,
                reference_abundance=ISO626.terrestrial_abundance)
    base.update(kw)
    return SpectralLine(**base)


def st(line, T=735.0, p=ATM, pc=ATM, mode="database_native", a=None):
    return line_state(line, temperature_k=T, p_total_pa=p, p_co2_pa=pc, partition_function=TABLE,
                      abundance_mode=mode, planetary_abundance=a)


def truncated_area(s, W):
    c = s.nu_center_cm_inv
    f = lambda nu: float(voigt_profile(nu, c, s.sigma_g_cm_inv, s.gamma_l_cm_inv))  # noqa: E731
    return quad(f, c - W, c + W, points=[c], epsabs=0.0, epsrel=1e-13, limit=1000)[0]


def integrated_cross_section_over_s(s):
    """∫ sigma_line dnu / S_eff for the untruncated line (quadrature, not a grid sum)."""
    c = s.nu_center_cm_inv
    w = s.sigma_g_cm_inv + s.gamma_l_cm_inv
    f = lambda nu: float(s.cross_section_untruncated(nu)) / s.s_effective  # noqa: E731
    core = quad(f, c - 50 * w, c + 50 * w, points=[c], epsabs=0.0, epsrel=1e-13, limit=500)[0]
    if s.gamma_l_cm_inv == 0.0:
        return core
    return core + 2 * quad(f, c + 50 * w, np.inf, epsabs=0.0, epsrel=1e-12, limit=500)[0]


def git(*args):
    try:
        return subprocess.check_output(["git", *args], cwd=REPO_ROOT, text=True).strip()
    except Exception:
        return None


def sha256_of(path: Path) -> str:
    return "sha256:" + hashlib.sha256(path.read_bytes()).hexdigest()


def main() -> int:
    run_id = "T140_co2_voigt_kernel_validation_" + datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    run_dir = REPO_ROOT / "results" / "runs" / run_id
    run_dir.mkdir(parents=True, exist_ok=False)
    lines_out: list[str] = []

    def log(msg):
        print(msg)
        lines_out.append(msg)

    log(f"T140 validation run {run_id}")
    m: dict = {}
    ok: dict = {}

    # --- frozen synthetic lines ----------------------------------------
    fixture_lines = [spectral_line_from_par_record(r) for r in parse_par_lines(FIXTURE.read_text().splitlines())]
    extra = [line626(), line626(nu0_cm_inv=9804.3, s_ref=5e-26), line626(nu0_cm_inv=9803.1, s_ref=2e-25, e_lower_cm_inv=10.0),
             line626(nu0_cm_inv=9806.0, s_ref=7e-27, gamma_self=0.12)]
    m["synthetic_lines"] = [asdict(x) for x in fixture_lines + extra]
    m["fixture_sha256"] = sha256_of(FIXTURE)
    m["synthetic_partition_function"] = "Q(T) = 1 + 0.9 T + 2e-4 T^2 + 5 sqrt(T), tabulated 50-3500 K at 1 K (NOT a real partition function)"
    m["pressure_shift_policy"] = PRESSURE_SHIFT_POLICY
    m["c2_cm_K"] = SECOND_RADIATION_CONSTANT_CM_K

    # --- partition interpolation -----------------------------------------
    pf = {}
    for h in [1.0, 2.0, 5.0, 10.0, 25.0]:
        tab = synthetic_table(100.0, 3000.0, h)
        mids = 0.5 * (tab.temperature_grid_k[1:] + tab.temperature_grid_k[:-1])
        pf[str(h)] = float(np.max(np.abs(tab.q(mids) / synthetic_q(mids) - 1.0)))
    node_err = float(np.max(np.abs(TABLE.q(TABLE.temperature_grid_k[::37]) - TABLE.q_values[::37])))
    try:
        TABLE.q(3500.5)
        extrap_rejected = False
    except ValueError:
        extrap_rejected = True
    m["partition_interpolation"] = {"max_rel_error_at_midpoints_by_step_K": pf, "node_max_abs_error": node_err,
                                    "extrapolation_rejected": extrap_rejected,
                                    "note": "interpolation error of a nonlinear synthetic Q, separate from spectroscopy-equation error"}
    ok["partition"] = node_err == 0.0 and extrap_rejected and pf["1.0"] < 1e-6
    log(f"Partition interpolation max rel error by step: {pf}; nodes exact; extrapolation rejected={extrap_rejected}")

    # --- S(T) oracle --------------------------------------------------------
    worst, worst_norm, n = 0.0, 0.0, 0
    s_ok = True
    for T in [100.0, 150.0, 200.0, 250.0, 296.0, 400.0, 500.0, 735.0, 1000.0, 1500.0, 2000.0, 3000.0]:
        q_t = 286.094 * (T / 296.0) ** 1.5 + 1.0
        for nu in [500.0, 2349.0, 5000.0, 8000.0, 9803.92, 10500.0]:
            for E in [0.0, 10.0, 100.0, 1000.0, 3000.0, 6000.0, 10000.0]:
                r = float(line_intensity_ratio(nu, E, T, 286.094, q_t))
                ref = oracle_line_intensity_ratio(nu, E, T, 286.094, q_t)
                a = SECOND_RADIATION_CONSTANT_CM_K * E * abs(1 / T - 1 / 296.0)
                cond = 1.0 + a + abs(math.log(float(ref)))
                rel = float(abs((Decimal(r) - ref) / ref))
                worst = max(worst, rel)
                worst_norm = max(worst_norm, rel / cond)
                s_ok &= rel <= 1e-14 * cond
                n += 1
    tref_err = max(abs(float(line_intensity_ratio(nu, E, 296.0, 7.0, 7.0)) - 1.0)
                   for nu in [10.0, 9803.92, 12000.0] for E in [0.0, 5000.0, 10000.0])
    m["line_intensity"] = {"n_points": n, "max_rel_error_vs_50_digit_oracle": worst, "max_rel_error_over_condition": worst_norm,
                           "T_ref_identity_max_abs_error": tref_err, "tolerance": "rel <= 1e-14*(1+|a|+|ln r|)"}
    ok["line_intensity"] = s_ok and tref_err == 0.0
    log(f"S(T): {n} points, max rel {worst:.3e} (max rel/cond {worst_norm:.3e}); T_ref identity {tref_err!r}")

    # --- Doppler / Lorentz -----------------------------------------------------
    dmax = 0.0
    for iso in (ISO626, ISO838):
        for T in [100.0, 296.0, 735.0, 3000.0]:
            for nu in [667.0, 9803.92, 10500.0]:
                d = float(doppler_sigma_cm_inv(nu, T, iso.molar_mass_g_per_mol))
                dmax = max(dmax, abs(d / float(oracle_doppler_sigma_cm_inv(nu, T, iso.molar_mass_g_per_mol)) - 1))
    s626 = float(doppler_sigma_cm_inv(9803.921569, 735.0, ISO626.molar_mass_g_per_mol))
    s838 = float(doppler_sigma_cm_inv(9803.921569, 735.0, ISO838.molar_mass_g_per_mol))
    lmax = 0.0
    for T in [150.0, 296.0, 735.0]:
        for p, pc in [(ATM, ATM), (3.0e5, 2.9e5), (1.0e5, 0.0), (9.0e6, 8.7e6)]:
            g = float(lorentz_hwhm_cm_inv(0.0712, 0.093, 0.72, T, p, pc))
            lmax = max(lmax, abs(g / float(oracle_lorentz_hwhm_cm_inv(0.0712, 0.093, 0.72, T, p, pc)) - 1))
    limits = {
        "zero_pressure": float(lorentz_hwhm_cm_inv(0.0712, 0.093, 0.72, 500.0, 0.0, 0.0)),
        "pure_co2_296K_1atm_minus_gamma_self": float(lorentz_hwhm_cm_inv(0.0712, 0.093, 0.72, 296.0, ATM, ATM)) - 0.093,
        "no_co2_296K_1atm_minus_gamma_air": float(lorentz_hwhm_cm_inv(0.0712, 0.093, 0.72, 296.0, ATM, 0.0)) - 0.0712,
        "doubling_ratio": float(lorentz_hwhm_cm_inv(0.0712, 0.093, 0.72, 600.0, 4e5, 3e5)) / float(lorentz_hwhm_cm_inv(0.0712, 0.093, 0.72, 600.0, 2e5, 1.5e5)),
    }
    m["doppler"] = {"max_rel_error_vs_oracle": dmax, "sigma_G_626_9803.92_735K_cm_inv": s626, "sigma_G_838_same": s838,
                    "ratio_838_over_626": s838 / s626, "expected_sqrt_mass_ratio": math.sqrt(ISO626.molar_mass_g_per_mol / ISO838.molar_mass_g_per_mol)}
    m["lorentz"] = {"max_rel_error_vs_oracle": lmax, "limits": limits}
    ok["widths"] = dmax <= 1e-14 and lmax <= 1e-14 and limits["zero_pressure"] == 0.0 and abs(limits["doubling_ratio"] - 2) < 1e-14
    log(f"Doppler: max rel vs oracle {dmax:.3e}; sigma_G(626, 9803.92, 735 K) = {s626!r} cm^-1; 838/626 = {s838/s626:.12f}")
    log(f"Lorentz: max rel vs oracle {lmax:.3e}; limits {limits}")

    # --- Voigt ------------------------------------------------------------------
    regimes = {"gaussian_dominated": (0.0122, 0.0005), "comparable": (0.0122, 0.0122), "lorentz_dominated": (0.0122, 1.5)}
    vmax_rel, vmax_abs, areas = 0.0, 0.0, {}
    for name, (s, g) in regimes.items():
        w = s + g
        for x in [0.0, 0.2 * s, s, 2 * w, 5 * w, 20 * w, 100 * w]:
            p = float(voigt_profile(x, 0.0, s, g))
            o = oracle_voigt_convolution(x, s, g)
            vmax_rel = max(vmax_rel, abs(p / o - 1))
            vmax_abs = max(vmax_abs, abs(p - o))
        f = lambda x: float(voigt_profile(x, 0.0, s, g))  # noqa: E731
        core = quad(f, -50 * w, 50 * w, points=[0.0], epsabs=0.0, epsrel=1e-13, limit=500)[0]
        tail = quad(f, 50 * w, np.inf, epsabs=0.0, epsrel=1e-12, limit=500)[0]
        areas[name] = core + 2 * tail - 1.0
    xs = np.linspace(-10 * 0.0122, 10 * 0.0122, 401)
    gerr = float(np.max(np.abs(voigt_profile(xs, 0.0, 0.0122, 0.0) / np.array([oracle_gaussian(v, 0.0122) for v in xs]) - 1)))
    ldiag = {str(x): float(voigt_profile(x, 0.0, 1e-3, 1.0)) / oracle_lorentzian(x, 1.0) - 1 for x in [0.0, 1.0, 5.0, 30.0]}
    m["voigt"] = {"convolution_oracle_max_rel_error": vmax_rel, "convolution_oracle_max_abs_error_cm": vmax_abs,
                  "untruncated_area_minus_1": areas, "gaussian_limit_max_rel_error": gerr,
                  "lorentz_limit_rel_deviation_sigma_1e-3_gamma_1": ldiag}
    ok["voigt"] = vmax_rel <= 1e-9 and all(abs(v) <= 1e-10 for v in areas.values()) and gerr <= 1e-13 and all(abs(v) < 5e-6 for v in ldiag.values())
    log(f"Voigt vs convolution: max rel {vmax_rel:.3e}, max abs {vmax_abs:.3e} cm; area-1 {areas}; Gaussian limit {gerr:.3e}")
    log(f"Lorentz-dominated diagnostic (sigma/gamma=1e-3): {ldiag}")

    # --- integrated cross section, cutoff, grid ---------------------------------
    xs_area = {}
    for T, p, pc in [(296.0, 0.0, 0.0), (296.0, ATM, ATM), (735.0, ATM, ATM), (735.0, 5.0e6, 4.8e6), (150.0, 1.0e4, 1.0e4)]:
        s = st(line626(), T, p, pc)
        xs_area[f"T={T},p={p},pco2={pc}"] = integrated_cross_section_over_s(s) - 1.0
    cut = {}
    for label, (T, p, pc) in {"735K_1atm": (735.0, ATM, ATM), "735K_4.8MPa_CO2": (735.0, 5.0e6, 4.8e6)}.items():
        s = st(line626(), T, p, pc)
        w = s.sigma_g_cm_inv + s.gamma_l_cm_inv
        rows = []
        for k in [1, 3, 10, 30, 100, 300, 1000]:
            W = k * w
            a = truncated_area(s, W)
            rows.append({"W_over_width": k, "W_cm_inv": W, "truncated_area_over_S": a, "missing": 1 - a,
                         "lorentz_tail_estimate_2g_over_piW": 2 * s.gamma_l_cm_inv / (math.pi * W)})
        cut[label] = {"sigma_G": s.sigma_g_cm_inv, "gamma_L": s.gamma_l_cm_inv, "rows": rows}
    s = st(line626())
    c = s.nu_center_cm_inv
    W = 50 * (s.sigma_g_cm_inv + s.gamma_l_cm_inv)
    exact_trunc = truncated_area(s, W) * s.s_effective
    grid_rows = []
    for k in range(6, 13):
        g = np.linspace(c - W, c + W, 2**k + 1)
        sig = line_cross_section(g, s, wing_cutoff_cm_inv=W)
        grid_rows.append({"n_points": g.size, "h_cm_inv": g[1] - g[0],
                          "grid_error_rel": abs(np.trapezoid(sig, g) / exact_trunc - 1)})
    orders = [math.log(grid_rows[i]["grid_error_rel"] / grid_rows[i + 1]["grid_error_rel"]) / math.log(2) for i in range(len(grid_rows) - 1)]
    m["integrated_cross_section_minus_S"] = xs_area
    m["cutoff_convergence"] = cut
    m["grid_convergence"] = {"W_cm_inv": W, "cutoff_error_rel": 1 - exact_trunc / s.s_effective, "rows": grid_rows, "observed_orders": orders,
                             "note": "grid error = trapezoid vs quadrature of the SAME truncated line; cutoff error reported separately"}
    last = [r[-1] for r in [v["rows"] for v in cut.values()]]
    ok["area_cutoff_grid"] = (all(abs(v) <= 1e-10 for v in xs_area.values())
                              and all(r["missing"] < 1e-3 and abs(r["missing"] / r["lorentz_tail_estimate_2g_over_piW"] - 1) < 0.01 for r in last)
                              and 1.8 < orders[-1] < 2.2)
    log(f"∫sigma_line/S - 1: {xs_area}")
    for label, v in cut.items():
        log(f"Cutoff {label} (sigma_G={v['sigma_G']:.4g}, gamma_L={v['gamma_L']:.4g}): " +
            ", ".join(f"W={r['W_over_width']}w: missing {r['missing']:.3e}" for r in v["rows"]))
    grid_errs = ["%.2e" % r["grid_error_rel"] for r in grid_rows]
    log(f"Grid convergence at W={W:.4g} cm^-1: errors {grid_errs}, orders {[round(o, 3) for o in orders]}; "
        f"cutoff error {1 - exact_trunc / s.s_effective:.3e}")

    # --- number density, alpha, tau, abundance ----------------------------------
    nmax = max(abs(float(ideal_gas_number_density_per_cm3(p, T)) / float(oracle_number_density_per_cm3(p, T)) - 1)
               for p, T in [(1.0, 100.0), (ATM, 296.0), (9.2e6, 735.0), (123.4, 3000.0)])
    alpha_cm = np.array([0.0, 1.3e-7, 4.2e-3, 0.77])
    tau_eq = max(float(np.max(np.abs(optical_depth_from_alpha_m_inv(absorption_coefficient_cm_inv_to_m_inv(alpha_cm), L) -
                                      optical_depth_from_alpha_cm_inv(alpha_cm, 100 * L)) / np.maximum(optical_depth_from_alpha_cm_inv(alpha_cm, 100 * L), 1e-300)))
                 for L in [1.0, 1234.5, 5.0e4])
    a = 0.9
    n_tot = float(ideal_gas_number_density_per_cm3(ATM, 735.0))
    s_r = st(line626(), mode="planetary_renormalized", a=a)
    grid = np.linspace(9803.0, 9804.8, 181)
    sig = line_cross_section(grid, s_r, wing_cutoff_cm_inv=5.0)
    correct = absorption_coefficient_cm_inv(n_tot, sig)
    double = absorption_coefficient_cm_inv(a * n_tot, sig)
    m["number_density_max_rel_error_vs_oracle"] = nmax
    m["alpha_si_boundary"] = "alpha_m_inv = 100 * alpha_cm_inv (exact factor, tested)"
    m["optical_depth_cm_vs_m_max_rel_diff"] = tau_eq
    m["abundance_double_count_negative_control_ratio"] = float(np.max(double[correct > 0] / correct[correct > 0]))
    ok["n_alpha_tau"] = nmax <= 1e-14 and tau_eq <= 1e-15 and abs(m["abundance_double_count_negative_control_ratio"] - a) < 1e-14
    log(f"Number density max rel vs oracle {nmax:.3e}; tau cm-vs-m max rel {tau_eq:.3e}; double-count ratio {m['abundance_double_count_negative_control_ratio']:.15f} (= a = {a})")

    # --- single-line end-to-end oracle -----------------------------------------
    T, p, pc, Lcm = 735.0, 3.0e5, 2.85e5, 2.5e4
    ln = line626()
    Tn, Qn = TABLE.temperature_grid_k, TABLE.q_values
    i, j = int(np.searchsorted(Tn, T)), int(np.searchsorted(Tn, 296.0))
    qt_o = oracle_linear_interpolation(Tn[i - 1:i + 1], Qn[i - 1:i + 1], T)
    qr_o = oracle_linear_interpolation(Tn[j - 1:j + 1], Qn[j - 1:j + 1], 296.0)
    S_o = Decimal(ln.s_ref) * oracle_line_intensity_ratio(ln.nu0_cm_inv, ln.e_lower_cm_inv, T, qr_o, qt_o)
    sg_o = float(oracle_doppler_sigma_cm_inv(ln.nu0_cm_inv, T, ln.molar_mass_g_per_mol))
    gl_o = float(oracle_lorentz_hwhm_cm_inv(ln.gamma_air, ln.gamma_self, ln.n_air, T, p, pc))
    n_o = float(oracle_number_density_per_cm3(pc, T))
    s = st(ln, T, p, pc)
    g = np.array([ln.nu0_cm_inv + d for d in [0.0, 0.01, 0.1, 0.5, 2.0]])
    sig = line_cross_section(g, s, wing_cutoff_cm_inv=10.0)
    n_p = float(ideal_gas_number_density_per_cm3(pc, T))
    tau = optical_depth_from_alpha_cm_inv(absorption_coefficient_cm_inv(n_p, sig), Lcm)
    e2e = {"Q_T": abs(s.q_t / float(qt_o) - 1), "Q_ref": abs(s.q_ref / float(qr_o) - 1), "S_T": abs(s.s_t / float(S_o) - 1),
           "sigma_G": abs(s.sigma_g_cm_inv / sg_o - 1), "gamma_L": abs(s.gamma_l_cm_inv / gl_o - 1), "n": abs(n_p / n_o - 1)}
    prof = []
    for k in range(g.size):
        phi_o = oracle_voigt_convolution(g[k] - ln.nu0_cm_inv, sg_o, gl_o)
        prof.append(max(abs(sig[k] / (float(S_o) * phi_o) - 1), abs(tau[k] / (n_o * float(S_o) * phi_o * Lcm) - 1)))
    e2e["sigma_line_and_tau"] = max(prof)
    m["single_line_end_to_end_rel_errors"] = e2e
    ok["end_to_end"] = max(v for k, v in e2e.items() if k != "sigma_line_and_tau") <= 1e-13 and e2e["sigma_line_and_tau"] <= 1e-9
    log(f"Single-line end-to-end rel errors: {e2e}")

    # --- small line set ----------------------------------------------------------
    lines = fixture_lines + extra[1:]
    states = [st(x, 735.0, 2e5, 2e5) for x in lines]
    G = np.linspace(9800.0, 9810.0, 4001)
    tot = line_set_cross_section(G, states, wing_cutoff_cm_inv=5.0)
    summed = sum(line_cross_section(G, x, wing_cutoff_cm_inv=5.0) for x in states)
    perm = line_set_cross_section(G, states[::-1], wing_cutoff_cm_inv=5.0)
    dup = line_set_cross_section(G, states + [states[-2]], wing_cutoff_cm_inv=5.0) - tot
    far = [x for x in states if not (G[0] - 5.0 <= x.nu_center_cm_inv <= G[-1] + 5.0)]
    m["line_set"] = {
        "n_lines": len(states),
        "superposition_max_rel_diff": float(np.max(np.abs(tot - summed)) / np.max(tot)),
        "permutation_max_rel_diff": float(np.max(np.abs(tot - perm)) / np.max(tot)),
        "duplicate_line_max_rel_diff": float(np.max(np.abs(dup - line_cross_section(G, states[-2], wing_cutoff_cm_inv=5.0))) / np.max(tot)),
        "n_lines_outside_every_cutoff": len(far),
        "outside_lines_contribution_max": float(np.max(line_set_cross_section(G, far, wing_cutoff_cm_inv=5.0))) if far else 0.0,
        "line_mixing": "absent (independent-line superposition)",
    }
    ls = m["line_set"]
    ok["line_set"] = (ls["superposition_max_rel_diff"] <= 1e-14 and ls["permutation_max_rel_diff"] <= 1e-14
                      and ls["duplicate_line_max_rel_diff"] <= 1e-12 and ls["n_lines_outside_every_cutoff"] >= 3 and ls["outside_lines_contribution_max"] == 0.0)
    log(f"Line set: {ls}")

    # --- T100 bridge ---------------------------------------------------------------
    layers = [(735.0, 9.0e6, 8.7e6, 2.0e5), (500.0, 1.0e6, 9.6e5, 3.0e5), (300.0, 1.0e5, 9.6e4, 5.0e5)]
    grid = np.linspace(9800.0, 9810.0, 801)
    dtau = np.empty((3, grid.size))
    for k, (T, p, pc, L) in enumerate(layers):
        ss = [st(x, T, p, pc) for x in lines]
        a_m = absorption_coefficient_cm_inv_to_m_inv(absorption_coefficient_cm_inv(float(ideal_gas_number_density_per_cm3(pc, T)),
                                                                                    line_set_cross_section(grid, ss, wing_cutoff_cm_inv=5.0)))
        dtau[k] = optical_depth_from_alpha_m_inv(a_m, L / 100.0)
    res = thermal_absorption_upward(-0.8, dtau[::-1], planck_wavenumber_cm_inv(np.array([300.0, 500.0, 735.0]), grid),
                                    planck_wavenumber_cm_inv(735.0, grid))
    m["t100_bridge"] = {"dtau_shape": list(dtau.shape), "dtau_max": float(dtau.max()), "dtau_min": float(dtau.min()),
                        "toa_up_min": float(res.emergent_radiance.min()), "toa_up_max": float(res.emergent_radiance.max()),
                        "radiance_unit": "W m^-2 sr^-1 (cm^-1)^-1", "finite": bool(np.all(np.isfinite(res.intensity_at_boundaries))),
                        "note": "software bridge only; synthetic lines and layers; NOT an atmospheric spectroscopy validation"}
    ok["t100_bridge"] = m["t100_bridge"]["finite"] and dtau.min() >= 0 and dtau.max() > 0
    log(f"T100 bridge: {m['t100_bridge']}")

    all_passed = all(ok.values())
    m["checks"] = ok
    m["all_passed"] = all_passed
    m["hitemp_or_tips_data_used"] = False
    log(f"Checks: {ok}")
    log(f"Overall: {'PASS' if all_passed else 'FAIL'}")

    config = {"task": "T140", "source": "TASK_QUEUE.md T140; SPECTROSCOPY_SPEC.md §6-§10, §15",
              "inputs": "synthetic lines (tests/spectroscopy/fixtures + hand-specified 626 lines); synthetic Q(T)",
              "hitemp_or_tips_data": "none", "oracle_precision_digits": 50, "voigt_oracle": "numerical Gaussian*Lorentzian convolution (scipy.integrate.quad)"}
    cp = run_dir / "config.yaml"
    cp.write_text(json.dumps(config, indent=2) + "\n")
    (run_dir / "metrics.json").write_text(json.dumps(m, indent=2, default=str) + "\n")
    lock = REPO_ROOT / "conda-linux-64.lock"
    manifest = {
        "run_id": run_id, "date_utc": datetime.now(timezone.utc).isoformat(),
        "git_commit": git("rev-parse", "HEAD"), "git_dirty": bool(git("status", "--porcelain")),
        "git_dirty_note": "T140 source/test files present, uncommitted, at run time; committed immediately after, referencing this run_id.",
        "code_version": f"venus_rt {venus_rt.__version__}", "python_version": sys.version,
        "numpy_version": np.__version__, "scipy_version": scipy.__version__,
        "environment_lock_hash": sha256_of(lock) if lock.exists() else None,
        "dataset_product_ids": [], "raw_data_checksums": "N/A -- synthetic inputs only; no HITEMP/TIPS data",
        "configuration_hash": sha256_of(cp), "atmospheric_profile": None,
        "atmospheric_profile_note": "synthetic 3-layer bridge only", "spectroscopy_version": "synthetic lines (no database)",
        "cloud_model": None, "wavelength_grid": "9800-9810 cm^-1 synthetic grids", "vertical_layers": 3,
        "angular_streams": "single direction mu=-0.8 in the T100 bridge", "convergence_tolerance": None,
        "random_seed": None, "machine_platform": platform.platform(), "solver_mode": "independent_line_voigt_reference",
        "output_files": ["config.yaml", "metrics.json", "stdout.log", "manifest.json"],
    }
    (run_dir / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n")
    (run_dir / "stdout.log").write_text("\n".join(lines_out) + "\n")
    print(f"\nRun directory: {run_dir}")
    return 0 if all_passed else 1


if __name__ == "__main__":
    raise SystemExit(main())
