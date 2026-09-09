"""T030C (V2 pre-benchmark): exact-mathematics validation of double-Gauss
hemisphere quadrature (`venus_rt.rt.korkin_single_layer.quadrature`).

None of these tests touch the Korkin benchmark reference table — every
comparison here is against closed-form analytic integrals of monomials
(``integral of x**k``) or symmetry identities that follow from the
construction itself, independent of any RT physics (TASK_QUEUE.md T030C,
"Independent validation: Exact polynomial-integration identities (not the
Korkin benchmark)").

Tolerance derivation (CLAUDE.md §20/§29 — no invented/borrowed tolerance):

Gauss-Legendre quadrature with `n` nodes is exact in exact arithmetic for
polynomials up to degree `2n-1` (standard result, e.g. Stoer & Bulirsch,
*Introduction to Numerical Analysis*). The floating-point error actually
observed for such an "exact" case comes only from:

* computing the nodes/weights themselves (`numpy.polynomial.legendre.
  leggauss` solves a symmetric tridiagonal eigenproblem; standard
  eigensolvers are backward-stable to O(n*eps));
* evaluating `x**k`, which accumulates relative error O(k*eps) through
  repeated multiplication (Higham, *Accuracy and Stability of Numerical
  Algorithms*, standard repeated-multiplication error bound);
* summing `n` (or `2n`) weighted terms, which accumulates a further
  O(n*eps) absolute error for O(1)-magnitude terms (Higham's standard
  recursive-summation error bound).

For this module's frozen benchmark case, `ng1 = 8`, so `n = 8`
(hemisphere) or `2*ng1 = 16` (full range), and the maximum polynomial
degree tested for exactness is `2*ng1 - 1 = 15`. Combining the three
contributions with a modest safety constant `C = 20` (covering the
unquantified constants in the eigensolver's and Horner-evaluation's
backward-stability bounds, not fitted to any single observed run):

    tol = C * (max_degree + 2*ng1) * eps
        = 20 * (15 + 16) * 2.220446049250313e-16
        ~= 1.38e-13

`ATOL_EXACTNESS = 1e-12` is used below -- about 7x this derived bound, and
still more than five orders of magnitude below the ~3.55e-10 error
actually observed one degree past the exactness guarantee (degree
`2*ng1 = 16`; see `test_degree_2ng1_lies_outside_exactness_guarantee`) --
so it has real headroom without being loose enough to mask a genuine
implementation defect. This is a floating-point/algorithmic bound, not a
benchmark-radiance tolerance (TASK_QUEUE.md T030C instruction 7).
"""

from __future__ import annotations

import numpy as np
import pytest

from venus_rt.rt.korkin_single_layer.quadrature import (
    DoubleGaussQuadrature,
    double_gauss_hemisphere_quadrature,
)
from venus_rt.validation import assert_deterministic, assert_finite, assert_non_negative

EPS = np.finfo(float).eps

# Frozen benchmark value (experiments/configs/t030_korkin_single_layer_benchmark.yaml,
# common_parameters.gauss_nodes_per_hemisphere; tests/korkin/BENCHMARK_SPEC.md
# line "Angular quadrature | `ng1 = 8` Gauss nodes per hemisphere").
NG1_BENCHMARK = 8

# See module docstring for the derivation. n=2*ng1, max exact degree = 2*ng1-1.
ATOL_EXACTNESS = 1e-12


def _exactness_tolerance(ng1: int, safety_constant: float = 20.0) -> float:
    """The same derivation as the module docstring, parameterised by `ng1`,
    for tests that exercise more than one `ng1` value."""
    max_degree = 2 * ng1 - 1
    return safety_constant * (max_degree + 2 * ng1) * EPS


def _hemisphere_monomial_integral(k: int) -> float:
    """Closed form: integral of x**k dx over (0, 1) = 1/(k+1)."""
    return 1.0 / (k + 1)


def _full_range_monomial_integral(k: int) -> float:
    """Closed form: integral of x**k dx over (-1, 1) = 0 (k odd), 2/(k+1) (k even)."""
    if k % 2 == 1:
        return 0.0
    return 2.0 / (k + 1)


# ---------------------------------------------------------------------------
# Invalid-input rejection (explicit, never silent clipping)
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("bad_ng1", [0, -1, -8, 2.5, 8.0, "8", None, 1.0])
def test_invalid_ng1_raises_value_error(bad_ng1):
    """Non-positive, non-integer-typed, or wrong-typed `ng1` must be
    rejected explicitly, never silently coerced/clipped/truncated.

    `8.0`/`1.0` are deliberately included: even an integral-valued float is
    rejected, since silently accepting it could mask a caller bug (e.g. an
    accidental division), and every known caller of this function (the
    frozen JSON/YAML benchmark config) deserialises `ng1` as a plain
    Python int already, so there is no legitimate need to accept float.
    """
    with pytest.raises(ValueError):
        double_gauss_hemisphere_quadrature(bad_ng1)


def test_valid_positive_integer_ng1_accepted():
    # Smoke check that the rejection above isn't accidentally over-broad.
    result = double_gauss_hemisphere_quadrature(1)
    assert result.ng1 == 1
    assert isinstance(result, DoubleGaussQuadrature)


# ---------------------------------------------------------------------------
# Structural identities (node placement, weight sign/sum, symmetry, ordering)
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("ng1", [1, 2, 4, 8, 16])
def test_nodes_strictly_inside_hemisphere(ng1):
    q = double_gauss_hemisphere_quadrature(ng1)
    assert np.all(q.mu_hemisphere > 0.0)
    assert np.all(q.mu_hemisphere < 1.0)
    # Full set: ascending (negative) half strictly inside (-1, 0), descending
    # (positive) half strictly inside (0, 1); mu=0 (the TOA/BOA boundary,
    # where the diffuse field is discontinuous) is never a node -- the
    # entire reason double-Gauss quadrature is used instead of naive
    # full-range Gauss-Legendre (module docstring).
    assert np.all(q.mu_full != 0.0)
    assert np.all(np.abs(q.mu_full) < 1.0)


@pytest.mark.parametrize("ng1", [1, 2, 4, 8, 16])
def test_weights_strictly_positive(ng1):
    q = double_gauss_hemisphere_quadrature(ng1)
    assert np.all(q.w_hemisphere > 0.0)
    assert np.all(q.w_full > 0.0)


@pytest.mark.parametrize("ng1", [1, 2, 4, 8, 16])
def test_hemisphere_weights_sum_to_one(ng1):
    q = double_gauss_hemisphere_quadrature(ng1)
    tol = _exactness_tolerance(ng1)
    assert abs(np.sum(q.w_hemisphere) - 1.0) <= tol


@pytest.mark.parametrize("ng1", [1, 2, 4, 8, 16])
def test_full_weights_sum_to_two(ng1):
    q = double_gauss_hemisphere_quadrature(ng1)
    tol = _exactness_tolerance(ng1)
    assert abs(np.sum(q.w_full) - 2.0) <= tol


@pytest.mark.parametrize("ng1", [1, 2, 4, 8, 16])
def test_node_mirror_symmetry(ng1):
    """The ascending (negative) nodes are the exact negation of the
    descending (positive) nodes, in reverse order -- construction is a
    literal mirror, not merely numerically close."""
    q = double_gauss_hemisphere_quadrature(ng1)
    negative_nodes = q.mu_full[:ng1]
    positive_nodes = q.mu_full[ng1:]
    assert np.array_equal(negative_nodes, -positive_nodes[::-1])


@pytest.mark.parametrize("ng1", [1, 2, 4, 8, 16])
def test_weight_pair_symmetry(ng1):
    """Each ascending node's weight exactly equals its mirrored descending
    node's weight (same hemisphere weight, carried onto both signs)."""
    q = double_gauss_hemisphere_quadrature(ng1)
    negative_weights = q.w_full[:ng1]
    positive_weights = q.w_full[ng1:]
    assert np.array_equal(negative_weights, positive_weights[::-1])


@pytest.mark.parametrize("ng1", [1, 2, 4, 8, 16])
def test_full_node_set_strictly_increasing(ng1):
    """Deterministic ordering (DECISIONS.md D013): `mu_full` is strictly
    increasing end to end, not merely two internally-sorted halves."""
    q = double_gauss_hemisphere_quadrature(ng1)
    assert np.all(np.diff(q.mu_full) > 0.0)
    assert np.all(np.diff(q.mu_hemisphere) > 0.0)


@pytest.mark.parametrize("ng1", [1, 2, 4, 8, 16])
def test_finite_and_non_negative_weights(ng1):
    # Reuses T010's generic solver-agnostic invariant checks (TASK_QUEUE.md
    # T030C instruction 8), applied here to quadrature weights rather than
    # radiance -- weights are a physically non-negative quantity for a
    # correctly constructed quadrature rule.
    q = double_gauss_hemisphere_quadrature(ng1)
    assert_finite(q.mu_full, name="mu_full")
    assert_finite(q.w_full, name="w_full")
    assert_non_negative(q.w_full, name="w_full")


def test_deterministic_repeatability():
    """Reuses T010's `assert_deterministic` (CLAUDE.md §8): the same `ng1`
    must produce bit-for-bit identical nodes/weights every call."""

    def _compute():
        q = double_gauss_hemisphere_quadrature(NG1_BENCHMARK)
        return np.concatenate([q.mu_full, q.w_full])

    assert_deterministic(_compute, n_repeats=5)


# ---------------------------------------------------------------------------
# Exactness: polynomial integration up to the theoretical degree limit
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("ng1", [1, 2, 3, 4, 8])
def test_hemisphere_polynomial_exactness_up_to_theoretical_degree(ng1):
    """Gauss-Legendre with `ng1` nodes integrates polynomials exactly up to
    degree `2*ng1 - 1` -- verified here against the closed-form
    ``integral of x**k dx over (0,1) = 1/(k+1)``, for every degree in that
    range, not merely the highest one."""
    q = double_gauss_hemisphere_quadrature(ng1)
    tol = _exactness_tolerance(ng1)
    max_degree = 2 * ng1 - 1
    max_observed_error = 0.0
    for k in range(0, max_degree + 1):
        quadrature_value = float(np.sum(q.w_hemisphere * q.mu_hemisphere**k))
        exact_value = _hemisphere_monomial_integral(k)
        error = abs(quadrature_value - exact_value)
        max_observed_error = max(max_observed_error, error)
        assert error <= tol, (
            f"ng1={ng1} degree={k}: error {error!r} exceeds derived "
            f"tolerance {tol!r}"
        )


@pytest.mark.parametrize("ng1", [1, 2, 3, 4, 8])
def test_full_range_polynomial_exactness_up_to_theoretical_degree(ng1):
    """Same exactness property, on the combined signed (-1, 1) double-Gauss
    set, against ``integral of x**k dx over (-1,1)`` (0 for odd k, 2/(k+1)
    for even k)."""
    q = double_gauss_hemisphere_quadrature(ng1)
    tol = _exactness_tolerance(ng1)
    max_degree = 2 * ng1 - 1
    for k in range(0, max_degree + 1):
        quadrature_value = float(np.sum(q.w_full * q.mu_full**k))
        exact_value = _full_range_monomial_integral(k)
        error = abs(quadrature_value - exact_value)
        assert error <= tol, (
            f"ng1={ng1} degree={k}: error {error!r} exceeds derived "
            f"tolerance {tol!r}"
        )


@pytest.mark.parametrize("ng1", [1, 2, 3, 4, 8])
@pytest.mark.parametrize("odd_degree", [1, 3, 5, 7, 9, 11, 13, 15])
def test_odd_degree_full_range_integral_is_exactly_zero(ng1, odd_degree):
    """Odd functions integrate to exactly zero, in exact arithmetic, over
    the mirror-symmetric combined interval, to within the same
    floating-point exactness tolerance as every other tested degree.

    Note (caught while writing this test -- corrected here rather than
    weakened away): for each mirrored node pair, the *per-pair* term sum
    ``w_i*(-mu_i)**k + w_i*mu_i**k`` is an exact `a + (-a) == 0.0`, since
    negation and exponentiation-of-a-negated-value are exact floating-point
    operations. But `numpy.sum`'s actual reduction does *not* add those two
    mirrored terms adjacently (`mu_full`/`w_full` are ordered
    most-negative-to-most-positive, not paired) -- pairwise summation over
    the *whole* array can and does leave an O(eps) residual (observed:
    `ng1=3, odd_degree=1` gives `8.33e-17`, well inside `tol`, not `0.0`
    exactly). The zero-integral property is therefore verified here to
    floating-point precision, matching every other exactness test in this
    module, not asserted bit-exact.
    """
    if odd_degree > 2 * ng1 - 1:
        pytest.skip("degree beyond this ng1's exactness range")
    q = double_gauss_hemisphere_quadrature(ng1)
    tol = _exactness_tolerance(ng1)
    quadrature_value = float(np.sum(q.w_full * q.mu_full**odd_degree))
    assert abs(quadrature_value) <= tol


@pytest.mark.parametrize("k", [0, 1, 2])
def test_low_order_hemisphere_angular_moments_match_closed_form(k):
    """Constant and low-order angular moments (k=0,1,2 -- directly relevant
    to flux/mean-intensity integrals later subtasks will need) reproduce
    the exact analytic integral, checked explicitly and independently of
    the general degree-sweep test above."""
    q = double_gauss_hemisphere_quadrature(NG1_BENCHMARK)
    tol = _exactness_tolerance(NG1_BENCHMARK)
    moment = float(np.sum(q.w_hemisphere * q.mu_hemisphere**k))
    expected = {0: 1.0, 1: 0.5, 2: 1.0 / 3.0}[k]
    assert abs(moment - expected) <= tol


def test_degree_2ng1_lies_outside_exactness_guarantee():
    """Demonstration, not a required-failure gate (TASK_QUEUE.md T030C
    instruction 6): degree `2*ng1` (one past the theoretical exactness
    limit `2*ng1-1`) is mathematically guaranteed not to be integrated
    exactly by an `ng1`-node Gauss-Legendre rule.

    This is the classical Gauss-quadrature remainder result (e.g. Stoer &
    Bulirsch): the quadrature error for `f(x) = x**(2n)` is
    `R_n = f^(2n)(xi)/(2n)! * gamma_n` for some `xi`, where
    `f^(2n)(x) = (2n)!` (a nonzero constant) and `gamma_n > 0` is a fixed
    positive constant depending only on `n` -- so `R_n` is strictly
    nonzero for every `n`, not a coincidence of this particular `ng1`.
    Verified here by checking the observed error is many orders of
    magnitude above the degree<=2*ng1-1 exactness tolerance, confirming
    the theoretical boundary is real (not merely demonstrating that *some*
    arbitrary high degree eventually fails, which would prove nothing
    about exactly where the guarantee ends).
    """
    ng1 = NG1_BENCHMARK
    q = double_gauss_hemisphere_quadrature(ng1)
    tol = _exactness_tolerance(ng1)
    degree = 2 * ng1  # = 16, one past the exactness limit of 15
    quadrature_value = float(np.sum(q.w_full * q.mu_full**degree))
    exact_value = _full_range_monomial_integral(degree)
    error = abs(quadrature_value - exact_value)
    assert error > 1e3 * tol, (
        f"degree={degree} error {error!r} was not clearly outside the "
        f"exactness tolerance {tol!r} -- theoretical boundary not "
        "demonstrated"
    )


# ---------------------------------------------------------------------------
# Explicit ng1=8 benchmark verification (frozen T030 configuration)
# ---------------------------------------------------------------------------


def test_ng1_8_matches_frozen_benchmark_configuration():
    q = double_gauss_hemisphere_quadrature(NG1_BENCHMARK)
    assert q.ng1 == NG1_BENCHMARK
    assert q.mu_hemisphere.shape == (NG1_BENCHMARK,)
    assert q.w_hemisphere.shape == (NG1_BENCHMARK,)
    assert q.mu_full.shape == (2 * NG1_BENCHMARK,)
    assert q.w_full.shape == (2 * NG1_BENCHMARK,)
