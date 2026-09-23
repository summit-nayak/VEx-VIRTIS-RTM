"""Independent high-precision Planck oracle, for validation only (T120,
DECISIONS.md D051).

Evaluates the Planck spectral radiance in Python's standard-library
`decimal` arithmetic at a configurable working precision (default 50
significant digits), directly from each representation's OWN textbook
formula -- never via a Jacobian from another representation, and never
via the production module (`venus_rt.rt.thermal.planck`) or the
production constants module (`venus_rt.physics.constants`). The exact SI
defining constants are carried here as their own decimal strings.

`mpmath` is not part of the pinned environment (CLAUDE.md §25 forbids
installing it autonomously); `decimal` provides correctly rounded
`exp` at arbitrary precision and is sufficient for this purpose.

Inputs are converted with ``Decimal(float_value)``, which is EXACT for
any finite double: the oracle evaluates the formula at precisely the
same coordinate/temperature the production code receives, so any
difference measures production arithmetic error only, not input
rounding.

All functions return a `decimal.Decimal`; callers convert to float for
comparison. Units match the production API of the same name.
"""

from __future__ import annotations

from decimal import Decimal, localcontext

__all__ = [
    "DEFAULT_PRECISION_DIGITS",
    "oracle_planck_wavelength_m",
    "oracle_planck_frequency_hz",
    "oracle_planck_wavenumber_m_inv",
    "oracle_exponent_wavelength_m",
]

DEFAULT_PRECISION_DIGITS = 50

_H = "6.62607015e-34"  # J s, exact (SI 2019)
_C = "299792458"  # m s^-1, exact
_K = "1.380649e-23"  # J K^-1, exact (SI 2019)


def _d(value) -> Decimal:
    if isinstance(value, Decimal):
        return value
    if isinstance(value, str):
        return Decimal(value)
    return Decimal(float(value))


def oracle_exponent_wavelength_m(temperature_k, wavelength_m, *, prec: int = DEFAULT_PRECISION_DIGITS) -> Decimal:
    """``x = h*c/(lambda*k_B*T)`` (dimensionless)."""
    with localcontext() as ctx:
        ctx.prec = prec
        h, c, k = Decimal(_H), Decimal(_C), Decimal(_K)
        return h * c / (_d(wavelength_m) * k * _d(temperature_k))


def oracle_planck_wavelength_m(temperature_k, wavelength_m, *, prec: int = DEFAULT_PRECISION_DIGITS) -> Decimal:
    """``B_lambda = 2*h*c^2/lambda^5 / (exp(h*c/(lambda*k_B*T)) - 1)``,
    W m^-2 sr^-1 m^-1."""
    with localcontext() as ctx:
        ctx.prec = prec
        h, c, k = Decimal(_H), Decimal(_C), Decimal(_K)
        lam, T = _d(wavelength_m), _d(temperature_k)
        x = h * c / (lam * k * T)
        return 2 * h * c * c / lam**5 / (x.exp() - 1)


def oracle_planck_frequency_hz(temperature_k, frequency_hz, *, prec: int = DEFAULT_PRECISION_DIGITS) -> Decimal:
    """``B_nu = 2*h*nu^3/c^2 / (exp(h*nu/(k_B*T)) - 1)``,
    W m^-2 sr^-1 Hz^-1."""
    with localcontext() as ctx:
        ctx.prec = prec
        h, c, k = Decimal(_H), Decimal(_C), Decimal(_K)
        nu, T = _d(frequency_hz), _d(temperature_k)
        x = h * nu / (k * T)
        return 2 * h * nu**3 / (c * c) / (x.exp() - 1)


def oracle_planck_wavenumber_m_inv(temperature_k, wavenumber_m_inv, *, prec: int = DEFAULT_PRECISION_DIGITS) -> Decimal:
    """``B_sigma = 2*h*c^2*sigma^3 / (exp(h*c*sigma/(k_B*T)) - 1)``,
    W m^-2 sr^-1 (m^-1)^-1, `sigma` the spectroscopic (not angular)
    wavenumber in m^-1."""
    with localcontext() as ctx:
        ctx.prec = prec
        h, c, k = Decimal(_H), Decimal(_C), Decimal(_K)
        s, T = _d(wavenumber_m_inv), _d(temperature_k)
        x = h * c * s / (k * T)
        return 2 * h * c * c * s**3 / (x.exp() - 1)
