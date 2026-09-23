"""Doppler (Gaussian) and Lorentz (pressure) line widths (T140,
SPECTROSCOPY_SPEC.md §7-§9, DECISIONS.md D053).

Doppler: the STORED parameter is the Gaussian standard deviation

    sigma_G = (nu0 / c) · sqrt(k_B T / m),   m = M[g/mol] · 1e-3 / N_A,

with c in m/s and sqrt(k_B T/m) in m/s, so sigma_G has the unit of nu0
(cm^-1). The Gaussian HWHM ``sigma_G · sqrt(2 ln 2)`` is for reporting
only (`doppler_hwhm_from_sigma`) and never re-enters as sigma.

Lorentz (BASELINE, HITRAN form), HWHM in cm^-1:

    gamma_L = (T_ref/T)^{n_air} · [gamma_air · p_background_atm + gamma_self · p_co2_atm],
    p_background = p_total − p_co2,  p_atm = p_pa / 101325.

Applying n_air to the self width is the T130 BASELINE LIMITATION (the
HITEMP 160-character record has no n_self); it is not validated Venus
high-pressure self-broadening. There is no separate self-temperature
exponent, and no pressure shift (nu_center = nu0, SPECTROSCOPY_SPEC.md §9).
"""

from __future__ import annotations

import math

import numpy as np

from venus_rt.physics.constants import BOLTZMANN_CONSTANT_J_PER_K, SPEED_OF_LIGHT_M_PER_S
from venus_rt.spectroscopy.units import HITRAN_REFERENCE_TEMPERATURE_K, molecular_mass_kg, pressure_pa_to_atm

__all__ = [
    "GAUSSIAN_HWHM_PER_SIGMA",
    "doppler_sigma_cm_inv",
    "doppler_hwhm_from_sigma",
    "lorentz_hwhm_cm_inv",
]

GAUSSIAN_HWHM_PER_SIGMA = math.sqrt(2.0 * math.log(2.0))


def doppler_sigma_cm_inv(nu0_cm_inv, temperature_k, molar_mass_g_per_mol) -> np.ndarray:
    """Gaussian standard deviation sigma_G (cm^-1) of the Doppler profile.
    `molar_mass_g_per_mol` must be the line's own isotopologue mass."""
    nu0 = np.asarray(nu0_cm_inv, dtype=float)
    if not np.all(np.isfinite(nu0)) or np.any(nu0 <= 0.0):
        raise ValueError("nu0_cm_inv must be finite and > 0")
    T = np.asarray(temperature_k, dtype=float)
    if not np.all(np.isfinite(T)) or np.any(T <= 0.0):
        raise ValueError("temperature_k must be finite and > 0")
    m = molecular_mass_kg(molar_mass_g_per_mol)
    return nu0 / SPEED_OF_LIGHT_M_PER_S * np.sqrt(BOLTZMANN_CONSTANT_J_PER_K * T / m)


def doppler_hwhm_from_sigma(sigma_g_cm_inv) -> np.ndarray:
    """Reporting-only conversion sigma_G -> Gaussian HWHM (``x sqrt(2 ln 2)``)."""
    return np.asarray(sigma_g_cm_inv, dtype=float) * GAUSSIAN_HWHM_PER_SIGMA


def lorentz_hwhm_cm_inv(gamma_air, gamma_self, n_air, temperature_k, p_total_pa, p_co2_pa) -> np.ndarray:
    """Baseline Lorentz HWHM gamma_L (cm^-1), module docstring.

    Parameters
    ----------
    gamma_air, gamma_self : float or array_like
        HWHM coefficients at 296 K, cm^-1 atm^-1, >= 0.
    n_air : float or array_like
        Temperature exponent (applied to BOTH terms: baseline limitation).
    temperature_k : float
        T in K, > 0.
    p_total_pa, p_co2_pa : float
        Total and CO2 partial pressure in Pa, ``0 <= p_co2 <= p_total``.
    """
    g_air = np.asarray(gamma_air, dtype=float)
    g_self = np.asarray(gamma_self, dtype=float)
    n = np.asarray(n_air, dtype=float)
    for name, a in (("gamma_air", g_air), ("gamma_self", g_self)):
        if not np.all(np.isfinite(a)) or np.any(a < 0.0):
            raise ValueError(f"{name} must be finite and >= 0")
    if not np.all(np.isfinite(n)):
        raise ValueError("n_air must be finite")
    T = float(temperature_k)
    if not math.isfinite(T) or T <= 0.0:
        raise ValueError("temperature_k must be finite and > 0")
    p_tot = float(p_total_pa)
    p_co2 = float(p_co2_pa)
    if not (math.isfinite(p_tot) and math.isfinite(p_co2)):
        raise ValueError("pressures must be finite")
    if not (0.0 <= p_co2 <= p_tot):
        raise ValueError(f"require 0 <= p_co2_pa <= p_total_pa, got p_co2={p_co2!r}, p_total={p_tot!r}")
    p_bg_atm = float(pressure_pa_to_atm(p_tot - p_co2))
    p_co2_atm = float(pressure_pa_to_atm(p_co2))
    return (HITRAN_REFERENCE_TEMPERATURE_K / T) ** n * (g_air * p_bg_atm + g_self * p_co2_atm)
