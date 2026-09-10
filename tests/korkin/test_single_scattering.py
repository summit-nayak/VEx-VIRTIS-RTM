"""T030H (V2 pre-benchmark): exact-mathematics validation of the closed-
form atmospheric single-scattering solution
(`venus_rt.rt.korkin_single_layer.single_scattering`).

None of these tests touch the Korkin benchmark reference table -- every
comparison here is against an independent numerical quadrature of the
formal source-function integral (`scipy.integrate.quad`, never calling
the production closed-form functions), closed-form limiting cases, or
asymptotic/negative-control identities (TASK_QUEUE.md T030H, "Do NOT use
the final Korkin benchmark radiance tolerance to validate this task").

-------------------------------------------------------------------------
Tolerance derivation (this task's instruction 10 -- reported separately
from thin-limit truncation error, per instruction 10's explicit request)
-------------------------------------------------------------------------

**Analytic-vs-quadrature comparison**: `scipy.integrate.quad` is run with
tight `epsabs=1e-13, epsrel=1e-12` (well within its capability for a
smooth, bounded exponential integrand over a finite interval), and the
comparison tolerance is derived from quad's *own reported error estimate*
for each case: `tol = max(1e-11, 30 * quad_abs_err)` -- a floating-point-
grounded bound tied to the actual numerical-integration accuracy
achieved, not a value fitted after seeing the analytic-vs-quad
discrepancy.

**Closed-form/hand-derived identities** (tau0=0, xk_rt=0, mu->mu0 limit
value): `ATOL_CLOSED_FORM = 1e-12`, the same constant used throughout
T030D/E/F/G for short floating-point operation chains.

**Optically-thin truncation**: the leading-order approximation
`p_rt*tau0/|mu|` (upward) / `p_rt*tau0/mu` (downward) has a next-order
correction of order `tau0^2`, so the *relative* deviation from the exact
closed form is expected to be `O(tau0)` -- tested by confirming the
relative deviation shrinks roughly in proportion to `tau0` across a
decade of decreasing `tau0`, not by asserting an exact convergence
constant (avoiding a brittle, effectively-fitted test).
"""

from __future__ import annotations

import inspect

import numpy as np
import pytest
from scipy import integrate

from venus_rt.rt.korkin_single_layer.phase_function import legendre_phase_function
from venus_rt.rt.korkin_single_layer.phase_moment_scaling import (
    apply_single_scattering_albedo_scaling,
)
from venus_rt.rt.korkin_single_layer.scattering_geometry import cos_scattering_angle
from venus_rt.rt.korkin_single_layer.single_scattering import (
    _expm1_ratio,
    exact_single_scattering_boa_downward,
    exact_single_scattering_toa_upward,
)
from venus_rt.validation import assert_deterministic, assert_finite, assert_non_negative

ATOL_CLOSED_FORM = 1e-12

# Frozen benchmark values (experiments/configs/t030_korkin_single_layer_benchmark.yaml).
XK_RAYLEIGH_PHYSICAL = [1.0, 0.0, 0.5]
OMEGA0_BENCHMARK = 0.99999999
XK_RT_RAYLEIGH = apply_single_scattering_albedo_scaling(XK_RAYLEIGH_PHYSICAL, OMEGA0_BENCHMARK)
SZA_BENCHMARK_DEG = 45.0
MU0_BENCHMARK = float(np.cos(np.deg2rad(SZA_BENCHMARK_DEG)))
VIEW_MU_MAGNITUDES = [0.2, 0.3, 0.4, 0.5, 0.6, 0.7, 0.8, 0.9]
RELATIVE_AZIMUTH_DEG = [0.0, 45.0, 90.0, 135.0, 180.0]
TAU0_BENCHMARK = 1.0

assert XK_RT_RAYLEIGH == pytest.approx([0.499999995, 0.0, 0.2499999975], abs=1e-12)


# ---------------------------------------------------------------------------
# Independent quadrature reference (must not call the production functions)
# ---------------------------------------------------------------------------


def _quad_reference_upward(mu, mu0, relative_azimuth, tau0, xk_rt):
    mup = abs(mu)
    cos_theta = cos_scattering_angle(mu, mu0, relative_azimuth)
    p_rt = float(legendre_phase_function(cos_theta, xk_rt))

    def integrand(t):
        return p_rt * np.exp(-t / mu0) * np.exp(-t / mup) / mup

    if tau0 == 0.0:
        return 0.0, 0.0
    value, err = integrate.quad(integrand, 0.0, tau0, epsabs=1e-13, epsrel=1e-12)
    return value, err


def _quad_reference_downward(mu, mu0, relative_azimuth, tau0, xk_rt):
    cos_theta = cos_scattering_angle(mu, mu0, relative_azimuth)
    p_rt = float(legendre_phase_function(cos_theta, xk_rt))

    def integrand(t):
        return p_rt * np.exp(-t / mu0) * np.exp(-(tau0 - t) / mu) / mu

    if tau0 == 0.0:
        return 0.0, 0.0
    value, err = integrate.quad(integrand, 0.0, tau0, epsabs=1e-13, epsrel=1e-12)
    return value, err


def _quad_tolerance(quad_err: float) -> float:
    return max(1e-11, 30.0 * quad_err)


# ---------------------------------------------------------------------------
# Invalid-input rejection (this task's instruction 9)
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("bad_mu", [0.0, 0.5, 1.0, -1.5, float("nan"), float("inf")])
def test_upward_rejects_invalid_mu(bad_mu):
    with pytest.raises(ValueError):
        exact_single_scattering_toa_upward(bad_mu, MU0_BENCHMARK, 0.0, TAU0_BENCHMARK, XK_RT_RAYLEIGH)


@pytest.mark.parametrize("bad_mu", [0.0, -0.5, -1.0, 1.5, float("nan"), float("inf")])
def test_downward_rejects_invalid_mu(bad_mu):
    with pytest.raises(ValueError):
        exact_single_scattering_boa_downward(bad_mu, MU0_BENCHMARK, 0.0, TAU0_BENCHMARK, XK_RT_RAYLEIGH)


@pytest.mark.parametrize("bad_mu0", [0.0, -0.5, -1.0, 1.5, float("nan"), float("inf")])
def test_upward_rejects_invalid_mu0(bad_mu0):
    with pytest.raises(ValueError):
        exact_single_scattering_toa_upward(-0.5, bad_mu0, 0.0, TAU0_BENCHMARK, XK_RT_RAYLEIGH)


@pytest.mark.parametrize("bad_mu0", [0.0, -0.5, -1.0, 1.5, float("nan"), float("inf")])
def test_downward_rejects_invalid_mu0(bad_mu0):
    with pytest.raises(ValueError):
        exact_single_scattering_boa_downward(0.5, bad_mu0, 0.0, TAU0_BENCHMARK, XK_RT_RAYLEIGH)


@pytest.mark.parametrize("bad_tau0", [-1.0, -0.001, float("nan"), float("inf")])
def test_rejects_invalid_tau0(bad_tau0):
    with pytest.raises(ValueError):
        exact_single_scattering_toa_upward(-0.5, MU0_BENCHMARK, 0.0, bad_tau0, XK_RT_RAYLEIGH)
    with pytest.raises(ValueError):
        exact_single_scattering_boa_downward(0.5, MU0_BENCHMARK, 0.0, bad_tau0, XK_RT_RAYLEIGH)


def test_tau0_zero_is_valid_and_gives_zero():
    up = exact_single_scattering_toa_upward(-0.5, MU0_BENCHMARK, 0.0, 0.0, XK_RT_RAYLEIGH)
    down = exact_single_scattering_boa_downward(0.5, MU0_BENCHMARK, 0.0, 0.0, XK_RT_RAYLEIGH)
    assert up == pytest.approx(0.0, abs=ATOL_CLOSED_FORM)
    assert down == pytest.approx(0.0, abs=ATOL_CLOSED_FORM)


@pytest.mark.parametrize("bad_azimuth", [float("nan"), float("inf")])
def test_rejects_non_finite_azimuth(bad_azimuth):
    with pytest.raises(ValueError):
        exact_single_scattering_toa_upward(-0.5, MU0_BENCHMARK, bad_azimuth, TAU0_BENCHMARK, XK_RT_RAYLEIGH)


def test_rejects_non_finite_xk_rt():
    with pytest.raises(ValueError):
        exact_single_scattering_boa_downward(0.5, MU0_BENCHMARK, 0.0, TAU0_BENCHMARK, [1.0, float("nan")])


# ---------------------------------------------------------------------------
# Independent quadrature validation across a broad parameter matrix
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("mu_mag", VIEW_MU_MAGNITUDES)
@pytest.mark.parametrize("az_deg", RELATIVE_AZIMUTH_DEG)
def test_upward_matches_quadrature_full_benchmark_grid(mu_mag, az_deg):
    mu = -mu_mag
    dphi = np.deg2rad(az_deg)
    analytic = float(exact_single_scattering_toa_upward(mu, MU0_BENCHMARK, dphi, TAU0_BENCHMARK, XK_RT_RAYLEIGH))
    quad_value, quad_err = _quad_reference_upward(mu, MU0_BENCHMARK, dphi, TAU0_BENCHMARK, XK_RT_RAYLEIGH)
    tol = _quad_tolerance(quad_err)
    assert abs(analytic - quad_value) <= tol, (mu, az_deg, analytic, quad_value, tol)


@pytest.mark.parametrize("mu_mag", VIEW_MU_MAGNITUDES)
@pytest.mark.parametrize("az_deg", RELATIVE_AZIMUTH_DEG)
def test_downward_matches_quadrature_full_benchmark_grid(mu_mag, az_deg):
    mu = mu_mag
    dphi = np.deg2rad(az_deg)
    analytic = float(exact_single_scattering_boa_downward(mu, MU0_BENCHMARK, dphi, TAU0_BENCHMARK, XK_RT_RAYLEIGH))
    quad_value, quad_err = _quad_reference_downward(mu, MU0_BENCHMARK, dphi, TAU0_BENCHMARK, XK_RT_RAYLEIGH)
    tol = _quad_tolerance(quad_err)
    assert abs(analytic - quad_value) <= tol, (mu, az_deg, analytic, quad_value, tol)


@pytest.mark.parametrize("tau0", [0.01, 0.5, 1.0, 3.0, 10.0])
def test_downward_matches_quadrature_across_tau0(tau0):
    mu = 0.5
    dphi = 0.3
    analytic = float(exact_single_scattering_boa_downward(mu, MU0_BENCHMARK, dphi, tau0, XK_RT_RAYLEIGH))
    quad_value, quad_err = _quad_reference_downward(mu, MU0_BENCHMARK, dphi, tau0, XK_RT_RAYLEIGH)
    tol = _quad_tolerance(quad_err)
    assert abs(analytic - quad_value) <= tol, (tau0, analytic, quad_value, tol)


@pytest.mark.parametrize("tau0", [0.01, 0.5, 1.0, 3.0, 10.0])
def test_upward_matches_quadrature_across_tau0(tau0):
    mu = -0.4
    dphi = 1.2
    analytic = float(exact_single_scattering_toa_upward(mu, MU0_BENCHMARK, dphi, tau0, XK_RT_RAYLEIGH))
    quad_value, quad_err = _quad_reference_upward(mu, MU0_BENCHMARK, dphi, tau0, XK_RT_RAYLEIGH)
    tol = _quad_tolerance(quad_err)
    assert abs(analytic - quad_value) <= tol, (tau0, analytic, quad_value, tol)


def test_downward_exact_mu0_matches_quadrature():
    dphi = 0.5
    analytic = float(
        exact_single_scattering_boa_downward(MU0_BENCHMARK, MU0_BENCHMARK, dphi, TAU0_BENCHMARK, XK_RT_RAYLEIGH)
    )
    quad_value, quad_err = _quad_reference_downward(MU0_BENCHMARK, MU0_BENCHMARK, dphi, TAU0_BENCHMARK, XK_RT_RAYLEIGH)
    tol = _quad_tolerance(quad_err)
    assert abs(analytic - quad_value) <= tol, (analytic, quad_value, tol)


# ---------------------------------------------------------------------------
# mu = mu0 closed-form limit, and progressive approach from both sides
# ---------------------------------------------------------------------------


def test_downward_mu_equals_mu0_closed_form():
    p_rt = float(legendre_phase_function(1.0, XK_RT_RAYLEIGH))  # cosTheta=1 at mu=mu0, dphi=0
    expected = p_rt * (TAU0_BENCHMARK / MU0_BENCHMARK) * np.exp(-TAU0_BENCHMARK / MU0_BENCHMARK)
    computed = exact_single_scattering_boa_downward(MU0_BENCHMARK, MU0_BENCHMARK, 0.0, TAU0_BENCHMARK, XK_RT_RAYLEIGH)
    assert computed == pytest.approx(expected, abs=ATOL_CLOSED_FORM)


def _naive_downward(mu, mu0, tau0, p_rt):
    """Deliberately naive, cancellation-prone direct evaluation of case B
    -- used ONLY to demonstrate the production (stable) implementation's
    advantage, never as a validation reference itself."""
    return p_rt * mu0 / (mu0 - mu) * (np.exp(-tau0 / mu0) - np.exp(-tau0 / mu))


@pytest.mark.parametrize("eps", [1e-2, 1e-4, 1e-6, 1e-8, 1e-10, 1e-12, 1e-15])
@pytest.mark.parametrize("sign", [1.0, -1.0])
def test_stable_formula_continuous_approaching_mu0_both_sides(eps, sign):
    """The production (expm1-based) formula must stay accurate against
    the independent quadrature reference as mu -> mu0 from both sides,
    all the way down to eps=1e-15 -- where the naive direct formula
    (defined locally above) is demonstrably NOT accurate (this task's
    instruction 2: 'Test continuity across mu0 from both sides')."""
    mu = MU0_BENCHMARK * (1.0 + sign * eps)
    if not (0.0 < mu <= 1.0):
        pytest.skip("perturbed mu left the valid domain")
    dphi = 0.7
    analytic = float(exact_single_scattering_boa_downward(mu, MU0_BENCHMARK, dphi, TAU0_BENCHMARK, XK_RT_RAYLEIGH))
    quad_value, quad_err = _quad_reference_downward(mu, MU0_BENCHMARK, dphi, TAU0_BENCHMARK, XK_RT_RAYLEIGH)
    tol = _quad_tolerance(quad_err)
    assert abs(analytic - quad_value) <= tol, (eps, sign, analytic, quad_value, tol)


def test_naive_formula_loses_precision_near_mu0_but_stable_formula_does_not():
    """Direct demonstration (not merely an assertion) that the naive
    direct formula suffers catastrophic cancellation at eps=1e-15 while
    the production stable formula does not -- justifying this task's
    instruction 2 ('derive a stable evaluation')."""
    p_rt = float(legendre_phase_function(cos_scattering_angle(MU0_BENCHMARK, MU0_BENCHMARK, 0.4), XK_RT_RAYLEIGH))
    eps = 1e-15
    mu = MU0_BENCHMARK * (1.0 + eps)
    exact_limit = p_rt * (TAU0_BENCHMARK / MU0_BENCHMARK) * np.exp(-TAU0_BENCHMARK / MU0_BENCHMARK)

    naive = _naive_downward(mu, MU0_BENCHMARK, TAU0_BENCHMARK, p_rt)
    stable = float(exact_single_scattering_boa_downward(mu, MU0_BENCHMARK, 0.4, TAU0_BENCHMARK, XK_RT_RAYLEIGH))

    naive_rel_err = abs(naive - exact_limit) / abs(exact_limit)
    stable_rel_err = abs(stable - exact_limit) / abs(exact_limit)

    assert stable_rel_err <= 1e-9, (stable_rel_err, stable, exact_limit)
    assert naive_rel_err > 1e-4, (
        "expected the naive formula to demonstrably lose precision at eps=1e-15; "
        f"naive_rel_err={naive_rel_err!r} was unexpectedly small"
    )


@pytest.mark.parametrize("z", [1.0, -1.0, 10.0, -10.0, 0.1, -0.1])
def test_expm1_ratio_matches_naive_direct_definition_for_order_one_z(z):
    """For |z| of order 1 (where the naive direct form is NOT itself
    cancellation-prone), _expm1_ratio must agree with the plain
    (exp(z)-1)/z definition."""
    direct = (np.exp(z) - 1.0) / z
    assert float(_expm1_ratio(z)) == pytest.approx(direct, rel=1e-9)


@pytest.mark.parametrize("z", [0.0, 1e-8, -1e-8, 1e-20, -1e-20])
def test_expm1_ratio_matches_taylor_series_for_small_z(z):
    """For tiny |z|, the naive direct (exp(z)-1)/z form is ITSELF
    cancellation-prone (the exact reason `expm1` exists) -- so the
    correct ground truth there is the analytic Taylor series
    `1 + z/2 + z^2/6 + ...`, accurate to O(z^2) which is utterly
    negligible for these z values, not the naive division."""
    taylor = 1.0 + z / 2.0 + z**2 / 6.0
    assert float(_expm1_ratio(z)) == pytest.approx(taylor, abs=1e-12)


# ---------------------------------------------------------------------------
# Optically thin limit (this task's instruction 6)
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("tau0", [1e-3, 1e-4, 1e-5, 1e-6])
def test_upward_optically_thin_limit(tau0):
    mu = -0.6
    mup = 0.6
    dphi = 0.9
    p_rt = float(legendre_phase_function(cos_scattering_angle(mu, MU0_BENCHMARK, dphi), XK_RT_RAYLEIGH))
    leading_order = p_rt * tau0 / mup
    exact = float(exact_single_scattering_toa_upward(mu, MU0_BENCHMARK, dphi, tau0, XK_RT_RAYLEIGH))
    rel_dev = abs(exact - leading_order) / abs(leading_order)
    # Expected O(tau0) relative deviation; generous a priori bound (not fitted).
    assert rel_dev <= 10.0 * tau0, (tau0, rel_dev)


@pytest.mark.parametrize("tau0", [1e-3, 1e-4, 1e-5, 1e-6])
def test_downward_optically_thin_limit(tau0):
    mu = 0.6
    dphi = 0.9
    p_rt = float(legendre_phase_function(cos_scattering_angle(mu, MU0_BENCHMARK, dphi), XK_RT_RAYLEIGH))
    leading_order = p_rt * tau0 / mu
    exact = float(exact_single_scattering_boa_downward(mu, MU0_BENCHMARK, dphi, tau0, XK_RT_RAYLEIGH))
    rel_dev = abs(exact - leading_order) / abs(leading_order)
    assert rel_dev <= 10.0 * tau0, (tau0, rel_dev)


@pytest.mark.parametrize("tau0", [1e-3, 1e-4, 1e-5, 1e-6])
def test_downward_optically_thin_limit_at_mu_equals_mu0(tau0):
    p_rt = float(legendre_phase_function(1.0, XK_RT_RAYLEIGH))
    leading_order = p_rt * tau0 / MU0_BENCHMARK
    exact = float(exact_single_scattering_boa_downward(MU0_BENCHMARK, MU0_BENCHMARK, 0.0, tau0, XK_RT_RAYLEIGH))
    rel_dev = abs(exact - leading_order) / abs(leading_order)
    assert rel_dev <= 10.0 * tau0, (tau0, rel_dev)


def test_thin_limit_relative_deviation_shrinks_with_tau0():
    """The O(tau0) relative-deviation signature: halving tau0 should
    roughly halve the relative deviation from the leading-order term
    (not required to be exact, just consistently decreasing -- a
    qualitative asymptotic-order check, not a fitted constant)."""
    mu = 0.6
    dphi = 0.9
    p_rt = float(legendre_phase_function(cos_scattering_angle(mu, MU0_BENCHMARK, dphi), XK_RT_RAYLEIGH))
    deviations = []
    for tau0 in (1e-3, 1e-4, 1e-5):
        leading_order = p_rt * tau0 / mu
        exact = float(exact_single_scattering_boa_downward(mu, MU0_BENCHMARK, dphi, tau0, XK_RT_RAYLEIGH))
        deviations.append(abs(exact - leading_order) / abs(leading_order) / tau0)
    # deviations[i]/tau0 should stay roughly the same order of magnitude
    # (consistent with a genuine O(tau0) relative-deviation term), not
    # grow as tau0 shrinks (which would indicate a bug, not truncation).
    assert deviations[-1] <= deviations[0] * 3.0, deviations


# ---------------------------------------------------------------------------
# Hard validation cases (this task's instruction 5)
# ---------------------------------------------------------------------------


def test_omega0_zero_gives_zero_intensity():
    xk_rt_zero = apply_single_scattering_albedo_scaling(XK_RAYLEIGH_PHYSICAL, 0.0)
    up = exact_single_scattering_toa_upward(-0.5, MU0_BENCHMARK, 0.0, TAU0_BENCHMARK, xk_rt_zero)
    down = exact_single_scattering_boa_downward(0.5, MU0_BENCHMARK, 0.0, TAU0_BENCHMARK, xk_rt_zero)
    assert up == pytest.approx(0.0, abs=ATOL_CLOSED_FORM)
    assert down == pytest.approx(0.0, abs=ATOL_CLOSED_FORM)


def test_zero_xk_rt_array_gives_zero_intensity():
    up = exact_single_scattering_toa_upward(-0.5, MU0_BENCHMARK, 0.0, TAU0_BENCHMARK, [0.0, 0.0, 0.0])
    assert up == pytest.approx(0.0, abs=ATOL_CLOSED_FORM)


def test_rayleigh_finite_and_non_negative_over_full_grid():
    values = []
    for mu_mag in VIEW_MU_MAGNITUDES:
        for az_deg in RELATIVE_AZIMUTH_DEG:
            dphi = np.deg2rad(az_deg)
            values.append(
                exact_single_scattering_toa_upward(-mu_mag, MU0_BENCHMARK, dphi, TAU0_BENCHMARK, XK_RT_RAYLEIGH)
            )
            values.append(
                exact_single_scattering_boa_downward(mu_mag, MU0_BENCHMARK, dphi, TAU0_BENCHMARK, XK_RT_RAYLEIGH)
            )
    values = np.array(values)
    assert_finite(values, name="single-scattering Rayleigh grid")
    assert_non_negative(values, name="single-scattering Rayleigh grid")


@pytest.mark.parametrize("tau0", [0.01, 1.0, 5.0, 20.0])
def test_optical_depth_range_finite_non_negative(tau0):
    up = exact_single_scattering_toa_upward(-0.5, MU0_BENCHMARK, 0.3, tau0, XK_RT_RAYLEIGH)
    down = exact_single_scattering_boa_downward(0.5, MU0_BENCHMARK, 0.3, tau0, XK_RT_RAYLEIGH)
    assert_finite(np.array([up, down]), name=f"tau0={tau0}")
    assert_non_negative(np.array([up, down]), name=f"tau0={tau0}")


def test_deterministic_repeatability():
    assert_deterministic(
        lambda: exact_single_scattering_toa_upward(-0.5, MU0_BENCHMARK, 0.3, TAU0_BENCHMARK, XK_RT_RAYLEIGH)
    )
    assert_deterministic(
        lambda: exact_single_scattering_boa_downward(0.5, MU0_BENCHMARK, 0.3, TAU0_BENCHMARK, XK_RT_RAYLEIGH)
    )


# ---------------------------------------------------------------------------
# Normalization negative controls (this task's instruction 7)
# ---------------------------------------------------------------------------


def test_double_omega0_application_gives_materially_different_result():
    """Feeding an already-albedo-scaled array through
    apply_single_scattering_albedo_scaling a SECOND time (a user-level
    mistake T030H's API cannot prevent by construction, since it accepts
    no omega0 at all -- see module docstring) must give a materially
    different, detectable result."""
    xk_rt_correct = XK_RT_RAYLEIGH
    xk_rt_double_scaled = apply_single_scattering_albedo_scaling(xk_rt_correct, OMEGA0_BENCHMARK)
    correct = float(
        exact_single_scattering_boa_downward(0.5, MU0_BENCHMARK, 0.0, TAU0_BENCHMARK, xk_rt_correct)
    )
    double_scaled = float(
        exact_single_scattering_boa_downward(0.5, MU0_BENCHMARK, 0.0, TAU0_BENCHMARK, xk_rt_double_scaled)
    )
    assert abs(double_scaled - correct) / abs(correct) > 0.1  # roughly halved again, clearly detectable


def test_physical_xk_instead_of_xk_rt_gives_materially_different_result():
    """Passing the physical (level-C) xk where xk_rt is expected --
    exactly the confusion this task's instruction 3 warns against --
    must give a materially different, detectable result from the
    correctly-scaled xk_rt."""
    correct = float(
        exact_single_scattering_boa_downward(0.5, MU0_BENCHMARK, 0.0, TAU0_BENCHMARK, XK_RT_RAYLEIGH)
    )
    wrong = float(
        exact_single_scattering_boa_downward(0.5, MU0_BENCHMARK, 0.0, TAU0_BENCHMARK, XK_RAYLEIGH_PHYSICAL)
    )
    assert abs(wrong - correct) / abs(correct) > 0.5  # physical xk is ~2x the RT-scaled array here


def test_accidental_extra_factor_of_two_detectable_against_quadrature():
    dphi = 0.4
    mu = 0.6
    analytic = float(exact_single_scattering_boa_downward(mu, MU0_BENCHMARK, dphi, TAU0_BENCHMARK, XK_RT_RAYLEIGH))
    quad_value, _ = _quad_reference_downward(mu, MU0_BENCHMARK, dphi, TAU0_BENCHMARK, XK_RT_RAYLEIGH)
    assert analytic == pytest.approx(quad_value, abs=1e-9)
    assert analytic != pytest.approx(2.0 * quad_value, rel=1e-6)
    assert analytic != pytest.approx(0.5 * quad_value, rel=1e-6)


def test_accidental_factor_of_pi_detectable_against_quadrature():
    dphi = 0.4
    mu = 0.6
    analytic = float(exact_single_scattering_boa_downward(mu, MU0_BENCHMARK, dphi, TAU0_BENCHMARK, XK_RT_RAYLEIGH))
    quad_value, _ = _quad_reference_downward(mu, MU0_BENCHMARK, dphi, TAU0_BENCHMARK, XK_RT_RAYLEIGH)
    assert analytic != pytest.approx(np.pi * quad_value, rel=1e-6)
    assert analytic != pytest.approx(quad_value / np.pi, rel=1e-6)


def test_sign_reversal_of_mu_gives_materially_different_result():
    """Passing -mu instead of mu (a plausible sign-convention bug) must
    give a materially different result, both because it changes the
    scattering geometry and (for the downward API in particular) would
    even leave the valid mu>0 domain."""
    dphi = 0.4
    mu = 0.6
    correct = float(exact_single_scattering_boa_downward(mu, MU0_BENCHMARK, dphi, TAU0_BENCHMARK, XK_RT_RAYLEIGH))
    with pytest.raises(ValueError):
        exact_single_scattering_boa_downward(-mu, MU0_BENCHMARK, dphi, TAU0_BENCHMARK, XK_RT_RAYLEIGH)
    # For upward, sign-reversing mu also changes mup and the scattering
    # angle, giving a materially different intensity:
    up_correct = float(exact_single_scattering_toa_upward(-mu, MU0_BENCHMARK, dphi, TAU0_BENCHMARK, XK_RT_RAYLEIGH))
    up_wrong_geometry = float(
        exact_single_scattering_toa_upward(-mu, MU0_BENCHMARK, dphi + np.pi, TAU0_BENCHMARK, XK_RT_RAYLEIGH)
    )
    assert abs(up_wrong_geometry - up_correct) / abs(up_correct) > 1e-3


def test_wrong_scattering_angle_geometry_detectable():
    """This project's own scattering-angle sign convention (T030F, D018)
    uses `cos(Theta) = mu*mu0 + sqrt(1-mu^2)*sqrt(1-mu0^2)*cos(dphi)` (a
    `+`, following from this project's own mu-sign convention, D011 --
    see scattering_geometry.py's module docstring). The more common
    textbook alternative (opposite mu-sign convention) uses a `-` there
    instead. Verify the two give materially different cosTheta -- i.e.
    a sign-convention mix-up in the geometry is detectable, not silently
    absorbed -- for a generic, non-degenerate (mu, mu0, dphi)."""
    mu, mu0, dphi = 0.6, MU0_BENCHMARK, 1.0
    correct_cos_theta = float(cos_scattering_angle(mu, mu0, dphi))
    wrong_sign_cos_theta = mu * mu0 - np.sqrt(1 - mu**2) * np.sqrt(1 - mu0**2) * np.cos(dphi)
    assert correct_cos_theta != pytest.approx(wrong_sign_cos_theta, abs=1e-6)

    wrong_p_rt = float(legendre_phase_function(np.clip(wrong_sign_cos_theta, -1.0, 1.0), XK_RT_RAYLEIGH))
    correct_p_rt = float(legendre_phase_function(correct_cos_theta, XK_RT_RAYLEIGH))
    assert wrong_p_rt != pytest.approx(correct_p_rt, rel=1e-6)


# ---------------------------------------------------------------------------
# Surface exclusion (this task's instruction 8): structural check that no
# public function accepts a surface-albedo-shaped parameter.
# ---------------------------------------------------------------------------


def test_no_surface_albedo_parameter_anywhere():
    for func in (exact_single_scattering_toa_upward, exact_single_scattering_boa_downward):
        params = set(inspect.signature(func).parameters)
        forbidden = {"rho", "albedo", "srfa", "surface_albedo"}
        assert not (params & forbidden), (func.__name__, params)


def test_module_defines_no_surface_related_identifiers():
    """AST-based check (not raw text search, which would also flag this
    module's own docstring narrative *describing* the exclusion) that no
    function/variable/parameter name anywhere in the module's actual code
    relates to surface reflection -- only the module docstring may
    mention these words (to document the exclusion), never an actual
    identifier."""
    import ast
    import venus_rt.rt.korkin_single_layer.single_scattering as mod

    tree = ast.parse(inspect.getsource(mod))
    forbidden_substrings = ("lambertian", "srfa", "surface_albedo", "reflect")
    identifiers = set()
    for node in ast.walk(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            identifiers.add(node.name)
        elif isinstance(node, ast.arg):
            identifiers.add(node.arg)
        elif isinstance(node, ast.Name):
            identifiers.add(node.id)

    lowered = {i.lower() for i in identifiers}
    for forbidden in forbidden_substrings:
        matches = [i for i in lowered if forbidden in i]
        assert not matches, (forbidden, matches)
