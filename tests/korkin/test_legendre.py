"""T030D (V2 pre-benchmark): exact-mathematics validation of ordinary
Legendre polynomials and Korkin et al. (2022) Eq. 14 semi-normalized
associated Legendre functions (`venus_rt.rt.korkin_single_layer.legendre`).

None of these tests touch the Korkin benchmark reference table -- every
comparison here is against closed-form analytic values, parity/orthogonality
identities of standard special-function mathematics, or Korkin's own Eq.
14/15 (TASK_QUEUE.md T030D, "Independent validation: Closed-form polynomial
values and orthogonality integrals (not the Korkin benchmark)").

-------------------------------------------------------------------------
CORRECTION NOTICE (DECISIONS.md D015, superseding D014)
-------------------------------------------------------------------------

D014's original version of this test module validated a *generic*
textbook Schmidt semi-normalization (`sqrt[(2-delta_m0)(l-m)!/(l+m)!]`)
that turned out not to be the convention Korkin et al. (2022) actually
uses. A primary-source check (D015) established the paper's actual Eq.
14/15:

    Eq. 14:  Q_k^m(x) = (-1)^m * sqrt[(k-m)!/(k+m)!] * P_k^m(x)
    Eq. 15:  integral(-1,1) Q_k^m(x) * Q_l^m(x) dx = 2/(2k+1) * delta_kl

(uniform `2/(2k+1)` for *every* m -- no extra factor of 2 for m>0). This
module's old `schmidt_normalization_factor`/`schmidt_seminormalized_assoc_
legendre` tests are replaced below with tests of the corrected
`korkin_normalization_factor`/`korkin_normalized_assoc_legendre`, per this
correction task's instruction 5 ("Replace the old Schmidt normalization
identity tests with tests matching Korkin Eq. 15") -- not merely edited in
place under the same names, since those names/functions no longer exist
(`venus_rt.rt.korkin_single_layer.legendre` D015 correction).

-------------------------------------------------------------------------
Tolerance derivation (CLAUDE.md §20/§29 -- no invented/borrowed tolerance,
no Korkin radiance tolerance used here per this task's instruction 7 in
T030D's original instructions)
-------------------------------------------------------------------------

Closed-form scalar comparisons (P_l(1)=1, P_0..P_3 low-degree formulas,
associated-Legendre and Q_l^m low-order formulas) involve only a handful
of floating-point operations (a few multiplications/additions/sqrt), so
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
  textbook result; not independently verified as a citation per CLAUDE.md
  §20, since it is elementary numerical analysis rather than a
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
errors (recorded in the T030D correction validation artifact,
`experiments/scripts/run_t030d_legendre_validation.py`) are used only as a
sanity check that real headroom exists, per T030C's D013 precedent.
"""

from __future__ import annotations

import numpy as np
import pytest

from venus_rt.rt.korkin_single_layer.legendre import (
    assoc_legendre_condon_shortley,
    korkin_normalization_factor,
    korkin_normalized_assoc_legendre,
    ordinary_legendre,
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


def _phase_free_assoc_legendre_via_exact_derivative(x, l: int, m: int) -> np.ndarray:
    """Independent reference for the Condon-Shortley-*free* associated
    Legendre value ``(1-x^2)^(m/2) * d^m/dx^m P_l(x)``, computed via
    ``numpy.polynomial.legendre``'s own exact Legendre-series
    differentiation (`legder`) and evaluation (`legval`) -- a code path
    that never calls `scipy.special.lpmv` and never applies any
    Condon-Shortley phase at all, independent of both
    `assoc_legendre_condon_shortley` and `korkin_normalized_assoc_
    legendre`'s own implementations. Used to test (correction task
    instruction 7) that Korkin's explicit `(-1)^m` in Eq. 14 truly
    cancels SciPy's built-in Condon-Shortley phase, via machinery that
    does not touch SciPy at all.
    """
    x_arr = np.asarray(x, dtype=float)
    c = np.zeros(l + 1)
    c[l] = 1.0
    dc = np.polynomial.legendre.legder(c, m)  # exact coefficients of d^m/dx^m P_l
    deriv_val = np.polynomial.legendre.legval(x_arr, dc)
    return (1.0 - x_arr**2) ** (m / 2.0) * deriv_val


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
        korkin_normalized_assoc_legendre(0.5, lmax=2, m=3)


@pytest.mark.parametrize("bad_m", [-1, 1.5, "1", True])
def test_assoc_legendre_rejects_invalid_m(bad_m):
    with pytest.raises(ValueError):
        assoc_legendre_condon_shortley(0.5, lmax=5, m=bad_m)


def test_korkin_normalization_factor_rejects_m_greater_than_l():
    with pytest.raises(ValueError):
        korkin_normalization_factor(l=2, m=3)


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


def test_korkin_q_m0_equals_ordinary_legendre():
    x = 0.37
    q_m0 = korkin_normalized_assoc_legendre(x, lmax=6, m=0)
    ordinary = ordinary_legendre(x, lmax=6)
    assert np.array_equal(q_m0, ordinary)


@pytest.mark.parametrize("l,m", [(1, 1), (2, 1), (2, 2), (3, 1), (3, 2), (3, 3), (10, 4), (35, 9)])
@pytest.mark.parametrize("x", [0.1, -0.4, 0.6, -0.9])
def test_assoc_legendre_parity(l, m, x):
    """P_l^m(-x) = (-1)^(l+m) P_l^m(x) -- standard associated-Legendre
    parity identity, tested on the raw (Condon-Shortley) function."""
    p_pos = assoc_legendre_condon_shortley(x, lmax=l, m=m)[-1]
    p_neg = assoc_legendre_condon_shortley(-x, lmax=l, m=m)[-1]
    expected = ((-1) ** (l + m)) * p_pos
    assert p_neg == pytest.approx(expected, rel=1e-10, abs=ATOL_CLOSED_FORM)


@pytest.mark.parametrize("l,m", [(1, 1), (2, 1), (2, 2), (3, 3), (10, 4), (35, 9)])
@pytest.mark.parametrize("x", [0.1, -0.4, 0.6, -0.9])
def test_korkin_q_parity(l, m, x):
    """Q_l^m inherits the same parity as P_l^m (an overall sign flip does
    not change the parity relation)."""
    q_pos = korkin_normalized_assoc_legendre(x, lmax=l, m=m)[-1]
    q_neg = korkin_normalized_assoc_legendre(-x, lmax=l, m=m)[-1]
    expected = ((-1) ** (l + m)) * q_pos
    assert q_neg == pytest.approx(expected, rel=1e-10, abs=ATOL_CLOSED_FORM)


# ---------------------------------------------------------------------------
# Korkin Table 2: literal primary-source low-order Q_k^m expressions
#
# DECISIONS.md D016: the human operator supplied these three expressions
# as a direct transcription of Korkin et al. (2022) Table 2 (NTRS-indexed
# manuscript). This project's own tooling still has not machine-read the
# literal typeset PDF (no poppler/PDF-text library available in this
# environment -- see module docstring / D015/D016); these values are
# recorded here as a human-operator primary-source transcription, tested
# against this module's output as an independent regression fixture
# distinct from (though numerically identical to) the hand-derived
# closed forms below -- a second, differently-sourced confirmation of the
# same convention, not a re-derivation of it.
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("x", _X_SAMPLES)
def test_korkin_q_matches_table2_primary_source(x):
    """Korkin et al. (2022) Table 2 (primary-source transcription,
    DECISIONS.md D016), literal expressions as given, k=1..2:

        Q_1^1(x) = sqrt((1-x^2)/2)
        Q_2^1(x) = 3*x*sqrt((1-x^2)/6)
        Q_2^2(x) = 3*(1-x^2)/sqrt(24)
    """
    q_1_1 = korkin_normalized_assoc_legendre(x, lmax=1, m=1)[0]
    table2_q11 = np.sqrt((1.0 - x**2) / 2.0)
    assert q_1_1 == pytest.approx(table2_q11, abs=ATOL_CLOSED_FORM)

    q_2_1 = korkin_normalized_assoc_legendre(x, lmax=2, m=1)[1]
    table2_q21 = 3.0 * x * np.sqrt((1.0 - x**2) / 6.0)
    assert q_2_1 == pytest.approx(table2_q21, abs=ATOL_CLOSED_FORM)

    q_2_2 = korkin_normalized_assoc_legendre(x, lmax=2, m=2)[0]
    table2_q22 = 3.0 * (1.0 - x**2) / np.sqrt(24.0)
    assert q_2_2 == pytest.approx(table2_q22, abs=ATOL_CLOSED_FORM)


# ---------------------------------------------------------------------------
# Korkin Eq. 14: closed-form low-order Q_l^m values
#
# Derived by hand by applying Eq. 14 (Q_l^m = (-1)^m sqrt[(l-m)!/(l+m)!]
# P_l^m) to the same standard, independently-typed low-order associated-
# Legendre closed forms used above. These coincide exactly with the
# Table 2 primary-source values tested immediately above (as they must,
# since Table 2's own Q_k^m follows from the paper's own Eq. 14) --
# retained separately because this block independently verifies the
# *equation* itself (Eq. 14 applied to standard tabulated P_l^m forms),
# distinct from the direct Table 2 transcription above.
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("x", _X_SAMPLES)
def test_korkin_q_closed_forms_eq14(x):
    import math as _math

    s2 = 1.0 - x**2

    # Q_1^1 = -1 * sqrt(0!/2!) * (-sqrt(1-x^2)) = sqrt(1/2) * sqrt(1-x^2)
    q1 = korkin_normalized_assoc_legendre(x, lmax=1, m=1)
    expected_q11 = _math.sqrt(0.5) * np.sqrt(s2)
    assert q1[0] == pytest.approx(expected_q11, abs=ATOL_CLOSED_FORM)

    # Q_2^1 = -1 * sqrt(1!/3!) * (-3x*sqrt(1-x^2)) = 3x*sqrt(1-x^2)*sqrt(1/6)
    q2m1 = korkin_normalized_assoc_legendre(x, lmax=2, m=1)
    expected_q21 = 3.0 * x * np.sqrt(s2) * _math.sqrt(1.0 / 6.0)
    assert q2m1[1] == pytest.approx(expected_q21, abs=ATOL_CLOSED_FORM)

    # Q_2^2 = +1 * sqrt(0!/4!) * 3*(1-x^2) = 3*(1-x^2)*sqrt(1/24)
    q2m2 = korkin_normalized_assoc_legendre(x, lmax=2, m=2)
    expected_q22 = 3.0 * s2 * _math.sqrt(1.0 / 24.0)
    assert q2m2[0] == pytest.approx(expected_q22, abs=ATOL_CLOSED_FORM)

    # Q_3^1 = -1 * sqrt(2!/4!) * (-(3/2)(5x^2-1)*sqrt(1-x^2))
    #       = (3/2)(5x^2-1)*sqrt(1-x^2)*sqrt(1/12)
    q3 = korkin_normalized_assoc_legendre(x, lmax=3, m=1)
    expected_q31 = 1.5 * (5 * x**2 - 1) * np.sqrt(s2) * _math.sqrt(1.0 / 12.0)
    assert q3[2] == pytest.approx(expected_q31, abs=ATOL_CLOSED_FORM)

    # Q_3^2 = +1 * sqrt(1!/5!) * 15x*(1-x^2) = 15x*(1-x^2)*sqrt(1/120)
    q3m2 = korkin_normalized_assoc_legendre(x, lmax=3, m=2)
    expected_q32 = 15.0 * x * s2 * _math.sqrt(1.0 / 120.0)
    assert q3m2[1] == pytest.approx(expected_q32, abs=ATOL_CLOSED_FORM)

    # Q_3^3 = -1 * sqrt(0!/6!) * (-15*(1-x^2)^1.5) = 15*(1-x^2)^1.5*sqrt(1/720)
    q3m3 = korkin_normalized_assoc_legendre(x, lmax=3, m=3)
    expected_q33 = 15.0 * s2**1.5 * _math.sqrt(1.0 / 720.0)
    assert q3m3[0] == pytest.approx(expected_q33, abs=ATOL_CLOSED_FORM)


# ---------------------------------------------------------------------------
# Construction consistency: Q_l^m = (-1)^m * factor * P_l^m (by definition)
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("m", list(range(0, MMAX_AEROSOL + 1)))
@pytest.mark.parametrize("l_offset", [0, 3, 10])
@pytest.mark.parametrize("x", [0.15, 0.55, -0.75])
def test_korkin_q_matches_explicit_eq14_construction(m, l_offset, x):
    l = m + l_offset
    if l > LMAX_AEROSOL:
        pytest.skip("l exceeds frozen benchmark degree range")
    if m == 0:
        pytest.skip("m=0 handled by the dedicated ordinary-Legendre-equivalence test")

    q = korkin_normalized_assoc_legendre(x, lmax=l, m=m)[-1]
    p_raw = assoc_legendre_condon_shortley(x, lmax=l, m=m)[-1]
    factor = korkin_normalization_factor(l, m)
    expected = ((-1) ** m) * factor * p_raw
    assert q == pytest.approx(expected, rel=1e-13, abs=1e-300)


# ---------------------------------------------------------------------------
# Correction-task instruction 7: the explicit (-1)^m in Eq. 14 cancels
# SciPy's own Condon-Shortley phase -- verified against a phase-free
# reference computed via a wholly independent code path (exact Legendre
# differentiation, no scipy.special.lpmv involved at all).
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("m", list(range(0, MMAX_AEROSOL + 1)))
@pytest.mark.parametrize("l_offset", [0, 2, 9])
@pytest.mark.parametrize("x", [0.2, 0.5, 0.8, -0.3, -0.6])
def test_condon_shortley_phase_cancellation_against_independent_derivative(m, l_offset, x):
    l = m + l_offset
    if l > LMAX_AEROSOL:
        pytest.skip("l exceeds frozen benchmark degree range")

    q = korkin_normalized_assoc_legendre(x, lmax=l, m=m)[-1]
    factor = korkin_normalization_factor(l, m)
    phase_free = _phase_free_assoc_legendre_via_exact_derivative(x, l, m)
    expected = factor * phase_free
    # Two independent code paths (scipy.special.lpmv-based vs. exact
    # numpy.polynomial.legendre differentiation) over l up to 35 -- a
    # short op-chain comparison like the closed-form tests above, so the
    # same order-of-magnitude tolerance applies (observed max error
    # across the full parametrized grid: ~3e-15, well within this).
    tol = max(ATOL_CLOSED_FORM, 1e-10 * abs(expected))
    assert abs(q - expected) <= tol, (l, m, x, q, expected)


@pytest.mark.parametrize("m", [1, 3, 5, 7, 9])
def test_odd_m_sign_actually_differs_from_raw_scipy_value(m):
    """Sanity check that the cancellation in the test above is a *real*
    effect, not a no-op: for odd m, korkin_normalized_assoc_legendre and
    the raw scipy-derived assoc_legendre_condon_shortley value must have
    opposite sign at a generic point (x=0.5, where neither is zero for
    these small l=m cases), demonstrating the explicit (-1)^m in Eq. 14
    is doing real work, not merely reproducing scipy's own output."""
    x = 0.5
    l = m  # P_m^m(x) = (-1)^m*(2m-1)!! (1-x^2)^(m/2) != 0 for |x|<1
    q = korkin_normalized_assoc_legendre(x, lmax=l, m=m)[-1]
    p_raw = assoc_legendre_condon_shortley(x, lmax=l, m=m)[-1]
    assert np.sign(q) == -np.sign(p_raw), (m, q, p_raw)


@pytest.mark.parametrize("m", [2, 4, 6, 8])
def test_even_m_sign_matches_raw_scipy_value(m):
    """For even m, (-1)^m=1 on both sides, so Q_l^m and the raw scipy
    value must have the *same* sign -- the complementary case to the odd-m
    cancellation test above, confirming the sign logic is exactly (-1)^m,
    not some other unrelated sign convention."""
    x = 0.5
    l = m
    q = korkin_normalized_assoc_legendre(x, lmax=l, m=m)[-1]
    p_raw = assoc_legendre_condon_shortley(x, lmax=l, m=m)[-1]
    assert np.sign(q) == np.sign(p_raw), (m, q, p_raw)


# ---------------------------------------------------------------------------
# Korkin Eq. 15 orthogonality/normalization identity
# ---------------------------------------------------------------------------


def test_korkin_normalization_factor_m0_is_one():
    for l in range(0, LMAX_AEROSOL + 1):
        assert korkin_normalization_factor(l, 0) == pytest.approx(1.0, abs=1e-15)


@pytest.mark.parametrize("l,m", [(1, 1), (2, 1), (2, 2), (35, 9), (9, 9), (35, 0)])
def test_korkin_normalization_factor_matches_direct_formula(l, m):
    """Independent recomputation of the same closed-form factor using a
    different code path (plain float arithmetic via math.factorial,
    written out directly here rather than calling into the module's own
    ratio/sqrt sequencing) -- catches an implementation slip that a
    self-referential test would not."""
    import math

    expected = math.sqrt(math.factorial(l - m) / math.factorial(l + m))
    assert korkin_normalization_factor(l, m) == pytest.approx(expected, rel=1e-14)


@pytest.mark.parametrize("m", list(range(0, MMAX_AEROSOL + 1)))
@pytest.mark.parametrize("l_offset", [0, 1, 5, 10])
def test_korkin_q_diagonal_normalization_identity_eq15(m, l_offset):
    """integral(-1,1) [Q_l^m(x)]^2 dx == 2/(2l+1) -- Korkin Eq. 15,
    uniform across *every* order m (no extra factor of 2 for m>0, unlike
    D014's incorrect generic-Schmidt convention) -- tested over the full
    frozen Aerosol degree range (0..35) at every frozen Aerosol order
    (0..9): correction-task instruction 5 (replace the old identity
    tests) and the original T030D instruction 6 ("explicitly test the
    range needed by the frozen benchmark")."""
    l = m + l_offset
    if l > LMAX_AEROSOL:
        pytest.skip("l exceeds frozen benchmark degree range")

    n_nodes = 40  # exact up to degree 2*40-1=79 >= 2*35=70
    mu, w = _full_range_nodes_weights(n_nodes)
    q = korkin_normalized_assoc_legendre(mu, lmax=l, m=m)[-1]
    integral = float(np.sum(w * q * q))
    expected = 2.0 / (2 * l + 1)  # Eq. 15: uniform in m, per D015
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
def test_korkin_q_cross_orthogonality_eq15(m, l, lprime):
    """integral(-1,1) Q_l^m(x) Q_lprime^m(x) dx == 0 for l != lprime, same
    m -- Korkin Eq. 15's delta_kl, genuine off-diagonal orthogonality, not
    merely the diagonal normalization integral."""
    n_nodes = 40
    mu, w = _full_range_nodes_weights(n_nodes)
    lmax = max(l, lprime)
    q = korkin_normalized_assoc_legendre(mu, lmax=lmax, m=m)
    integral = float(np.sum(w * q[l - m] * q[lprime - m]))
    tol = _quadrature_tolerance(n_nodes=n_nodes, max_degree=l + lprime, max_l=lmax)
    assert abs(integral - 0.0) <= tol, (m, l, lprime, integral, tol)


# ---------------------------------------------------------------------------
# Deterministic repeatability
# ---------------------------------------------------------------------------


def test_ordinary_legendre_deterministic():
    assert_deterministic(lambda: ordinary_legendre(np.array(VIEW_MU_MAGNITUDES), LMAX_AEROSOL))


def test_korkin_q_deterministic():
    assert_deterministic(
        lambda: korkin_normalized_assoc_legendre(np.array(VIEW_MU_MAGNITUDES), LMAX_AEROSOL, MMAX_AEROSOL)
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
def test_korkin_q_finite_over_aerosol_range(m):
    x = _benchmark_relevant_x_values()
    result = korkin_normalized_assoc_legendre(x, LMAX_AEROSOL, m)
    assert_finite(result, name=f"korkin_normalized_assoc_legendre (m={m}, Aerosol range)")


@pytest.mark.parametrize("m", list(range(0, MMAX_RAYLEIGH + 1)))
def test_korkin_q_finite_over_rayleigh_range(m):
    x = _benchmark_relevant_x_values()
    result = korkin_normalized_assoc_legendre(x, LMAX_RAYLEIGH, m)
    assert_finite(result, name=f"korkin_normalized_assoc_legendre (m={m}, Rayleigh range)")


# ---------------------------------------------------------------------------
# Explicit degree/order-range shape verification (frozen benchmark coverage)
# ---------------------------------------------------------------------------


def test_rayleigh_range_shapes():
    x = np.array(VIEW_MU_MAGNITUDES)
    assert ordinary_legendre(x, LMAX_RAYLEIGH).shape == (LMAX_RAYLEIGH + 1, len(x))
    for m in range(0, MMAX_RAYLEIGH + 1):
        q = korkin_normalized_assoc_legendre(x, LMAX_RAYLEIGH, m)
        assert q.shape == (LMAX_RAYLEIGH - m + 1, len(x))


def test_aerosol_range_shapes():
    x = np.array(VIEW_MU_MAGNITUDES)
    assert ordinary_legendre(x, LMAX_AEROSOL).shape == (LMAX_AEROSOL + 1, len(x))
    for m in range(0, MMAX_AEROSOL + 1):
        q = korkin_normalized_assoc_legendre(x, LMAX_AEROSOL, m)
        assert q.shape == (LMAX_AEROSOL - m + 1, len(x))
