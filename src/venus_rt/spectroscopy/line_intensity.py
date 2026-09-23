"""Temperature-scaled line intensity S(T) and the isotopic-abundance
scale (T140, SPECTROSCOPY_SPEC.md §6.1 and §6.3, DECISIONS.md D053).

    S(T) = S_ref · [Q(T_ref)/Q(T)] · exp[-c2 E'' (1/T - 1/T_ref)]
                 · [1 - exp(-c2 nu0/T)] / [1 - exp(-c2 nu0/T_ref)]

with T_ref = 296 K (`units.HITRAN_REFERENCE_TEMPERATURE_K`), nu0 and E''
in cm^-1, and c2 = h c / k_B derived from the exact SI constants
(`units.SECOND_RADIATION_CONSTANT_CM_K`). The output has the unit of
S_ref, cm^-1/(molecule cm^-2) = cm molecule^-1.

Numerics: the dimensionless ratio r = S(T)/S_ref is formed in the log
domain,

    ln r = ln(Q_ref/Q_T) - c2 E'' (1/T - 1/T_ref) + L(c2 nu0/T) - L(c2 nu0/T_ref),
    L(x) = ln(1 - e^-x),

with L(x) = log(-expm1(-x)) for x <= ln 2 and log1p(-exp(-x)) otherwise
(both accurate in their range). Then S = S_ref · exp(ln r). If exp(ln r)
underflows, the result is exactly 0.0; no NaN or inf is produced for
valid inputs. The abundance scale is a separate multiplicative factor
(`abundance_scale`), never mixed into the temperature scaling.
"""

from __future__ import annotations

import math

import numpy as np

from venus_rt.spectroscopy.units import HITRAN_REFERENCE_TEMPERATURE_K, SECOND_RADIATION_CONSTANT_CM_K

__all__ = [
    "ABUNDANCE_MODE_DATABASE_NATIVE",
    "ABUNDANCE_MODE_PLANETARY_RENORMALIZED",
    "line_intensity_ratio",
    "line_intensity_at_temperature",
    "abundance_scale",
]

ABUNDANCE_MODE_DATABASE_NATIVE = "database_native"
ABUNDANCE_MODE_PLANETARY_RENORMALIZED = "planetary_renormalized"

_LN2 = math.log(2.0)


def _log_one_minus_exp_neg(x: np.ndarray) -> np.ndarray:
    """ln(1 - exp(-x)) for x > 0, accurate for small and large x."""
    out = np.empty_like(x)
    small = x <= _LN2
    out[small] = np.log(-np.expm1(-x[small]))
    out[~small] = np.log1p(-np.exp(-x[~small]))
    return out


def _require_positive_finite(name, value) -> np.ndarray:
    a = np.asarray(value, dtype=float)
    if not np.all(np.isfinite(a)) or np.any(a <= 0.0):
        raise ValueError(f"{name} must be finite and > 0")
    return a


def line_intensity_ratio(nu0_cm_inv, e_lower_cm_inv, temperature_k, q_ref, q_t) -> np.ndarray:
    """Dimensionless ``S(T)/S_ref`` (module docstring).

    Parameters
    ----------
    nu0_cm_inv : float or array_like
        Line position, cm^-1, > 0.
    e_lower_cm_inv : float or array_like
        Lower-state energy E'', cm^-1, >= 0 (negative values, e.g. the
        historical -1 "unknown" flag, are rejected).
    temperature_k : float
        T in K, > 0.
    q_ref, q_t : float or array_like
        Q(T_ref) and Q(T) of the line's isotopologue, > 0.

    Returns
    -------
    numpy.ndarray, broadcast shape of the line arguments.
    """
    nu0 = _require_positive_finite("nu0_cm_inv", nu0_cm_inv)
    E = np.asarray(e_lower_cm_inv, dtype=float)
    if not np.all(np.isfinite(E)) or np.any(E < 0.0):
        raise ValueError("e_lower_cm_inv must be finite and >= 0 (E'' < 0 is rejected, SPECTROSCOPY_SPEC.md §4)")
    T = float(_require_positive_finite("temperature_k", temperature_k))
    q_ref = _require_positive_finite("q_ref", q_ref)
    q_t = _require_positive_finite("q_t", q_t)

    c2 = SECOND_RADIATION_CONSTANT_CM_K
    T_ref = HITRAN_REFERENCE_TEMPERATURE_K
    nu0, E, q_ref, q_t = np.broadcast_arrays(nu0, E, q_ref, q_t)
    x_t = np.asarray(c2 * nu0 / T, dtype=float)
    x_ref = np.asarray(c2 * nu0 / T_ref, dtype=float)
    ln_r = (
        np.log(q_ref / q_t)
        - c2 * E * (1.0 / T - 1.0 / T_ref)
        + _log_one_minus_exp_neg(np.atleast_1d(x_t)).reshape(x_t.shape)
        - _log_one_minus_exp_neg(np.atleast_1d(x_ref)).reshape(x_ref.shape)
    )
    with np.errstate(under="ignore"):
        r = np.exp(ln_r)
    if not np.all(np.isfinite(r)):
        raise FloatingPointError("S(T)/S_ref overflowed: inputs outside the representable domain")
    return np.asarray(r, dtype=float)


def line_intensity_at_temperature(s_ref, nu0_cm_inv, e_lower_cm_inv, temperature_k, q_ref, q_t) -> np.ndarray:
    """``S(T) = S_ref · line_intensity_ratio(...)``, in the unit of
    `s_ref` (cm molecule^-1). `s_ref` must be finite and > 0."""
    S_ref = _require_positive_finite("s_ref", s_ref)
    return S_ref * line_intensity_ratio(nu0_cm_inv, e_lower_cm_inv, temperature_k, q_ref, q_t)


def abundance_scale(mode: str, reference_abundance: float, planetary_abundance: float | None = None) -> float:
    """Multiplicative intensity scale for the T130 abundance modes
    (SPECTROSCOPY_SPEC.md §6.3):

    * ``"database_native"``: 1 (S_ref used unchanged; pair with TOTAL
      CO2 number density). `planetary_abundance` must be None.
    * ``"planetary_renormalized"``: ``a_planet / I_a``. `planetary_abundance`
      is REQUIRED (no default, no Venus value anywhere); pair with TOTAL
      CO2 number density as well -- never with ``a_planet * n_CO2``,
      which would apply the abundance twice.

    `reference_abundance` is the terrestrial I_a of the isotopologue,
    ``0 < I_a <= 1``; `planetary_abundance` likewise in (0, 1].
    """
    I_a = float(reference_abundance)
    if not math.isfinite(I_a) or not (0.0 < I_a <= 1.0):
        raise ValueError(f"reference_abundance must satisfy 0 < I_a <= 1, got {reference_abundance!r}")
    if mode == ABUNDANCE_MODE_DATABASE_NATIVE:
        if planetary_abundance is not None:
            raise ValueError("database_native mode takes no planetary_abundance")
        return 1.0
    if mode == ABUNDANCE_MODE_PLANETARY_RENORMALIZED:
        if planetary_abundance is None:
            raise ValueError("planetary_renormalized mode requires an explicit planetary_abundance (no default)")
        a = float(planetary_abundance)
        if not math.isfinite(a) or not (0.0 < a <= 1.0):
            raise ValueError(f"planetary_abundance must satisfy 0 < a <= 1, got {planetary_abundance!r}")
        return a / I_a
    raise ValueError(f"unknown abundance mode {mode!r}")
