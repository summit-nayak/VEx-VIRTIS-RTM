"""T040F: unit, invariant, and reduction tests for layer-varying
Fourier diffuse-scattering operators
(`venus_rt.rt.multilayer.fourier_scattering`, TASK_QUEUE.md T040F,
`tests/korkin/MULTILAYER_BENCHMARK_SPEC.md` §11/§13/§16).

**Operator construction only** -- no intensity sweeps, iteration, or
source-function integration are exercised anywhere in this module
(T040G onward). Four-case benchmark-scale checks live in
`test_multilayer_fourier_scattering_benchmark.py`.
"""

from __future__ import annotations

import numpy as np
import pytest

from venus_rt.rt.korkin_single_layer.diffuse_scattering_operator import (
    build_diffuse_scattering_operator_rt,
    build_phase_fourier_matrix_rt,
)
from venus_rt.rt.korkin_single_layer.legendre import korkin_normalized_assoc_legendre
from venus_rt.rt.korkin_single_layer.phase_moment_scaling import (
    apply_single_scattering_albedo_scaling,
    fourier_azimuthal_weight,
)
from venus_rt.rt.korkin_single_layer.quadrature import double_gauss_hemisphere_quadrature
from venus_rt.rt.multilayer.element_grid import multilayer_element_grid
from venus_rt.rt.multilayer.fourier_scattering import (
    LayerFourierScatteringOperator,
    MultilayerFourierOperatorLibrary,
    layer_fourier_scattering_operator,
    layer_gs_truncated_moment_count,
    multilayer_fourier_operator_library,
)
from venus_rt.rt.multilayer.vertical_profile import (
    lambertian_surface,
    phase_moment_library,
    shared_phase_moment_library,
    vertical_profile,
)

RAYLEIGH_XK = [1.0, 0.0, 0.5]


def _profile(
    delta_tau_rayleigh_scat,
    delta_tau_aerosol_scat=None,
    delta_tau_aerosol_abs=None,
    delta_tau_gas_abs=None,
    aerosol_moments=None,
    rho=0.0,
):
    n = len(delta_tau_rayleigh_scat)
    if delta_tau_aerosol_scat is None:
        delta_tau_aerosol_scat = [0.0] * n
    if delta_tau_aerosol_abs is None:
        delta_tau_aerosol_abs = [0.0] * n
    if delta_tau_gas_abs is None:
        delta_tau_gas_abs = [0.0] * n
    rayleigh_lib = (
        shared_phase_moment_library(RAYLEIGH_XK, n) if any(t > 0 for t in delta_tau_rayleigh_scat) else None
    )
    aerosol_lib = None
    if any(t > 0 for t in delta_tau_aerosol_scat):
        moments = aerosol_moments if aerosol_moments is not None else [1.0, 0.3]
        aerosol_lib = shared_phase_moment_library(moments, n)
    altitude_km = list(np.linspace(10.0, 0.0, n + 1))
    return vertical_profile(
        altitude_km=altitude_km,
        delta_tau_rayleigh_scat=delta_tau_rayleigh_scat,
        delta_tau_aerosol_scat=delta_tau_aerosol_scat,
        delta_tau_aerosol_abs=delta_tau_aerosol_abs,
        delta_tau_gas_abs=delta_tau_gas_abs,
        rayleigh_phase_moments=rayleigh_lib,
        aerosol_phase_moments=aerosol_lib,
        surface=lambertian_surface(rho),
    )


def _grid(profile, dtau_max=1.0):
    return multilayer_element_grid(profile, dtau_max)


# -------------------------------------------------------------------
# Domain validation
# -------------------------------------------------------------------


def test_rejects_non_profile():
    q = double_gauss_hemisphere_quadrature(4)
    with pytest.raises(ValueError):
        layer_fourier_scattering_operator("not a profile", 0, 0, q)


def test_rejects_out_of_range_layer():
    p = _profile([0.3])
    q = double_gauss_hemisphere_quadrature(4)
    with pytest.raises(ValueError):
        layer_fourier_scattering_operator(p, 5, 0, q)


@pytest.mark.parametrize("bad_m", [-1, 0.5, "0"])
def test_rejects_invalid_m(bad_m):
    p = _profile([0.3])
    q = double_gauss_hemisphere_quadrature(4)
    with pytest.raises(ValueError):
        layer_fourier_scattering_operator(p, 0, bad_m, q)


def test_rejects_non_quadrature():
    p = _profile([0.3])
    with pytest.raises(ValueError):
        layer_fourier_scattering_operator(p, 0, 0, "not a quadrature")


def test_library_rejects_non_grid():
    q = double_gauss_hemisphere_quadrature(4)
    with pytest.raises(ValueError):
        multilayer_fourier_operator_library("not a grid", q, 2)


def test_library_rejects_invalid_nm():
    p = _profile([0.3])
    g = _grid(p)
    q = double_gauss_hemisphere_quadrature(4)
    with pytest.raises(ValueError):
        multilayer_fourier_operator_library(g, q, 0)


def test_operator_for_layer_rejects_out_of_range_m():
    p = _profile([0.3])
    g = _grid(p)
    q = double_gauss_hemisphere_quadrature(4)
    lib = multilayer_fourier_operator_library(g, q, 2)
    with pytest.raises(ValueError):
        lib.operator_for_layer(0, 5)


# -------------------------------------------------------------------
# nk rule (instructions 2/14/15)
# -------------------------------------------------------------------


def test_nk_rule_aerosol_truncated():
    xk_eff_full = np.ones(1000)
    assert layer_gs_truncated_moment_count(xk_eff_full, ng1=32) == 64
    assert layer_gs_truncated_moment_count(xk_eff_full, ng1=8) == 16


def test_nk_rule_rayleigh_not_truncated():
    xk_eff_full = np.array(RAYLEIGH_XK)
    assert layer_gs_truncated_moment_count(xk_eff_full, ng1=8) == 3
    assert layer_gs_truncated_moment_count(xk_eff_full, ng1=32) == 3


def test_operator_records_full_vs_gs_moment_counts():
    xk_aer = np.array([1.0] + [0.3] * 199)
    p = _profile([0.1], delta_tau_aerosol_scat=[0.2], aerosol_moments=xk_aer)
    q = double_gauss_hemisphere_quadrature(4)  # 2*ng1 = 8
    op = layer_fourier_scattering_operator(p, 0, 0, q)
    assert op.n_moments_full == 200
    assert op.nk == 8
    assert op.xk_eff_full.shape[0] == 200
    assert op.xk_eff_gs.shape[0] == 8
    assert np.array_equal(op.xk_eff_gs, op.xk_eff_full[:8])


# -------------------------------------------------------------------
# xk_rt rule (instruction 4)
# -------------------------------------------------------------------


def test_xk_rt_scaling_applied_once():
    p = _profile([0.3], delta_tau_gas_abs=[0.1])  # omega = 0.75
    q = double_gauss_hemisphere_quadrature(4)
    op = layer_fourier_scattering_operator(p, 0, 0, q)
    expected = apply_single_scattering_albedo_scaling(op.xk_eff_gs, op.omega)
    assert np.array_equal(op.xk_rt_gs, expected)
    assert op.omega == pytest.approx(0.75)


# -------------------------------------------------------------------
# m >= nk gives exact zero (instruction 5)
# -------------------------------------------------------------------


def test_m_greater_equal_nk_gives_zero_operator():
    p = _profile([0.3])  # rayleigh, nk=3 at any ng1
    q = double_gauss_hemisphere_quadrature(4)
    op = layer_fourier_scattering_operator(p, 0, 3, q)  # m=3 >= nk=3
    assert op.is_zero
    assert np.all(op.P == 0.0)
    assert np.all(op.W == 0.0)


def test_m_less_than_nk_not_flagged_zero_for_positive_scattering():
    p = _profile([0.3])
    q = double_gauss_hemisphere_quadrature(4)
    op = layer_fourier_scattering_operator(p, 0, 2, q)  # m=2 < nk=3
    assert not op.is_zero


# -------------------------------------------------------------------
# Zero-scattering / vacuum (instructions 19/20)
# -------------------------------------------------------------------


def test_pure_absorption_layer_gives_zero_operator_no_nan():
    p = _profile([0.0], delta_tau_gas_abs=[0.3])
    q = double_gauss_hemisphere_quadrature(4)
    with np.errstate(all="raise"):
        op = layer_fourier_scattering_operator(p, 0, 0, q)
    assert op.is_zero
    assert op.omega == 0.0
    assert np.all(op.P == 0.0)
    assert np.all(op.W == 0.0)
    I = np.arange(1.0, 9.0)
    assert np.all(op.W @ I == 0.0)


def test_vacuum_layer_gives_zero_operator():
    p = _profile([0.0])
    q = double_gauss_hemisphere_quadrature(4)
    with np.errstate(all="raise"):
        op = layer_fourier_scattering_operator(p, 0, 0, q)
    assert op.is_zero
    assert np.all(op.W == 0.0)


def test_weighted_operator_applied_to_arbitrary_finite_vector_is_zero_for_zero_scattering():
    p = _profile([0.0], delta_tau_gas_abs=[0.2])
    q = double_gauss_hemisphere_quadrature(6)
    op = layer_fourier_scattering_operator(p, 0, 0, q)
    for _ in range(3):
        I = np.random.default_rng(0).normal(size=op.W.shape[1])
        assert np.all(op.W @ I == 0.0)


# -------------------------------------------------------------------
# Weighted reciprocity (instruction 10)
# -------------------------------------------------------------------


def test_p_symmetric_w_weighted_reciprocity():
    p = _profile([0.3], delta_tau_gas_abs=[0.05])
    q = double_gauss_hemisphere_quadrature(6)
    for m in range(3):
        op = layer_fourier_scattering_operator(p, 0, m, q)
        assert np.allclose(op.P, op.P.T, atol=1e-14)
        w = q.w_full
        lhs = w[:, None] * op.W
        rhs = w[None, :] * op.W.T
        assert np.allclose(lhs, rhs, atol=1e-13)


def test_w_is_not_generally_symmetric():
    p = _profile([0.3], delta_tau_gas_abs=[0.05])
    q = double_gauss_hemisphere_quadrature(6)
    op = layer_fourier_scattering_operator(p, 0, 1, q)
    assert not np.allclose(op.W, op.W.T)


# -------------------------------------------------------------------
# Rayleigh reduction (instruction 16) and T030L1 homogeneous reduction
# (instruction 17)
# -------------------------------------------------------------------


@pytest.mark.parametrize("ng1", [4, 8])
@pytest.mark.parametrize("omega", [1.0, 0.6])
@pytest.mark.parametrize("m", [0, 1, 2])
def test_t030l1_reduction_rayleigh(ng1, omega, m):
    delta_tau_scat = omega
    delta_tau_abs = 1.0 - omega
    p = _profile([delta_tau_scat], delta_tau_gas_abs=[delta_tau_abs])
    q = double_gauss_hemisphere_quadrature(ng1)
    op = layer_fourier_scattering_operator(p, 0, m, q)

    xk_rt_ref = apply_single_scattering_albedo_scaling(np.array(RAYLEIGH_XK), omega)
    P_ref = build_phase_fourier_matrix_rt(q, m, xk_rt_ref)
    W_ref = build_diffuse_scattering_operator_rt(q, m, xk_rt_ref)

    assert np.array_equal(op.P, P_ref)
    assert np.array_equal(op.W, W_ref)


@pytest.mark.parametrize("m", [0, 1, 3])
def test_t030l1_reduction_richer_phase_function(m):
    xk_phys = [1.0, 0.2, 0.4, -0.1, 0.05]
    omega = 0.8
    p = vertical_profile(
        altitude_km=[10.0, 0.0],
        delta_tau_rayleigh_scat=[0.8],
        delta_tau_aerosol_scat=[0.0],
        delta_tau_aerosol_abs=[0.0],
        delta_tau_gas_abs=[0.2],
        rayleigh_phase_moments=shared_phase_moment_library(xk_phys, 1),
        aerosol_phase_moments=None,
        surface=lambertian_surface(0.0),
    )
    q = double_gauss_hemisphere_quadrature(8)
    op = layer_fourier_scattering_operator(p, 0, m, q)
    xk_rt_ref = apply_single_scattering_albedo_scaling(np.array(xk_phys), omega)
    W_ref = build_diffuse_scattering_operator_rt(q, m, xk_rt_ref)
    assert np.max(np.abs(op.W - W_ref)) < 1e-13


# -------------------------------------------------------------------
# Mixed Rayleigh+aerosol layer test (instruction 18)
# -------------------------------------------------------------------


def test_mixed_rayleigh_aerosol_layer_effective_moments():
    xk_aer = [1.0, 0.8, 0.6]
    tau_r, tau_a = 0.2, 0.3
    p = _profile([tau_r], delta_tau_aerosol_scat=[tau_a], aerosol_moments=xk_aer)
    q = double_gauss_hemisphere_quadrature(4)
    op = layer_fourier_scattering_operator(p, 0, 0, q)

    tau_scat = tau_r + tau_a
    xk_eff_expected = (tau_r * np.array(RAYLEIGH_XK) + tau_a * np.array(xk_aer)) / tau_scat
    assert np.allclose(op.xk_eff_full, xk_eff_expected, atol=1e-14)

    P_expected = build_phase_fourier_matrix_rt(
        q, 0, apply_single_scattering_albedo_scaling(xk_eff_expected, op.omega)
    )
    assert np.allclose(op.P, P_expected, atol=1e-13)


def test_extinction_weighted_mixing_would_be_wrong():
    """Negative control: mixing by EXTINCTION fraction (rather than
    SCATTERING fraction) gives a different, wrong xk_eff whenever
    absorption is present alongside the mixed scattering species."""
    xk_aer = [1.0, 0.8, 0.6]
    tau_r, tau_a, tau_abs = 0.2, 0.3, 0.1
    p = _profile([tau_r], delta_tau_aerosol_scat=[tau_a], delta_tau_gas_abs=[tau_abs], aerosol_moments=xk_aer)
    q = double_gauss_hemisphere_quadrature(4)
    op = layer_fourier_scattering_operator(p, 0, 0, q)

    tau_scat = tau_r + tau_a
    tau_ext = tau_scat + tau_abs
    xk_eff_correct = (tau_r * np.array(RAYLEIGH_XK) + tau_a * np.array(xk_aer)) / tau_scat
    xk_eff_wrong_ext_weighted = (tau_r * np.array(RAYLEIGH_XK) + tau_a * np.array(xk_aer)) / tau_ext

    assert np.allclose(op.xk_eff_full, xk_eff_correct, atol=1e-14)
    assert not np.allclose(op.xk_eff_full, xk_eff_wrong_ext_weighted, atol=1e-6)


# -------------------------------------------------------------------
# Operator library / element lookup (instructions 11/12/13/21/22/31)
# -------------------------------------------------------------------


def test_library_shape_and_structure():
    p = _profile([0.1, 0.2, 0.05], delta_tau_gas_abs=[0.01, 0.0, 0.02])
    g = _grid(p, dtau_max=0.05)
    q = double_gauss_hemisphere_quadrature(4)
    lib = multilayer_fourier_operator_library(g, q, nm=3)
    assert isinstance(lib, MultilayerFourierOperatorLibrary)
    assert len(lib.operators) == p.n_layers
    assert all(len(row) == 3 for row in lib.operators)
    for i in range(p.n_layers):
        for m in range(3):
            assert isinstance(lib.operator_for_layer(i, m), LayerFourierScatteringOperator)


def test_element_lookup_resolves_to_parent_layer_operator():
    p = _profile([0.1, 0.2, 0.05], delta_tau_gas_abs=[0.01, 0.0, 0.02])
    g = _grid(p, dtau_max=0.02)  # force splitting into multiple elements
    q = double_gauss_hemisphere_quadrature(4)
    lib = multilayer_fourier_operator_library(g, q, nm=2)
    for j in range(g.n_elements):
        layer = g.parent_layer_for_element(j)
        assert lib.operator_for_element(j, 0) is lib.operator_for_layer(layer, 0)


def test_all_children_of_one_physical_layer_share_same_operator_object():
    p = _profile([0.3])
    g = _grid(p, dtau_max=0.01)  # heavily split into many elements
    assert g.n_elements > 10
    q = double_gauss_hemisphere_quadrature(4)
    lib = multilayer_fourier_operator_library(g, q, nm=2)
    ref = lib.operator_for_element(0, 0)
    for j in range(g.n_elements):
        assert lib.operator_for_element(j, 0) is ref
        assert lib.operator_for_element(j, 0).P is ref.P
        assert lib.operator_for_element(j, 0).W is ref.W


def test_shared_aerosol_library_gives_consistent_operators_across_layers():
    """A: multiple layers sharing one aerosol moment array -- verify
    operators are numerically consistent (identical omega/mixing ->
    identical operator)."""
    xk_aer = [1.0, 0.5]
    p = vertical_profile(
        altitude_km=[9.0, 6.0, 3.0, 0.0],
        delta_tau_rayleigh_scat=[0.1, 0.1, 0.1],
        delta_tau_aerosol_scat=[0.1, 0.1, 0.1],
        delta_tau_aerosol_abs=[0.0, 0.0, 0.0],
        delta_tau_gas_abs=[0.0, 0.0, 0.0],
        rayleigh_phase_moments=shared_phase_moment_library(RAYLEIGH_XK, 3),
        aerosol_phase_moments=shared_phase_moment_library(xk_aer, 3),
        surface=lambertian_surface(0.0),
    )
    q = double_gauss_hemisphere_quadrature(4)
    lib = multilayer_fourier_operator_library(_grid(p), q, nm=2)
    op0 = lib.operator_for_layer(0, 0)
    op1 = lib.operator_for_layer(1, 0)
    op2 = lib.operator_for_layer(2, 0)
    # All three physical layers have identical composition -> numerically
    # identical operators (though NOT necessarily the same object, since
    # each is built from a fresh per-layer call).
    assert np.array_equal(op0.W, op1.W)
    assert np.array_equal(op1.W, op2.W)


def test_distinct_omega_with_same_aerosol_library_gives_distinct_operators():
    """B: same underlying aerosol moment array, but DIFFERENT per-layer
    mixing ratios (omega) -- operators must differ, never aliased."""
    xk_aer = [1.0, 0.5]
    p = vertical_profile(
        altitude_km=[9.0, 6.0, 3.0, 0.0],
        delta_tau_rayleigh_scat=[0.3, 0.05, 0.1],
        delta_tau_aerosol_scat=[0.0, 0.25, 0.1],
        delta_tau_aerosol_abs=[0.0, 0.0, 0.0],
        delta_tau_gas_abs=[0.0, 0.0, 0.1],
        rayleigh_phase_moments=shared_phase_moment_library(RAYLEIGH_XK, 3),
        aerosol_phase_moments=shared_phase_moment_library(xk_aer, 3),
        surface=lambertian_surface(0.0),
    )
    q = double_gauss_hemisphere_quadrature(4)
    lib = multilayer_fourier_operator_library(_grid(p), q, nm=2)
    op0 = lib.operator_for_layer(0, 0)
    op1 = lib.operator_for_layer(1, 0)
    op2 = lib.operator_for_layer(2, 0)
    assert not np.array_equal(op0.W, op1.W)
    assert not np.array_equal(op1.W, op2.W)
    assert not np.array_equal(op0.W, op2.W)


def test_distinct_per_layer_aerosol_moments_give_distinct_operators():
    al = phase_moment_library([[1.0, 0.1], [1.0, 0.9]], layer_index=[0, 1])
    p = vertical_profile(
        altitude_km=[6.0, 3.0, 0.0],
        delta_tau_rayleigh_scat=[0.0, 0.0],
        delta_tau_aerosol_scat=[0.2, 0.2],
        delta_tau_aerosol_abs=[0.0, 0.0],
        delta_tau_gas_abs=[0.0, 0.0],
        rayleigh_phase_moments=None,
        aerosol_phase_moments=al,
        surface=lambertian_surface(0.0),
    )
    q = double_gauss_hemisphere_quadrature(4)
    lib = multilayer_fourier_operator_library(_grid(p), q, nm=2)
    op0 = lib.operator_for_layer(0, 1)
    op1 = lib.operator_for_layer(1, 1)
    assert not np.array_equal(op0.W, op1.W)


# -------------------------------------------------------------------
# Element-thickness independence (instruction 31)
# -------------------------------------------------------------------


def test_operator_independent_of_element_thickness():
    p = _profile([0.3])
    q = double_gauss_hemisphere_quadrature(4)
    for dtau_max in (0.5, 0.1, 0.03, 0.007):
        g = multilayer_element_grid(p, dtau_max)
        lib = multilayer_fourier_operator_library(g, q, nm=2)
        op = lib.operator_for_layer(0, 0)
        # Regardless of how many elements / what thicknesses splitting
        # produced, the physical-layer operator itself is bitwise
        # identical -- it never reads grid.element_delta_tau_ext at all.
        if dtau_max == 0.5:
            reference_W = op.W
        else:
            assert np.array_equal(op.W, reference_W)


# -------------------------------------------------------------------
# Azimuthal factor negative control (instruction 24)
# -------------------------------------------------------------------


def test_azimuthal_reconstruction_factor_not_baked_in():
    p = _profile([0.3], delta_tau_gas_abs=[0.05])
    q = double_gauss_hemisphere_quadrature(6)
    m = 1
    op = layer_fourier_scattering_operator(p, 0, m, q)

    xk_rt_ref = apply_single_scattering_albedo_scaling(np.array(RAYLEIGH_XK), op.omega)
    W_ref = build_diffuse_scattering_operator_rt(q, m, xk_rt_ref)

    assert np.array_equal(op.W, W_ref)  # correct: no factor baked in
    doubled = op.W * fourier_azimuthal_weight(m)
    assert not np.array_equal(doubled, W_ref)  # a x2'd operator would NOT match the T030L1 reduction


# -------------------------------------------------------------------
# Omega double-scaling negative control (instruction 25)
# -------------------------------------------------------------------


def test_omega_double_scaling_negative_control():
    p = _profile([0.3], delta_tau_gas_abs=[0.1])  # omega = 0.75
    q = double_gauss_hemisphere_quadrature(6)
    op = layer_fourier_scattering_operator(p, 0, 0, q)

    correctly_scaled = op.xk_rt_gs
    double_scaled = apply_single_scattering_albedo_scaling(correctly_scaled, op.omega)  # WRONG: omega applied again

    assert not np.allclose(double_scaled, correctly_scaled)
    W_double = build_diffuse_scattering_operator_rt(q, 0, double_scaled)
    assert not np.array_equal(W_double, op.W)


# -------------------------------------------------------------------
# Moment-truncation negative control -- T040E vs T040F distinction
# (instruction 26)
# -------------------------------------------------------------------


def test_gs_truncated_moments_differ_from_full_physical_phase_function():
    from venus_rt.rt.multilayer.single_scattering import layer_rt_scaled_phase_moments

    xk_aer = np.array([1.0] + [0.5] * 199)
    p = _profile([0.0], delta_tau_aerosol_scat=[0.3], aerosol_moments=xk_aer)
    q = double_gauss_hemisphere_quadrature(4)  # 2*ng1 = 8
    op = layer_fourier_scattering_operator(p, 0, 0, q)

    xk_rt_full_from_t040e = layer_rt_scaled_phase_moments(p, 0)
    assert xk_rt_full_from_t040e.shape[0] == 200  # T040E: untouched, all moments
    assert op.xk_rt_gs.shape[0] == 8  # T040F: GS-truncated
    # The two objects are of genuinely different length/purpose, but
    # agree on the shared prefix (both derive from the same xk_eff/omega).
    assert op.xk_rt_gs.shape[0] != xk_rt_full_from_t040e.shape[0]
    assert np.array_equal(op.xk_rt_gs, xk_rt_full_from_t040e[:8])


# -------------------------------------------------------------------
# Independent operator oracle (instruction 27)
# -------------------------------------------------------------------


def _oracle_P_W(mu_full, w_full, m, xk_rt):
    """From-scratch P/W construction: explicit l-sum, explicit column
    weighting -- never calls build_phase_fourier_matrix_rt/build_
    diffuse_scattering_operator_rt/phase_fourier_moment_rt_xk. Reuses
    ONLY the validated T030D polynomial primitive (unavoidable -- this
    task's own instruction 27 permits this)."""
    K = len(xk_rt) - 1
    n = len(mu_full)
    P = np.zeros((n, n))
    if m <= K:
        Q = korkin_normalized_assoc_legendre(np.asarray(mu_full, dtype=float), K, m)  # (K-m+1, n)
        for i in range(n):
            for j in range(n):
                total = 0.0
                for l in range(m, K + 1):
                    total += xk_rt[l] * Q[l - m, i] * Q[l - m, j]
                P[i, j] = total
    W = w_full[np.newaxis, :] * P
    return P, W


@pytest.mark.parametrize("m", [0, 1, 2])
@pytest.mark.parametrize("omega", [1.0, 0.5])
def test_independent_oracle_rayleigh(m, omega):
    ng1 = 4
    q = double_gauss_hemisphere_quadrature(ng1)
    xk_rt = apply_single_scattering_albedo_scaling(np.array(RAYLEIGH_XK), omega)
    P_oracle, W_oracle = _oracle_P_W(q.mu_full, q.w_full, m, xk_rt)
    P_prod = build_phase_fourier_matrix_rt(q, m, xk_rt)
    W_prod = build_diffuse_scattering_operator_rt(q, m, xk_rt)
    assert np.allclose(P_prod, P_oracle, atol=1e-13)
    assert np.allclose(W_prod, W_oracle, atol=1e-13)


@pytest.mark.parametrize("m", [0, 2])
def test_independent_oracle_mixed_phase_layer(m):
    xk_aer = [1.0, 0.8, 0.6, 0.4]
    tau_r, tau_a = 0.2, 0.3
    p = _profile([tau_r], delta_tau_aerosol_scat=[tau_a], aerosol_moments=xk_aer)
    q = double_gauss_hemisphere_quadrature(6)
    op = layer_fourier_scattering_operator(p, 0, m, q)

    P_oracle, W_oracle = _oracle_P_W(q.mu_full, q.w_full, m, op.xk_rt_gs)
    assert np.allclose(op.P, P_oracle, atol=1e-12)
    assert np.allclose(op.W, W_oracle, atol=1e-12)


def test_independent_oracle_zero_scattering_layer():
    p = _profile([0.0], delta_tau_gas_abs=[0.2])
    q = double_gauss_hemisphere_quadrature(4)
    op = layer_fourier_scattering_operator(p, 0, 0, q)
    P_oracle, W_oracle = _oracle_P_W(q.mu_full, q.w_full, 0, op.xk_rt_gs)
    assert np.allclose(op.P, P_oracle, atol=1e-14)
    assert np.allclose(op.W, W_oracle, atol=1e-14)


# -------------------------------------------------------------------
# Immutability (instruction 32)
# -------------------------------------------------------------------


@pytest.mark.parametrize("field", ["xk_eff_full", "xk_eff_gs", "xk_rt_gs", "P", "W"])
def test_operator_arrays_are_read_only(field):
    p = _profile([0.3])
    q = double_gauss_hemisphere_quadrature(4)
    op = layer_fourier_scattering_operator(p, 0, 0, q)
    arr = getattr(op, field)
    with pytest.raises(ValueError):
        arr[0] = -1.0 if arr.ndim == 1 else arr.__setitem__((0, 0), -1.0)


def test_operator_dataclass_is_frozen():
    p = _profile([0.3])
    q = double_gauss_hemisphere_quadrature(4)
    op = layer_fourier_scattering_operator(p, 0, 0, q)
    with pytest.raises(Exception):
        op.omega = 0.5


def test_library_dataclass_is_frozen():
    p = _profile([0.3])
    g = _grid(p)
    q = double_gauss_hemisphere_quadrature(4)
    lib = multilayer_fourier_operator_library(g, q, nm=2)
    with pytest.raises(Exception):
        lib.nm = 5


def test_external_mutation_does_not_affect_library():
    xk_aer = [1.0, 0.5]
    aer_arr = np.array(xk_aer)
    p = _profile([0.1], delta_tau_aerosol_scat=[0.2], aerosol_moments=aer_arr)
    q = double_gauss_hemisphere_quadrature(4)
    op_before = layer_fourier_scattering_operator(p, 0, 0, q)
    W_before = np.array(op_before.W, copy=True)
    aer_arr[0] = 999.0  # mutate the ORIGINAL array the profile was built from
    op_after = layer_fourier_scattering_operator(p, 0, 0, q)
    assert np.array_equal(op_after.W, W_before)


def test_construction_is_deterministic():
    p = _profile([0.1, 0.2, 0.05])
    g = _grid(p)
    q = double_gauss_hemisphere_quadrature(4)
    lib1 = multilayer_fourier_operator_library(g, q, nm=2)
    lib2 = multilayer_fourier_operator_library(g, q, nm=2)
    for i in range(p.n_layers):
        for m in range(2):
            assert np.array_equal(lib1.operator_for_layer(i, m).W, lib2.operator_for_layer(i, m).W)
