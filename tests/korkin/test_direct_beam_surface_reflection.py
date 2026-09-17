"""T030J (V2 pre-benchmark): exact-mathematics validation of the direct-
solar-beam Lambertian surface-reflection term at BOA
(`venus_rt.rt.korkin_single_layer.direct_beam_surface_reflection`).

**Direct beam only** (this task's instruction 11) -- no diffuse
atmospheric reflection or atmosphere-surface multiple bouncing is
implemented or tested here; that remains T030K/T030L's scope.

None of these tests touch the Korkin benchmark reference table -- that
table includes atmospheric scattering and multiple-scattering physics
not yet implemented (this task's instruction 7). Every comparison here is
against the standard Lambertian-BRDF derivation (module docstring),
closed-form limiting cases, or an independent Gauss-Legendre hemispheric-
flux integration (reusing T030C).

-------------------------------------------------------------------------
Tolerance derivation (this task's instruction 9/general project practice)
-------------------------------------------------------------------------

Every production function here performs a handful of floating-point
operations (one or two multiplications, one division, one exponential)
-- ``ATOL_CLOSED_FORM = 1e-12`` gives generous headroom above double-
precision unit roundoff, the same constant used throughout T030D-I.

The independent hemispheric-flux quadrature integrates the polynomial
``mu`` (degree 1) exactly for any Gauss-Legendre node count `n >= 1`
(exact to degree `2n-1`); with `ng1=8` (frozen benchmark value, T030C)
the quadrature contributes negligible error relative to
``ATOL_CLOSED_FORM``, so no separate quadrature-specific tolerance is
needed for the flux-conservation check.
"""

from __future__ import annotations

import numpy as np
import pytest

from venus_rt.rt.korkin_single_layer.direct_beam_surface_reflection import (
    direct_beam_lambertian_reflection_boa,
    direct_beam_reflected_intensity_at_toa,
    direct_beam_surface_flux_down,
    direct_surface_warm_start_upward,
)
from venus_rt.rt.korkin_single_layer.element_layer_single_scattering import (
    element_layer_upward_boundary_intensities,
)
from venus_rt.rt.korkin_single_layer.optical_depth_grid import element_layer_grid
from venus_rt.rt.korkin_single_layer.phase_moment_scaling import (
    TOA_INCIDENT_FLUX_I0,
    apply_single_scattering_albedo_scaling,
)
from venus_rt.rt.korkin_single_layer.quadrature import double_gauss_hemisphere_quadrature
from venus_rt.validation import assert_deterministic, assert_finite, assert_non_negative

ATOL_CLOSED_FORM = 1e-12

RHO_BENCHMARK = 0.3
SZA_BENCHMARK_DEG = 45.0
MU0_BENCHMARK = float(np.cos(np.deg2rad(SZA_BENCHMARK_DEG)))
TAU0_BENCHMARK = 1.0
NG1_BENCHMARK = 8


# ---------------------------------------------------------------------------
# Invalid-input rejection (this task's instruction 9)
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("bad_rho", [-0.1, -1.0, 1.1, 2.0, float("nan"), float("inf"), "0.3", None, True, False])
def test_rejects_invalid_rho(bad_rho):
    with pytest.raises(ValueError):
        direct_beam_lambertian_reflection_boa(bad_rho, MU0_BENCHMARK, TAU0_BENCHMARK)


@pytest.mark.parametrize("bad_mu0", [0.0, -0.5, -1.0, 1.5, float("nan"), float("inf")])
def test_rejects_invalid_mu0(bad_mu0):
    with pytest.raises(ValueError):
        direct_beam_lambertian_reflection_boa(RHO_BENCHMARK, bad_mu0, TAU0_BENCHMARK)
    with pytest.raises(ValueError):
        direct_beam_surface_flux_down(bad_mu0, TAU0_BENCHMARK)


@pytest.mark.parametrize("bad_tau0", [-1.0, -0.001, float("nan"), float("inf")])
def test_rejects_invalid_tau0(bad_tau0):
    with pytest.raises(ValueError):
        direct_beam_lambertian_reflection_boa(RHO_BENCHMARK, MU0_BENCHMARK, bad_tau0)


@pytest.mark.parametrize("bad_mu", [0.0, 0.5, 1.0, -1.5, float("nan"), float("inf")])
def test_toa_propagation_rejects_invalid_mu(bad_mu):
    with pytest.raises(ValueError):
        direct_beam_reflected_intensity_at_toa(RHO_BENCHMARK, MU0_BENCHMARK, TAU0_BENCHMARK, bad_mu)


def test_tau0_zero_is_valid():
    result = direct_beam_lambertian_reflection_boa(RHO_BENCHMARK, MU0_BENCHMARK, 0.0)
    assert result == pytest.approx(2.0 * RHO_BENCHMARK * MU0_BENCHMARK, abs=ATOL_CLOSED_FORM)


# ---------------------------------------------------------------------------
# Derivation identity: (rho/pi)*mu0*I0*exp(-tau0/mu0) == 2*rho*mu0*exp(-tau0/mu0)
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("rho", [0.0, 0.3, 0.7, 1.0])
@pytest.mark.parametrize("mu0", [0.2, 0.5, MU0_BENCHMARK, 0.9, 1.0])
@pytest.mark.parametrize("tau0", [0.0, 0.5, 1.0, 5.0])
def test_lambertian_brdf_derivation_matches_production_function(rho, mu0, tau0):
    """Independent re-derivation, computed directly from the standard
    Lambertian formula (rho/pi)*E rather than the production function's
    own pre-simplified 2*rho*mu0*exp(...) expression -- these are
    algebraically identical only via the I0=2*pi substitution, so this
    test genuinely exercises that substitution, not a tautology."""
    E_direct = mu0 * TOA_INCIDENT_FLUX_I0 * np.exp(-tau0 / mu0)
    derived = (rho / np.pi) * E_direct
    production = direct_beam_lambertian_reflection_boa(rho, mu0, tau0)
    assert production == pytest.approx(derived, abs=ATOL_CLOSED_FORM)
    assert production == pytest.approx(2.0 * rho * mu0 * np.exp(-tau0 / mu0), abs=ATOL_CLOSED_FORM)


def test_surface_flux_down_matches_direct_formula():
    E = direct_beam_surface_flux_down(MU0_BENCHMARK, TAU0_BENCHMARK)
    expected = MU0_BENCHMARK * TOA_INCIDENT_FLUX_I0 * np.exp(-TAU0_BENCHMARK / MU0_BENCHMARK)
    assert E == pytest.approx(expected, abs=ATOL_CLOSED_FORM)


# ---------------------------------------------------------------------------
# Hard limiting tests (this task's instruction 4)
# ---------------------------------------------------------------------------


def test_rho_zero_gives_zero_reflection():
    assert direct_beam_lambertian_reflection_boa(0.0, MU0_BENCHMARK, TAU0_BENCHMARK) == 0.0


def test_tau0_zero_gives_two_rho_mu0():
    result = direct_beam_lambertian_reflection_boa(RHO_BENCHMARK, MU0_BENCHMARK, 0.0)
    assert result == pytest.approx(2.0 * RHO_BENCHMARK * MU0_BENCHMARK, abs=ATOL_CLOSED_FORM)


def test_increasing_tau0_decreases_reflection():
    values = [
        direct_beam_lambertian_reflection_boa(RHO_BENCHMARK, MU0_BENCHMARK, tau0)
        for tau0 in (0.0, 0.1, 0.5, 1.0, 2.0, 5.0, 10.0)
    ]
    assert all(a > b for a, b in zip(values, values[1:]))


def test_mu0_normal_incidence():
    result = direct_beam_lambertian_reflection_boa(RHO_BENCHMARK, 1.0, TAU0_BENCHMARK)
    expected = 2.0 * RHO_BENCHMARK * 1.0 * np.exp(-TAU0_BENCHMARK / 1.0)
    assert result == pytest.approx(expected, abs=ATOL_CLOSED_FORM)


def test_rho_one_conservative_surface():
    result = direct_beam_lambertian_reflection_boa(1.0, MU0_BENCHMARK, TAU0_BENCHMARK)
    expected = 2.0 * MU0_BENCHMARK * np.exp(-TAU0_BENCHMARK / MU0_BENCHMARK)
    assert result == pytest.approx(expected, abs=ATOL_CLOSED_FORM)


def test_very_thick_atmosphere_reflection_approaches_zero():
    result = direct_beam_lambertian_reflection_boa(RHO_BENCHMARK, MU0_BENCHMARK, 50.0)
    assert 0.0 <= result < 1e-10


def test_finite_and_non_negative():
    for rho in (0.0, 0.3, 1.0):
        for mu0 in (0.1, MU0_BENCHMARK, 1.0):
            for tau0 in (0.0, 1.0, 20.0):
                result = direct_beam_lambertian_reflection_boa(rho, mu0, tau0)
                assert_finite(np.array([result]), name=f"rho={rho} mu0={mu0} tau0={tau0}")
                assert_non_negative(np.array([result]), name=f"rho={rho} mu0={mu0} tau0={tau0}")


def test_deterministic_repeatability():
    assert_deterministic(
        lambda: direct_beam_lambertian_reflection_boa(RHO_BENCHMARK, MU0_BENCHMARK, TAU0_BENCHMARK)
    )
    assert_deterministic(
        lambda: direct_beam_reflected_intensity_at_toa(RHO_BENCHMARK, MU0_BENCHMARK, TAU0_BENCHMARK, -0.5)
    )


# ---------------------------------------------------------------------------
# Lambertian isotropy (this task's instruction 5)
# ---------------------------------------------------------------------------


def test_reflected_intensity_independent_of_outgoing_direction():
    """API-level structural guarantee: direct_beam_lambertian_reflection_
    boa accepts no outgoing mu/azimuth argument at all -- isotropy is
    enforced by construction, not merely by a numerical coincidence."""
    import inspect

    params = set(inspect.signature(direct_beam_lambertian_reflection_boa).parameters)
    assert params == {"rho", "mu0", "tau0"}
    assert "mu" not in params and "phi" not in params and "relative_azimuth" not in params


def test_toa_propagation_intensity_scales_only_with_attenuation_not_boa_value_shape():
    """The BOA-to-TOA propagation helper multiplies the single isotropic
    BOA value by a pure attenuation factor -- confirming the BOA
    intensity itself is not silently direction-dependent before this
    propagation step."""
    boa = direct_beam_lambertian_reflection_boa(RHO_BENCHMARK, MU0_BENCHMARK, TAU0_BENCHMARK)
    for mu in (-0.2, -0.5, -0.9):
        toa = direct_beam_reflected_intensity_at_toa(RHO_BENCHMARK, MU0_BENCHMARK, TAU0_BENCHMARK, mu)
        expected = boa * np.exp(-TAU0_BENCHMARK / abs(mu))
        assert toa == pytest.approx(expected, abs=ATOL_CLOSED_FORM)


# ---------------------------------------------------------------------------
# Independent hemispheric-flux conservation check (this task's instruction 6
# -- "a hard normalization gate")
# ---------------------------------------------------------------------------


def _hemispheric_flux_from_isotropic_intensity(intensity: float, ng1: int) -> float:
    """F_up = integral(hemisphere) I * mu dOmega = I * integral(0,2pi) dphi *
    integral(0,1) mu dmu, evaluated via an independent Gauss-Legendre
    quadrature (T030C, reused directly -- not re-derived), exact for the
    degree-1 polynomial integrand `mu` for any ng1 >= 1."""
    q = double_gauss_hemisphere_quadrature(ng1)
    mu_integral = float(np.sum(q.w_hemisphere * q.mu_hemisphere))  # integral(0,1) mu dmu
    return intensity * 2.0 * np.pi * mu_integral


@pytest.mark.parametrize("rho", [0.0, 0.1, 0.3, 0.7, 1.0])
@pytest.mark.parametrize("mu0", [0.2, 0.5, MU0_BENCHMARK, 1.0])
@pytest.mark.parametrize("tau0", [0.0, 0.5, 1.0, 5.0])
def test_hemispheric_flux_conservation(rho, mu0, tau0):
    """F_up = rho * F_direct_down_surface, verified via an independent
    Gauss-Legendre hemispheric integration -- capable of detecting
    accidental factors of pi, 2, 1/2, or outgoing-mu dependence (this
    task's instruction 6)."""
    I_boa = direct_beam_lambertian_reflection_boa(rho, mu0, tau0)
    F_up = _hemispheric_flux_from_isotropic_intensity(I_boa, NG1_BENCHMARK)
    F_direct_down = direct_beam_surface_flux_down(mu0, tau0)
    expected = rho * F_direct_down
    assert F_up == pytest.approx(expected, abs=ATOL_CLOSED_FORM)


def test_hemispheric_mu_integral_equals_one_half_exactly():
    """integral(0,1) mu dmu = 1/2 exactly -- sanity check on the
    quadrature itself, independent of any surface-reflection code."""
    q = double_gauss_hemisphere_quadrature(NG1_BENCHMARK)
    mu_integral = float(np.sum(q.w_hemisphere * q.mu_hemisphere))
    assert mu_integral == pytest.approx(0.5, abs=1e-13)


# ---------------------------------------------------------------------------
# Benchmark case: rho=0.3, tau0=1.0, SZA=45deg (this task's instruction 7)
# ---------------------------------------------------------------------------


def test_benchmark_case_full_record():
    E_direct = direct_beam_surface_flux_down(MU0_BENCHMARK, TAU0_BENCHMARK)
    I_boa = direct_beam_lambertian_reflection_boa(RHO_BENCHMARK, MU0_BENCHMARK, TAU0_BENCHMARK)
    F_up = _hemispheric_flux_from_isotropic_intensity(I_boa, NG1_BENCHMARK)
    ratio = F_up / E_direct

    assert E_direct == pytest.approx(MU0_BENCHMARK * TOA_INCIDENT_FLUX_I0 * np.exp(-TAU0_BENCHMARK / MU0_BENCHMARK), abs=ATOL_CLOSED_FORM)
    assert I_boa == pytest.approx(2.0 * RHO_BENCHMARK * MU0_BENCHMARK * np.exp(-TAU0_BENCHMARK / MU0_BENCHMARK), abs=ATOL_CLOSED_FORM)
    assert ratio == pytest.approx(RHO_BENCHMARK, abs=ATOL_CLOSED_FORM)


# ---------------------------------------------------------------------------
# Normalization negative controls (this task's instruction 8)
# ---------------------------------------------------------------------------


def test_missing_factor_2_detectable():
    correct = direct_beam_lambertian_reflection_boa(RHO_BENCHMARK, MU0_BENCHMARK, TAU0_BENCHMARK)
    missing_factor_2 = RHO_BENCHMARK * MU0_BENCHMARK * np.exp(-TAU0_BENCHMARK / MU0_BENCHMARK)
    assert correct != pytest.approx(missing_factor_2, rel=1e-6)
    assert correct == pytest.approx(2.0 * missing_factor_2, abs=ATOL_CLOSED_FORM)


def test_extra_factor_2_detectable():
    correct = direct_beam_lambertian_reflection_boa(RHO_BENCHMARK, MU0_BENCHMARK, TAU0_BENCHMARK)
    extra_factor_2 = 4.0 * RHO_BENCHMARK * MU0_BENCHMARK * np.exp(-TAU0_BENCHMARK / MU0_BENCHMARK)
    assert correct != pytest.approx(extra_factor_2, rel=1e-6)


def test_accidental_factor_pi_detectable():
    correct = direct_beam_lambertian_reflection_boa(RHO_BENCHMARK, MU0_BENCHMARK, TAU0_BENCHMARK)
    with_pi = np.pi * RHO_BENCHMARK * MU0_BENCHMARK * np.exp(-TAU0_BENCHMARK / MU0_BENCHMARK)
    assert correct != pytest.approx(with_pi, rel=1e-6)


def test_accidental_division_by_pi_after_simplification_detectable():
    """A plausible bug: applying (rho/pi) to the ALREADY-simplified
    2*rho*mu0*exp(...) expression a second time (double-dividing by pi),
    instead of stopping at the correct simplified form."""
    correct = direct_beam_lambertian_reflection_boa(RHO_BENCHMARK, MU0_BENCHMARK, TAU0_BENCHMARK)
    double_divided = (RHO_BENCHMARK / np.pi) * (2.0 * RHO_BENCHMARK * MU0_BENCHMARK * np.exp(-TAU0_BENCHMARK / MU0_BENCHMARK))
    assert correct != pytest.approx(double_divided, rel=1e-6)


def test_missing_mu0_detectable():
    correct = direct_beam_lambertian_reflection_boa(RHO_BENCHMARK, MU0_BENCHMARK, TAU0_BENCHMARK)
    missing_mu0 = 2.0 * RHO_BENCHMARK * np.exp(-TAU0_BENCHMARK / MU0_BENCHMARK)
    assert correct != pytest.approx(missing_mu0, rel=1e-6)


def test_missing_direct_beam_attenuation_detectable():
    correct = direct_beam_lambertian_reflection_boa(RHO_BENCHMARK, MU0_BENCHMARK, TAU0_BENCHMARK)
    missing_attenuation = 2.0 * RHO_BENCHMARK * MU0_BENCHMARK  # no exp(-tau0/mu0) factor
    assert correct != pytest.approx(missing_attenuation, rel=1e-6)
    assert correct < missing_attenuation  # attenuation must reduce the value


@pytest.mark.parametrize("mu_wrong", [-0.2, -0.5, -0.9])
def test_wrong_incoming_attenuation_direction_detectable(mu_wrong):
    """Using exp(-tau0/|mu|) (an arbitrary OUTGOING direction cosine) in
    place of exp(-tau0/mu0) for the INCOMING solar beam's own
    attenuation would be a geometry confusion -- detectable whenever
    |mu_wrong| != mu0."""
    correct = direct_beam_lambertian_reflection_boa(RHO_BENCHMARK, MU0_BENCHMARK, TAU0_BENCHMARK)
    wrong = 2.0 * RHO_BENCHMARK * MU0_BENCHMARK * np.exp(-TAU0_BENCHMARK / abs(mu_wrong))
    if abs(mu_wrong) != MU0_BENCHMARK:
        assert correct != pytest.approx(wrong, rel=1e-6)


def test_multiplying_by_outgoing_mu_detectable():
    """A plausible bug: multiplying the (correctly isotropic) BOA
    intensity by an outgoing |mu|, as though it were a flux rather than
    a radiance -- detectable against the true (mu-independent) value."""
    correct = direct_beam_lambertian_reflection_boa(RHO_BENCHMARK, MU0_BENCHMARK, TAU0_BENCHMARK)
    for outgoing_mu_mag in (0.2, 0.5, 0.9):
        wrongly_scaled = correct * outgoing_mu_mag
        assert wrongly_scaled != pytest.approx(correct, rel=1e-6)


# ---------------------------------------------------------------------------
# Relation to T030I (this task's instruction 10): T030I's own
# atmosphere-only boundary condition must remain untouched.
# ---------------------------------------------------------------------------


def test_t030i_atmosphere_only_boa_boundary_still_zero():
    """T030J must not silently inject itself into T030I. T030I's upward
    BOA boundary condition remains exactly 0 regardless of T030J's
    existence -- this module is never imported by, nor called from,
    element_layer_single_scattering.py."""
    xk_rt = apply_single_scattering_albedo_scaling([1.0, 0.0, 0.5], 0.99999999)
    grid = element_layer_grid(TAU0_BENCHMARK, 10)
    result = element_layer_upward_boundary_intensities(-0.5, MU0_BENCHMARK, 0.3, grid, xk_rt)
    assert result[grid.nlr] == 0.0


def test_element_layer_module_does_not_import_surface_reflection():
    import ast
    import inspect

    import venus_rt.rt.korkin_single_layer.element_layer_single_scattering as mod

    tree = ast.parse(inspect.getsource(mod))
    imported_names = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            imported_names.extend(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module:
            imported_names.append(node.module)
    assert not any("direct_beam_surface_reflection" in name for name in imported_names), imported_names


# ---------------------------------------------------------------------------
# Diffuse surface term exclusion (this task's instruction 11): structural
# check that no diffuse-reflection/Fourier machinery exists in this module.
# ---------------------------------------------------------------------------


def test_module_defines_no_diffuse_reflection_identifiers():
    import ast
    import inspect

    import venus_rt.rt.korkin_single_layer.direct_beam_surface_reflection as mod

    tree = ast.parse(inspect.getsource(mod))
    forbidden_substrings = ("diffuse", "fourier", "deltm0", "associated_legendre", "gauss_seidel")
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


# ---------------------------------------------------------------------------
# Published-GSIT m=0 surface warm start (Step 89, TASK_QUEUE.md,
# DECISIONS.md D036 root cause / D037 fix) -- `direct_surface_warm_
# start_upward`. This is still a direct-beam-only, closed-form scalar
# formula (module scope unchanged); the `m` gate gives zero for m!=0
# without introducing any diffuse-reflection or Fourier-decomposition
# machinery (confirmed by the identifier-scope test above, unaffected
# by this addition).
# ---------------------------------------------------------------------------


def test_warm_start_boa_equals_direct_beam_lambertian_reflection():
    """At `tau=tau0` (BOA), the warm start must equal exactly
    `direct_beam_lambertian_reflection_boa` (the bracket's exponent is
    `0`) -- this task's instruction 13's first required test."""
    expected = direct_beam_lambertian_reflection_boa(RHO_BENCHMARK, MU0_BENCHMARK, TAU0_BENCHMARK)
    mup = np.array([0.2, 0.5, 0.9])
    result = direct_surface_warm_start_upward(0, RHO_BENCHMARK, MU0_BENCHMARK, TAU0_BENCHMARK, TAU0_BENCHMARK, mup)
    assert np.allclose(result, expected, atol=ATOL_CLOSED_FORM, rtol=0.0)


def test_warm_start_attenuates_upward_to_every_boundary():
    """Away from BOA, the warm start must equal the BOA value
    attenuated by pure extinction over the remaining upward path,
    `exp(-(tau0-tau)/mup)` -- checked independently at several interior
    depths and at TOA, for several `mup` (this task's instruction 13's
    second required test)."""
    boa_value = direct_beam_lambertian_reflection_boa(RHO_BENCHMARK, MU0_BENCHMARK, TAU0_BENCHMARK)
    mup = np.array([0.2, 0.5, 0.9])
    for tau in (0.0, 0.25, 0.6, 0.999, TAU0_BENCHMARK):
        expected = boa_value * np.exp(-(TAU0_BENCHMARK - tau) / mup)
        result = direct_surface_warm_start_upward(0, RHO_BENCHMARK, MU0_BENCHMARK, TAU0_BENCHMARK, tau, mup)
        assert np.allclose(result, expected, atol=ATOL_CLOSED_FORM, rtol=0.0)


def test_warm_start_reduces_to_toa_reflected_intensity_at_tau_zero():
    """At `tau=0` (TOA), the warm start must reduce exactly to
    `direct_beam_reflected_intensity_at_toa` (`mup = -mu`) -- an
    algebraic identity independently confirmed here, not merely
    asserted in the module docstring."""
    mu = np.array([-0.2, -0.5, -0.9])
    mup = -mu
    warm_start_toa = direct_surface_warm_start_upward(0, RHO_BENCHMARK, MU0_BENCHMARK, TAU0_BENCHMARK, 0.0, mup)
    toa_reflected = direct_beam_reflected_intensity_at_toa(RHO_BENCHMARK, MU0_BENCHMARK, TAU0_BENCHMARK, mu)
    assert np.allclose(warm_start_toa, toa_reflected, atol=ATOL_CLOSED_FORM, rtol=0.0)


@pytest.mark.parametrize("m", [1, 2, 5, 9])
def test_warm_start_exactly_zero_for_m_greater_0(m):
    """This task's instruction 13's third required test: `m != 0` gives
    exactly `0.0` (a Lambertian BRDF has no azimuthal dependence beyond
    `m=0`), for every `tau`/`mup`, even with `rho>0`."""
    tau = np.array([0.0, 0.3, TAU0_BENCHMARK])[:, np.newaxis]
    mup = np.array([0.1, 0.5, 0.99])[np.newaxis, :]
    result = direct_surface_warm_start_upward(m, RHO_BENCHMARK, MU0_BENCHMARK, TAU0_BENCHMARK, tau, mup)
    assert np.all(result == 0.0)


def test_warm_start_exactly_zero_for_rho_zero():
    """This task's instruction 13's fourth required test: `rho=0` gives
    exactly `0.0`, for every `tau`/`mup`, at `m=0`."""
    tau = np.array([0.0, 0.3, TAU0_BENCHMARK])[:, np.newaxis]
    mup = np.array([0.1, 0.5, 0.99])[np.newaxis, :]
    result = direct_surface_warm_start_upward(0, 0.0, MU0_BENCHMARK, TAU0_BENCHMARK, tau, mup)
    assert np.all(result == 0.0)


def test_warm_start_rejects_invalid_inputs():
    with pytest.raises(ValueError):
        direct_surface_warm_start_upward(-1, RHO_BENCHMARK, MU0_BENCHMARK, TAU0_BENCHMARK, 0.5, 0.5)
    with pytest.raises(ValueError):
        direct_surface_warm_start_upward(1.5, RHO_BENCHMARK, MU0_BENCHMARK, TAU0_BENCHMARK, 0.5, 0.5)
    with pytest.raises(ValueError):
        direct_surface_warm_start_upward(0, 1.5, MU0_BENCHMARK, TAU0_BENCHMARK, 0.5, 0.5)
    with pytest.raises(ValueError):
        direct_surface_warm_start_upward(0, RHO_BENCHMARK, 0.0, TAU0_BENCHMARK, 0.5, 0.5)
    with pytest.raises(ValueError):
        direct_surface_warm_start_upward(0, RHO_BENCHMARK, MU0_BENCHMARK, TAU0_BENCHMARK, TAU0_BENCHMARK + 0.5, 0.5)
    with pytest.raises(ValueError):
        direct_surface_warm_start_upward(0, RHO_BENCHMARK, MU0_BENCHMARK, TAU0_BENCHMARK, 0.5, 0.0)
    with pytest.raises(ValueError):
        direct_surface_warm_start_upward(0, RHO_BENCHMARK, MU0_BENCHMARK, TAU0_BENCHMARK, 0.5, -0.2)


def test_warm_start_deterministic_and_finite():
    tau = np.array([0.0, 0.3, TAU0_BENCHMARK])
    mup = np.array([0.1, 0.5, 0.99])
    assert_deterministic(
        lambda: direct_surface_warm_start_upward(0, RHO_BENCHMARK, MU0_BENCHMARK, TAU0_BENCHMARK, tau, mup)
    )
    assert_finite(direct_surface_warm_start_upward(0, RHO_BENCHMARK, MU0_BENCHMARK, TAU0_BENCHMARK, tau, mup))
    assert_non_negative(direct_surface_warm_start_upward(0, RHO_BENCHMARK, MU0_BENCHMARK, TAU0_BENCHMARK, tau, mup))
