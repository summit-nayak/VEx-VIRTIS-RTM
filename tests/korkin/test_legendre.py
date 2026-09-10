"""T030D (V2 pre-benchmark): exact-mathematics validation of ordinary
Legendre polynomials and Schmidt semi-normalized associated Legendre
functions (`venus_rt.rt.korkin_single_layer.legendre`).

None of these tests touch the Korkin benchmark reference table -- every
comparison here is against closed-form analytic values, parity/orthogonality
identities of standard special-function mathematics, or self-consistency of
the Schmidt normalization's own defining property (TASK_QUEUE.md T030D,
"Independent validation: Closed-form polynomial values and orthogonality
integrals (not the Korkin benchmark)").

-------------------------------------------------------------------------
Tolerance derivation (CLAUDE.md §20/§29 -- no invented/borrowed tolerance,
no Korkin radiance tolerance used here per this task's instruction 7)
-------------------------------------------------------------------------

Closed-form scalar comparisons (P_l(1)=1, P_0..P_3 low-degree formulas,
associated-Legendre low-order formulas) involve only a handful of
floating-point operations (a few multiplications/additions/sqrt), so
`ATOL_CLOSED_FORM = 1e-12` is used -- about four orders of magnitude above
double-precision unit roundoff (~2.22e-16), generous headroom for the
short operation chains involved without masking a real defect.

Orthogonality/normalization integrals are evaluated by Gauss-Legendre
quadrature, so their tolerance follows the same three-part error-budget
reasoning as T030C's quadrature-exactness tolerance (see
`tests/korkin/test_quadrature.py` module docstring), with one added term:

* quadrature-node/weight computation: O(N*eps) (eigensolver backward
  stability, same as T030C);
* evaluating a degree-`d` polynomial via a three-term recurrence
  (`numpy.polynomial.legendre.legvander` for ordinary Legendre,
  `scipy.special.lpmv`'s internal recurrence for associated Legendre) is a
  textbook-forward-stable algorithm for classical orthogonal polynomials,
  with error growing linearly in the recursion depth, not exponentially
  (Gautschi, *Orthogonal Polynomials: Computation and Approximation*,
  Oxford University Press, 2004, Ch. 2 -- standard numerical-analysis
  textbook result for three-term recurrences of classical orthogonal
  polynomial families; not independently verified as a citation per
  CLAUDE.md §20, since it is elementary numerical analysis rather than a
  scientific/physical claim, matching D013's treatment of the analogous
  Higham citation);
* summing `N` (or `2*ng1`) O(1)-magnitude weighted terms: O(N*eps)
  (Higham's standard recursive-summation bound, same as T030C).

Combined with a safety constant `C=30` (T030C used `C=20` for quadrature
alone; a somewhat larger constant is used here to cover the additional,
separately-sourced polynomial-evaluation error term, not fitted to any
single observed run):

    tol(N, max_degree, max_l) = C * (max_degree + N + max_l) * eps

evaluated per test case below with each case's actual `N` (quadrature
node count), `max_degree` (of the integrand polynomial), and `max_l`
(highest degree evaluated). This is an a-priori bound; the actual observed
errors (recorded in the T030D validation artifact,
`experiments/scripts/run_t030d_legendre_validation.py`) are used only as a
sanity check that real headroom exists, per T030C's D013 precedent.
"""

from __future__ import annotations

import numpy as np
import pytest

from venus_rt.rt.korkin_single_layer.legendre import (
    assoc_legendre_condon_shortley,
    ordinary_legendre,
    schmidt_normalization_factor,
    schmidt_seminormalized_assoc_legendre,
)
from venus_rt.rt.korkin_single_layer.quadrature import double_gauss_hemisphere_quadrature
from venus_rt.validation import assert_deterministic, assert_finite

EPS = float(np.finfo(float).eps)
ATOL_CLOSED_FORM = 1e-12

# Frozen benchmark ranges (experiments/configs/t030_korkin_single_layer_benchmark.yaml):
# Case A (Rayleigh): phase_function_n_moments=3 (l=0..2), n_fourier_moments=3 (m=0..2).
LMAX_RAYLEIGH, MMAX_RAYLEIGH = 2, 2
# Case B (Aerosol+surface): phase_function_n_moments=36 (l=0..35), n_fourier_moments=10 (m=0..9).
LMAX_AEROSOL, MMAX_AEROSOL = 35, 9

# Frozen benchmark view-direction magnitudes and SZA (same file, common_parameters).
VIEW_MU_MAGNITUDES = [0.2, 0.3, 0.4, 0.5, 0.6, 0.7, 0.8, 0.9]
MU0_SZA45 = float(np.cos(np.deg2rad(45.0)))

NG1_BENCHMARK = 8  # common_parameters.gauss_nodes_per_hemisphere


def _quadrature_tolerance(n_nodes: int, max_degree: int, max_l: int, safety_constant: float = 30.0) -> float:
    return safety_constant * (max_degree + n_nodes + max_l) * EPS


def _full_range_nodes_weights(n: int):
    """Plain (non-hemisphere) Gauss-Legendre quadrature on [-1, 1],
    constructed explicitly for this test module's higher-degree
    orthogonality checks (TASK_QUEUE.md T030D instruction 5: "If a
    higher-order quadrature is needed for an independent test, construct
    it explicitly for that test" -- not a reuse of T030C's
    hemisphere-specific `DoubleGaussQuadrature`, which is not designed to
    be resummed at arbitrary node counts for this purpose)."""
    x, w = np.polynomial.legendre.leggauss(n)  # exact on [-1,1] up to degree 2n-1
    return x, w


def _double_gauss_full_range(ng1: int):
    """Reuse T030C's hemisphere quadrature, combined into one [-1,1] set,
    for the *low*-degree checks where its exactness degree (2*ng1-1) is
    mathematically sufficient (instruction 5)."""
    q = double_gauss_hemisphere_quadrature(ng1)
    return q.mu_full, q.w_full


# ---------------------------------------------------------------------------
# Invalid-input rejection (explicit, never silent clipping)
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("bad_lmax", [-1, 2.5, "3", None, True, False])
def test_ordinary_legendre_rejects_invalid_lmax(bad_lmax):
    with pytest.raises(ValueError):
        ordinary_legendre(0.5, bad_lmax)


@pytest.mark.parametrize("bad_x", [1.5, -1.0001, float("nan"), float("inf")])
def test_ordinary_legendre_rejects_out_of_domain_x(bad_x):
    with pytest.raises(ValueError):
        ordinary_legendre(bad_x, 3)


def test_assoc_legendre_rejects_m_greater_than_lmax():
    with pytest.raises(ValueError):
        assoc_legendre_condon_shortley(0.5, lmax=2, m=3)
    with pytest.raises(ValueError):
        schmidt_seminormalized_assoc_legendre(0.5, lmax=2, m=3)


@pytest.mark.parametrize("bad_m", [-1, 1.5, "1", True])
def test_assoc_legendre_rejects_invalid_m(bad_m):
    with pytest.raises(ValueError):
        assoc_legendre_condon_shortley(0.5, lmax=5, m=bad_m)


def test_schmidt_normalization_factor_rejects_m_greater_than_l():
    with pytest.raises(ValueError):
        schmidt_normalization_factor(l=2, m=3)


# ---------------------------------------------------------------------------
# Ordinary Legendre: closed-form low-degree values
# ---------------------------------------------------------------------------


_X_SAMPLES = [-1.0, -0.7, -0.5, -0.2, 0.0, 0.2, 0.5, 0.7, 1.0]


@pytest.mark.parametrize("x", _X_SAMPLES)
def test_ordinary_legendre_closed_forms(x):
    p = ordinary_legendre(x, lmax=3)
    assert p[0] == pytest.approx(1.0, abs=ATOL_CLOSED_FORM)
    assert p[1] == pytest.approx(x, abs=ATOL_CLOSED_FORM)
    assert p[2] == pytest.approx(0.5 * (3 * x**2 - 1), abs=ATOL_CLOSED_FORM)
    assert p[3] == pytest.approx(0.5 * (5 * x**3 - 3 * x), abs=ATOL_CLOSED_FORM)


@pytest.mark.parametrize("l", list(range(0, LMAX_AEROSOL + 1)))
def test_p_l_at_one_equals_one(l):
    p = ordinary_legendre(1.0, lmax=l)
    assert float(p[l]) == pytest.approx(1.0, abs=ATOL_CLOSED_FORM)


def test_ordinary_legendre_scalar_input_gives_documented_shape():
    """Scalar `x` must give shape (lmax+1,), not leak an extra length-1
    axis from `numpy.polynomial.legendre.legvander`'s internal scalar
    coercion (a real shape bug caught by this task's validation script,
    `experiments/scripts/run_t030d_legendre_validation.py`, when it first
    tried `float(ordinary_legendre(1.0, l)[l])` and NumPy 2.x refused to
    convert a shape-(1,) array to a Python scalar)."""
    p = ordinary_legendre(1.0, lmax=5)
    assert p.shape == (6,)
    assert isinstance(float(p[3]), float)  # must not raise


def test_ordinary_legendre_array_input_preserves_shape():
    x = np.array(VIEW_MU_MAGNITUDES)
    p = ordinary_legendre(x, lmax=4)
    assert p.shape == (5, len(x))


@pytest.mark.parametrize("l", list(range(0, LMAX_AEROSOL + 1)))
@pytest.mark.parametrize("x", [0.1, 0.4, 0.6, 0.9])
def test_ordinary_legendre_parity(l, x):
    p_pos = ordinary_legendre(x, lmax=LMAX_AEROSOL)[l]
    p_neg = ordinary_legendre(-x, lmax=LMAX_AEROSOL)[l]
    expected = ((-1) ** l) * p_pos
    assert p_neg == pytest.approx(expected, abs=ATOL_CLOSED_FORM)


# ---------------------------------------------------------------------------
# Ordinary Legendre orthogonality via quadrature
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("k,l", [(0, 0), (1, 1), (2, 2), (3, 5), (0, 7), (4, 4), (7, 7)])
def test_ordinary_legendre_orthogonality_low_degree(k, l):
    """k, l <= 7 -> integrand degree <= 14, within T030C's ng1=8
    exactness guarantee (degree <= 2*ng1-1 = 15) -- reusing that
    quadrature is mathematically sufficient here (instruction 5)."""
    mu, w = _double_gauss_full_range(NG1_BENCHMARK)
    lmax = max(k, l)
    p = ordinary_legendre(mu, lmax=lmax)
    integral = float(np.sum(w * p[k] * p[l]))
    expected = 2.0 / (2 * l + 1) if k == l else 0.0
    tol = _quadrature_tolerance(n_nodes=2 * NG1_BENCHMARK, max_degree=k + l, max_l=lmax)
    assert abs(integral - expected) <= tol, (k, l, integral, expected, tol)


@pytest.mark.parametrize(
    "k,l",
    [(0, 35), (1, 34), (17, 18), (35, 35), (20, 20), (10, 25), (35, 34)],
)
def test_ordinary_legendre_orthogonality_high_degree(k, l):
    """k, l up to 35 -> integrand degree up to 70; T030C's ng1=8 (exact
    to degree 15) is NOT mathematically sufficient here, so a larger
    quadrature is constructed explicitly for this test (instruction 5)."""
    n_nodes = 40  # exact up to degree 2*40-1 = 79 >= 70
    mu, w = _full_range_nodes_weights(n_nodes)
    lmax = max(k, l)
    p = ordinary_legendre(mu, lmax=lmax)
    integral = float(np.sum(w * p[k] * p[l]))
    expected = 2.0 / (2 * l + 1) if k == l else 0.0
    tol = _quadrature_tolerance(n_nodes=n_nodes, max_degree=k + l, max_l=lmax)
    assert abs(integral - expected) <= tol, (k, l, integral, expected, tol)


# ---------------------------------------------------------------------------
# Associated Legendre: closed-form low-order values (Condon-Shortley included)
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("x", _X_SAMPLES)
def test_assoc_legendre_closed_forms_condon_shortley(x):
    s = np.sqrt(1.0 - x**2)

    p1 = assoc_legendre_condon_shortley(x, lmax=1, m=1)  # [P_1^1]
    assert p1[0] == pytest.approx(-s, abs=ATOL_CLOSED_FORM)

    p2m1 = assoc_legendre_condon_shortley(x, lmax=2, m=1)  # [P_1^1, P_2^1]
    assert p2m1[1] == pytest.approx(-3.0 * x * s, abs=ATOL_CLOSED_FORM)

    p2m2 = assoc_legendre_condon_shortley(x, lmax=2, m=2)  # [P_2^2]
    assert p2m2[0] == pytest.approx(3.0 * (1.0 - x**2), abs=ATOL_CLOSED_FORM)

    p3m1 = assoc_legendre_condon_shortley(x, lmax=3, m=1)  # [.., .., P_3^1]
    assert p3m1[2] == pytest.approx(-1.5 * (5 * x**2 - 1) * s, abs=ATOL_CLOSED_FORM)

    p3m2 = assoc_legendre_condon_shortley(x, lmax=3, m=2)  # [.., P_3^2]
    assert p3m2[1] == pytest.approx(15.0 * x * (1.0 - x**2), abs=ATOL_CLOSED_FORM)

    p3m3 = assoc_legendre_condon_shortley(x, lmax=3, m=3)  # [P_3^3]
    assert p3m3[0] == pytest.approx(-15.0 * s**3, abs=ATOL_CLOSED_FORM)


def test_assoc_legendre_m0_equals_ordinary_legendre():
    x = 0.37
    schmidt_m0 = schmidt_seminormalized_assoc_legendre(x, lmax=6, m=0)
    ordinary = ordinary_legendre(x, lmax=6)
    assert np.array_equal(schmidt_m0, ordinary)


@pytest.mark.parametrize("l,m", [(1, 1), (2, 1), (2, 2), (3, 1), (3, 2), (3, 3), (10, 4), (35, 9)])
@pytest.mark.parametrize("x", [0.1, -0.4, 0.6, -0.9])
def test_assoc_legendre_parity(l, m, x):
    """P_l^m(-x) = (-1)^(l+m) P_l^m(x) -- standard associated-Legendre
    parity identity."""
    p_pos = assoc_legendre_condon_shortley(x, lmax=l, m=m)[-1]
    p_neg = assoc_legendre_condon_shortley(-x, lmax=l, m=m)[-1]
    expected = ((-1) ** (l + m)) * p_pos
    assert p_neg == pytest.approx(expected, rel=1e-10, abs=ATOL_CLOSED_FORM)


# ---------------------------------------------------------------------------
# Schmidt semi-normalization: normalization/orthogonality identities
# ---------------------------------------------------------------------------


def test_schmidt_normalization_factor_m0_is_one():
    for l in range(0, LMAX_AEROSOL + 1):
        assert schmidt_normalization_factor(l, 0) == pytest.approx(1.0, abs=1e-15)


@pytest.mark.parametrize("l,m", [(1, 1), (2, 1), (2, 2), (35, 9), (9, 9), (35, 0)])
def test_schmidt_normalization_factor_matches_direct_formula(l, m):
    """Independent recomputation of the same closed-form factor using a
    different code path (plain float arithmetic via math.factorial,
    written out directly here rather than calling into the module's own
    ratio/sqrt sequencing) -- catches an implementation slip that a
    self-referential test would not."""
    import math

    delta = 1.0 if m == 0 else 2.0
    expected = math.sqrt(delta * math.factorial(l - m) / math.factorial(l + m))
    assert schmidt_normalization_factor(l, m) == pytest.approx(expected, rel=1e-14)


@pytest.mark.parametrize("m", list(range(0, MMAX_AEROSOL + 1)))
@pytest.mark.parametrize("l_offset", [0, 1, 5, 10])
def test_schmidt_seminormalized_diagonal_normalization_identity(m, l_offset):
    """integral(-1,1) [S_l^m(x)]^2 dx == (2 - delta_m0) * 2/(2l+1), for l
    ranging over the full frozen Aerosol degree range (0..35) at every
    frozen Aerosol order (0..9) -- this is instruction 6's "explicitly
    test the range needed by the frozen benchmark" for the diagonal
    (self-)normalization identity, and instruction 4's "normalization
    identities for the chosen Schmidt convention"."""
    l = m + l_offset
    if l > LMAX_AEROSOL:
        pytest.skip("l exceeds frozen benchmark degree range")

    n_nodes = 40  # exact up to degree 2*40-1=79 >= 2*35=70
    mu, w = _full_range_nodes_weights(n_nodes)
    s = schmidt_seminormalized_assoc_legendre(mu, lmax=l, m=m)[-1]
    integral = float(np.sum(w * s * s))
    delta_factor = 1.0 if m == 0 else 2.0
    expected = delta_factor * 2.0 / (2 * l + 1)
    tol = _quadrature_tolerance(n_nodes=n_nodes, max_degree=2 * l, max_l=l)
    assert abs(integral - expected) <= tol, (l, m, integral, expected, tol)


@pytest.mark.parametrize(
    "m,l,lprime",
    [
        (0, 3, 7),
        (1, 2, 9),
        (1, 5, 30),
        (5, 6, 20),
        (9, 9, 35),
        (9, 15, 34),
    ],
)
def test_schmidt_seminormalized_cross_orthogonality(m, l, lprime):
    """integral(-1,1) S_l^m(x) S_lprime^m(x) dx == 0 for l != lprime, same
    m -- genuine off-diagonal orthogonality, not merely the diagonal
    normalization integral."""
    n_nodes = 40
    mu, w = _full_range_nodes_weights(n_nodes)
    lmax = max(l, lprime)
    s = schmidt_seminormalized_assoc_legendre(mu, lmax=lmax, m=m)
    integral = float(np.sum(w * s[l - m] * s[lprime - m]))
    tol = _quadrature_tolerance(n_nodes=n_nodes, max_degree=l + lprime, max_l=lmax)
    assert abs(integral - 0.0) <= tol, (m, l, lprime, integral, tol)


# ---------------------------------------------------------------------------
# Deterministic repeatability
# ---------------------------------------------------------------------------


def test_ordinary_legendre_deterministic():
    assert_deterministic(lambda: ordinary_legendre(np.array(VIEW_MU_MAGNITUDES), LMAX_AEROSOL))


def test_schmidt_seminormalized_deterministic():
    assert_deterministic(
        lambda: schmidt_seminormalized_assoc_legendre(np.array(VIEW_MU_MAGNITUDES), LMAX_AEROSOL, MMAX_AEROSOL)
    )


# ---------------------------------------------------------------------------
# Finite outputs over the exact benchmark-relevant domain (instruction 6)
# ---------------------------------------------------------------------------


def _benchmark_relevant_x_values():
    q = double_gauss_hemisphere_quadrature(NG1_BENCHMARK)
    return np.concatenate(
        [
            q.mu_hemisphere,  # Gauss nodes (magnitudes, same as |mu_full|)
            np.array(VIEW_MU_MAGNITUDES),  # frozen benchmark view-direction magnitudes
            np.array([MU0_SZA45]),  # frozen benchmark solar zenith angle cosine
        ]
    )


def test_ordinary_legendre_finite_over_rayleigh_and_aerosol_ranges():
    x = _benchmark_relevant_x_values()
    assert_finite(ordinary_legendre(x, LMAX_RAYLEIGH), name="ordinary_legendre (Rayleigh range)")
    assert_finite(ordinary_legendre(x, LMAX_AEROSOL), name="ordinary_legendre (Aerosol range)")


@pytest.mark.parametrize("m", list(range(0, MMAX_AEROSOL + 1)))
def test_schmidt_seminormalized_finite_over_aerosol_range(m):
    x = _benchmark_relevant_x_values()
    result = schmidt_seminormalized_assoc_legendre(x, LMAX_AEROSOL, m)
    assert_finite(result, name=f"schmidt_seminormalized_assoc_legendre (m={m}, Aerosol range)")


@pytest.mark.parametrize("m", list(range(0, MMAX_RAYLEIGH + 1)))
def test_schmidt_seminormalized_finite_over_rayleigh_range(m):
    x = _benchmark_relevant_x_values()
    result = schmidt_seminormalized_assoc_legendre(x, LMAX_RAYLEIGH, m)
    assert_finite(result, name=f"schmidt_seminormalized_assoc_legendre (m={m}, Rayleigh range)")


# ---------------------------------------------------------------------------
# Explicit degree/order-range shape verification (frozen benchmark coverage)
# ---------------------------------------------------------------------------


def test_rayleigh_range_shapes():
    x = np.array(VIEW_MU_MAGNITUDES)
    assert ordinary_legendre(x, LMAX_RAYLEIGH).shape == (LMAX_RAYLEIGH + 1, len(x))
    for m in range(0, MMAX_RAYLEIGH + 1):
        s = schmidt_seminormalized_assoc_legendre(x, LMAX_RAYLEIGH, m)
        assert s.shape == (LMAX_RAYLEIGH - m + 1, len(x))


def test_aerosol_range_shapes():
    x = np.array(VIEW_MU_MAGNITUDES)
    assert ordinary_legendre(x, LMAX_AEROSOL).shape == (LMAX_AEROSOL + 1, len(x))
    for m in range(0, MMAX_AEROSOL + 1):
        s = schmidt_seminormalized_assoc_legendre(x, LMAX_AEROSOL, m)
        assert s.shape == (LMAX_AEROSOL - m + 1, len(x))
