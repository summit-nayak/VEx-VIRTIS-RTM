"""Azimuthal/Fourier representation of the phase function, and generic
Fourier-cosine reconstruction machinery, for the Korkin single-layer
benchmark (T030K, TASK_QUEUE.md, DECISIONS.md D024).

**No RTE, no multiple scattering.** This module implements only the
phase-function Fourier decomposition/reconstruction and a generic
Fourier-cosine-series reconstruction utility. It does NOT solve the RTE,
does NOT implement Gauss-Seidel iteration, layer sweeps, diffuse surface
reflection, or source-function integration -- those are T030L/M's scope.

Coordinate convention (T030, DECISIONS.md D011 onward -- restated by
every prior T030 module):

    mu, mu_prime   direction cosines (any sign, in [-1, 1])
    delta_phi = phi - phi_prime    relative azimuth, radians
    xk             physical (level-C) Legendre moments (T030F/G)
    xk_rt          single-scattering-albedo-scaled (level-D) moments (T030G)

-------------------------------------------------------------------------
Frozen primary-source convention (TASK_QUEUE.md T030K, human-operator-
supplied this session)
-------------------------------------------------------------------------

    I(tau,mu,phi)   = I^0(tau,mu) + 2*sum_{m=1}^{M} I^m(tau,mu)*cos(m*phi)
    p(mu,mu',phi,phi') = p^0(mu,mu') + 2*sum_{m=1}^{M} p^m(mu,mu')*cos(m*delta_phi)

The reconstruction weight is `1` for `m=0`, `2` for `m>0` -- **the same
`(2-delta_m0)` convention already frozen in T030G**
(`phase_moment_scaling.fourier_azimuthal_weight`, D019), reused directly
here rather than re-encoded. **This factor is never placed inside the
definition of `p^m` itself** (this task's instruction, restated): `p^m`
below is defined without it; the factor appears only in the
reconstruction sum.

-------------------------------------------------------------------------
Derivation of p^m (TASK_QUEUE.md T030K instruction 1 -- derived here
independently from the Legendre addition theorem and T030D's corrected
`Q_l^m`, not copied from upstream `gsit`)
-------------------------------------------------------------------------

The standard Legendre addition theorem (public-domain, e.g. Jackson,
*Classical Electrodynamics*; DLMF 14.30.9 -- not Korkin-specific):

    P_l(cosTheta) = P_l(mu)*P_l(mu')
                  + 2 * sum_{m=1}^{l} [(l-m)!/(l+m)!] * P_l^m(mu)*P_l^m(mu') * cos(m*delta_phi)

where `cosTheta = mu*mu' + sqrt(1-mu^2)*sqrt(1-mu'^2)*cos(delta_phi)`
(T030F's own `cos_scattering_angle` formula, confirming self-consistency
with this module rather than a separate, potentially-divergent
convention). A key identity, worked out explicitly in this task: T030D's
corrected `Q_l^m(x) = (-1)^m * sqrt[(l-m)!/(l+m)!] * P_l^m(x)` (D015/D016)
satisfies

    Q_l^m(mu) * Q_l^m(mu') = (-1)^(2m) * [(l-m)!/(l+m)!] * P_l^m(mu)*P_l^m(mu')
                            = [(l-m)!/(l+m)!] * P_l^m(mu)*P_l^m(mu')

-- i.e. `Q_l^m(mu)*Q_l^m(mu')` is **exactly** the coefficient the
addition theorem needs, with no extra normalization factor required. This
is a genuine, independently-checked consistency result (not merely
convenient notation): it confirms T030D's D015/D016 correction was the
right normalization for exactly this later use, and it also holds
trivially for `m=0` (`Q_l^0 = P_l`, T030D), so the *same* formula below
works uniformly for every `m >= 0`, with no `m=0` special case needed in
the moment computation itself (only in the reconstruction weight).

Substituting the addition theorem into `p(cosTheta) = sum_l xk_l *
P_l(cosTheta)` (T030F/D018's level-C convention, no `(2l+1)` factor) and
swapping summation order gives, for the physical (level-C) phase
function:

    p^0(mu,mu')  = sum_{l=0}^{K} xk_l * P_l(mu) * P_l(mu')
                 = sum_{l=0}^{K} xk_l * Q_l^0(mu) * Q_l^0(mu')      [identical, Q_l^0=P_l]
    p^m(mu,mu')  = sum_{l=m}^{K} xk_l * Q_l^m(mu) * Q_l^m(mu')      [m >= 1]

with `K = len(xk) - 1`. **`m > K` gives exactly `0.0`** (the `l`-sum from
`l=m` to `K` is empty whenever `m > K` -- a true mathematical fact about
a degree-`K`-truncated phase function having no Fourier content beyond
order `K`, not a degenerate/error case, per this task's instruction 2).

By linearity of the sum above in the coefficients, the RT-scaled
(level-D) moments (T030G, `xk_rt = (omega0/2)*xk`) satisfy
`p_rt^m(mu,mu') = (omega0/2) * p^m(mu,mu')` for every `m` -- this module
implements this directly (from `xk_rt` as input, the same formula, no
`omega0` re-applied), not by internally multiplying a physical-level
result by `omega0/2` a second time (this task's instruction 8: "Do not
apply omega0 again inside later reconstruction").
"""

from __future__ import annotations

import numpy as np

from venus_rt.rt.korkin_single_layer.legendre import korkin_normalized_assoc_legendre
from venus_rt.rt.korkin_single_layer.phase_moment_scaling import (
    _validated_1d_finite,
    fourier_azimuthal_weight,
)

__all__ = [
    "phase_fourier_moment_physical_xk",
    "phase_fourier_moment_rt_xk",
    "reconstruct_phase_function_fourier",
    "reconstruct_fourier_cosine_series",
]

_DOMAIN_ATOL = 1e-12


def _validated_direction_cosine(x, name: str) -> np.ndarray:
    x_arr = np.asarray(x, dtype=float)
    if not np.all(np.isfinite(x_arr)):
        raise ValueError(f"{name} must be finite")
    if not np.all(np.abs(x_arr) <= 1.0 + _DOMAIN_ATOL):
        raise ValueError(f"{name} must lie in [-1, 1], got {x!r}")
    return x_arr


def _validated_fourier_order(m) -> int:
    if isinstance(m, bool) or not isinstance(m, (int, np.integer)):
        raise ValueError(f"m must be a plain (non-bool) integer, got {m!r}")
    if m < 0:
        raise ValueError(f"m must be >= 0, got {m!r}")
    return int(m)


def _phase_fourier_moment(mu, mu_prime, m: int, coeffs: np.ndarray):
    """Shared core: p^m(mu,mu') = sum_{l=m}^{K} coeffs[l] * Q_l^m(mu)*Q_l^m(mu'),
    0.0 for m > K. `coeffs` may be physical (level-C) or RT-scaled
    (level-D) -- the formula is identical either way (linearity)."""
    mu_arr = _validated_direction_cosine(mu, "mu")
    mu_prime_arr = _validated_direction_cosine(mu_prime, "mu_prime")
    m = _validated_fourier_order(m)
    K = coeffs.size - 1

    # Broadcast mu/mu_prime to a common shape FIRST, so korkin_normalized_
    # assoc_legendre's outputs for each share an identical trailing shape
    # -- avoids ambiguous broadcasting between the shared leading l-axis
    # and each side's own (potentially different) direction-cosine shape.
    common_shape = np.broadcast_shapes(mu_arr.shape, mu_prime_arr.shape)
    mu_b = np.broadcast_to(mu_arr, common_shape)
    mu_prime_b = np.broadcast_to(mu_prime_arr, common_shape)

    if m > K:
        return np.zeros(common_shape) if common_shape else 0.0

    Q_mu = korkin_normalized_assoc_legendre(mu_b, K, m)  # (K-m+1,) + common_shape
    Q_mu_prime = korkin_normalized_assoc_legendre(mu_prime_b, K, m)  # (K-m+1,) + common_shape
    weights = coeffs[m : K + 1]
    weights_reshaped = weights.reshape((-1,) + (1,) * (Q_mu.ndim - 1))
    return np.sum(weights_reshaped * Q_mu * Q_mu_prime, axis=0)


def phase_fourier_moment_physical_xk(mu, mu_prime, m, xk):
    """`p^m(mu, mu')`, the m-th azimuthal Fourier moment of the phase
    function, using **physical (level-C)** Legendre moments `xk`
    (T030F/D018 convention -- already `(2l+1)`-scaled, no further scaling
    applied here). See module docstring for the full derivation.

    Parameters
    ----------
    mu, mu_prime : array_like
        Direction cosines, in ``[-1, 1]``.
    m : int
        Fourier order, ``>= 0``. ``m > K`` (``K = len(xk)-1``) gives
        exactly ``0.0``.
    xk : array_like, 1-D
        Physical (level-C) Legendre moments. **Not** the RT-scaled
        (level-D) ``xk_rt`` -- use `phase_fourier_moment_rt_xk` for that.

    Returns
    -------
    numpy.ndarray or float
        A new value; ``xk`` is never mutated.
    """
    xk_arr = _validated_1d_finite(xk, "xk")
    return _phase_fourier_moment(mu, mu_prime, m, xk_arr)


def phase_fourier_moment_rt_xk(mu, mu_prime, m, xk_rt):
    """`p_rt^m(mu, mu')`, the m-th azimuthal Fourier moment of the
    RT-scaled phase function, using **single-scattering-albedo-scaled
    (level-D)** Legendre moments `xk_rt` (T030G, `xk_rt=(omega0/2)*xk`).
    By linearity, `p_rt^m = (omega0/2)*p^m` for the corresponding
    physical `xk` -- computed here directly from `xk_rt` via the same
    formula, `omega0` is never re-applied (this task's instruction 8).

    Parameters
    ----------
    mu, mu_prime : array_like
        Direction cosines, in ``[-1, 1]``.
    m : int
        Fourier order, ``>= 0``. ``m > K`` gives exactly ``0.0``.
    xk_rt : array_like, 1-D
        RT-scaled (level-D) Legendre moments. **Not** the physical
        (level-C) ``xk``.

    Returns
    -------
    numpy.ndarray or float
    """
    xk_rt_arr = _validated_1d_finite(xk_rt, "xk_rt")
    return _phase_fourier_moment(mu, mu_prime, m, xk_rt_arr)


def reconstruct_fourier_cosine_series(angle, zeroth_order_component, higher_order_components):
    """Generic Fourier-cosine-series reconstruction:

        f(angle) = zeroth_order_component
                 + 2 * sum_{m=1}^{M} higher_order_components[m-1] * cos(m*angle)

    This is the frozen `1`-for-`m=0`/`2`-for-`m>0` weighting (T030G's
    `fourier_azimuthal_weight`, reused explicitly below, not
    re-encoded), applied generically -- usable for phase-function
    reconstruction (`reconstruct_phase_function_fourier`, this module)
    or, later, intensity reconstruction (T030L/M; this task's
    instruction 10 -- deliberately kept generic, with no parameter here
    named ``I0`` or similar, to avoid any confusion with the *unrelated*
    TOA incident-flux normalization constant ``TOA_INCIDENT_FLUX_I0``,
    T030G/D020).

    Parameters
    ----------
    angle : array_like
        The azimuthal angle (radians) to reconstruct at.
    zeroth_order_component : float or array_like
        The `m=0` Fourier component.
    higher_order_components : array_like, 1-D, length M
        The `m=1..M` Fourier components, ``higher_order_components[m-1]``
        for order `m`. May be empty (``M=0``, giving just the `m=0`
        term).

    Returns
    -------
    numpy.ndarray or float
    """
    angle_arr = np.asarray(angle, dtype=float)
    if not np.all(np.isfinite(angle_arr)):
        raise ValueError("angle must be finite")
    higher_arr = np.asarray(higher_order_components, dtype=float)
    if higher_arr.ndim != 1:
        raise ValueError(f"higher_order_components must be 1-D, got shape {higher_arr.shape!r}")

    total = np.asarray(zeroth_order_component, dtype=float) * fourier_azimuthal_weight(0)
    for i, component in enumerate(higher_arr):
        m = i + 1
        total = total + fourier_azimuthal_weight(m) * component * np.cos(m * angle_arr)
    return total


def reconstruct_phase_function_fourier(mu, mu_prime, delta_phi, xk, m_max=None):
    """Reconstruct the physical phase function `p(mu, mu', delta_phi)`
    from its Fourier moments (this task's instruction 3 -- moment
    generation and reconstruction kept conceptually separate: this
    function calls `phase_fourier_moment_physical_xk` for each order,
    then `reconstruct_fourier_cosine_series` to combine them).

    Parameters
    ----------
    mu, mu_prime : array_like
        Direction cosines, in ``[-1, 1]``.
    delta_phi : array_like
        Relative azimuth ``phi - phi'``, radians.
    xk : array_like, 1-D
        Physical (level-C) Legendre moments.
    m_max : int, optional
        Highest Fourier order to include (default: ``K = len(xk)-1``,
        the natural truncation -- orders beyond this are exactly zero
        per the module docstring, so including them would be a costly
        no-op). Pass a smaller value to reconstruct a deliberately
        Fourier-order-truncated approximation (e.g. the frozen
        benchmark's aerosol ``nm=10`` retained-order case).

    Returns
    -------
    numpy.ndarray or float
    """
    xk_arr = _validated_1d_finite(xk, "xk")
    K = xk_arr.size - 1
    m_max_val = K if m_max is None else _validated_fourier_order(m_max)

    p0 = phase_fourier_moment_physical_xk(mu, mu_prime, 0, xk_arr)
    higher = [phase_fourier_moment_physical_xk(mu, mu_prime, m, xk_arr) for m in range(1, m_max_val + 1)]
    higher_arr = np.array(higher, dtype=float) if higher else np.zeros((0,) + np.shape(p0))

    # reconstruct_fourier_cosine_series expects higher_order_components
    # as a 1-D array of scalars per order; when mu/mu_prime/delta_phi are
    # themselves arrays, build the reconstruction manually to preserve
    # broadcasting (the generic helper's 1-D-only contract is for the
    # simple synthetic-series case, T030K instruction 7).
    total = p0 * fourier_azimuthal_weight(0)
    delta_phi_arr = np.asarray(delta_phi, dtype=float)
    for m in range(1, m_max_val + 1):
        total = total + fourier_azimuthal_weight(m) * higher[m - 1] * np.cos(m * delta_phi_arr)
    return total
