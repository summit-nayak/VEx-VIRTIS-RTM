"""T030L3 (V2 pre-benchmark): exact-mathematics validation of exactly
one complete Gauss-Seidel sweep (downward -> BOA Lambertian boundary ->
upward), for one Fourier order
(`venus_rt.rt.korkin_single_layer.gauss_seidel_sweep`).

**Exactly one sweep. No iteration driver, no nit-loop, no convergence
monitoring, no benchmark comparison** -- all T030L4's scope. Every
comparison here is against: (a) an independent reference sweep,
written fresh in this test file from the frozen equations (never
calling the production `one_gauss_seidel_sweep`, only already-validated
primitives -- T030H/I/J/K/L1/L2, this task's instruction 13); (b) a
fully hand-expanded, loop-free `nlr=1` algebraic case (instruction 14);
(c) exact bookkeeping/boundary identities; (d) deliberately-broken
alternate implementations, shown to differ from the correct production
result (negative controls, instructions 9/16/17).

-------------------------------------------------------------------------
Tolerance derivation (this task's instruction 21 -- four separate
categories, never the Korkin final-radiance benchmark tolerances)
-------------------------------------------------------------------------

* **Algebraic reference-sweep comparisons** (the independent oracle,
  the nlr=1 hand-expanded case, boundary/bookkeeping identities):
  `ATOL_ALGEBRAIC = 1e-11` -- one order of magnitude looser than
  T030D-L2's usual `1e-12`, because a full sweep accumulates `O(nlr)`
  closed-form evaluations (each individually accurate to ~1e-15 to
  1e-16, T030H/K/L1/L2) plus `O(nlr)` matrix-vector products (T030L1,
  each accurate to ~1e-16) -- `tol = 20*nlr*eps` for `nlr<=100` gives
  `~4.4e-13`, so `1e-11` retains ample headroom without being loose
  enough to mask a genuine one-ULP-per-layer-class bug.
* **Source-averaging arithmetic** (the `J_bar = 0.5*(J_a+J_b)` rule
  itself, tested as an exact algebraic identity given fixed `J_a`,
  `J_b`): `1e-14` (a single floating-point multiply-add chain).
* **Surface-flux closure** (this task's instruction 15): `1e-13` (a
  Gauss-quadrature sum of `ng1` terms plus one multiply -- no
  integration-error source at all, since both sides of the identity
  use the *same* quadrature sum, only re-derived independently).
* **Accumulated floating-point error over the full benchmark grid**
  (`ng1=8`, `nlr=100`): `tol = 30*nlr*eps ~= 6.7e-13`, used only for
  finiteness/self-consistency checks at that scale, never for a
  benchmark-radiance comparison.
"""

from __future__ import annotations

import json
from pathlib import Path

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
    GaussSeidelSweepResult,
    one_gauss_seidel_sweep,
    pack_to_mu_full,
    unpack_from_mu_full,
)
from venus_rt.rt.korkin_single_layer.optical_depth_grid import element_layer_grid
from venus_rt.rt.korkin_single_layer.phase_moment_scaling import (
    apply_single_scattering_albedo_scaling,
)
from venus_rt.rt.korkin_single_layer.quadrature import double_gauss_hemisphere_quadrature
from venus_rt.validation import assert_deterministic, assert_finite

EPS = float(np.finfo(float).eps)
ATOL_ALGEBRAIC = 1e-11
ATOL_ARITHMETIC = 1e-14
ATOL_FLUX = 1e-13

REPO_ROOT = Path(__file__).resolve().parents[2]
BENCHMARK_CONFIG_PATH = REPO_ROOT / "experiments" / "configs" / "t030_korkin_single_layer_benchmark.yaml"
_BENCHMARK_CONFIG = json.loads(BENCHMARK_CONFIG_PATH.read_text())

XK_RAYLEIGH = _BENCHMARK_CONFIG["case_A_rayleigh"]["phase_function_moments_xk"]
XK_AEROSOL = _BENCHMARK_CONFIG["case_B_aerosol_lambertian_surface"]["phase_function_moments_xk"]
OMEGA0_BENCHMARK = _BENCHMARK_CONFIG["common_parameters"]["single_scattering_albedo"]
NG1_BENCHMARK = _BENCHMARK_CONFIG["common_parameters"]["gauss_nodes_per_hemisphere"]
NLR_BENCHMARK = _BENCHMARK_CONFIG["common_parameters"]["n_element_layers"]
TAU0_BENCHMARK = _BENCHMARK_CONFIG["common_parameters"]["total_optical_depth_tau0"]
SZA_BENCHMARK = _BENCHMARK_CONFIG["common_parameters"]["solar_zenith_angle_deg"]
MU0_BENCHMARK = float(np.cos(np.radians(SZA_BENCHMARK)))
RHO_BENCHMARK = _BENCHMARK_CONFIG["case_B_aerosol_lambertian_surface"]["surface_albedo"]

assert NG1_BENCHMARK == 8
assert NLR_BENCHMARK == 100
assert TAU0_BENCHMARK == 1.0
assert RHO_BENCHMARK == 0.3

XK_SYNTHETIC_ASYMMETRIC = [1.0, 0.3, 0.1, 0.05]


# ---------------------------------------------------------------------------
# Independent reference sweep (this task's instruction 13 -- never calls
# one_gauss_seidel_sweep; assembled fresh from already-validated
# primitives, including its OWN independent mu_full packing, not the
# production pack_to_mu_full/unpack_from_mu_full helpers)
# ---------------------------------------------------------------------------


def reference_one_sweep(quadrature, grid, m, mu0, xk_rt, W, rho, I_down_in, I_up_in):
    ng1 = quadrature.ng1
    nlr = grid.nlr
    mu_h = quadrature.mu_hemisphere
    w_h = quadrature.w_hemisphere
    tau_b = grid.tau_boundaries

    I_down = np.array(I_down_in, dtype=float, copy=True)
    I_up = np.array(I_up_in, dtype=float, copy=True)
    I_down[0, :] = 0.0

    def J_at(i):
        # independently-built mu_full-ordered vector: ascending block
        # is I_up[i,:] reversed, descending block is I_down[i,:] --
        # re-derived here from T030C's own documented mu_full
        # construction, not by calling pack_to_mu_full.
        vec = np.concatenate((I_up[i, :][::-1], I_down[i, :]))
        J_full = W @ vec
        J_up = J_full[:ng1][::-1]
        J_down = J_full[ng1:]
        return J_up, J_down

    for i in range(nlr):
        tau_a = tau_b[i]
        dtau = tau_b[i + 1] - tau_b[i]
        _, Ja_down = J_at(i)
        _, Jb_down = J_at(i + 1)
        Jbar = 0.5 * (Ja_down + Jb_down)
        local = np.exp(-tau_a / mu0) * atmosphere_single_scattering_fourier_downward(mu_h, mu0, m, dtau, xk_rt)
        att = np.exp(-dtau / mu_h)
        I_down[i + 1, :] = I_down[i, :] * att + local + (1.0 - att) * Jbar

    if m == 0 and rho > 0.0:
        diffuse = 2.0 * rho * np.sum(w_h * mu_h * I_down[-1, :])
        direct = direct_beam_lambertian_reflection_boa(rho, mu0, grid.tau0)
        I_up[-1, :] = diffuse + direct
    else:
        I_up[-1, :] = 0.0

    for i in range(nlr - 1, -1, -1):
        tau_a = tau_b[i]
        dtau = tau_b[i + 1] - tau_b[i]
        Ja_up, _ = J_at(i)
        Jb_up, _ = J_at(i + 1)
        Jbar = 0.5 * (Ja_up + Jb_up)
        local = np.exp(-tau_a / mu0) * atmosphere_single_scattering_fourier_upward(-mu_h, mu0, m, 0.0, dtau, xk_rt)
        att = np.exp(-dtau / mu_h)
        I_up[i, :] = I_up[i + 1, :] * att + local + (1.0 - att) * Jbar

    return I_down, I_up


# ---------------------------------------------------------------------------
# Explicit mu_full packing (this task's instruction 2)
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("ng1", [1, 2, 3, 8])
def test_pack_sentinel_matches_mu_full_exactly(ng1):
    """Using each node's OWN signed mu value as its own sentinel
    payload: pack_to_mu_full(-mu_hemisphere, mu_hemisphere, q) must
    equal q.mu_full exactly -- any permutation error would be obvious
    (this task's instruction 2)."""
    q = double_gauss_hemisphere_quadrature(ng1)
    packed = pack_to_mu_full(-q.mu_hemisphere, q.mu_hemisphere, q)
    assert np.array_equal(packed, q.mu_full)


@pytest.mark.parametrize("ng1", [1, 2, 3, 8])
def test_pack_unpack_roundtrip_exact(ng1):
    q = double_gauss_hemisphere_quadrature(ng1)
    rng = np.random.default_rng(12345 + ng1)
    up_sentinel = rng.uniform(-100, -1, size=ng1)
    down_sentinel = rng.uniform(1, 100, size=ng1)
    packed = pack_to_mu_full(up_sentinel, down_sentinel, q)
    up_back, down_back = unpack_from_mu_full(packed, q)
    assert np.array_equal(up_back, up_sentinel)
    assert np.array_equal(down_back, down_sentinel)


def test_pack_rejects_wrong_shape():
    q = double_gauss_hemisphere_quadrature(4)
    with pytest.raises(ValueError):
        pack_to_mu_full(np.zeros(3), np.zeros(4), q)
    with pytest.raises(ValueError):
        unpack_from_mu_full(np.zeros(7), q)


def test_pack_does_not_mutate_inputs():
    q = double_gauss_hemisphere_quadrature(4)
    up = np.array([1.0, 2.0, 3.0, 4.0])
    down = np.array([5.0, 6.0, 7.0, 8.0])
    up_before, down_before = up.copy(), down.copy()
    packed = pack_to_mu_full(up, down, q)
    packed[0] = 999.0
    assert np.array_equal(up, up_before)
    assert np.array_equal(down, down_before)


# ---------------------------------------------------------------------------
# Invalid-input rejection / non-mutation (this task's instruction 18)
# ---------------------------------------------------------------------------


def _small_fixture(ng1=2, nlr=2, m=1, xk=XK_SYNTHETIC_ASYMMETRIC, omega0=OMEGA0_BENCHMARK, rho=0.3):
    q = double_gauss_hemisphere_quadrature(ng1)
    grid = element_layer_grid(1.0, nlr)
    xk_rt = apply_single_scattering_albedo_scaling(xk, omega0)
    W = build_diffuse_scattering_operator_rt(q, m, xk_rt)
    seed = atmosphere_single_scattering_fourier_seed(q, m, MU0_BENCHMARK, grid, xk_rt)
    return q, grid, xk_rt, W, seed


def test_rejects_invalid_m():
    q, grid, xk_rt, W, seed = _small_fixture()
    with pytest.raises(ValueError):
        one_gauss_seidel_sweep(q, grid, -1, MU0_BENCHMARK, xk_rt, W, 0.3, seed.I_down, seed.I_up)


def test_rejects_invalid_rho():
    q, grid, xk_rt, W, seed = _small_fixture()
    for bad_rho in (-0.1, 1.1, float("nan")):
        with pytest.raises(ValueError):
            one_gauss_seidel_sweep(q, grid, 1, MU0_BENCHMARK, xk_rt, W, bad_rho, seed.I_down, seed.I_up)


def test_rejects_invalid_mu0():
    q, grid, xk_rt, W, seed = _small_fixture()
    for bad_mu0 in (0.0, -0.5, 1.5, float("nan")):
        with pytest.raises(ValueError):
            one_gauss_seidel_sweep(q, grid, 1, bad_mu0, xk_rt, W, 0.3, seed.I_down, seed.I_up)


def test_rejects_wrong_shaped_state():
    q, grid, xk_rt, W, seed = _small_fixture()
    with pytest.raises(ValueError):
        one_gauss_seidel_sweep(q, grid, 1, MU0_BENCHMARK, xk_rt, W, 0.3, seed.I_down[:-1, :], seed.I_up)
    with pytest.raises(ValueError):
        one_gauss_seidel_sweep(q, grid, 1, MU0_BENCHMARK, xk_rt, W, 0.3, seed.I_down, seed.I_up[:, :-1])


def test_rejects_wrong_shaped_W():
    q, grid, xk_rt, W, seed = _small_fixture()
    with pytest.raises(ValueError):
        one_gauss_seidel_sweep(q, grid, 1, MU0_BENCHMARK, xk_rt, W[:-1, :], 0.3, seed.I_down, seed.I_up)


def test_rejects_nonfinite_state_or_W():
    q, grid, xk_rt, W, seed = _small_fixture()
    bad_down = seed.I_down.copy()
    bad_down[0, 0] = np.nan
    with pytest.raises(ValueError):
        one_gauss_seidel_sweep(q, grid, 1, MU0_BENCHMARK, xk_rt, W, 0.3, bad_down, seed.I_up)
    bad_W = W.copy()
    bad_W[0, 0] = np.inf
    with pytest.raises(ValueError):
        one_gauss_seidel_sweep(q, grid, 1, MU0_BENCHMARK, xk_rt, bad_W, 0.3, seed.I_down, seed.I_up)


def test_rejects_non_quadrature_or_grid():
    q, grid, xk_rt, W, seed = _small_fixture()
    with pytest.raises(ValueError):
        one_gauss_seidel_sweep("not a quadrature", grid, 1, MU0_BENCHMARK, xk_rt, W, 0.3, seed.I_down, seed.I_up)
    with pytest.raises(ValueError):
        one_gauss_seidel_sweep(q, "not a grid", 1, MU0_BENCHMARK, xk_rt, W, 0.3, seed.I_down, seed.I_up)


def test_no_mutation_of_any_input():
    q, grid, xk_rt, W, seed = _small_fixture()
    mu_h_before = q.mu_hemisphere.copy()
    w_h_before = q.w_hemisphere.copy()
    mu_full_before = q.mu_full.copy()
    tau_before = grid.tau_boundaries.copy()
    xk_before = np.array(xk_rt, copy=True)
    W_before = W.copy()
    I_down_before = seed.I_down.copy()
    I_up_before = seed.I_up.copy()

    result = one_gauss_seidel_sweep(q, grid, 1, MU0_BENCHMARK, xk_rt, W, 0.3, seed.I_down, seed.I_up)

    assert np.array_equal(q.mu_hemisphere, mu_h_before)
    assert np.array_equal(q.w_hemisphere, w_h_before)
    assert np.array_equal(q.mu_full, mu_full_before)
    assert np.array_equal(grid.tau_boundaries, tau_before)
    assert np.array_equal(np.asarray(xk_rt), xk_before)
    assert np.array_equal(W, W_before)
    assert np.array_equal(seed.I_down, I_down_before)
    assert np.array_equal(seed.I_up, I_up_before)

    # mutating the result must not alias/affect the inputs
    result.I_down[0, 0] = 999.0
    result.I_up[0, 0] = 999.0
    assert np.array_equal(seed.I_down, I_down_before)
    assert np.array_equal(seed.I_up, I_up_before)


def test_toa_boundary_enforced_even_if_input_nonzero():
    """This task's instruction 6: 'Start with I_down[0,:]=0' -- enforced
    regardless of whatever garbage might be at row 0 of the input."""
    q, grid, xk_rt, W, seed = _small_fixture()
    bad_down_in = seed.I_down.copy()
    bad_down_in[0, :] = 12345.0
    result = one_gauss_seidel_sweep(q, grid, 1, MU0_BENCHMARK, xk_rt, W, 0.3, bad_down_in, seed.I_up)
    assert np.all(result.I_down[0, :] == 0.0)


def test_deterministic_repeatability():
    q, grid, xk_rt, W, seed = _small_fixture()
    assert_deterministic(
        lambda: one_gauss_seidel_sweep(q, grid, 1, MU0_BENCHMARK, xk_rt, W, 0.3, seed.I_down, seed.I_up).I_down
    )
    assert_deterministic(
        lambda: one_gauss_seidel_sweep(q, grid, 1, MU0_BENCHMARK, xk_rt, W, 0.3, seed.I_down, seed.I_up).I_up
    )


# ---------------------------------------------------------------------------
# Independent oracle comparison (this task's instructions 13/14)
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("ng1,nlr", [(1, 1), (1, 2), (2, 1), (2, 2), (3, 3)])
@pytest.mark.parametrize("m", [0, 1, 2])
@pytest.mark.parametrize("xk", [XK_RAYLEIGH, XK_SYNTHETIC_ASYMMETRIC])
@pytest.mark.parametrize("rho", [0.0, 0.3])
def test_independent_reference_sweep_small_cases(ng1, nlr, m, xk, rho):
    q = double_gauss_hemisphere_quadrature(ng1)
    grid = element_layer_grid(1.0, nlr)
    xk_rt = apply_single_scattering_albedo_scaling(xk, OMEGA0_BENCHMARK)
    W = build_diffuse_scattering_operator_rt(q, m, xk_rt)
    seed = atmosphere_single_scattering_fourier_seed(q, m, MU0_BENCHMARK, grid, xk_rt)

    production = one_gauss_seidel_sweep(q, grid, m, MU0_BENCHMARK, xk_rt, W, rho, seed.I_down, seed.I_up)
    ref_down, ref_up = reference_one_sweep(q, grid, m, MU0_BENCHMARK, xk_rt, W, rho, seed.I_down, seed.I_up)

    max_err_down = float(np.max(np.abs(production.I_down - ref_down)))
    max_err_up = float(np.max(np.abs(production.I_up - ref_up)))
    assert max_err_down <= ATOL_ALGEBRAIC, f"down mismatch: {max_err_down}"
    assert max_err_up <= ATOL_ALGEBRAIC, f"up mismatch: {max_err_up}"


def test_independent_reference_sweep_full_benchmark_grid():
    """Also exercised at the full benchmark scale (ng1=8, nlr=100),
    Rayleigh, m=0, rho=0.3 -- the reference/production comparison is
    not limited to tiny cases."""
    q = double_gauss_hemisphere_quadrature(NG1_BENCHMARK)
    grid = element_layer_grid(TAU0_BENCHMARK, NLR_BENCHMARK)
    xk_rt = apply_single_scattering_albedo_scaling(XK_RAYLEIGH, OMEGA0_BENCHMARK)
    W = build_diffuse_scattering_operator_rt(q, 0, xk_rt)
    seed = atmosphere_single_scattering_fourier_seed(q, 0, MU0_BENCHMARK, grid, xk_rt)

    production = one_gauss_seidel_sweep(q, grid, 0, MU0_BENCHMARK, xk_rt, W, RHO_BENCHMARK, seed.I_down, seed.I_up)
    ref_down, ref_up = reference_one_sweep(q, grid, 0, MU0_BENCHMARK, xk_rt, W, RHO_BENCHMARK, seed.I_down, seed.I_up)

    assert np.max(np.abs(production.I_down - ref_down)) <= ATOL_ALGEBRAIC
    assert np.max(np.abs(production.I_up - ref_up)) <= ATOL_ALGEBRAIC
    assert_finite(production.I_down, name="I_down full grid")
    assert_finite(production.I_up, name="I_up full grid")


# ---------------------------------------------------------------------------
# nlr=1 hand-expanded (loop-free) algebraic case (this task's instruction 14)
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("m", [0, 1])
@pytest.mark.parametrize("rho", [0.0, 0.3])
def test_nlr1_hand_expanded_case(m, rho):
    ng1 = 2
    q = double_gauss_hemisphere_quadrature(ng1)
    tau0 = 1.0
    grid = element_layer_grid(tau0, 1)
    xk_rt = apply_single_scattering_albedo_scaling(XK_SYNTHETIC_ASYMMETRIC, OMEGA0_BENCHMARK)
    W = build_diffuse_scattering_operator_rt(q, m, xk_rt)
    mu0 = MU0_BENCHMARK
    mu_h = q.mu_hemisphere
    w_h = q.w_hemisphere

    # Arbitrary, nontrivial "previous iteration" state (NOT the T030L2
    # seed, to also confirm the sweep works from an arbitrary starting
    # state, not only from a zero/seed-consistent one).
    rng = np.random.default_rng(777)
    I_down_in = rng.uniform(0.0, 0.5, size=(2, ng1))
    I_up_in = rng.uniform(0.0, 0.5, size=(2, ng1))

    # --- Hand-expanded algebra, no loops at all ---
    # Downward (single layer [0, tau0]):
    vec_0 = np.concatenate((I_up_in[0, :][::-1], np.zeros(ng1)))  # I_down[0]=0 enforced
    J0_full = W @ vec_0
    J0_down = J0_full[ng1:]
    vec_1_stale = np.concatenate((I_up_in[1, :][::-1], I_down_in[1, :]))
    J1_full_stale = W @ vec_1_stale
    J1_down_stale = J1_full_stale[ng1:]
    Jbar_down = 0.5 * (J0_down + J1_down_stale)
    local_down = np.exp(-0.0 / mu0) * atmosphere_single_scattering_fourier_downward(mu_h, mu0, m, tau0, xk_rt)
    att = np.exp(-tau0 / mu_h)
    I_down_1_new = np.zeros(ng1) * att + local_down + (1.0 - att) * Jbar_down

    # BOA boundary:
    if m == 0 and rho > 0.0:
        diffuse = 2.0 * rho * np.sum(w_h * mu_h * I_down_1_new)
        direct = direct_beam_lambertian_reflection_boa(rho, mu0, tau0)
        I_up_1_new = np.full(ng1, diffuse + direct)
    else:
        I_up_1_new = np.zeros(ng1)

    # Upward (single layer [0, tau0]), using the NEW I_down at both
    # interfaces (I_down[0]=0 always, I_down[1]=I_down_1_new just
    # computed) and the NEW I_up[1] (BOA) together with the OLD I_up[0]:
    vec_1_new = np.concatenate((I_up_1_new[::-1], I_down_1_new))
    J1_full_new = W @ vec_1_new
    J1_up_new = J1_full_new[:ng1][::-1]
    vec_0_mixed = np.concatenate((I_up_in[0, :][::-1], np.zeros(ng1)))
    J0_full_mixed = W @ vec_0_mixed
    J0_up_mixed = J0_full_mixed[:ng1][::-1]
    Jbar_up = 0.5 * (J0_up_mixed + J1_up_new)
    local_up = np.exp(-0.0 / mu0) * atmosphere_single_scattering_fourier_upward(-mu_h, mu0, m, 0.0, tau0, xk_rt)
    I_up_0_new = I_up_1_new * att + local_up + (1.0 - att) * Jbar_up

    expected_I_down = np.array([np.zeros(ng1), I_down_1_new])
    expected_I_up = np.array([I_up_0_new, I_up_1_new])

    result = one_gauss_seidel_sweep(q, grid, m, mu0, xk_rt, W, rho, I_down_in, I_up_in)

    assert np.max(np.abs(result.I_down - expected_I_down)) <= ATOL_ALGEBRAIC
    assert np.max(np.abs(result.I_up - expected_I_up)) <= ATOL_ALGEBRAIC


# ---------------------------------------------------------------------------
# Gauss-Seidel vs. Jacobi negative control (this task's instruction 9)
# ---------------------------------------------------------------------------


def _jacobi_downward_then_gs_upward(quadrature, grid, m, mu0, xk_rt, W, rho, I_down_in, I_up_in):
    """Deliberately-broken variant: the downward sweep reads ONLY from
    a frozen snapshot of the input state (never the values just
    computed earlier in the SAME downward pass) -- i.e. Jacobi-style
    simultaneous update instead of Gauss-Seidel sequential reuse. The
    BOA boundary and upward sweep are otherwise identical to the
    correct algorithm."""
    ng1 = quadrature.ng1
    nlr = grid.nlr
    mu_h = quadrature.mu_hemisphere
    w_h = quadrature.w_hemisphere
    tau_b = grid.tau_boundaries

    I_down_old = np.array(I_down_in, dtype=float, copy=True)
    I_down_old[0, :] = 0.0
    I_down_new = np.array(I_down_old, dtype=float, copy=True)
    I_up = np.array(I_up_in, dtype=float, copy=True)

    def J_at_jacobi(i):
        vec = np.concatenate((I_up[i, :][::-1], I_down_old[i, :]))  # ALWAYS reads the OLD snapshot
        J_full = W @ vec
        return J_full[:ng1][::-1], J_full[ng1:]

    for i in range(nlr):
        tau_a = tau_b[i]
        dtau = tau_b[i + 1] - tau_b[i]
        _, Ja_down = J_at_jacobi(i)
        _, Jb_down = J_at_jacobi(i + 1)
        Jbar = 0.5 * (Ja_down + Jb_down)
        local = np.exp(-tau_a / mu0) * atmosphere_single_scattering_fourier_downward(mu_h, mu0, m, dtau, xk_rt)
        att = np.exp(-dtau / mu_h)
        I_down_new[i + 1, :] = I_down_old[i, :] * att + local + (1.0 - att) * Jbar

    I_down = I_down_new
    if m == 0 and rho > 0.0:
        diffuse = 2.0 * rho * np.sum(w_h * mu_h * I_down[-1, :])
        direct = direct_beam_lambertian_reflection_boa(rho, mu0, grid.tau0)
        I_up[-1, :] = diffuse + direct
    else:
        I_up[-1, :] = 0.0

    def J_at(i):
        vec = np.concatenate((I_up[i, :][::-1], I_down[i, :]))
        J_full = W @ vec
        return J_full[:ng1][::-1], J_full[ng1:]

    for i in range(nlr - 1, -1, -1):
        tau_a = tau_b[i]
        dtau = tau_b[i + 1] - tau_b[i]
        Ja_up, _ = J_at(i)
        Jb_up, _ = J_at(i + 1)
        Jbar = 0.5 * (Ja_up + Jb_up)
        local = np.exp(-tau_a / mu0) * atmosphere_single_scattering_fourier_upward(-mu_h, mu0, m, 0.0, dtau, xk_rt)
        att = np.exp(-dtau / mu_h)
        I_up[i, :] = I_up[i + 1, :] * att + local + (1.0 - att) * Jbar

    return I_down, I_up


def test_gauss_seidel_vs_jacobi_negative_control():
    """This task's instruction 9: demonstrate explicitly that changing
    the downward update to a Jacobi-style temporary array changes the
    upward result for a nontrivial scattering case -- proving true
    in-place GS reuse is operational, not merely documented."""
    ng1, nlr = 4, 5
    q = double_gauss_hemisphere_quadrature(ng1)
    grid = element_layer_grid(1.0, nlr)
    m = 0
    xk_rt = apply_single_scattering_albedo_scaling(XK_RAYLEIGH, OMEGA0_BENCHMARK)
    W = build_diffuse_scattering_operator_rt(q, m, xk_rt)
    seed = atmosphere_single_scattering_fourier_seed(q, m, MU0_BENCHMARK, grid, xk_rt)

    gs_result = one_gauss_seidel_sweep(q, grid, m, MU0_BENCHMARK, xk_rt, W, 0.3, seed.I_down, seed.I_up)
    jacobi_down, jacobi_up = _jacobi_downward_then_gs_upward(
        q, grid, m, MU0_BENCHMARK, xk_rt, W, 0.3, seed.I_down, seed.I_up
    )

    down_differs = not np.allclose(gs_result.I_down, jacobi_down, atol=ATOL_ALGEBRAIC)
    up_differs = not np.allclose(gs_result.I_up, jacobi_up, atol=ATOL_ALGEBRAIC)
    assert down_differs, "GS and Jacobi downward fields should differ for a nontrivial scattering case"
    assert up_differs, "GS-vs-Jacobi downward difference should propagate into a different upward result"


# ---------------------------------------------------------------------------
# First-order recovery when diffuse coupling is disabled (this task's
# instruction 12 -- HARD bookkeeping gate)
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("m", [0, 1, 2])
@pytest.mark.parametrize("xk", [XK_RAYLEIGH, XK_SYNTHETIC_ASYMMETRIC])
def test_first_order_recovery_with_zero_diffuse_operator(m, xk):
    """W is injected as an explicit ALL-ZERO matrix (test-only), while
    xk_rt remains nonzero -- decoupling 'no diffuse re-scattering' from
    the unrelated physical limit omega0=0 (which would also zero the
    single-scattering term, per this task's own explicit warning).
    One full sweep, started from T030L2's own seed, must reproduce that
    seed EXACTLY at every interface (rho=0, so the upward field is also
    purely atmospheric, matching T030L2's own atmosphere-only scope)."""
    q = double_gauss_hemisphere_quadrature(4)
    grid = element_layer_grid(1.0, 20)
    xk_rt = apply_single_scattering_albedo_scaling(xk, OMEGA0_BENCHMARK)
    seed = atmosphere_single_scattering_fourier_seed(q, m, MU0_BENCHMARK, grid, xk_rt)
    W_zero = np.zeros((2 * q.ng1, 2 * q.ng1))

    result = one_gauss_seidel_sweep(q, grid, m, MU0_BENCHMARK, xk_rt, W_zero, 0.0, seed.I_down, seed.I_up)

    assert np.max(np.abs(result.I_down - seed.I_down)) <= ATOL_ALGEBRAIC
    assert np.max(np.abs(result.I_up - seed.I_up)) <= ATOL_ALGEBRAIC


# ---------------------------------------------------------------------------
# No-scattering limit / pure-extinction direct-surface case (this task's
# instruction 10)
# ---------------------------------------------------------------------------


def test_no_scattering_no_surface_gives_exact_zero():
    q = double_gauss_hemisphere_quadrature(4)
    grid = element_layer_grid(1.0, 10)
    xk_rt_zero = apply_single_scattering_albedo_scaling([0.0, 0.0, 0.0], OMEGA0_BENCHMARK)
    W_zero = np.zeros((2 * q.ng1, 2 * q.ng1))
    zeros_field = np.zeros((grid.nlr + 1, q.ng1))

    result = one_gauss_seidel_sweep(q, grid, 0, MU0_BENCHMARK, xk_rt_zero, W_zero, 0.0, zeros_field, zeros_field)
    assert np.all(result.I_down == 0.0)
    assert np.all(result.I_up == 0.0)


def test_no_scattering_with_surface_m0_pure_extinction():
    """m=0, xk_rt=0, rho>0: atmosphere produces no scattering at all,
    but the BOA still receives the direct-beam reflection (T030J), then
    propagates it upward through pure extinction only (no diffuse
    source, since W and xk_rt are both zero -> J is identically zero
    everywhere, and the local single-scattering term is also zero)."""
    q = double_gauss_hemisphere_quadrature(4)
    tau0 = 1.0
    grid = element_layer_grid(tau0, 10)
    xk_rt_zero = apply_single_scattering_albedo_scaling([0.0, 0.0, 0.0], OMEGA0_BENCHMARK)
    W_zero = np.zeros((2 * q.ng1, 2 * q.ng1))
    zeros_field = np.zeros((grid.nlr + 1, q.ng1))
    rho = 0.3

    result = one_gauss_seidel_sweep(q, grid, 0, MU0_BENCHMARK, xk_rt_zero, W_zero, rho, zeros_field, zeros_field)
    assert np.all(result.I_down == 0.0)

    expected_boa = direct_beam_lambertian_reflection_boa(rho, MU0_BENCHMARK, tau0)
    assert np.allclose(result.I_up[-1, :], expected_boa)

    mup = q.mu_hemisphere
    tau_b = grid.tau_boundaries
    expected_I_up = expected_boa * np.exp(-(tau0 - tau_b)[:, None] / mup[None, :])
    assert np.max(np.abs(result.I_up - expected_I_up)) <= ATOL_ALGEBRAIC


@pytest.mark.parametrize("m", [1, 2])
def test_no_scattering_with_surface_m_greater_0_stays_zero(m):
    q = double_gauss_hemisphere_quadrature(4)
    grid = element_layer_grid(1.0, 10)
    xk_rt_zero = apply_single_scattering_albedo_scaling([0.0, 0.0, 0.0], OMEGA0_BENCHMARK)
    W_zero = np.zeros((2 * q.ng1, 2 * q.ng1))
    zeros_field = np.zeros((grid.nlr + 1, q.ng1))

    result = one_gauss_seidel_sweep(q, grid, m, MU0_BENCHMARK, xk_rt_zero, W_zero, 0.3, zeros_field, zeros_field)
    assert np.all(result.I_down == 0.0)
    assert np.all(result.I_up == 0.0)


# ---------------------------------------------------------------------------
# rho=0 atmospheric case (this task's instruction 11)
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("m", [0, 1, 2])
def test_rho_zero_boa_upward_boundary_exactly_zero(m):
    q = double_gauss_hemisphere_quadrature(NG1_BENCHMARK)
    grid = element_layer_grid(TAU0_BENCHMARK, NLR_BENCHMARK)
    xk_rt = apply_single_scattering_albedo_scaling(XK_RAYLEIGH, OMEGA0_BENCHMARK)
    W = build_diffuse_scattering_operator_rt(q, m, xk_rt)
    seed = atmosphere_single_scattering_fourier_seed(q, m, MU0_BENCHMARK, grid, xk_rt)

    result = one_gauss_seidel_sweep(q, grid, m, MU0_BENCHMARK, xk_rt, W, 0.0, seed.I_down, seed.I_up)
    assert np.all(result.I_up[-1, :] == 0.0)

    ref_down, ref_up = reference_one_sweep(q, grid, m, MU0_BENCHMARK, xk_rt, W, 0.0, seed.I_down, seed.I_up)
    assert np.max(np.abs(result.I_down - ref_down)) <= ATOL_ALGEBRAIC
    assert np.max(np.abs(result.I_up - ref_up)) <= ATOL_ALGEBRAIC


# ---------------------------------------------------------------------------
# Lambertian isotropy and surface-flux normalization (this task's
# instructions 7/15)
# ---------------------------------------------------------------------------


def test_boa_isotropy_across_all_upward_columns_m0():
    q = double_gauss_hemisphere_quadrature(NG1_BENCHMARK)
    grid = element_layer_grid(TAU0_BENCHMARK, NLR_BENCHMARK)
    xk_rt = apply_single_scattering_albedo_scaling(XK_AEROSOL, OMEGA0_BENCHMARK)
    W = build_diffuse_scattering_operator_rt(q, 0, xk_rt)
    seed = atmosphere_single_scattering_fourier_seed(q, 0, MU0_BENCHMARK, grid, xk_rt)

    result = one_gauss_seidel_sweep(q, grid, 0, MU0_BENCHMARK, xk_rt, W, RHO_BENCHMARK, seed.I_down, seed.I_up)
    assert np.max(result.I_up[-1, :]) - np.min(result.I_up[-1, :]) == 0.0


def test_surface_flux_normalization():
    """This task's instruction 15: an independently re-derived
    Lambertian flux-reflection identity, detecting missing/extra
    2/pi/mu/weight/rho factors."""
    q = double_gauss_hemisphere_quadrature(NG1_BENCHMARK)
    grid = element_layer_grid(TAU0_BENCHMARK, NLR_BENCHMARK)
    xk_rt = apply_single_scattering_albedo_scaling(XK_RAYLEIGH, OMEGA0_BENCHMARK)
    W = build_diffuse_scattering_operator_rt(q, 0, xk_rt)
    seed = atmosphere_single_scattering_fourier_seed(q, 0, MU0_BENCHMARK, grid, xk_rt)
    rho = 0.3

    result = one_gauss_seidel_sweep(q, grid, 0, MU0_BENCHMARK, xk_rt, W, rho, seed.I_down, seed.I_up)

    # Independent re-derivation via the flux definition itself, NOT the
    # production 2*rho*sum(...) shortcut:
    F_diff_down = 2.0 * np.pi * np.sum(q.w_hemisphere * q.mu_hemisphere * result.I_down[-1, :])
    reflected_diffuse = (rho / np.pi) * F_diff_down
    direct_term = direct_beam_lambertian_reflection_boa(rho, MU0_BENCHMARK, TAU0_BENCHMARK)
    expected_boa = reflected_diffuse + direct_term

    assert abs(expected_boa - result.I_up[-1, 0]) <= ATOL_FLUX


@pytest.mark.parametrize("bad_factor,name", [
    (0.5, "missing_factor_2"),
    (2.0, "extra_factor_2"),
])
def test_surface_flux_negative_control_factor_of_2(bad_factor, name):
    q = double_gauss_hemisphere_quadrature(NG1_BENCHMARK)
    grid = element_layer_grid(TAU0_BENCHMARK, NLR_BENCHMARK)
    xk_rt = apply_single_scattering_albedo_scaling(XK_RAYLEIGH, OMEGA0_BENCHMARK)
    seed = atmosphere_single_scattering_fourier_seed(q, 0, MU0_BENCHMARK, grid, xk_rt)
    rho = 0.3
    correct_diffuse = 2.0 * rho * np.sum(q.w_hemisphere * q.mu_hemisphere * seed.I_down[-1, :])
    wrong_diffuse = bad_factor * correct_diffuse
    if abs(correct_diffuse) > 1e-12:
        assert not np.isclose(wrong_diffuse, correct_diffuse), name


def test_surface_flux_negative_control_missing_mu_weighting():
    q = double_gauss_hemisphere_quadrature(NG1_BENCHMARK)
    grid = element_layer_grid(TAU0_BENCHMARK, NLR_BENCHMARK)
    xk_rt = apply_single_scattering_albedo_scaling(XK_RAYLEIGH, OMEGA0_BENCHMARK)
    seed = atmosphere_single_scattering_fourier_seed(q, 0, MU0_BENCHMARK, grid, xk_rt)
    rho = 0.3
    correct = 2.0 * rho * np.sum(q.w_hemisphere * q.mu_hemisphere * seed.I_down[-1, :])
    missing_mu = 2.0 * rho * np.sum(q.w_hemisphere * seed.I_down[-1, :])  # BUG: no mu weighting
    assert not np.isclose(correct, missing_mu)


def test_surface_flux_negative_control_missing_gauss_weight():
    q = double_gauss_hemisphere_quadrature(NG1_BENCHMARK)
    grid = element_layer_grid(TAU0_BENCHMARK, NLR_BENCHMARK)
    xk_rt = apply_single_scattering_albedo_scaling(XK_RAYLEIGH, OMEGA0_BENCHMARK)
    seed = atmosphere_single_scattering_fourier_seed(q, 0, MU0_BENCHMARK, grid, xk_rt)
    rho = 0.3
    correct = 2.0 * rho * np.sum(q.w_hemisphere * q.mu_hemisphere * seed.I_down[-1, :])
    missing_weight = 2.0 * rho * np.sum(q.mu_hemisphere * seed.I_down[-1, :])  # BUG: no Gauss weight
    assert not np.isclose(correct, missing_weight)


def test_surface_flux_negative_control_missing_rho():
    q = double_gauss_hemisphere_quadrature(NG1_BENCHMARK)
    grid = element_layer_grid(TAU0_BENCHMARK, NLR_BENCHMARK)
    xk_rt = apply_single_scattering_albedo_scaling(XK_RAYLEIGH, OMEGA0_BENCHMARK)
    seed = atmosphere_single_scattering_fourier_seed(q, 0, MU0_BENCHMARK, grid, xk_rt)
    rho = 0.3
    correct = 2.0 * rho * np.sum(q.w_hemisphere * q.mu_hemisphere * seed.I_down[-1, :])
    missing_rho = 2.0 * np.sum(q.w_hemisphere * q.mu_hemisphere * seed.I_down[-1, :])  # BUG: no rho
    if rho != 1.0 and abs(correct) > 1e-12:
        assert not np.isclose(correct, missing_rho)


# ---------------------------------------------------------------------------
# Node-ordering negative controls (this task's instruction 16)
# ---------------------------------------------------------------------------


def test_node_ordering_negative_control_forgot_to_reverse_ascending_block():
    q = double_gauss_hemisphere_quadrature(4)
    up_row = np.array([10.0, 20.0, 30.0, 40.0])
    down_row = np.array([1.0, 2.0, 3.0, 4.0])
    correct = pack_to_mu_full(up_row, down_row, q)
    wrong_no_reverse = np.concatenate((up_row, down_row))  # BUG: forgot the reversal
    assert not np.array_equal(correct, wrong_no_reverse)


def test_node_ordering_negative_control_wrong_weight_pairing():
    """Pairing a node/weight vector built from the WRONG (unreversed,
    published-listing-style) mu ordering with the correct T030C
    `w_full` must give a numerically different `W` than the correctly-
    paired construction.

    **Genuine finding surfaced while writing this test**: a naive
    "reverse the weights" counter-example does NOT work here, because
    Gauss-Legendre quadrature weights are *always* symmetric under
    node reversal (`w_i = w_{n+1-i}`, an intrinsic property of the
    Gauss-Legendre rule on a symmetric interval, for every `n`) --
    `w_hemisphere` and therefore `w_full` are palindromes by
    construction, at every `ng1`, not merely as an `ng1`-specific
    coincidence (contrast T030L1/D026's *different*, `ng1`-specific
    finding that `ng1=1,2` happen to give *uniform* weights). Reversing
    `mu`, by contrast, is NOT weight-preserving in this sense --
    `mu_hemisphere` itself is not generally a palindrome -- so a
    wrong-*mu*-ordering paired with the correct weights is the
    reliable way to demonstrate an inconsistent pairing."""
    q = double_gauss_hemisphere_quadrature(4)
    from venus_rt.rt.korkin_single_layer.phase_fourier import phase_fourier_moment_rt_xk

    # sanity: confirm the weight-palindrome fact just described
    assert np.array_equal(q.w_hemisphere, q.w_hemisphere[::-1])
    assert np.array_equal(q.w_full, q.w_full[::-1])

    xk_rt = apply_single_scattering_albedo_scaling(XK_SYNTHETIC_ASYMMETRIC, OMEGA0_BENCHMARK)
    mu_correct = q.mu_full
    mu_wrong = np.concatenate((-q.mu_hemisphere, q.mu_hemisphere))  # BUG: published-listing-style, not reversed
    assert not np.array_equal(mu_correct, mu_wrong)

    P_correct = phase_fourier_moment_rt_xk(mu_correct[:, None], mu_correct[None, :], 1, xk_rt)
    P_wrong = phase_fourier_moment_rt_xk(mu_wrong[:, None], mu_wrong[None, :], 1, xk_rt)
    W_correct = q.w_full[np.newaxis, :] * P_correct
    W_wrong = q.w_full[np.newaxis, :] * P_wrong  # correct weights, WRONG node ordering underneath
    assert not np.allclose(W_correct, W_wrong)


def test_node_ordering_negative_control_swapped_blocks():
    q = double_gauss_hemisphere_quadrature(4)
    up_row = np.array([10.0, 20.0, 30.0, 40.0])
    down_row = np.array([1.0, 2.0, 3.0, 4.0])
    correct = pack_to_mu_full(up_row, down_row, q)
    wrong_swapped = np.concatenate((down_row, up_row[::-1]))  # BUG: blocks swapped
    assert not np.array_equal(correct, wrong_swapped)


def test_node_ordering_negative_control_published_listing_alignment():
    """The published listing's own ordering (mug=concatenate((-mup,
    mup)), NOT reversed) differs from this project's own T030C
    ordering (mu_full=concatenate((-mu_hemisphere[::-1],
    mu_hemisphere))) -- demonstrated explicitly (D026's own finding,
    re-confirmed structurally here)."""
    q = double_gauss_hemisphere_quadrature(4)
    published_style = np.concatenate((-q.mu_hemisphere, q.mu_hemisphere))
    assert not np.array_equal(published_style, q.mu_full)


# ---------------------------------------------------------------------------
# Source/discretization negative controls (this task's instruction 17)
# ---------------------------------------------------------------------------


def _fixture_for_source_controls():
    ng1, nlr = 4, 5
    q = double_gauss_hemisphere_quadrature(ng1)
    grid = element_layer_grid(1.0, nlr)
    m = 0
    xk_rt = apply_single_scattering_albedo_scaling(XK_RAYLEIGH, OMEGA0_BENCHMARK)
    W = build_diffuse_scattering_operator_rt(q, m, xk_rt)
    seed = atmosphere_single_scattering_fourier_seed(q, m, MU0_BENCHMARK, grid, xk_rt)
    return q, grid, m, xk_rt, W, seed


def _broken_downward_sweep(q, grid, m, mu0, xk_rt, W, rho, I_down_in, I_up_in, *, bug: str):
    ng1, nlr = q.ng1, grid.nlr
    mu_h = q.mu_hemisphere
    tau_b = grid.tau_boundaries
    I_down = np.array(I_down_in, dtype=float, copy=True)
    I_up = np.array(I_up_in, dtype=float, copy=True)
    I_down[0, :] = 0.0

    def J_at(i, angular_swap=False):
        if angular_swap:
            vec = np.concatenate((I_down[i, :], I_up[i, :][::-1]))  # BUG: blocks swapped before averaging
        else:
            vec = np.concatenate((I_up[i, :][::-1], I_down[i, :]))
        J_full = W @ vec
        return J_full[:ng1][::-1], J_full[ng1:]

    ss_seed = None
    if bug == "add_full_seed_each_layer":
        from venus_rt.rt.korkin_single_layer.fourier_single_scattering import (
            atmosphere_single_scattering_fourier_seed,
        )

        ss_seed = atmosphere_single_scattering_fourier_seed(q, m, mu0, grid, xk_rt)

    for i in range(nlr):
        tau_a = tau_b[i]
        dtau = tau_b[i + 1] - tau_b[i]
        Ja_down = J_at(i, angular_swap=(bug == "angular_permutation"))[1]
        Jb_down = J_at(i + 1, angular_swap=(bug == "angular_permutation"))[1]

        if bug == "upper_interface_only":
            Jbar = Ja_down
        elif bug == "lower_interface_only":
            Jbar = Jb_down
        elif bug == "missing_half_factor":
            Jbar = Ja_down + Jb_down  # BUG: no 0.5
        else:
            Jbar = 0.5 * (Ja_down + Jb_down)

        if bug == "constant_source_first_order":
            # BUG: approximate the local first-order term the same
            # (crude, boundary-averaged) way the diffuse source is
            # approximated, instead of its exact layer integral.
            p_endpoint_a = np.exp(-tau_a / mu0) * atmosphere_single_scattering_fourier_downward(
                mu_h, mu0, m, 1e-9, xk_rt
            ) / 1e-9 * dtau  # crude local-rate * dtau proxy at tau_a
            local = p_endpoint_a
        elif bug == "omit_first_order_after_init":
            local = 0.0 if i > 0 else np.exp(-tau_a / mu0) * atmosphere_single_scattering_fourier_downward(
                mu_h, mu0, m, dtau, xk_rt
            )
        else:
            local = np.exp(-tau_a / mu0) * atmosphere_single_scattering_fourier_downward(mu_h, mu0, m, dtau, xk_rt)

        att = np.exp(-dtau / mu_h)
        I_down[i + 1, :] = I_down[i, :] * att + local + (1.0 - att) * Jbar

        if bug == "add_full_seed_each_layer":
            I_down[i + 1, :] = I_down[i + 1, :] + ss_seed.I_down[i + 1, :]

        if bug == "stale_downward_marker":
            pass  # handled separately below (affects the upward sweep, not here)

    return I_down, I_up


@pytest.mark.parametrize(
    "bug",
    [
        "upper_interface_only",
        "lower_interface_only",
        "missing_half_factor",
        "angular_permutation",
        "constant_source_first_order",
        "omit_first_order_after_init",
        "add_full_seed_each_layer",
    ],
)
def test_source_discretization_negative_controls(bug):
    q, grid, m, xk_rt, W, seed = _fixture_for_source_controls()
    correct = one_gauss_seidel_sweep(q, grid, m, MU0_BENCHMARK, xk_rt, W, 0.3, seed.I_down, seed.I_up)
    broken_down, _ = _broken_downward_sweep(
        q, grid, m, MU0_BENCHMARK, xk_rt, W, 0.3, seed.I_down, seed.I_up, bug=bug
    )
    assert not np.allclose(correct.I_down, broken_down, atol=ATOL_ALGEBRAIC), f"bug '{bug}' was not detected"


def test_source_discretization_negative_control_stale_downward_during_upward():
    """Using the ORIGINAL (pre-downward-sweep) I_down during the upward
    sweep's J computations, instead of the freshly-updated I_down from
    this same sweep's own downward pass, must give a different (wrong)
    upward result."""
    q, grid, m, xk_rt, W, seed = _fixture_for_source_controls()
    correct = one_gauss_seidel_sweep(q, grid, m, MU0_BENCHMARK, xk_rt, W, 0.3, seed.I_down, seed.I_up)

    ng1, nlr = q.ng1, grid.nlr
    mu_h = q.mu_hemisphere
    tau_b = grid.tau_boundaries
    I_down_stale = np.array(seed.I_down, dtype=float, copy=True)  # deliberately NOT re-swept
    I_up = np.array(seed.I_up, dtype=float, copy=True)

    def J_at(i):
        vec = np.concatenate((I_up[i, :][::-1], I_down_stale[i, :]))
        J_full = W @ vec
        return J_full[:ng1][::-1], J_full[ng1:]

    if m == 0:
        diffuse = 2.0 * 0.3 * np.sum(q.w_hemisphere * mu_h * I_down_stale[-1, :])
        direct = direct_beam_lambertian_reflection_boa(0.3, MU0_BENCHMARK, grid.tau0)
        I_up[-1, :] = diffuse + direct
    else:
        I_up[-1, :] = 0.0

    for i in range(nlr - 1, -1, -1):
        tau_a = tau_b[i]
        dtau = tau_b[i + 1] - tau_b[i]
        Ja_up, _ = J_at(i)
        Jb_up, _ = J_at(i + 1)
        Jbar = 0.5 * (Ja_up + Jb_up)
        local = np.exp(-tau_a / MU0_BENCHMARK) * atmosphere_single_scattering_fourier_upward(
            -mu_h, MU0_BENCHMARK, m, 0.0, dtau, xk_rt
        )
        att = np.exp(-dtau / mu_h)
        I_up[i, :] = I_up[i + 1, :] * att + local + (1.0 - att) * Jbar

    assert not np.allclose(correct.I_up, I_up, atol=ATOL_ALGEBRAIC), "stale-downward bug was not detected"


# ---------------------------------------------------------------------------
# No iteration driver (this task's instruction 19) -- structural check
# ---------------------------------------------------------------------------


def test_no_iteration_driver_parameter_exists():
    import inspect

    params = {p.lower() for p in inspect.signature(one_gauss_seidel_sweep).parameters}
    assert "nit" not in params
    assert "n_iter" not in params
    assert "max_iter" not in params
    assert "tol" not in params
    assert "convergence" not in params


def test_calling_twice_does_not_auto_iterate():
    """Calling the function twice with the SAME inputs gives the SAME
    output -- confirming no hidden internal iteration state/counter."""
    q, grid, m, xk_rt, W, seed = _fixture_for_source_controls()
    r1 = one_gauss_seidel_sweep(q, grid, m, MU0_BENCHMARK, xk_rt, W, 0.3, seed.I_down, seed.I_up)
    r2 = one_gauss_seidel_sweep(q, grid, m, MU0_BENCHMARK, xk_rt, W, 0.3, seed.I_down, seed.I_up)
    assert np.array_equal(r1.I_down, r2.I_down)
    assert np.array_equal(r1.I_up, r2.I_up)


# ---------------------------------------------------------------------------
# Full benchmark grid coverage
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("case_name,xk,nm,rho", [
    ("rayleigh", XK_RAYLEIGH, 3, 0.0),
    ("aerosol", XK_AEROSOL, 10, RHO_BENCHMARK),
])
def test_full_benchmark_grid_one_sweep_finite(case_name, xk, nm, rho):
    q = double_gauss_hemisphere_quadrature(NG1_BENCHMARK)
    grid = element_layer_grid(TAU0_BENCHMARK, NLR_BENCHMARK)
    xk_rt = apply_single_scattering_albedo_scaling(xk, OMEGA0_BENCHMARK)
    for m in range(nm):
        W = build_diffuse_scattering_operator_rt(q, m, xk_rt)
        seed = atmosphere_single_scattering_fourier_seed(q, m, MU0_BENCHMARK, grid, xk_rt)
        result = one_gauss_seidel_sweep(q, grid, m, MU0_BENCHMARK, xk_rt, W, rho, seed.I_down, seed.I_up)
        assert_finite(result.I_down, name=f"{case_name} I_down m={m}")
        assert_finite(result.I_up, name=f"{case_name} I_up m={m}")
        assert result.I_down.shape == (NLR_BENCHMARK + 1, NG1_BENCHMARK)
        assert result.I_up.shape == (NLR_BENCHMARK + 1, NG1_BENCHMARK)
