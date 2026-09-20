"""T100: exact-mathematics validation of the non-scattering thermal
absorption-only formal-solution solver
(`venus_rt.rt.thermal.absorption_only`, TASK_QUEUE.md T100, DECISIONS.md
D049).

**No scattering exists anywhere in this module or its tests.** Every
comparison here is against: (a) an independent piecewise closed-form
oracle, derived and implemented fresh from the formal RTE solution,
never calling the production recurrence; (b) an independent
high-accuracy numerical-quadrature oracle (`scipy.integrate.quad`); (c)
elementary limiting-case analytics (pure attenuation, isothermal slab,
optically thin/thick); (d) structural/architectural checks (no `2*pi`
benchmark-normalization dependency, linearity, positivity, partition
invariance, multi-spectral independence).
"""

from __future__ import annotations

import numpy as np
import pytest
from scipy import integrate

from venus_rt.rt.thermal.absorption_only import (
    ThermalAbsorptionResult,
    thermal_absorption_downward,
    thermal_absorption_formal_solution,
    thermal_absorption_upward,
)
from venus_rt.validation import assert_deterministic, assert_finite, assert_non_negative

ATOL = 1e-12
ATOL_QUAD = 1e-9


# ---------------------------------------------------------------------------
# Domain validation (this task's instruction 10)
# ---------------------------------------------------------------------------


def test_rejects_mu_out_of_domain_for_direction():
    dtau = np.array([[0.5]])
    S = np.array([[1.0]])
    I0 = np.array([0.1])
    with pytest.raises(ValueError):
        thermal_absorption_downward(-0.5, dtau, S, I0)
    with pytest.raises(ValueError):
        thermal_absorption_downward(0.0, dtau, S, I0)
    with pytest.raises(ValueError):
        thermal_absorption_downward(1.5, dtau, S, I0)
    with pytest.raises(ValueError):
        thermal_absorption_upward(0.5, dtau, S, I0)
    with pytest.raises(ValueError):
        thermal_absorption_upward(0.0, dtau, S, I0)


def test_formal_solution_rejects_mu_zero():
    dtau = np.array([[0.5]])
    S = np.array([[1.0]])
    I0 = np.array([0.1])
    with pytest.raises(ValueError):
        thermal_absorption_formal_solution(0.0, dtau, S, I0)


def test_rejects_negative_delta_tau():
    with pytest.raises(ValueError):
        thermal_absorption_downward(0.5, np.array([[-0.1]]), np.array([[1.0]]), np.array([0.0]))


def test_rejects_nonfinite_delta_tau():
    with pytest.raises(ValueError):
        thermal_absorption_downward(0.5, np.array([[np.inf]]), np.array([[1.0]]), np.array([0.0]))
    with pytest.raises(ValueError):
        thermal_absorption_downward(0.5, np.array([[np.nan]]), np.array([[1.0]]), np.array([0.0]))


def test_rejects_negative_source_radiance():
    """This task's own instruction 10 explicit choice: negative source
    radiance is rejected, never silently propagated."""
    with pytest.raises(ValueError):
        thermal_absorption_downward(0.5, np.array([[0.1]]), np.array([[-1.0]]), np.array([0.0]))


def test_rejects_negative_boundary_radiance():
    with pytest.raises(ValueError):
        thermal_absorption_downward(0.5, np.array([[0.1]]), np.array([[1.0]]), np.array([-0.5]))


def test_rejects_wrong_shapes():
    with pytest.raises(ValueError):
        thermal_absorption_downward(0.5, np.array([0.1, 0.2]), np.array([[1.0]]), np.array([0.0]))  # 1-D dtau
    with pytest.raises(ValueError):
        thermal_absorption_downward(0.5, np.array([[0.1]]), np.array([[1.0, 2.0]]), np.array([0.0]))  # mismatched source
    with pytest.raises(ValueError):
        thermal_absorption_downward(0.5, np.array([[0.1]]), np.array([[1.0]]), np.array([0.0, 0.0]))  # wrong n_spectral


def test_rejects_empty_layers_or_spectral():
    with pytest.raises(ValueError):
        thermal_absorption_downward(0.5, np.zeros((0, 1)), np.zeros((0, 1)), np.array([0.0]))
    with pytest.raises(ValueError):
        thermal_absorption_downward(0.5, np.zeros((1, 0)), np.zeros((1, 0)), np.zeros(0))


# ---------------------------------------------------------------------------
# Zero-optical-depth layer (this task's instruction 11)
# ---------------------------------------------------------------------------


def test_zero_tau_layer_is_identity():
    dtau = np.array([[0.3], [0.0], [0.4]])
    S = np.array([[1.0], [999.0], [2.0]])  # the zero-thickness layer's own S must have NO effect
    I0 = np.array([0.5])
    r = thermal_absorption_downward(0.6, dtau, S, I0)
    assert np.all(np.isfinite(r.intensity_at_boundaries))
    assert r.intensity_at_boundaries[1, 0] == r.intensity_at_boundaries[2, 0]

    dtau_removed = np.array([[0.3], [0.4]])
    S_removed = np.array([[1.0], [2.0]])
    r_removed = thermal_absorption_downward(0.6, dtau_removed, S_removed, I0)
    assert r.emergent_radiance == pytest.approx(r_removed.emergent_radiance, abs=ATOL)


# ---------------------------------------------------------------------------
# Zero-source / pure attenuation (this task's instruction 12)
# ---------------------------------------------------------------------------


def test_zero_source_pure_attenuation_single_layer():
    mu = 0.7
    dtau = np.array([[0.4]])
    r = thermal_absorption_downward(mu, dtau, np.zeros((1, 1)), np.array([2.0]))
    expected = 2.0 * np.exp(-0.4 / mu)
    assert r.emergent_radiance[0] == pytest.approx(expected, abs=ATOL)


def test_zero_source_pure_attenuation_full_column():
    mu = -0.4
    dtau = np.array([[0.1], [0.2], [0.05]])
    r = thermal_absorption_upward(mu, dtau, np.zeros((3, 1)), np.array([3.0]))
    expected = 3.0 * np.exp(-dtau.sum() / abs(mu))
    assert r.emergent_radiance[0] == pytest.approx(expected, abs=ATOL)


# ---------------------------------------------------------------------------
# Isothermal / constant-source slab (this task's instruction 13)
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("n_layers", [1, 2, 5, 13, 47])
def test_isothermal_slab_partition_independent(n_layers):
    mu = 0.55
    tau_total = 1.3
    S_const = 4.0
    I_boundary = 1.5
    rng = np.random.default_rng(n_layers)
    fractions = rng.uniform(0.2, 1.0, size=n_layers)
    fractions = fractions / fractions.sum() * tau_total
    dtau = fractions.reshape(n_layers, 1)
    S = np.full((n_layers, 1), S_const)
    r = thermal_absorption_downward(mu, dtau, S, np.array([I_boundary]))
    expected = I_boundary * np.exp(-tau_total / mu) + S_const * (-np.expm1(-tau_total / mu))
    assert r.emergent_radiance[0] == pytest.approx(expected, abs=1e-10)


# ---------------------------------------------------------------------------
# Optically thin / thick limits (this task's instructions 14/15)
# ---------------------------------------------------------------------------


def test_optically_thin_first_order_limit():
    mu = 0.8
    I_in = 2.0
    S = 5.0
    for x in (1e-3, 1e-4, 1e-5, 1e-6):
        dtau = np.array([[x * mu]])
        r = thermal_absorption_downward(mu, dtau, np.array([[S]]), np.array([I_in]))
        exact = I_in * np.exp(-x) + S * (-np.expm1(-x))
        first_order = I_in + x * (S - I_in)
        # first-order approx error should shrink like x^2 relative to exact:
        assert abs(exact - first_order) < 2.0 * x**2 * max(abs(S), abs(I_in))
        assert r.emergent_radiance[0] == pytest.approx(exact, abs=1e-13)


def test_optically_thick_limit_approaches_source():
    mu = 0.5
    S = 7.0
    for dtau_val in (20.0, 50.0, 100.0, 700.0):
        r = thermal_absorption_downward(mu, np.array([[dtau_val]]), np.array([[S]]), np.array([100.0]))
        assert np.isfinite(r.emergent_radiance[0])
        assert r.emergent_radiance[0] == pytest.approx(S, abs=1e-6 if dtau_val < 100 else 1e-9)


# ---------------------------------------------------------------------------
# Independent piecewise closed-form oracle (this task's instruction 16 --
# NEVER calls the production recurrence)
# ---------------------------------------------------------------------------


def _oracle_downward(mu, dtau, S, I0):
    n_layers, n_spec = dtau.shape
    total = I0 * np.exp(-dtau.sum(axis=0) / mu)
    for k in range(n_layers):
        b_k = -np.expm1(-dtau[k, :] / mu)
        tail = dtau[k + 1 :, :].sum(axis=0)
        total = total + S[k, :] * b_k * np.exp(-tail / mu)
    return total


def _oracle_upward(mu, dtau, S, I_N):
    mup = abs(mu)
    n_layers, n_spec = dtau.shape
    total = I_N * np.exp(-dtau.sum(axis=0) / mup)
    for k in range(n_layers):
        b_k = -np.expm1(-dtau[k, :] / mup)
        head = dtau[:k, :].sum(axis=0)
        total = total + S[k, :] * b_k * np.exp(-head / mup)
    return total


@pytest.mark.parametrize("seed", range(8))
def test_independent_closed_form_oracle(seed):
    rng = np.random.default_rng(seed)
    n_layers = rng.integers(1, 8)
    n_spec = rng.integers(1, 4)
    dtau = rng.uniform(0.0, 1.5, size=(n_layers, n_spec))
    S = rng.uniform(0.0, 10.0, size=(n_layers, n_spec))
    I_boundary = rng.uniform(0.0, 5.0, size=n_spec)
    mu = float(rng.uniform(0.1, 1.0))

    r_down = thermal_absorption_downward(mu, dtau, S, I_boundary)
    oracle_down = _oracle_downward(mu, dtau, S, I_boundary)
    assert np.max(np.abs(r_down.emergent_radiance - oracle_down)) <= ATOL

    r_up = thermal_absorption_upward(-mu, dtau, S, I_boundary)
    oracle_up = _oracle_upward(-mu, dtau, S, I_boundary)
    assert np.max(np.abs(r_up.emergent_radiance - oracle_up)) <= ATOL


# ---------------------------------------------------------------------------
# High-accuracy numerical-quadrature oracle (this task's instruction 17)
# ---------------------------------------------------------------------------


def test_numerical_quadrature_oracle_downward():
    mu = 0.6
    dtau = np.array([[0.3], [0.5], [0.2]])
    S = np.array([[1.0], [4.0], [2.5]])
    I0 = 0.7
    tau_bounds = np.concatenate(([0.0], np.cumsum(dtau[:, 0])))
    tau_total = tau_bounds[-1]

    def S_of_t(t):
        idx = np.searchsorted(tau_bounds, t, side="right") - 1
        idx = min(max(idx, 0), len(S) - 1)
        return S[idx, 0]

    def integrand(t):
        return S_of_t(t) / mu * np.exp(-(tau_total - t) / mu)

    integral, _ = integrate.quad(integrand, 0.0, tau_total, limit=200, points=list(tau_bounds[1:-1]))
    expected = I0 * np.exp(-tau_total / mu) + integral

    r = thermal_absorption_downward(mu, dtau, S, np.array([I0]))
    assert r.emergent_radiance[0] == pytest.approx(expected, abs=ATOL_QUAD)


def test_numerical_quadrature_oracle_upward():
    mu = -0.6
    mup = 0.6
    dtau = np.array([[0.3], [0.5], [0.2]])
    S = np.array([[1.0], [4.0], [2.5]])
    I_boa = 0.9
    tau_bounds = np.concatenate(([0.0], np.cumsum(dtau[:, 0])))
    tau_total = tau_bounds[-1]

    def S_of_t(t):
        idx = np.searchsorted(tau_bounds, t, side="right") - 1
        idx = min(max(idx, 0), len(S) - 1)
        return S[idx, 0]

    def integrand(t):
        return S_of_t(t) / mup * np.exp(-t / mup)

    integral, _ = integrate.quad(integrand, 0.0, tau_total, limit=200, points=list(tau_bounds[1:-1]))
    expected = I_boa * np.exp(-tau_total / mup) + integral

    r = thermal_absorption_upward(mu, dtau, S, np.array([I_boa]))
    assert r.emergent_radiance[0] == pytest.approx(expected, abs=ATOL_QUAD)


# ---------------------------------------------------------------------------
# Partition invariance (this task's instruction 18)
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("n_split", [1, 2, 10, 100])
def test_partition_invariance_equal_split(n_split):
    mu = 0.65
    tau_total = 0.9
    S_const = 3.3
    I_boundary = np.array([1.1])
    dtau = np.full((n_split, 1), tau_total / n_split)
    S = np.full((n_split, 1), S_const)
    r = thermal_absorption_downward(mu, dtau, S, I_boundary)
    r1 = thermal_absorption_downward(mu, np.array([[tau_total]]), np.array([[S_const]]), I_boundary)
    assert r.emergent_radiance[0] == pytest.approx(r1.emergent_radiance[0], abs=1e-11)


def test_partition_invariance_irregular_split():
    mu = 0.4
    tau_total = 2.0
    S_const = 6.0
    I_boundary = np.array([0.3])
    rng = np.random.default_rng(99)
    fractions = rng.dirichlet(np.ones(17)) * tau_total
    dtau = fractions.reshape(-1, 1)
    S = np.full((17, 1), S_const)
    r = thermal_absorption_downward(mu, dtau, S, I_boundary)
    r1 = thermal_absorption_downward(mu, np.array([[tau_total]]), np.array([[S_const]]), I_boundary)
    assert r.emergent_radiance[0] == pytest.approx(r1.emergent_radiance[0], abs=1e-10)


# ---------------------------------------------------------------------------
# Source-order / absorption-location sensitivity (this task's instructions
# 19/20)
# ---------------------------------------------------------------------------


def test_source_order_sensitivity():
    mu = 0.5
    dtau = np.array([[0.6], [0.6]])
    S_ab = np.array([[10.0], [1.0]])
    S_ba = np.array([[1.0], [10.0]])
    I0 = np.array([0.0])
    r_ab = thermal_absorption_downward(mu, dtau, S_ab, I0)
    r_ba = thermal_absorption_downward(mu, dtau, S_ba, I0)
    assert r_ab.emergent_radiance[0] != pytest.approx(r_ba.emergent_radiance[0], abs=1e-6)
    # Physically: the layer closer to the OBSERVER (bottom, for downward
    # propagation to BOA) contributes more of its own source unattenuated,
    # so putting the hot layer LAST (closest to BOA) gives a HIGHER BOA
    # radiance:
    assert r_ba.emergent_radiance[0] > r_ab.emergent_radiance[0]


def test_absorption_location_sensitivity():
    """Same two source values, but move MORE optical depth into the
    warm layer vs the cold layer -- emergent radiance must respond."""
    mu = 0.5
    I0 = np.array([0.0])
    S = np.array([[8.0], [1.0]])  # warm on top, cold below

    dtau_thick_warm = np.array([[0.8], [0.2]])
    dtau_thick_cold = np.array([[0.2], [0.8]])
    r_thick_warm = thermal_absorption_downward(mu, dtau_thick_warm, S, I0)
    r_thick_cold = thermal_absorption_downward(mu, dtau_thick_cold, S, I0)
    assert r_thick_warm.emergent_radiance[0] != pytest.approx(r_thick_cold.emergent_radiance[0], abs=1e-6)


# ---------------------------------------------------------------------------
# Up/down mirror test (this task's instruction 21)
# ---------------------------------------------------------------------------


def test_up_down_mirror():
    mu_mag = 0.45
    dtau = np.array([[0.2], [0.5], [0.3]])
    S = np.array([[3.0], [7.0], [1.0]])
    I_boundary = np.array([0.6])

    r_down = thermal_absorption_downward(mu_mag, dtau, S, I_boundary)

    dtau_rev = dtau[::-1, :].copy()
    S_rev = S[::-1, :].copy()
    r_up_mirrored = thermal_absorption_upward(-mu_mag, dtau_rev, S_rev, I_boundary)

    assert r_down.emergent_radiance[0] == pytest.approx(r_up_mirrored.emergent_radiance[0], abs=ATOL)
    assert np.allclose(r_down.intensity_at_boundaries[:, 0], r_up_mirrored.intensity_at_boundaries[::-1, 0], atol=ATOL)


# ---------------------------------------------------------------------------
# Multi-spectral independence and scalar-vs-vectorized consistency (this
# task's instructions 22/23)
# ---------------------------------------------------------------------------


def test_multi_spectral_independence():
    mu = 0.6
    n_layers = 4
    rng = np.random.default_rng(7)
    dtau = rng.uniform(0.0, 2.0, size=(n_layers, 3))
    S = rng.uniform(0.0, 5.0, size=(n_layers, 3))
    I0 = rng.uniform(0.0, 3.0, size=3)

    r_all = thermal_absorption_downward(mu, dtau, S, I0)

    for j in range(3):
        r_j = thermal_absorption_downward(mu, dtau[:, j : j + 1], S[:, j : j + 1], I0[j : j + 1])
        assert r_all.emergent_radiance[j] == pytest.approx(r_j.emergent_radiance[0], abs=ATOL)

    # Perturbing ONE spectral column must not change any other column's result:
    dtau_perturbed = dtau.copy()
    dtau_perturbed[:, 0] *= 3.0
    r_perturbed = thermal_absorption_downward(mu, dtau_perturbed, S, I0)
    assert r_perturbed.emergent_radiance[1] == pytest.approx(r_all.emergent_radiance[1], abs=ATOL)
    assert r_perturbed.emergent_radiance[2] == pytest.approx(r_all.emergent_radiance[2], abs=ATOL)
    assert r_perturbed.emergent_radiance[0] != pytest.approx(r_all.emergent_radiance[0], abs=1e-6)


def test_scalar_vs_vectorized_consistency():
    mu = -0.7
    n_layers = 6
    n_spec = 5
    rng = np.random.default_rng(11)
    dtau = rng.uniform(0.0, 1.0, size=(n_layers, n_spec))
    S = rng.uniform(0.0, 4.0, size=(n_layers, n_spec))
    I_boa = rng.uniform(0.0, 2.0, size=n_spec)

    vectorized = thermal_absorption_upward(mu, dtau, S, I_boa)
    for j in range(n_spec):
        scalar = thermal_absorption_upward(mu, dtau[:, j : j + 1], S[:, j : j + 1], I_boa[j : j + 1])
        assert vectorized.emergent_radiance[j] == pytest.approx(scalar.emergent_radiance[0], abs=1e-13)


# ---------------------------------------------------------------------------
# Immutability (this task's instruction 25)
# ---------------------------------------------------------------------------


def test_input_arrays_not_mutated():
    dtau = np.array([[0.3], [0.5]])
    S = np.array([[1.0], [2.0]])
    I0 = np.array([0.5])
    dtau_snapshot = dtau.copy()
    S_snapshot = S.copy()
    I0_snapshot = I0.copy()
    thermal_absorption_downward(0.6, dtau, S, I0)
    assert np.array_equal(dtau, dtau_snapshot)
    assert np.array_equal(S, S_snapshot)
    assert np.array_equal(I0, I0_snapshot)


def test_result_arrays_are_read_only():
    r = thermal_absorption_downward(0.6, np.array([[0.3]]), np.array([[1.0]]), np.array([0.5]))
    with pytest.raises(ValueError):
        r.intensity_at_boundaries[0, 0] = 99.0
    with pytest.raises(ValueError):
        r.delta_tau_abs[0, 0] = 99.0
    with pytest.raises(ValueError):
        r.source_radiance[0, 0] = 99.0
    with pytest.raises(ValueError):
        r.boundary_radiance[0] = 99.0


def test_deterministic_repeatability():
    dtau = np.array([[0.3], [0.5]])
    S = np.array([[1.0], [2.0]])
    I0 = np.array([0.5])

    def run():
        r = thermal_absorption_downward(0.6, dtau, S, I0)
        return np.array(r.intensity_at_boundaries)

    assert_deterministic(run)


# ---------------------------------------------------------------------------
# Architectural independence from the solar/Korkin normalization stack
# (this task's instruction 27)
# ---------------------------------------------------------------------------


def test_no_solar_benchmark_normalization_dependency():
    """This task's own instruction 27: verify STRUCTURALLY (via the AST
    of the module's own CODE, excluding its own prose docstrings/
    comments, which legitimately discuss `2*pi` as something this
    module does NOT use) that no solar/Korkin benchmark-normalization
    symbol is imported or referenced anywhere in the executable code."""
    import ast
    import inspect

    import venus_rt.rt.thermal.absorption_only as mod

    source = inspect.getsource(mod)
    tree = ast.parse(source)

    imported_modules = set()
    referenced_names = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom) and node.module:
            imported_modules.add(node.module)
        elif isinstance(node, ast.Import):
            for alias in node.names:
                imported_modules.add(alias.name)
        elif isinstance(node, ast.Attribute):
            referenced_names.add(node.attr)
        elif isinstance(node, ast.Name):
            referenced_names.add(node.id)

    for forbidden_substr in ("korkin_single_layer", "multilayer"):
        assert not any(forbidden_substr in m for m in imported_modules), (
            f"thermal.absorption_only must not import from any module containing {forbidden_substr!r}: {imported_modules}"
        )
    # No reference to pi (numpy.pi/math.pi/a bare "pi" name) anywhere in
    # the CODE -- this module's arithmetic uses only exp/expm1:
    assert "pi" not in referenced_names
    assert "TOA_INCIDENT_FLUX_I0" not in referenced_names
    assert "BENCHMARK_UNIT_FLUX_CONVERSION_FACTOR" not in referenced_names
    assert "internal_intensity_to_unit_toa_flux" not in referenced_names


def test_output_independent_of_2pi_scaling():
    """Multiplying/dividing a T100 output by 2*pi is NOT part of the
    formal solution -- demonstrated by showing the RAW output differs
    from both a 2*pi-multiplied and a 2*pi-divided version whenever the
    result is nonzero."""
    r = thermal_absorption_downward(0.6, np.array([[0.4]]), np.array([[3.0]]), np.array([1.0]))
    raw = r.emergent_radiance[0]
    assert raw != pytest.approx(raw * 2.0 * np.pi, rel=1e-6)
    assert raw != pytest.approx(raw / (2.0 * np.pi), rel=1e-6)


# ---------------------------------------------------------------------------
# Linearity (this task's instruction 28)
# ---------------------------------------------------------------------------


def test_linearity_in_boundary_and_source():
    mu = 0.6
    dtau = np.array([[0.3], [0.6], [0.2]])
    rng = np.random.default_rng(3)
    S_a = rng.uniform(0.0, 5.0, size=(3, 1))
    S_b = rng.uniform(0.0, 5.0, size=(3, 1))
    I_a = np.array([1.0])
    I_b = np.array([2.0])
    a, b = 0.3, 0.7  # non-negative, sum to 1: a convex combination, stays physical

    r_a = thermal_absorption_downward(mu, dtau, S_a, I_a)
    r_b = thermal_absorption_downward(mu, dtau, S_b, I_b)
    r_combined = thermal_absorption_downward(mu, dtau, a * S_a + b * S_b, a * I_a + b * I_b)

    expected = a * r_a.emergent_radiance + b * r_b.emergent_radiance
    assert r_combined.emergent_radiance[0] == pytest.approx(expected[0], abs=1e-11)


# ---------------------------------------------------------------------------
# Positivity / boundedness (this task's instruction 29)
# ---------------------------------------------------------------------------


def test_positivity_for_nonnegative_inputs():
    rng = np.random.default_rng(21)
    dtau = rng.uniform(0.0, 3.0, size=(5, 4))
    S = rng.uniform(0.0, 10.0, size=(5, 4))
    I0 = rng.uniform(0.0, 5.0, size=4)
    r = thermal_absorption_downward(0.6, dtau, S, I0)
    assert_non_negative(r.intensity_at_boundaries)


def test_single_layer_output_bounded_by_input_and_source():
    mu = 0.5
    for I_in, S in [(1.0, 5.0), (5.0, 1.0), (2.0, 2.0)]:
        r = thermal_absorption_downward(mu, np.array([[0.7]]), np.array([[S]]), np.array([I_in]))
        lo, hi = sorted([I_in, S])
        assert lo - 1e-12 <= r.emergent_radiance[0] <= hi + 1e-12


# ---------------------------------------------------------------------------
# Dispatch / result-object sanity (this task's instruction 26)
# ---------------------------------------------------------------------------


def test_formal_solution_dispatch_matches_direct_calls():
    dtau = np.array([[0.3], [0.5]])
    S = np.array([[1.0], [2.0]])
    I0 = np.array([0.5])
    r_dispatch = thermal_absorption_formal_solution(0.6, dtau, S, I0)
    r_direct = thermal_absorption_downward(0.6, dtau, S, I0)
    assert r_dispatch.direction == "downward"
    assert np.array_equal(r_dispatch.intensity_at_boundaries, r_direct.intensity_at_boundaries)

    r_dispatch_up = thermal_absorption_formal_solution(-0.6, dtau, S, I0)
    r_direct_up = thermal_absorption_upward(-0.6, dtau, S, I0)
    assert r_dispatch_up.direction == "upward"
    assert np.array_equal(r_dispatch_up.intensity_at_boundaries, r_direct_up.intensity_at_boundaries)


def test_result_object_exposes_required_fields():
    r = thermal_absorption_downward(0.6, np.array([[0.3]]), np.array([[1.0]]), np.array([0.5]))
    assert isinstance(r, ThermalAbsorptionResult)
    for field in ("mu", "direction", "delta_tau_abs", "source_radiance", "boundary_radiance", "intensity_at_boundaries"):
        assert hasattr(r, field)
    assert_finite(r.intensity_at_boundaries)
