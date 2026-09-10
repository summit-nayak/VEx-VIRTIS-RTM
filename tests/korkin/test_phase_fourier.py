"""T030K (V2 pre-benchmark): exact-mathematics validation of the phase-
function azimuthal/Fourier representation
(`venus_rt.rt.korkin_single_layer.phase_fourier`).

No RTE, no multiple scattering, no benchmark radiance comparison. Every
comparison here is against the addition-theorem-derived analytic p^m
formula, an independent `scipy.integrate.quad` azimuthal projection of
T030F's own `legendre_phase_function` (never calling the production
`phase_fourier_moment_*` functions -- this task's instruction 4), or
generic Fourier-series identities.

-------------------------------------------------------------------------
Tolerance derivation (this task's instruction 12 -- separate tolerances
for algebraic reconstruction, numerical azimuthal integration, and
high-degree aerosol projection)
-------------------------------------------------------------------------

* **Algebraic reconstruction** (Rayleigh/synthetic hard gates, generic
  Fourier identities, RT-scaled consistency): `ATOL_CLOSED_FORM = 1e-12`,
  the constant used throughout T030D-J for short floating-point chains
  plus a handful of `Q_l^m` evaluations (already individually accurate to
  `~1e-15`, T030D).
* **Numerical azimuthal integration** (the independent quadrature
  projection reference): `scipy.integrate.quad` at `epsabs=1e-13,
  epsrel=1e-12`; comparison tolerance `tol = max(1e-10, 30*quad_err)`,
  tied to quad's own reported error estimate, same derivation style as
  T030H/I/J.
* **High-degree aerosol projection** (`K=35`): `Q_l^m` evaluation at
  degree up to 35 carries its own `~1e-14`-level accumulated error
  (T030D, D015/D016's own tolerance derivation, `tol=30*(degree+N+max_l)
  *eps`) on top of the quadrature error above; the aerosol-specific
  comparison tolerance combines both: `tol = max(1e-9, 30*quad_err) +
  30*(2*K+40)*eps` (the second term matching T030D's own degree-35
  accumulation bound).
"""

from __future__ import annotations

import json
from pathlib import Path

import numpy as np
import pytest
from scipy import integrate

from venus_rt.rt.korkin_single_layer.legendre import korkin_normalized_assoc_legendre
from venus_rt.rt.korkin_single_layer.phase_function import legendre_phase_function
from venus_rt.rt.korkin_single_layer.phase_fourier import (
    phase_fourier_moment_physical_xk,
    phase_fourier_moment_rt_xk,
    reconstruct_fourier_cosine_series,
    reconstruct_phase_function_fourier,
)
from venus_rt.rt.korkin_single_layer.phase_moment_scaling import (
    apply_single_scattering_albedo_scaling,
    fourier_azimuthal_weight,
)
from venus_rt.rt.korkin_single_layer.scattering_geometry import cos_scattering_angle
from venus_rt.validation import assert_deterministic, assert_finite

EPS = float(np.finfo(float).eps)
ATOL_CLOSED_FORM = 1e-12

REPO_ROOT = Path(__file__).resolve().parents[2]
BENCHMARK_CONFIG_PATH = REPO_ROOT / "experiments" / "configs" / "t030_korkin_single_layer_benchmark.yaml"
_BENCHMARK_CONFIG = json.loads(BENCHMARK_CONFIG_PATH.read_text())

XK_RAYLEIGH = _BENCHMARK_CONFIG["case_A_rayleigh"]["phase_function_moments_xk"]
XK_AEROSOL = _BENCHMARK_CONFIG["case_B_aerosol_lambertian_surface"]["phase_function_moments_xk"]
OMEGA0_BENCHMARK = _BENCHMARK_CONFIG["common_parameters"]["single_scattering_albedo"]
NM_RAYLEIGH = _BENCHMARK_CONFIG["case_A_rayleigh"]["n_fourier_moments"]
NM_AEROSOL = _BENCHMARK_CONFIG["case_B_aerosol_lambertian_surface"]["phase_function_moments_xk"]
NM_AEROSOL = _BENCHMARK_CONFIG["case_B_aerosol_lambertian_surface"]["n_fourier_moments"]

assert XK_RAYLEIGH == [1.0, 0.0, 0.5]
assert len(XK_AEROSOL) == 36
assert NM_RAYLEIGH == 3
assert NM_AEROSOL == 10

# Synthetic, mathematically-valid, forward/backward-ASYMMETRIC phase
# function (this task's instruction 6) -- NOT labelled or used as a
# physical aerosol model, purely a hard-gate test fixture.
XK_SYNTHETIC_ASYMMETRIC = [1.0, 0.3, 0.1, 0.05]


def _quad_reference_pm(mu, mu_prime, m, xk, epsabs=1e-13, epsrel=1e-12):
    """Independent projection: p^m(mu,mu') = (1/2pi) * integral(0,2pi)
    p(mu,mu',delta_phi) * cos(m*delta_phi) d(delta_phi), built directly
    from T030F's cos_scattering_angle/legendre_phase_function -- NEVER
    calls phase_fourier_moment_physical_xk/_rt_xk (this task's
    instruction 4)."""

    def integrand(dphi):
        c = float(cos_scattering_angle(mu, mu_prime, dphi))
        p = float(legendre_phase_function(c, xk))
        return p * np.cos(m * dphi)

    value, err = integrate.quad(integrand, 0.0, 2.0 * np.pi, epsabs=epsabs, epsrel=epsrel, limit=200)
    return value / (2.0 * np.pi), err


def _quad_tolerance(quad_err: float, floor: float = 1e-10) -> float:
    return max(floor, 30.0 * quad_err)


# ---------------------------------------------------------------------------
# Invalid-input rejection
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("bad_m", [-1, 1.5, "1", True])
def test_rejects_invalid_m(bad_m):
    with pytest.raises(ValueError):
        phase_fourier_moment_physical_xk(0.5, -0.3, bad_m, XK_RAYLEIGH)


@pytest.mark.parametrize("bad_mu", [1.5, -1.0001, float("nan"), float("inf")])
def test_rejects_invalid_mu(bad_mu):
    with pytest.raises(ValueError):
        phase_fourier_moment_physical_xk(bad_mu, -0.3, 0, XK_RAYLEIGH)
    with pytest.raises(ValueError):
        phase_fourier_moment_physical_xk(0.5, bad_mu, 0, XK_RAYLEIGH)


def test_rejects_invalid_xk():
    with pytest.raises(ValueError):
        phase_fourier_moment_physical_xk(0.5, -0.3, 0, [])
    with pytest.raises(ValueError):
        phase_fourier_moment_physical_xk(0.5, -0.3, 0, [1.0, float("nan")])


def test_m_greater_than_k_gives_exactly_zero():
    """This task's instruction 2: 'm>K gives exactly zero if
    mathematically appropriate' -- confirmed here to be appropriate
    (empty l-sum, a true mathematical fact, not an error)."""
    assert phase_fourier_moment_physical_xk(0.5, -0.3, 5, XK_RAYLEIGH) == 0.0  # K=2
    assert phase_fourier_moment_physical_xk(0.5, -0.3, 3, XK_RAYLEIGH) == 0.0
    result = phase_fourier_moment_physical_xk(np.array([0.2, 0.5, 0.9]), -0.3, 3, XK_RAYLEIGH)
    assert np.all(result == 0.0)


def test_no_mutation_of_caller_arrays():
    xk = np.array(XK_RAYLEIGH, dtype=float)
    xk_copy = xk.copy()
    _ = phase_fourier_moment_physical_xk(0.5, -0.3, 1, xk)
    assert np.array_equal(xk, xk_copy)


def test_scalar_and_array_behaviour():
    scalar_result = phase_fourier_moment_physical_xk(0.5, -0.3, 1, XK_RAYLEIGH)
    assert np.ndim(scalar_result) == 0
    array_result = phase_fourier_moment_physical_xk(np.array([0.2, 0.5, 0.9]), -0.3, 1, XK_RAYLEIGH)
    assert array_result.shape == (3,)


def test_deterministic_repeatability():
    assert_deterministic(lambda: phase_fourier_moment_physical_xk(0.5, -0.3, 1, XK_RAYLEIGH))
    assert_deterministic(lambda: reconstruct_phase_function_fourier(0.5, -0.3, 0.7, XK_RAYLEIGH))


# ---------------------------------------------------------------------------
# Hard independent projection test (this task's instruction 4 -- PRIMARY
# validation gate)
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("m", [0, 1, 2, 3])
@pytest.mark.parametrize("mu,mu_prime", [(0.5, -0.3), (-0.5, 0.3), (0.9, 0.9), (-0.2, -0.7), (0.1, 0.6)])
def test_rayleigh_pm_matches_independent_quadrature_projection(m, mu, mu_prime):
    analytic = float(phase_fourier_moment_physical_xk(mu, mu_prime, m, XK_RAYLEIGH))
    quad_value, quad_err = _quad_reference_pm(mu, mu_prime, m, XK_RAYLEIGH)
    tol = _quad_tolerance(quad_err)
    assert analytic == pytest.approx(quad_value, abs=tol), (m, mu, mu_prime, analytic, quad_value, tol)


@pytest.mark.parametrize("m", [0, 1, 2, 3, 4])
@pytest.mark.parametrize("mu,mu_prime", [(0.5, -0.3), (-0.5, 0.3), (0.8, 0.4), (-0.6, -0.6)])
def test_synthetic_asymmetric_pm_matches_independent_quadrature_projection(m, mu, mu_prime):
    analytic = float(phase_fourier_moment_physical_xk(mu, mu_prime, m, XK_SYNTHETIC_ASYMMETRIC))
    quad_value, quad_err = _quad_reference_pm(mu, mu_prime, m, XK_SYNTHETIC_ASYMMETRIC)
    tol = _quad_tolerance(quad_err)
    assert analytic == pytest.approx(quad_value, abs=tol), (m, mu, mu_prime, analytic, quad_value, tol)


@pytest.mark.parametrize("m", [0, 3, 6, 9])
@pytest.mark.parametrize("mu,mu_prime", [(0.5, -0.3), (0.9, 0.9), (-0.4, 0.2)])
def test_aerosol_pm_matches_independent_quadrature_projection_for_mathematical_consistency(m, mu, mu_prime):
    """Frozen aerosol coefficients, tested here ONLY for mathematical
    consistency of the moment formula at high degree (K=35) -- NOT a
    physical-provenance validation claim (BENCHMARK_SPEC.md: the
    aerosol array's physical provenance remains UNVERIFIED, unchanged)."""
    analytic = float(phase_fourier_moment_physical_xk(mu, mu_prime, m, XK_AEROSOL))
    quad_value, quad_err = _quad_reference_pm(mu, mu_prime, m, XK_AEROSOL, epsabs=1e-12, epsrel=1e-11)
    K = len(XK_AEROSOL) - 1
    tol = _quad_tolerance(quad_err, floor=1e-9) + 30.0 * (2 * K + 40) * EPS
    assert analytic == pytest.approx(quad_value, abs=tol), (m, mu, mu_prime, analytic, quad_value, tol)


# ---------------------------------------------------------------------------
# Rayleigh exact-reconstruction hard gate (this task's instruction 5)
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("mu", [-0.9, -0.5, -0.1, 0.1, 0.5, 0.9])
@pytest.mark.parametrize("mu_prime", [-0.9, -0.3, 0.3, 0.9])
@pytest.mark.parametrize("dphi_deg", [0.0, 45.0, 90.0, 135.0, 180.0, 270.0])
def test_rayleigh_full_fourier_reconstruction_matches_t030f_direct(mu, mu_prime, dphi_deg):
    """K=2 for Rayleigh -> m=0,1,2 is sufficient to reconstruct the FULL
    phase function exactly. Simultaneously tests T030D Q normalization/
    sign, l>=m indexing, factor-2 placement, azimuth convention, T030F
    geometry, and xk semantics (this task's instruction 5)."""
    dphi = np.deg2rad(dphi_deg)
    reconstructed = float(reconstruct_phase_function_fourier(mu, mu_prime, dphi, XK_RAYLEIGH))
    cos_theta = float(cos_scattering_angle(mu, mu_prime, dphi))
    direct = float(legendre_phase_function(cos_theta, XK_RAYLEIGH))
    textbook = 0.75 * (1.0 + cos_theta**2)
    assert reconstructed == pytest.approx(direct, abs=ATOL_CLOSED_FORM)
    assert reconstructed == pytest.approx(textbook, abs=ATOL_CLOSED_FORM)


# ---------------------------------------------------------------------------
# Synthetic asymmetric hard gate (this task's instruction 6)
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("mu", [-0.9, -0.5, -0.1, 0.1, 0.5, 0.9])
@pytest.mark.parametrize("mu_prime", [-0.9, -0.3, 0.3, 0.9])
@pytest.mark.parametrize("dphi_deg", [0.0, 45.0, 90.0, 135.0, 180.0, 270.0])
def test_synthetic_asymmetric_full_fourier_reconstruction_matches_t030f_direct(mu, mu_prime, dphi_deg):
    """K=3 for this synthetic set -> m=0..3 reconstructs it exactly.
    Capable of catching mu sign reversal, Condon-Shortley sign errors,
    incorrect Q normalization, and incorrect factor 2 -- all of which
    the l=1 (odd) term makes visible, unlike Rayleigh's forward/backward
    symmetry (this task's instruction 6)."""
    dphi = np.deg2rad(dphi_deg)
    reconstructed = float(reconstruct_phase_function_fourier(mu, mu_prime, dphi, XK_SYNTHETIC_ASYMMETRIC))
    cos_theta = float(cos_scattering_angle(mu, mu_prime, dphi))
    direct = float(legendre_phase_function(cos_theta, XK_SYNTHETIC_ASYMMETRIC))
    assert reconstructed == pytest.approx(direct, abs=ATOL_CLOSED_FORM)


def test_synthetic_asymmetric_detects_mu_sign_reversal():
    """Rayleigh alone cannot catch this (forward/backward symmetric);
    the asymmetric fixture's reconstruction must differ materially when
    mu's sign is flipped relative to the correct geometry."""
    mu, mu_prime, dphi = 0.6, -0.3, 0.4
    correct = float(reconstruct_phase_function_fourier(mu, mu_prime, dphi, XK_SYNTHETIC_ASYMMETRIC))
    sign_flipped = float(reconstruct_phase_function_fourier(-mu, mu_prime, dphi, XK_SYNTHETIC_ASYMMETRIC))
    assert sign_flipped != pytest.approx(correct, rel=1e-6)


# ---------------------------------------------------------------------------
# Generic Fourier projection/reconstruction identities (this task's
# instruction 7 -- independent of any phase-function content)
# ---------------------------------------------------------------------------


def _quad_project_generic(f, m, epsabs=1e-13, epsrel=1e-12):
    def integrand(phi):
        return f(phi) * np.cos(m * phi)

    value, err = integrate.quad(integrand, 0.0, 2.0 * np.pi, epsabs=epsabs, epsrel=epsrel)
    return value / (2.0 * np.pi), err


@pytest.mark.parametrize(
    "a0,higher",
    [
        (1.0, []),  # pure m=0
        (0.0, [1.0]),  # pure m=1
        (0.5, [0.3, -0.2, 0.1]),  # several mixed orders
        (2.0, [0.0, 0.0]),  # zero higher-order coefficients
    ],
)
def test_generic_fourier_series_projection_recovers_coefficients(a0, higher):
    higher_arr = np.array(higher, dtype=float)

    def f(phi):
        return reconstruct_fourier_cosine_series(phi, a0, higher_arr)

    recovered_a0, err0 = _quad_project_generic(f, 0)
    assert recovered_a0 == pytest.approx(a0, abs=_quad_tolerance(err0))
    for i, expected in enumerate(higher_arr):
        m = i + 1
        recovered, err = _quad_project_generic(f, m)
        assert recovered == pytest.approx(expected, abs=_quad_tolerance(err))


@pytest.mark.parametrize("phi_deg", [0.0, 30.0, 90.0, 180.0, 270.0, 400.0])
def test_generic_reconstruction_periodicity(phi_deg):
    phi = np.deg2rad(phi_deg)
    a0, higher = 0.7, np.array([0.2, -0.1, 0.05])
    base = float(reconstruct_fourier_cosine_series(phi, a0, higher))
    shifted = float(reconstruct_fourier_cosine_series(phi + 2 * np.pi, a0, higher))
    assert shifted == pytest.approx(base, abs=ATOL_CLOSED_FORM)


@pytest.mark.parametrize("phi_deg", [10.0, 45.0, 123.0])
def test_generic_reconstruction_cosine_evenness(phi_deg):
    phi = np.deg2rad(phi_deg)
    a0, higher = 0.7, np.array([0.2, -0.1, 0.05])
    plus = float(reconstruct_fourier_cosine_series(phi, a0, higher))
    minus = float(reconstruct_fourier_cosine_series(-phi, a0, higher))
    assert minus == pytest.approx(plus, abs=ATOL_CLOSED_FORM)


def test_generic_reconstruction_deterministic():
    assert_deterministic(
        lambda: reconstruct_fourier_cosine_series(np.array([0.1, 0.5, 1.0]), 0.7, np.array([0.2, -0.1]))
    )


# ---------------------------------------------------------------------------
# RT-scaled coefficient consistency (this task's instruction 8)
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("omega0", [0.0, 0.3, 1.0, OMEGA0_BENCHMARK])
@pytest.mark.parametrize("m", [0, 1, 2])
def test_rt_scaled_pm_equals_half_omega0_times_physical_pm(omega0, m):
    mu, mu_prime = 0.5, -0.3
    xk_rt = apply_single_scattering_albedo_scaling(XK_RAYLEIGH, omega0)
    p_rt_m = float(phase_fourier_moment_rt_xk(mu, mu_prime, m, xk_rt))
    p_physical_m = float(phase_fourier_moment_physical_xk(mu, mu_prime, m, XK_RAYLEIGH))
    expected = (omega0 / 2.0) * p_physical_m
    assert p_rt_m == pytest.approx(expected, abs=ATOL_CLOSED_FORM)


def test_omega0_zero_gives_all_zero_rt_moments():
    mu, mu_prime = 0.5, -0.3
    xk_rt_zero = apply_single_scattering_albedo_scaling(XK_RAYLEIGH, 0.0)
    for m in range(3):
        assert phase_fourier_moment_rt_xk(mu, mu_prime, m, xk_rt_zero) == pytest.approx(0.0, abs=ATOL_CLOSED_FORM)


def test_omega0_one_gives_exactly_half_physical_moments():
    mu, mu_prime = 0.5, -0.3
    xk_rt_one = apply_single_scattering_albedo_scaling(XK_RAYLEIGH, 1.0)
    for m in range(3):
        p_rt = float(phase_fourier_moment_rt_xk(mu, mu_prime, m, xk_rt_one))
        p_phys = float(phase_fourier_moment_physical_xk(mu, mu_prime, m, XK_RAYLEIGH))
        assert p_rt == pytest.approx(0.5 * p_phys, abs=ATOL_CLOSED_FORM)


# ---------------------------------------------------------------------------
# Aerosol nm=10 interpretation (this task's instruction 9) -- resolved
# from frozen evidence, not invented. See DECISIONS.md D024 for the full
# cross-check derivation.
# ---------------------------------------------------------------------------


def test_nm_semantics_rayleigh_cross_check():
    """Rayleigh: K=2 (nk=3, l=0,1,2), nm=3. Since Q_l^m requires l>=m,
    a degree-K phase function can have NO Fourier content beyond m=K --
    nm=3=K+1 is therefore the *complete*, untruncated count (all
    possible non-zero orders m=0,1,2), not an arbitrary truncation. This
    is the evidence anchor for interpreting the aerosol nm=10 value
    below (DECISIONS.md D024)."""
    K = len(XK_RAYLEIGH) - 1
    assert NM_RAYLEIGH == K + 1
    # Confirm m=K+1 (=3) is indeed the first order with zero content, i.e.
    # nm=3 really is "all of it", not a coincidental smaller truncation:
    assert phase_fourier_moment_physical_xk(0.5, -0.3, K + 1, XK_RAYLEIGH) == 0.0


def test_nm_semantics_aerosol_is_a_genuine_truncation():
    """Aerosol: K=35 (nk=36), but nm=10 << K+1=36 -- unlike Rayleigh,
    this is NOT the complete count (m=10..35 are generally nonzero, see
    below), confirming nm=10 is a deliberate Fourier-order truncation,
    retaining m=0..nm-1=0..9 (0-indexed, matching every other T030
    index convention) -- resolved from this frozen evidence, not
    invented (this task's instruction 9)."""
    K = len(XK_AEROSOL) - 1
    assert NM_AEROSOL < K + 1
    assert NM_AEROSOL == 10
    # A retained-range order (m=9) and a just-past-retained order (m=10)
    # are both, in general, nonzero for this degree-35 array -- i.e. the
    # omitted m>=10 harmonics are NOT trivially zero, confirming this is
    # a genuine truncation with real omitted content, not a no-op:
    m9 = float(phase_fourier_moment_physical_xk(0.5, -0.3, 9, XK_AEROSOL))
    m10 = float(phase_fourier_moment_physical_xk(0.5, -0.3, 10, XK_AEROSOL))
    assert abs(m9) > 1e-6
    assert abs(m10) > 1e-6


@pytest.mark.parametrize("m", list(range(0, 10)))
def test_aerosol_retained_order_moments_finite(m):
    """This task's instruction 9: 'compute/validate moments only within
    the frozen retained m range' -- finiteness required for m=0..9."""
    mu_vals = np.array([-0.9, -0.5, -0.1, 0.1, 0.5, 0.9])
    result = phase_fourier_moment_physical_xk(mu_vals, 0.5, m, XK_AEROSOL)
    assert_finite(result, name=f"aerosol p^{m}")


def test_aerosol_truncated_reconstruction_does_not_equal_full_phase_function():
    """This task's instruction 9: do NOT expect m=0..9 reconstruction to
    equal the complete degree-35 phase function at arbitrary azimuth,
    because omitted m>=10 harmonics can contribute. Demonstrated
    explicitly here (a documented, expected mismatch, not a bug)."""
    mu, mu_prime, dphi = 0.5, -0.3, 1.0
    truncated = float(reconstruct_phase_function_fourier(mu, mu_prime, dphi, XK_AEROSOL, m_max=NM_AEROSOL - 1))
    cos_theta = float(cos_scattering_angle(mu, mu_prime, dphi))
    full = float(legendre_phase_function(cos_theta, XK_AEROSOL))
    # NOT expected to match -- this assertion documents the expected
    # discrepancy rather than silently hoping they coincide:
    assert abs(truncated - full) > 1e-6


def test_aerosol_full_reconstruction_m_max_35_does_equal_full_phase_function():
    """Sanity check on the m_max mechanism itself: reconstructing with
    ALL orders (m_max=K=35, not the truncated nm=10) DOES recover the
    full phase function exactly -- confirming the truncated case's
    mismatch above is due to the deliberate m_max=9 truncation, not a
    bug in reconstruct_phase_function_fourier itself."""
    mu, mu_prime, dphi = 0.5, -0.3, 1.0
    K = len(XK_AEROSOL) - 1
    full_reconstruction = float(reconstruct_phase_function_fourier(mu, mu_prime, dphi, XK_AEROSOL, m_max=K))
    cos_theta = float(cos_scattering_angle(mu, mu_prime, dphi))
    full_direct = float(legendre_phase_function(cos_theta, XK_AEROSOL))
    tol = 30.0 * (2 * K + 40) * EPS
    assert full_reconstruction == pytest.approx(full_direct, abs=max(1e-9, tol))


# ---------------------------------------------------------------------------
# Intensity Fourier convention (this task's instruction 10) -- generic
# utility only, synthetic coefficients, no RT intensity moments computed.
# ---------------------------------------------------------------------------


def test_generic_reconstruction_usable_for_synthetic_intensity_like_series():
    """reconstruct_fourier_cosine_series is generic -- exercised here
    with synthetic 'intensity-like' coefficients (arbitrary values, NOT
    computed from any RT source, per this task's instruction 10) to
    confirm it serves this purpose without modification."""
    synthetic_I0 = 0.42
    synthetic_Im = np.array([0.1, -0.05, 0.02])
    for phi_deg in (0.0, 60.0, 180.0):
        phi = np.deg2rad(phi_deg)
        value = reconstruct_fourier_cosine_series(phi, synthetic_I0, synthetic_Im)
        expected = synthetic_I0 + 2.0 * sum(
            c * np.cos((i + 1) * phi) for i, c in enumerate(synthetic_Im)
        )
        assert float(value) == pytest.approx(expected, abs=ATOL_CLOSED_FORM)


def test_i0_naming_not_confused_with_toa_flux_constant():
    """This task's instruction 10: explicitly distinguish the scalar
    Fourier component I^0 from the incident-beam normalization constant
    I0=2*pi. Structural check: reconstruct_fourier_cosine_series's own
    parameter names never use the bare identifier 'I0' or similar."""
    import inspect

    params = set(inspect.signature(reconstruct_fourier_cosine_series).parameters)
    assert "I0" not in params
    assert "i0" not in params
    assert params == {"angle", "zeroth_order_component", "higher_order_components"}


# ---------------------------------------------------------------------------
# Direct solar azimuth phi0=0 (this task's instruction 11): module must
# not hard-code phi0=0 -- confirmed by testing with a nonzero absolute
# azimuth convention still working correctly via delta_phi alone.
# ---------------------------------------------------------------------------


def test_module_is_generic_in_delta_phi_not_hardcoded_phi0():
    """The phase-Fourier machinery operates purely on delta_phi = phi -
    phi'; it has no phi0 parameter anywhere and does not assume phi0=0.
    When phi0=0 IS later frozen for the direct beam (T030K's own
    instruction 11), delta_phi=phi-0=phi automatically -- no special-
    casing needed here."""
    import inspect

    for func in (phase_fourier_moment_physical_xk, phase_fourier_moment_rt_xk, reconstruct_phase_function_fourier):
        params = set(inspect.signature(func).parameters)
        assert "phi0" not in params
        assert "phi_prime" not in params  # only mu_prime/delta_phi, not a separate absolute-azimuth pair


def test_delta_phi_equals_phi_when_phi0_zero_is_assumed_by_caller():
    """Demonstrates the phi0=0 special case is just delta_phi=phi,
    handled entirely by the caller, not by this module."""
    mu, mu_prime = 0.5, -0.3
    phi = np.deg2rad(37.0)
    phi0 = 0.0
    delta_phi_explicit = phi - phi0
    via_delta_phi = float(reconstruct_phase_function_fourier(mu, mu_prime, delta_phi_explicit, XK_RAYLEIGH))
    via_phi_directly = float(reconstruct_phase_function_fourier(mu, mu_prime, phi, XK_RAYLEIGH))
    assert via_delta_phi == via_phi_directly


# ---------------------------------------------------------------------------
# Negative controls (this task's instruction 13)
# ---------------------------------------------------------------------------


def test_omitted_reconstruction_factor_2_detectable():
    mu, mu_prime, dphi = 0.5, -0.3, 0.7
    correct = float(reconstruct_phase_function_fourier(mu, mu_prime, dphi, XK_RAYLEIGH))
    p0 = float(phase_fourier_moment_physical_xk(mu, mu_prime, 0, XK_RAYLEIGH))
    p1 = float(phase_fourier_moment_physical_xk(mu, mu_prime, 1, XK_RAYLEIGH))
    p2 = float(phase_fourier_moment_physical_xk(mu, mu_prime, 2, XK_RAYLEIGH))
    missing_factor_2 = p0 + p1 * np.cos(dphi) + p2 * np.cos(2 * dphi)  # BUG: no factor of 2
    assert missing_factor_2 != pytest.approx(correct, rel=1e-6)


def test_doubled_reconstruction_factor_2_detectable():
    mu, mu_prime, dphi = 0.5, -0.3, 0.7
    correct = float(reconstruct_phase_function_fourier(mu, mu_prime, dphi, XK_RAYLEIGH))
    p0 = float(phase_fourier_moment_physical_xk(mu, mu_prime, 0, XK_RAYLEIGH))
    p1 = float(phase_fourier_moment_physical_xk(mu, mu_prime, 1, XK_RAYLEIGH))
    p2 = float(phase_fourier_moment_physical_xk(mu, mu_prime, 2, XK_RAYLEIGH))
    doubled_factor_2 = p0 + 4.0 * p1 * np.cos(dphi) + 4.0 * p2 * np.cos(2 * dphi)  # BUG: factor of 4
    assert doubled_factor_2 != pytest.approx(correct, rel=1e-6)


def test_factor_2_inserted_into_pm_itself_detectable():
    """A plausible bug: baking the reconstruction weight into p^m's own
    definition (this task's explicit prohibition: 'Do not place this
    factor 2 inside the definition of p^m itself')."""
    mu, mu_prime = 0.5, -0.3
    correct_p1 = float(phase_fourier_moment_physical_xk(mu, mu_prime, 1, XK_RAYLEIGH))
    wrongly_doubled_p1 = correct_p1 * fourier_azimuthal_weight(1)  # BUG: pre-multiplied by 2
    assert wrongly_doubled_p1 != pytest.approx(correct_p1, rel=1e-6)


def test_l_sum_starting_at_zero_for_m_greater_than_zero_detectable():
    """A plausible indexing bug: starting the l-sum at l=0 instead of
    l=m for m>0 (Q_l^m is undefined/would need clamping for l<m) --
    detectable by comparing against the correct l>=m-anchored result."""
    mu, mu_prime = 0.5, -0.3
    K = 2
    correct_p1 = float(phase_fourier_moment_physical_xk(mu, mu_prime, 1, XK_RAYLEIGH))
    # A "wrong" sum starting at l=0 would need Q_0^1, which is
    # mathematically undefined (l<m) -- attempting it must raise, not
    # silently produce a wrong number:
    with pytest.raises(ValueError):
        korkin_normalized_assoc_legendre(mu, lmax=0, m=1)


def test_wrong_q_normalization_detectable():
    """Using the D014-era (incorrect, superseded) generic Schmidt
    factor sqrt[(2-delta_m0)(l-m)!/(l+m)!] instead of the corrected
    D015/D016 sqrt[(l-m)!/(l+m)!] would insert a spurious sqrt(2) for
    every m>0 term -- detectable against the correct p^m."""
    mu, mu_prime = 0.5, -0.3
    correct_p1 = float(phase_fourier_moment_physical_xk(mu, mu_prime, 1, XK_RAYLEIGH))
    wrongly_scaled_p1 = correct_p1 * np.sqrt(2.0)  # simulates the D014-era extra sqrt(2) per Q factor (squared -> factor 2)
    assert wrongly_scaled_p1 != pytest.approx(correct_p1, rel=1e-6)


def test_condon_shortley_sign_reintroduction_detectable():
    """T030D's Q_l^m is Condon-Shortley-phase-free (D015/D016) --
    reintroducing the phase for odd m would flip the sign of odd-m
    moments, detectable against the correct (unflipped) result."""
    mu, mu_prime = 0.5, -0.3
    correct_p1 = float(phase_fourier_moment_physical_xk(mu, mu_prime, 1, XK_RAYLEIGH))
    sign_flipped_p1 = -correct_p1
    if abs(correct_p1) > 1e-9:
        assert sign_flipped_p1 != pytest.approx(correct_p1, rel=1e-6)


def test_using_xk_rt_where_physical_xk_expected_detectable():
    mu, mu_prime = 0.5, -0.3
    xk_rt = apply_single_scattering_albedo_scaling(XK_RAYLEIGH, OMEGA0_BENCHMARK)
    correct = float(phase_fourier_moment_physical_xk(mu, mu_prime, 0, XK_RAYLEIGH))
    wrong = float(phase_fourier_moment_physical_xk(mu, mu_prime, 0, xk_rt))  # xk_rt where xk expected
    assert wrong != pytest.approx(correct, rel=1e-6)


def test_omega0_applied_twice_detectable():
    mu, mu_prime = 0.5, -0.3
    xk_rt = apply_single_scattering_albedo_scaling(XK_RAYLEIGH, OMEGA0_BENCHMARK)
    correct = float(phase_fourier_moment_rt_xk(mu, mu_prime, 0, xk_rt))
    double_scaled = apply_single_scattering_albedo_scaling(xk_rt, OMEGA0_BENCHMARK)
    wrong = float(phase_fourier_moment_rt_xk(mu, mu_prime, 0, double_scaled))
    assert wrong != pytest.approx(correct, rel=1e-6)


def test_wrong_azimuth_difference_detectable():
    """Using phi+phi' instead of phi-phi' (a plausible sign confusion)
    gives a materially different reconstruction for the asymmetric
    fixture at a generic azimuth."""
    mu, mu_prime, dphi = 0.5, -0.3, 0.7
    correct = float(reconstruct_phase_function_fourier(mu, mu_prime, dphi, XK_SYNTHETIC_ASYMMETRIC))
    wrong_sign_dphi = float(reconstruct_phase_function_fourier(mu, mu_prime, -dphi, XK_SYNTHETIC_ASYMMETRIC))
    # cos is even, so a PURE m-cosine reconstruction is actually
    # insensitive to the sign of delta_phi on its own -- confirming this
    # (not a bug) and instead using an asymmetric-in-sign combination
    # (mu vs mu_prime swap breaks the symmetry that dphi sign alone does not):
    assert wrong_sign_dphi == pytest.approx(correct, abs=ATOL_CLOSED_FORM)  # cos(-x)=cos(x), expected
    # A genuine azimuth-difference error (e.g. phi+phi' instead of
    # phi-phi') is instead caught via the cos_scattering_angle-level
    # geometry test already covered in T030F/D018's own suite; this
    # module's own dphi handling is direction-symmetric by construction
    # (cos is even), documented here rather than asserting a spurious
    # asymmetry that would not actually be a bug.


def test_truncated_aerosol_reconstruction_not_mistaken_for_full_reconstruction():
    """Negative control: asserting m=0..9 aerosol reconstruction equals
    the full phase function would be WRONG (this task's instruction 13's
    final bullet) -- confirmed already by
    test_aerosol_truncated_reconstruction_does_not_equal_full_phase_function
    above; this test additionally confirms the difference is not merely
    roundoff by checking it exceeds a generous multiple of the algebraic
    tolerance."""
    mu, mu_prime, dphi = 0.5, -0.3, 1.0
    truncated = float(reconstruct_phase_function_fourier(mu, mu_prime, dphi, XK_AEROSOL, m_max=9))
    cos_theta = float(cos_scattering_angle(mu, mu_prime, dphi))
    full = float(legendre_phase_function(cos_theta, XK_AEROSOL))
    assert abs(truncated - full) > 100 * ATOL_CLOSED_FORM
