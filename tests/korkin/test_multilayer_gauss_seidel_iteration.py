"""T040H: exact-mathematics validation of the multilayer Gauss-Seidel
iteration driver and direct-surface warm start
(`venus_rt.rt.multilayer.gauss_seidel_iteration`).

**`nit` complete sweeps around a properly constructed iteration-0 state
-- no arbitrary-direction source-function integration, no final
benchmark-radiance assembly.** Every comparison here is against: (a)
T030L4's own already-validated single-layer driver, in the homogeneous
limit (the PRIMARY bridge invariant); (b) an independent small
Ax=b fixed-point oracle, generalized to a per-element `mask` (never
calling the production driver); (c) T040G's own already-validated
one-sweep routine, for the `nit=1` consistency check; (d)
deliberately-broken negative controls (no-double-count, zero warm
start); (e) boundary/bookkeeping identities and benchmark-scale smoke
checks.
"""

from __future__ import annotations

import numpy as np
import pytest

from venus_rt.rt.korkin_single_layer.direct_beam_surface_reflection import (
    direct_beam_lambertian_reflection_boa,
    direct_surface_warm_start_upward,
)
from venus_rt.rt.korkin_single_layer.fourier_single_scattering import (
    atmosphere_single_scattering_fourier_downward,
    atmosphere_single_scattering_fourier_upward,
)
from venus_rt.rt.korkin_single_layer.gauss_seidel_iteration import (
    gauss_seidel_fourier_order,
    second_and_higher_order_field as t030_second_and_higher_order_field,
)
from venus_rt.rt.korkin_single_layer.optical_depth_grid import element_layer_grid
from venus_rt.rt.korkin_single_layer.phase_moment_scaling import (
    apply_single_scattering_albedo_scaling,
)
from venus_rt.rt.korkin_single_layer.quadrature import double_gauss_hemisphere_quadrature
from venus_rt.rt.korkin_single_layer.scattering_geometry import (
    mu0_from_solar_zenith_angle_deg,
)
from venus_rt.rt.multilayer.element_grid import multilayer_element_grid
from venus_rt.rt.multilayer.fourier_scattering import multilayer_fourier_operator_library
from venus_rt.rt.multilayer.gauss_seidel_iteration import (
    MultilayerGaussSeidelIterationResult,
    multilayer_atmospheric_single_scattering_fourier_seed,
    multilayer_direct_surface_warm_start,
    multilayer_gauss_seidel_fourier_order,
    multilayer_second_and_higher_order_field,
)
from venus_rt.rt.multilayer.gauss_seidel_sweep import one_multilayer_gauss_seidel_sweep
from venus_rt.rt.multilayer.korkin_multilayer_benchmark_adapter import (
    CASE_NAMES,
    load_case_vertical_profile,
    rayleigh_phase_moments,
)
from venus_rt.rt.multilayer.vertical_profile import (
    lambertian_surface,
    phase_moment_library,
    shared_phase_moment_library,
    vertical_profile,
)
from venus_rt.validation import assert_deterministic, assert_finite

ATOL_BRIDGE = 1e-9
ATOL_ORACLE = 1e-6
ATOL_ARITHMETIC = 1e-12


# ---------------------------------------------------------------------------
# Synthetic profile helpers (same convention as test_multilayer_gauss_seidel_sweep.py)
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


# ---------------------------------------------------------------------------
# Independent Ax=b fixed-point oracle (this task's instructions 20/21 --
# NEVER built by probing production functions; generalizes T030L4's own
# `assemble_linear_system` to an explicit per-element `mask`)
# ---------------------------------------------------------------------------


def assemble_multilayer_linear_system(quadrature, tau_boundary, mask, xk_rt_by_layer, W_by_layer, m, mu0, rho, tau0):
    ng1 = quadrature.ng1
    nlr = len(mask)
    mu_h = quadrature.mu_hemisphere
    w_h = quadrature.w_hemisphere
    tau_b = tau_boundary

    R = np.eye(ng1)[::-1].copy()

    def blocks(W):
        W_uu = W[0:ng1, 0:ng1]
        W_ud = W[0:ng1, ng1 : 2 * ng1]
        W_du = W[ng1 : 2 * ng1, 0:ng1]
        W_dd = W[ng1 : 2 * ng1, ng1 : 2 * ng1]
        return W_dd, W_du @ R, R @ W_ud, R @ W_uu @ R

    block_by_layer = [blocks(W) for W in W_by_layer]

    include_boa_up = m == 0
    n_down_blocks = nlr
    n_up_blocks = nlr + 1 if include_boa_up else nlr
    N = ng1 * (n_down_blocks + n_up_blocks)
    A = np.zeros((N, N))
    b = np.zeros(N)

    def down_idx(i):
        return (i - 1) * ng1

    def up_idx(i):
        return ng1 * n_down_blocks + i * ng1

    def down_is_unknown(i):
        return 1 <= i <= nlr

    def up_is_unknown(i):
        return (0 <= i <= nlr) if include_boa_up else (0 <= i <= nlr - 1)

    row = 0
    for i in range(nlr):
        layer = mask[i]
        xk_rt = xk_rt_by_layer[layer]
        W_dd, WduR, RWud, RWuuR = block_by_layer[layer]
        tau_a, dtau = tau_b[i], tau_b[i + 1] - tau_b[i]
        att = np.exp(-dtau / mu_h)
        D = np.diag(-0.5 * (1.0 - att))
        local = np.exp(-tau_a / mu0) * atmosphere_single_scattering_fourier_downward(mu_h, mu0, m, dtau, xk_rt)

        rbase = row
        for j in range(ng1):
            A[rbase + j, down_idx(i + 1) + j] += 1.0
        if down_is_unknown(i):
            for j in range(ng1):
                A[rbase + j, down_idx(i) + j] += -att[j]
        for k in (i, i + 1):
            if down_is_unknown(k):
                A[rbase : rbase + ng1, down_idx(k) : down_idx(k) + ng1] += D @ W_dd
            if up_is_unknown(k):
                A[rbase : rbase + ng1, up_idx(k) : up_idx(k) + ng1] += D @ WduR
        b[rbase : rbase + ng1] = local
        row += ng1

    if include_boa_up:
        rbase = row
        for j in range(ng1):
            A[rbase + j, up_idx(nlr) + j] += 1.0
        A[rbase : rbase + ng1, down_idx(nlr) : down_idx(nlr) + ng1] += -2.0 * rho * (w_h * mu_h)[np.newaxis, :]
        b[rbase : rbase + ng1] = direct_beam_lambertian_reflection_boa(rho, mu0, tau0)
        row += ng1

    for i in range(nlr):
        layer = mask[i]
        xk_rt = xk_rt_by_layer[layer]
        W_dd, WduR, RWud, RWuuR = block_by_layer[layer]
        tau_a, dtau = tau_b[i], tau_b[i + 1] - tau_b[i]
        att = np.exp(-dtau / mu_h)
        D = np.diag(-0.5 * (1.0 - att))
        local = np.exp(-tau_a / mu0) * atmosphere_single_scattering_fourier_upward(-mu_h, mu0, m, 0.0, dtau, xk_rt)

        rbase = row
        for j in range(ng1):
            A[rbase + j, up_idx(i) + j] += 1.0
        if up_is_unknown(i + 1):
            for j in range(ng1):
                A[rbase + j, up_idx(i + 1) + j] += -att[j]
        for k in (i, i + 1):
            if down_is_unknown(k):
                A[rbase : rbase + ng1, down_idx(k) : down_idx(k) + ng1] += D @ RWud
            if up_is_unknown(k):
                A[rbase : rbase + ng1, up_idx(k) : up_idx(k) + ng1] += D @ RWuuR
        b[rbase : rbase + ng1] = local
        row += ng1

    assert row == N
    return {
        "A": A,
        "b": b,
        "down_idx": down_idx,
        "up_idx": up_idx,
        "down_is_unknown": down_is_unknown,
        "up_is_unknown": up_is_unknown,
        "include_boa_up": include_boa_up,
        "nlr": nlr,
        "ng1": ng1,
    }


def extract_fields(x, spec):
    ng1, nlr = spec["ng1"], spec["nlr"]
    I_down = np.zeros((nlr + 1, ng1))
    I_up = np.zeros((nlr + 1, ng1))
    for i in range(1, nlr + 1):
        I_down[i, :] = x[spec["down_idx"](i) : spec["down_idx"](i) + ng1]
    up_max = nlr if spec["include_boa_up"] else nlr - 1
    for i in range(0, up_max + 1):
        I_up[i, :] = x[spec["up_idx"](i) : spec["up_idx"](i) + ng1]
    return I_down, I_up


def pack_state_to_x(I_down, I_up, spec):
    ng1, nlr = spec["ng1"], spec["nlr"]
    N = spec["A"].shape[0]
    x = np.zeros(N)
    for i in range(1, nlr + 1):
        x[spec["down_idx"](i) : spec["down_idx"](i) + ng1] = I_down[i, :]
    up_max = nlr if spec["include_boa_up"] else nlr - 1
    for i in range(0, up_max + 1):
        x[spec["up_idx"](i) : spec["up_idx"](i) + ng1] = I_up[i, :]
    return x


def _two_layer_oracle_setup(m, mu0, rho, ng1=2):
    tau_list = [0.05, 0.08]
    omega_list = [0.9, 0.4]
    xk_list = [[1.0, 0.2, 0.1], [1.0, -0.3, 0.4, 0.05]]
    profile = _n_layer_profile(tau_list, omega_list, xk_list, rho)
    dtau_max = 1.0  # 1 element per physical layer
    grid = multilayer_element_grid(profile, dtau_max)
    quadrature = double_gauss_hemisphere_quadrature(ng1)
    lib = multilayer_fourier_operator_library(grid, quadrature, nm=m + 1)

    xk_rt_by_layer = [lib.operator_for_layer(layer, m).xk_rt_gs for layer in range(profile.n_layers)]
    W_by_layer = [lib.operator_for_layer(layer, m).W for layer in range(profile.n_layers)]
    mask = [int(x) for x in grid.element_parent_layer]
    spec = assemble_multilayer_linear_system(
        quadrature, grid.tau_element_boundary, mask, xk_rt_by_layer, W_by_layer, m, mu0, rho, profile.tau_total
    )
    return lib, spec


# ---------------------------------------------------------------------------
# Basic API / validation
# ---------------------------------------------------------------------------


def test_rejects_invalid_nit():
    lib = _tiny_library()
    with pytest.raises(ValueError):
        multilayer_gauss_seidel_fourier_order(lib, 0, 0.5, -1)


def test_rejects_invalid_m():
    lib = _tiny_library(m_max=1)
    with pytest.raises(ValueError):
        multilayer_gauss_seidel_fourier_order(lib, 2, 0.5, 3)


def test_rejects_invalid_mu0():
    lib = _tiny_library()
    with pytest.raises(ValueError):
        multilayer_gauss_seidel_fourier_order(lib, 0, 0.0, 3)


def test_rejects_non_operator_library():
    with pytest.raises(ValueError):
        multilayer_gauss_seidel_fourier_order(object(), 0, 0.5, 3)


def test_second_and_higher_order_field_rejects_wrong_type():
    with pytest.raises(ValueError):
        multilayer_second_and_higher_order_field(object())


def test_result_arrays_are_read_only():
    lib = _tiny_library()
    result = multilayer_gauss_seidel_fourier_order(lib, 0, 0.6, 2)
    for arr in (
        result.I_down_single,
        result.I_up_single,
        result.direct_surface_warm_start,
        result.I_down_initial,
        result.I_up_initial,
        result.I_down_final,
        result.I_up_final,
    ):
        with pytest.raises(ValueError):
            arr[0, 0] = 1.0


def test_deterministic_repeatability():
    lib = _tiny_library()

    def run():
        r = multilayer_gauss_seidel_fourier_order(lib, 0, 0.6, 3)
        return (np.array(r.I_down_final), np.array(r.I_up_final))

    assert_deterministic(run)


def test_field_history_not_forced_by_default():
    lib = _tiny_library()
    result = multilayer_gauss_seidel_fourier_order(lib, 0, 0.6, 5)
    assert result.field_history is None
    result_with_history = multilayer_gauss_seidel_fourier_order(lib, 0, 0.6, 5, return_field_history=True)
    assert result_with_history.field_history is not None
    assert len(result_with_history.field_history) == 6  # iterations 0..5 inclusive


def test_no_adaptive_stopping_parameter_exists():
    import inspect

    sig = inspect.signature(multilayer_gauss_seidel_fourier_order)
    names = set(sig.parameters.keys())
    assert "tol" not in names
    assert "atol" not in names
    assert "rtol" not in names


# ---------------------------------------------------------------------------
# Seed / boundary conditions (this task's instructions 3-5)
# ---------------------------------------------------------------------------


def test_seed_toa_and_boa_boundaries():
    lib = _tiny_library(rho=0.4)
    seed = multilayer_atmospheric_single_scattering_fourier_seed(lib, 0, 0.6)
    assert np.all(seed.I_down[0, :] == 0.0)
    assert np.all(seed.I_up[-1, :] == 0.0)  # atmosphere-only, independent of rho


def test_seed_matches_t040g_sweep_with_zero_operator_and_zero_rho():
    """The seed recurrence must reproduce T040G's own local-direct-source
    equations exactly (this task's own instruction 4): a T040G sweep
    started from an all-zero state, with W artificially zeroed and
    rho=0, is mathematically the SAME recurrence as the seed builder."""
    import dataclasses

    profile = _n_layer_profile([0.06, 0.05], [0.7, 0.5], [[1.0, 0.2, 0.1], [1.0, -0.1, 0.3]], rho=0.0)
    grid = multilayer_element_grid(profile, dtau_max=0.02)
    quadrature = double_gauss_hemisphere_quadrature(3)
    lib = multilayer_fourier_operator_library(grid, quadrature, nm=2)

    for m in (0, 1):
        seed = multilayer_atmospheric_single_scattering_fourier_seed(lib, m, 0.6)

        zeroed_ops = tuple(
            tuple(dataclasses.replace(op, W=np.zeros_like(op.W)) for op in layer_ops) for layer_ops in lib.operators
        )
        zeroed_lib = dataclasses.replace(lib, operators=zeroed_ops)
        n_elements = grid.n_elements
        ng1 = quadrature.ng1
        zero_state = np.zeros((n_elements + 1, ng1))
        swept = one_multilayer_gauss_seidel_sweep(zeroed_lib, m, 0.6, zero_state, zero_state)

        assert np.max(np.abs(seed.I_down - swept.I_down)) <= ATOL_ARITHMETIC
        assert np.max(np.abs(seed.I_up - swept.I_up)) <= ATOL_ARITHMETIC


# ---------------------------------------------------------------------------
# Direct-surface warm start (this task's instruction 6)
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("m", [1, 2, 3])
def test_warm_start_zero_for_m_greater_0(m):
    lib = _tiny_library(m_max=3, rho=0.5)
    warm = multilayer_direct_surface_warm_start(lib, m, 0.6)
    assert np.all(warm == 0.0)


def test_warm_start_zero_for_rho_zero():
    lib = _tiny_library(rho=0.0)
    warm = multilayer_direct_surface_warm_start(lib, 0, 0.6)
    assert np.all(warm == 0.0)


def test_warm_start_boa_value_matches_direct_beam_formula():
    tau0, rho, mu0 = 0.5, 0.35, 0.7
    lib = _tiny_library(tau0=tau0, rho=rho)
    warm = multilayer_direct_surface_warm_start(lib, 0, mu0)
    expected_boa = 2.0 * rho * mu0 * np.exp(-tau0 / mu0)
    assert np.max(np.abs(warm[-1, :] - expected_boa)) <= ATOL_ARITHMETIC


def test_warm_start_matches_t030j_helper_at_every_boundary():
    lib = _tiny_library(tau0=0.4, rho=0.3)
    grid = lib.grid
    quadrature = lib.quadrature
    mu0 = 0.6
    warm = multilayer_direct_surface_warm_start(lib, 0, mu0)
    tau_col = grid.tau_element_boundary[:, np.newaxis]
    mup_row = quadrature.mu_hemisphere[np.newaxis, :]
    expected = direct_surface_warm_start_upward(0, 0.3, mu0, grid.profile.tau_total, tau_col, mup_row)
    assert np.max(np.abs(warm - expected)) <= ATOL_ARITHMETIC


# ---------------------------------------------------------------------------
# Initial-state / nit=0/1 semantics (this task's instructions 7/9/17)
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("m", [0, 1])
@pytest.mark.parametrize("rho", [0.0, 0.3])
def test_initial_state_construction(m, rho):
    lib = _tiny_library(m_max=1, rho=rho)
    result = multilayer_gauss_seidel_fourier_order(lib, m, 0.6, 0)
    assert np.array_equal(result.I_down_initial, result.I_down_single)
    assert np.array_equal(result.I_up_initial, result.I_up_single + result.direct_surface_warm_start)
    # nit=0 returns the initial state exactly:
    assert np.array_equal(result.I_down_final, result.I_down_initial)
    assert np.array_equal(result.I_up_final, result.I_up_initial)
    assert result.nit == 0
    assert len(result.history) == 0


@pytest.mark.parametrize("m", [0, 1])
def test_nit_one_equals_explicit_t040g_sweep_on_initial_state(m):
    lib = _tiny_library(m_max=1, rho=0.3)
    r0 = multilayer_gauss_seidel_fourier_order(lib, m, 0.6, 0)
    r1 = multilayer_gauss_seidel_fourier_order(lib, m, 0.6, 1)

    expected = one_multilayer_gauss_seidel_sweep(lib, m, 0.6, r0.I_down_initial, r0.I_up_initial)

    assert np.max(np.abs(r1.I_down_final - expected.I_down)) <= ATOL_ARITHMETIC
    assert np.max(np.abs(r1.I_up_final - expected.I_up)) <= ATOL_ARITHMETIC


def test_multi_iteration_reference_loop():
    lib = _tiny_library(m_max=1, rho=0.3)
    m = 0
    nit = 5
    r0 = multilayer_gauss_seidel_fourier_order(lib, m, 0.6, 0)
    I_down, I_up = r0.I_down_initial, r0.I_up_initial
    for _ in range(nit):
        sw = one_multilayer_gauss_seidel_sweep(lib, m, 0.6, I_down, I_up)
        I_down, I_up = sw.I_down, sw.I_up

    result = multilayer_gauss_seidel_fourier_order(lib, m, 0.6, nit)
    assert np.max(np.abs(result.I_down_final - I_down)) <= ATOL_ARITHMETIC
    assert np.max(np.abs(result.I_up_final - I_up)) <= ATOL_ARITHMETIC


# ---------------------------------------------------------------------------
# No-double-count negative control (this task's instruction 8)
# ---------------------------------------------------------------------------


def _broken_driver_double_counts_warm_start(operator_library, m, mu0, nit):
    """Deliberately WRONG variant: re-adds the direct-surface warm start
    after every sweep, instead of only at initialization."""
    seed = multilayer_atmospheric_single_scattering_fourier_seed(operator_library, m, mu0)
    warm = multilayer_direct_surface_warm_start(operator_library, m, mu0)
    I_down = np.array(seed.I_down, copy=True)
    I_up = np.array(seed.I_up, copy=True) + warm
    for _ in range(nit):
        sw = one_multilayer_gauss_seidel_sweep(operator_library, m, mu0, I_down, I_up)
        I_down, I_up = sw.I_down, np.array(sw.I_up, copy=True) + warm  # BUG: double count
    return I_down, I_up


def test_no_double_count_regression():
    lib = _tiny_library(m_max=1, rho=0.4)
    m = 0
    nit = 3
    correct = multilayer_gauss_seidel_fourier_order(lib, m, 0.6, nit)
    broken_down, broken_up = _broken_driver_double_counts_warm_start(lib, m, 0.6, nit)

    down_diff = float(np.max(np.abs(correct.I_down_final - broken_down)))
    up_diff = float(np.max(np.abs(correct.I_up_final - broken_up)))
    assert down_diff > 1e-6 or up_diff > 1e-6, "no-double-count regression failed to detect the bug"


# ---------------------------------------------------------------------------
# PRIMARY BRIDGE INVARIANT (this task's instruction 18): homogeneous
# one-physical-layer reduction to T030L4
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("m", [0, 1, 2])
@pytest.mark.parametrize("rho", [0.0, 0.3])
def test_homogeneous_reduction_to_t030l4(m, rho):
    ng1 = 4
    nlr = 6
    tau0 = 0.6
    omega0 = 0.8
    mu0 = mu0_from_solar_zenith_angle_deg(45.0)
    nit = 4
    xk = rayleigh_phase_moments()  # len 3 <= 2*ng1=8: no GS truncation

    q30 = double_gauss_hemisphere_quadrature(ng1)
    grid30 = element_layer_grid(tau0, nlr)
    xk_rt = apply_single_scattering_albedo_scaling(xk, omega0)
    t030 = gauss_seidel_fourier_order(q30, grid30, m, mu0, xk_rt, rho, nit)

    profile = _one_layer_profile(tau0, omega0, xk, rho)
    dtau_max = tau0 / nlr
    grid40 = multilayer_element_grid(profile, dtau_max)
    assert grid40.n_elements == nlr
    q40 = double_gauss_hemisphere_quadrature(ng1)
    lib = multilayer_fourier_operator_library(grid40, q40, nm=m + 1)

    t040 = multilayer_gauss_seidel_fourier_order(lib, m, mu0, nit)

    assert np.max(np.abs(t040.I_down_single - t030.I_down_single)) <= ATOL_BRIDGE
    assert np.max(np.abs(t040.I_up_single - t030.I_up_single)) <= ATOL_BRIDGE
    assert np.max(np.abs(t040.I_down_initial - t030.I_down_single)) <= ATOL_BRIDGE
    assert np.max(np.abs(t040.I_down_final - t030.I_down_final)) <= ATOL_BRIDGE
    assert np.max(np.abs(t040.I_up_final - t030.I_up_final)) <= ATOL_BRIDGE

    t040_2plus_down, t040_2plus_up = multilayer_second_and_higher_order_field(t040)
    t030_2plus_down, t030_2plus_up = t030_second_and_higher_order_field(t030)
    assert np.max(np.abs(t040_2plus_down - t030_2plus_down)) <= ATOL_BRIDGE
    assert np.max(np.abs(t040_2plus_up - t030_2plus_up)) <= ATOL_BRIDGE

    # This task's instruction 19: warm-start field itself, independently.
    if m == 0:
        tau_col = grid30.tau_boundaries[:, np.newaxis]
        mup_row = q30.mu_hemisphere[np.newaxis, :]
        expected_warm = direct_surface_warm_start_upward(0, rho, mu0, grid30.tau0, tau_col, mup_row)
        assert np.max(np.abs(t040.direct_surface_warm_start - expected_warm)) <= ATOL_BRIDGE


# ---------------------------------------------------------------------------
# Independent Ax=b fixed-point oracle (this task's instructions 20/21)
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("m", [0, 1])
@pytest.mark.parametrize("rho", [0.0, 0.25])
def test_converges_to_independent_fixed_point(m, rho):
    mu0 = 0.6
    lib, spec = _two_layer_oracle_setup(m, mu0, rho)
    x = np.linalg.solve(spec["A"], spec["b"])
    ref_down, ref_up = extract_fields(x, spec)

    result = multilayer_gauss_seidel_fourier_order(lib, m, mu0, 60)  # diagnostic-only large nit

    down_err = float(np.max(np.abs(result.I_down_final[1:] - ref_down[1:])))
    up_max = spec["nlr"] if spec["include_boa_up"] else spec["nlr"] - 1
    up_err = float(np.max(np.abs(result.I_up_final[: up_max + 1] - ref_up[: up_max + 1])))
    assert down_err <= ATOL_ORACLE, f"down mismatch: {down_err}"
    assert up_err <= ATOL_ORACLE, f"up mismatch: {up_err}"


def test_fixed_point_residual_shrinks_with_iteration():
    mu0 = 0.6
    m, rho = 0, 0.25
    lib, spec = _two_layer_oracle_setup(m, mu0, rho)
    A, b = spec["A"], spec["b"]

    residuals = []
    for nit in (0, 1, 2, 5, 10, 20, 40):
        result = multilayer_gauss_seidel_fourier_order(lib, m, mu0, nit)
        x = pack_state_to_x(result.I_down_final, result.I_up_final, spec)
        residuals.append(float(np.linalg.norm(A @ x - b)))

    assert residuals[-1] < residuals[0]
    assert residuals[-1] < 1e-6
    # Broadly decreasing (not necessarily strictly monotonic every step):
    assert residuals[-1] < residuals[len(residuals) // 2]


# ---------------------------------------------------------------------------
# Iteration-count monotonic diagnostic (this task's instruction 22)
# ---------------------------------------------------------------------------


def test_iteration_count_convergence_diagnostic():
    lib = _tiny_library(ng1=3, m_max=1, tau0=0.4, omega0=0.85, rho=0.3)
    result = multilayer_gauss_seidel_fourier_order(lib, 0, 0.6, 20, return_field_history=True)
    assert len(result.history) == 20
    changes = [d.max_abs_change for d in result.history]
    # Approach toward a stable fixed point: the LAST change is much
    # smaller than the FIRST (norm/change convergence, not a claim that
    # every individual step is strictly monotonic).
    assert changes[-1] < changes[0]
    assert changes[-1] < 1e-6


# ---------------------------------------------------------------------------
# Warm-start fixed-point invariance (this task's instruction 23)
# ---------------------------------------------------------------------------


def _driver_with_zero_warm_start(operator_library, m, mu0, nit):
    """Diagnostic-only variant (test-only, never production): iteration
    0 uses the atmospheric seed WITHOUT the direct-surface warm start."""
    seed = multilayer_atmospheric_single_scattering_fourier_seed(operator_library, m, mu0)
    I_down = np.array(seed.I_down, copy=True)
    I_up = np.array(seed.I_up, copy=True)  # no warm start added
    for _ in range(nit):
        sw = one_multilayer_gauss_seidel_sweep(operator_library, m, mu0, I_down, I_up)
        I_down, I_up = sw.I_down, sw.I_up
    return I_down, I_up


def test_warm_start_fixed_point_invariance():
    lib = _tiny_library(ng1=3, m_max=1, tau0=0.4, omega0=0.85, rho=0.35)
    mu0 = 0.6
    m = 0

    correct_low = multilayer_gauss_seidel_fourier_order(lib, m, mu0, 2)
    zero_low_down, zero_low_up = _driver_with_zero_warm_start(lib, m, mu0, 2)
    low_diff = float(np.max(np.abs(correct_low.I_up_final - zero_low_up)))
    assert low_diff > 1e-4, "trajectories should differ at low nit"

    correct_high = multilayer_gauss_seidel_fourier_order(lib, m, mu0, 60)
    zero_high_down, zero_high_up = _driver_with_zero_warm_start(lib, m, mu0, 60)
    high_diff_down = float(np.max(np.abs(correct_high.I_down_final - zero_high_down)))
    high_diff_up = float(np.max(np.abs(correct_high.I_up_final - zero_high_up)))
    assert high_diff_down <= 1e-6
    assert high_diff_up <= 1e-6


# ---------------------------------------------------------------------------
# Zero-scattering / vacuum column (this task's instructions 15/16)
# ---------------------------------------------------------------------------


def test_zero_scattering_zero_surface_gives_zero_for_any_nit():
    profile = _one_layer_profile(0.4, omega0=0.0, xk=[1.0, 0.0, 0.5], rho=0.0)
    grid = multilayer_element_grid(profile, 0.1)
    quadrature = double_gauss_hemisphere_quadrature(3)
    lib = multilayer_fourier_operator_library(grid, quadrature, nm=1)

    for nit in (0, 1, 5):
        result = multilayer_gauss_seidel_fourier_order(lib, 0, 0.6, nit)
        assert np.all(result.I_down_final == 0.0)
        assert np.all(result.I_up_final == 0.0)


def test_zero_scattering_with_surface_stabilizes_after_iteration_zero():
    profile = _one_layer_profile(0.4, omega0=0.0, xk=[1.0, 0.0, 0.5], rho=0.3)
    grid = multilayer_element_grid(profile, 0.1)
    quadrature = double_gauss_hemisphere_quadrature(3)
    lib = multilayer_fourier_operator_library(grid, quadrature, nm=1)
    mu0 = 0.6

    r0 = multilayer_gauss_seidel_fourier_order(lib, 0, mu0, 0)
    r10 = multilayer_gauss_seidel_fourier_order(lib, 0, mu0, 10)

    assert np.all(r0.I_down_initial == 0.0)
    assert np.max(np.abs(r0.I_up_initial - r0.direct_surface_warm_start)) <= ATOL_ARITHMETIC
    # Pure extinction, W=0: the initial warm-started field is ALREADY
    # the fixed point -- further sweeps leave it unchanged.
    assert np.max(np.abs(r10.I_down_final - r0.I_down_initial)) <= ATOL_ARITHMETIC
    assert np.max(np.abs(r10.I_up_final - r0.I_up_initial)) <= ATOL_ARITHMETIC


def test_vacuum_column_warm_start_is_2rho_mu0_everywhere():
    profile = _one_layer_profile(0.0, omega0=0.0, xk=[1.0, 0.0, 0.5], rho=0.4)
    grid = multilayer_element_grid(profile, 0.1)
    assert grid.n_elements == 1
    assert np.all(grid.element_delta_tau_ext == 0.0)
    quadrature = double_gauss_hemisphere_quadrature(3)
    lib = multilayer_fourier_operator_library(grid, quadrature, nm=1)
    mu0 = 0.6

    warm = multilayer_direct_surface_warm_start(lib, 0, mu0)
    expected = 2.0 * 0.4 * mu0
    assert np.max(np.abs(warm - expected)) <= ATOL_ARITHMETIC

    r5 = multilayer_gauss_seidel_fourier_order(lib, 0, mu0, 5)
    assert np.max(np.abs(r5.I_up_final - expected)) <= ATOL_ARITHMETIC
    assert np.all(r5.I_down_final == 0.0)


# ---------------------------------------------------------------------------
# Case 3/4 relation (this task's instruction 24) and benchmark-scale
# smoke test (this task's instructions 25/27)
# ---------------------------------------------------------------------------

CASE_CONFIG = {
    "iprt_b1": {"ng1": 8, "nm": 3, "sza": 60.0},
    "iprt_b2": {"ng1": 8, "nm": 3, "sza": 60.0},
    "iprt_b3": {"ng1": 32, "nm": 16, "sza": 30.0},
    "iprt_b3_lambert": {"ng1": 32, "nm": 16, "sza": 30.0},
}
_REDUCED_NM = 2
DTAU_MAX = 0.01


@pytest.fixture(scope="module")
def case_library():
    cache = {}

    def _build(case, nm=None):
        cfg = CASE_CONFIG[case]
        key = (case, nm if nm is not None else cfg["nm"])
        if key not in cache:
            p = load_case_vertical_profile(case)
            g = multilayer_element_grid(p, DTAU_MAX)
            q = double_gauss_hemisphere_quadrature(cfg["ng1"])
            cache[key] = multilayer_fourier_operator_library(g, q, nm=key[1])
        return cache[key]

    return _build


def test_case3_case4_relation(case_library):
    """This task's own instruction 24. **Important subtlety, verified by
    direct diagnostic before writing this assertion** (not assumed):
    `rho` only enters the sweep at the BOA boundary, so the DOWNWARD
    INITIAL state (iteration 0, before any sweep) is always identical
    between Case3/Case4 for every `m`. For `m>0` the warm start is
    exactly `0`, so the ENTIRE trajectory (down and up, every iteration)
    stays identical. For `m=0`, the warm-started `I_up_initial` differs
    -- and because the diffuse operator `W` couples up/down WITHIN a
    sweep (its off-diagonal blocks are generally nonzero for a
    non-isotropic phase function), that difference propagates into
    BOTH the down and up fields over repeated sweeps. This task's own
    wording captures this exactly: "subsequent divergence is
    surface-driven" -- not "downward stays identical forever". A first
    draft of the standalone validation script incorrectly asserted
    down_final equality for m=0 too; confirmed by direct diagnostic
    (`m=1,2` down_final diff exactly `0.0`; only `m=0` differs) to be a
    validation-script assumption error, not a production-code defect
    (DECISIONS.md D045)."""
    lib3 = case_library("iprt_b3", nm=_REDUCED_NM)
    lib4 = case_library("iprt_b3_lambert", nm=_REDUCED_NM)
    mu0 = mu0_from_solar_zenith_angle_deg(30.0)

    for m in range(_REDUCED_NM):
        r3 = multilayer_gauss_seidel_fourier_order(lib3, m, mu0, 3)
        r4 = multilayer_gauss_seidel_fourier_order(lib4, m, mu0, 3)

        assert np.array_equal(r3.I_down_single, r4.I_down_single)
        assert np.array_equal(r3.I_down_initial, r4.I_down_initial)

        if m == 0:
            assert not np.array_equal(r3.I_up_initial, r4.I_up_initial)
            assert not np.array_equal(r3.direct_surface_warm_start, r4.direct_surface_warm_start)
            assert not np.array_equal(r3.I_up_final, r4.I_up_final)
            assert not np.array_equal(r3.I_down_final, r4.I_down_final), (
                "m=0 downward field is expected to diverge too, after enough sweeps, via "
                "the diffuse operator's up/down coupling -- not a bug"
            )
        else:
            assert np.array_equal(r3.I_up_initial, r4.I_up_initial)
            assert np.array_equal(r3.I_up_final, r4.I_up_final)
            assert np.array_equal(r3.I_down_final, r4.I_down_final)


@pytest.mark.parametrize("case", CASE_NAMES)
def test_benchmark_scale_nit10_finite_and_deterministic(case, case_library):
    cfg = CASE_CONFIG[case]
    lib = case_library(case, nm=_REDUCED_NM)
    mu0 = mu0_from_solar_zenith_angle_deg(cfg["sza"])
    n_elements = lib.grid.n_elements
    ng1 = lib.quadrature.ng1
    expected_shape = (n_elements + 1, ng1)

    for m in range(_REDUCED_NM):

        def run(m=m):
            r = multilayer_gauss_seidel_fourier_order(lib, m, mu0, 10)
            return (np.array(r.I_down_final), np.array(r.I_up_final))

        down, up = run()
        assert_finite(down, name=f"{case} m={m} I_down_final")
        assert_finite(up, name=f"{case} m={m} I_up_final")
        assert down.shape == expected_shape
        assert up.shape == expected_shape
        assert_deterministic(run)
