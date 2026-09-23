"""Planck blackbody spectral radiance with explicit spectral-coordinate
units (T120, CLAUDE.md §3 stage 5/6 thermal source, TASK_QUEUE.md T120,
DECISIONS.md D051, THERMAL_RT_SPEC.md §11-12).

This module converts physical temperature into the blackbody spectral
radiance that T100 (`absorption_only.py`, `source_radiance`) and T110
(`surface_boundary.py`, `B_surface`) consume as plain caller-supplied
arrays. Neither of those modules imports this one; the caller builds
the arrays here and passes them in.

-------------------------------------------------------------------------
Public API -- one function per spectral representation
-------------------------------------------------------------------------

Every function's NAME states its coordinate unit. There is no generic
``planck(x, T)``, and nothing infers units from numeric magnitude.

=============================  =================  ===============================
function                       coordinate (unit)  returned spectral radiance
=============================  =================  ===============================
`planck_wavelength_m`          lambda (m)         W m^-2 sr^-1 m^-1  (= W m^-3 sr^-1)
`planck_wavelength_um`         lambda (um)        W m^-2 sr^-1 um^-1
`planck_frequency_hz`          nu (Hz)            W m^-2 sr^-1 Hz^-1
`planck_wavenumber_m_inv`      sigma (m^-1)       W m^-2 sr^-1 (m^-1)^-1
`planck_wavenumber_cm_inv`     sigma (cm^-1)      W m^-2 sr^-1 (cm^-1)^-1
=============================  =================  ===============================

The same table is available programmatically as
`PLANCK_REPRESENTATION_UNITS`.

-------------------------------------------------------------------------
Governing equations (exact SI constants, `venus_rt.physics.constants`)
-------------------------------------------------------------------------

    B_lambda(T) = 2 h c^2 / lambda^5 / (exp(x) - 1),  x = h c / (lambda k_B T)
    B_nu(T)     = 2 h nu^3 / c^2     / (exp(x) - 1),  x = h nu / (k_B T)
    B_sigma(T)  = 2 h c^2 sigma^3    / (exp(x) - 1),  x = h c sigma / (k_B T)

`sigma` is the SPECTROSCOPIC wavenumber, ``sigma = 1/lambda`` -- not the
angular wavenumber ``2*pi/lambda``. At the same physical point
(``nu = c/lambda``, ``sigma = 1/lambda``) the densities are related by
the coordinate Jacobians

    B_nu      = B_lambda * lambda^2 / c
    B_sigma   = B_lambda * lambda^2   = c * B_nu

and the unit-prefixed densities by

    B_lambda[per um]     = 1e-6 * B_lambda[per m]      (d lambda_m = 1e-6 d lambda_um)
    B_sigma[per cm^-1]   = 100  * B_sigma[per m^-1]    (d sigma_m  = 100  d sigma_cm)

These factors transform the DENSITY, not only the coordinate: the per-um
API converts the coordinate with ``lambda_m = 1e-6 * lambda_um`` AND
scales the result by ``1e-6``; the per-cm^-1 API converts with
``sigma_m = 100 * sigma_cm`` AND scales the result by ``100``.

**No pi normalization.** Planck spectral radiance is already per
steradian. No factor of pi or 2*pi is applied anywhere in this module;
``pi * B`` appears only where a caller deliberately converts isotropic
radiance into hemispheric flux (e.g. T110's own Lambertian relation).
This module has no dependency on the solar/Korkin stack's ``I0 = 2*pi``
or its ``/(2*pi)`` benchmark unit-flux conversion.

-------------------------------------------------------------------------
Numerical strategy
-------------------------------------------------------------------------

The Bose-Einstein factor ``1/(exp(x) - 1)`` is evaluated as

* ``1/expm1(x)`` for ``x <= 50`` -- `expm1` keeps full relative accuracy
  in the Rayleigh-Jeans regime ``x << 1``, where ``exp(x) - 1`` would
  cancel catastrophically;
* ``exp(-x) / (-expm1(-x))`` for ``x > 50`` -- mathematically identical,
  never forms ``exp(x)`` and so cannot overflow. For ``x`` beyond
  ~745, ``exp(-x)`` underflows to 0.0 and the returned radiance is
  exactly 0.0 (physically negligible), even if the power-law prefactor
  itself overflows -- no NaN/inf is produced by a large exponent.

The switch point 50 is not accuracy-critical: both forms are accurate
to a few ulp over ``0 < x < 709``; 50 is simply far below overflow.

The residual relative error is dominated by the double-precision
conditioning of the exponent: a relative rounding ``delta`` in ``x``
perturbs ``B`` by roughly ``x * delta`` when ``x >> 1``. This is
inherent to evaluating the function in IEEE-754 arithmetic, not a
defect of the formula (see THERMAL_RT_SPEC.md §12 and the T120
high-precision oracle comparison).

-------------------------------------------------------------------------
Shape semantics
-------------------------------------------------------------------------

`temperature_k` and the spectral coordinate may each be a scalar or a
1-D array. The result is their OUTER product, with shape
``temperature_k.shape + coordinate.shape``:

=====================  =====================  ==============================
temperature_k          coordinate             result shape
=====================  =====================  ==============================
scalar                 scalar                 ``()``  (0-d numpy array)
scalar                 ``(n_spectral,)``      ``(n_spectral,)``
``(n_temperature,)``   scalar                 ``(n_temperature,)``
``(n_temperature,)``   ``(n_spectral,)``      ``(n_temperature, n_spectral)``
=====================  =====================  ==============================

So ``temperature[layer]`` with a spectral grid gives ``B[layer,
spectral]`` -- exactly T100's ``source_radiance`` layout -- with no
implicit NumPy broadcasting between the two arguments. Inputs with more
than one dimension are rejected. The result is ALWAYS a read-only
`numpy.ndarray` (a 0-d array for scalar inputs; use ``float(result)``
for a Python float). Inputs are never mutated.

-------------------------------------------------------------------------
Domain validation
-------------------------------------------------------------------------

Temperature: finite and strictly positive (K). Spectral coordinate:
finite and strictly positive. Anything else raises `ValueError` --
nothing is clipped or replaced. If a valid but absurdly extreme input
(e.g. ``lambda * T > 1e300`` m K) would make the result non-finite in
double precision, `FloatingPointError` is raised rather than returning
inf/NaN.
"""

from __future__ import annotations

from types import MappingProxyType

import numpy as np

from venus_rt.physics.constants import (
    BOLTZMANN_CONSTANT_J_PER_K,
    PLANCK_CONSTANT_J_S,
    SPEED_OF_LIGHT_M_PER_S,
)

__all__ = [
    "PLANCK_REPRESENTATION_UNITS",
    "METRES_PER_MICROMETRE",
    "INVERSE_METRES_PER_INVERSE_CENTIMETRE",
    "planck_wavelength_m",
    "planck_wavelength_um",
    "planck_frequency_hz",
    "planck_wavenumber_m_inv",
    "planck_wavenumber_cm_inv",
]

_H = PLANCK_CONSTANT_J_S
_C = SPEED_OF_LIGHT_M_PER_S
_K = BOLTZMANN_CONSTANT_J_PER_K

# x = _HC_OVER_K / (lambda*T) = _HC_OVER_K * sigma / T  [m K]
_HC_OVER_K = _H * _C / _K
# x = _H_OVER_K * nu / T  [K s]
_H_OVER_K = _H / _K
# 2*h*c^2 [W m^2 sr^-1]: numerator of B_lambda (/lambda^5) and B_sigma (*sigma^3)
_TWO_H_C2 = 2.0 * _H * _C * _C
# 2*h/c^2 [J s^3 m^-2 sr^-1]: numerator of B_nu (*nu^3)
_TWO_H_OVER_C2 = 2.0 * _H / (_C * _C)

_LARGE_X_SWITCH = 50.0

# lambda_m = METRES_PER_MICROMETRE * lambda_um; B_per_um = METRES_PER_MICROMETRE * B_per_m
METRES_PER_MICROMETRE: float = 1e-6
# sigma_m_inv = 100 * sigma_cm_inv; B_per_cm_inv = 100 * B_per_m_inv
INVERSE_METRES_PER_INVERSE_CENTIMETRE: float = 100.0

PLANCK_REPRESENTATION_UNITS = MappingProxyType(
    {
        "planck_wavelength_m": {"coordinate": "wavelength", "coordinate_unit": "m", "radiance_unit": "W m^-2 sr^-1 m^-1"},
        "planck_wavelength_um": {"coordinate": "wavelength", "coordinate_unit": "um", "radiance_unit": "W m^-2 sr^-1 um^-1"},
        "planck_frequency_hz": {"coordinate": "frequency", "coordinate_unit": "Hz", "radiance_unit": "W m^-2 sr^-1 Hz^-1"},
        "planck_wavenumber_m_inv": {
            "coordinate": "spectroscopic wavenumber",
            "coordinate_unit": "m^-1",
            "radiance_unit": "W m^-2 sr^-1 (m^-1)^-1",
        },
        "planck_wavenumber_cm_inv": {
            "coordinate": "spectroscopic wavenumber",
            "coordinate_unit": "cm^-1",
            "radiance_unit": "W m^-2 sr^-1 (cm^-1)^-1",
        },
    }
)


def _validated_positive_finite(name: str, value) -> np.ndarray:
    a = np.array(value, dtype=float, copy=True)
    if a.ndim > 1:
        raise ValueError(f"{name} must be a scalar or a 1-D array, got shape {a.shape!r}")
    if a.ndim == 1 and a.shape[0] < 1:
        raise ValueError(f"{name} must not be empty")
    if not np.all(np.isfinite(a)):
        raise ValueError(f"{name} must be finite (NaN/inf are rejected, never replaced)")
    if np.any(a <= 0.0):
        raise ValueError(f"{name} must be strictly positive (zero/negative values are rejected, never clipped)")
    a.setflags(write=False)
    return a


def _temperature_axis(temperature: np.ndarray, coordinate: np.ndarray) -> np.ndarray:
    """Reshape `temperature` so that broadcasting against `coordinate`
    yields the outer-product shape ``temperature.shape + coordinate.shape``."""
    return temperature.reshape(temperature.shape + (1,) * coordinate.ndim)


def _bose_einstein_factor(x: np.ndarray) -> np.ndarray:
    """``1/(exp(x) - 1)`` for ``x > 0``, overflow-free (module docstring)."""
    out = np.empty_like(x)
    small = x <= _LARGE_X_SWITCH
    out[small] = 1.0 / np.expm1(x[small])
    x_large = x[~small]
    with np.errstate(under="ignore"):
        out[~small] = np.exp(-x_large) / (-np.expm1(-x_large))
    return out


def _radiance(prefactor: np.ndarray, x: np.ndarray) -> np.ndarray:
    """``prefactor * 1/(exp(x)-1)``; where the Bose-Einstein factor has
    underflowed to 0.0 the radiance is exactly 0.0, even if the
    power-law prefactor itself overflowed (no ``inf * 0 = NaN``)."""
    bose = _bose_einstein_factor(np.asarray(x, dtype=float))
    with np.errstate(over="ignore", invalid="ignore"):
        return np.where(bose == 0.0, 0.0, prefactor * bose)


def _finalize(result: np.ndarray, api_name: str) -> np.ndarray:
    result = np.array(result, dtype=float, copy=True)
    if not np.all(np.isfinite(result)):
        raise FloatingPointError(
            f"{api_name}: result is not finite in double precision -- the input lies outside the "
            "numerically representable domain (never returned as inf/NaN)"
        )
    result.setflags(write=False)
    return result


def _wavelength_m_core(temperature: np.ndarray, wavelength_m: np.ndarray) -> np.ndarray:
    T = _temperature_axis(temperature, wavelength_m)
    with np.errstate(over="ignore", divide="ignore", under="ignore"):
        x = _HC_OVER_K / (wavelength_m * T)
        return _radiance(_TWO_H_C2 / wavelength_m**5, x)


def _wavenumber_m_inv_core(temperature: np.ndarray, wavenumber_m_inv: np.ndarray) -> np.ndarray:
    T = _temperature_axis(temperature, wavenumber_m_inv)
    with np.errstate(over="ignore", divide="ignore", under="ignore"):
        x = _HC_OVER_K * wavenumber_m_inv / T
        return _radiance(_TWO_H_C2 * wavenumber_m_inv**3, x)


def planck_wavelength_m(temperature_k, wavelength_m) -> np.ndarray:
    """Planck spectral radiance per unit wavelength, wavelength in metres.

    ``B_lambda = 2*h*c^2/lambda^5 / (exp(h*c/(lambda*k_B*T)) - 1)``

    Parameters
    ----------
    temperature_k : float or array_like, shape ``(n_temperature,)``
        Temperature in K, finite, ``> 0``.
    wavelength_m : float or array_like, shape ``(n_spectral,)``
        Wavelength in m, finite, ``> 0``.

    Returns
    -------
    numpy.ndarray, read-only, shape ``temperature_k.shape + wavelength_m.shape``
        W m^-2 sr^-1 m^-1 (equivalently W m^-3 sr^-1).
    """
    T = _validated_positive_finite("temperature_k", temperature_k)
    lam = _validated_positive_finite("wavelength_m", wavelength_m)
    return _finalize(_wavelength_m_core(T, lam), "planck_wavelength_m")


def planck_wavelength_um(temperature_k, wavelength_um) -> np.ndarray:
    """Planck spectral radiance per MICROMETRE of wavelength, wavelength
    in micrometres.

    ``B_lambda[per um] = 1e-6 * B_lambda[per m](lambda_m = 1e-6*lambda_um)``

    Parameters
    ----------
    temperature_k : float or array_like, shape ``(n_temperature,)``
        Temperature in K, finite, ``> 0``.
    wavelength_um : float or array_like, shape ``(n_spectral,)``
        Wavelength in um, finite, ``> 0``.

    Returns
    -------
    numpy.ndarray, read-only, shape ``temperature_k.shape + wavelength_um.shape``
        W m^-2 sr^-1 um^-1.
    """
    T = _validated_positive_finite("temperature_k", temperature_k)
    lam_um = _validated_positive_finite("wavelength_um", wavelength_um)
    lam_m = lam_um * METRES_PER_MICROMETRE
    return _finalize(_wavelength_m_core(T, lam_m) * METRES_PER_MICROMETRE, "planck_wavelength_um")


def planck_frequency_hz(temperature_k, frequency_hz) -> np.ndarray:
    """Planck spectral radiance per unit frequency, frequency in Hz.

    ``B_nu = 2*h*nu^3/c^2 / (exp(h*nu/(k_B*T)) - 1)``

    Parameters
    ----------
    temperature_k : float or array_like, shape ``(n_temperature,)``
        Temperature in K, finite, ``> 0``.
    frequency_hz : float or array_like, shape ``(n_spectral,)``
        Frequency in Hz, finite, ``> 0``.

    Returns
    -------
    numpy.ndarray, read-only, shape ``temperature_k.shape + frequency_hz.shape``
        W m^-2 sr^-1 Hz^-1.
    """
    T = _validated_positive_finite("temperature_k", temperature_k)
    nu = _validated_positive_finite("frequency_hz", frequency_hz)
    Tb = _temperature_axis(T, nu)
    with np.errstate(over="ignore", divide="ignore", under="ignore"):
        x = _H_OVER_K * nu / Tb
        B = _radiance(_TWO_H_OVER_C2 * nu**3, x)
    return _finalize(B, "planck_frequency_hz")


def planck_wavenumber_m_inv(temperature_k, wavenumber_m_inv) -> np.ndarray:
    """Planck spectral radiance per unit SPECTROSCOPIC wavenumber,
    wavenumber in m^-1 (``sigma = 1/lambda``, not ``2*pi/lambda``).

    ``B_sigma = 2*h*c^2*sigma^3 / (exp(h*c*sigma/(k_B*T)) - 1)``

    Parameters
    ----------
    temperature_k : float or array_like, shape ``(n_temperature,)``
        Temperature in K, finite, ``> 0``.
    wavenumber_m_inv : float or array_like, shape ``(n_spectral,)``
        Spectroscopic wavenumber in m^-1, finite, ``> 0``.

    Returns
    -------
    numpy.ndarray, read-only, shape ``temperature_k.shape + wavenumber_m_inv.shape``
        W m^-2 sr^-1 (m^-1)^-1.
    """
    T = _validated_positive_finite("temperature_k", temperature_k)
    s = _validated_positive_finite("wavenumber_m_inv", wavenumber_m_inv)
    return _finalize(_wavenumber_m_inv_core(T, s), "planck_wavenumber_m_inv")


def planck_wavenumber_cm_inv(temperature_k, wavenumber_cm_inv) -> np.ndarray:
    """Planck spectral radiance per unit SPECTROSCOPIC wavenumber in
    cm^-1 (the HITRAN/HITEMP convention), wavenumber in cm^-1.

    ``B_sigma[per cm^-1] = 100 * B_sigma[per m^-1](sigma_m = 100*sigma_cm)``

    Parameters
    ----------
    temperature_k : float or array_like, shape ``(n_temperature,)``
        Temperature in K, finite, ``> 0``.
    wavenumber_cm_inv : float or array_like, shape ``(n_spectral,)``
        Spectroscopic wavenumber in cm^-1, finite, ``> 0``.

    Returns
    -------
    numpy.ndarray, read-only, shape ``temperature_k.shape + wavenumber_cm_inv.shape``
        W m^-2 sr^-1 (cm^-1)^-1.
    """
    T = _validated_positive_finite("temperature_k", temperature_k)
    s_cm = _validated_positive_finite("wavenumber_cm_inv", wavenumber_cm_inv)
    s_m = s_cm * INVERSE_METRES_PER_INVERSE_CENTIMETRE
    return _finalize(
        _wavenumber_m_inv_core(T, s_m) * INVERSE_METRES_PER_INVERSE_CENTIMETRE, "planck_wavenumber_cm_inv"
    )
