"""Exact closed-form atmospheric single-scattering solution for the
homogeneous Korkin single-layer benchmark (T030H, TASK_QUEUE.md,
DECISIONS.md D021).

**Atmosphere only.** This module contains NO surface reflection (direct-
beam Lambertian, diffuse, or surface-atmosphere coupling) — that is
T030J's and later multiple-scattering work's scope, per this task's
instruction 8. No function here accepts a surface-albedo argument (see
``tests/korkin/test_single_scattering.py`` for a structural check that
this remains true).

Coordinate convention (T030, DECISIONS.md D011/D012/D017/D018/D020 — the
same convention already restated by every prior T030 module):

    tau = 0       TOA, tau = tau0    BOA, tau increasing downward
    mu < 0        ascending / upward-propagating / TOA-observed radiation
    mu > 0        descending / downward-propagating / BOA-observed radiation
    mu0 = cos(SZA) > 0   downward-propagating direct-beam cosine (T030F, D018)
    I0 = 2*pi            TOA incident-flux normalization (T030G, D020)

-------------------------------------------------------------------------
Coefficient-scaling contract (this task's instruction 3 — one explicit
level, never an ambiguous ``xk``)
-------------------------------------------------------------------------

**Every function in this module accepts ONLY `xk_rt` — the
single-scattering-albedo-scaled ("RT-scaled", level D) Legendre moments,
`xk_rt_l = (omega0/2) * xk_l`, defined and produced by
`venus_rt.rt.korkin_single_layer.phase_moment_scaling.
apply_single_scattering_albedo_scaling` (T030G, D019/D020).** No function
here takes an `omega0` argument, and none re-applies any albedo scaling
internally — this makes double-application of the `omega0/2` factor
structurally impossible from *within* this module (there is nothing here
to double-apply it to): a caller starting from physical (level-C) `xk`
and a single-scattering albedo must call
``phase_moment_scaling.apply_single_scattering_albedo_scaling(xk, omega0)``
themselves, exactly once, before calling anything in this module. Every
parameter is named `xk_rt`, never the bare, level-ambiguous `xk` this
task's instruction 3 explicitly warns against.

-------------------------------------------------------------------------
Governing formal solution (TASK_QUEUE.md T030H instruction 1 — derived
here from the formal RTE integral, not copied from upstream `gsit`
structure)
-------------------------------------------------------------------------

The scalar RTE (T030 convention) is ``mu * dI/dtau = I - J``. Restricted
to single scattering of the attenuated direct beam only (no surface
term, no diffuse multiple-scattering feedback — exactly T030H's scope),
the source function at optical depth ``t`` is

    J(t, mu, phi) = p_rt(cos(Theta(mu, mu0, phi))) * exp(-t / mu0)

with ``p_rt`` the RT-scaled phase function (T030F's
``legendre_phase_function`` evaluated on `xk_rt`) and ``cos(Theta)`` from
T030F's ``cos_scattering_angle`` (the outgoing direction is `mu`, the
incident direct-beam direction `mu0`).

**A. Upward (ascending, mu < 0) intensity observed at TOA.** With no
diffuse radiation entering from below (T030H excludes any surface
boundary term entirely — there is no BOA-reflected seed to integrate),
the standard formal solution integrating along the upward path from BOA
to TOA, writing ``mup = -mu > 0``, is

    I(0, mu<0) = integral(0, tau0) J(t) * exp(-t/mup) dt/mup

Substituting ``J`` and evaluating the elementary exponential integral
(worked out explicitly, not merely quoted):

    I(0, mu<0) = p_rt/mup * integral(0,tau0) exp(-t*(1/mu0+1/mup)) dt
               = p_rt * mu0/(mu0+mup) * [1 - exp(-tau0/mup - tau0/mu0)]

**B. Downward (descending, mu > 0) intensity observed at BOA.** With zero
diffuse radiation entering at TOA (BENCHMARK_SPEC.md Section 1, "TOA:
descending diffuse radiation is zero"), the formal solution integrating
from TOA to BOA is

    I(tau0, mu>0) = integral(0, tau0) J(t) * exp(-(tau0-t)/mu) dt/mu

Evaluating (worked out explicitly): let ``k = 1/mu - 1/mu0``. For
``mu != mu0`` (``k != 0``):

    I(tau0, mu>0) = p_rt * mu0/(mu0-mu) * [exp(-tau0/mu0) - exp(-tau0/mu)]

**C. The `mu -> mu0` limit.** As ``k -> 0`` the bracket above and
``mu0-mu`` both vanish; L'Hopital (or a direct Taylor expansion of the
elementary integral ``integral(0,tau0) exp(t*k) dt -> tau0`` as ``k->0``)
gives the well-defined limit

    I(tau0, mu0) = p_rt * (tau0/mu0) * exp(-tau0/mu0)

Both A and B/C were independently re-derived from the formal integral in
this task (not copied from the problem statement) and confirmed to match
exactly; see DECISIONS.md D021 for the full worked derivation.

-------------------------------------------------------------------------
Numerically stable mu -> mu0 evaluation (this task's instruction 2 —
DECISIONS.md D021)
-------------------------------------------------------------------------

The direct form of B, ``mu0/(mu0-mu) * [exp(-tau0/mu0)-exp(-tau0/mu)]``,
is a textbook catastrophic-cancellation hazard as ``mu -> mu0``: both the
denominator and the bracket vanish, and their floating-point-computed
values individually lose relative precision as ``mu`` approaches ``mu0``
(demonstrated numerically in ``tests/korkin/test_single_scattering.py``:
this naive form loses ~4-5 significant digits already at
``mu = mu0*(1+1e-12)`` and is materially wrong, not merely imprecise, by
``mu = mu0*(1+1e-15)``).

This module instead evaluates a single, branch-minimal, algebraically
equivalent reformulation (derived in this task, not fitted to any
observed benchmark output — this task's explicit instruction 2), using
`expm1` for the one genuinely small-argument exponential difference:
writing ``z = tau0*(1/mu0 - 1/mu) = -tau0*k``,

    I(tau0, mu) = p_rt * tau0 * exp(-tau0/mu0) * ratio(z) / mu

where ``ratio(z) = expm1(z)/z`` for ``z != 0`` and ``ratio(0) = 1``
*exactly* (the analytic ``z->0`` limit of ``expm1(z)/z``, matching case C
above precisely when ``mu=mu0`` makes ``z`` identically zero). This
single formula is used for *every* `mu`, not merely near `mu0` — it is
algebraically identical to case B away from `mu0` (verified in tests to
agree with the naive form there to machine precision) and reduces
smoothly, with no branch on approximate closeness, to case C's exact
value at `mu=mu0`. The only conditional is the mathematically *exact*
equality `z == 0` inside `_expm1_ratio` (true if and only if `mu` is
bit-identically `mu0`, or more generally whenever `1/mu0 == 1/mu` in
floating point) — **not a fitted epsilon, tolerance, or benchmark-derived
threshold**, satisfying this task's explicit prohibition on exactly that.
`numpy.expm1` itself is the standard, well-conditioned IEEE-754 primitive
for `exp(z)-1` at small `|z|` (avoiding the same cancellation `exp(z)-1`
would otherwise suffer), so `ratio(z)` remains accurate to full relative
precision for every finite `z`, including values many orders of magnitude
smaller than would trigger cancellation in the naive form.

Case A's bracket `1 - exp(-x)` (``x = tau0/mup + tau0/mu0 >= 0``) uses
`-numpy.expm1(-x)` for the same reason (accurate for small `x`, i.e. the
optically-thin limit, section 6 below) — a minor but real precision
improvement with no cost, applied uniformly rather than only where
`instruction 2` explicitly flagged the hazard.
"""

from __future__ import annotations

import numpy as np

from venus_rt.rt.korkin_single_layer.phase_function import legendre_phase_function
from venus_rt.rt.korkin_single_layer.scattering_geometry import cos_scattering_angle

__all__ = [
    "exact_single_scattering_toa_upward",
    "exact_single_scattering_boa_downward",
]

_MU0_DOMAIN_ATOL = 1e-12
_MU_DOMAIN_ATOL = 1e-12


def _expm1_ratio(z):
    """``(exp(z)-1)/z`` for any finite `z`, with the exact analytic limit
    ``1.0`` at ``z=0`` -- see module docstring, "Numerically stable
    mu -> mu0 evaluation". The `z == 0` branch is a mathematically exact
    equality check, not a fitted tolerance."""
    z_arr = np.asarray(z, dtype=float)
    is_zero = z_arr == 0.0
    z_safe = np.where(is_zero, 1.0, z_arr)  # avoid 0/0 in the unused branch
    return np.where(is_zero, 1.0, np.expm1(z_safe) / z_safe)


def _validated_tau0(tau0) -> float:
    if isinstance(tau0, bool) or not isinstance(tau0, (int, float, np.integer, np.floating)):
        raise ValueError(f"tau0 must be a plain (non-bool) real number, got {tau0!r}")
    tau0 = float(tau0)
    if not np.isfinite(tau0):
        raise ValueError(f"tau0 must be finite, got {tau0!r}")
    if tau0 < 0.0:
        raise ValueError(f"tau0 must be >= 0, got {tau0!r}")
    return tau0


def _validated_mu0(mu0) -> float:
    if isinstance(mu0, bool) or not isinstance(mu0, (int, float, np.integer, np.floating)):
        raise ValueError(f"mu0 must be a plain (non-bool) real number, got {mu0!r}")
    mu0 = float(mu0)
    if not np.isfinite(mu0):
        raise ValueError(f"mu0 must be finite, got {mu0!r}")
    if not (0.0 < mu0 <= 1.0 + _MU0_DOMAIN_ATOL):
        raise ValueError(
            f"mu0 must satisfy 0 < mu0 <= 1 (downward direct-beam cosine, T030F/D018), got {mu0!r}"
        )
    return min(mu0, 1.0)


def _validated_upward_mu(mu) -> np.ndarray:
    mu_arr = np.asarray(mu, dtype=float)
    if not np.all(np.isfinite(mu_arr)):
        raise ValueError("mu must be finite")
    if not np.all((mu_arr < 0.0) & (mu_arr >= -1.0 - _MU_DOMAIN_ATOL)):
        raise ValueError(
            f"upward (ascending) API requires mu strictly < 0 and >= -1, got {mu!r}"
        )
    return mu_arr


def _validated_downward_mu(mu) -> np.ndarray:
    mu_arr = np.asarray(mu, dtype=float)
    if not np.all(np.isfinite(mu_arr)):
        raise ValueError("mu must be finite")
    if not np.all((mu_arr > 0.0) & (mu_arr <= 1.0 + _MU_DOMAIN_ATOL)):
        raise ValueError(
            f"downward (descending) API requires mu strictly > 0 and <= 1, got {mu!r}"
        )
    return mu_arr


def exact_single_scattering_toa_upward(mu, mu0, relative_azimuth, tau0, xk_rt):
    """Exact single-scattering intensity observed ascending at TOA
    (case A, module docstring).

    Parameters
    ----------
    mu : array_like
        Outgoing (observed) propagation-direction cosine(s). Must be
        strictly ``< 0`` (T030 ascending convention) and ``>= -1``.
    mu0 : float
        Direct-beam propagation-direction cosine, ``cos(SZA)``. Must
        satisfy ``0 < mu0 <= 1`` (T030F/D018 convention).
    relative_azimuth : array_like
        ``phi - phi0``, radians (T030F ``cos_scattering_angle``
        convention).
    tau0 : float
        Total column optical depth, ``>= 0`` (``tau0=0`` is a valid
        zero-path case, giving zero intensity).
    xk_rt : array_like, 1-D
        Single-scattering-albedo-scaled ("RT-scaled", level D) Legendre
        moments -- see module docstring, "Coefficient-scaling contract".
        **Not** the physical (level-C) ``xk``.

    Returns
    -------
    numpy.ndarray or float
        The exact single-scattering intensity, broadcast over `mu` and
        `relative_azimuth`.
    """
    mu_arr = _validated_upward_mu(mu)
    mu0_val = _validated_mu0(mu0)
    tau0_val = _validated_tau0(tau0)

    cos_theta = cos_scattering_angle(mu_arr, mu0_val, relative_azimuth)
    p_rt = legendre_phase_function(cos_theta, xk_rt)

    mup = -mu_arr
    exponent = -(tau0_val / mup + tau0_val / mu0_val)
    bracket = -np.expm1(exponent)  # = 1 - exp(exponent), stable for small |exponent|
    return p_rt * (mu0_val / (mu0_val + mup)) * bracket


def exact_single_scattering_boa_downward(mu, mu0, relative_azimuth, tau0, xk_rt):
    """Exact single-scattering intensity observed descending at BOA
    (cases B and C, module docstring), using the numerically stable
    `expm1`-based formulation uniformly for every `mu` (including exactly
    `mu=mu0`) -- see module docstring, "Numerically stable mu -> mu0
    evaluation".

    Parameters
    ----------
    mu : array_like
        Outgoing (observed) propagation-direction cosine(s). Must be
        strictly ``> 0`` (T030 descending convention) and ``<= 1``.
    mu0 : float
        Direct-beam propagation-direction cosine, ``cos(SZA)``. Must
        satisfy ``0 < mu0 <= 1``.
    relative_azimuth : array_like
        ``phi - phi0``, radians.
    tau0 : float
        Total column optical depth, ``>= 0``.
    xk_rt : array_like, 1-D
        Single-scattering-albedo-scaled ("RT-scaled", level D) Legendre
        moments -- see module docstring. **Not** the physical (level-C)
        ``xk``.

    Returns
    -------
    numpy.ndarray or float
        The exact single-scattering intensity, broadcast over `mu` and
        `relative_azimuth`. Smooth and accurate across `mu=mu0`, with no
        discontinuity or accuracy loss (see module docstring).
    """
    mu_arr = _validated_downward_mu(mu)
    mu0_val = _validated_mu0(mu0)
    tau0_val = _validated_tau0(tau0)

    cos_theta = cos_scattering_angle(mu_arr, mu0_val, relative_azimuth)
    p_rt = legendre_phase_function(cos_theta, xk_rt)

    z = tau0_val * (1.0 / mu0_val - 1.0 / mu_arr)
    ratio = _expm1_ratio(z)
    return p_rt * tau0_val * np.exp(-tau0_val / mu0_val) * ratio / mu_arr
