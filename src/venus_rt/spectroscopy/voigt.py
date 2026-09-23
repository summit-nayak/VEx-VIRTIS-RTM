"""Normalized (untruncated) Voigt profile via the Faddeeva function
(T140, SPECTROSCOPY_SPEC.md §10.1, DECISIONS.md D053).

    z      = [(nu − nu_center) + i·gamma_L] / (sigma_G·sqrt(2))
    phi(nu) = Re[w(z)] / (sigma_G·sqrt(2π))            [cm, i.e. (cm^-1)^-1]

with w = `scipy.special.wofz`, sigma_G the Gaussian standard deviation
and gamma_L the Lorentz HWHM, both in cm^-1. ∫phi dnu = 1 over the whole
real line. For gamma_L = 0 this is exactly the normalized Gaussian
(Re w(x) = exp(-x²) for real x). No pseudo-Voigt approximation, and no
truncation: finite wing cutoffs live in `absorption.py`.

Negative values: Re w(z) > 0 mathematically for Im z >= 0. Output is
never clipped. Any negative or non-finite value raises
`FloatingPointError` rather than being silently repaired.
"""

from __future__ import annotations

import math

import numpy as np
from scipy.special import wofz

__all__ = ["voigt_profile"]

_SQRT2 = math.sqrt(2.0)
_SQRT2PI = math.sqrt(2.0 * math.pi)


def voigt_profile(nu_cm_inv, nu_center_cm_inv: float, sigma_g_cm_inv: float, gamma_l_cm_inv: float) -> np.ndarray:
    """Normalized Voigt profile at `nu_cm_inv` (scalar or any-shape array).

    `sigma_g_cm_inv` must be finite and > 0; `gamma_l_cm_inv` finite and
    >= 0. Returns an array of `nu_cm_inv`'s shape, unit cm."""
    nu = np.asarray(nu_cm_inv, dtype=float)
    if not np.all(np.isfinite(nu)):
        raise ValueError("nu_cm_inv must be finite")
    nu_c = float(nu_center_cm_inv)
    sg = float(sigma_g_cm_inv)
    gl = float(gamma_l_cm_inv)
    if not math.isfinite(nu_c):
        raise ValueError("nu_center_cm_inv must be finite")
    if not math.isfinite(sg) or sg <= 0.0:
        raise ValueError("sigma_g_cm_inv must be finite and > 0")
    if not math.isfinite(gl) or gl < 0.0:
        raise ValueError("gamma_l_cm_inv must be finite and >= 0")
    z = ((nu - nu_c) + 1j * gl) / (sg * _SQRT2)
    phi = np.real(wofz(z)) / (sg * _SQRT2PI)
    if not np.all(np.isfinite(phi)) or np.any(phi < 0.0):
        raise FloatingPointError("Voigt profile produced a negative or non-finite value (never clipped)")
    return phi
