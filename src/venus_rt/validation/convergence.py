"""Generic numerical-convergence utilities (supports V0.3/V0.4, CLAUDE.md §8).

These are ordinary numerical-analysis identities — independent of any
particular PDE/quadrature/radiative-transfer method — used by later stages
(T020+) to verify that vertical-layer, angular-quadrature and spectral-grid
refinement actually converges at a credible rate, rather than merely
"looking closer" between two arbitrary resolutions. T010 implements and
tests only the generic machinery, against purely mathematical sequences
(see tests/invariants/test_convergence_utilities.py); applying it to an
actual solver's refinement is deferred until that solver exists.
"""

from __future__ import annotations

import math
from typing import Sequence

import numpy as np


def relative_difference(a: float, b: float, *, floor: float | None = None) -> float:
    """``|a - b| / max(|a|, |b|, floor)``.

    `floor` guards against division by (near) zero when both `a` and `b`
    are (near) zero; it defaults to the smallest positive normal float
    (`numpy.finfo(float).tiny`), a machine-precision-derived choice, not an
    arbitrary literature value. If `a == b == 0.0` exactly, returns 0.0.
    """
    if floor is None:
        floor = float(np.finfo(float).tiny)
    if a == 0.0 and b == 0.0:
        return 0.0
    denom = max(abs(a), abs(b), floor)
    return abs(a - b) / denom


def richardson_observed_order(
    f_h: float, f_h2: float, f_h4: float, *, refinement_ratio: float = 2.0
) -> float:
    """Empirical convergence order from three successive grid refinements.

    Given a quantity computed at step size h, h/refinement_ratio and
    h/refinement_ratio**2 (e.g. h, h/2, h/4 for the conventional
    `refinement_ratio=2`), returns the observed order p such that the error
    empirically shrinks like O(h^p), via the standard Richardson
    extrapolation identity::

        p = log((f_h - f_h2) / (f_h2 - f_h4)) / log(refinement_ratio)

    Raises `ValueError` if the denominator is at machine-precision noise
    level relative to the values involved — i.e. the sequence has already
    converged to machine precision between h/2 and h/4, so no further order
    estimate is meaningful. The 10*eps slack used for that check is a
    standard floating-point error-analysis margin (about one order of
    magnitude of headroom over a handful of arithmetic operations' worth of
    rounding error), not a literature-derived RT tolerance.
    """
    numerator = f_h - f_h2
    denominator = f_h2 - f_h4
    eps = np.finfo(float).eps
    if abs(denominator) <= 10 * eps * max(abs(f_h2), abs(f_h4), 1.0):
        raise ValueError(
            "denominator is at machine-precision noise level; the sequence "
            "has already converged, so no further order estimate is meaningful"
        )
    return math.log(abs(numerator / denominator)) / math.log(refinement_ratio)


def assert_convergent_sequence(
    values: Sequence[float], *, rtol: float, name: str = "value"
) -> None:
    """Assert successive relative differences in `values` are non-increasing
    and the final relative difference is below `rtol`.

    `values` should be a sequence of results from successively finer
    discretisations (e.g. increasing layer count, increasing angular
    streams, finer spectral grid), ordered coarsest-to-finest. `rtol` is
    caller-supplied and must be justified by the caller (e.g. derived from
    machine precision for a smooth, well-resolved quantity, or an
    explicitly provisional value pending literature comparison) — this
    function does not invent one.
    """
    if len(values) < 2:
        raise ValueError("need at least two values to assess convergence")

    diffs = [
        relative_difference(values[i], values[i + 1]) for i in range(len(values) - 1)
    ]

    if diffs[-1] > rtol:
        raise AssertionError(
            f"{name}: final relative difference {diffs[-1]!r} exceeds rtol={rtol!r}"
        )

    # Non-increasing, with a little floating-point slack rather than a
    # strict inequality (successive differences may be numerically equal at
    # the tail of convergence). Same machine-precision-derived margin as
    # richardson_observed_order above.
    eps_slack = 10 * np.finfo(float).eps
    for prev, curr in zip(diffs, diffs[1:]):
        if curr > prev + eps_slack:
            raise AssertionError(
                f"{name}: relative difference increased between refinements "
                f"({prev!r} -> {curr!r}); sequence is not convergent"
            )
