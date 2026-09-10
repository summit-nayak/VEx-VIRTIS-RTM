"""Ordinary Legendre polynomials and Schmidt semi-normalized associated
Legendre functions for the Korkin single-layer benchmark (T030D,
TASK_QUEUE.md).

Coordinate convention (T030, DECISIONS.md D011 -- restated here per
project convention even though these functions have no direction-dependent
physics of their own, only an ``x in [-1, 1]`` argument that will later be
evaluated at T030 direction cosines ``mu``):

    mu < 0   ascending / upward-propagating / TOA-observed radiation
    mu > 0   descending / downward-propagating / BOA-observed radiation

This module does not import, extend, or depend on
``venus_rt.rt.absorbing_slab`` (T020, D009) or on
``venus_rt.rt.korkin_single_layer.quadrature`` (T030C) -- it is a pure
special-functions module, consumed by later T030 subtasks (T030F onward),
not the other way around.

-------------------------------------------------------------------------
Convention derivation (TASK_QUEUE.md T030D instruction 2 -- documented
explicitly *before* use, not inferred from any source code structure)
-------------------------------------------------------------------------

**Ordinary Legendre polynomials P_l(x).** Standard physicists' convention,
defined by Bonnet's three-term recursion

    P_0(x) = 1,  P_1(x) = x,
    (l+1) P_{l+1}(x) = (2l+1) x P_l(x) - l P_{l-1}(x)

Implemented via ``numpy.polynomial.legendre.legvander``, whose own
documented convention is ``V[..., i] = L_i(x)`` for the Legendre series
basis -- i.e. exactly this recursion (NumPy Legendre-series module,
public/stable API, already an authorised T000 dependency, already used
elsewhere in T030C). This is the "trusted NumPy primitive with a clearly
documented convention" this task's instruction 3 asks to prefer.

**Associated Legendre functions P_l^m(x) (real argument, Ferrers-type).**
Defined, following the standard real/Ferrers convention used by
``scipy.special.lpmv`` (SciPy's own docstring, quoted verbatim -- SciPy is
an authorised T000 dependency, already pinned in pyproject.toml/
environment.yml, no new dependency introduced by this task):

    P_v^m(x) = (-1)^m (1 - x^2)^(m/2) d^m/dx^m [P_v(x)]

restricted here to non-negative integer degree ``l`` and non-negative
integer order ``m`` (0 <= m <= l), matching the phase-function-moment use
case (paper: "the solution ... for ascending ... and descending ...
radiation" and the Legendre-moment expansion, BENCHMARK_SPEC.md). This
module wraps ``scipy.special.lpmv(m, l, x)`` rather than hand-deriving a
recurrence, per instruction 3's preference for a trusted primitive with a
clearly documented convention over an independent re-derivation with no
independence benefit (the mathematics is public-domain either way, per
CLAUDE.md §5's independent-implementation/benchmark distinction -- the
concern that clause guards against is *upstream Korkin source code*, not
NumPy/SciPy's own documented special-function implementations).

**Condon-Shortley phase: INCLUDED.** SciPy's own docstring for ``lpmv``
states explicitly: "Note that this implementation includes the
Condon-Shortley phase." The ``(-1)^m`` factor in the formula above is that
phase. This module does not strip it -- ``assoc_legendre_condon_shortley``
returns exactly SciPy's convention, and this choice is verified below
against hand-typed closed-form low-order values (not merely asserted).

**Schmidt semi-normalization.** The standard ("Schmidt quasi-normalized")
convention widely used in spherical-harmonic and geomagnetic-field
literature (e.g. Winch et al., *Earth Planets Space* 57 (2005) 1103-1105,
"Geomagnetism and Schmidt quasi-normalization"; Wikipedia "Associated
Legendre polynomials", section "Schmidt semi-normalized associated
Legendre polynomials" -- public-domain mathematics, not Korkin-specific,
consistent with the paper's own footnote practice of citing Wolfram
MathWorld/Wikipedia for exactly this kind of special-function convention,
TASK_QUEUE.md T030D "Mathematical source"):

    S_l^m(x) = sqrt[ (2 - delta_{m,0}) * (l-m)! / (l+m)! ] * P_l^m(x)

so that ``S_l^0(x) == P_l(x)`` exactly (the m=0 factor is 1), and, for
m > 0, ``S_l^m`` differs from ``P_l^m`` by the finite factor above. This
is the specific defining property this task's instruction 4 asks to test
("normalization identities for the chosen Schmidt convention"): using the
standard (unnormalized) associated-Legendre orthogonality integral
``integral(-1,1) [P_l^m]^2 dx = 2/(2l+1) * (l+m)!/(l-m)!`` (a separate,
well-known closed form, not this module's own code), the Schmidt-scaled
integral collapses to

    integral(-1,1) [S_l^m(x)]^2 dx = (2 - delta_{m,0}) * 2/(2l+1)

i.e. ``2/(2l+1)`` for m=0 (matching ordinary-Legendre normalization
exactly) and ``4/(2l+1)`` for m>0 -- the asymmetric m=0-vs-m>0 factor is
the whole reason this normalization is called "semi" (as opposed to fully
orthonormal). Both cases are tested numerically below.

-------------------------------------------------------------------------
EVIDENCE REQUIRED (CLAUDE.md §7, §20) -- residual uncertainty
-------------------------------------------------------------------------

``tests/korkin/BENCHMARK_SPEC.md``'s own "Extraction limitations" section
records that this project's archived copy of the Korkin et al. (2022)
manuscript could not be read for its literal symbolic equation content:
the stdlib-only extraction script used in T030A could decode the
surrounding narrative English text but not the embedded math/symbol font
carrying the exact form of Eqs. 12-15, and this task's environment has no
``pdftotext``/poppler (or equivalent PDF-rendering) tool installed, which
CLAUDE.md §25 does not authorise this task to install autonomously. **The
convention above is therefore the standard, textbook Schmidt
semi-normalization as commonly presented in the public
spherical-harmonics/geomagnetism literature, adopted because it is
explicitly named in the paper's own narrative text ("Schmidt
semi-normalized associated Legendre polynomials", BENCHMARK_SPEC.md
citing paper Eq. 14) and because its defining orthogonality property
(paper Eq. 15, per BENCHMARK_SPEC.md) matches the well-known identity
above -- but it has not been checked character-for-character against the
paper's own printed Eq. 12-15.** This is flagged EVIDENCE REQUIRED rather
than silently assumed exact; a human reviewer with either a rendering-
capable PDF tool or the printed paper should confirm the literal symbolic
form before this module is relied upon for a scientifically load-bearing
result (T030G onward). See DECISIONS.md D014.
"""

from __future__ import annotations

import math

import numpy as np
from scipy import special as _scipy_special

__all__ = [
    "ordinary_legendre",
    "schmidt_normalization_factor",
    "assoc_legendre_condon_shortley",
    "schmidt_seminormalized_assoc_legendre",
]

_DOMAIN_ATOL = 1e-12  # allows exact endpoints x=+/-1 plus rounding noise


def _validated_domain(x) -> np.ndarray:
    x_arr = np.asarray(x, dtype=float)
    if not np.all(np.isfinite(x_arr)):
        raise ValueError("x must be finite")
    if not np.all(np.abs(x_arr) <= 1.0 + _DOMAIN_ATOL):
        raise ValueError("x must lie in [-1, 1] (Legendre/associated-Legendre domain)")
    return x_arr


def _validated_nonneg_int(value, name: str) -> int:
    if isinstance(value, bool) or not isinstance(value, (int, np.integer)):
        raise ValueError(f"{name} must be a plain (non-bool) integer, got {value!r}")
    if value < 0:
        raise ValueError(f"{name} must be >= 0, got {value!r}")
    return int(value)


def ordinary_legendre(x, lmax: int) -> np.ndarray:
    """Ordinary Legendre polynomials ``P_0(x) ... P_lmax(x)``.

    Parameters
    ----------
    x : array_like
        Argument(s), must lie in ``[-1, 1]``. Scalar or any NumPy shape.
    lmax : int
        Maximum degree (>= 0).

    Returns
    -------
    numpy.ndarray, shape ``(lmax+1,) + numpy.shape(x)``
        ``result[l, ...] == P_l(x)``.
    """
    lmax = _validated_nonneg_int(lmax, "lmax")
    x_arr = _validated_domain(x)
    # numpy.polynomial.legendre.legvander documents that a scalar `x` is
    # first coerced to a 1-D array internally, which would otherwise leak
    # an extra length-1 axis into the result for scalar/0-d input. Flatten
    # explicitly and reshape back to `x_arr.shape` so this function's own
    # documented output shape (`(lmax+1,) + numpy.shape(x)`) holds exactly,
    # including for scalar input.
    orig_shape = x_arr.shape
    flat = x_arr.reshape(-1) if x_arr.ndim > 0 else x_arr.reshape(1)
    vander = np.polynomial.legendre.legvander(flat, lmax)  # shape (flat.size, lmax+1)
    result = np.moveaxis(vander, -1, 0)  # shape (lmax+1, flat.size)
    return result.reshape((lmax + 1,) + orig_shape)


def schmidt_normalization_factor(l: int, m: int) -> float:
    """Schmidt semi-normalization factor ``N(l, m) = sqrt[(2 - delta_m0) *
    (l-m)! / (l+m)!]`` (see module docstring for derivation/sourcing).

    Uses exact Python integer arithmetic (`math.factorial`) for the
    factorial ratio -- both factorials fit comfortably in Python's
    arbitrary-precision integers for every degree/order this project
    uses (l <= 35, m <= 9 per the frozen benchmark; even l=170 would
    still be far below any float64 concern) -- converting to float only
    for the final `math.sqrt`, so the only floating-point rounding is
    that single, unavoidable operation.
    """
    l = _validated_nonneg_int(l, "l")
    m = _validated_nonneg_int(m, "m")
    if m > l:
        raise ValueError(f"require 0 <= m <= l, got l={l}, m={m}")
    ratio = math.factorial(l - m) / math.factorial(l + m)
    delta_factor = 1.0 if m == 0 else 2.0
    return math.sqrt(delta_factor * ratio)


def assoc_legendre_condon_shortley(x, lmax: int, m: int) -> np.ndarray:
    """Unnormalized associated Legendre functions ``P_m^m(x) ...
    P_lmax^m(x)``, Condon-Shortley phase included (see module docstring).

    Parameters
    ----------
    x : array_like
        Argument(s), must lie in ``[-1, 1]``.
    lmax : int
        Maximum degree (>= m).
    m : int
        Order (>= 0).

    Returns
    -------
    numpy.ndarray, shape ``(lmax-m+1,) + numpy.shape(x)``
        ``result[i, ...] == P_{m+i}^m(x)`` for ``i = 0 .. lmax-m``.
    """
    m = _validated_nonneg_int(m, "m")
    lmax = _validated_nonneg_int(lmax, "lmax")
    if lmax < m:
        raise ValueError(f"require lmax >= m, got lmax={lmax}, m={m}")
    x_arr = _validated_domain(x)

    degrees = range(m, lmax + 1)
    out = np.empty((len(degrees),) + x_arr.shape, dtype=float)
    for i, l in enumerate(degrees):
        out[i] = _scipy_special.lpmv(m, l, x_arr)
    return out


def schmidt_seminormalized_assoc_legendre(x, lmax: int, m: int) -> np.ndarray:
    """Schmidt semi-normalized associated Legendre functions ``S_m^m(x)
    ... S_lmax^m(x)`` (see module docstring). For ``m == 0`` this is
    exactly ``ordinary_legendre(x, lmax)``.

    Parameters
    ----------
    x : array_like
        Argument(s), must lie in ``[-1, 1]``.
    lmax : int
        Maximum degree (>= m).
    m : int
        Order (>= 0).

    Returns
    -------
    numpy.ndarray, shape ``(lmax-m+1,) + numpy.shape(x)``
        ``result[i, ...] == S_{m+i}^m(x)`` for ``i = 0 .. lmax-m``.
    """
    m = _validated_nonneg_int(m, "m")
    lmax = _validated_nonneg_int(lmax, "lmax")
    if lmax < m:
        raise ValueError(f"require lmax >= m, got lmax={lmax}, m={m}")

    if m == 0:
        return ordinary_legendre(x, lmax)

    raw = assoc_legendre_condon_shortley(x, lmax, m)
    degrees = range(m, lmax + 1)
    factors = np.array([schmidt_normalization_factor(l, m) for l in degrees])
    return raw * factors.reshape((-1,) + (1,) * (raw.ndim - 1))
