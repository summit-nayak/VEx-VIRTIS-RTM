#!/usr/bin/env python
"""T120 validation run: Planck spectral radiance + unit/Jacobian
validation (TASK_QUEUE.md T120, DECISIONS.md D051, THERMAL_RT_SPEC.md
§11-12).

Assembles the exact constants, the independent 50-digit `decimal`
oracle comparison, pointwise Jacobian identities, finite-band
representation invariance (incl. per-m/per-um and per-m^-1/per-cm^-1),
Stefan-Boltzmann and Wien-displacement checks, the RJ/Wien limits, the
two frozen regression points, vectorization, and the T100/T110 bridges
into one artifact (T120 instruction 39).

Usage::

    $HOME/miniforge3/envs/venus-rt/bin/python \\
        experiments/scripts/run_t120_planck_unit_validation.py

Writes ``results/runs/<run_id>/{manifest.json, config.yaml,
metrics.json, stdout.log}`` per CLAUDE.md §23.
"""

from __future__ import annotations

import hashlib
import json
import math
import platform
import subprocess
import sys
from datetime import datetime, timezone
from decimal import Decimal, localcontext
from pathlib import Path

import numpy as np
from scipy.optimize import brentq, minimize_scalar

REPO_ROOT = Path(__file__).resolve().parents[2]

import venus_rt  # noqa: E402
from venus_rt.physics.constants import (  # noqa: E402
    BOLTZMANN_CONSTANT_J_PER_K,
    PLANCK_CONSTANT_J_S,
    SPEED_OF_LIGHT_M_PER_S,
)
from venus_rt.rt.korkin_single_layer.quadrature import double_gauss_hemisphere_quadrature  # noqa: E402
from venus_rt.rt.thermal.absorption_only import thermal_absorption_downward, thermal_absorption_upward  # noqa: E402
from venus_rt.rt.thermal.planck import (  # noqa: E402
    PLANCK_REPRESENTATION_UNITS,
    planck_frequency_hz,
    planck_wavelength_m,
    planck_wavelength_um,
    planck_wavenumber_cm_inv,
    planck_wavenumber_m_inv,
)
from venus_rt.rt.thermal.surface_boundary import (  # noqa: E402
    lambertian_thermal_surface_from_flux,
    lambertian_thermal_surface_from_quadrature,
)
from venus_rt.validation.planck_oracle import (  # noqa: E402
    DEFAULT_PRECISION_DIGITS,
    oracle_exponent_wavelength_m,
    oracle_planck_frequency_hz,
    oracle_planck_wavelength_m,
    oracle_planck_wavenumber_m_inv,
)

# Exact SI defining constants, written independently of the production module.
H = 6.62607015e-34
C = 299792458.0
K_B = 1.380649e-23

UNDERFLOW_FLOOR = 1e-290
WIEN_B_SUPPLIED_M_K = 2.897771955e-3  # value supplied in the T120 task instruction
REGRESSION_300K_10UM = 9.9240333300707  # W m^-2 sr^-1 um^-1, supplied in T120 instruction 19
REGRESSION_735K_1P02UM = 0.499138700673  # W m^-2 sr^-1 um^-1, supplied in T120 instruction 20

APIS = {
    "planck_wavelength_m": planck_wavelength_m,
    "planck_wavelength_um": planck_wavelength_um,
    "planck_frequency_hz": planck_frequency_hz,
    "planck_wavenumber_m_inv": planck_wavenumber_m_inv,
    "planck_wavenumber_cm_inv": planck_wavenumber_cm_inv,
}


def rel_tol(x: float) -> float:
    """Pre-registered oracle tolerance (tests/analytic/test_thermal_planck.py)."""
    return 1e-14 * (1.0 + x)


def coord_in_api_units(api: str, wavelength_m: float) -> float:
    return {
        "planck_wavelength_m": wavelength_m,
        "planck_wavelength_um": wavelength_m * 1e6,
        "planck_frequency_hz": C / wavelength_m,
        "planck_wavenumber_m_inv": 1.0 / wavelength_m,
        "planck_wavenumber_cm_inv": 1.0 / wavelength_m / 100.0,
    }[api]


def oracle_in_api_units(api: str, T: float, coord: float) -> Decimal:
    with localcontext() as ctx:
        ctx.prec = DEFAULT_PRECISION_DIGITS
        Td, q = Decimal(float(T)), Decimal(float(coord))
        if api == "planck_wavelength_m":
            return oracle_planck_wavelength_m(Td, q)
        if api == "planck_wavelength_um":
            return oracle_planck_wavelength_m(Td, q * Decimal("1e-6")) * Decimal("1e-6")
        if api == "planck_frequency_hz":
            return oracle_planck_frequency_hz(Td, q)
        if api == "planck_wavenumber_m_inv":
            return oracle_planck_wavenumber_m_inv(Td, q)
        return oracle_planck_wavenumber_m_inv(Td, q * 100) * 100


def gl_integral(f, a, b, n=200):
    nodes, weights = np.polynomial.legendre.leggauss(n)
    x = 0.5 * (b - a) * nodes + 0.5 * (b + a)
    return 0.5 * (b - a) * float(np.dot(weights, f(x)))


def log_domain_integral(f, lo, hi, n_panels=400, n_nodes=20):
    edges = np.linspace(math.log(lo), math.log(hi), n_panels + 1)
    nodes, weights = np.polynomial.legendre.leggauss(n_nodes)
    total = 0.0
    for a, b in zip(edges[:-1], edges[1:]):
        u = 0.5 * (b - a) * nodes + 0.5 * (b + a)
        y = np.exp(u)
        total += 0.5 * (b - a) * float(np.dot(weights, f(y) * y))
    return total


def wien_peak_exponent(power: int) -> float:
    return brentq(lambda x: x + power * np.expm1(-x), 1.0, 10.0, xtol=1e-15, rtol=4 * np.finfo(float).eps)


def git_commit() -> str | None:
    try:
        return subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=REPO_ROOT, text=True).strip()
    except Exception:
        return None


def git_dirty() -> bool | None:
    try:
        out = subprocess.check_output(["git", "status", "--porcelain"], cwd=REPO_ROOT, text=True)
        return bool(out.strip())
    except Exception:
        return None


def sha256_of(path: Path) -> str:
    return "sha256:" + hashlib.sha256(path.read_bytes()).hexdigest()


def main() -> int:
    run_id = "T120_planck_unit_validation_" + datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    run_dir = REPO_ROOT / "results" / "runs" / run_id
    run_dir.mkdir(parents=True, exist_ok=False)

    log_lines: list[str] = []

    def log(msg: str) -> None:
        print(msg)
        log_lines.append(msg)

    log(f"T120 validation run {run_id}")
    log("Planck spectral radiance + unit/Jacobian validation (TASK_QUEUE.md T120).")
    metrics: dict = {}

    # --- constants -------------------------------------------------------
    metrics["constants"] = {
        "h_J_s": repr(PLANCK_CONSTANT_J_S),
        "c_m_per_s": repr(SPEED_OF_LIGHT_M_PER_S),
        "k_B_J_per_K": repr(BOLTZMANN_CONSTANT_J_PER_K),
        "source": "SI defining constants (exact since 2019-05-20), venus_rt.physics.constants",
    }
    constants_ok = (PLANCK_CONSTANT_J_S, SPEED_OF_LIGHT_M_PER_S, BOLTZMANN_CONSTANT_J_PER_K) == (H, C, K_B)
    metrics["constants_exact_match"] = constants_ok
    log(f"Constants: h={PLANCK_CONSTANT_J_S!r}, c={SPEED_OF_LIGHT_M_PER_S!r}, k_B={BOLTZMANN_CONSTANT_J_PER_K!r} "
        f"exact={constants_ok}")
    metrics["representation_units"] = {k: dict(v) for k, v in PLANCK_REPRESENTATION_UNITS.items()}

    # --- high-precision oracle ------------------------------------------
    temps = np.geomspace(50.0, 10000.0, 13)
    wls = np.geomspace(0.1e-6, 1e-2, 51)
    oracle = {}
    oracle_ok = True
    for api, f in APIS.items():
        coords = np.array([coord_in_api_units(api, w) for w in wls])
        B = f(temps, coords)
        max_rel = max_rel_x_le_50 = max_norm = 0.0
        n_cmp = n_under = 0
        worst = None
        for i, T in enumerate(temps):
            for j, w in enumerate(wls):
                ref = oracle_in_api_units(api, T, coords[j])
                x = float(oracle_exponent_wavelength_m(T, w))
                if ref < Decimal(UNDERFLOW_FLOOR):
                    n_under += 1
                    oracle_ok &= 0.0 <= B[i, j] <= UNDERFLOW_FLOOR
                    continue
                rel = float(abs((Decimal(float(B[i, j])) - ref) / ref))
                n_cmp += 1
                oracle_ok &= rel <= rel_tol(x)
                if rel > max_rel:
                    max_rel, worst = rel, {"T_K": float(T), "wavelength_m": float(w), "x": x}
                if x <= 50.0:
                    max_rel_x_le_50 = max(max_rel_x_le_50, rel)
                max_norm = max(max_norm, rel / (1.0 + x))
        oracle[api] = {
            "n_compared": n_cmp,
            "n_underflow_points": n_under,
            "max_rel_error": max_rel,
            "max_rel_error_x_le_50": max_rel_x_le_50,
            "max_rel_error_over_1_plus_x": max_norm,
            "worst_point": worst,
        }
        log(f"Oracle {api}: n={n_cmp} (+{n_under} underflow), max rel {max_rel:.3e}, "
            f"max rel (x<=50) {max_rel_x_le_50:.3e}, max rel/(1+x) {max_norm:.3e}")
    metrics["oracle"] = {
        "precision_digits": DEFAULT_PRECISION_DIGITS,
        "grid": "T geomspace(50,10000,13) K x lambda geomspace(0.1um,1cm,51), each API at the equivalent coordinate",
        "tolerance": "rel_err <= 1e-14*(1+x) (pre-registered)",
        "per_api": oracle,
        "passed": bool(oracle_ok),
    }

    # --- regression points ----------------------------------------------
    b300 = float(planck_wavelength_um(300.0, 10.0))
    o300 = float(oracle_in_api_units("planck_wavelength_um", 300.0, 10.0))
    b735 = float(planck_wavelength_um(735.0, 1.02))
    o735 = float(oracle_in_api_units("planck_wavelength_um", 735.0, 1.02))
    metrics["regression_300K_10um"] = {
        "production": b300, "oracle": o300, "supplied": REGRESSION_300K_10UM,
        "rel_err_vs_oracle": abs(b300 / o300 - 1), "rel_err_vs_supplied": abs(b300 / REGRESSION_300K_10UM - 1),
        "unit": "W m^-2 sr^-1 um^-1",
    }
    metrics["regression_735K_1p02um_planck_only"] = {
        "production": b735, "oracle": o735, "supplied": REGRESSION_735K_1P02UM,
        "rel_err_vs_oracle": abs(b735 / o735 - 1), "rel_err_vs_supplied": abs(b735 / REGRESSION_735K_1P02UM - 1),
        "unit": "W m^-2 sr^-1 um^-1",
        "note": "Planck-function regression point only; NOT a Venus surface radiance (no emissivity, no atmosphere).",
    }
    log(f"Regression 300 K / 10 um: {b300!r} (oracle {o300!r}, supplied {REGRESSION_300K_10UM})")
    log(f"Regression 735 K / 1.02 um (Planck only): {b735!r} (oracle {o735!r}, supplied {REGRESSION_735K_1P02UM})")
    regression_ok = (
        metrics["regression_300K_10um"]["rel_err_vs_oracle"] < 1e-14
        and metrics["regression_300K_10um"]["rel_err_vs_supplied"] < 1e-13
        and metrics["regression_735K_1p02um_planck_only"]["rel_err_vs_oracle"] < 1e-13
        and metrics["regression_735K_1p02um_planck_only"]["rel_err_vs_supplied"] < 1e-11
    )

    # --- pointwise Jacobians --------------------------------------------
    jac = {"nu_vs_lambda": 0.0, "sigma_vs_lambda": 0.0, "sigma_vs_nu": 0.0, "cm_inv_vs_m_inv": 0.0, "um_vs_m": 0.0}
    jac_raw = dict.fromkeys(jac, 0.0)
    for T in [50.0, 150.0, 300.0, 735.0, 2000.0, 10000.0]:
        for lam in np.geomspace(0.1e-6, 1e-2, 97):
            x = H * C / (lam * K_B * T)
            b_lam = float(planck_wavelength_m(T, lam))
            if b_lam < UNDERFLOW_FLOOR:
                continue
            b_nu = float(planck_frequency_hz(T, C / lam))
            b_sig = float(planck_wavenumber_m_inv(T, 1.0 / lam))
            b_cm = float(planck_wavenumber_cm_inv(T, 1.0 / lam / 100.0))
            b_um = float(planck_wavelength_um(T, lam * 1e6))
            pairs = {
                "nu_vs_lambda": (b_nu, b_lam * lam**2 / C),
                "sigma_vs_lambda": (b_sig, b_lam * lam**2),
                "sigma_vs_nu": (b_sig, C * b_nu),
                "cm_inv_vs_m_inv": (b_cm, 100.0 * b_sig),
                "um_vs_m": (b_um, 1e-6 * b_lam),
            }
            for k, (a, b) in pairs.items():
                e = abs(a / b - 1.0)
                jac_raw[k] = max(jac_raw[k], e)
                jac[k] = max(jac[k], e / (1.0 + x))
    jac_ok = all(v <= 1e-14 for v in jac.values())
    metrics["pointwise_jacobian"] = {"max_rel_error": jac_raw, "max_rel_error_over_1_plus_x": jac, "passed": jac_ok}
    log(f"Pointwise Jacobian max rel error: {jac_raw}")
    log(f"Pointwise Jacobian max rel/(1+x): {jac}")

    # --- finite-band invariance -----------------------------------------
    bands = [(735.0, 1.00e-6, 1.05e-6), (735.0, 1.0e-6, 1.3e-6), (300.0, 8e-6, 12e-6), (150.0, 5e-6, 50e-6),
             (5000.0, 0.3e-6, 0.8e-6)]
    band_rows = []
    band_max = um_max = cm_max = 0.0
    neg_um, neg_cm = [], []
    for T, l1, l2 in bands:
        vals = {
            "lambda_m": gl_integral(lambda l: planck_wavelength_m(T, l), l1, l2),
            "lambda_um": gl_integral(lambda l: planck_wavelength_um(T, l), l1 * 1e6, l2 * 1e6),
            "nu_hz": gl_integral(lambda v: planck_frequency_hz(T, v), C / l2, C / l1),
            "sigma_m_inv": gl_integral(lambda s: planck_wavenumber_m_inv(T, s), 1 / l2, 1 / l1),
            "sigma_cm_inv": gl_integral(lambda s: planck_wavenumber_cm_inv(T, s), 1 / l2 / 100, 1 / l1 / 100),
        }
        ref = vals["lambda_m"]
        dev = max(abs(v / ref - 1) for v in vals.values())
        band_max = max(band_max, dev)
        um_max = max(um_max, abs(vals["lambda_um"] / vals["lambda_m"] - 1))
        cm_max = max(cm_max, abs(vals["sigma_cm_inv"] / vals["sigma_m_inv"] - 1))
        neg_um.append(gl_integral(lambda l: planck_wavelength_m(T, l * 1e-6), l1 * 1e6, l2 * 1e6) / ref)
        neg_cm.append(vals["sigma_m_inv"] / gl_integral(lambda s: planck_wavenumber_m_inv(T, s * 100), 1 / l2 / 100, 1 / l1 / 100))
        band_rows.append({"T_K": T, "lambda1_m": l1, "lambda2_m": l2, "band_radiance_W_m2_sr": vals,
                          "max_rel_deviation": dev})
        log(f"Band T={T} K [{l1*1e6:g},{l2*1e6:g}] um: L={ref:.12e} W m^-2 sr^-1, max rel dev {dev:.3e}")
    band_ok = band_max < 1e-12 and um_max < 1e-12 and cm_max < 1e-12
    neg_ok = all(abs(r / 1e6 - 1) < 1e-10 for r in neg_um) and all(abs(r / 100 - 1) < 1e-10 for r in neg_cm)
    metrics["finite_band"] = {
        "bands": band_rows,
        "max_rel_deviation_all_representations": band_max,
        "per_m_vs_per_um_max_rel": um_max,
        "per_m_inv_vs_per_cm_inv_max_rel": cm_max,
        "negative_control_per_m_over_um_ratio": neg_um,
        "negative_control_unscaled_cm_inv_ratio": neg_cm,
        "passed": band_ok and neg_ok,
    }
    log(f"Band invariance: max rel {band_max:.3e}; per-m vs per-um {um_max:.3e}; per-m^-1 vs per-cm^-1 {cm_max:.3e}")
    log(f"Negative controls: per-m density over um coordinate ratio {neg_um[0]:.6g}; "
        f"unscaled cm^-1 density ratio {neg_cm[0]:.6g}")

    # --- Stefan-Boltzmann -------------------------------------------------
    sb = 2.0 * math.pi**5 * K_B**4 / (15.0 * H**3 * C**2)
    sb_rows = {}
    sb_max = 0.0
    lo, hi = 1e-9, 1.0
    for T in [100.0, 300.0, 735.0, 1000.0, 5772.0]:
        exp_val = sb * T**4 / math.pi
        i_lam = log_domain_integral(lambda l: planck_wavelength_m(T, l), lo, hi)
        i_nu = log_domain_integral(lambda v: planck_frequency_hz(T, v), C / hi, C / lo)
        i_cm = log_domain_integral(lambda s: planck_wavenumber_cm_inv(T, s), 1 / hi / 100, 1 / lo / 100)
        errs = {"lambda": abs(i_lam / exp_val - 1), "nu": abs(i_nu / exp_val - 1), "sigma_cm_inv": abs(i_cm / exp_val - 1)}
        sb_rows[str(T)] = {"expected_sigmaT4_over_pi": exp_val, "rel_err": errs}
        sb_max = max(sb_max, *errs.values())
        log(f"Stefan-Boltzmann T={T} K: rel err lambda {errs['lambda']:.3e}, nu {errs['nu']:.3e}, "
            f"cm^-1 {errs['sigma_cm_inv']:.3e}")
    metrics["stefan_boltzmann"] = {
        "sigma_SB_derived_W_m2_K4": sb,
        "route": "derived: 2*pi^5*k_B^4/(15*h^3*c^2) from exact h, c, k_B (no tabulated value)",
        "integration_domain_lambda_m": [lo, hi],
        "per_temperature": sb_rows,
        "max_rel_error": sb_max,
        "passed": sb_max < 1e-10,
    }

    # --- Wien displacement -------------------------------------------------
    x5, x3 = wien_peak_exponent(5), wien_peak_exponent(3)
    b_derived = H * C / (K_B * x5)
    peaks = {}
    wien_num_max = 0.0
    for T in [100.0, 300.0, 735.0, 1000.0, 5772.0]:
        res = minimize_scalar(lambda u: -float(planck_wavelength_m(T, math.exp(u))),
                              bounds=(math.log(0.1e-6), math.log(1e-2)), method="bounded", options={"xatol": 1e-12})
        lt = math.exp(res.x) * T
        peaks[str(T)] = lt
        wien_num_max = max(wien_num_max, abs(lt / b_derived - 1))
    ratio = x5 / x3
    metrics["wien_displacement"] = {
        "x_peak_B_lambda": x5, "x_peak_B_nu": x3,
        "b_derived_m_K": b_derived, "b_supplied_m_K": WIEN_B_SUPPLIED_M_K,
        "b_derived_vs_supplied_rel": abs(b_derived / WIEN_B_SUPPLIED_M_K - 1),
        "numerical_lambda_max_times_T_m_K": peaks,
        "numerical_vs_derived_max_rel": wien_num_max,
        "lambda_of_B_nu_peak_over_lambda_of_B_lambda_peak": ratio,
        "note": "B_lambda and B_nu peak at different physical wavelengths; density maxima are not coordinate invariant.",
    }
    wien_ok = metrics["wien_displacement"]["b_derived_vs_supplied_rel"] < 2e-10 and wien_num_max < 1e-6
    log(f"Wien: b derived {b_derived!r} m K (supplied {WIEN_B_SUPPLIED_M_K}), numerical peak max rel {wien_num_max:.3e}; "
        f"lambda(nu_peak)/lambda_peak = {ratio:.6f}")

    # --- RJ / Wien limits ---------------------------------------------------
    T = 300.0
    rj = {}
    for x in [1e-1, 1e-2, 1e-4, 1e-6, 1e-8]:
        nu = x * K_B * T / H
        rj[str(x)] = float(planck_frequency_hz(T, nu)) / (2 * K_B * T * nu**2 / C**2) - 1.0
    wl = {}
    for x in [20.0, 40.0, 100.0, 300.0]:
        nu = x * K_B * 735.0 / H
        wl[str(x)] = float(planck_frequency_hz(735.0, nu)) / (2 * H * nu**3 / C**2 * math.exp(-x)) - 1.0
    rj_ok = all(abs(v - (-float(k) / 2 + float(k) ** 2 / 12)) <= float(k) ** 4 + 1e-14 for k, v in rj.items())
    wl_ok = all(abs(v - math.exp(-float(k))) <= 2 * math.exp(-2 * float(k)) + rel_tol(float(k)) for k, v in wl.items())
    metrics["rayleigh_jeans_B_over_BRJ_minus_1"] = rj
    metrics["wien_limit_B_over_BW_minus_1"] = wl
    log(f"RJ limit B/B_RJ-1 (expected ~ -x/2): {rj}")
    log(f"Wien limit B/B_W-1 (expected ~ e^-x): {wl}")

    # --- vectorization -----------------------------------------------------
    tprof = np.array([150.0, 250.0, 300.0, 500.0, 735.0])
    grid = np.geomspace(0.8, 50.0, 23)
    Bv = planck_wavelength_um(tprof, grid)
    Bs = np.array([[float(planck_wavelength_um(t, g)) for g in grid] for t in tprof])
    vec_err = float(np.max(np.abs(Bv / Bs - 1)))
    metrics["vectorization_max_rel_vs_scalar"] = vec_err
    log(f"Vectorization (5 T x 23 lambda) vs scalar calls: max rel {vec_err:.3e}")

    # --- bridges --------------------------------------------------------------
    wl_um = np.array([1.02, 1.10, 1.18, 2.3, 4.0, 10.0])
    B_s = planck_wavelength_um(735.0, wl_um)
    s_black = lambertian_thermal_surface_from_flux(1.0, B_s, np.linspace(0.0, 5.0, wl_um.size))
    up = thermal_absorption_upward(-0.6, np.zeros((1, wl_um.size)), np.zeros((1, wl_um.size)), s_black.I_up_surface)
    eps = np.array([0.95, 0.9, 0.85, 0.8, 0.7, 0.5])
    s_grey = lambertian_thermal_surface_from_flux(eps, B_s, np.zeros(wl_um.size))
    metrics["bridge_t110_black_surface_max_abs_error"] = float(np.max(np.abs(s_black.I_up_surface - B_s)))
    metrics["bridge_t110_black_surface_vacuum_toa_max_abs_error"] = float(np.max(np.abs(up.emergent_radiance - B_s)))
    metrics["bridge_t110_grey_no_downwelling_max_abs_error"] = float(np.max(np.abs(s_grey.I_up_surface - eps * B_s)))
    log(f"T110 bridge: black {metrics['bridge_t110_black_surface_max_abs_error']!r}, "
        f"vacuum TOA {metrics['bridge_t110_black_surface_vacuum_toa_max_abs_error']!r}, "
        f"grey {metrics['bridge_t110_grey_no_downwelling_max_abs_error']!r}")

    tl = np.array([230.0, 300.0, 400.0, 520.0, 650.0, 735.0])
    src = planck_wavelength_um(tl, wl_um)
    dtau = np.random.default_rng(120).uniform(0.0, 1.5, size=src.shape)
    rd = thermal_absorption_downward(0.7, dtau, src, np.zeros(wl_um.size))
    ru = thermal_absorption_upward(-0.7, dtau, src, B_s)
    sig_cm = 1e4 / wl_um
    jac_um_cm = 1e-4 * wl_um**2
    ru_cm = thermal_absorption_upward(-0.7, dtau, planck_wavenumber_cm_inv(tl, sig_cm), planck_wavenumber_cm_inv(735.0, sig_cm))
    t100_unit = float(np.max(np.abs(ru_cm.intensity_at_boundaries / (jac_um_cm * ru.intensity_at_boundaries) - 1)))
    t100_ok = (
        src.shape == (6, 6)
        and all(np.all(np.isfinite(r.intensity_at_boundaries)) and np.all(r.intensity_at_boundaries >= 0) for r in (rd, ru))
        and t100_unit < 1e-12
    )
    metrics["bridge_t100"] = {
        "source_shape": list(src.shape),
        "toa_up_W_m2_sr_um": ru.emergent_radiance.tolist(),
        "boa_down_W_m2_sr_um": rd.emergent_radiance.tolist(),
        "per_cm_inv_vs_per_um_through_transport_max_rel": t100_unit,
        "passed": bool(t100_ok),
    }
    log(f"T100 bridge: source shape {src.shape}, finite/non-negative; per-cm^-1 vs per-um through transport "
        f"max rel {t100_unit:.3e}")

    # --- full isothermal T100+T110+T120 equilibrium ---------------------------
    eq_max = 0.0
    q = double_gauss_hemisphere_quadrature(4)
    for api in ["planck_wavelength_um", "planck_wavenumber_cm_inv", "planck_frequency_hz"]:
        coord = np.array([coord_in_api_units(api, w * 1e-6) for w in wl_um])
        dt = np.random.default_rng(34).uniform(0.0, 3.0, size=(7, coord.size))
        dt[2] = 0.0
        dt[5] *= 50.0
        B = APIS[api](735.0, coord)
        srcs = APIS[api](np.full(7, 735.0), coord)
        for e in [0.0, 0.3, 0.7, 1.0]:
            fields = []
            Idb = np.empty((q.mu_hemisphere.size, coord.size))
            for j, mu in enumerate(q.mu_hemisphere):
                r = thermal_absorption_downward(float(mu), dt, srcs, B)
                fields.append(r.intensity_at_boundaries)
                Idb[j] = r.emergent_radiance
            sf = lambertian_thermal_surface_from_quadrature(np.full(coord.size, e), B, q.mu_hemisphere, q.w_hemisphere, Idb)
            for mu in q.mu_hemisphere:
                fields.append(thermal_absorption_upward(-float(mu), dt, srcs, sf.I_up_surface).intensity_at_boundaries)
            fields.append(sf.I_up_surface[None, :])
            fields.append((sf.F_down / np.pi)[None, :])
            for fld in fields:
                eq_max = max(eq_max, float(np.max(np.abs(fld / B - 1))))
    metrics["isothermal_t100_t110_t120_equilibrium_max_rel_error"] = eq_max
    log(f"Isothermal T100+T110+T120 equilibrium (3 representations x 4 emissivities, 7 layers incl. vacuum/thick): "
        f"max rel {eq_max:.3e}")

    all_passed = bool(
        constants_ok and oracle_ok and regression_ok and jac_ok and metrics["finite_band"]["passed"]
        and metrics["stefan_boltzmann"]["passed"] and wien_ok and rj_ok and wl_ok and vec_err <= 1e-15
        and metrics["bridge_t110_black_surface_max_abs_error"] == 0.0
        and metrics["bridge_t110_black_surface_vacuum_toa_max_abs_error"] == 0.0
        and metrics["bridge_t110_grey_no_downwelling_max_abs_error"] == 0.0
        and t100_ok and eq_max < 1e-13
    )
    log(f"Overall: {'PASS' if all_passed else 'FAIL'}")

    config = {
        "task": "T120",
        "source": "TASK_QUEUE.md T120; THERMAL_RT_SPEC.md §11-12",
        "oracle_precision_digits": DEFAULT_PRECISION_DIGITS,
        "oracle_tolerance": "rel_err <= 1e-14*(1+x)",
        "oracle_grid": {"T_K": [50.0, 10000.0, 13], "lambda_m": [1e-7, 1e-2, 51]},
        "band_quadrature": "Gauss-Legendre, 200 nodes",
        "stefan_boltzmann_quadrature": "composite Gauss-Legendre in ln(coordinate), 400 panels x 20 nodes, lambda in [1e-9, 1] m",
        "equilibrium_quadrature": "double-Gauss ng1=4 (T030C numeric convention)",
    }
    config_path = run_dir / "config.yaml"
    config_path.write_text(json.dumps(config, indent=2) + "\n")

    metrics["all_passed"] = all_passed
    (run_dir / "metrics.json").write_text(json.dumps(metrics, indent=2, default=str) + "\n")

    lock_path = REPO_ROOT / "conda-linux-64.lock"
    manifest = {
        "run_id": run_id,
        "date_utc": datetime.now(timezone.utc).isoformat(),
        "git_commit": git_commit(),
        "git_dirty": git_dirty(),
        "git_dirty_note": (
            "T120 source/test files were present, uncommitted, in the working tree at run time; "
            "they are committed immediately after this run, referencing this run_id."
        ),
        "code_version": f"venus_rt {venus_rt.__version__}",
        "python_version": sys.version,
        "numpy_version": np.__version__,
        "environment_lock_hash": sha256_of(lock_path) if lock_path.exists() else None,
        "dataset_product_ids": [],
        "raw_data_checksums": "N/A -- no external dataset, analytic/high-precision validation only",
        "configuration_hash": sha256_of(config_path),
        "atmospheric_profile": None,
        "atmospheric_profile_note": "N/A -- synthetic layer temperatures in bridge tests only, no Venus atmosphere",
        "spectroscopy_version": None,
        "spectroscopy_version_note": "N/A -- Planck function only, no absorption coefficients",
        "cloud_model": None,
        "wavelength_grid": "see config.yaml (oracle grid 0.1 um - 1 cm)",
        "vertical_layers": None,
        "vertical_layers_note": "synthetic (6-7 layers) in bridge cases only",
        "angular_streams": "double-Gauss ng1=4 in the equilibrium bridge",
        "convergence_tolerance": None,
        "convergence_tolerance_note": "N/A -- closed-form function, no iteration",
        "random_seed": "numpy default_rng seeds 120, 34 (bridge optical depths only)",
        "machine_platform": platform.platform(),
        "solver_mode": "planck_spectral_radiance_reference",
        "output_files": ["config.yaml", "metrics.json", "stdout.log", "manifest.json"],
    }
    (run_dir / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n")
    (run_dir / "stdout.log").write_text("\n".join(log_lines) + "\n")

    print(f"\nRun directory: {run_dir}")
    return 0 if all_passed else 1


if __name__ == "__main__":
    raise SystemExit(main())
