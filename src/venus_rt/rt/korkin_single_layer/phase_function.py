"""Phase-function reconstruction from Legendre-moment coefficients for the
Korkin single-layer benchmark (T030F, TASK_QUEUE.md).

This module implements ONLY the m=0 (azimuthally-averaged) ordinary-
Legendre phase-function expansion. It does not implement the m>0
Schmidt-normalized-associated-Legendre azimuthal decomposition (T030K),
the TOA-flux/``omega_0`` normalization convention (T030G), or any
radiative-transfer source term (T030H onward) — this task's instruction
8.

-------------------------------------------------------------------------
Coefficient-semantics derivation (TASK_QUEUE.md T030F instruction 4 —
derived explicitly from the frozen benchmark specification, not assumed)
-------------------------------------------------------------------------

``tests/korkin/BENCHMARK_SPEC.md`` (Section 2/3, "Phase function moments
`xk`") states explicitly, for *both* frozen benchmark cases: the stored
``xk`` array is "already scaled by ``(2k+1)``, per paper Section 3.5;
**not yet** scaled by ``omega_0/2`` — that scaling is applied by the
solver, not stored in ``xk`` itself." I.e. the ``(2k+1)`` factor a
Legendre-moment *phase function* definition often carries is already
baked into the frozen ``xk`` values themselves. Consequently, the
reconstruction implemented here is the **plain, unscaled sum**

    p(cos(Theta)) = sum_{l=0}^{nk-1} xk[l] * P_l(cos(Theta))

with **no additional ``(2*l+1)`` factor** applied by this module (this
task's instruction 4: "Do NOT introduce a `(2*l+1)` factor unless the
paper's coefficient definition explicitly requires it" — it explicitly
does *not*, per the frozen spec quoted above).

This is independently confirmed, not merely asserted, by the hard
physics/math validation gate this task specifies (instruction 4):
applying the plain-sum formula to Case A's frozen Rayleigh moments,
``xk = [1.0, 0.0, 0.5]``, using ``P_0(c)=1``, ``P_1(c)=c``,
``P_2(c)=(3c^2-1)/2``:

    p(c) = 1.0*1 + 0.0*c + 0.5*(3c^2-1)/2
         = 1.0 + (3c^2-1)/4 = (4 + 3c^2 - 1)/4 = 3/4*(1 + c^2)

-- exactly the textbook analytic Rayleigh phase function, with no
``(2l+1)`` factor inserted anywhere in this derivation. If a ``(2l+1)``
factor were mistakenly applied on top of the already-``(2l+1)``-scaled
``xk``, this identity would fail (tested explicitly in
``tests/korkin/test_phase_function.py``, which is specifically designed
to detect that accidental double-scaling — this task's instruction 6).

Uses ``ordinary_legendre`` from
``venus_rt.rt.korkin_single_layer.legendre`` (T030D, DECISIONS.md
D014/D015) for the ``P_l(c)`` evaluation itself, rather than
re-implementing Legendre-polynomial evaluation here.
"""

from __future__ import annotations

import numpy as np

from venus_rt.rt.korkin_single_layer.legendre import ordinary_legendre

__all__ = ["legendre_phase_function"]


def legendre_phase_function(cos_theta, xk):
    """Reconstruct the (m=0, azimuthally-averaged) phase function from
    Legendre-moment coefficients: ``p(c) = sum_l xk[l] * P_l(c)``, no
    ``(2*l+1)`` factor (see module docstring).

    Parameters
    ----------
    cos_theta : array_like
        Cosine of the scattering angle, must lie in ``[-1, 1]``. Scalar
        or any NumPy shape (e.g. the output of
        ``scattering_geometry.cos_scattering_angle``).
    xk : array_like, 1-D, length >= 1
        Legendre-moment coefficients ``xk[0], xk[1], ..., xk[nk-1]``,
        already carrying whatever scaling the calling context's
        specification defines (for the frozen T030 benchmark cases:
        already ``(2k+1)``-scaled, per the frozen spec — see module
        docstring). This function applies no scaling of its own.

    Returns
    -------
    numpy.ndarray or float
        ``p(cos_theta)``, same shape as ``cos_theta``.
    """
    xk_arr = np.asarray(xk, dtype=float)
    if xk_arr.ndim != 1:
        raise ValueError(f"xk must be 1-D, got shape {xk_arr.shape!r}")
    if xk_arr.size < 1:
        raise ValueError("xk must have at least one coefficient")
    if not np.all(np.isfinite(xk_arr)):
        raise ValueError("xk must be finite")

    nk = xk_arr.size
    p_l = ordinary_legendre(cos_theta, lmax=nk - 1)  # shape (nk,) + cos_theta.shape
    weights = xk_arr.reshape((nk,) + (1,) * (p_l.ndim - 1))
    return np.sum(weights * p_l, axis=0)
