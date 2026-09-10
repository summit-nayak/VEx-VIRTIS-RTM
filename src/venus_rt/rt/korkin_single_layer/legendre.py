"""Ordinary Legendre polynomials and Korkin's semi-normalized associated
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
CORRECTION NOTICE (DECISIONS.md D015, superseding D014's normalization
choice -- read this before using ``korkin_normalized_assoc_legendre``)
-------------------------------------------------------------------------

D014 (2026-09-10) adopted a *generic* textbook Schmidt semi-normalization,
``sqrt[(2 - delta_m0) * (l-m)!/(l+m)!]``, because this project's archived
copy of the Korkin et al. (2022) manuscript could not be read for the
literal symbolic content of its Eq. 12-15 (no PDF math-rendering tool
available in this environment). That generic convention is **NOT** the
convention the paper actually uses, and the functions that previously
implemented it (``schmidt_normalization_factor``,
``schmidt_seminormalized_assoc_legendre``) have been **removed**, not
merely re-defined under their old names (per this correction task's
explicit instruction not to silently preserve old semantics under a
misleading name).

A primary-source check of the archived NTRS manuscript (D015) established
the paper's actual Eq. 14 and Eq. 15:

    Eq. 14:  Q_k^m(x) = (-1)^m * sqrt[(k-m)!/(k+m)!] * P_k^m(x)
    Eq. 15:  integral(-1,1) Q_k^m(x) * Q_l^m(x) dx = 2/(2k+1) * delta_kl

-- i.e. **no** ``(2 - delta_m0)`` factor: Korkin's normalization integral
is uniformly ``2/(2k+1)`` for *every* order ``m``, including ``m > 0``.
(The ``deltm0``-weighted factor of 2 this project already documented in
``tests/korkin/BENCHMARK_SPEC.md``, D012, belongs to the *azimuthal
Fourier-series accumulation*, T030K, not to this polynomial normalization
-- these are two separate factors of 2 in two different places in the
paper's overall scheme, and D014's error was conflating them into one.)

This module now implements Eq. 14/15 exactly, as
``korkin_normalization_factor``/``korkin_normalized_assoc_legendre``. See
DECISIONS.md D015 for the full correction record, including this
project's continuing inability to render the archived PDF directly
(poppler/PDF-text tooling remains unavailable in this environment,
CLAUDE.md §25) -- the Eq. 14/15 text above was supplied by the human
operator as a primary-source transcription under this SUPERVISED
correction task, and is treated here as the authoritative convention for
Korkin GSIT reproduction; it was *not* independently re-read from the PDF
by this module's own tooling. What *was* independently verified in this
environment (D015): (a) that Eq. 14, as given, is exactly the
normalization that makes Eq. 15 hold (worked out analytically from the
standard *unnormalized* associated-Legendre orthogonality integral, see
D015), and (b) every numerical identity below (orthogonality, closed
forms, Condon-Shortley-phase-cancellation), computed independently of any
literal PDF reading.

-------------------------------------------------------------------------
Convention derivation (TASK_QUEUE.md T030D instruction 2, as corrected by
this task -- documented explicitly, not inferred from source code)
-------------------------------------------------------------------------

**Ordinary Legendre polynomials P_l(x).** Unchanged from D014. Standard
physicists' convention, Bonnet's three-term recursion

    P_0(x) = 1,  P_1(x) = x,
    (l+1) P_{l+1}(x) = (2l+1) x P_l(x) - l P_{l-1}(x)

implemented via ``numpy.polynomial.legendre.legvander`` (documented
convention ``V[..., i] = L_i(x)``, already an authorised T000 dependency).

**Associated Legendre functions P_l^m(x) (real argument, Ferrers-type),
raw/unnormalized.** Unchanged from D014. Wraps ``scipy.special.lpmv(m, l,
x)`` (already-authorised T000 dependency, no new dependency). SciPy's own
docstring: "``P_v^m = (-1)^m (1-x^2)^(m/2) d^m/dx^m [P_v(x)]``... this
implementation includes the Condon-Shortley phase." The instruction's own
framing of Korkin's Eq. 14 explicitly confirms the paper's own P_k^m
"itself uses the Condon-Shortley phase" -- i.e. the *same* convention
SciPy documents, not a different one requiring translation.

**Korkin's Eq. 14 normalization (`korkin_normalization_factor`,
`korkin_normalized_assoc_legendre`).**

    Q_l^m(x) = (-1)^m * sqrt[(l-m)! / (l+m)!] * P_l^m(x)

where ``P_l^m(x)`` is SciPy's Condon-Shortley-phase-included value above.
**This module's explicit ``(-1)^m`` factor is applied on top of SciPy's
own built-in ``(-1)^m`` -- the two multiply to ``(-1)^(2m) = +1`` for
every integer ``m``, so Korkin's ``Q_l^m`` is, by construction,
Condon-Shortley-phase-*free* relative to the raw ``P_l^m`` SciPy
returns.** For odd ``m`` this is a genuine sign cancellation (SciPy's
``P_l^m`` carries a ``-1`` factor that ``Q_l^m`` does not); for even ``m``
both factors are ``+1`` and there is nothing to cancel. This is verified
numerically below three independent ways: (i) low-order closed forms
derived by hand from standard associated-Legendre tables, matching
Korkin's Eq. 14 applied to them; (ii) direct construction-consistency
against ``assoc_legendre_condon_shortley``; (iii) comparison against a
*phase-free* reference computed via a wholly different code path
(``numpy.polynomial.legendre.legder``'s exact polynomial differentiation
of ``P_l``, not SciPy's ``lpmv`` at all) -- see
``tests/korkin/test_legendre.py``.

For ``m = 0``: ``(-1)^0 = 1`` and ``sqrt[l!/l!] = 1``, so
``korkin_normalized_assoc_legendre(x, lmax, 0) ==
ordinary_legendre(x, lmax)`` exactly, as before.

**Index ranges.** ``l >= 0`` for ordinary Legendre; for associated/Korkin
forms, ``l`` ranges ``m .. lmax`` with ``0 <= m <= l`` (order bound
enforced, ``ValueError`` otherwise). Ranges required by the frozen
benchmark: Case A (Rayleigh) ``lmax=2`` (nk=3 moments, k=0,1,2),
``mmax=2`` (nm=3 Fourier moments, m=0,1,2); Case B (Aerosol) ``lmax=35``
(nk=36 moments, k=0..35), ``mmax=9`` (nm=10 Fourier moments, m=0..9).
"""

from __future__ import annotations

import math

import numpy as np
from scipy import special as _scipy_special

__all__ = [
    "ordinary_legendre",
    "assoc_legendre_condon_shortley",
    "korkin_normalization_factor",
    "korkin_normalized_assoc_legendre",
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


def korkin_normalization_factor(l: int, m: int) -> float:
    """The ``sqrt[(l-m)! / (l+m)!]`` magnitude factor in Korkin et al.
    (2022) Eq. 14 (see module docstring / DECISIONS.md D015). Does *not*
    include the ``(-1)^m`` sign -- that is applied separately in
    ``korkin_normalized_assoc_legendre`` so the sign and magnitude pieces
    of Eq. 14 stay independently inspectable/testable.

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
    return math.sqrt(ratio)


def korkin_normalized_assoc_legendre(x, lmax: int, m: int) -> np.ndarray:
    """Korkin et al. (2022) Eq. 14 semi-normalized associated Legendre
    functions ``Q_m^m(x) ... Q_lmax^m(x)``:

        Q_l^m(x) = (-1)^m * sqrt[(l-m)!/(l+m)!] * P_l^m(x)

    with ``P_l^m`` = ``assoc_legendre_condon_shortley`` (SciPy's
    Condon-Shortley-phase-included convention). The explicit ``(-1)^m``
    here cancels SciPy's own built-in Condon-Shortley phase (see module
    docstring and DECISIONS.md D015) -- ``Q_l^m`` is Condon-Shortley-phase
    *free*. For ``m == 0`` this is exactly ``ordinary_legendre(x, lmax)``.

    Orthogonality (Korkin Eq. 15, verified numerically in
    ``tests/korkin/test_legendre.py``):

        integral(-1, 1) Q_l^m(x) * Q_lprime^m(x) dx = 2/(2l+1) * delta(l, lprime)

    for *every* order ``m`` (no extra factor of 2 for ``m > 0`` -- unlike
    the generic textbook "Schmidt semi-normalization" D014 mistakenly
    used, this integral is uniformly ``2/(2l+1)`` regardless of ``m``).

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
        ``result[i, ...] == Q_{m+i}^m(x)`` for ``i = 0 .. lmax-m``.
    """
    m = _validated_nonneg_int(m, "m")
    lmax = _validated_nonneg_int(lmax, "lmax")
    if lmax < m:
        raise ValueError(f"require lmax >= m, got lmax={lmax}, m={m}")

    if m == 0:
        return ordinary_legendre(x, lmax)

    raw = assoc_legendre_condon_shortley(x, lmax, m)
    degrees = range(m, lmax + 1)
    sign = -1.0 if (m % 2) else 1.0
    factors = np.array([sign * korkin_normalization_factor(l, m) for l in degrees])
    return raw * factors.reshape((-1,) + (1,) * (raw.ndim - 1))
