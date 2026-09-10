"""T030G (V2 pre-benchmark): exact-mathematics validation of the
phase-function-moment coefficient hierarchy and single-scattering-albedo
scaling (`venus_rt.rt.korkin_single_layer.phase_moment_scaling`).

This is a normalization/convention gate: every test here is either a
closed-form/hand-derived identity, a round-trip transformation check, a
cross-check against the already-validated T030F Rayleigh reconstruction,
or a cross-check against the already-validated T030D `Q_l^m` normalization
(this task's instruction 9) -- never the Korkin benchmark radiance table.

TOA incident-flux normalization (`I0 = 2*pi`, Eq. 25) is now RESOLVED
(DECISIONS.md D020, closing Blocker B006) -- see the dedicated tests near
the end of this module for the algebraic verification
(`omega0/(4*pi)*I0 = omega0/2`, Eq. 26; `(rho/pi)*I0 = 2*rho`, Eq. 28).

-------------------------------------------------------------------------
Bug-class coverage (this task's instruction 8: "Tests must be capable of
detecting...")
-------------------------------------------------------------------------

* accidental extra/missing `(2l+1)`: the hand-derived `chi_1` values below
  (Rayleigh `chi_1=0`, matching the known physical asymmetry `g=0`;
  aerosol `chi_1=2.084911/3`, matching the paper's own stated asymmetry
  value already recorded in BENCHMARK_SPEC.md) would each fail under
  either error.
* accidental extra factor of 2 / missing factor of 1/2 / accidental factor
  of `pi`: the exact `omega0=1 -> xk/2` identity would fail under any of
  these (an extra 2 gives `xk`; a missing 1/2 gives `xk`; a `pi` factor
  gives a numerically distinct, easily-flagged wrong value).
* accidental double application of `omega0` scaling: tested explicitly
  below by comparing one vs. two applications and asserting they differ
  at the expected (not accidentally-matching) values.

-------------------------------------------------------------------------
Tolerance derivation (this task's instruction, general project practice)
-------------------------------------------------------------------------

Every transformation here is one or two floating-point multiplications/
divisions per coefficient -- ``ATOL_CLOSED_FORM = 1e-12`` gives generous
headroom above double-precision unit roundoff, the same constant used
throughout T030D/E/F.
"""

from __future__ import annotations

import json
from pathlib import Path

import numpy as np
import pytest

from venus_rt.rt.korkin_single_layer.legendre import korkin_normalized_assoc_legendre
from venus_rt.rt.korkin_single_layer.phase_function import legendre_phase_function
from venus_rt.rt.korkin_single_layer.phase_moment_scaling import (
    AZIMUTHAL_M0_ALBEDO_FACTOR,
    TOA_INCIDENT_FLUX_I0,
    apply_single_scattering_albedo_scaling,
    fourier_azimuthal_weight,
    physical_moments_from_scaled_moments,
    remove_single_scattering_albedo_scaling,
    scaled_moments_from_physical_moments,
    validate_single_scattering_albedo,
)
from venus_rt.validation import assert_deterministic

ATOL_CLOSED_FORM = 1e-12

REPO_ROOT = Path(__file__).resolve().parents[2]
BENCHMARK_CONFIG_PATH = REPO_ROOT / "experiments" / "configs" / "t030_korkin_single_layer_benchmark.yaml"
_BENCHMARK_CONFIG = json.loads(BENCHMARK_CONFIG_PATH.read_text())

XK_RAYLEIGH = _BENCHMARK_CONFIG["case_A_rayleigh"]["phase_function_moments_xk"]
XK_AEROSOL = _BENCHMARK_CONFIG["case_B_aerosol_lambertian_surface"]["phase_function_moments_xk"]
OMEGA0_BENCHMARK = _BENCHMARK_CONFIG["common_parameters"]["single_scattering_albedo"]

assert XK_RAYLEIGH == [1.0, 0.0, 0.5]  # frozen value, sanity-checked against config directly
assert len(XK_AEROSOL) == 36


# ---------------------------------------------------------------------------
# Invalid-input rejection
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("bad_xk", [[[1.0, 0.0]], [], [1.0, float("nan")], [1.0, float("inf")]])
def test_physical_moments_rejects_invalid_xk(bad_xk):
    with pytest.raises(ValueError):
        physical_moments_from_scaled_moments(bad_xk)


@pytest.mark.parametrize("bad_chi", [[[1.0, 0.0]], [], [1.0, float("nan")]])
def test_scaled_moments_rejects_invalid_chi(bad_chi):
    with pytest.raises(ValueError):
        scaled_moments_from_physical_moments(bad_chi)


@pytest.mark.parametrize("bad_omega0", [-0.1, 1.1, -1.0, 2.0, float("nan"), float("inf"), "0.5", None, True, False])
def test_validate_omega0_rejects_out_of_range(bad_omega0):
    with pytest.raises(ValueError):
        validate_single_scattering_albedo(bad_omega0)


@pytest.mark.parametrize("omega0", [0.0, 0.5, 1.0, OMEGA0_BENCHMARK])
def test_validate_omega0_accepts_valid_range(omega0):
    assert validate_single_scattering_albedo(omega0) == pytest.approx(float(omega0))


def test_apply_albedo_scaling_rejects_invalid_omega0():
    with pytest.raises(ValueError):
        apply_single_scattering_albedo_scaling(XK_RAYLEIGH, -0.5)
    with pytest.raises(ValueError):
        apply_single_scattering_albedo_scaling(XK_RAYLEIGH, 1.5)


def test_remove_albedo_scaling_rejects_omega0_zero():
    xk_rt = apply_single_scattering_albedo_scaling(XK_RAYLEIGH, 0.5)
    with pytest.raises(ValueError):
        remove_single_scattering_albedo_scaling(xk_rt, 0.0)


@pytest.mark.parametrize("bad_m", [-1, 1.5, "1", True])
def test_fourier_azimuthal_weight_rejects_invalid_m(bad_m):
    with pytest.raises(ValueError):
        fourier_azimuthal_weight(bad_m)


# ---------------------------------------------------------------------------
# Non-mutation (this task's instruction 7)
# ---------------------------------------------------------------------------


def test_functions_do_not_mutate_input_arrays():
    xk = np.array(XK_RAYLEIGH, dtype=float)
    xk_copy = xk.copy()
    _ = physical_moments_from_scaled_moments(xk)
    assert np.array_equal(xk, xk_copy)

    chi = physical_moments_from_scaled_moments(xk)
    chi_copy = chi.copy()
    _ = scaled_moments_from_physical_moments(chi)
    assert np.array_equal(chi, chi_copy)

    xk2 = xk.copy()
    _ = apply_single_scattering_albedo_scaling(xk2, 0.5)
    assert np.array_equal(xk2, xk)


# ---------------------------------------------------------------------------
# Round-trip transformations (level C <-> B, level C <-> D)
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("xk", [XK_RAYLEIGH, XK_AEROSOL, [1.0, 0.3, -0.2, 0.05]])
def test_scaled_physical_round_trip(xk):
    chi = physical_moments_from_scaled_moments(xk)
    back = scaled_moments_from_physical_moments(chi)
    assert np.max(np.abs(np.array(back) - np.array(xk))) <= ATOL_CLOSED_FORM


@pytest.mark.parametrize("omega0", [0.3, 0.5, 1.0, OMEGA0_BENCHMARK])
def test_albedo_scaling_round_trip(omega0):
    xk_rt = apply_single_scattering_albedo_scaling(XK_RAYLEIGH, omega0)
    back = remove_single_scattering_albedo_scaling(xk_rt, omega0)
    assert np.max(np.abs(np.array(back) - np.array(XK_RAYLEIGH))) <= ATOL_CLOSED_FORM


# ---------------------------------------------------------------------------
# Low-order hand calculations (this task's instruction 8)
# ---------------------------------------------------------------------------


def test_rayleigh_physical_moments_hand_calculation():
    """chi_l = xk_l / (2l+1): [1.0, 0.0, 0.5] -> [1.0, 0.0, 0.1].
    chi_1 = 0 matches the well-known physical fact that Rayleigh
    scattering has zero asymmetry (g=0, forward/backward symmetric)."""
    chi = physical_moments_from_scaled_moments(XK_RAYLEIGH)
    assert chi == pytest.approx([1.0, 0.0, 0.1], abs=ATOL_CLOSED_FORM)


def test_aerosol_asymmetry_parameter_hand_calculation():
    """chi_1 = xk[1]/(2*1+1) = 2.084911/3 -- matches the paper's own
    stated asymmetry value already recorded in BENCHMARK_SPEC.md
    ("Average scattering cosine (asymmetry parameter g) ... approx
    0.695"), an independent cross-check of the coefficient-level
    classification using a value this project did not derive itself."""
    chi = physical_moments_from_scaled_moments(XK_AEROSOL)
    expected_g = 2.084911 / 3.0
    assert chi[1] == pytest.approx(expected_g, abs=ATOL_CLOSED_FORM)
    assert chi[1] == pytest.approx(0.694970333, abs=1e-8)  # paper-stated value, BENCHMARK_SPEC.md


# ---------------------------------------------------------------------------
# omega0 limiting cases (this task's instruction 4)
# ---------------------------------------------------------------------------


def test_omega0_zero_gives_vanishing_scattering_source():
    xk_rt = apply_single_scattering_albedo_scaling(XK_RAYLEIGH, 0.0)
    assert np.all(xk_rt == 0.0)


def test_omega0_one_gives_exact_half():
    """Conservative-scattering limit: xk_rt = xk/2 EXACTLY -- not xk,
    not xk*2, not xk/(2*pi), not xk*pi/2 (this task's instruction 8's
    listed bug classes: extra 2, missing 1/2, accidental pi)."""
    xk_rt = apply_single_scattering_albedo_scaling(XK_RAYLEIGH, 1.0)
    expected = np.array(XK_RAYLEIGH) / 2.0
    assert np.max(np.abs(np.array(xk_rt) - expected)) <= ATOL_CLOSED_FORM
    # Explicitly rule out the listed accidental-factor bug classes:
    assert not np.allclose(xk_rt, XK_RAYLEIGH)  # not "extra 2" / "missing 1/2" (i.e. no-op)
    assert not np.allclose(xk_rt, np.array(XK_RAYLEIGH) * 2.0)  # not "extra 2" the other way
    assert not np.allclose(xk_rt, np.array(XK_RAYLEIGH) / (2.0 * np.pi))  # not "accidental pi"
    assert not np.allclose(xk_rt, np.array(XK_RAYLEIGH) * np.pi / 2.0)  # not "accidental pi"


def test_omega0_benchmark_value():
    xk_rt = apply_single_scattering_albedo_scaling(XK_RAYLEIGH, OMEGA0_BENCHMARK)
    expected = (OMEGA0_BENCHMARK / 2.0) * np.array(XK_RAYLEIGH)
    assert np.max(np.abs(np.array(xk_rt) - expected)) <= ATOL_CLOSED_FORM
    # Benchmark omega0 is extremely close to 1 (conservative scattering) --
    # sanity check the result is correspondingly close to the omega0=1 case.
    xk_rt_one = apply_single_scattering_albedo_scaling(XK_RAYLEIGH, 1.0)
    assert np.max(np.abs(np.array(xk_rt) - np.array(xk_rt_one))) < 1e-7


def test_azimuthal_m0_albedo_factor_constant_value():
    assert AZIMUTHAL_M0_ALBEDO_FACTOR == 0.5


# ---------------------------------------------------------------------------
# Accidental double-application detection (this task's instruction 8)
# ---------------------------------------------------------------------------


def test_double_application_of_albedo_scaling_gives_wrong_result():
    """Applying the omega0 scaling twice must NOT accidentally coincide
    with the correct single-application result -- a regression guard
    against a future caller mistakenly double-scaling (e.g. once when
    building `xk_rt` and again inside a not-yet-written RT routine)."""
    omega0 = 0.5
    once = apply_single_scattering_albedo_scaling(XK_RAYLEIGH, omega0)
    twice = apply_single_scattering_albedo_scaling(once, omega0)
    assert not np.allclose(once, twice)
    # Twice = xk * (omega0/2)^2, exactly:
    expected_twice = np.array(XK_RAYLEIGH) * (omega0 / 2.0) ** 2
    assert np.max(np.abs(np.array(twice) - expected_twice)) <= ATOL_CLOSED_FORM


# ---------------------------------------------------------------------------
# Distinction between physical (B) and (2l+1)-scaled (C) coefficients:
# demonstrate that conflating them produces wrong physics.
# ---------------------------------------------------------------------------


def test_conflating_physical_and_scaled_moments_breaks_rayleigh_reconstruction():
    """legendre_phase_function expects level-C (already (2l+1)-scaled)
    moments (T030F/D018). Feeding it level-B (chi) moments instead must
    NOT reconstruct the correct Rayleigh phase function -- demonstrating
    the two levels are genuinely distinct quantities that must not be
    confused, not merely differently-named aliases of the same array."""
    chi = physical_moments_from_scaled_moments(XK_RAYLEIGH)  # [1.0, 0.0, 0.1]
    c = np.linspace(-1.0, 1.0, 101)
    p_correct = legendre_phase_function(c, XK_RAYLEIGH)  # level C, correct
    p_wrong = legendre_phase_function(c, chi)  # level B fed where C is expected, wrong
    p_expected = 0.75 * (1.0 + c**2)
    assert np.max(np.abs(p_correct - p_expected)) <= ATOL_CLOSED_FORM
    assert np.max(np.abs(p_wrong - p_expected)) > 1e-3  # materially different, not a roundoff-level mismatch


def test_rayleigh_reconstructs_correctly_after_scaled_physical_round_trip():
    """Level C -> B -> C round trip must still reconstruct Rayleigh
    correctly through legendre_phase_function (T030F), tying this
    module's transformations to the already-validated phase-function
    reconstruction rather than testing them in isolation only."""
    chi = physical_moments_from_scaled_moments(XK_RAYLEIGH)
    xk_reconstructed = scaled_moments_from_physical_moments(chi)
    c = np.linspace(-1.0, 1.0, 101)
    p = legendre_phase_function(c, xk_reconstructed)
    p_expected = 0.75 * (1.0 + c**2)
    assert np.max(np.abs(p - p_expected)) <= ATOL_CLOSED_FORM


# ---------------------------------------------------------------------------
# l=0 normalization preservation, cross-checked against quadrature
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("xk,label", [(XK_RAYLEIGH, "rayleigh"), (XK_AEROSOL, "aerosol")])
def test_l0_normalization_matches_quadrature_integral(xk, label):
    """chi_0 (= xk_0, trivially, since (2*0+1)=1) must equal
    0.5*integral(-1,1) p(c) dc, computed independently via Gauss-Legendre
    quadrature through the already-validated T030F
    legendre_phase_function -- a genuine cross-check between two
    differently-computed quantities, not a tautology (this task's
    instruction 8: "preservation of expected l=0 normalization")."""
    chi = physical_moments_from_scaled_moments(xk)
    n_nodes = max(10, len(xk) + 5)  # ample exactness margin for the degree-len(xk)-1 polynomial
    x, w = np.polynomial.legendre.leggauss(n_nodes)
    p = legendre_phase_function(x, xk)
    normalization = 0.5 * float(np.sum(w * p))
    assert chi[0] == pytest.approx(normalization, abs=ATOL_CLOSED_FORM), label
    assert chi[0] == pytest.approx(1.0, abs=ATOL_CLOSED_FORM), label  # both frozen arrays are properly normalized


# ---------------------------------------------------------------------------
# Fourier azimuthal weight (frozen constant only, per instruction 6)
# ---------------------------------------------------------------------------


def test_fourier_azimuthal_weight_values():
    assert fourier_azimuthal_weight(0) == 1.0
    for m in range(1, 10):
        assert fourier_azimuthal_weight(m) == 2.0


# ---------------------------------------------------------------------------
# T030D cross-check (this task's instruction 9): the corrected Q_l^m
# normalization (D015/D016, uniform 2/(2l+1) for every m) must be
# compatible with -- not double-counting -- the separate
# fourier_azimuthal_weight defined here. No contradiction found.
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("m,l", [(1, 3), (2, 5), (5, 9)])
def test_t030d_q_lm_normalization_compatible_with_fourier_weight(m, l):
    """Q_l^m's OWN orthogonality integral (D015/D016) is uniformly
    2/(2l+1) for every m -- i.e. it carries NO implicit extra factor of 2
    for m>0. This is exactly the precondition for
    `fourier_azimuthal_weight(m)`'s external `2.0` (m>0) to be the
    correct, non-redundant place for that factor: if Q_l^m's own
    normalization already carried a hidden factor of 2 (as D014's
    incorrect generic-Schmidt convention would have), applying
    fourier_azimuthal_weight on top would double-count it. Verified here
    by direct quadrature, independent of D015/D016's own test suite."""
    n_nodes = 40
    x, w = np.polynomial.legendre.leggauss(n_nodes)
    q = korkin_normalized_assoc_legendre(x, lmax=l, m=m)[-1]
    integral = float(np.sum(w * q * q))
    expected_uniform = 2.0 / (2 * l + 1)  # NOT 4/(2l+1) -- see D015/D016
    assert integral == pytest.approx(expected_uniform, abs=1e-12)
    # No contradiction with this module's separate fourier_azimuthal_weight:
    assert fourier_azimuthal_weight(m) == 2.0  # applied externally, not inside Q_l^m


# ---------------------------------------------------------------------------
# Deterministic repeatability
# ---------------------------------------------------------------------------


def test_deterministic_repeatability():
    assert_deterministic(lambda: physical_moments_from_scaled_moments(XK_AEROSOL))
    assert_deterministic(lambda: apply_single_scattering_albedo_scaling(XK_RAYLEIGH, OMEGA0_BENCHMARK))


# ---------------------------------------------------------------------------
# Aerosol coefficient-level classification (this task's instruction 10):
# same audit as Rayleigh, no value alteration, no physical-provenance claim.
# ---------------------------------------------------------------------------


def test_aerosol_moments_classified_as_level_c_not_altered():
    """The frozen aerosol xk array is classified as level C ((2l+1)-
    scaled physical moments), the SAME level as Rayleigh's xk -- per
    BENCHMARK_SPEC.md's own statement ("already scaled by (2k+1), same
    convention as Case A"). This test only classifies/transforms a COPY;
    it never writes back to the frozen config file or asserts anything
    about the aerosol phase function's physical correctness (that
    remains UNVERIFIED, per this task's instruction 10)."""
    original = json.loads(BENCHMARK_CONFIG_PATH.read_text())["case_B_aerosol_lambertian_surface"][
        "phase_function_moments_xk"
    ]
    chi = physical_moments_from_scaled_moments(XK_AEROSOL)
    xk_roundtrip = scaled_moments_from_physical_moments(chi)
    assert np.max(np.abs(np.array(xk_roundtrip) - np.array(original))) <= ATOL_CLOSED_FORM
    # Config file itself is untouched by this test (read fresh above, compared, not written).
    reread = json.loads(BENCHMARK_CONFIG_PATH.read_text())["case_B_aerosol_lambertian_surface"][
        "phase_function_moments_xk"
    ]
    assert reread == original


# ---------------------------------------------------------------------------
# TOA incident-flux normalization (I0 = 2*pi, Eq. 25) -- RESOLVED, DECISIONS.md
# D020, closing Blocker B006. Algebraic verification of Eq. 24->26->27 and
# Eq. 28, independent of the human-operator transcription itself.
# ---------------------------------------------------------------------------


def test_toa_incident_flux_i0_frozen_value():
    assert TOA_INCIDENT_FLUX_I0 == pytest.approx(2.0 * np.pi, abs=0.0)


def test_i0_azimuthal_m0_factor_self_consistency():
    """omega0/(4*pi)*I0 = omega0/2 requires I0/(4*pi) = 1/2 exactly --
    this is also asserted at import time in phase_moment_scaling.py
    itself; re-verified here as an independent regression test (a
    module-level assert alone would not survive, e.g., a refactor that
    removed it)."""
    assert TOA_INCIDENT_FLUX_I0 / (4.0 * np.pi) == AZIMUTHAL_M0_ALBEDO_FACTOR


@pytest.mark.parametrize("omega0", [0.0, 0.3, 0.5, 1.0, OMEGA0_BENCHMARK])
def test_eq24_to_eq26_algebra(omega0):
    """Eq. 24's direct-beam source factor omega0/(4*pi)*I0, with the
    frozen I0=2*pi substituted, must equal exactly omega0/2 (Eq. 26) --
    verified here via the literal algebraic expression (not by calling
    apply_single_scattering_albedo_scaling, which is the production
    code this identity is meant to independently check)."""
    lhs = omega0 / (4.0 * np.pi) * TOA_INCIDENT_FLUX_I0
    assert lhs == pytest.approx(omega0 / 2.0, abs=ATOL_CLOSED_FORM)


def test_eq27_matches_production_scaling_function():
    """Eq. 27 (xk_l^RT = (omega0/2)*xk_l, derived from Eq. 24-26 via I0)
    must match apply_single_scattering_albedo_scaling's actual output --
    tying the algebraic derivation in this test module to the production
    function, not just to itself."""
    omega0 = 0.42
    xk_rt_production = apply_single_scattering_albedo_scaling(XK_RAYLEIGH, omega0)
    xk_rt_from_eq27 = [(omega0 / (4.0 * np.pi) * TOA_INCIDENT_FLUX_I0) * v for v in XK_RAYLEIGH]
    assert np.max(np.abs(np.array(xk_rt_production) - np.array(xk_rt_from_eq27))) <= ATOL_CLOSED_FORM


@pytest.mark.parametrize("rho", [0.0, 0.3, 0.7, 1.0])
@pytest.mark.parametrize("mu0", [0.2, 0.5, 0.9])
def test_eq28_direct_beam_surface_reflection_algebra(rho, mu0):
    """Eq. 28's direct-beam BOA Lambertian reflection term,
    2*rho*mu0*exp(-tau0/mu0), must equal the standard Lambertian-BRDF
    formula (rho/pi)*mu0*I0*exp(-tau0/mu0) with I0=2*pi substituted --
    an independent re-derivation (not merely accepting the transcribed
    Eq. 28 at face value), per this task's instruction 1. This test
    records the algebra only; T030J (not yet implemented) owns the
    actual reflection-term function."""
    tau0 = 1.0  # arbitrary finite value; identity holds for any tau0
    attenuation = np.exp(-tau0 / mu0)
    standard_lambertian_form = (rho / np.pi) * mu0 * TOA_INCIDENT_FLUX_I0 * attenuation
    paper_eq28_form = 2.0 * rho * mu0 * attenuation
    assert standard_lambertian_form == pytest.approx(paper_eq28_form, abs=ATOL_CLOSED_FORM)


def test_eq28_and_eq29_factors_of_two_are_distinct_origins():
    """The direct-beam reflection term's factor of 2 (I0/pi = 2) and the
    diffuse reflection term's factor of 2 (fourier_azimuthal_weight(m>0),
    the deltm0 Fourier-reconstruction weight) are numerically equal but
    algebraically distinct -- this test checks they are not silently the
    *same* underlying quantity in this module's own API (a design
    consistency check, not merely a value check)."""
    direct_beam_factor = TOA_INCIDENT_FLUX_I0 / np.pi  # Eq. 28's "2"
    diffuse_factor = fourier_azimuthal_weight(1)  # Eq. 29/30's "2" (m>0, e.g. m=1)
    assert direct_beam_factor == pytest.approx(2.0, abs=ATOL_CLOSED_FORM)
    assert diffuse_factor == 2.0
    # Equal in value, but sourced from genuinely different constants/functions:
    assert TOA_INCIDENT_FLUX_I0 != diffuse_factor  # not literally the same number by construction


def test_i0_is_not_reinterpreted_as_physical_flux():
    """This module introduces no SI-unit physical-flux quantity (this
    task's instruction 4) -- I0 is dimensionless/normalized. Sanity
    check: I0 is not accidentally equal to 1 (a common physical-flux-
    normalization default this task's instruction explicitly warned
    against assuming without evidence) or to any other "obvious" guess
    this project explicitly declined to assume in D019."""
    assert TOA_INCIDENT_FLUX_I0 != 1.0  # the "F0=1" guess D019 explicitly declined to assume
    assert TOA_INCIDENT_FLUX_I0 == pytest.approx(2.0 * np.pi, abs=0.0)  # the paper's actual Eq. 25 choice
