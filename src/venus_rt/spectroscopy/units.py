"""Spectroscopic unit conventions and conversions (T130, SPECTROSCOPY_SPEC.md
§4-§5, DECISIONS.md D052).

The line-by-line spectroscopy works natively in HITRAN/HITEMP units:
wavenumber in cm^-1, line intensity in cm^-1/(molecule cm^-2), cross
section in cm^2 molecule^-1, number density in molecule cm^-3, absorption
coefficient in cm^-1, broadening coefficients in cm^-1 atm^-1. Every
function here converts across ONE explicit boundary and says so in its
name; nothing infers units from magnitude.

This module holds conversions only -- no line intensity scaling, no line
profile, no absorption coefficient (T140).
"""

from __future__ import annotations

import numpy as np

from venus_rt.physics.constants import (
    AVOGADRO_CONSTANT_PER_MOL,
    BOLTZMANN_CONSTANT_J_PER_K,
    PLANCK_CONSTANT_J_S,
    SPEED_OF_LIGHT_M_PER_S,
)

__all__ = [
    "SECOND_RADIATION_CONSTANT_M_K",
    "SECOND_RADIATION_CONSTANT_CM_K",
    "HITRAN_DOCUMENTED_C2_CM_K",
    "PASCAL_PER_ATMOSPHERE",
    "PASCAL_PER_BAR",
    "CENTIMETRES_PER_METRE",
    "HITRAN_REFERENCE_TEMPERATURE_K",
    "HITRAN_REFERENCE_PRESSURE_ATM",
    "pressure_pa_to_atm",
    "pressure_atm_to_pa",
    "wavenumber_cm_inv_to_wavelength_um",
    "wavelength_um_to_wavenumber_cm_inv",
    "wavenumber_cm_inv_to_m_inv",
    "absorption_coefficient_cm_inv_to_m_inv",
    "cross_section_cm2_to_m2",
    "ideal_gas_number_density_per_cm3",
    "molecular_mass_kg",
]

# c2 = h*c/k_B, derived from the exact SI constants (never a rounded table value).
SECOND_RADIATION_CONSTANT_M_K: float = PLANCK_CONSTANT_J_S * SPEED_OF_LIGHT_M_PER_S / BOLTZMANN_CONSTANT_J_PER_K
# Same constant with wavenumber in cm^-1 and energy in cm^-1: c2[cm K] = 100 * c2[m K].
SECOND_RADIATION_CONSTANT_CM_K: float = 100.0 * SECOND_RADIATION_CONSTANT_M_K
# The rounded value printed on HITRAN's "Definitions and units" page (accessed
# 2026-09-23). Recorded for comparison only -- NOT used in any calculation.
HITRAN_DOCUMENTED_C2_CM_K: float = 1.4387769

# Standard atmosphere, by definition. A bar (1e5 Pa) is a DIFFERENT unit.
PASCAL_PER_ATMOSPHERE: float = 101325.0
PASCAL_PER_BAR: float = 1.0e5

CENTIMETRES_PER_METRE: float = 100.0

# HITRAN/HITEMP reference conditions for S_ref, gamma_air, gamma_self, delta_air.
HITRAN_REFERENCE_TEMPERATURE_K: float = 296.0
HITRAN_REFERENCE_PRESSURE_ATM: float = 1.0


def _positive_finite(name: str, value) -> np.ndarray:
    a = np.asarray(value, dtype=float)
    if not np.all(np.isfinite(a)):
        raise ValueError(f"{name} must be finite")
    if np.any(a <= 0.0):
        raise ValueError(f"{name} must be strictly positive")
    return a


def _non_negative_finite(name: str, value) -> np.ndarray:
    a = np.asarray(value, dtype=float)
    if not np.all(np.isfinite(a)):
        raise ValueError(f"{name} must be finite")
    if np.any(a < 0.0):
        raise ValueError(f"{name} must be >= 0")
    return a


def pressure_pa_to_atm(pressure_pa):
    """Pa -> standard atmospheres (``p_atm = p_pa / 101325``)."""
    return _non_negative_finite("pressure_pa", pressure_pa) / PASCAL_PER_ATMOSPHERE


def pressure_atm_to_pa(pressure_atm):
    """Standard atmospheres -> Pa (``p_pa = 101325 * p_atm``)."""
    return _non_negative_finite("pressure_atm", pressure_atm) * PASCAL_PER_ATMOSPHERE


def wavenumber_cm_inv_to_wavelength_um(wavenumber_cm_inv):
    """Spectroscopic wavenumber (cm^-1) -> vacuum wavelength (um):
    ``lambda_um = 1e4 / nu_cm``."""
    return 1.0e4 / _positive_finite("wavenumber_cm_inv", wavenumber_cm_inv)


def wavelength_um_to_wavenumber_cm_inv(wavelength_um):
    """Vacuum wavelength (um) -> spectroscopic wavenumber (cm^-1):
    ``nu_cm = 1e4 / lambda_um``."""
    return 1.0e4 / _positive_finite("wavelength_um", wavelength_um)


def wavenumber_cm_inv_to_m_inv(wavenumber_cm_inv):
    """Wavenumber COORDINATE cm^-1 -> m^-1 (``x100``). For a spectral
    DENSITY per cm^-1 use the inverse factor; see SPECTROSCOPY_SPEC.md §5."""
    return _positive_finite("wavenumber_cm_inv", wavenumber_cm_inv) * CENTIMETRES_PER_METRE


def absorption_coefficient_cm_inv_to_m_inv(alpha_cm_inv):
    """Absorption coefficient cm^-1 -> m^-1 (``alpha_m = 100 * alpha_cm``),
    the SI boundary before T100 (``delta_tau = alpha_m * path_m``)."""
    return _non_negative_finite("alpha_cm_inv", alpha_cm_inv) * CENTIMETRES_PER_METRE


def cross_section_cm2_to_m2(cross_section_cm2):
    """Cross section cm^2 molecule^-1 -> m^2 molecule^-1 (``x1e-4``)."""
    return _non_negative_finite("cross_section_cm2", cross_section_cm2) * 1.0e-4


def ideal_gas_number_density_per_cm3(partial_pressure_pa, temperature_k):
    """Ideal-gas number density of one species, molecule cm^-3:
    ``n = p / (k_B T) * 1e-6`` (Pa, K). The ideal-gas law is a BASELINE
    assumption; its adequacy near the Venus surface is not established
    (SPECTROSCOPY_SPEC.md §9, EVIDENCE REQUIRED)."""
    p = _non_negative_finite("partial_pressure_pa", partial_pressure_pa)
    T = _positive_finite("temperature_k", temperature_k)
    return p / (BOLTZMANN_CONSTANT_J_PER_K * T) * 1.0e-6


def molecular_mass_kg(molar_mass_g_per_mol):
    """Mass of one molecule, kg: ``m = M[g/mol] * 1e-3 / N_A`` (exact N_A).
    The molar-mass constant is no longer exactly ``1e-3 kg/mol`` after
    the 2019 SI revision; its tiny deviation is neglected here
    (SPECTROSCOPY_SPEC.md §7)."""
    M = _positive_finite("molar_mass_g_per_mol", molar_mass_g_per_mol)
    return M * 1.0e-3 / AVOGADRO_CONSTANT_PER_MOL
