"""Thermal source functions for the coupled forward model (T270, DECISIONS.md D070).

Evaluates Planck blackbody spectral radiances at atmospheric layer midpoints
and surface boundaries in wavenumber [W m^-2 sr^-1 (cm^-1)^-1] and wavelength
[W m^-2 sr^-1 um^-1] conventions.
"""

from __future__ import annotations

import numpy as np

from venus_rt.atmosphere.data_models import AtmosphericLayers
from venus_rt.rt.thermal.planck import (
    planck_wavenumber_cm_inv,
    planck_wavelength_um,
)


def compute_layer_planck_radiance(
    layers: AtmosphericLayers,
    wavenumber_cm_inv: float,
) -> np.ndarray:
    """Evaluate Planck blackbody radiance at layer midpoints.

    Parameters
    ----------
    layers : AtmosphericLayers
        Discretized atmospheric layers with midpoint temperatures ``t_mid_k``.
    wavenumber_cm_inv : float
        Spectral wavenumber [cm^-1] (> 0).

    Returns
    -------
    np.ndarray, shape (n_layers,)
        Planck spectral radiance per layer in W m^-2 sr^-1 (cm^-1)^-1.
    """
    wn = float(wavenumber_cm_inv)
    if wn <= 0.0 or not np.isfinite(wn):
        raise ValueError(f"wavenumber_cm_inv must be positive finite float, got {wavenumber_cm_inv}")

    radiance = planck_wavenumber_cm_inv(layers.t_mid_k, wn)
    return np.asarray(radiance, dtype=np.float64)


def compute_surface_planck_radiance(
    surface_temperature_k: float,
    wavenumber_cm_inv: float,
) -> float:
    """Evaluate Planck blackbody radiance at the surface boundary.

    Parameters
    ----------
    surface_temperature_k : float
        Surface temperature in Kelvin (> 0).
    wavenumber_cm_inv : float
        Spectral wavenumber [cm^-1] (> 0).

    Returns
    -------
    float
        Surface Planck radiance in W m^-2 sr^-1 (cm^-1)^-1.
    """
    t_surf = float(surface_temperature_k)
    wn = float(wavenumber_cm_inv)
    if t_surf <= 0.0 or not np.isfinite(t_surf):
        raise ValueError(f"surface_temperature_k must be positive finite float, got {surface_temperature_k}")
    if wn <= 0.0 or not np.isfinite(wn):
        raise ValueError(f"wavenumber_cm_inv must be positive finite float, got {wavenumber_cm_inv}")

    radiance = planck_wavenumber_cm_inv(t_surf, wn)
    return float(radiance)
