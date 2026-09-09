"""T020 (V1, VALIDATION_MATRIX.md): validate `absorbing_slab_intensity`
against the independently hand-derived analytic Beer-Lambert solution
``I0 * exp(-tau/mu)``.

"Independent" here means: the reference value in every test below is
computed with Python's *standard-library* `math.exp` in a short expression
written directly in this test file — a different code path from the
implementation under test, which uses `numpy` internally (and reuses the
T010 `beer_lambert_transmittance` kernel). Both evaluate the same closed
form, so they are expected to agree to within floating-point noise, not
some looser physically-motivated tolerance — see the pre-registered
rtol=1e-12 rationale in VALIDATION_MATRIX.md V1 and DECISIONS.md D009.

No numerical discretisation is used by the implementation (it is the exact
closed-form expression), so there is no convergence study here (CLAUDE.md
instruction: do not invent a fake one to populate V0.3/V0.4).
"""

import math

import numpy as np
import pytest

from venus_rt.rt import absorbing_slab_intensity
from venus_rt.validation import assert_deterministic, assert_finite, assert_non_negative

# Pre-registered in VALIDATION_MATRIX.md V1 before this comparison was run.
RTOL = 1e-12


def _independent_reference(i0, tau, mu):
    """Hand-derived reference using Python's stdlib math.exp — a separate
    code path from the implementation under test (which uses numpy)."""
    return i0 * math.exp(-tau / mu)


# (intensity_incident, optical_depth, mu) covering: tau=0; optically thin;
# tau ~ 1; optically thick; multiple positive mu values.
CASE_MATRIX = [
    (1.0, 0.0, 1.0),  # tau = 0 (zero-optical-depth limit)
    (1.0, 0.0, 0.3),  # tau = 0 at oblique mu
    (2.5, 1e-6, 1.0),  # optically thin
    (2.5, 1e-3, 0.5),  # optically thin, oblique
    (1.0, 1.0, 1.0),  # tau ~ 1, normal incidence
    (3.0, 1.0, 0.5),  # tau ~ 1, oblique
    (1.0, 0.97, 0.83),  # tau ~ 1, arbitrary mu
    (1.0, 20.0, 1.0),  # optically thick
    (5.0, 50.0, 0.2),  # optically thick, oblique (large effective tau)
    (1.0, 1000.0, 1.0),  # far past double-precision underflow
]


@pytest.mark.parametrize("i0,tau,mu", CASE_MATRIX)
def test_matches_independent_analytic_reference(i0, tau, mu):
    expected = _independent_reference(i0, tau, mu)
    actual = float(absorbing_slab_intensity(i0, tau, mu))
    if expected == 0.0:
        assert actual == 0.0
    else:
        assert actual == pytest.approx(expected, rel=RTOL)


def test_array_inputs_match_elementwise_independent_reference():
    i0 = 2.0
    taus = np.array([0.0, 1e-3, 1.0, 20.0, 1000.0])
    mu = 0.6
    expected = np.array([_independent_reference(i0, t, mu) for t in taus])
    actual = absorbing_slab_intensity(i0, taus, mu)
    np.testing.assert_allclose(actual, expected, rtol=RTOL, atol=0.0)


def test_broadcasting_over_multiple_mu_values():
    i0 = 1.0
    tau = 1.0
    mus = np.array([1.0, 0.5, 0.1, 0.83])
    expected = np.array([_independent_reference(i0, tau, m) for m in mus])
    actual = absorbing_slab_intensity(i0, tau, mus)
    np.testing.assert_allclose(actual, expected, rtol=RTOL, atol=0.0)


# --- Physical limits (instruction 7) ---------------------------------------


def test_zero_optical_depth_limit_gives_exact_incident_intensity():
    # tau -> 0 gives I -> I0, exactly (exp(0) == 1.0 exactly).
    assert absorbing_slab_intensity(3.7, 0.0, 0.42) == pytest.approx(3.7, rel=0, abs=0)


def test_increasing_tau_never_increases_intensity():
    i0, mu = 1.0, 0.6
    taus = np.linspace(0.0, 30.0, 50)
    values = np.array([absorbing_slab_intensity(i0, t, mu) for t in taus])
    assert np.all(np.diff(values) <= 0.0)


def test_decreasing_mu_at_fixed_tau_increases_attenuation():
    i0, tau = 1.0, 2.0
    mus = np.array([1.0, 0.8, 0.5, 0.3, 0.1])  # decreasing
    values = np.array([absorbing_slab_intensity(i0, tau, m) for m in mus])
    # Smaller mu -> longer slant path (tau/mu larger) -> more attenuation
    # -> smaller transmitted intensity, so `values` must be increasing as
    # mu decreases along this array (i.e. strictly decreasing as written,
    # since mus is itself decreasing).
    assert np.all(np.diff(values) < 0.0)


def test_very_large_tau_gives_exact_zero_not_negative_or_nonfinite():
    result = absorbing_slab_intensity(1.0, 1e6, 1.0)
    assert_finite(result)
    assert_non_negative(result)
    assert float(result) == 0.0


# --- T010 invariant-utility reuse (instruction 5) ---------------------------


def test_output_is_non_negative_for_physical_inputs():
    i0s = np.array([0.0, 1.0, 3.7, 1e10])
    taus = np.array([0.0, 0.5, 5.0, 1000.0])
    mus = np.array([1.0, 0.7, 0.2, 0.99])
    result = absorbing_slab_intensity(i0s, taus, mus)
    assert_non_negative(result)


def test_output_is_finite_across_the_case_matrix():
    for i0, tau, mu in CASE_MATRIX:
        assert_finite(absorbing_slab_intensity(i0, tau, mu))


def test_deterministic_repeatability():
    assert_deterministic(lambda: absorbing_slab_intensity(1.0, 2.0, 0.5))


# --- Invalid-input rejection (instruction 3) --------------------------------


def test_mu_zero_is_rejected():
    with pytest.raises(ValueError):
        absorbing_slab_intensity(1.0, 1.0, 0.0)


def test_negative_mu_is_rejected():
    with pytest.raises(ValueError):
        absorbing_slab_intensity(1.0, 1.0, -0.5)


def test_negative_optical_depth_is_rejected():
    with pytest.raises(ValueError):
        absorbing_slab_intensity(1.0, -1.0, 0.5)


def test_non_finite_intensity_is_rejected():
    with pytest.raises(ValueError):
        absorbing_slab_intensity(np.nan, 1.0, 0.5)
    with pytest.raises(ValueError):
        absorbing_slab_intensity(np.inf, 1.0, 0.5)


def test_non_finite_optical_depth_is_rejected():
    with pytest.raises(ValueError):
        absorbing_slab_intensity(1.0, np.nan, 0.5)


def test_non_finite_mu_is_rejected():
    with pytest.raises(ValueError):
        absorbing_slab_intensity(1.0, 1.0, np.nan)


def test_invalid_mu_is_rejected_not_silently_clipped():
    # mu = -0.5 must raise, and must NOT be silently clamped to some valid
    # value (e.g. treated as +0.5 or as mu=1.0) and evaluated anyway.
    with pytest.raises(ValueError):
        absorbing_slab_intensity(1.0, 1.0, -0.5)
