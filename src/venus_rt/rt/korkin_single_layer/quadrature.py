"""Double-Gauss angular quadrature for the Korkin single-layer benchmark
(T030C, DECISIONS.md D012/D013).

Coordinate convention (T030, DECISIONS.md D011 — deliberately the
OPPOSITE mu-sign meaning from T020's ``absorbing_slab_intensity``, D009,
which this module does not import, extend, or otherwise depend on):

    mu < 0   ascending / upward-propagating / TOA-observed radiation
    mu > 0   descending / downward-propagating / BOA-observed radiation

"Double-Gauss" quadrature applies standard Gauss-Legendre quadrature
independently on each hemisphere (mu in (0, 1) and mu in (-1, 0)) rather
than naively on the whole interval (-1, 1). This is the standard,
long-established numerical-analysis rationale in radiative transfer
(the diffuse radiation field and the RTE's source term are generally
discontinuous in mu at mu=0, the TOA/BOA boundary) — Korkin2022CPC's own
bibliography cites Sykes (1951) for exactly this technique; it is not
Korkin-specific.

No third-party (Korkin) source code was inspected to design this module's
API, field names, or node ordering — only standard Gauss-Legendre
quadrature mathematics (via ``numpy.polynomial.legendre.leggauss``) and
the frozen benchmark specification (``tests/korkin/BENCHMARK_SPEC.md``,
``experiments/configs/t030_korkin_single_layer_benchmark.yaml``).
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np


@dataclass(frozen=True)
class DoubleGaussQuadrature:
    """Double-Gauss angular quadrature, `ng1` nodes per hemisphere.

    Attributes
    ----------
    ng1 : int
        Number of Gauss-Legendre nodes per hemisphere (as requested).
    mu_hemisphere : numpy.ndarray, shape (ng1,)
        Node *magnitudes* on the open interval (0, 1), strictly
        increasing. These are unsigned; use `mu_full`/`w_full` for the
        actual signed T030 direction cosines.
    w_hemisphere : numpy.ndarray, shape (ng1,)
        Quadrature weights for `mu_hemisphere`, normalised to the
        hemisphere measure: ``sum(w_hemisphere) == 1`` (to floating-point
        precision) — these integrate a function over (0, 1), not (-1, 1).
    mu_full : numpy.ndarray, shape (2*ng1,)
        Signed direction cosines for the full double-Gauss set, per the
        T030 convention (mu<0 ascending/TOA, mu>0 descending/BOA).
        Deterministically ordered in strictly increasing numeric order:
        the `ng1` ascending (negative) nodes from most-negative to
        least-negative, followed by the `ng1` descending (positive) nodes
        from least-positive to most-positive. This ordering is a design
        choice made independently of any third-party source and
        documented here so downstream code never needs to guess it.
    w_full : numpy.ndarray, shape (2*ng1,)
        Weights aligned with `mu_full`, each equal to the corresponding
        hemisphere weight for that node's magnitude (`w_hemisphere` used
        once per sign — these are hemisphere weights *carried onto* the
        full signed set, not independently-rescaled full-range weights).
        Because each hemisphere independently sums to its own measure of
        1, ``sum(w_full) == 2`` follows as a documented consequence,
        matching the (-1, 1) measure, and each hemisphere may equally be
        summed on its own when the ascending/descending streams are
        handled separately (as the RTE's boundary conditions require).
    """

    ng1: int
    mu_hemisphere: np.ndarray
    w_hemisphere: np.ndarray
    mu_full: np.ndarray
    w_full: np.ndarray


def double_gauss_hemisphere_quadrature(ng1: int) -> DoubleGaussQuadrature:
    """Construct double-Gauss angular quadrature with `ng1` nodes per
    hemisphere.

    Standard Gauss-Legendre nodes/weights on [-1, 1] (via
    `numpy.polynomial.legendre.leggauss`, exact for polynomials up to
    degree ``2*ng1 - 1``) are affinely mapped to the hemisphere interval
    (0, 1) — the standard, exactness-preserving affine rescaling for
    Gauss-Legendre quadrature (``x' = 0.5*x + 0.5``, ``w' = 0.5*w``), not
    a Korkin-specific technique — then mirrored to construct the full
    signed double-Gauss set per the T030 sign convention (see module
    docstring).

    Parameters
    ----------
    ng1 : int
        Number of nodes per hemisphere. Must be a positive integer.

    Returns
    -------
    DoubleGaussQuadrature
    """
    if not isinstance(ng1, (int, np.integer)) or ng1 < 1:
        raise ValueError("ng1 must be a positive integer")

    x, w = np.polynomial.legendre.leggauss(int(ng1))  # exact on [-1,1], degree <= 2*ng1-1

    mu_hemisphere = 0.5 * x + 0.5
    w_hemisphere = 0.5 * w

    # leggauss does not guarantee a particular node order; enforce our
    # own deterministic, strictly increasing order regardless of it.
    order = np.argsort(mu_hemisphere)
    mu_hemisphere = mu_hemisphere[order]
    w_hemisphere = w_hemisphere[order]

    mu_full = np.concatenate((-mu_hemisphere[::-1], mu_hemisphere))
    w_full = np.concatenate((w_hemisphere[::-1], w_hemisphere))

    return DoubleGaussQuadrature(
        ng1=int(ng1),
        mu_hemisphere=mu_hemisphere,
        w_hemisphere=w_hemisphere,
        mu_full=mu_full,
        w_full=w_full,
    )
