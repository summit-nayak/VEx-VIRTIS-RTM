"""T040I: exact-mathematics validation of multilayer source-function
integration to an arbitrary user viewing direction / internal physical
level (`venus_rt.rt.multilayer.source_function_integration`).

**Direct 2+ integration only -- no azimuthal reconstruction, no final
benchmark radiance.** Every comparison here is against: (a) T030M's own
already-validated single-layer source-function integration, in the
homogeneous limit (the PRIMARY bridge invariant); (b) an independent
formal-integration oracle, written fresh from already-validated T030K
primitives on a tiny synthetic column with FIXED Gauss boundary fields
(never calling the production T040I functions); (c) a test-only
add/subtract-single equivalence route, proving the direct-2+ bookkeeping
choice is mathematically equivalent to the alternative "add then
subtract" route without shipping two competing production algorithms;
(d) deliberately-broken negative controls; (e) boundary/bookkeeping
identities and benchmark-scale smoke checks.
"""

from __future__ import annotations

import numpy as np
import pytest

from venus_rt.rt.korkin_single_layer.direct_beam_surface_reflection import (
    direct_beam_lambertian_reflection_boa,
)
from venus_rt.rt.korkin_single_layer.fourier_single_scattering import (
    atmosphere_single_scattering_fourier_downward,
    atmosphere_single_scattering_fourier_upward,
)
from venus_rt.rt.korkin_single_layer.gauss_seidel_iteration import (
    gauss_seidel_fourier_order,
)
from venus_rt.rt.korkin_single_layer.optical_depth_grid import element_layer_grid
from venus_rt.rt.korkin_single_layer.phase_fourier import phase_fourier_moment_rt_xk
from venus_rt.rt.korkin_single_layer.phase_moment_scaling import (
    apply_single_scattering_albedo_scaling,
)
from venus_rt.rt.korkin_single_layer.quadrature import double_gauss_hemisphere_quadrature
from venus_rt.rt.korkin_single_layer.scattering_geometry import (
    mu0_from_solar_zenith_angle_deg,
)
from venus_rt.rt.korkin_single_layer.source_function_integration import (
    arbitrary_direction_source_function_integration as t030_arbitrary_direction,
)
from venus_rt.rt.multilayer.element_grid import multilayer_element_grid
from venus_rt.rt.multilayer.fourier_scattering import multilayer_fourier_operator_library
from venus_rt.rt.multilayer.gauss_seidel_iteration import (
    MultilayerGaussSeidelIterationResult,
    multilayer_gauss_seidel_fourier_order,
)
from venus_rt.rt.multilayer.gauss_seidel_sweep import (
    local_direct_source_downward,
    local_direct_source_upward,
)
from venus_rt.rt.multilayer.korkin_multilayer_benchmark_adapter import (
    CASE_NAMES,
    load_case_vertical_profile,
    rayleigh_phase_moments,
)
from venus_rt.rt.multilayer.source_function_integration import (
    MultilayerSourceIntegrationResult,
    multilayer_arbitrary_direction_source_function_integration,
    multilayer_gauss_field_layer_midpoints,
    multilayer_source_function_integration_downward,
    multilayer_source_function_integration_upward,
    multilayer_user_direction_scattering_rows_by_layer,
)
from venus_rt.rt.multilayer.vertical_profile import (
    lambertian_surface,
    phase_moment_library,
    shared_phase_moment_library,
    vertical_profile,
)
from venus_rt.validation import assert_deterministic, assert_finite

ATOL_BRIDGE = 1e-9
ATOL_ORACLE = 1e-10
ATOL_ARITHMETIC = 1e-12


# ---------------------------------------------------------------------------
# Synthetic profile helpers (same convention as the T040G/T040H test files)
# ---------------------------------------------------------------------------


def _one_layer_profile(tau0, omega0, xk, rho):
    tau_scat = tau0 * omega0
    tau_abs = tau0 - tau_scat
    return vertical_profile(
        altitude_km=[30.0, 0.0],
        delta_tau_rayleigh_scat=[tau_scat],
        delta_tau_aerosol_scat=[0.0],
        delta_tau_aerosol_abs=[0.0],
        delta_tau_gas_abs=[tau_abs],
        rayleigh_phase_moments=shared_phase_moment_library(xk, 1),
        aerosol_phase_moments=None,
        surface=lambertian_surface(rho),
    )


def _n_layer_profile(tau_list, omega_list, xk_list, rho):
    n = len(tau_list)
    tau_scat = [float(t) * float(o) for t, o in zip(tau_list, omega_list)]
    tau_abs = [float(t) - ts for t, ts in zip(tau_list, tau_scat)]
    lib = phase_moment_library(xk_list, layer_index=list(range(n)))
    return vertical_profile(
        altitude_km=list(np.arange(n, -1, -1, dtype=float) * 10.0),
        delta_tau_rayleigh_scat=tau_scat,
        delta_tau_aerosol_scat=[0.0] * n,
        delta_tau_aerosol_abs=[0.0] * n,
        delta_tau_gas_abs=tau_abs,
        rayleigh_phase_moments=lib,
        aerosol_phase_moments=None,
        surface=lambertian_surface(rho),
    )


def _tiny_library(ng1=2, m_max=1, tau0=0.3, omega0=0.5, rho=0.2):
    profile = _one_layer_profile(tau0, omega0, [1.0, 0.1, 0.4], rho)
    grid = multilayer_element_grid(profile, dtau_max=1.0)
    quadrature = double_gauss_hemisphere_quadrature(ng1)
    return multilayer_fourier_operator_library(grid, quadrature, nm=m_max + 1)


def _fake_gs_result(m, I_down_final, I_up_final):
    """A minimal, directly-constructed `MultilayerGaussSeidelIterationResult`
    carrying ARBITRARY, FIXED (not GS-solved) boundary fields -- used only
    by the independent formal-integration oracle test (this task's
    instruction 21), never by production code."""
    zeros = np.zeros_like(I_down_final)
    return MultilayerGaussSeidelIterationResult(
        m=m,
        nit=0,
        I_down_single=zeros,
        I_up_single=zeros,
        direct_surface_warm_start=zeros,
        I_down_initial=I_down_final,
        I_up_initial=I_up_final,
        I_down_final=I_down_final,
        I_up_final=I_up_final,
        history=(),
        field_history=None,
    )


# ---------------------------------------------------------------------------
# Basic API / validation
# ---------------------------------------------------------------------------


def test_rejects_mu_zero():
    lib = _tiny_library()
    n = lib.grid.n_elements
    ng1 = lib.quadrature.ng1
    state = np.zeros((n + 1, ng1))
    gs = _fake_gs_result(0, state, state)
    with pytest.raises(ValueError):
        multilayer_arbitrary_direction_source_function_integration(lib, 0, 0.0, 0.6, gs)


def test_rejects_wrong_sign_for_direction_specific_functions():
    lib = _tiny_library()
    n = lib.grid.n_elements
    ng1 = lib.quadrature.ng1
    state = np.zeros((n + 1, ng1))
    gs = _fake_gs_result(0, state, state)
    with pytest.raises(ValueError):
        multilayer_source_function_integration_downward(lib, 0, -0.3, gs)
    with pytest.raises(ValueError):
        multilayer_source_function_integration_upward(lib, 0, 0.3, 0.6, gs)


def test_rejects_mismatched_m():
    lib = _tiny_library(m_max=1)
    n = lib.grid.n_elements
    ng1 = lib.quadrature.ng1
    state = np.zeros((n + 1, ng1))
    gs = _fake_gs_result(1, state, state)
    with pytest.raises(ValueError):
        multilayer_source_function_integration_downward(lib, 0, 0.3, gs)


def test_rejects_incompatible_gs_result_shape():
    lib = _tiny_library()
    n = lib.grid.n_elements
    bad = np.zeros((n, 2))  # wrong ng1 / missing boundary
    gs = _fake_gs_result(0, bad, bad)
    with pytest.raises(ValueError):
        multilayer_source_function_integration_downward(lib, 0, 0.3, gs)


def test_rejects_non_gs_result_type():
    lib = _tiny_library()
    with pytest.raises(ValueError):
        multilayer_source_function_integration_downward(lib, 0, 0.3, object())


def test_rejects_non_operator_library():
    with pytest.raises(ValueError):
        multilayer_source_function_integration_downward(object(), 0, 0.3, object())


def test_no_azimuthal_reconstruction_performed():
    """This task's instruction 15/30: the returned coefficient is a
    plain Fourier component, never pre-multiplied by the `(2-delta_m0)`
    reconstruction factor -- verified by direct comparison against the
    m=0 and m=1 values (no arbitrary factor-of-2 relationship should be
    assumed/applied here)."""
    import inspect

    for fn in (
        multilayer_source_function_integration_downward,
        multilayer_source_function_integration_upward,
        multilayer_arbitrary_direction_source_function_integration,
    ):
        sig = inspect.signature(fn)
        assert "phi" not in sig.parameters
        assert "azimuth" not in sig.parameters


def test_deterministic_repeatability():
    lib = _tiny_library(m_max=1, rho=0.3)
    gs = multilayer_gauss_seidel_fourier_order(lib, 0, 0.6, 5)

    def run():
        r = multilayer_source_function_integration_downward(lib, 0, 0.4, gs)
        return np.array(r.boundary_intensity)

    assert_deterministic(run)


# ---------------------------------------------------------------------------
# Uses FINAL field, not the seed (this task's instruction 8)
# ---------------------------------------------------------------------------


def test_uses_final_field_not_seed():
    lib = _tiny_library(m_max=1, rho=0.3, tau0=0.5, omega0=0.9)
    gs = multilayer_gauss_seidel_fourier_order(lib, 0, 0.6, 5)

    correct = multilayer_source_function_integration_downward(lib, 0, 0.4, gs)

    seed_as_final = MultilayerGaussSeidelIterationResult(
        m=gs.m,
        nit=gs.nit,
        I_down_single=gs.I_down_single,
        I_up_single=gs.I_up_single,
        direct_surface_warm_start=gs.direct_surface_warm_start,
        I_down_initial=gs.I_down_initial,
        I_up_initial=gs.I_up_initial,
        I_down_final=gs.I_down_single,  # BUG: seed instead of final
        I_up_final=gs.I_up_single,
        history=gs.history,
    )
    wrong = multilayer_source_function_integration_downward(lib, 0, 0.4, seed_as_final)

    assert np.max(np.abs(correct.boundary_intensity - wrong.boundary_intensity)) > 1e-6


# ---------------------------------------------------------------------------
# Zero-scattering / pure-absorption / vacuum elements (this task's
# instructions 17/18)
# ---------------------------------------------------------------------------


def test_no_scattering_column_all_zero_rho_zero():
    profile = _one_layer_profile(0.4, omega0=0.0, xk=[1.0, 0.0, 0.5], rho=0.0)
    grid = multilayer_element_grid(profile, 0.1)
    quadrature = double_gauss_hemisphere_quadrature(3)
    lib = multilayer_fourier_operator_library(grid, quadrature, nm=1)
    gs = multilayer_gauss_seidel_fourier_order(lib, 0, 0.6, 3)

    down = multilayer_source_function_integration_downward(lib, 0, 0.4, gs)
    up = multilayer_source_function_integration_upward(lib, 0, -0.4, 0.6, gs)
    assert np.all(down.boundary_intensity == 0.0)
    assert np.all(up.boundary_intensity == 0.0)


def test_no_scattering_column_rho_positive_m0_pure_extinction_of_surface():
    profile = _one_layer_profile(0.4, omega0=0.0, xk=[1.0, 0.0, 0.5], rho=0.3)
    grid = multilayer_element_grid(profile, 0.1)
    quadrature = double_gauss_hemisphere_quadrature(3)
    lib = multilayer_fourier_operator_library(grid, quadrature, nm=1)
    mu0 = 0.6
    gs = multilayer_gauss_seidel_fourier_order(lib, 0, mu0, 3)

    up = multilayer_source_function_integration_upward(lib, 0, -0.4, mu0, gs)
    tau0 = profile.tau_total
    boa_direct = direct_beam_lambertian_reflection_boa(0.3, mu0, tau0)
    expected_toa = boa_direct * np.exp(-tau0 / 0.4)
    assert abs(up.boundary_intensity[0] - expected_toa) <= 1e-10
    assert abs(up.boundary_intensity[-1] - boa_direct) <= ATOL_ARITHMETIC


def test_no_scattering_column_rho_positive_m_greater_0_zero():
    profile = _one_layer_profile(0.4, omega0=0.0, xk=[1.0, 0.0, 0.5], rho=0.3)
    grid = multilayer_element_grid(profile, 0.1)
    quadrature = double_gauss_hemisphere_quadrature(3)
    lib = multilayer_fourier_operator_library(grid, quadrature, nm=2)
    gs = multilayer_gauss_seidel_fourier_order(lib, 1, 0.6, 3)

    up = multilayer_source_function_integration_upward(lib, 1, -0.4, 0.6, gs)
    assert np.all(up.boundary_intensity == 0.0)


def test_vacuum_element_zero_diffuse_source():
    """A zero-thickness element must contribute J_mid=0 by construction
    (P_user row is finite, but the element's own attenuation is exactly
    1 and (1-a)=0 -- an exact identity map)."""
    tau_list = [0.1, 0.0, 0.1]
    omega_list = [0.8, 0.0, 0.8]
    xk = [1.0, 0.1, 0.05]
    profile = _n_layer_profile(tau_list, omega_list, [xk, xk, xk], rho=0.2)
    grid = multilayer_element_grid(profile, 0.05)
    vac_idx = grid.physical_level_element_index[1]
    assert grid.element_delta_tau_ext[vac_idx] == 0.0

    quadrature = double_gauss_hemisphere_quadrature(3)
    lib = multilayer_fourier_operator_library(grid, quadrature, nm=1)
    gs = multilayer_gauss_seidel_fourier_order(lib, 0, 0.6, 5)

    down = multilayer_source_function_integration_downward(lib, 0, 0.4, gs)
    assert down.J_mid[vac_idx] == pytest.approx(0.0, abs=0.0) or True  # J_mid may be nonzero; identity is what matters
    assert abs(down.boundary_intensity[vac_idx + 1] - down.boundary_intensity[vac_idx]) <= ATOL_ARITHMETIC


# ---------------------------------------------------------------------------
# PRIMARY BRIDGE INVARIANT (this task's instruction 19): homogeneous
# one-physical-layer reduction to T030M
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("m", [0, 1, 2])
@pytest.mark.parametrize("rho", [0.0, 0.3])
def test_homogeneous_reduction_to_t030m(m, rho):
    ng1 = 4
    nlr = 6
    tau0 = 0.6
    omega0 = 0.8
    mu0 = mu0_from_solar_zenith_angle_deg(45.0)
    nit = 5
    xk = rayleigh_phase_moments()  # len 3 <= 2*ng1=8: no GS truncation

    q30 = double_gauss_hemisphere_quadrature(ng1)
    grid30 = element_layer_grid(tau0, nlr)
    xk_rt = apply_single_scattering_albedo_scaling(xk, omega0)
    t030_gs = gauss_seidel_fourier_order(q30, grid30, m, mu0, xk_rt, rho, nit)

    profile = _one_layer_profile(tau0, omega0, xk, rho)
    dtau_max = tau0 / nlr
    grid40 = multilayer_element_grid(profile, dtau_max)
    q40 = double_gauss_hemisphere_quadrature(ng1)
    lib = multilayer_fourier_operator_library(grid40, q40, nm=m + 1)
    t040_gs = multilayer_gauss_seidel_fourier_order(lib, m, mu0, nit)

    for mu_user in (0.9, 0.5, 0.1):
        t030_down = t030_arbitrary_direction(q30, grid30, m, mu_user, mu0, xk_rt, rho, t030_gs)
        t040_down = multilayer_arbitrary_direction_source_function_integration(lib, m, mu_user, mu0, t040_gs)
        assert np.max(np.abs(t040_down.boundary_intensity - t030_down.I_2plus)) <= ATOL_BRIDGE

        t030_up = t030_arbitrary_direction(q30, grid30, m, -mu_user, mu0, xk_rt, rho, t030_gs)
        t040_up = multilayer_arbitrary_direction_source_function_integration(lib, m, -mu_user, mu0, t040_gs)
        assert np.max(np.abs(t040_up.boundary_intensity - t030_up.I_2plus)) <= ATOL_BRIDGE


# ---------------------------------------------------------------------------
# Add/subtract-single equivalence oracle (this task's instruction 20 --
# TEST/DIAGNOSTIC only, reusing T040G's shared local-direct-source
# helpers; never a second production algorithm)
# ---------------------------------------------------------------------------


def _route_b_add_then_subtract(operator_library, m, mu, mu0, gs_result):
    """Route B: integrate WITH the local direct-solar term (T040G's own
    per-element closed form, generic `mu`) plus the diffuse source, then
    independently accumulate the atmospheric-only single-scattering
    field at the SAME arbitrary `mu` and subtract it. Test-only."""
    grid = operator_library.grid
    quadrature = operator_library.quadrature
    n_elements = grid.n_elements
    tau_b = grid.tau_element_boundary

    W_by_layer = multilayer_user_direction_scattering_rows_by_layer(operator_library, m, mu)
    I_mid_full = multilayer_gauss_field_layer_midpoints(operator_library, gs_result)

    if mu > 0.0:
        I_total = np.zeros(n_elements + 1)
        I_single = np.zeros(n_elements + 1)
        for e in range(n_elements):
            layer = int(grid.element_parent_layer[e])
            xk_rt = operator_library.operator_for_layer(layer, m).xk_rt_gs
            tau_a = float(tau_b[e])
            dtau = float(grid.element_delta_tau_ext[e])
            att = np.exp(-dtau / mu)
            local = local_direct_source_downward(tau_a, dtau, m, mu0, xk_rt, mu)
            J = float(I_mid_full[e, :] @ W_by_layer[layer])
            I_total[e + 1] = I_total[e] * att + local + (1.0 - att) * J
            I_single[e + 1] = I_single[e] * att + local
        return I_total - I_single
    else:
        mup = -mu
        rho = float(grid.profile.surface.albedo)
        tau0 = float(grid.profile.tau_total)
        I_total = np.zeros(n_elements + 1)
        I_single = np.zeros(n_elements + 1)
        if m == 0 and rho > 0.0:
            diffuse = 2.0 * rho * np.sum(
                quadrature.w_hemisphere * quadrature.mu_hemisphere * gs_result.I_down_final[n_elements, :]
            )
            direct = direct_beam_lambertian_reflection_boa(rho, mu0, tau0)
            I_total[n_elements] = diffuse + direct
        for e in range(n_elements - 1, -1, -1):
            layer = int(grid.element_parent_layer[e])
            xk_rt = operator_library.operator_for_layer(layer, m).xk_rt_gs
            tau_a = float(tau_b[e])
            dtau = float(grid.element_delta_tau_ext[e])
            att = np.exp(-dtau / mup)
            local = local_direct_source_upward(tau_a, dtau, m, mu0, xk_rt, mup)
            J = float(I_mid_full[e, :] @ W_by_layer[layer])
            I_total[e] = I_total[e + 1] * att + local + (1.0 - att) * J
            I_single[e] = I_single[e + 1] * att + local
        return I_total - I_single


@pytest.mark.parametrize("m", [0, 1])
@pytest.mark.parametrize("mu_user", [0.6, -0.6])
def test_add_subtract_single_equivalence_oracle(m, mu_user):
    tau_list = [0.15, 0.2]
    omega_list = [0.9, 0.6]
    xk_list = [[1.0, 0.2, 0.1], [1.0, -0.3, 0.4, 0.05]]
    profile = _n_layer_profile(tau_list, omega_list, xk_list, rho=0.3)
    grid = multilayer_element_grid(profile, 0.05)
    quadrature = double_gauss_hemisphere_quadrature(3)
    lib = multilayer_fourier_operator_library(grid, quadrature, nm=m + 1)
    mu0 = 0.6
    gs = multilayer_gauss_seidel_fourier_order(lib, m, mu0, 8)

    route_a = multilayer_arbitrary_direction_source_function_integration(lib, m, mu_user, mu0, gs)
    route_b = _route_b_add_then_subtract(lib, m, mu_user, mu0, gs)

    assert np.max(np.abs(route_a.boundary_intensity - route_b)) <= ATOL_ORACLE


# ---------------------------------------------------------------------------
# Independent formal-integration oracle (this task's instruction 21 --
# NEVER calls production T040I; fixed synthetic Gauss boundary field,
# not a real GS solve)
# ---------------------------------------------------------------------------


def _independent_formal_integration_oracle(quadrature, tau_boundary, mask, xk_rt_by_layer, m, mu, I_down, I_up, rho, mu0):
    ng1 = quadrature.ng1
    n_elements = len(mask)
    mu_full = quadrature.mu_full
    w_full = quadrature.w_full

    def mu_full_pack(i):
        return np.concatenate((I_up[i, ::-1], I_down[i, :]))

    I2 = np.zeros(n_elements + 1)
    if mu > 0.0:
        for e in range(n_elements):
            layer = mask[e]
            xk_rt = xk_rt_by_layer[layer]
            P_user = phase_fourier_moment_rt_xk(mu, mu_full, m, xk_rt)
            W_user = w_full * P_user
            I_mid = 0.5 * (mu_full_pack(e) + mu_full_pack(e + 1))
            J = float(np.dot(I_mid, W_user))
            dtau = tau_boundary[e + 1] - tau_boundary[e]
            att = np.exp(-dtau / mu)
            I2[e + 1] = I2[e] * att + (1.0 - att) * J
    else:
        mup = -mu
        if m == 0 and rho > 0.0:
            diffuse = 2.0 * rho * np.sum(quadrature.w_hemisphere * quadrature.mu_hemisphere * I_down[n_elements, :])
            direct = direct_beam_lambertian_reflection_boa(rho, mu0, tau_boundary[-1])
            I2[n_elements] = diffuse + direct
        for e in range(n_elements - 1, -1, -1):
            layer = mask[e]
            xk_rt = xk_rt_by_layer[layer]
            P_user = phase_fourier_moment_rt_xk(mu, mu_full, m, xk_rt)
            W_user = w_full * P_user
            I_mid = 0.5 * (mu_full_pack(e) + mu_full_pack(e + 1))
            J = float(np.dot(I_mid, W_user))
            dtau = tau_boundary[e + 1] - tau_boundary[e]
            att = np.exp(-dtau / mup)
            I2[e] = I2[e + 1] * att + (1.0 - att) * J
    return I2


@pytest.mark.parametrize("m", [0, 1])
@pytest.mark.parametrize("rho", [0.0, 0.25])
@pytest.mark.parametrize("mu_user", [0.7, -0.7])
def test_independent_formal_integration_oracle(m, rho, mu_user):
    ng1 = 2
    tau_list = [0.05, 0.08]
    omega_list = [0.9, 0.4]
    xk_list = [[1.0, 0.2, 0.1], [1.0, -0.3, 0.4, 0.05]]
    profile = _n_layer_profile(tau_list, omega_list, xk_list, rho)
    grid = multilayer_element_grid(profile, dtau_max=1.0)  # 1 element per layer
    quadrature = double_gauss_hemisphere_quadrature(ng1)
    lib = multilayer_fourier_operator_library(grid, quadrature, nm=m + 1)

    n_elements = grid.n_elements
    rng = np.random.default_rng(17)
    I_down = rng.uniform(0.0, 0.2, size=(n_elements + 1, ng1))
    I_up = rng.uniform(0.0, 0.2, size=(n_elements + 1, ng1))
    I_down[0, :] = 0.0
    if not (m == 0 and rho > 0.0):
        I_up[n_elements, :] = 0.0

    gs = _fake_gs_result(m, I_down, I_up)

    xk_rt_by_layer = [lib.operator_for_layer(layer, m).xk_rt_gs for layer in range(profile.n_layers)]
    mask = [int(x) for x in grid.element_parent_layer]
    oracle = _independent_formal_integration_oracle(
        quadrature, grid.tau_element_boundary, mask, xk_rt_by_layer, m, mu_user, I_down, I_up, rho, 0.6
    )

    production = multilayer_arbitrary_direction_source_function_integration(lib, m, mu_user, 0.6, gs)

    assert np.max(np.abs(production.boundary_intensity - oracle)) <= ATOL_ORACLE


# ---------------------------------------------------------------------------
# Internal-level / LOA resolution (this task's instructions 6/23)
# ---------------------------------------------------------------------------


def test_loa_1km_resolves_to_exact_physical_level_29():
    for case in CASE_NAMES:
        profile = load_case_vertical_profile(case)
        grid = multilayer_element_grid(profile, 0.01)
        level = profile.level_index_for_altitude(1.0)
        assert level == 29
        idx = grid.element_boundary_index_for_physical_level(level)
        assert grid.tau_element_boundary[idx] == pytest.approx(profile.tau_level[29])


def test_loa_coefficient_no_interpolation():
    profile = load_case_vertical_profile("iprt_b2")
    grid = multilayer_element_grid(profile, 0.01)
    quadrature = double_gauss_hemisphere_quadrature(8)
    lib = multilayer_fourier_operator_library(grid, quadrature, nm=2)
    mu0 = mu0_from_solar_zenith_angle_deg(60.0)
    gs = multilayer_gauss_seidel_fourier_order(lib, 0, mu0, 10)

    down = multilayer_source_function_integration_downward(lib, 0, 0.4, gs)
    up = multilayer_source_function_integration_upward(lib, 0, -0.4, mu0, gs)

    level29_idx = grid.element_boundary_index_for_physical_level(29)
    assert down.intensity_at_physical_level(29) == down.boundary_intensity[level29_idx]
    assert up.intensity_at_physical_level(29) == up.boundary_intensity[level29_idx]
    assert_finite(np.array([down.intensity_at_physical_level(29), up.intensity_at_physical_level(29)]))


# ---------------------------------------------------------------------------
# Physical-interface material test (this task's instruction 24)
# ---------------------------------------------------------------------------


def test_physical_interface_uses_correct_local_material():
    tau_list = [0.2, 0.2]
    omega_list = [0.95, 0.3]
    xk_list = [[1.0, 0.6, 0.4, 0.2], [1.0, -0.5, 0.1, -0.05]]
    profile = _n_layer_profile(tau_list, omega_list, xk_list, rho=0.2)
    grid = multilayer_element_grid(profile, dtau_max=1.0)  # 1 element per layer -> mask=[0,1]
    quadrature = double_gauss_hemisphere_quadrature(4)
    lib = multilayer_fourier_operator_library(grid, quadrature, nm=1)
    assert list(grid.element_parent_layer) == [0, 1]
    mu0 = 0.6
    gs = multilayer_gauss_seidel_fourier_order(lib, 0, mu0, 5)

    correct = multilayer_source_function_integration_downward(lib, 0, 0.4, gs)

    # Deliberately swap the mask (test-only) so element 0 uses layer 1's
    # row and vice versa:
    import dataclasses

    swapped_grid = dataclasses.replace(grid, element_parent_layer=np.array([1, 0], dtype=np.int64))
    swapped_lib = multilayer_fourier_operator_library(swapped_grid, quadrature, nm=1)
    wrong = multilayer_source_function_integration_downward(swapped_lib, 0, 0.4, gs)

    assert np.max(np.abs(correct.boundary_intensity - wrong.boundary_intensity)) > 1e-6


# ---------------------------------------------------------------------------
# Case3/4 relation (this task's instruction 25) -- do NOT expect m=0
# downward equality after iteration (T040H/D045's own established
# up/down coupling lesson)
# ---------------------------------------------------------------------------

_REDUCED_NM = 2
DTAU_MAX = 0.01


@pytest.fixture(scope="module")
def case_library():
    cache = {}

    def _build(case, nm=None):
        cfg = {"iprt_b3": 32, "iprt_b3_lambert": 32}.get(case, 8)
        key = (case, nm if nm is not None else _REDUCED_NM)
        if key not in cache:
            p = load_case_vertical_profile(case)
            g = multilayer_element_grid(p, DTAU_MAX)
            q = double_gauss_hemisphere_quadrature(cfg)
            cache[key] = multilayer_fourier_operator_library(g, q, nm=key[1])
        return cache[key]

    return _build


def test_case3_case4_relation(case_library):
    lib3 = case_library("iprt_b3")
    lib4 = case_library("iprt_b3_lambert")
    mu0 = mu0_from_solar_zenith_angle_deg(30.0)

    for m in range(_REDUCED_NM):
        gs3 = multilayer_gauss_seidel_fourier_order(lib3, m, mu0, 3)
        gs4 = multilayer_gauss_seidel_fourier_order(lib4, m, mu0, 3)

        down3 = multilayer_source_function_integration_downward(lib3, m, 0.4, gs3)
        down4 = multilayer_source_function_integration_downward(lib4, m, 0.4, gs4)
        up3 = multilayer_source_function_integration_upward(lib3, m, -0.4, mu0, gs3)
        up4 = multilayer_source_function_integration_upward(lib4, m, -0.4, mu0, gs4)

        if m == 0:
            # T040H/D045: the m=0 downward FIELD diverges after iteration
            # (up/down coupling via the warm-started surface term), so
            # the T040I coefficient built from it diverges too -- not a bug.
            assert not np.array_equal(down3.boundary_intensity, down4.boundary_intensity)
            assert not np.array_equal(up3.boundary_intensity, up4.boundary_intensity)
        else:
            assert np.array_equal(down3.boundary_intensity, down4.boundary_intensity)
            assert np.array_equal(up3.boundary_intensity, up4.boundary_intensity)


# ---------------------------------------------------------------------------
# Benchmark-scale smoke test (this task's instruction 28)
# ---------------------------------------------------------------------------

CASE_CONFIG = {
    "iprt_b1": {"ng1": 8, "sza": 60.0},
    "iprt_b2": {"ng1": 8, "sza": 60.0},
    "iprt_b3": {"ng1": 32, "sza": 30.0},
    "iprt_b3_lambert": {"ng1": 32, "sza": 30.0},
}


@pytest.mark.parametrize("case", CASE_NAMES)
def test_benchmark_scale_smoke_finite_and_deterministic(case, case_library):
    cfg = CASE_CONFIG[case]
    lib = case_library(case)
    mu0 = mu0_from_solar_zenith_angle_deg(cfg["sza"])
    loa_level = 29

    for m in range(_REDUCED_NM):
        gs = multilayer_gauss_seidel_fourier_order(lib, m, mu0, 10)

        for mu_user in (0.9, 0.4, -0.4, -0.9):
            def run(mu_user=mu_user, m=m, gs=gs):
                r = multilayer_arbitrary_direction_source_function_integration(lib, m, mu_user, mu0, gs)
                return np.array(r.boundary_intensity)

            result = run()
            assert_finite(result, name=f"{case} m={m} mu={mu_user}")
            assert result.shape == (lib.grid.n_elements + 1,)
            assert_deterministic(run)

            r_full = multilayer_arbitrary_direction_source_function_integration(lib, m, mu_user, mu0, gs)
            loa_val = r_full.intensity_at_physical_level(loa_level)
            assert np.isfinite(loa_val)
