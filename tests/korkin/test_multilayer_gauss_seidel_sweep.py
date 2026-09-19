"""T040G: exact-mathematics validation of exactly one complete
multilayer Gauss-Seidel sweep (downward -> BOA Lambertian boundary ->
upward), for one Fourier order
(`venus_rt.rt.multilayer.gauss_seidel_sweep`).

**Exactly one sweep. No iteration driver, no `nit`-loop, no warm start,
no benchmark comparison** -- all T040H onward. Every comparison here is
against: (a) T030L3's own already-validated single-layer sweep, in the
homogeneous limit (the PRIMARY bridge invariant, this task's instruction
19); (b) an independent reference sweep, written fresh in this test
file from already-validated T030G/T030L1/T030L2 primitives (never
calling the production `one_multilayer_gauss_seidel_sweep`), generalized
to a per-element parent-layer lookup (instructions 20/23); (c)
deliberately-broken alternate implementations shown to differ from the
correct production result (negative controls, instructions 21/22); (d)
boundary/bookkeeping identities and benchmark-scale smoke checks
(instructions 16-18/24/28/29).
"""

from __future__ import annotations

import dataclasses

import numpy as np
import pytest

from venus_rt.rt.korkin_single_layer.diffuse_scattering_operator import (
    build_diffuse_scattering_operator_rt,
)
from venus_rt.rt.korkin_single_layer.direct_beam_surface_reflection import (
    direct_beam_lambertian_reflection_boa,
)
from venus_rt.rt.korkin_single_layer.fourier_single_scattering import (
    atmosphere_single_scattering_fourier_downward,
    atmosphere_single_scattering_fourier_seed,
    atmosphere_single_scattering_fourier_upward,
)
from venus_rt.rt.korkin_single_layer.gauss_seidel_sweep import (
    one_gauss_seidel_sweep,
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
from venus_rt.rt.multilayer.gauss_seidel_sweep import (
    MultilayerGaussSeidelSweepResult,
    one_multilayer_gauss_seidel_sweep,
)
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

ATOL_BRIDGE = 1e-10
ATOL_ORACLE = 1e-12
ATOL_ARITHMETIC = 1e-13


# ---------------------------------------------------------------------------
# Synthetic profile helpers (never the frozen benchmark data -- that is
# covered separately by the Case 3/4 and benchmark-scale smoke sections
# below, which DO use the real archived cases)
# ---------------------------------------------------------------------------


def _one_layer_profile(tau0, omega0, xk, rho):
    """A single-physical-layer profile with total optical depth `tau0`,
    single-scattering albedo `omega0`, phase moments `xk` (put entirely
    into the Rayleigh slot -- the label is immaterial, only the
    resulting `xk_eff`/`omega` matter), Lambertian albedo `rho`."""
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
    """A profile of `len(tau_list)` physical layers with GENUINELY
    DISTINCT per-layer phase-moment arrays (`phase_moment_library`, one
    table entry per layer -- this task's own §13 "real gap" the frozen
    benchmark cases never exercise, deliberately covered here)."""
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


# ---------------------------------------------------------------------------
# Independent reference sweep (instructions 20/23 -- never calls the
# production one_multilayer_gauss_seidel_sweep; assembled fresh from
# already-validated T030G/T030L1/T030L2 primitives, generalized here to
# an explicit per-element `mask` lookup)
# ---------------------------------------------------------------------------


def reference_multilayer_one_sweep(
    quadrature, tau_boundary, mask, xk_rt_by_layer, W_by_layer, mu0, m, rho, tau0, I_down_in, I_up_in
):
    ng1 = quadrature.ng1
    n_elements = len(mask)
    mu_h = quadrature.mu_hemisphere
    w_h = quadrature.w_hemisphere

    I_down = np.array(I_down_in, dtype=float, copy=True)
    I_up = np.array(I_up_in, dtype=float, copy=True)
    I_down[0, :] = 0.0

    def J_at(W, i):
        vec = np.concatenate((I_up[i, :][::-1], I_down[i, :]))
        J_full = W @ vec
        return J_full[:ng1][::-1], J_full[ng1:]

    for e in range(n_elements):
        layer = mask[e]
        xk_rt = xk_rt_by_layer[layer]
        W = W_by_layer[layer]
        tau_a = tau_boundary[e]
        dtau = tau_boundary[e + 1] - tau_boundary[e]
        _, Ja_down = J_at(W, e)
        _, Jb_down = J_at(W, e + 1)
        Jbar = 0.5 * (Ja_down + Jb_down)
        local = np.exp(-tau_a / mu0) * atmosphere_single_scattering_fourier_downward(mu_h, mu0, m, dtau, xk_rt)
        att = np.exp(-dtau / mu_h)
        I_down[e + 1, :] = I_down[e, :] * att + local + (1.0 - att) * Jbar

    if m == 0 and rho > 0.0:
        diffuse = 2.0 * rho * np.sum(w_h * mu_h * I_down[-1, :])
        direct = direct_beam_lambertian_reflection_boa(rho, mu0, tau0)
        I_up[-1, :] = diffuse + direct
    else:
        I_up[-1, :] = 0.0

    for e in range(n_elements - 1, -1, -1):
        layer = mask[e]
        xk_rt = xk_rt_by_layer[layer]
        W = W_by_layer[layer]
        tau_a = tau_boundary[e]
        dtau = tau_boundary[e + 1] - tau_boundary[e]
        Ja_up, _ = J_at(W, e)
        Jb_up, _ = J_at(W, e + 1)
        Jbar = 0.5 * (Ja_up + Jb_up)
        local = np.exp(-tau_a / mu0) * atmosphere_single_scattering_fourier_upward(-mu_h, mu0, m, 0.0, dtau, xk_rt)
        att = np.exp(-dtau / mu_h)
        I_up[e, :] = I_up[e + 1, :] * att + local + (1.0 - att) * Jbar

    return I_down, I_up


def _production_and_reference(profile, dtau_max, ng1, m, mu0, rho, I_down_in, I_up_in):
    """Shared setup: build the production operator library and the
    matching independent-oracle ingredients from the SAME profile."""
    grid = multilayer_element_grid(profile, dtau_max)
    quadrature = double_gauss_hemisphere_quadrature(ng1)
    operator_library = multilayer_fourier_operator_library(grid, quadrature, nm=m + 1)

    production = one_multilayer_gauss_seidel_sweep(operator_library, m, mu0, I_down_in, I_up_in)

    xk_rt_by_layer = []
    W_by_layer = []
    for layer in range(profile.n_layers):
        op = operator_library.operator_for_layer(layer, m)
        xk_rt_by_layer.append(np.array(op.xk_rt_gs, copy=True))
        W_by_layer.append(np.array(op.W, copy=True))

    mask = [int(x) for x in grid.element_parent_layer]
    tau_boundary = np.array(grid.tau_element_boundary, copy=True)
    ref_down, ref_up = reference_multilayer_one_sweep(
        quadrature, tau_boundary, mask, xk_rt_by_layer, W_by_layer, mu0, m, rho, profile.tau_total, I_down_in, I_up_in
    )
    return production, ref_down, ref_up, grid, quadrature, operator_library


# ---------------------------------------------------------------------------
# Basic API / shape / validation
# ---------------------------------------------------------------------------


def _tiny_library(ng1=2, m_max=1, tau0=0.3, omega0=0.5, rho=0.2):
    profile = _one_layer_profile(tau0, omega0, [1.0, 0.1, 0.4], rho)
    grid = multilayer_element_grid(profile, dtau_max=1.0)
    quadrature = double_gauss_hemisphere_quadrature(ng1)
    return multilayer_fourier_operator_library(grid, quadrature, nm=m_max + 1)


def test_rejects_wrong_shaped_state():
    lib = _tiny_library()
    n = lib.grid.n_elements
    ng1 = lib.quadrature.ng1
    bad = np.zeros((n, ng1))  # missing one row
    good = np.zeros((n + 1, ng1))
    with pytest.raises(ValueError):
        one_multilayer_gauss_seidel_sweep(lib, 0, 0.5, bad, good)
    with pytest.raises(ValueError):
        one_multilayer_gauss_seidel_sweep(lib, 0, 0.5, good, bad)


def test_rejects_nonfinite_state():
    lib = _tiny_library()
    n = lib.grid.n_elements
    ng1 = lib.quadrature.ng1
    good = np.zeros((n + 1, ng1))
    bad = np.array(good)
    bad[0, 0] = np.nan
    with pytest.raises(ValueError):
        one_multilayer_gauss_seidel_sweep(lib, 0, 0.5, bad, good)


def test_rejects_invalid_m():
    lib = _tiny_library(m_max=1)
    n = lib.grid.n_elements
    ng1 = lib.quadrature.ng1
    state = np.zeros((n + 1, ng1))
    with pytest.raises(ValueError):
        one_multilayer_gauss_seidel_sweep(lib, -1, 0.5, state, state)
    with pytest.raises(ValueError):
        one_multilayer_gauss_seidel_sweep(lib, 2, 0.5, state, state)  # nm=2, valid m in {0,1}


def test_rejects_invalid_mu0_no_silent_clipping():
    lib = _tiny_library()
    n = lib.grid.n_elements
    ng1 = lib.quadrature.ng1
    state = np.zeros((n + 1, ng1))
    with pytest.raises(ValueError):
        one_multilayer_gauss_seidel_sweep(lib, 0, 0.0, state, state)
    with pytest.raises(ValueError):
        one_multilayer_gauss_seidel_sweep(lib, 0, 1.0 + 1e-9, state, state)


def test_rejects_non_operator_library():
    with pytest.raises(ValueError):
        one_multilayer_gauss_seidel_sweep(object(), 0, 0.5, np.zeros((2, 2)), np.zeros((2, 2)))


def test_no_mutation_of_inputs():
    lib = _tiny_library()
    n = lib.grid.n_elements
    ng1 = lib.quadrature.ng1
    rng = np.random.default_rng(1)
    I_down_in = rng.uniform(0.0, 0.2, size=(n + 1, ng1))
    I_up_in = rng.uniform(0.0, 0.2, size=(n + 1, ng1))
    I_down_in[0, :] = 3.0  # deliberately nonzero, to check it is not silently mutated
    snap_down = np.array(I_down_in, copy=True)
    snap_up = np.array(I_up_in, copy=True)

    one_multilayer_gauss_seidel_sweep(lib, 0, 0.6, I_down_in, I_up_in)

    assert np.array_equal(I_down_in, snap_down)
    assert np.array_equal(I_up_in, snap_up)


def test_toa_boundary_enforced_even_if_input_nonzero():
    lib = _tiny_library()
    n = lib.grid.n_elements
    ng1 = lib.quadrature.ng1
    I_down_in = np.full((n + 1, ng1), 5.0)
    I_up_in = np.zeros((n + 1, ng1))
    result = one_multilayer_gauss_seidel_sweep(lib, 0, 0.6, I_down_in, I_up_in)
    assert np.all(result.I_down[0, :] == 0.0)


def test_result_arrays_are_read_only():
    lib = _tiny_library()
    n = lib.grid.n_elements
    ng1 = lib.quadrature.ng1
    state = np.zeros((n + 1, ng1))
    result = one_multilayer_gauss_seidel_sweep(lib, 0, 0.6, state, state)
    with pytest.raises(ValueError):
        result.I_down[0, 0] = 1.0
    with pytest.raises(ValueError):
        result.I_up[0, 0] = 1.0


def test_deterministic_repeatability():
    lib = _tiny_library()
    n = lib.grid.n_elements
    ng1 = lib.quadrature.ng1
    rng = np.random.default_rng(3)
    I_down_in = rng.uniform(0.0, 0.3, size=(n + 1, ng1))
    I_up_in = rng.uniform(0.0, 0.3, size=(n + 1, ng1))

    def run():
        r = one_multilayer_gauss_seidel_sweep(lib, 0, 0.55, I_down_in, I_up_in)
        return (np.array(r.I_down), np.array(r.I_up))

    assert_deterministic(run)


def test_no_iteration_driver_parameter_exists():
    import inspect

    sig = inspect.signature(one_multilayer_gauss_seidel_sweep)
    names = set(sig.parameters.keys())
    assert "nit" not in names
    assert "rho" not in names  # rho must be read from the profile, never a separate parameter


# ---------------------------------------------------------------------------
# PRIMARY BRIDGE INVARIANT (this task's instruction 19): homogeneous
# one-physical-layer reduction to T030L3's own already-validated
# `one_gauss_seidel_sweep`
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("m", [0, 1, 2])
@pytest.mark.parametrize("rho", [0.0, 0.3])
def test_homogeneous_reduction_to_t030l3(m, rho):
    ng1 = 4
    nlr = 6
    tau0 = 0.6
    omega0 = 0.8
    mu0 = mu0_from_solar_zenith_angle_deg(45.0)
    xk = rayleigh_phase_moments()  # len 3 <= 2*ng1=8, so nk=len(xk): no GS truncation (instruction 19)

    # --- T030 side ---
    q30 = double_gauss_hemisphere_quadrature(ng1)
    grid30 = element_layer_grid(tau0, nlr)
    xk_rt = apply_single_scattering_albedo_scaling(xk, omega0)
    W30 = build_diffuse_scattering_operator_rt(q30, m, xk_rt)
    seed = atmosphere_single_scattering_fourier_seed(q30, m, mu0, grid30, xk_rt)

    t030_result = one_gauss_seidel_sweep(q30, grid30, m, mu0, xk_rt, W30, rho, seed.I_down, seed.I_up)

    # --- T040 side: one physical layer, split into exactly nlr elements ---
    profile = _one_layer_profile(tau0, omega0, xk, rho)
    dtau_max = tau0 / nlr
    grid40 = multilayer_element_grid(profile, dtau_max)
    assert grid40.n_elements == nlr

    q40 = double_gauss_hemisphere_quadrature(ng1)
    lib = multilayer_fourier_operator_library(grid40, q40, nm=m + 1)
    op = lib.operator_for_layer(0, m)
    assert op.nk == len(xk)  # confirms no truncation occurred, per instruction 19's own premise

    t040_result = one_multilayer_gauss_seidel_sweep(lib, m, mu0, seed.I_down, seed.I_up)

    max_err_down = float(np.max(np.abs(t040_result.I_down - t030_result.I_down)))
    max_err_up = float(np.max(np.abs(t040_result.I_up - t030_result.I_up)))
    assert max_err_down <= ATOL_BRIDGE, f"down mismatch: {max_err_down}"
    assert max_err_up <= ATOL_BRIDGE, f"up mismatch: {max_err_up}"


# ---------------------------------------------------------------------------
# Independent tiny 2-physical-layer oracle (this task's instruction 20)
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("m", [0, 1])
@pytest.mark.parametrize("rho", [0.0, 0.25])
def test_independent_tiny_two_layer_oracle(m, rho):
    ng1 = 2
    mu0 = 0.6
    tau_list = [0.05, 0.08]
    omega_list = [0.9, 0.4]
    xk_list = [[1.0, 0.2, 0.1], [1.0, -0.3, 0.4, 0.05]]  # distinct W per layer, both <= 2*ng1=4

    profile = _n_layer_profile(tau_list, omega_list, xk_list, rho)
    dtau_max = 1.0  # forces exactly 1 element per physical layer -> n_elements=2

    n_elements = 2
    rng = np.random.default_rng(11)
    I_down_in = rng.uniform(0.0, 0.1, size=(n_elements + 1, ng1))
    I_up_in = rng.uniform(0.0, 0.1, size=(n_elements + 1, ng1))

    production, ref_down, ref_up, grid, quadrature, lib = _production_and_reference(
        profile, dtau_max, ng1, m, mu0, rho, I_down_in, I_up_in
    )
    assert grid.n_elements == 2
    assert list(grid.element_parent_layer) == [0, 1]

    max_err_down = float(np.max(np.abs(production.I_down - ref_down)))
    max_err_up = float(np.max(np.abs(production.I_up - ref_up)))
    assert max_err_down <= ATOL_ORACLE, f"down mismatch: {max_err_down}"
    assert max_err_up <= ATOL_ORACLE, f"up mismatch: {max_err_up}"


# ---------------------------------------------------------------------------
# Variable element thickness (this task's instruction 23) -- unequal
# per-physical-layer split counts, exercised through the SAME
# independent-oracle machinery
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("m", [0, 1])
def test_variable_element_thickness_two_layers_unequal_split(m):
    ng1 = 2
    mu0 = 0.7
    rho = 0.15
    tau_list = [0.06, 0.05]
    omega_list = [0.7, 0.5]
    xk_list = [[1.0, 0.2, 0.1], [1.0, -0.1, 0.3]]

    profile = _n_layer_profile(tau_list, omega_list, xk_list, rho)
    dtau_max = 0.02  # layer0: ceil(0.06/0.02)=3 equal elements (0.02 each); layer1: ceil(0.05/0.02)=3 (~0.01667 each)

    grid_probe = multilayer_element_grid(profile, dtau_max)
    assert grid_probe.n_elements == 6
    n0, n1 = grid_probe.n_elements_by_physical_layer
    assert n0 == 3 and n1 == 3
    # Distinct per-element thickness ACROSS layers (this task's own point):
    dtau_layer0 = grid_probe.element_delta_tau_ext[0]
    dtau_layer1 = grid_probe.element_delta_tau_ext[3]
    assert not np.isclose(dtau_layer0, dtau_layer1)

    n_elements = grid_probe.n_elements
    rng = np.random.default_rng(23)
    I_down_in = rng.uniform(0.0, 0.1, size=(n_elements + 1, ng1))
    I_up_in = rng.uniform(0.0, 0.1, size=(n_elements + 1, ng1))

    production, ref_down, ref_up, grid, quadrature, lib = _production_and_reference(
        profile, dtau_max, ng1, m, mu0, rho, I_down_in, I_up_in
    )

    max_err_down = float(np.max(np.abs(production.I_down - ref_down)))
    max_err_up = float(np.max(np.abs(production.I_up - ref_up)))
    assert max_err_down <= ATOL_ORACLE, f"down mismatch: {max_err_down}"
    assert max_err_up <= ATOL_ORACLE, f"up mismatch: {max_err_up}"


# ---------------------------------------------------------------------------
# Gauss-Seidel vs. Jacobi negative control (this task's instruction 21)
# ---------------------------------------------------------------------------


def _jacobi_multilayer_downward_then_gs_upward(operator_library, m, mu0, I_down_in, I_up_in):
    """Deliberately-broken variant: the downward sweep reads ONLY from a
    frozen snapshot of the input state (never values just computed
    earlier in the SAME downward pass) -- Jacobi-style simultaneous
    update instead of true Gauss-Seidel sequential reuse. BOA and the
    upward sweep are otherwise identical to the correct algorithm."""
    grid = operator_library.grid
    quadrature = operator_library.quadrature
    ng1 = quadrature.ng1
    n_elements = grid.n_elements
    mu_h = quadrature.mu_hemisphere
    w_h = quadrature.w_hemisphere
    tau_b = grid.tau_element_boundary
    tau0 = float(grid.profile.tau_total)
    rho = float(grid.profile.surface.albedo)

    I_down_old = np.array(I_down_in, dtype=float, copy=True)
    I_down_old[0, :] = 0.0
    I_down_new = np.array(I_down_old, dtype=float, copy=True)
    I_up = np.array(I_up_in, dtype=float, copy=True)

    def J_jacobi(W, i):
        vec = np.concatenate((I_up[i, :][::-1], I_down_old[i, :]))  # ALWAYS the OLD snapshot
        J_full = W @ vec
        return J_full[:ng1][::-1], J_full[ng1:]

    for e in range(n_elements):
        op = operator_library.operator_for_element(e, m)
        tau_a = float(tau_b[e])
        dtau = float(grid.element_delta_tau_ext[e])
        _, Ja = J_jacobi(op.W, e)
        _, Jb = J_jacobi(op.W, e + 1)
        Jbar = 0.5 * (Ja + Jb)
        local = np.exp(-tau_a / mu0) * atmosphere_single_scattering_fourier_downward(mu_h, mu0, m, dtau, op.xk_rt_gs)
        att = np.exp(-dtau / mu_h)
        I_down_new[e + 1, :] = I_down_old[e, :] * att + local + (1.0 - att) * Jbar

    I_down = I_down_new
    if m == 0 and rho > 0.0:
        diffuse = 2.0 * rho * np.sum(w_h * mu_h * I_down[-1, :])
        direct = direct_beam_lambertian_reflection_boa(rho, mu0, tau0)
        I_up[-1, :] = diffuse + direct
    else:
        I_up[-1, :] = 0.0

    def J_at(W, i):
        vec = np.concatenate((I_up[i, :][::-1], I_down[i, :]))
        J_full = W @ vec
        return J_full[:ng1][::-1], J_full[ng1:]

    for e in range(n_elements - 1, -1, -1):
        op = operator_library.operator_for_element(e, m)
        tau_a = float(tau_b[e])
        dtau = float(grid.element_delta_tau_ext[e])
        Ja, _ = J_at(op.W, e)
        Jb, _ = J_at(op.W, e + 1)
        Jbar = 0.5 * (Ja + Jb)
        local = np.exp(-tau_a / mu0) * atmosphere_single_scattering_fourier_upward(-mu_h, mu0, m, 0.0, dtau, op.xk_rt_gs)
        att = np.exp(-dtau / mu_h)
        I_up[e, :] = I_up[e + 1, :] * att + local + (1.0 - att) * Jbar

    return I_down, I_up


def test_gauss_seidel_vs_jacobi_negative_control():
    ng1 = 4
    mu0 = 0.6
    rho = 0.3
    m = 0
    tau_list = [0.15, 0.2]
    omega_list = [0.95, 0.9]
    xk_list = [[1.0, 0.3, 0.1, 0.05], [1.0, -0.2, 0.4, 0.1]]
    profile = _n_layer_profile(tau_list, omega_list, xk_list, rho)
    dtau_max = 0.05
    grid = multilayer_element_grid(profile, dtau_max)
    quadrature = double_gauss_hemisphere_quadrature(ng1)
    lib = multilayer_fourier_operator_library(grid, quadrature, nm=m + 1)

    n_elements = grid.n_elements
    seed_shape = (n_elements + 1, ng1)
    I_down_in = np.zeros(seed_shape)
    I_up_in = np.zeros(seed_shape)

    correct = one_multilayer_gauss_seidel_sweep(lib, m, mu0, I_down_in, I_up_in)
    jacobi_down, jacobi_up = _jacobi_multilayer_downward_then_gs_upward(lib, m, mu0, I_down_in, I_up_in)

    down_diff = float(np.max(np.abs(correct.I_down - jacobi_down)))
    up_diff = float(np.max(np.abs(correct.I_up - jacobi_up)))
    assert down_diff > 1e-6 or up_diff > 1e-6, "Jacobi negative control failed to differ from correct GS sweep"


# ---------------------------------------------------------------------------
# Wrong-operator-at-interface negative control (this task's instruction 22)
# ---------------------------------------------------------------------------


def test_wrong_operator_at_interface_negative_control():
    ng1 = 4
    mu0 = 0.6
    rho = 0.2
    m = 0
    # Strongly different phase/SSA properties between the two layers:
    tau_list = [0.2, 0.2]
    omega_list = [0.95, 0.3]
    xk_list = [[1.0, 0.6, 0.4, 0.2], [1.0, -0.5, 0.1, -0.05]]
    profile = _n_layer_profile(tau_list, omega_list, xk_list, rho)
    dtau_max = 1.0  # 1 element per physical layer -> n_elements=2, mask=[0,1]
    grid = multilayer_element_grid(profile, dtau_max)
    quadrature = double_gauss_hemisphere_quadrature(ng1)
    lib = multilayer_fourier_operator_library(grid, quadrature, nm=m + 1)
    assert list(grid.element_parent_layer) == [0, 1]

    # Deliberately swap the element -> physical-layer mask (test-only):
    swapped_grid = dataclasses.replace(grid, element_parent_layer=np.array([1, 0], dtype=np.int64))
    swapped_lib = multilayer_fourier_operator_library(swapped_grid, quadrature, nm=m + 1)

    n_elements = grid.n_elements
    seed_shape = (n_elements + 1, ng1)
    I_down_in = np.zeros(seed_shape)
    I_up_in = np.zeros(seed_shape)

    correct = one_multilayer_gauss_seidel_sweep(lib, m, mu0, I_down_in, I_up_in)
    wrong = one_multilayer_gauss_seidel_sweep(swapped_lib, m, mu0, I_down_in, I_up_in)

    down_diff = float(np.max(np.abs(correct.I_down - wrong.I_down)))
    up_diff = float(np.max(np.abs(correct.I_up - wrong.I_up)))
    assert down_diff > 1e-6 or up_diff > 1e-6, "wrong-operator-at-interface control failed to differ"


# ---------------------------------------------------------------------------
# Zero-scattering layer / vacuum element (this task's instructions 16/17)
# ---------------------------------------------------------------------------


def test_zero_scattering_layer_reduces_to_beer_lambert():
    ng1 = 3
    mu0 = 0.5
    rho = 0.0  # keep the BOA boundary trivial to isolate atmospheric behaviour
    m = 0
    tau0 = 0.4
    profile = _one_layer_profile(tau0, omega0=0.0, xk=[1.0, 0.0, 0.5], rho=rho)  # pure absorption
    dtau_max = tau0 / 4.0
    grid = multilayer_element_grid(profile, dtau_max)
    quadrature = double_gauss_hemisphere_quadrature(ng1)
    lib = multilayer_fourier_operator_library(grid, quadrature, nm=m + 1)

    op = lib.operator_for_layer(0, m)
    assert op.is_zero
    assert np.all(op.W == 0.0)

    n_elements = grid.n_elements
    rng = np.random.default_rng(5)
    I_down_in = rng.uniform(0.0, 0.3, size=(n_elements + 1, ng1))
    I_up_in = rng.uniform(0.0, 0.3, size=(n_elements + 1, ng1))
    I_down_in[0, :] = 0.0

    result = one_multilayer_gauss_seidel_sweep(lib, m, mu0, I_down_in, I_up_in)

    mu_h = quadrature.mu_hemisphere
    expected_down = np.array(I_down_in, copy=True)
    for e in range(n_elements):
        dtau = float(grid.element_delta_tau_ext[e])
        expected_down[e + 1, :] = expected_down[e, :] * np.exp(-dtau / mu_h)

    assert np.max(np.abs(result.I_down - expected_down)) <= ATOL_ARITHMETIC


def test_vacuum_element_is_identity():
    """A zero-extinction physical layer sandwiched between two ordinary
    layers must pass diffuse intensity through unchanged across its own
    (zero-thickness) element."""
    ng1 = 3
    mu0 = 0.6
    rho = 0.2
    m = 0
    tau_list = [0.1, 0.0, 0.1]
    omega_list = [0.8, 0.0, 0.8]
    xk = [1.0, 0.1, 0.05]
    xk_list = [xk, xk, xk]
    profile = _n_layer_profile(tau_list, omega_list, xk_list, rho)
    dtau_max = 0.05
    grid = multilayer_element_grid(profile, dtau_max)
    assert grid.n_elements_by_physical_layer[1] == 1  # single zero-thickness element (T040C convention)
    vac_idx = grid.physical_level_element_index[1]
    assert grid.element_delta_tau_ext[vac_idx] == 0.0

    quadrature = double_gauss_hemisphere_quadrature(ng1)
    lib = multilayer_fourier_operator_library(grid, quadrature, nm=m + 1)

    n_elements = grid.n_elements
    rng = np.random.default_rng(7)
    I_down_in = rng.uniform(0.0, 0.3, size=(n_elements + 1, ng1))
    I_up_in = rng.uniform(0.0, 0.3, size=(n_elements + 1, ng1))
    I_down_in[0, :] = 0.0

    result = one_multilayer_gauss_seidel_sweep(lib, m, mu0, I_down_in, I_up_in)

    # Downward: value entering the vacuum element equals the value leaving it.
    assert np.max(np.abs(result.I_down[vac_idx + 1, :] - result.I_down[vac_idx, :])) <= ATOL_ARITHMETIC


# ---------------------------------------------------------------------------
# Zero-operator reduction (this task's instruction 18) -- W artificially
# zeroed (test-only, via dataclasses.replace), local first-order term
# kept intact, homogeneous one-layer case so the reduction has a known
# closed form (T030L2's own seed, per T030L3's own analogous bookkeeping
# gate, D028)
# ---------------------------------------------------------------------------


def test_zero_operator_reduction_recovers_first_order_seed():
    """`rho=0.0` here (unlike most other tests in this file) -- with W
    zeroed, the BOA boundary still recomputes the direct-surface term
    fresh (never gated by W), so the seed can only be reproduced exactly
    at every interface when that term is itself zero (T030L3's own
    analogous test, `test_first_order_recovery_with_zero_diffuse_
    operator`, uses the same `rho=0.0` isolation for the same reason:
    T030L2's own seed is atmosphere-only/`I_up(BOA)=0` by construction,
    D027)."""
    ng1 = 4
    tau0 = 0.5
    omega0 = 0.7
    rho = 0.0
    m = 0
    mu0 = mu0_from_solar_zenith_angle_deg(30.0)
    xk = rayleigh_phase_moments()

    profile = _one_layer_profile(tau0, omega0, xk, rho)
    nlr = 5
    dtau_max = tau0 / nlr
    grid = multilayer_element_grid(profile, dtau_max)
    quadrature = double_gauss_hemisphere_quadrature(ng1)
    lib = multilayer_fourier_operator_library(grid, quadrature, nm=m + 1)

    zeroed_ops = tuple(
        tuple(dataclasses.replace(op, W=np.zeros_like(op.W)) for op in layer_ops) for layer_ops in lib.operators
    )
    zeroed_lib = dataclasses.replace(lib, operators=zeroed_ops)

    xk_rt = apply_single_scattering_albedo_scaling(xk, omega0)
    q30 = quadrature
    grid30 = element_layer_grid(tau0, nlr)
    seed = atmosphere_single_scattering_fourier_seed(q30, m, mu0, grid30, xk_rt)

    result = one_multilayer_gauss_seidel_sweep(zeroed_lib, m, mu0, seed.I_down, seed.I_up)

    # With W==0, one full sweep starting from the T030L2 seed must
    # reproduce that SAME seed exactly (T030L3's own analogous hard
    # bookkeeping gate, D028) -- first order is neither lost nor
    # double-counted.
    assert np.max(np.abs(result.I_down - seed.I_down)) <= ATOL_ARITHMETIC
    assert np.max(np.abs(result.I_up - seed.I_up)) <= ATOL_ARITHMETIC


# ---------------------------------------------------------------------------
# Case 3/4 relation (this task's instruction 24) and benchmark-scale
# smoke test (this task's instruction 29) -- module-scoped fixture,
# reduced `nm` for economy on the large (ng1=32) cases (same established
# T040F precedent: nk/element-lookup/finiteness properties are
# independent of nm's specific value).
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


@pytest.mark.parametrize("case", CASE_NAMES)
def test_benchmark_scale_one_sweep_finite_and_deterministic(case, case_library):
    cfg = CASE_CONFIG[case]
    lib = case_library(case, nm=_REDUCED_NM)
    mu0 = mu0_from_solar_zenith_angle_deg(cfg["sza"])
    n_elements = lib.grid.n_elements
    ng1 = lib.quadrature.ng1
    seed_shape = (n_elements + 1, ng1)

    for m in range(_REDUCED_NM):
        state = np.zeros(seed_shape)

        def run(m=m, state=state):
            r = one_multilayer_gauss_seidel_sweep(lib, m, mu0, state, state)
            return (np.array(r.I_down), np.array(r.I_up))

        down, up = run()
        assert_finite(down, name=f"{case} m={m} I_down")
        assert_finite(up, name=f"{case} m={m} I_up")
        assert down.shape == seed_shape
        assert up.shape == seed_shape
        assert_deterministic(run)


def test_case3_case4_downward_identical_case4_upward_diverges_only_via_rho(case_library):
    """Case 3 (`rho=0`) and Case 4 (`rho=0.3`) share the SAME atmosphere
    (T040F/D043: their operator libraries are bitwise-identical). A
    completed downward sweep must therefore be identical between the
    two cases for ANY Fourier order (rho enters only at the BOA
    boundary, applied AFTER the downward pass). For m>0 the upward
    field must ALSO be identical (Lambertian surface has no m>0
    contribution); for m=0 it must diverge (this task's instruction 24).
    """
    lib3 = case_library("iprt_b3", nm=_REDUCED_NM)
    lib4 = case_library("iprt_b3_lambert", nm=_REDUCED_NM)
    assert lib3.grid.n_elements == lib4.grid.n_elements

    mu0 = mu0_from_solar_zenith_angle_deg(30.0)
    n_elements = lib3.grid.n_elements
    ng1 = lib3.quadrature.ng1
    seed_shape = (n_elements + 1, ng1)
    rng = np.random.default_rng(99)
    I_down_in = rng.uniform(0.0, 0.05, size=seed_shape)
    I_up_in = rng.uniform(0.0, 0.05, size=seed_shape)

    for m in range(_REDUCED_NM):
        r3 = one_multilayer_gauss_seidel_sweep(lib3, m, mu0, I_down_in, I_up_in)
        r4 = one_multilayer_gauss_seidel_sweep(lib4, m, mu0, I_down_in, I_up_in)

        assert np.array_equal(r3.I_down, r4.I_down), f"m={m}: downward fields must be identical"

        if m == 0:
            assert not np.array_equal(r3.I_up, r4.I_up), "m=0: upward fields must diverge via rho"
        else:
            assert np.array_equal(r3.I_up, r4.I_up), f"m={m}>0: upward fields must remain identical"
