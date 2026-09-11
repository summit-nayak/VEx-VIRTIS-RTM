"""Fixed-Fourier-order discrete diffuse re-scattering operator at the
T030C double-Gauss nodes (T030L1, TASK_QUEUE.md, DECISIONS.md D026).

**No optical-depth sweep, no Gauss-Seidel iteration, no direct-solar
source term.** This module implements only the single linear operator
that maps an intensity vector at the Gauss nodes, for one fixed Fourier
order `m`, to the corresponding diffuse (multiple-scattering) source
vector at those same nodes -- exactly T030L0/D025's item-2 result, in
isolation, with no layer propagation (T030L3), no single-scattering
seeding (T030L2), no BOA boundary (T030L3/T030J), and no iterative
driver (T030L4) anywhere in this module.

Coordinate convention (T030, DECISIONS.md D011 onward -- restated by
every prior T030 module): this module imposes **no new convention** of
its own -- it consumes T030C's `DoubleGaussQuadrature.mu_full`/`w_full`
exactly as constructed there (ascending block, most-negative-to-least-
negative, followed by descending block, least-positive-to-most-
positive; see `quadrature.py`) and does not rearrange, re-sort, or
otherwise reinterpret that ordering. **Explicit correction, this task's
own instruction**: this project's own established node ordering is
*not* index-aligned the way the published manuscript's own
`concatenate((-mup, mup))` ordering is (its ascending block is `-mup`
in the *same* index order as `mup`, so ascending-block index `i` and
descending-block index `i` share the same magnitude; T030C's ascending
block is instead `-mu_hemisphere[::-1]` -- reversed -- so ascending
index `i` corresponds to descending index `ng1-1-i`, not `i`). Any
future code (T030L3+) that wants to reuse a computed sub-block across
sweep directions (the published algorithm's `T`/`R` matrix-reuse
trick, DECISIONS.md D025 item 2) must derive its own index mapping
under *this* project's ordering explicitly -- it must not assume the
published listing's index alignment applies here unchanged. This
module does not attempt any such block reuse; it constructs and
applies the full `2*ng1 x 2*ng1` operator directly.

-------------------------------------------------------------------------
P and W, defined precisely (this task's "IMPORTANT CORRECTION TO
FREEZE" -- distinguishing plain phase-function reciprocity from
*weighted* operator reciprocity, which DECISIONS.md D025's own
narrative-derived description of the published `wpij` matrix did not
state with full precision)
-------------------------------------------------------------------------

For Gauss nodes `mu_i` (`i = 0 .. 2*ng1-1`, T030C's `mu_full`) with
weights `w_i` (`w_full`), and one fixed Fourier order `m`:

    P_ij = p_rt^m(mu_i, mu_j) = phase_fourier_moment_rt_xk(mu_i, mu_j, m, xk_rt)   (T030K)

    W_ij = w_j * P_ij                                                              -- weight on the INCOMING (column) direction j

**`P` is symmetric by reciprocity** (`P_ij = P_ji`) -- this is an exact
algebraic consequence of `phase_fourier_moment_rt_xk`'s own definition
(T030K, D024: `p^m(mu,mu') = sum_l xk_l * Q_l^m(mu) * Q_l^m(mu')`, a
sum of products symmetric under `mu <-> mu'` exchange termwise, hence
symmetric as a whole -- no numerical accident, a structural property of
the formula itself).

**`W` is generally NOT ordinarily symmetric**, because the quadrature
weight belongs to the incoming-direction column only. The correct
identity is the *weighted* reciprocity relation:

    w_i * W_ij = w_i * w_j * P_ij = w_j * w_i * P_ji = w_j * W_ji

i.e. `w_i * W_ij == w_j * W_ji` for every `i, j` (equivalently,
`W_ij / w_j == W_ji / w_i == P_ij`), **not** `W_ij == W_ji`. `W_ij ==
W_ji` holds only in the accidental/special case `w_i == w_j` (e.g. a
uniform-weight quadrature, which double-Gauss quadrature is not in
general -- T030C's per-hemisphere weights are generally distinct across
nodes). Asserting ordinary `W == W.T` as a general invariant would be
incorrect and is explicitly tested against below (this task's
instruction 5/9).

-------------------------------------------------------------------------
Diffuse-source equation and coefficient-scaling contract
-------------------------------------------------------------------------

For an intensity vector `I_j` at the Gauss nodes (one fixed Fourier
order `m`, one optical-depth interface -- this module has no notion of
`tau`/interfaces, that is T030L3's scope):

    J_i = sum_j W_ij * I_j

This is the **diffuse re-scattering source only**. It does NOT include
the attenuated-direct-solar-beam source term (`p_rt^m(mu_i,mu0) *
exp(-tau/mu0)`, T030L0/D025 item 2/4) -- that is represented separately
by the T030L2 single-scattering initialization, specifically to prevent
first-order (single-scattering) double counting once the two are later
combined (T030L3+).

**Coefficient-scaling contract, made unmistakable by naming** (matching
T030H/I/J/K's own established pattern): every function here accepts
ONLY `xk_rt` -- the single-scattering-albedo-scaled ("RT-scaled", T030G
level D) Legendre moments, `xk_rt_l = (omega0/2) * xk_l` -- never a
bare, level-ambiguous `xk`, and never an `omega0` parameter (making
double-application of the `omega0/2` factor structurally impossible
from within this module, since there is nothing here to double-apply
it to). A caller starting from physical (level-C) `xk` must call
`phase_moment_scaling.apply_single_scattering_albedo_scaling(xk,
omega0)` themselves, exactly once, before calling anything in this
module.
"""

from __future__ import annotations

import numpy as np

from venus_rt.rt.korkin_single_layer.phase_fourier import phase_fourier_moment_rt_xk
from venus_rt.rt.korkin_single_layer.phase_moment_scaling import _validated_1d_finite
from venus_rt.rt.korkin_single_layer.quadrature import DoubleGaussQuadrature

__all__ = [
    "build_phase_fourier_matrix_rt",
    "build_diffuse_scattering_operator_rt",
    "apply_diffuse_scattering_operator",
]


def _validated_quadrature(quadrature) -> DoubleGaussQuadrature:
    if not isinstance(quadrature, DoubleGaussQuadrature):
        raise ValueError(
            f"quadrature must be a DoubleGaussQuadrature (T030C, "
            f"venus_rt.rt.korkin_single_layer.quadrature.double_gauss_hemisphere_quadrature), "
            f"got {type(quadrature)!r}"
        )
    return quadrature


def _validated_fourier_order(m) -> int:
    if isinstance(m, bool) or not isinstance(m, (int, np.integer)):
        raise ValueError(f"m must be a plain (non-bool) integer, got {m!r}")
    if m < 0:
        raise ValueError(f"m must be >= 0, got {m!r}")
    return int(m)


def build_phase_fourier_matrix_rt(
    quadrature: DoubleGaussQuadrature, m, xk_rt
) -> np.ndarray:
    """`P_ij = phase_fourier_moment_rt_xk(mu_full[i], mu_full[j], m,
    xk_rt)` -- the UNWEIGHTED, symmetric-by-reciprocity RT-scaled
    phase-function Fourier-moment matrix over T030C's full
    `2*ng1`-direction Gauss-node set (see module docstring).

    This is a thin, non-mutating broadcast of T030K's own already-
    validated `phase_fourier_moment_rt_xk` -- the moment mathematics
    itself is not re-derived or re-implemented here (this task's
    instruction 11: implement from the frozen specification and
    existing project primitives, not by translating/mirroring the
    published code listing).

    Parameters
    ----------
    quadrature : DoubleGaussQuadrature
        T030C double-Gauss quadrature (`double_gauss_hemisphere_quadrature`).
        Only `mu_full` is read here; never mutated.
    m : int
        Fourier order, ``>= 0``.
    xk_rt : array_like, 1-D
        Single-scattering-albedo-scaled ("RT-scaled", T030G level D)
        Legendre moments -- see module docstring, "Coefficient-scaling
        contract". **Not** the physical (level-C) ``xk``.

    Returns
    -------
    numpy.ndarray, shape ``(2*ng1, 2*ng1)``
        ``P[i, j] = p_rt^m(mu_full[i], mu_full[j])``. Exactly symmetric
        (``P == P.T``) by construction -- see module docstring.
    """
    quadrature = _validated_quadrature(quadrature)
    m = _validated_fourier_order(m)
    xk_rt_arr = _validated_1d_finite(xk_rt, "xk_rt")

    mu = quadrature.mu_full  # read-only use; quadrature itself never mutated
    P = phase_fourier_moment_rt_xk(mu[:, np.newaxis], mu[np.newaxis, :], m, xk_rt_arr)
    return np.array(P, dtype=float, copy=True)


def build_diffuse_scattering_operator_rt(
    quadrature: DoubleGaussQuadrature, m, xk_rt
) -> np.ndarray:
    """`W_ij = w_full[j] * P_ij` -- the quadrature-weighted diffuse
    scattering operator (see module docstring for the weighted-
    reciprocity identity this satisfies, and for why ordinary `W == W.T`
    is NOT a general invariant).

    Parameters
    ----------
    quadrature : DoubleGaussQuadrature
        T030C double-Gauss quadrature. `mu_full` and `w_full` are both
        read; neither is mutated.
    m : int
        Fourier order, ``>= 0``.
    xk_rt : array_like, 1-D
        RT-scaled (level-D) Legendre moments -- see
        `build_phase_fourier_matrix_rt`.

    Returns
    -------
    numpy.ndarray, shape ``(2*ng1, 2*ng1)``
        ``W[i, j] = w_full[j] * P[i, j]`` -- the weight is applied to
        column ``j`` (the incoming/scattering-from direction), never to
        row ``i`` (the outgoing/scattered-to direction).
    """
    quadrature = _validated_quadrature(quadrature)
    P = build_phase_fourier_matrix_rt(quadrature, m, xk_rt)
    W = quadrature.w_full[np.newaxis, :] * P  # weight on incoming column j only
    return W


def apply_diffuse_scattering_operator(W, I) -> np.ndarray:
    """`J_i = sum_j W_ij * I_j` -- the diffuse re-scattering source
    only (module docstring). No direct-solar term is added here.

    Parameters
    ----------
    W : array_like, shape ``(N, N)``
        A diffuse scattering operator, typically from
        `build_diffuse_scattering_operator_rt`.
    I : array_like, shape ``(N,)``
        Intensity vector at the same ``N`` Gauss nodes ``W`` was built
        over, for the same Fourier order.

    Returns
    -------
    numpy.ndarray, shape ``(N,)``
        ``J = W @ I``.
    """
    W_arr = np.asarray(W, dtype=float)
    I_arr = np.asarray(I, dtype=float)
    if W_arr.ndim != 2 or W_arr.shape[0] != W_arr.shape[1]:
        raise ValueError(f"W must be a square 2-D matrix, got shape {W_arr.shape!r}")
    if I_arr.ndim != 1 or I_arr.shape[0] != W_arr.shape[1]:
        raise ValueError(
            f"I must be 1-D with length matching W's second dimension "
            f"({W_arr.shape[1]}), got shape {I_arr.shape!r}"
        )
    if not np.all(np.isfinite(W_arr)):
        raise ValueError("W must be finite")
    if not np.all(np.isfinite(I_arr)):
        raise ValueError("I must be finite")
    return W_arr @ I_arr
