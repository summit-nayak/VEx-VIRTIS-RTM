"""T030I (V2 pre-benchmark): exact-mathematics validation of the
atmosphere-only element-layer single-scattering boundary recurrence
(`venus_rt.rt.korkin_single_layer.element_layer_single_scattering`).

**IMPORTANT SCIENTIFIC CLARIFICATION** (this task's own instruction,
DECISIONS.md D022 -- supersedes T030B/D012's original "convergence to
T030H" framing): for a homogeneous atmosphere, splitting T030H's exact
single-scattering integral into a sum over any element-layer partition is
an *exact* algebraic identity, not an approximation. There is no
discretisation truncation error to converge away at any `nlr`. The
correct validation target -- exercised throughout this module -- is
**element-partition invariance / exact agreement with T030H**, not a
Richardson convergence order. `richardson_observed_order` is deliberately
NOT used here.

None of these tests touch the Korkin benchmark reference table -- every
comparison is against T030H's already-validated exact closed form
(`exact_single_scattering_boa_downward`/`_toa_upward`, D021), an
independent `scipy.integrate.quad` reference, or exact structural/
boundary-condition identities.

-------------------------------------------------------------------------
Tolerance derivation (this task's instruction 9 -- "do not loosen
tolerances based on final benchmark results")
-------------------------------------------------------------------------

Each element-layer step performs O(1) floating-point operations (one
T030H closed-form evaluation, one multiplication, one exponential, one
addition); accumulating `nlr` such steps gives a standard recursive-
summation error bound of `O(nlr * eps)` (Higham, same reasoning as
T030C/D/E's tolerance derivations). Tolerance used throughout:
`tol(nlr) = C * nlr * eps`, `C = 50` (larger than the `C=20-30` used for
plain summation elsewhere, since each "term" here is itself a T030H
closed-form evaluation carrying its own few-ULP error, not a single
floating-point value) -- derived a priori, not fitted to any observed
run; the actual observed errors (recorded in the T030I validation
artifact) are used only as a sanity check that real headroom exists.
"""

from __future__ import annotations

import numpy as np
import pytest
from scipy import integrate

from venus_rt.rt.korkin_single_layer.element_layer_single_scattering import (
    element_layer_downward_boundary_intensities,
    element_layer_upward_boundary_intensities,
)
from venus_rt.rt.korkin_single_layer.optical_depth_grid import ElementLayerGrid, element_layer_grid
from venus_rt.rt.korkin_single_layer.phase_function import legendre_phase_function
from venus_rt.rt.korkin_single_layer.phase_moment_scaling import (
    apply_single_scattering_albedo_scaling,
)
from venus_rt.rt.korkin_single_layer.scattering_geometry import cos_scattering_angle
from venus_rt.rt.korkin_single_layer.single_scattering import (
    exact_single_scattering_boa_downward,
    exact_single_scattering_toa_upward,
)
from venus_rt.validation import assert_deterministic, assert_finite, assert_non_negative

EPS = float(np.finfo(float).eps)
SAFETY_CONSTANT = 50.0

# Frozen benchmark values.
XK_RAYLEIGH_PHYSICAL = [1.0, 0.0, 0.5]
OMEGA0_BENCHMARK = 0.99999999
XK_RT_RAYLEIGH = apply_single_scattering_albedo_scaling(XK_RAYLEIGH_PHYSICAL, OMEGA0_BENCHMARK)
SZA_BENCHMARK_DEG = 45.0
MU0_BENCHMARK = float(np.cos(np.deg2rad(SZA_BENCHMARK_DEG)))
VIEW_MU_MAGNITUDES = [0.2, 0.3, 0.4, 0.5, 0.6, 0.7, 0.8, 0.9]
RELATIVE_AZIMUTH_DEG = [0.0, 45.0, 90.0, 135.0, 180.0]
TAU0_BENCHMARK = 1.0
NLR_VALUES = [1, 2, 5, 10, 100, 1000]


def _endpoint_tolerance(nlr: int) -> float:
    return SAFETY_CONSTANT * nlr * EPS


# ---------------------------------------------------------------------------
# Invalid-input rejection
# ---------------------------------------------------------------------------


def test_rejects_non_grid_argument():
    with pytest.raises(ValueError):
        element_layer_downward_boundary_intensities(0.5, MU0_BENCHMARK, 0.0, "not a grid", XK_RT_RAYLEIGH)
    with pytest.raises(ValueError):
        element_layer_upward_boundary_intensities(-0.5, MU0_BENCHMARK, 0.0, None, XK_RT_RAYLEIGH)


def test_downward_rejects_invalid_mu():
    grid = element_layer_grid(TAU0_BENCHMARK, 10)
    for bad_mu in (0.0, -0.5, -1.0, 1.5):
        with pytest.raises(ValueError):
            element_layer_downward_boundary_intensities(bad_mu, MU0_BENCHMARK, 0.0, grid, XK_RT_RAYLEIGH)


def test_upward_rejects_invalid_mu():
    grid = element_layer_grid(TAU0_BENCHMARK, 10)
    for bad_mu in (0.0, 0.5, 1.0, -1.5):
        with pytest.raises(ValueError):
            element_layer_upward_boundary_intensities(bad_mu, MU0_BENCHMARK, 0.0, grid, XK_RT_RAYLEIGH)


def test_rejects_invalid_mu0():
    grid = element_layer_grid(TAU0_BENCHMARK, 10)
    for bad_mu0 in (0.0, -0.5, 1.5):
        with pytest.raises(ValueError):
            element_layer_downward_boundary_intensities(0.5, bad_mu0, 0.0, grid, XK_RT_RAYLEIGH)
        with pytest.raises(ValueError):
            element_layer_upward_boundary_intensities(-0.5, bad_mu0, 0.0, grid, XK_RT_RAYLEIGH)


def test_rejects_non_finite_azimuth():
    grid = element_layer_grid(TAU0_BENCHMARK, 10)
    with pytest.raises(ValueError):
        element_layer_downward_boundary_intensities(0.5, MU0_BENCHMARK, float("nan"), grid, XK_RT_RAYLEIGH)


# ---------------------------------------------------------------------------
# Boundary conditions / structural identities (this task's instruction 2)
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("nlr", NLR_VALUES)
def test_downward_toa_boundary_exactly_zero(nlr):
    grid = element_layer_grid(TAU0_BENCHMARK, nlr)
    result = element_layer_downward_boundary_intensities(0.5, MU0_BENCHMARK, 0.3, grid, XK_RT_RAYLEIGH)
    assert result.shape == (nlr + 1,)
    assert result[0] == 0.0


@pytest.mark.parametrize("nlr", NLR_VALUES)
def test_upward_boa_boundary_exactly_zero(nlr):
    """No surface term (this task's instruction 4/10: 'accidental
    surface term' negative control)."""
    grid = element_layer_grid(TAU0_BENCHMARK, nlr)
    result = element_layer_upward_boundary_intensities(-0.5, MU0_BENCHMARK, 0.3, grid, XK_RT_RAYLEIGH)
    assert result.shape == (nlr + 1,)
    assert result[nlr] == 0.0


def test_index_ordering_matches_grid_tau_boundaries():
    """Off-by-one indexing negative control (instruction 10): result
    length and endpoint indices must exactly match grid.tau_boundaries."""
    nlr = 17
    grid = element_layer_grid(TAU0_BENCHMARK, nlr)
    down = element_layer_downward_boundary_intensities(0.5, MU0_BENCHMARK, 0.3, grid, XK_RT_RAYLEIGH)
    up = element_layer_upward_boundary_intensities(-0.5, MU0_BENCHMARK, 0.3, grid, XK_RT_RAYLEIGH)
    assert down.shape[0] == grid.tau_boundaries.shape[0] == nlr + 1
    assert up.shape[0] == grid.tau_boundaries.shape[0] == nlr + 1
    assert down[0] == 0.0  # index 0 = TOA
    assert up[nlr] == 0.0  # index nlr = BOA


# ---------------------------------------------------------------------------
# nlr=1 direct agreement with T030H (this task's instruction 5, "especially important")
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("mu_mag", VIEW_MU_MAGNITUDES)
@pytest.mark.parametrize("az_deg", RELATIVE_AZIMUTH_DEG)
def test_nlr1_downward_matches_t030h_exactly(mu_mag, az_deg):
    dphi = np.deg2rad(az_deg)
    grid = element_layer_grid(TAU0_BENCHMARK, 1)
    result = element_layer_downward_boundary_intensities(mu_mag, MU0_BENCHMARK, dphi, grid, XK_RT_RAYLEIGH)
    exact = float(exact_single_scattering_boa_downward(mu_mag, MU0_BENCHMARK, dphi, TAU0_BENCHMARK, XK_RT_RAYLEIGH))
    assert float(result[1]) == pytest.approx(exact, abs=_endpoint_tolerance(1))


@pytest.mark.parametrize("mu_mag", VIEW_MU_MAGNITUDES)
@pytest.mark.parametrize("az_deg", RELATIVE_AZIMUTH_DEG)
def test_nlr1_upward_matches_t030h_exactly(mu_mag, az_deg):
    dphi = np.deg2rad(az_deg)
    grid = element_layer_grid(TAU0_BENCHMARK, 1)
    result = element_layer_upward_boundary_intensities(-mu_mag, MU0_BENCHMARK, dphi, grid, XK_RT_RAYLEIGH)
    exact = float(exact_single_scattering_toa_upward(-mu_mag, MU0_BENCHMARK, dphi, TAU0_BENCHMARK, XK_RT_RAYLEIGH))
    assert float(result[0]) == pytest.approx(exact, abs=_endpoint_tolerance(1))


# ---------------------------------------------------------------------------
# Full benchmark-geometry endpoint agreement across nlr (this task's instruction 5)
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("nlr", NLR_VALUES)
@pytest.mark.parametrize("mu_mag", VIEW_MU_MAGNITUDES)
@pytest.mark.parametrize("az_deg", RELATIVE_AZIMUTH_DEG)
def test_downward_boa_matches_t030h(nlr, mu_mag, az_deg):
    dphi = np.deg2rad(az_deg)
    grid = element_layer_grid(TAU0_BENCHMARK, nlr)
    result = element_layer_downward_boundary_intensities(mu_mag, MU0_BENCHMARK, dphi, grid, XK_RT_RAYLEIGH)
    exact = float(exact_single_scattering_boa_downward(mu_mag, MU0_BENCHMARK, dphi, TAU0_BENCHMARK, XK_RT_RAYLEIGH))
    tol = _endpoint_tolerance(nlr)
    assert float(result[nlr]) == pytest.approx(exact, abs=tol), (nlr, mu_mag, az_deg)


@pytest.mark.parametrize("nlr", NLR_VALUES)
@pytest.mark.parametrize("mu_mag", VIEW_MU_MAGNITUDES)
@pytest.mark.parametrize("az_deg", RELATIVE_AZIMUTH_DEG)
def test_upward_toa_matches_t030h(nlr, mu_mag, az_deg):
    dphi = np.deg2rad(az_deg)
    grid = element_layer_grid(TAU0_BENCHMARK, nlr)
    result = element_layer_upward_boundary_intensities(-mu_mag, MU0_BENCHMARK, dphi, grid, XK_RT_RAYLEIGH)
    exact = float(exact_single_scattering_toa_upward(-mu_mag, MU0_BENCHMARK, dphi, TAU0_BENCHMARK, XK_RT_RAYLEIGH))
    tol = _endpoint_tolerance(nlr)
    assert float(result[0]) == pytest.approx(exact, abs=tol), (nlr, mu_mag, az_deg)


@pytest.mark.parametrize("tau0", [0.01, 0.5, 1.0, 3.0, 10.0])
@pytest.mark.parametrize("nlr", [1, 10, 100])
def test_endpoint_matches_t030h_across_tau0(tau0, nlr):
    mu, dphi = 0.5, 0.3
    grid = element_layer_grid(tau0, nlr)
    down = element_layer_downward_boundary_intensities(mu, MU0_BENCHMARK, dphi, grid, XK_RT_RAYLEIGH)
    exact_down = float(exact_single_scattering_boa_downward(mu, MU0_BENCHMARK, dphi, tau0, XK_RT_RAYLEIGH))
    assert float(down[nlr]) == pytest.approx(exact_down, abs=_endpoint_tolerance(nlr))

    up = element_layer_upward_boundary_intensities(-mu, MU0_BENCHMARK, dphi, grid, XK_RT_RAYLEIGH)
    exact_up = float(exact_single_scattering_toa_upward(-mu, MU0_BENCHMARK, dphi, tau0, XK_RT_RAYLEIGH))
    assert float(up[0]) == pytest.approx(exact_up, abs=_endpoint_tolerance(nlr))


def test_endpoint_matches_t030h_at_mu_equals_mu0():
    nlr = 100
    grid = element_layer_grid(TAU0_BENCHMARK, nlr)
    down = element_layer_downward_boundary_intensities(MU0_BENCHMARK, MU0_BENCHMARK, 0.2, grid, XK_RT_RAYLEIGH)
    exact = float(exact_single_scattering_boa_downward(MU0_BENCHMARK, MU0_BENCHMARK, 0.2, TAU0_BENCHMARK, XK_RT_RAYLEIGH))
    assert float(down[nlr]) == pytest.approx(exact, abs=_endpoint_tolerance(nlr))


# ---------------------------------------------------------------------------
# Partition-invariance study (this task's instruction 6): NOT a Richardson
# convergence-order claim -- differences must be consistent with pure
# floating-point accumulation, not a positive-power-of-1/nlr truncation error.
# ---------------------------------------------------------------------------


def test_partition_invariance_matrix_downward():
    mu, dphi = 0.4, 1.1
    exact = float(exact_single_scattering_boa_downward(mu, MU0_BENCHMARK, dphi, TAU0_BENCHMARK, XK_RT_RAYLEIGH))
    errors = []
    for nlr in NLR_VALUES:
        grid = element_layer_grid(TAU0_BENCHMARK, nlr)
        result = element_layer_downward_boundary_intensities(mu, MU0_BENCHMARK, dphi, grid, XK_RT_RAYLEIGH)
        err = abs(float(result[nlr]) - exact)
        errors.append(err)
        assert err <= _endpoint_tolerance(nlr), (nlr, err)
    # The O(nlr*eps) bound means errors should NOT grow faster than
    # roughly linearly with nlr; in particular the nlr=1000 error must
    # not be many orders of magnitude larger than the nlr=1 error scaled
    # by 1000 -- a genuine truncation error (e.g. O(1/nlr) mistakenly
    # present) would instead SHRINK with nlr, the opposite signature.
    assert errors[-1] <= 2000 * EPS * NLR_VALUES[-1]


def test_partition_invariance_does_not_shrink_like_a_truncation_error():
    """A genuine O(1/nlr) or O(1/nlr^2) discretisation truncation error
    would produce errors that SHRINK by orders of magnitude as nlr grows
    from 1 to 1000. Confirm this does NOT happen here -- i.e. confirm the
    absence of a truncation error, not merely its smallness (this task's
    instruction 6: 'determine empirically... whether differences are only
    accumulated floating-point effects')."""
    mu, dphi = 0.4, 1.1
    exact = float(exact_single_scattering_boa_downward(mu, MU0_BENCHMARK, dphi, TAU0_BENCHMARK, XK_RT_RAYLEIGH))
    err_nlr1 = abs(
        float(element_layer_downward_boundary_intensities(mu, MU0_BENCHMARK, dphi, element_layer_grid(TAU0_BENCHMARK, 1), XK_RT_RAYLEIGH)[1])
        - exact
    )
    err_nlr1000 = abs(
        float(element_layer_downward_boundary_intensities(mu, MU0_BENCHMARK, dphi, element_layer_grid(TAU0_BENCHMARK, 1000), XK_RT_RAYLEIGH)[1000])
        - exact
    )
    # nlr=1 error is exactly 0 (direct T030H call, no accumulation at all);
    # if a genuine truncation error existed it would be LARGE at nlr=1 and
    # shrink toward 0 at nlr=1000 -- the opposite of what floating-point
    # accumulation produces (small, growing-with-nlr roundoff).
    assert err_nlr1 == 0.0
    assert err_nlr1000 < 1e-11  # still tiny, consistent with roundoff only, not a shrinking-from-large truncation term


# ---------------------------------------------------------------------------
# Intermediate-boundary validation (this task's instruction 7): NOT just
# TOA/BOA endpoints. Two independent references: (a) T030H's own closed
# form generalised to a partial path, (b) scipy.integrate.quad on the raw
# formal integral.
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("j_fraction", [0.1, 0.25, 0.5, 0.75, 0.9])
def test_intermediate_downward_boundary_matches_t030h_partial_path(j_fraction):
    """I_down(tau_j, mu) must equal T030H's own downward closed form with
    tau0 replaced by tau_j directly (no extra prefactor -- downward
    accumulation always starts fresh from a zero TOA boundary)."""
    nlr = 100
    mu, dphi = 0.6, 0.5
    grid = element_layer_grid(TAU0_BENCHMARK, nlr)
    j = int(round(j_fraction * nlr))
    if j == 0:
        pytest.skip("degenerate TOA index, covered by the TOA boundary test")
    result = element_layer_downward_boundary_intensities(mu, MU0_BENCHMARK, dphi, grid, XK_RT_RAYLEIGH)
    tau_j = float(grid.tau_boundaries[j])
    reference = float(exact_single_scattering_boa_downward(mu, MU0_BENCHMARK, dphi, tau_j, XK_RT_RAYLEIGH))
    assert float(result[j]) == pytest.approx(reference, abs=_endpoint_tolerance(j))


@pytest.mark.parametrize("j_fraction", [0.1, 0.25, 0.5, 0.75, 0.9])
def test_intermediate_upward_boundary_matches_t030h_partial_path(j_fraction):
    """I_up(tau_j, mu) must equal exp(-tau_j/mu0) * T030H's own upward
    closed form with tau0 replaced by (tau0 - tau_j) -- the sub-
    atmosphere [tau_j, tau0] with the direct beam carrying its
    already-accumulated head-start attenuation down to tau_j."""
    nlr = 100
    mu, dphi = 0.6, 0.5
    grid = element_layer_grid(TAU0_BENCHMARK, nlr)
    j = int(round(j_fraction * nlr))
    if j == nlr:
        pytest.skip("degenerate BOA index, covered by the BOA boundary test")
    result = element_layer_upward_boundary_intensities(-mu, MU0_BENCHMARK, dphi, grid, XK_RT_RAYLEIGH)
    tau_j = float(grid.tau_boundaries[j])
    sub_tau0 = TAU0_BENCHMARK - tau_j
    reference = np.exp(-tau_j / MU0_BENCHMARK) * float(
        exact_single_scattering_toa_upward(-mu, MU0_BENCHMARK, dphi, sub_tau0, XK_RT_RAYLEIGH)
    )
    assert float(result[j]) == pytest.approx(reference, abs=_endpoint_tolerance(nlr - j))


@pytest.mark.parametrize("j_fraction", [0.3, 0.6])
def test_intermediate_downward_boundary_matches_independent_quadrature(j_fraction):
    """A wholly independent reference (scipy.integrate.quad on the raw
    formal integral, never calling any T030H/T030I production code) for
    a subset of interior points -- the strongest possible check against
    indexing/accumulation bugs (this task's instruction 7)."""
    nlr = 50
    mu, dphi = 0.5, 0.7
    grid = element_layer_grid(TAU0_BENCHMARK, nlr)
    j = int(round(j_fraction * nlr))
    result = element_layer_downward_boundary_intensities(mu, MU0_BENCHMARK, dphi, grid, XK_RT_RAYLEIGH)
    tau_j = float(grid.tau_boundaries[j])

    p_rt = float(legendre_phase_function(cos_scattering_angle(mu, MU0_BENCHMARK, dphi), XK_RT_RAYLEIGH))

    def integrand(t):
        return p_rt * np.exp(-t / MU0_BENCHMARK) * np.exp(-(tau_j - t) / mu) / mu

    quad_value, quad_err = integrate.quad(integrand, 0.0, tau_j, epsabs=1e-13, epsrel=1e-12)
    tol = max(1e-10, 30.0 * quad_err) + _endpoint_tolerance(j)
    assert float(result[j]) == pytest.approx(quad_value, abs=tol)


@pytest.mark.parametrize("j_fraction", [0.3, 0.6])
def test_intermediate_upward_boundary_matches_independent_quadrature(j_fraction):
    nlr = 50
    mu, dphi = 0.5, 0.7
    grid = element_layer_grid(TAU0_BENCHMARK, nlr)
    j = int(round(j_fraction * nlr))
    result = element_layer_upward_boundary_intensities(-mu, MU0_BENCHMARK, dphi, grid, XK_RT_RAYLEIGH)
    tau_j = float(grid.tau_boundaries[j])

    p_rt = float(legendre_phase_function(cos_scattering_angle(-mu, MU0_BENCHMARK, dphi), XK_RT_RAYLEIGH))

    def integrand(t):
        return p_rt * np.exp(-t / MU0_BENCHMARK) * np.exp(-(t - tau_j) / mu) / mu

    quad_value, quad_err = integrate.quad(integrand, tau_j, TAU0_BENCHMARK, epsabs=1e-13, epsrel=1e-12)
    tol = max(1e-10, 30.0 * quad_err) + _endpoint_tolerance(nlr - j)
    assert float(result[j]) == pytest.approx(quad_value, abs=tol)


# ---------------------------------------------------------------------------
# Direct-beam depth factor negative control (this task's instruction 8 --
# "high priority")
# ---------------------------------------------------------------------------


def _wrong_downward_ignoring_depth(mu, mu0, dphi, grid, xk_rt):
    """Deliberately WRONG recurrence: omits the exp(-tau_a/mu0) prefactor,
    i.e. treats every layer as though it begins at TOA. Used ONLY to
    demonstrate this bug is detectable, never as a validation reference."""
    current = 0.0
    for i in range(grid.nlr):
        delta_tau = float(grid.layer_thickness[i])
        layer_source = exact_single_scattering_boa_downward(mu, mu0, dphi, delta_tau, xk_rt)  # BUG: no exp(-tau_a/mu0)
        current = current * np.exp(-delta_tau / mu) + layer_source
    return current


def test_missing_direct_beam_depth_factor_is_detectable_for_nlr_greater_than_one():
    """The bug is mathematically invisible at nlr=1 (tau_a=0 for the
    single layer regardless), which is exactly why this task's
    instruction 5 flags nlr=1 as 'especially important' as a baseline --
    but must be clearly detectable for nlr>1."""
    mu, dphi = 0.5, 0.3
    grid1 = element_layer_grid(TAU0_BENCHMARK, 1)
    correct1 = float(element_layer_downward_boundary_intensities(mu, MU0_BENCHMARK, dphi, grid1, XK_RT_RAYLEIGH)[1])
    wrong1 = _wrong_downward_ignoring_depth(mu, MU0_BENCHMARK, dphi, grid1, XK_RT_RAYLEIGH)
    assert wrong1 == pytest.approx(correct1, abs=1e-12)  # bug invisible at nlr=1, confirming the test's own premise

    grid10 = element_layer_grid(TAU0_BENCHMARK, 10)
    correct10 = float(element_layer_downward_boundary_intensities(mu, MU0_BENCHMARK, dphi, grid10, XK_RT_RAYLEIGH)[10])
    wrong10 = _wrong_downward_ignoring_depth(mu, MU0_BENCHMARK, dphi, grid10, XK_RT_RAYLEIGH)
    assert abs(wrong10 - correct10) / abs(correct10) > 0.05  # clearly detectable


# ---------------------------------------------------------------------------
# Numerical stability stress tests (this task's instruction 9)
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("eps", [1e-3, 1e-6, 1e-9, 1e-12, 1e-15])
def test_downward_stable_near_mu0(eps):
    nlr = 20
    mu = MU0_BENCHMARK * (1.0 + eps)
    if not (0.0 < mu <= 1.0):
        pytest.skip("perturbed mu left the valid domain")
    grid = element_layer_grid(TAU0_BENCHMARK, nlr)
    result = element_layer_downward_boundary_intensities(mu, MU0_BENCHMARK, 0.6, grid, XK_RT_RAYLEIGH)
    exact = float(exact_single_scattering_boa_downward(mu, MU0_BENCHMARK, 0.6, TAU0_BENCHMARK, XK_RT_RAYLEIGH))
    assert float(result[nlr]) == pytest.approx(exact, abs=_endpoint_tolerance(nlr))
    assert_finite(result, name=f"downward near mu0, eps={eps}")


@pytest.mark.parametrize("tau0", [1e-6, 1e-3, 0.5, 1.0, 5.0, 20.0])
@pytest.mark.parametrize("nlr", [1, 10, 100])
def test_finite_and_non_negative_across_tau0_and_nlr(tau0, nlr):
    grid = element_layer_grid(tau0, nlr)
    down = element_layer_downward_boundary_intensities(
        np.array(VIEW_MU_MAGNITUDES), MU0_BENCHMARK, 0.4, grid, XK_RT_RAYLEIGH
    )
    up = element_layer_upward_boundary_intensities(
        -np.array(VIEW_MU_MAGNITUDES), MU0_BENCHMARK, 0.4, grid, XK_RT_RAYLEIGH
    )
    assert_finite(down, name=f"downward tau0={tau0} nlr={nlr}")
    assert_finite(up, name=f"upward tau0={tau0} nlr={nlr}")
    assert_non_negative(down, name=f"downward tau0={tau0} nlr={nlr}")
    assert_non_negative(up, name=f"upward tau0={tau0} nlr={nlr}")


def test_nlr_1000_finite_and_matches_t030h():
    grid = element_layer_grid(TAU0_BENCHMARK, 1000)
    down = element_layer_downward_boundary_intensities(0.5, MU0_BENCHMARK, 0.5, grid, XK_RT_RAYLEIGH)
    exact = float(exact_single_scattering_boa_downward(0.5, MU0_BENCHMARK, 0.5, TAU0_BENCHMARK, XK_RT_RAYLEIGH))
    assert_finite(down, name="nlr=1000 downward")
    assert float(down[1000]) == pytest.approx(exact, abs=_endpoint_tolerance(1000))


def test_deterministic_repeatability():
    grid = element_layer_grid(TAU0_BENCHMARK, 50)
    assert_deterministic(
        lambda: element_layer_downward_boundary_intensities(0.5, MU0_BENCHMARK, 0.5, grid, XK_RT_RAYLEIGH)
    )
    assert_deterministic(
        lambda: element_layer_upward_boundary_intensities(-0.5, MU0_BENCHMARK, 0.5, grid, XK_RT_RAYLEIGH)
    )


# ---------------------------------------------------------------------------
# Normalization / sign negative controls (this task's instruction 10)
# ---------------------------------------------------------------------------


def test_double_omega0_application_detectable():
    grid = element_layer_grid(TAU0_BENCHMARK, 10)
    correct = float(element_layer_downward_boundary_intensities(0.5, MU0_BENCHMARK, 0.3, grid, XK_RT_RAYLEIGH)[10])
    double_scaled = apply_single_scattering_albedo_scaling(XK_RT_RAYLEIGH, OMEGA0_BENCHMARK)
    wrong = float(element_layer_downward_boundary_intensities(0.5, MU0_BENCHMARK, 0.3, grid, double_scaled)[10])
    assert abs(wrong - correct) / abs(correct) > 0.1


def test_physical_xk_instead_of_xk_rt_detectable():
    grid = element_layer_grid(TAU0_BENCHMARK, 10)
    correct = float(element_layer_downward_boundary_intensities(0.5, MU0_BENCHMARK, 0.3, grid, XK_RT_RAYLEIGH)[10])
    wrong = float(element_layer_downward_boundary_intensities(0.5, MU0_BENCHMARK, 0.3, grid, XK_RAYLEIGH_PHYSICAL)[10])
    assert abs(wrong - correct) / abs(correct) > 0.5


def test_wrong_mu_sign_rejected_by_api():
    """Using the downward API with a negative mu (a plausible sign-
    convention mix-up) must be rejected outright, not silently
    misinterpreted."""
    grid = element_layer_grid(TAU0_BENCHMARK, 10)
    with pytest.raises(ValueError):
        element_layer_downward_boundary_intensities(-0.5, MU0_BENCHMARK, 0.3, grid, XK_RT_RAYLEIGH)
    with pytest.raises(ValueError):
        element_layer_upward_boundary_intensities(0.5, MU0_BENCHMARK, 0.3, grid, XK_RT_RAYLEIGH)


def test_wrong_boundary_direction_detectable():
    """Swapping which boundary condition is zero (i.e. seeding I(0,mu)
    with a nonzero value for the downward recurrence, mimicking an
    'upward is really downward' mix-up) gives a materially different,
    detectable result from the correct zero-TOA-boundary recurrence."""
    grid = element_layer_grid(TAU0_BENCHMARK, 10)
    correct = float(element_layer_downward_boundary_intensities(0.5, MU0_BENCHMARK, 0.3, grid, XK_RT_RAYLEIGH)[10])

    # Locally reproduce the recurrence but with a deliberately wrong,
    # nonzero starting boundary value (as if a surface/upward value had
    # been mistakenly fed in as the TOA condition):
    current = 0.1  # WRONG: should be exactly 0.0
    for i in range(grid.nlr):
        tau_a = float(grid.tau_boundaries[i])
        delta_tau = float(grid.layer_thickness[i])
        src = np.exp(-tau_a / MU0_BENCHMARK) * exact_single_scattering_boa_downward(
            0.5, MU0_BENCHMARK, 0.3, delta_tau, XK_RT_RAYLEIGH
        )
        current = current * np.exp(-delta_tau / 0.5) + src
    wrong = float(current)
    assert wrong != pytest.approx(correct, abs=1e-9)


def test_accidental_surface_term_detectable():
    """Seeding the upward recurrence's BOA boundary with a nonzero value
    (as an accidental surface-reflection term would) gives a materially
    different result from the correct zero-BOA-boundary atmosphere-only
    recurrence."""
    grid = element_layer_grid(TAU0_BENCHMARK, 10)
    correct = float(element_layer_upward_boundary_intensities(-0.5, MU0_BENCHMARK, 0.3, grid, XK_RT_RAYLEIGH)[0])

    mup = 0.5
    current = 0.05  # WRONG: should be exactly 0.0 (no surface term, T030J's scope)
    for i in range(grid.nlr - 1, -1, -1):
        tau_a = float(grid.tau_boundaries[i])
        delta_tau = float(grid.layer_thickness[i])
        src = np.exp(-tau_a / MU0_BENCHMARK) * exact_single_scattering_toa_upward(
            -0.5, MU0_BENCHMARK, 0.3, delta_tau, XK_RT_RAYLEIGH
        )
        current = current * np.exp(-delta_tau / mup) + src
    wrong = float(current)
    assert wrong != pytest.approx(correct, abs=1e-9)


def test_incorrect_propagation_attenuation_detectable():
    """Using exp(+delta_tau/mu) instead of exp(-delta_tau/mu) for the
    inherited-boundary attenuation term (a plausible sign slip) gives a
    materially different, detectable result."""
    grid = element_layer_grid(TAU0_BENCHMARK, 10)
    mu, dphi = 0.5, 0.3
    correct = float(element_layer_downward_boundary_intensities(mu, MU0_BENCHMARK, dphi, grid, XK_RT_RAYLEIGH)[10])

    current = 0.0
    for i in range(grid.nlr):
        tau_a = float(grid.tau_boundaries[i])
        delta_tau = float(grid.layer_thickness[i])
        src = np.exp(-tau_a / MU0_BENCHMARK) * exact_single_scattering_boa_downward(
            mu, MU0_BENCHMARK, dphi, delta_tau, XK_RT_RAYLEIGH
        )
        current = current * np.exp(+delta_tau / mu) + src  # BUG: wrong sign
    wrong = float(current)
    assert wrong != pytest.approx(correct, rel=1e-6)


def test_off_by_one_indexing_detectable():
    """Reading result[nlr-1] instead of result[nlr] as 'the BOA value' (a
    plausible off-by-one mistake) gives a materially different result
    from the true BOA boundary, for a case where the difference is
    resolvable (nlr small enough that one layer's contribution is not
    negligible)."""
    grid = element_layer_grid(TAU0_BENCHMARK, 5)
    result = element_layer_downward_boundary_intensities(0.5, MU0_BENCHMARK, 0.3, grid, XK_RT_RAYLEIGH)
    assert result[grid.nlr] != pytest.approx(result[grid.nlr - 1], rel=1e-3)
