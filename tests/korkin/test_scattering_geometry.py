"""T030F (V2 pre-benchmark): exact-mathematics validation of scattering-
angle geometry (`venus_rt.rt.korkin_single_layer.scattering_geometry`).

None of these tests touch the Korkin benchmark reference table -- every
comparison here is against closed-form limiting cases, algebraic
symmetries, or an independently-constructed 3-D unit-vector dot-product
reference (TASK_QUEUE.md T030F instruction 3: "The production
implementation and reference test implementation must not simply
duplicate the same scalar expression").

-------------------------------------------------------------------------
Tolerance derivation (CLAUDE.md §20/§29 -- no invented/borrowed tolerance,
this task's instruction 9: "Derive tolerances from floating-point
operations and polynomial evaluation... not Korkin benchmark radiance
tolerances")
-------------------------------------------------------------------------

``cos_scattering_angle`` involves a handful of floating-point operations
per evaluation (two multiplications, two square roots, one cosine, one
more multiplication, one addition -- at most ~6 elementary operations),
each contributing relative error of order the double-precision unit
roundoff (``eps ~ 2.22e-16``). ``ATOL_CLOSED_FORM = 1e-12`` gives about
four orders of magnitude of headroom above that, generous for this short
an operation chain without masking a real defect -- the same constant and
reasoning T030D's closed-form tests used.

The independent vector-dot-product reference
(``_vector_dot_product_reference`` below) chains a few more operations
(building two 3-vectors via sin/cos/sqrt, then a 3-term dot product), so
``ATOL_VECTOR_REFERENCE = 1e-10`` is used for that comparison -- still
far tighter than any physically meaningful discrepancy, with headroom for
the additional operation count.
"""

from __future__ import annotations

import numpy as np
import pytest

from venus_rt.rt.korkin_single_layer.scattering_geometry import (
    cos_scattering_angle,
    mu0_from_solar_zenith_angle_deg,
)

ATOL_CLOSED_FORM = 1e-12
ATOL_VECTOR_REFERENCE = 1e-10

# Frozen benchmark values (experiments/configs/t030_korkin_single_layer_benchmark.yaml).
SZA_BENCHMARK_DEG = 45.0
VIEW_MU_MAGNITUDES = [0.2, 0.3, 0.4, 0.5, 0.6, 0.7, 0.8, 0.9]
RELATIVE_AZIMUTH_DEG = [0.0, 45.0, 90.0, 135.0, 180.0]


def _vector_dot_product_reference(mu, mu0, relative_azimuth, phi0=0.37):
    """Independent reference implementation: builds the two propagation-
    direction unit vectors explicitly (in the T030 downward-positive
    z-axis frame -- see the production module's docstring for the
    derivation) and returns their literal dot product, using
    `numpy.dot`/elementwise sin/cos/sqrt rather than the production
    module's single closed-form scalar expression. ``phi0`` is an
    arbitrary fixed reference azimuth: the true scattering-angle cosine
    depends only on the *difference* ``relative_azimuth = phi - phi0``,
    never on ``phi0`` itself, which this reference exploits by fixing an
    arbitrary non-trivial value (deliberately not `0.0`, so a bug that
    only breaks at "nice" angles would not be masked) -- this
    origin-invariance is itself tested separately below.
    """
    phi0 = float(phi0)
    phi = phi0 + float(relative_azimuth)
    s0 = np.array(
        [
            np.sqrt(1.0 - mu0**2) * np.cos(phi0),
            np.sqrt(1.0 - mu0**2) * np.sin(phi0),
            mu0,
        ]
    )
    s = np.array(
        [
            np.sqrt(1.0 - mu**2) * np.cos(phi),
            np.sqrt(1.0 - mu**2) * np.sin(phi),
            mu,
        ]
    )
    return float(np.dot(s0, s))


# ---------------------------------------------------------------------------
# Invalid-input rejection
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("bad_mu", [1.5, -1.0001, float("nan"), float("inf")])
def test_cos_scattering_angle_rejects_out_of_domain_mu(bad_mu):
    with pytest.raises(ValueError):
        cos_scattering_angle(bad_mu, 0.5, 0.0)
    with pytest.raises(ValueError):
        cos_scattering_angle(0.5, bad_mu, 0.0)


def test_cos_scattering_angle_rejects_non_finite_azimuth():
    with pytest.raises(ValueError):
        cos_scattering_angle(0.5, 0.5, float("nan"))
    with pytest.raises(ValueError):
        cos_scattering_angle(0.5, 0.5, float("inf"))


def test_mu0_from_sza_rejects_non_finite():
    with pytest.raises(ValueError):
        mu0_from_solar_zenith_angle_deg(float("nan"))


# ---------------------------------------------------------------------------
# Closed-form limiting cases (this task's instruction 3 checklist)
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("mu", [-0.9, -0.5, -0.1, 0.1, 0.5, 0.9, 1.0, -1.0])
def test_identical_propagation_directions_give_plus_one(mu):
    assert cos_scattering_angle(mu, mu, 0.0) == pytest.approx(1.0, abs=ATOL_CLOSED_FORM)


@pytest.mark.parametrize("mu0", [-0.9, -0.5, -0.1, 0.1, 0.5, 0.9])
def test_opposite_directions_give_minus_one(mu0):
    mu = -mu0
    assert cos_scattering_angle(mu, mu0, np.pi) == pytest.approx(-1.0, abs=ATOL_CLOSED_FORM)


@pytest.mark.parametrize("mu", [-0.9, -0.3, 0.0, 0.3, 0.9])
def test_same_mu_relative_azimuth_zero_gives_plus_one(mu):
    assert cos_scattering_angle(mu, mu, 0.0) == pytest.approx(1.0, abs=ATOL_CLOSED_FORM)


@pytest.mark.parametrize("mu,mu0", [(-0.9, 0.9), (0.4, 0.4), (-0.2, -0.7), (0.6, -0.3)])
def test_relative_azimuth_pi_matches_vector_reference(mu, mu0):
    computed = cos_scattering_angle(mu, mu0, np.pi)
    reference = _vector_dot_product_reference(mu, mu0, np.pi)
    assert computed == pytest.approx(reference, abs=ATOL_VECTOR_REFERENCE)


@pytest.mark.parametrize("mu,mu0", [(0.3, 0.7), (-0.5, 0.2), (0.9, -0.9)])
@pytest.mark.parametrize("dphi_deg", [0.0, 45.0, 90.0, 135.0, 180.0])
def test_azimuth_periodicity(mu, mu0, dphi_deg):
    dphi = np.deg2rad(dphi_deg)
    base = cos_scattering_angle(mu, mu0, dphi)
    plus_2pi = cos_scattering_angle(mu, mu0, dphi + 2 * np.pi)
    minus_2pi = cos_scattering_angle(mu, mu0, dphi - 2 * np.pi)
    assert plus_2pi == pytest.approx(base, abs=ATOL_CLOSED_FORM)
    assert minus_2pi == pytest.approx(base, abs=ATOL_CLOSED_FORM)


@pytest.mark.parametrize("mu,mu0", [(0.3, 0.7), (-0.5, 0.2), (0.9, -0.9), (0.0, 0.6)])
@pytest.mark.parametrize("dphi_deg", [0.0, 30.0, 90.0, 160.0])
def test_symmetry_under_direction_exchange(mu, mu0, dphi_deg):
    """cos(Theta) is symmetric under swapping the incident/outgoing
    directions (a direct algebraic consequence of the dot-product
    formula being symmetric in mu<->mu0), and even under negating the
    relative azimuth (cos is even)."""
    dphi = np.deg2rad(dphi_deg)
    forward = cos_scattering_angle(mu, mu0, dphi)
    swapped = cos_scattering_angle(mu0, mu, dphi)
    negated_azimuth = cos_scattering_angle(mu, mu0, -dphi)
    assert swapped == pytest.approx(forward, abs=ATOL_CLOSED_FORM)
    assert negated_azimuth == pytest.approx(forward, abs=ATOL_CLOSED_FORM)


@pytest.mark.parametrize("mu0", [-0.9, -0.3, 0.0, 0.3, 0.9])
@pytest.mark.parametrize("dphi_deg", [0.0, 60.0, 120.0, 180.0])
def test_mu_plus_minus_one_limits(mu0, dphi_deg):
    dphi = np.deg2rad(dphi_deg)
    assert cos_scattering_angle(1.0, mu0, dphi) == pytest.approx(mu0, abs=ATOL_CLOSED_FORM)
    assert cos_scattering_angle(-1.0, mu0, dphi) == pytest.approx(-mu0, abs=ATOL_CLOSED_FORM)


@pytest.mark.parametrize("mu0", [-0.9, -0.3, 0.3, 0.9])
@pytest.mark.parametrize("dphi_deg", [0.0, 45.0, 90.0, 135.0, 180.0])
def test_mu_zero_horizon_case(mu0, dphi_deg):
    dphi = np.deg2rad(dphi_deg)
    expected = np.sqrt(1.0 - mu0**2) * np.cos(dphi)
    assert cos_scattering_angle(0.0, mu0, dphi) == pytest.approx(expected, abs=ATOL_CLOSED_FORM)


# ---------------------------------------------------------------------------
# Output-range invariant: exactly in [-1, 1] (roundoff-only clipping)
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("mu", [-1.0, -0.9999999999, -0.5, 0.0, 0.5, 0.9999999999, 1.0])
@pytest.mark.parametrize("mu0", [-1.0, -0.5, 0.0, 0.5, 1.0])
@pytest.mark.parametrize("dphi_deg", [0.0, 90.0, 180.0, 270.0])
def test_output_always_in_valid_range(mu, mu0, dphi_deg):
    result = cos_scattering_angle(mu, mu0, np.deg2rad(dphi_deg))
    assert -1.0 <= result <= 1.0


# ---------------------------------------------------------------------------
# Independent 3-D vector-dot-product validation (this task's instruction 3)
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("mu", [-0.9, -0.4, 0.0, 0.4, 0.9])
@pytest.mark.parametrize("mu0", [-0.7, -0.2, 0.2, 0.7])
@pytest.mark.parametrize("dphi_deg", [0.0, 37.0, 90.0, 143.0, 180.0, 271.0])
def test_matches_independent_vector_dot_product_reference(mu, mu0, dphi_deg):
    dphi = np.deg2rad(dphi_deg)
    computed = cos_scattering_angle(mu, mu0, dphi)
    reference = _vector_dot_product_reference(mu, mu0, dphi)
    assert computed == pytest.approx(reference, abs=ATOL_VECTOR_REFERENCE)


@pytest.mark.parametrize("phi0", [0.0, 1.0, -2.5, np.pi, 5.5])
def test_vector_reference_is_invariant_to_reference_azimuth_origin(phi0):
    """Sanity check on the reference itself: the true scattering-angle
    cosine cannot depend on the arbitrary azimuthal origin `phi0` used
    to build the two vectors, only on their difference."""
    mu, mu0, dphi = 0.4, -0.6, np.deg2rad(73.0)
    ref_default = _vector_dot_product_reference(mu, mu0, dphi, phi0=0.37)
    ref_other = _vector_dot_product_reference(mu, mu0, dphi, phi0=phi0)
    assert ref_other == pytest.approx(ref_default, abs=ATOL_VECTOR_REFERENCE)


# ---------------------------------------------------------------------------
# mu0_from_solar_zenith_angle_deg
# ---------------------------------------------------------------------------


def test_mu0_from_sza_benchmark_value():
    mu0 = mu0_from_solar_zenith_angle_deg(SZA_BENCHMARK_DEG)
    assert mu0 == pytest.approx(np.cos(np.deg2rad(45.0)), abs=ATOL_CLOSED_FORM)
    assert mu0 > 0.0  # sun above horizon -> downward-propagating direct beam, T030 convention


@pytest.mark.parametrize("sza_deg,expected_sign", [(0.0, 1), (45.0, 1), (89.0, 1), (91.0, -1), (180.0, -1)])
def test_mu0_from_sza_sign_convention(sza_deg, expected_sign):
    mu0 = mu0_from_solar_zenith_angle_deg(sza_deg)
    assert np.sign(mu0) == expected_sign or abs(mu0) < 1e-9


# ---------------------------------------------------------------------------
# Full frozen-benchmark geometry coverage (this task's instruction 3:
# "all benchmark viewing mu values; all benchmark relative azimuth values")
# ---------------------------------------------------------------------------


def test_full_benchmark_geometry_grid_finite_and_in_range():
    mu0 = mu0_from_solar_zenith_angle_deg(SZA_BENCHMARK_DEG)
    results = []
    for mu_mag in VIEW_MU_MAGNITUDES:
        for mu_sign in (-1.0, 1.0):  # TOA ascending (-) and BOA descending (+)
            mu = mu_sign * mu_mag
            for az_deg in RELATIVE_AZIMUTH_DEG:
                dphi = np.deg2rad(az_deg)
                c = cos_scattering_angle(mu, mu0, dphi)
                assert np.isfinite(c)
                assert -1.0 <= c <= 1.0
                results.append(c)
    # 8 magnitudes * 2 signs * 5 azimuths
    assert len(results) == 8 * 2 * 5


def test_full_benchmark_geometry_grid_matches_vector_reference():
    mu0 = mu0_from_solar_zenith_angle_deg(SZA_BENCHMARK_DEG)
    for mu_mag in VIEW_MU_MAGNITUDES:
        for mu_sign in (-1.0, 1.0):
            mu = mu_sign * mu_mag
            for az_deg in RELATIVE_AZIMUTH_DEG:
                dphi = np.deg2rad(az_deg)
                computed = cos_scattering_angle(mu, mu0, dphi)
                reference = _vector_dot_product_reference(mu, mu0, dphi)
                assert computed == pytest.approx(reference, abs=ATOL_VECTOR_REFERENCE)
