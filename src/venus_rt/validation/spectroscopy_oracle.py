"""Independent oracles for the T140 CO2 line-by-line kernel, for
validation only (DECISIONS.md D053).

Nothing here imports `venus_rt.spectroscopy` or `venus_rt.physics`. The
exact SI constants are carried as their own decimal strings, as in
`planck_oracle`.

* `decimal` (50 significant digits): linear Q interpolation, S(T)/S_ref,
  Doppler sigma_G, Lorentz gamma_L, ideal-gas number density.
* Voigt: direct numerical CONVOLUTION of a normalized Gaussian with a
  normalized Lorentzian, ``V(x) = ∫ G(t) L(x − t) dt``, by adaptive
  quadrature (`scipy.integrate.quad`). This never uses the Faddeeva
  function, so it is independent of the production `wofz` route.
"""

from __future__ import annotations

import math
from decimal import Decimal, localcontext

from scipy.integrate import quad

__all__ = [
    "PRECISION_DIGITS",
    "oracle_linear_interpolation",
    "oracle_line_intensity_ratio",
    "oracle_doppler_sigma_cm_inv",
    "oracle_lorentz_hwhm_cm_inv",
    "oracle_number_density_per_cm3",
    "oracle_voigt_convolution",
    "oracle_gaussian",
    "oracle_lorentzian",
    "NIST_ATOMIC_MASS_U",
    "oracle_co2_molar_mass_g_per_mol",
]

PRECISION_DIGITS = 50

_H = "6.62607015e-34"
_C = "299792458"
_K = "1.380649e-23"
_NA = "6.02214076e23"
_ATM_PA = "101325"
_T_REF = "296"


def _d(x) -> Decimal:
    return x if isinstance(x, Decimal) else Decimal(float(x)) if not isinstance(x, str) else Decimal(x)


def oracle_linear_interpolation(t_nodes, q_nodes, t) -> Decimal:
    """Linear interpolation written from scratch (no numpy), in Decimal."""
    with localcontext() as ctx:
        ctx.prec = PRECISION_DIGITS
        T = _d(t)
        tn = [_d(v) for v in t_nodes]
        qn = [_d(v) for v in q_nodes]
        if T < tn[0] or T > tn[-1]:
            raise ValueError("outside table")
        for i in range(len(tn) - 1):
            if tn[i] <= T <= tn[i + 1]:
                w = (T - tn[i]) / (tn[i + 1] - tn[i])
                return qn[i] + w * (qn[i + 1] - qn[i])
        raise AssertionError("unreachable")


def oracle_line_intensity_ratio(nu0, e_lower, temperature_k, q_ref, q_t) -> Decimal:
    """S(T)/S_ref from the HITRAN expression, evaluated directly (not in
    the log domain) at 50 digits."""
    with localcontext() as ctx:
        ctx.prec = PRECISION_DIGITS
        c2 = Decimal(_H) * Decimal(_C) / Decimal(_K) * 100  # cm K
        nu, E, T, Tr = _d(nu0), _d(e_lower), _d(temperature_k), Decimal(_T_REF)
        boltz = (-c2 * E * (1 / T - 1 / Tr)).exp()
        stim = (1 - (-c2 * nu / T).exp()) / (1 - (-c2 * nu / Tr).exp())
        return _d(q_ref) / _d(q_t) * boltz * stim


def oracle_doppler_sigma_cm_inv(nu0, temperature_k, molar_mass_g_per_mol) -> Decimal:
    """sigma_G = nu0/c · sqrt(k T N_A / (M · 1e-3))."""
    with localcontext() as ctx:
        ctx.prec = PRECISION_DIGITS
        m = _d(molar_mass_g_per_mol) / 1000 / Decimal(_NA)
        return _d(nu0) / Decimal(_C) * (Decimal(_K) * _d(temperature_k) / m).sqrt()


def oracle_lorentz_hwhm_cm_inv(gamma_air, gamma_self, n_air, temperature_k, p_total_pa, p_co2_pa) -> Decimal:
    with localcontext() as ctx:
        ctx.prec = PRECISION_DIGITS
        atm = Decimal(_ATM_PA)
        p_bg = (_d(p_total_pa) - _d(p_co2_pa)) / atm
        p_s = _d(p_co2_pa) / atm
        factor = (Decimal(_T_REF) / _d(temperature_k)) ** _d(n_air)
        return factor * (_d(gamma_air) * p_bg + _d(gamma_self) * p_s)


def oracle_number_density_per_cm3(pressure_pa, temperature_k) -> Decimal:
    """n = p / (k_B T), m^-3 -> cm^-3 by dividing by 10^6."""
    with localcontext() as ctx:
        ctx.prec = PRECISION_DIGITS
        return _d(pressure_pa) / (Decimal(_K) * _d(temperature_k)) / Decimal(10) ** 6


def oracle_gaussian(x: float, sigma: float) -> float:
    return math.exp(-0.5 * (x / sigma) ** 2) / (sigma * math.sqrt(2.0 * math.pi))


def oracle_lorentzian(x: float, gamma: float) -> float:
    return gamma / math.pi / (x * x + gamma * gamma)


def oracle_voigt_convolution(x: float, sigma: float, gamma: float, *, epsrel: float = 1e-13) -> float:
    """``∫ G(t) L(x − t) dt`` over t in [-40 sigma, 40 sigma] (the Gaussian
    is below 1e-340 of its peak beyond), split at the Lorentz peak t = x
    when it lies inside, by adaptive Gauss-Kronrod quadrature."""
    if sigma <= 0.0 or gamma <= 0.0:
        raise ValueError("oracle requires sigma > 0 and gamma > 0")
    a, b = -40.0 * sigma, 40.0 * sigma

    def f(t):
        return oracle_gaussian(t, sigma) * oracle_lorentzian(x - t, gamma)

    pts = sorted({p for p in (x - 10 * gamma, x, x + 10 * gamma, 0.0) if a < p < b})
    edges = [a, *pts, b]
    total = 0.0
    for lo, hi in zip(edges[:-1], edges[1:]):
        val, _ = quad(f, lo, hi, epsabs=0.0, epsrel=epsrel, limit=500)
        total += val
    return total


# T160 (DECISIONS.md D057): isotope relative atomic masses (u) from NIST,
# "Atomic Weights and Isotopic Compositions for All Elements"
# (https://physics.nist.gov/cgi-bin/Compositions/stand_alone.pl?ele=C and ?ele=O,
# accessed 2026-09-25; page hashes in
# literature/files/PROVENANCE_spectroscopy_web_sources_2026-09-23.md).
# Uncertainties in the last digits (NIST): 13C (23), 16O (17), 17O (69), 18O (76);
# 12C is exact by definition.
NIST_ATOMIC_MASS_U = {
    "12C": "12",
    "13C": "13.00335483507",
    "16O": "15.99491461957",
    "17O": "16.99913175650",
    "18O": "17.99915961286",
}


def oracle_co2_molar_mass_g_per_mol(afgl_code: str) -> Decimal:
    """Molar mass of the CO2 isotopologue with AFGL code ``"OCO"``
    (e.g. ``"626"`` = 16O 12C 16O), built from the NIST atomic masses:
    O digits 6/7/8 -> 16O/17O/18O, C digit 2/3 -> 12C/13C. Neutral-atom
    masses summed, molecular binding energy neglected (~1e-9 u), molar-mass
    constant taken as 1 g/mol (the SI value differs by 3.5e-10 relative)."""
    o = {"6": "16O", "7": "17O", "8": "18O"}
    c = {"2": "12C", "3": "13C"}
    if len(afgl_code) != 3 or afgl_code[0] not in o or afgl_code[1] not in c or afgl_code[2] not in o:
        raise ValueError(f"not a CO2 AFGL code: {afgl_code!r}")
    with localcontext() as ctx:
        ctx.prec = PRECISION_DIGITS
        return (Decimal(NIST_ATOMIC_MASS_U[o[afgl_code[0]]]) + Decimal(NIST_ATOMIC_MASS_U[c[afgl_code[1]]])
                + Decimal(NIST_ATOMIC_MASS_U[o[afgl_code[2]]]))
