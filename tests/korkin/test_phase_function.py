"""T030F (V2 pre-benchmark): exact-mathematics validation of Legendre-
moment phase-function reconstruction
(`venus_rt.rt.korkin_single_layer.phase_function`).

None of these tests touch the Korkin benchmark reference table -- every
check here is against the textbook analytic Rayleigh phase function
(independent of Korkin entirely), synthetic coefficient sets with known
closed-form polynomials, or Gauss-Legendre-quadrature normalization
identities (TASK_QUEUE.md T030F, "Independent validation: Textbook
analytic Rayleigh phase function (not the Korkin benchmark, not
Korkin-specific mathematics)").

-------------------------------------------------------------------------
Tolerance derivation (this task's instruction 9)
-------------------------------------------------------------------------

Closed-form/dense-grid comparisons involve a handful of floating-point
operations (Legendre-polynomial evaluation via T030D's already-validated
``ordinary_legendre``, plus a short weighted sum) -- ``ATOL_CLOSED_FORM =
1e-12`` gives generous headroom above double-precision unit roundoff, the
same constant used throughout T030D/T030E/this task's geometry tests.

The normalization identity (``0.5 * integral p(c) dc == 1``) is evaluated
by Gauss-Legendre quadrature. The frozen Rayleigh phase function is a
degree-2 polynomial in ``c``, well within the exactness guarantee of even
a handful of Gauss-Legendre nodes (exact to degree ``2*n-1``); this task
uses ``n=10`` (exact to degree 19), far more than needed, so quadrature
error is negligible relative to `ATOL_CLOSED_FORM` and no separate
quadrature-specific tolerance derivation is needed for that case. For the
degree-35 synthetic/aerosol stability checks, quadrature is not used at
all -- only finiteness is asserted (this task's instruction 7 explicitly
forbids claiming aerosol *physical* validation, so no quadrature-based
normalization check is performed there).
"""

from __future__ import annotations

import json
from pathlib import Path

import numpy as np
import pytest

from venus_rt.rt.korkin_single_layer.phase_function import legendre_phase_function
from venus_rt.validation import assert_deterministic, assert_finite, assert_non_negative

ATOL_CLOSED_FORM = 1e-12

REPO_ROOT = Path(__file__).resolve().parents[2]
BENCHMARK_CONFIG_PATH = REPO_ROOT / "experiments" / "configs" / "t030_korkin_single_layer_benchmark.yaml"

# Frozen benchmark Rayleigh moments (Case A) -- experiments/configs/t030_korkin_single_layer_benchmark.yaml.
XK_RAYLEIGH = [1.0, 0.0, 0.5]


def _rayleigh_analytic(c):
    """Textbook analytic Rayleigh phase function, p(c) = 3/4*(1+c^2) --
    not Korkin-specific, independent of this module's own implementation
    (no shared code path with legendre_phase_function/ordinary_legendre)."""
    c = np.asarray(c, dtype=float)
    return 0.75 * (1.0 + c**2)


# ---------------------------------------------------------------------------
# Invalid-input rejection
# ---------------------------------------------------------------------------


def test_rejects_non_1d_xk():
    with pytest.raises(ValueError):
        legendre_phase_function(0.5, [[1.0, 0.0]])


def test_rejects_empty_xk():
    with pytest.raises(ValueError):
        legendre_phase_function(0.5, [])


def test_rejects_non_finite_xk():
    with pytest.raises(ValueError):
        legendre_phase_function(0.5, [1.0, float("nan")])


def test_rejects_out_of_domain_cos_theta():
    with pytest.raises(ValueError):
        legendre_phase_function(1.5, XK_RAYLEIGH)


# ---------------------------------------------------------------------------
# Rayleigh: hard physics/math validation gate (this task's instruction 4)
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("c", [-1.0, -0.8, -0.5, -0.2, 0.0, 0.2, 0.5, 0.8, 1.0])
def test_rayleigh_closed_form_at_simple_angles(c):
    computed = legendre_phase_function(c, XK_RAYLEIGH)
    expected = 0.75 * (1.0 + c**2)
    assert computed == pytest.approx(expected, abs=ATOL_CLOSED_FORM)


def test_rayleigh_dense_grid_agreement():
    c = np.linspace(-1.0, 1.0, 2001)
    computed = legendre_phase_function(c, XK_RAYLEIGH)
    expected = _rayleigh_analytic(c)
    max_err = float(np.max(np.abs(computed - expected)))
    assert max_err <= ATOL_CLOSED_FORM, max_err


def test_rayleigh_non_negative():
    c = np.linspace(-1.0, 1.0, 501)
    p = legendre_phase_function(c, XK_RAYLEIGH)
    assert_non_negative(p, name="Rayleigh phase function")


def test_rayleigh_even_symmetry():
    c = np.linspace(0.0, 1.0, 501)
    p_pos = legendre_phase_function(c, XK_RAYLEIGH)
    p_neg = legendre_phase_function(-c, XK_RAYLEIGH)
    assert np.max(np.abs(p_pos - p_neg)) <= ATOL_CLOSED_FORM


def test_isotropic_limit_gives_uniform_one():
    """xk = [1, 0, 0, ...] -> p = 1 uniformly (TASK_QUEUE.md T030F test
    list). Note this case alone cannot detect an accidental (2l+1)
    scaling on l=0 (since 2*0+1=1), which is why the l>=1 synthetic
    checks below exist separately."""
    xk = [1.0, 0.0, 0.0, 0.0, 0.0]
    c = np.linspace(-1.0, 1.0, 101)
    p = legendre_phase_function(c, xk)
    assert np.max(np.abs(p - 1.0)) <= ATOL_CLOSED_FORM


# ---------------------------------------------------------------------------
# Angular normalization: 0.5 * integral_{-1}^{1} p(c) dc == 1
# ---------------------------------------------------------------------------


def test_rayleigh_angular_normalization_via_quadrature():
    n_nodes = 10  # exact to degree 2*10-1=19; p(c) is only degree 2
    x, w = np.polynomial.legendre.leggauss(n_nodes)
    p = legendre_phase_function(x, XK_RAYLEIGH)
    integral = float(np.sum(w * p))
    normalization = 0.5 * integral
    assert normalization == pytest.approx(1.0, abs=ATOL_CLOSED_FORM)


@pytest.mark.parametrize(
    "xk",
    [
        [1.0],
        [1.0, 0.3],
        [1.0, -0.4, 0.5],
        [1.0, 0.0, 0.2, -0.1, 0.05],
    ],
)
def test_normalization_depends_only_on_xk0(xk):
    """A generic algebraic identity of this formula (no (2l+1) factor):
    since integral_{-1}^{1} P_l(c) dc = 0 for l >= 1 and = 2 for l = 0,
    0.5*integral p(c) dc == xk[0] for ANY coefficient set -- tested here
    via quadrature for several non-trivial xk arrays, independent of the
    Rayleigh-specific case above."""
    n_nodes = max(10, len(xk) + 2)
    x, w = np.polynomial.legendre.leggauss(n_nodes)
    p = legendre_phase_function(x, xk)
    normalization = 0.5 * float(np.sum(w * p))
    assert normalization == pytest.approx(xk[0], abs=ATOL_CLOSED_FORM)


# ---------------------------------------------------------------------------
# Deterministic repeatability / finiteness / scalar vs array behaviour
# ---------------------------------------------------------------------------


def test_deterministic_repeatability():
    assert_deterministic(lambda: legendre_phase_function(np.linspace(-1, 1, 50), XK_RAYLEIGH))


def test_finite_outputs():
    c = np.linspace(-1.0, 1.0, 501)
    assert_finite(legendre_phase_function(c, XK_RAYLEIGH), name="Rayleigh phase function")


def test_scalar_input_gives_scalar_output():
    result = legendre_phase_function(0.5, XK_RAYLEIGH)
    assert np.ndim(result) == 0
    assert isinstance(float(result), float)


def test_array_input_preserves_shape():
    c = np.linspace(-1.0, 1.0, 17)
    result = legendre_phase_function(c, XK_RAYLEIGH)
    assert result.shape == c.shape


# ---------------------------------------------------------------------------
# Generic Legendre reconstruction, separate from Rayleigh (this task's
# instruction 6): synthetic low-order coefficient sets with independently
# hand-derived closed-form polynomials, specifically chosen so an
# accidental (2*l+1) scaling would be caught.
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("c", [-1.0, -0.6, -0.3, 0.0, 0.3, 0.6, 1.0])
def test_pure_p1_coefficient_no_2l1_scaling(c):
    """xk = [0, 1, 0]: p(c) = 1*P_1(c) = c. A spurious (2*1+1)=3 factor
    would give 3c instead -- clearly distinguishable."""
    xk = [0.0, 1.0, 0.0]
    computed = legendre_phase_function(c, xk)
    assert computed == pytest.approx(c, abs=ATOL_CLOSED_FORM)


@pytest.mark.parametrize("c", [-1.0, -0.6, -0.3, 0.0, 0.3, 0.6, 1.0])
def test_pure_p2_coefficient_no_2l1_scaling(c):
    """xk = [0, 0, 1]: p(c) = 1*P_2(c) = (3c^2-1)/2. A spurious
    (2*2+1)=5 factor would give 5*(3c^2-1)/2 instead."""
    xk = [0.0, 0.0, 1.0]
    computed = legendre_phase_function(c, xk)
    expected = 0.5 * (3.0 * c**2 - 1.0)
    assert computed == pytest.approx(expected, abs=ATOL_CLOSED_FORM)


@pytest.mark.parametrize("c", [-1.0, -0.7, -0.4, 0.0, 0.4, 0.7, 1.0])
def test_mixed_l0_and_l4_coefficients_no_2l1_scaling(c):
    """xk = [2, 0, 0, 0, 3]: p(c) = 2*P_0(c) + 3*P_4(c) =
    2 + 3*(35c^4-30c^2+3)/8. A spurious (2*4+1)=9 factor on the l=4 term
    would give 2 + 27*(35c^4-30c^2+3)/8 instead -- a large, easily
    detected discrepancy."""
    xk = [2.0, 0.0, 0.0, 0.0, 3.0]
    computed = legendre_phase_function(c, xk)
    p4 = (35.0 * c**4 - 30.0 * c**2 + 3.0) / 8.0
    expected = 2.0 * 1.0 + 3.0 * p4
    assert computed == pytest.approx(expected, abs=ATOL_CLOSED_FORM)


# ---------------------------------------------------------------------------
# Degree-35 numerical stability (this task's instruction 7): generic long
# coefficient arrays, l=0..35. NOT a claim of aerosol physical validation
# -- finiteness/boundedness only.
# ---------------------------------------------------------------------------


def test_synthetic_degree_35_coefficients_finite():
    """A purely synthetic 36-element coefficient array (not the frozen
    aerosol moments), exercising the full l=0..35 degree range this
    task's instruction 7 requires support for."""
    rng_like = np.array([1.0 / (k + 1) for k in range(36)])  # smooth decay, no aerosol data involved
    c = np.linspace(-1.0, 1.0, 501)
    result = legendre_phase_function(c, rng_like)
    assert_finite(result, name="synthetic degree-35 phase function")


def test_frozen_aerosol_moments_numerically_stable_not_physically_validated():
    """The 36 aerosol phase-function moments ARE already frozen in
    project evidence (T030A/D011, `experiments/configs/
    t030_korkin_single_layer_benchmark.yaml`, "volcanic Model 3" per the
    paper's own bibliography reference [99] -- itself flagged UNVERIFIED
    in BENCHMARK_SPEC.md, not independently checked by this task). This
    test uses those already-frozen values ONLY to exercise this module's
    numerical stability over the full l=0..35 range at benchmark-relevant
    scattering-angle cosines -- it asserts finiteness only, and
    deliberately does NOT assert non-negativity, a specific normalization
    value, or any comparison to the Korkin benchmark reference table
    (this task's instruction 7: "do NOT claim aerosol physical validation
    yet"). If these moments were not already present in frozen project
    evidence, this task would flag that rather than inventing values;
    they are present, so this stability check proceeds on them as-is.
    """
    config = json.loads(BENCHMARK_CONFIG_PATH.read_text())
    xk_aerosol = config["case_B_aerosol_lambertian_surface"]["phase_function_moments_xk"]
    assert len(xk_aerosol) == 36  # l = 0..35, per this task's instruction 7

    c = np.linspace(-1.0, 1.0, 501)
    result = legendre_phase_function(c, xk_aerosol)
    assert_finite(result, name="frozen aerosol (l=0..35) phase function -- stability only, not validated")
