"""Phase-function-moment coefficient hierarchy and single-scattering-
albedo scaling for the Korkin single-layer benchmark (T030G,
TASK_QUEUE.md, DECISIONS.md D019).

**This module is a normalization/convention gate, not a radiative-transfer
module.** It implements NO source-function integration, NO radiance, NO
Fourier-series summation (T030K), and NO TOA-flux/intensity
normalization (see "UNRESOLVED" below) -- only the algebraic
relationships between the several distinct coefficient concepts the
Korkin single-scattering formulation uses, so that later subtasks
(T030H onward) consume an unambiguous, explicitly-named quantity instead
of one overloaded ``xk`` array meaning different things in different
places (this task's instruction 2).

-------------------------------------------------------------------------
Coefficient hierarchy (TASK_QUEUE.md T030G instruction 2 -- five distinct,
separately-named concepts, with explicit transformation formulas)
-------------------------------------------------------------------------

**A. Physical normalized phase function** ``p(c)``, ``c = cos(Theta)``.
Normalized to unit angular mean (standard atmospheric-RT convention, not
Korkin-specific -- e.g. Liou, *An Introduction to Atmospheric Radiation*):

    0.5 * integral(-1, 1) p(c) dc = 1

**B. Physical ("reduced") Legendre expansion coefficients** ``chi_l``,
defined by expanding ``p`` as

    p(c) = sum_l (2*l + 1) * chi_l * P_l(c)

The normalization above forces ``chi_0 = 1`` for *any* valid phase
function: since ``integral(-1,1) P_l(c) dc`` is ``2`` for ``l=0`` and
``0`` for every ``l >= 1`` (standard Legendre-polynomial identity),
``integral(-1,1) p(c) dc = (2*0+1)*chi_0*2 = 2*chi_0``, and the
normalization above requires this to equal ``2``, so ``chi_0 = 1``
always. ``chi_1`` is, by the standard definition of
the scattering asymmetry parameter ``g = 0.5*integral(-1,1) c*p(c) dc``,
exactly ``chi_1 = g`` -- a textbook identity, not Korkin-specific,
independently checked against the aerosol case's paper-stated asymmetry
value below.

**C. `(2l+1)`-scaled moments** ``xk_l = (2*l+1) * chi_l``. **This is the
level the frozen benchmark's ``xk`` arrays are stored at**
(``experiments/configs/t030_korkin_single_layer_benchmark.yaml``,
BENCHMARK_SPEC.md Section 2/3: "already scaled by `(2k+1)`, per paper
Section 3.5") -- i.e. `xk_l` IS `b_l` in this module's own earlier
docstring language (T030F, DECISIONS.md D018), consumed directly, with
*no further* `(2l+1)` scaling, by
``venus_rt.rt.korkin_single_layer.phase_function.legendre_phase_function``
(unchanged by this task, per instruction 3: "If T030F naming/
documentation is ambiguous but numerically correct, minimally clarify it
rather than changing correct mathematics unnecessarily" -- T030F's own
implementation IS this level C already, and needed no code change).

**D. Single-scattering-albedo-scaled moments** ``xk_l^RT = (omega0/2) *
xk_l``. The known primary-source fact (human-operator transcription this
session, DECISIONS.md D019): the Korkin manuscript states, in its
single-scattering examples, that the moments supplied to those routines
are "scaled by half of the single scattering albedo" -- i.e. exactly this
``omega0/2`` factor applied to the level-C (already `(2l+1)`-scaled)
``xk``, matching BENCHMARK_SPEC.md's pre-existing note (T030A/D011) that
`xk` is "not yet scaled by `omega_0/2` -- that scaling is applied by the
solver, not stored in `xk` itself." This ``omega0/2`` factor is also
independently confirmable from standard (non-Korkin) plane-parallel
scattering-integral theory: the ``m=0`` azimuthal Fourier component of
the scattering source function picks up exactly a factor
``(omega0/4pi) * integral(0,2pi) dphi' = omega0/2`` after the trivial
azimuthal integral (Chandrasekhar 1960; Liou 2002, Ch. 6) -- this is
*not* a Korkin-specific convention, so its physical origin can be
verified independent of reading the paper's own symbols. See D019 for
the full derivation.

**E. Fourier-order (``m``) source-function moments.** For ``m > 0``, the
same level-D scaling (``omega0/2``, per-degree-``l``, unchanged from
level D) is used together with the Schmidt-normalized
``Q_l^m(mu)*Q_l^m(mu0)`` product (via the addition theorem, T030D
D015/D016) in place of ``P_l(c)`` in the source-function sum. A
*separate*, multiplicative Fourier-reconstruction weight -- ``1.0`` for
``m=0``, ``2.0`` for ``m>0`` (BENCHMARK_SPEC.md's already-documented
``deltm0``, T030B/D012) -- is applied when the individual Fourier orders
are summed back into an azimuth-dependent intensity, NOT baked into
either the per-order ``omega0/2`` scaling or the ``Q_l^m`` normalization
itself. This module exposes that weight as a frozen constant
(``fourier_azimuthal_weight``) for T030K to consume later -- **this
module does not implement the Fourier summation itself** (this task's
instruction 6/7).

Transformation formulas (all pure, non-mutating -- return new arrays):

    chi_l          = xk_l / (2*l + 1)                    [C -> B]
    xk_l           = (2*l + 1) * chi_l                    [B -> C]
    xk_l^RT        = (omega0 / 2) * xk_l                  [C -> D]
    xk_l           = xk_l^RT * (2 / omega0)               [D -> C, omega0 != 0]

-------------------------------------------------------------------------
UNRESOLVED (this task's instruction 5): TOA solar-flux / benchmark-
intensity absolute normalization
-------------------------------------------------------------------------

**This module does NOT determine, assume, or implement any TOA
solar-flux normalization** (e.g. whether the benchmark's reported
"intensity" corresponds to a convention with ``F0 = 1``, ``pi*F0 = 1``,
``mu0*F0 = 1``, or another specific dimensionless choice). Every relevant
project record (BENCHMARK_SPEC.md, established independently across
T030A/D011, T030B/D012, and re-checked again in this task) states that
the paper's Eq. 25 (and the related BOA reflection terms, Eq. 17/28-30)
could not be read for their literal symbolic content -- only the
surrounding narrative prose extracted cleanly, which establishes
*qualitatively* that Eq. 25's normalization choice introduces factors of
2 into the BOA reflection terms and interacts with an erratum-flagged
``pi/mu_0`` factor in Eq. 17, but not the *quantitative* relationship
between "intensity" and a physical incident flux. This project's PDF-
rendering tooling remains unavailable in this environment (re-confirmed
this session; see D019) and no new primary-source evidence pinning this
down was supplied for this task (unlike the `omega0/2` fact and the
Eq. 14/15 and Table 2 facts supplied in earlier sessions, D015/D016).
**Per this task's own explicit instruction, this is recorded as
EVIDENCE REQUIRED / EXTERNAL RESEARCH REQUIRED, not guessed** -- see
DECISIONS.md D019 and TASK_QUEUE.md T030G for the full record. T030H
(the exact single-scattering closed-form solution) cannot correctly
reproduce absolute benchmark intensities until this is resolved, even
though the coefficient-hierarchy machinery in this module is unaffected
by it (every transformation above is a pure ratio/scaling of moments,
with no dependence on the absolute flux normalization).
"""

from __future__ import annotations

import numpy as np

__all__ = [
    "physical_moments_from_scaled_moments",
    "scaled_moments_from_physical_moments",
    "validate_single_scattering_albedo",
    "apply_single_scattering_albedo_scaling",
    "remove_single_scattering_albedo_scaling",
    "fourier_azimuthal_weight",
    "AZIMUTHAL_M0_ALBEDO_FACTOR",
]

#: The `1/2` in `xk_l^RT = (omega0/2)*xk_l` -- the standard, non-Korkin-
#: specific `m=0` azimuthal-integral normalization factor (see module
#: docstring, level D). Exposed as a named constant so its origin is
#: documented in exactly one place, not re-derived ad hoc by callers.
AZIMUTHAL_M0_ALBEDO_FACTOR = 0.5


def _validated_1d_finite(xk, name: str) -> np.ndarray:
    xk_arr = np.array(xk, dtype=float, copy=True)  # explicit copy: never mutate caller's array
    if xk_arr.ndim != 1:
        raise ValueError(f"{name} must be 1-D, got shape {xk_arr.shape!r}")
    if xk_arr.size < 1:
        raise ValueError(f"{name} must have at least one coefficient")
    if not np.all(np.isfinite(xk_arr)):
        raise ValueError(f"{name} must be finite")
    return xk_arr


def _degrees(n: int) -> np.ndarray:
    return np.arange(n, dtype=float)


def physical_moments_from_scaled_moments(xk):
    """Level C -> B: ``chi_l = xk_l / (2*l + 1)``.

    Parameters
    ----------
    xk : array_like, 1-D
        `(2l+1)`-scaled moments (level C -- the frozen benchmark's own
        ``xk`` arrays are already at this level).

    Returns
    -------
    numpy.ndarray
        ``chi_l``, a new array (input is never mutated).
    """
    xk_arr = _validated_1d_finite(xk, "xk")
    return xk_arr / (2.0 * _degrees(xk_arr.size) + 1.0)


def scaled_moments_from_physical_moments(chi):
    """Level B -> C: ``xk_l = (2*l + 1) * chi_l``.

    Parameters
    ----------
    chi : array_like, 1-D
        Physical ("reduced") Legendre expansion coefficients (level B).

    Returns
    -------
    numpy.ndarray
        ``xk_l``, a new array (input is never mutated).
    """
    chi_arr = _validated_1d_finite(chi, "chi")
    return (2.0 * _degrees(chi_arr.size) + 1.0) * chi_arr


def validate_single_scattering_albedo(omega0) -> float:
    """Reject ``omega0`` outside the physically allowed interval
    ``[0, 1]`` (this task's instruction 4) -- no special benchmark
    exception is needed, since the frozen benchmark's own
    ``omega0 = 0.99999999`` already lies within this interval.

    Returns
    -------
    float
        The validated ``omega0``.
    """
    if isinstance(omega0, bool) or not isinstance(omega0, (int, float, np.integer, np.floating)):
        raise ValueError(f"omega0 must be a plain (non-bool) real number, got {omega0!r}")
    omega0 = float(omega0)
    if not np.isfinite(omega0):
        raise ValueError(f"omega0 must be finite, got {omega0!r}")
    if not (0.0 <= omega0 <= 1.0):
        raise ValueError(f"omega0 must lie in [0, 1], got {omega0!r}")
    return omega0


def apply_single_scattering_albedo_scaling(xk, omega0):
    """Level C -> D: ``xk_l^RT = (omega0 / 2) * xk_l`` (see module
    docstring, level D, for the primary-source and standard-theory
    justification of the `1/2` factor).

    Parameters
    ----------
    xk : array_like, 1-D
        `(2l+1)`-scaled moments (level C).
    omega0 : float
        Single-scattering albedo, validated to lie in ``[0, 1]``.

    Returns
    -------
    numpy.ndarray
        ``xk_l^RT``, a new array (input is never mutated). ``omega0=0``
        gives an all-zero array (scattering source vanishes, pure-
        absorption limit); ``omega0=1`` gives exactly ``xk/2``
        (conservative-scattering limit -- the `1/2` survives even at
        full albedo, since it is the azimuthal-integral factor, not part
        of the albedo itself).
    """
    xk_arr = _validated_1d_finite(xk, "xk")
    omega0 = validate_single_scattering_albedo(omega0)
    return (omega0 * AZIMUTHAL_M0_ALBEDO_FACTOR) * xk_arr


def remove_single_scattering_albedo_scaling(xk_rt, omega0):
    """Level D -> C (inverse of ``apply_single_scattering_albedo_
    scaling``): ``xk_l = xk_l^RT * (2 / omega0)``.

    Parameters
    ----------
    xk_rt : array_like, 1-D
        Single-scattering-albedo-scaled moments (level D).
    omega0 : float
        Single-scattering albedo used to produce ``xk_rt``, validated to
        lie in ``[0, 1]``.

    Returns
    -------
    numpy.ndarray
        ``xk_l``, a new array (input is never mutated).

    Raises
    ------
    ValueError
        If ``omega0 == 0`` (the forward scaling is not invertible at
        ``omega0=0`` -- every level-C array maps to the same all-zero
        level-D array, so no unique inverse exists).
    """
    xk_rt_arr = _validated_1d_finite(xk_rt, "xk_rt")
    omega0 = validate_single_scattering_albedo(omega0)
    if omega0 == 0.0:
        raise ValueError("cannot invert single-scattering-albedo scaling at omega0=0 (not invertible)")
    return xk_rt_arr * (2.0 / omega0)


def fourier_azimuthal_weight(m: int) -> float:
    """The frozen Fourier-reconstruction weight ("deltm0",
    BENCHMARK_SPEC.md/T030B/D012): ``1.0`` for ``m=0``, ``2.0`` for
    ``m>0``. **This function only exposes the frozen constant -- it does
    NOT implement, apply, or sum any Fourier series** (that is T030K's
    scope, per this task's instruction 6: "Do NOT implement the full
    Fourier representation... The purpose here is only to freeze the
    algebraic normalization so T030K cannot later choose it ad hoc").

    Parameters
    ----------
    m : int
        Fourier order, ``>= 0``.

    Returns
    -------
    float
        ``1.0`` if ``m == 0``, else ``2.0``.
    """
    if isinstance(m, bool) or not isinstance(m, (int, np.integer)):
        raise ValueError(f"m must be a plain (non-bool) integer, got {m!r}")
    if m < 0:
        raise ValueError(f"m must be >= 0, got {m!r}")
    return 1.0 if m == 0 else 2.0
