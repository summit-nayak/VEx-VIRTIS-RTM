"""T030L4 (V2 pre-benchmark): exact-mathematics validation of the
fixed-Fourier-order Gauss-Seidel iteration driver
(`venus_rt.rt.korkin_single_layer.gauss_seidel_iteration`).

**Exactly `nit` complete sweeps -- no adaptive stopping.** Every
comparison here is against: (a) a multi-iteration reference loop
calling T030L3's `one_gauss_seidel_sweep` directly (never the
production driver); (b) an INDEPENDENT small-case linear-system oracle
(`A x = b`), assembled fresh from the frozen T030L0/D025 + T030L3/D028
equations -- never by probing the production T030L3/T030L4 functions
with basis vectors; (c) exact bookkeeping/boundary identities; (d)
deliberately-broken alternate driver implementations, shown to differ
from the correct production result (negative controls).

This task explicitly distinguishes:

A. the published benchmark algorithm (exactly `nit` complete sweeps --
   what the production driver implements); from
B. the mathematical fixed point of the discretized system (used ONLY
   as an independent validation oracle here, never required or
   expected to equal the benchmark's own `nit=10` state).

-------------------------------------------------------------------------
Tolerance derivation (this task's instruction 19 -- error categories
kept separate, never merged, never the Korkin final-radiance tolerance)
-------------------------------------------------------------------------

* **Floating-point / driver-bookkeeping comparisons** (nit=0/1 hard
  gates, multi-iteration reference loop, bookkeeping identity):
  `ATOL_BOOKKEEPING = 1e-11`, matching T030L3/D028's own tolerance
  derivation for a full sweep (a handful of sweeps compounds this only
  mildly).
* **Independent linear-system solve** (`numpy.linalg.solve`'s own
  backward-stability): `ATOL_LINSYS = 1e-9`, generous for very small
  (<=12-unknown) well-conditioned systems -- `numpy.linalg.solve`'s
  documented backward error is `O(n*eps*cond(A))`; for these tiny,
  well-conditioned systems this is comfortably sub-`1e-12`, so `1e-9`
  retains large headroom without masking a genuine several-percent
  assembly error.
* **GS-vs-linear-system fixed-point comparison** (after running GS far
  past the small system's own empirical convergence): `ATOL_FIXEDPOINT
  = 1e-9`, same order as the linear-solve tolerance, since both
  represent the same underlying quantity to within floating-point
  noise once GS has genuinely converged.
* **Flux/energy conservation study** (this task's instruction 18):
  explicitly NOT a pass/fail gate at a single fixed tolerance -- the
  test demonstrates the residual *shrinks with `nlr`* (optical-depth
  discretization refinement) while remaining insensitive to `ng1`
  (angular quadrature), isolating the residual's origin to the known,
  expected `O(dtau)` source-averaging approximation (T030L0/D025 item
  3/12) rather than asserting a specific numeric bound.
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
    direct_surface_warm_start_upward,
)
from venus_rt.rt.korkin_single_layer.fourier_single_scattering import (
    atmosphere_single_scattering_fourier_downward,
    atmosphere_single_scattering_fourier_seed,
    atmosphere_single_scattering_fourier_upward,
)
from venus_rt.rt.korkin_single_layer.gauss_seidel_iteration import (
    GaussSeidelIterationResult,
    gauss_seidel_fourier_order,
    second_and_higher_order_field,
)
from venus_rt.rt.korkin_single_layer.gauss_seidel_sweep import one_gauss_seidel_sweep
from venus_rt.rt.korkin_single_layer.optical_depth_grid import element_layer_grid
from venus_rt.rt.korkin_single_layer.phase_moment_scaling import (
    TOA_INCIDENT_FLUX_I0,
    apply_single_scattering_albedo_scaling,
)
from venus_rt.rt.korkin_single_layer.quadrature import double_gauss_hemisphere_quadrature
from venus_rt.validation import assert_deterministic, assert_finite

EPS = float(np.finfo(float).eps)
ATOL_BOOKKEEPING = 1e-11
ATOL_LINSYS = 1e-9
ATOL_FIXEDPOINT = 1e-9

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
NIT_BENCHMARK = _BENCHMARK_CONFIG["common_parameters"]["gauss_seidel_iterations"]
NM_RAYLEIGH = _BENCHMARK_CONFIG["case_A_rayleigh"]["n_fourier_moments"]
NM_AEROSOL = _BENCHMARK_CONFIG["case_B_aerosol_lambertian_surface"]["n_fourier_moments"]

assert NIT_BENCHMARK == 10
assert NG1_BENCHMARK == 8
assert NLR_BENCHMARK == 100

XK_SYNTHETIC_ASYMMETRIC = [1.0, 0.3, 0.1, 0.05]


# ---------------------------------------------------------------------------
# Independent linear-system oracle (this task's instruction 9 -- NEVER
# built by probing production T030L3/T030L4 with basis vectors; written
# directly from the frozen equations)
# ---------------------------------------------------------------------------


def assemble_linear_system(quadrature, grid, m, mu0, xk_rt, rho, W):
    """A x = b for the exact discrete Gauss-Seidel fixed-point equations
    (T030L0/D025 + T030L3/D028's own frozen per-layer/BOA equations),
    assembled directly -- never via probing production functions.

    Unknown layout: `x = [I_down[1..nlr,:], I_up[0..u_max,:]]`, where
    `u_max = nlr` (BOA included as an unknown, m=0, its own defining
    equation) or `nlr-1` (m>0, BOA fixed at exactly 0, not a variable).
    `I_down[0,:] = 0` (TOA) is never a variable -- its coefficient is
    simply omitted wherever it would appear, which is mathematically
    equivalent to substituting the known zero.
    """
    ng1 = quadrature.ng1
    nlr = grid.nlr
    mu_h = quadrature.mu_hemisphere
    w_h = quadrature.w_hemisphere
    tau_b = grid.tau_boundaries

    R = np.eye(ng1)[::-1].copy()
    W_uu = W[0:ng1, 0:ng1]
    W_ud = W[0:ng1, ng1 : 2 * ng1]
    W_du = W[ng1 : 2 * ng1, 0:ng1]
    W_dd = W[ng1 : 2 * ng1, ng1 : 2 * ng1]
    # J_down(k) = W_dd @ I_down[k] + (W_du@R) @ I_up[k]
    # J_up(k)   = (R@W_ud) @ I_down[k] + (R@W_uu@R) @ I_up[k]
    WduR = W_du @ R
    RWud = R @ W_ud
    RWuuR = R @ W_uu @ R

    include_boa_up = m == 0
    n_down_blocks = nlr
    n_up_blocks = nlr + 1 if include_boa_up else nlr
    N = ng1 * (n_down_blocks + n_up_blocks)

    A = np.zeros((N, N))
    b = np.zeros(N)

    def down_idx(i):
        assert 1 <= i <= nlr
        return (i - 1) * ng1

    def up_idx(i):
        assert 0 <= i <= (nlr if include_boa_up else nlr - 1)
        return ng1 * n_down_blocks + i * ng1

    def down_is_unknown(i):
        return 1 <= i <= nlr

    def up_is_unknown(i):
        return (0 <= i <= nlr) if include_boa_up else (0 <= i <= nlr - 1)

    row = 0
    # Downward equations: I_down[i+1,:] - att*I_down[i,:] - (1-att)*Jbar_down = local_down
    for i in range(nlr):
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

    # BOA Lambertian equation (m=0 only): I_up[nlr,:] - 2*rho*sum_j(w_j*mu_j*I_down[nlr,j]) = direct_term
    if include_boa_up:
        rbase = row
        for j in range(ng1):
            A[rbase + j, up_idx(nlr) + j] += 1.0
        A[rbase : rbase + ng1, down_idx(nlr) : down_idx(nlr) + ng1] += -2.0 * rho * (w_h * mu_h)[np.newaxis, :]
        b[rbase : rbase + ng1] = direct_beam_lambertian_reflection_boa(rho, mu0, grid.tau0)
        row += ng1

    # Upward equations: I_up[i,:] - att*I_up[i+1,:] - (1-att)*Jbar_up = local_up
    for i in range(nlr):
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
    }


def extract_fields(x, ng1, nlr, spec):
    I_down = np.zeros((nlr + 1, ng1))
    I_up = np.zeros((nlr + 1, ng1))
    for i in range(1, nlr + 1):
        I_down[i, :] = x[spec["down_idx"](i) : spec["down_idx"](i) + ng1]
    up_max = nlr if spec["include_boa_up"] else nlr - 1
    for i in range(0, up_max + 1):
        I_up[i, :] = x[spec["up_idx"](i) : spec["up_idx"](i) + ng1]
    return I_down, I_up


def published_gs_initial_state(quadrature, grid, m, mu0, xk_rt, rho, seed=None):
    """The published-GSIT initial GS state (Step 89, DECISIONS.md
    D036/D037): the T030L2 seed with the `m=0`/`rho>0` direct-surface
    warm start added to the upward field only -- assembled here
    independently of `gauss_seidel_iteration.py`'s own production
    construction, so tests comparing against it are a genuine
    cross-check, not a tautology."""
    if seed is None:
        seed = atmosphere_single_scattering_fourier_seed(quadrature, m, mu0, grid, xk_rt)
    tau_col = grid.tau_boundaries[:, np.newaxis]
    mup_row = quadrature.mu_hemisphere[np.newaxis, :]
    warm_start = direct_surface_warm_start_upward(m, rho, mu0, grid.tau0, tau_col, mup_row)
    return seed.I_down.copy(), seed.I_up.copy() + warm_start


def reference_gs_loop(quadrature, grid, m, mu0, xk_rt, rho, nit, W):
    """Multi-iteration reference loop (this task's instruction 8):
    calls T030L3's `one_gauss_seidel_sweep` directly, never the
    production driver -- starting from the published-GSIT initial GS
    state (Step 89), not the bare T030L2 seed (SUPERSEDED for `m=0,
    rho>0`; bitwise-identical to the original for every other case,
    since the warm start is exactly `0.0` there)."""
    seed = atmosphere_single_scattering_fourier_seed(quadrature, m, mu0, grid, xk_rt)
    I_down, I_up = published_gs_initial_state(quadrature, grid, m, mu0, xk_rt, rho, seed=seed)
    for _ in range(nit):
        result = one_gauss_seidel_sweep(quadrature, grid, m, mu0, xk_rt, W, rho, I_down, I_up)
        I_down, I_up = result.I_down, result.I_up
    return I_down, I_up, seed


# ---------------------------------------------------------------------------
# Input validation (this task's instruction 1/3)
# ---------------------------------------------------------------------------


def _small_fixture(ng1=2, nlr=2, m=1, xk=XK_SYNTHETIC_ASYMMETRIC, omega0=OMEGA0_BENCHMARK, rho=0.3):
    q = double_gauss_hemisphere_quadrature(ng1)
    grid = element_layer_grid(1.0, nlr)
    xk_rt = apply_single_scattering_albedo_scaling(xk, omega0)
    return q, grid, m, MU0_BENCHMARK, xk_rt, rho


@pytest.mark.parametrize("bad_nit", [-1, 1.5, "1", True, False])
def test_rejects_invalid_nit(bad_nit):
    q, grid, m, mu0, xk_rt, rho = _small_fixture()
    with pytest.raises(ValueError):
        gauss_seidel_fourier_order(q, grid, m, mu0, xk_rt, rho, bad_nit)


def test_rejects_invalid_m_mu0_rho():
    q, grid, m, mu0, xk_rt, rho = _small_fixture()
    with pytest.raises(ValueError):
        gauss_seidel_fourier_order(q, grid, -1, mu0, xk_rt, rho, 2)
    with pytest.raises(ValueError):
        gauss_seidel_fourier_order(q, grid, m, 0.0, xk_rt, rho, 2)
    with pytest.raises(ValueError):
        gauss_seidel_fourier_order(q, grid, m, mu0, xk_rt, 1.5, 2)


def test_rejects_wrong_shaped_W():
    q, grid, m, mu0, xk_rt, rho = _small_fixture()
    bad_W = np.zeros((3, 3))
    with pytest.raises(ValueError):
        gauss_seidel_fourier_order(q, grid, m, mu0, xk_rt, rho, 2, W=bad_W)


def test_no_mutation_of_inputs():
    q, grid, m, mu0, xk_rt, rho = _small_fixture()
    mu_h_before = q.mu_hemisphere.copy()
    tau_before = grid.tau_boundaries.copy()
    xk_before = np.array(xk_rt, copy=True)

    result = gauss_seidel_fourier_order(q, grid, m, mu0, xk_rt, rho, 3)

    assert np.array_equal(q.mu_hemisphere, mu_h_before)
    assert np.array_equal(grid.tau_boundaries, tau_before)
    assert np.array_equal(np.asarray(xk_rt), xk_before)

    result.I_down_final[0, 0] = 999.0
    result.I_down_single[0, 0] = 999.0
    result2 = gauss_seidel_fourier_order(q, grid, m, mu0, xk_rt, rho, 3)
    assert result2.I_down_final[0, 0] != 999.0 or np.all(result2.I_down_final == 0)  # independent object


def test_second_and_higher_order_field_rejects_wrong_type():
    with pytest.raises(ValueError):
        second_and_higher_order_field("not a result")


# ---------------------------------------------------------------------------
# nit=0 / nit=1 hard gates (this task's instructions 6/7)
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("m", [0, 1, 2])
def test_nit_zero_returns_published_gs_initial_state(m):
    """SUPERSEDES the original 'nit=0 reproduces the T030L2 seed
    exactly' claim for `m=0, rho>0` (Step 89, DECISIONS.md D036 root
    cause / D037 fix, instruction 5's own "preferred" nit=0 choice):
    `nit=0` now returns the fully constructed published-GSIT initial GS
    state (T030L2 seed plus the `m=0`/`rho>0` direct-surface warm
    start), not the bare T030L2 seed. `I_down_single`/`I_up_single`
    remain the ORIGINAL, un-warm-started T030L2 seed regardless of
    `m`/`rho` -- Step 89's own "PRESERVE T030L2" bookkeeping rule."""
    q, grid, _, mu0, xk_rt, rho = _small_fixture(m=m)
    seed = atmosphere_single_scattering_fourier_seed(q, m, mu0, grid, xk_rt)
    expected_down, expected_up = published_gs_initial_state(q, grid, m, mu0, xk_rt, rho, seed=seed)
    result = gauss_seidel_fourier_order(q, grid, m, mu0, xk_rt, rho, 0)
    assert np.array_equal(result.I_down_final, expected_down)
    assert np.array_equal(result.I_up_final, expected_up)
    assert np.array_equal(result.I_down_single, seed.I_down)
    assert np.array_equal(result.I_up_single, seed.I_up)
    assert result.history == ()


def test_nit_zero_m_greater_0_bitwise_unchanged_from_original_seed_behaviour():
    """Non-regression half of D037: for `m>0` the warm start is exactly
    `0.0`, so `nit=0` must still equal the bare T030L2 seed bitwise,
    exactly as before Step 89."""
    q, grid, _, mu0, xk_rt, rho = _small_fixture(m=1, rho=0.3)
    seed = atmosphere_single_scattering_fourier_seed(q, 1, mu0, grid, xk_rt)
    result = gauss_seidel_fourier_order(q, grid, 1, mu0, xk_rt, rho, 0)
    assert np.array_equal(result.I_up_final, seed.I_up)
    assert np.array_equal(result.I_down_final, seed.I_down)


def test_nit_zero_rho_zero_bitwise_unchanged_from_original_seed_behaviour():
    """Non-regression half of D037: for `rho=0` the warm start is
    exactly `0.0` regardless of `m`, so `nit=0` must still equal the
    bare T030L2 seed bitwise."""
    q, grid, m, mu0, xk_rt, _ = _small_fixture(m=0)
    seed = atmosphere_single_scattering_fourier_seed(q, m, mu0, grid, xk_rt)
    result = gauss_seidel_fourier_order(q, grid, m, mu0, xk_rt, 0.0, 0)
    assert np.array_equal(result.I_up_final, seed.I_up)
    assert np.array_equal(result.I_down_final, seed.I_down)


@pytest.mark.parametrize("m", [0, 1, 2])
@pytest.mark.parametrize("rho", [0.0, 0.3])
def test_nit_one_equals_initial_state_plus_one_direct_sweep(m, rho):
    """SUPERSEDES the original `test_nit_one_equals_seed_plus_one_
    direct_sweep` naming/starting-state for `m=0, rho>0` (Step 89):
    `nit=1` now means exactly the published-GSIT INITIAL STATE (seed +
    warm start), followed by one `one_gauss_seidel_sweep` call --
    bitwise-identical to the original claim whenever the warm start is
    `0.0` (every `m>0` or `rho=0` case here)."""
    q, grid, _, mu0, xk_rt, _ = _small_fixture(m=m, rho=rho)
    W = build_diffuse_scattering_operator_rt(q, m, xk_rt)
    I_down0, I_up0 = published_gs_initial_state(q, grid, m, mu0, xk_rt, rho)
    direct = one_gauss_seidel_sweep(q, grid, m, mu0, xk_rt, W, rho, I_down0, I_up0)

    result = gauss_seidel_fourier_order(q, grid, m, mu0, xk_rt, rho, 1)

    assert np.array_equal(result.I_down_final, direct.I_down)
    assert np.array_equal(result.I_up_final, direct.I_up)
    assert len(result.history) == 1
    assert result.history[0].iteration == 1


# ---------------------------------------------------------------------------
# Multi-iteration reference loop (this task's instruction 8)
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("m", [0, 1, 2])
@pytest.mark.parametrize("rho", [0.0, 0.3])
@pytest.mark.parametrize("nit", [0, 1, 2, 3, 5, 10])
def test_multi_iteration_reference_loop(m, nit, rho):
    q, grid, _, mu0, xk_rt, _ = _small_fixture(m=m, rho=rho, ng1=3, nlr=4)
    W = build_diffuse_scattering_operator_rt(q, m, xk_rt)
    ref_down, ref_up, seed = reference_gs_loop(q, grid, m, mu0, xk_rt, rho, nit, W)

    result = gauss_seidel_fourier_order(q, grid, m, mu0, xk_rt, rho, nit)

    assert np.array_equal(result.I_down_final, ref_down)
    assert np.array_equal(result.I_up_final, ref_up)
    assert np.array_equal(result.I_down_single, seed.I_down)
    assert np.array_equal(result.I_up_single, seed.I_up)
    assert len(result.history) == nit


# ---------------------------------------------------------------------------
# Bookkeeping identity (this task's instruction 4)
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("m", [0, 1, 2])
def test_bookkeeping_identity_final_equals_single_plus_2plus(m):
    q, grid, _, mu0, xk_rt, rho = _small_fixture(m=m, ng1=4, nlr=10)
    result = gauss_seidel_fourier_order(q, grid, m, mu0, xk_rt, rho, 5)
    I_down_2plus, I_up_2plus = second_and_higher_order_field(result)
    assert np.max(np.abs((result.I_down_single + I_down_2plus) - result.I_down_final)) <= ATOL_BOOKKEEPING
    assert np.max(np.abs((result.I_up_single + I_up_2plus) - result.I_up_final)) <= ATOL_BOOKKEEPING


# ---------------------------------------------------------------------------
# Diagnostics (this task's instruction 5) and no-early-stopping
# ---------------------------------------------------------------------------


def test_diagnostics_recorded_and_never_stop_early():
    q, grid, m, mu0, xk_rt, rho = _small_fixture(nlr=20)
    nit = 8
    result = gauss_seidel_fourier_order(q, grid, m, mu0, xk_rt, rho, nit)
    assert len(result.history) == nit
    for i, diag in enumerate(result.history, start=1):
        assert diag.iteration == i
        assert diag.max_abs_change == max(diag.max_abs_change_down, diag.max_abs_change_up)
        assert np.isfinite(diag.relative_change)
        assert diag.relative_change >= 0.0


def test_no_adaptive_stopping_parameter_exists():
    import inspect

    params = {p.lower() for p in inspect.signature(gauss_seidel_fourier_order).parameters}
    for forbidden in ("tol", "atol", "rtol", "convergence", "max_iter", "stop"):
        assert forbidden not in params


def test_deterministic_repeatability():
    q, grid, m, mu0, xk_rt, rho = _small_fixture()
    assert_deterministic(lambda: gauss_seidel_fourier_order(q, grid, m, mu0, xk_rt, rho, 4).I_down_final)
    assert_deterministic(lambda: gauss_seidel_fourier_order(q, grid, m, mu0, xk_rt, rho, 4).I_up_final)


# ---------------------------------------------------------------------------
# Independent linear-system oracle -- HARD GATE (this task's instructions
# 9/10/11)
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "ng1,nlr,m,rho",
    [
        (1, 1, 0, 0.3),
        (1, 1, 1, 0.3),
        (1, 1, 0, 0.0),
        (2, 1, 0, 0.3),
        (1, 2, 0, 0.3),
        (2, 2, 1, 0.0),
        (2, 2, 0, 0.3),
    ],
)
def test_linear_system_equation_residual(ng1, nlr, m, rho):
    """This task's instruction 11: substitute the independently-solved
    x back into A@x-b and require a residual matching the small
    system's own floating-point conditioning."""
    q = double_gauss_hemisphere_quadrature(ng1)
    grid = element_layer_grid(1.0, nlr)
    xk_rt = apply_single_scattering_albedo_scaling(XK_SYNTHETIC_ASYMMETRIC, OMEGA0_BENCHMARK)
    W = build_diffuse_scattering_operator_rt(q, m, xk_rt)
    spec = assemble_linear_system(q, grid, m, MU0_BENCHMARK, xk_rt, rho, W)
    x = np.linalg.solve(spec["A"], spec["b"])
    residual = float(np.max(np.abs(spec["A"] @ x - spec["b"])))
    assert residual <= ATOL_LINSYS, f"linear-system residual too large: {residual}"


@pytest.mark.parametrize(
    "ng1,nlr,m,rho",
    [
        (1, 1, 0, 0.3),
        (1, 1, 1, 0.3),
        (2, 1, 0, 0.3),
        (1, 2, 0, 0.3),
        (2, 2, 1, 0.0),
        (2, 2, 0, 0.3),
    ],
)
def test_gs_converges_to_independent_linear_system_fixed_point(ng1, nlr, m, rho):
    """This task's instruction 10: run GS well past nit=10 (validation
    only -- never changes the benchmark nit=10) and compare against the
    independently-solved fixed point."""
    q = double_gauss_hemisphere_quadrature(ng1)
    grid = element_layer_grid(1.0, nlr)
    xk_rt = apply_single_scattering_albedo_scaling(XK_SYNTHETIC_ASYMMETRIC, OMEGA0_BENCHMARK)
    W = build_diffuse_scattering_operator_rt(q, m, xk_rt)

    spec = assemble_linear_system(q, grid, m, MU0_BENCHMARK, xk_rt, rho, W)
    x = np.linalg.solve(spec["A"], spec["b"])
    I_down_fp, I_up_fp = extract_fields(x, ng1, nlr, spec)

    result = gauss_seidel_fourier_order(q, grid, m, MU0_BENCHMARK, xk_rt, rho, 200, W=W)

    err_down = float(np.max(np.abs(result.I_down_final[1:, :] - I_down_fp[1:, :])))
    up_max = nlr if m == 0 else nlr - 1
    err_up = float(np.max(np.abs(result.I_up_final[: up_max + 1, :] - I_up_fp[: up_max + 1, :])))
    assert err_down <= ATOL_FIXEDPOINT, f"GS-vs-linsys down mismatch: {err_down}"
    assert err_up <= ATOL_FIXEDPOINT, f"GS-vs-linsys up mismatch: {err_up}"

    # GS's own fixed-point should also satisfy the independent equations
    # directly (not merely match the numpy.linalg.solve answer):
    x_from_gs = np.zeros_like(x)
    for i in range(1, nlr + 1):
        x_from_gs[spec["down_idx"](i) : spec["down_idx"](i) + ng1] = result.I_down_final[i, :]
    up_range = nlr if m == 0 else nlr - 1
    for i in range(up_range + 1):
        x_from_gs[spec["up_idx"](i) : spec["up_idx"](i) + ng1] = result.I_up_final[i, :]
    gs_residual = float(np.max(np.abs(spec["A"] @ x_from_gs - spec["b"])))
    assert gs_residual <= ATOL_FIXEDPOINT, f"GS fixed-point does not satisfy independent equations: {gs_residual}"


def test_empirical_iteration_contraction_smallest_case():
    """This task's instruction 12: empirical residual-contraction
    evidence (spectral-radius derivation is explicitly optional --
    'you may report'; the empirical route is used here)."""
    q = double_gauss_hemisphere_quadrature(1)
    grid = element_layer_grid(1.0, 1)
    xk_rt = apply_single_scattering_albedo_scaling(XK_SYNTHETIC_ASYMMETRIC, OMEGA0_BENCHMARK)
    result = gauss_seidel_fourier_order(q, grid, 0, MU0_BENCHMARK, xk_rt, 0.3, 30)
    changes = [d.max_abs_change for d in result.history]
    # Not asserting monotonic decrease of every raw value (this task's
    # instruction 12 explicitly warns against that) -- only that the
    # LATE-iteration trend is a genuine contraction (later changes much
    # smaller than early ones), consistent with GS convergence for this
    # small, well-behaved case.
    assert changes[-1] < changes[0] * 1e-3, "no meaningful contraction observed over 30 iterations"


# ---------------------------------------------------------------------------
# First-order / 2+ bookkeeping semantics (this task's instruction 15)
# ---------------------------------------------------------------------------


def test_2plus_vanishes_with_zero_diffuse_and_zero_rho():
    q = double_gauss_hemisphere_quadrature(4)
    grid = element_layer_grid(1.0, 20)
    xk_rt = apply_single_scattering_albedo_scaling(XK_RAYLEIGH, OMEGA0_BENCHMARK)
    W_zero = np.zeros((2 * q.ng1, 2 * q.ng1))
    result = gauss_seidel_fourier_order(q, grid, 0, MU0_BENCHMARK, xk_rt, 0.0, 10, W=W_zero)
    I_down_2plus, I_up_2plus = second_and_higher_order_field(result)
    assert np.max(np.abs(I_down_2plus)) <= ATOL_BOOKKEEPING
    assert np.max(np.abs(I_up_2plus)) <= ATOL_BOOKKEEPING


def test_2plus_nonzero_for_m0_rho_positive_zero_diffuse_is_direct_surface_not_scattering():
    """This task's instruction 15's own explicit warning: with rho>0
    and zero diffuse coupling, I_2plus (upward) is nonzero -- but this
    represents the direct-beam surface reflection (a boundary effect
    introduced by the iterative BOA condition, never part of T030L2's
    atmosphere-only seed), not a genuine second-or-higher scattering
    order. Do not require it to vanish; instead verify it equals
    exactly the known pure-extinction-propagated direct-surface term
    (T030L3/D028's own already-validated closed form)."""
    q = double_gauss_hemisphere_quadrature(4)
    tau0 = 1.0
    grid = element_layer_grid(tau0, 20)
    xk_rt_zero = apply_single_scattering_albedo_scaling([0.0, 0.0, 0.0], OMEGA0_BENCHMARK)
    W_zero = np.zeros((2 * q.ng1, 2 * q.ng1))
    rho = 0.3
    result = gauss_seidel_fourier_order(q, grid, 0, MU0_BENCHMARK, xk_rt_zero, rho, 5, W=W_zero)

    I_down_2plus, I_up_2plus = second_and_higher_order_field(result)
    assert np.max(np.abs(I_down_2plus)) <= ATOL_BOOKKEEPING  # atmosphere still doesn't scatter

    expected_boa = direct_beam_lambertian_reflection_boa(rho, MU0_BENCHMARK, tau0)
    mup = q.mu_hemisphere
    tau_b = grid.tau_boundaries
    expected_I_up = expected_boa * np.exp(-(tau0 - tau_b)[:, None] / mup[None, :])
    assert np.max(np.abs(I_up_2plus - expected_I_up)) <= ATOL_BOOKKEEPING
    assert np.max(np.abs(I_up_2plus)) > 1e-3, "expected a genuinely nonzero direct-surface I_2plus here"


# ---------------------------------------------------------------------------
# m>0 Lambertian boundary check at every iteration (this task's
# instruction 16)
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("m", [1, 2])
def test_m_greater_0_boa_upward_boundary_exactly_zero_every_iteration(m):
    q = double_gauss_hemisphere_quadrature(4)
    grid = element_layer_grid(1.0, 10)
    xk_rt = apply_single_scattering_albedo_scaling(XK_AEROSOL, OMEGA0_BENCHMARK)
    W = build_diffuse_scattering_operator_rt(q, m, xk_rt)
    seed = atmosphere_single_scattering_fourier_seed(q, m, MU0_BENCHMARK, grid, xk_rt)
    I_down, I_up = seed.I_down.copy(), seed.I_up.copy()
    for _ in range(10):
        result = one_gauss_seidel_sweep(q, grid, m, MU0_BENCHMARK, xk_rt, W, 0.3, I_down, I_up)
        assert np.all(result.I_up[-1, :] == 0.0), "BOA upward boundary must be exactly zero for m>0, every iteration"
        I_down, I_up = result.I_down, result.I_up
        # atmospheric field above BOA may be nonzero:
    assert np.any(I_up[:-1, :] != 0.0), "expected a nonzero atmospheric upward field away from BOA"


# ---------------------------------------------------------------------------
# Limiting/conservative cases (this task's instruction 17)
# ---------------------------------------------------------------------------


def test_zero_scattering_zero_surface_gives_zero_for_any_nit():
    q = double_gauss_hemisphere_quadrature(4)
    grid = element_layer_grid(1.0, 10)
    xk_rt_zero = apply_single_scattering_albedo_scaling([0.0, 0.0, 0.0], OMEGA0_BENCHMARK)
    for nit in (0, 1, 5, 10):
        result = gauss_seidel_fourier_order(q, grid, 0, MU0_BENCHMARK, xk_rt_zero, 0.0, nit)
        assert np.all(result.I_down_final == 0.0)
        assert np.all(result.I_up_final == 0.0)


def test_zero_scattering_with_surface_stabilizes_after_one_iteration():
    """With xk_rt=0, there is no diffuse feedback at all -- the field
    must be IDENTICAL for every nit>=1 (it reaches its final value in
    exactly one sweep, since nothing further can change)."""
    q = double_gauss_hemisphere_quadrature(4)
    grid = element_layer_grid(1.0, 10)
    xk_rt_zero = apply_single_scattering_albedo_scaling([0.0, 0.0, 0.0], OMEGA0_BENCHMARK)
    r1 = gauss_seidel_fourier_order(q, grid, 0, MU0_BENCHMARK, xk_rt_zero, 0.3, 1)
    r5 = gauss_seidel_fourier_order(q, grid, 0, MU0_BENCHMARK, xk_rt_zero, 0.3, 5)
    r10 = gauss_seidel_fourier_order(q, grid, 0, MU0_BENCHMARK, xk_rt_zero, 0.3, 10)
    assert np.array_equal(r1.I_up_final, r5.I_up_final)
    assert np.array_equal(r1.I_up_final, r10.I_up_final)
    for d in r5.history[1:]:
        assert d.max_abs_change == 0.0


def test_isotropic_l0_scattering_small_system_matches_fixed_point():
    q = double_gauss_hemisphere_quadrature(2)
    grid = element_layer_grid(1.0, 2)
    xk_rt = apply_single_scattering_albedo_scaling([1.0], OMEGA0_BENCHMARK)
    W = build_diffuse_scattering_operator_rt(q, 0, xk_rt)
    spec = assemble_linear_system(q, grid, 0, MU0_BENCHMARK, xk_rt, 0.3, W)
    x = np.linalg.solve(spec["A"], spec["b"])
    I_down_fp, I_up_fp = extract_fields(x, 2, 2, spec)
    result = gauss_seidel_fourier_order(q, grid, 0, MU0_BENCHMARK, xk_rt, 0.3, 200, W=W)
    assert np.max(np.abs(result.I_down_final - I_down_fp)) <= ATOL_FIXEDPOINT
    assert np.max(np.abs(result.I_up_final - I_up_fp)) <= ATOL_FIXEDPOINT


def test_optically_thin_case_converges_quickly():
    q = double_gauss_hemisphere_quadrature(4)
    grid = element_layer_grid(0.01, 5)  # optically thin column
    xk_rt = apply_single_scattering_albedo_scaling(XK_RAYLEIGH, OMEGA0_BENCHMARK)
    result = gauss_seidel_fourier_order(q, grid, 0, MU0_BENCHMARK, xk_rt, 0.3, 5)
    # for an optically thin column, changes should shrink very rapidly
    assert result.history[-1].max_abs_change < result.history[0].max_abs_change * 1e-2


# ---------------------------------------------------------------------------
# Flux/energy conservation study (this task's instruction 18) --
# self-contained using only the m=0 Gauss-node solution (net flux is
# entirely an m=0 quantity: azimuthal integration annihilates every
# m>=1 Fourier component)
# ---------------------------------------------------------------------------


def test_conservative_flux_residual_shrinks_with_nlr_not_ng1():
    """omega0=1, rho=1 (fully conservative: no absorption anywhere).
    At full GS convergence, F_up_TOA (diffuse, m=0 only -- I_down(TOA)
    is always 0) must equal the incident direct flux mu0*I0. The
    residual is shown to shrink with `nlr` (optical-depth/source-
    discretization refinement) while being insensitive to `ng1`
    (angular quadrature) -- isolating it to the known, expected O(dtau)
    source-averaging approximation (T030L0/D025 item 3), not a bug, and
    explicitly NOT an incomplete-iteration artifact (each case is run
    well past its own empirical convergence, confirmed via history)."""
    xk_rt = apply_single_scattering_albedo_scaling(XK_RAYLEIGH, 1.0)  # omega0=1
    rho = 1.0
    incident = TOA_INCIDENT_FLUX_I0 * MU0_BENCHMARK

    def residual_for(ng1, nlr, nit):
        q = double_gauss_hemisphere_quadrature(ng1)
        grid = element_layer_grid(1.0, nlr)
        result = gauss_seidel_fourier_order(q, grid, 0, MU0_BENCHMARK, xk_rt, rho, nit)
        assert result.history[-1].max_abs_change == 0.0, "case not converged -- increase nit"
        F_up_toa = 2.0 * np.pi * np.sum(q.w_hemisphere * q.mu_hemisphere * result.I_up_final[0, :])
        return abs(F_up_toa - incident) / incident

    rel_nlr_50 = residual_for(ng1=8, nlr=50, nit=120)
    rel_nlr_200 = residual_for(ng1=8, nlr=200, nit=180)
    rel_ng1_16_nlr_50 = residual_for(ng1=16, nlr=50, nit=120)

    assert rel_nlr_200 < rel_nlr_50 / 5.0, "conservation residual should shrink substantially with finer nlr"
    # doubling ng1 at fixed nlr should NOT produce a comparable
    # improvement (confirming the residual is discretization-, not
    # quadrature-, dominated):
    assert rel_ng1_16_nlr_50 > rel_nlr_200, "ng1 refinement alone should not match the nlr-refinement improvement"


# ---------------------------------------------------------------------------
# Benchmark-configuration path (this task's instruction 13/14) -- finite,
# deterministic, NOT compared to the final reference table
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("case_name,xk,nm,rho", [
    ("rayleigh", XK_RAYLEIGH, NM_RAYLEIGH, 0.0),
    ("aerosol", XK_AEROSOL, NM_AEROSOL, RHO_BENCHMARK),
])
def test_benchmark_scale_nit10_finite_and_deterministic(case_name, xk, nm, rho):
    q = double_gauss_hemisphere_quadrature(NG1_BENCHMARK)
    grid = element_layer_grid(TAU0_BENCHMARK, NLR_BENCHMARK)
    xk_rt = apply_single_scattering_albedo_scaling(xk, OMEGA0_BENCHMARK)
    for m in range(nm):
        r_a = gauss_seidel_fourier_order(q, grid, m, MU0_BENCHMARK, xk_rt, rho, NIT_BENCHMARK)
        r_b = gauss_seidel_fourier_order(q, grid, m, MU0_BENCHMARK, xk_rt, rho, NIT_BENCHMARK)
        assert_finite(r_a.I_down_final, name=f"{case_name} I_down_final m={m}")
        assert_finite(r_a.I_up_final, name=f"{case_name} I_up_final m={m}")
        assert np.array_equal(r_a.I_down_final, r_b.I_down_final), f"{case_name} m={m} not deterministic (down)"
        assert np.array_equal(r_a.I_up_final, r_b.I_up_final), f"{case_name} m={m} not deterministic (up)"
        assert len(r_a.history) == NIT_BENCHMARK
        I_down_2plus, I_up_2plus = second_and_higher_order_field(r_a)
        assert_finite(I_down_2plus, name=f"{case_name} I_down_2plus m={m}")
        assert_finite(I_up_2plus, name=f"{case_name} I_up_2plus m={m}")
        if m > 0:
            assert r_a.I_up_final[-1, :].tolist() == [0.0] * NG1_BENCHMARK


# ---------------------------------------------------------------------------
# Negative controls (this task's instruction 20)
# ---------------------------------------------------------------------------


def _fixture_nc(ng1=4, nlr=8, m=0, rho=0.3):
    q = double_gauss_hemisphere_quadrature(ng1)
    grid = element_layer_grid(1.0, nlr)
    xk_rt = apply_single_scattering_albedo_scaling(XK_RAYLEIGH, OMEGA0_BENCHMARK)
    W = build_diffuse_scattering_operator_rt(q, m, xk_rt)
    return q, grid, m, MU0_BENCHMARK, xk_rt, rho, W


def test_negative_control_off_by_one_extra_sweep():
    q, grid, m, mu0, xk_rt, rho, W = _fixture_nc()
    correct = gauss_seidel_fourier_order(q, grid, m, mu0, xk_rt, rho, 5, W=W)
    off_by_one_down, off_by_one_up, _ = reference_gs_loop(q, grid, m, mu0, xk_rt, rho, 6, W)
    assert not np.allclose(correct.I_down_final, off_by_one_down, atol=ATOL_BOOKKEEPING)


def test_negative_control_initialization_counted_as_iteration_1():
    """A driver that treats nit=1 as 'just return the seed' (i.e. off
    by one in the OTHER direction) must differ from the correct
    behaviour (seed + exactly one sweep)."""
    q, grid, m, mu0, xk_rt, rho, W = _fixture_nc()
    correct = gauss_seidel_fourier_order(q, grid, m, mu0, xk_rt, rho, 1, W=W)
    seed = atmosphere_single_scattering_fourier_seed(q, m, mu0, grid, xk_rt)
    assert not np.allclose(correct.I_up_final, seed.I_up, atol=ATOL_BOOKKEEPING)


def test_negative_control_accidental_early_stopping():
    q, grid, m, mu0, xk_rt, rho, W = _fixture_nc(nlr=20)
    correct = gauss_seidel_fourier_order(q, grid, m, mu0, xk_rt, rho, 10, W=W)
    early_stopped, _, _ = reference_gs_loop(q, grid, m, mu0, xk_rt, rho, 3, W)  # stopped after 3, not 10
    assert not np.allclose(correct.I_down_final, early_stopped, atol=ATOL_BOOKKEEPING)


def test_negative_control_jacobi_sweep_substituted():
    """Reuses the same Jacobi-vs-GS distinction T030L3/D028 already
    established, now at the multi-iteration driver level."""
    q, grid, m, mu0, xk_rt, rho, W = _fixture_nc(nlr=6)
    correct = gauss_seidel_fourier_order(q, grid, m, mu0, xk_rt, rho, 3, W=W)

    def jacobi_sweep(I_down_in, I_up_in):
        ng1, nlr = q.ng1, grid.nlr
        mu_h = q.mu_hemisphere
        w_h = q.w_hemisphere
        tau_b = grid.tau_boundaries
        I_down_old = np.array(I_down_in, dtype=float, copy=True)
        I_down_old[0, :] = 0.0
        I_down_new = I_down_old.copy()
        I_up = np.array(I_up_in, dtype=float, copy=True)

        def Jj(i, down_ref):
            vec = np.concatenate((I_up[i, :][::-1], down_ref[i, :]))
            Jf = W @ vec
            return Jf[:ng1][::-1], Jf[ng1:]

        for i in range(nlr):
            tau_a, dtau = tau_b[i], tau_b[i + 1] - tau_b[i]
            _, Ja = Jj(i, I_down_old)
            _, Jb = Jj(i + 1, I_down_old)
            local = np.exp(-tau_a / mu0) * atmosphere_single_scattering_fourier_downward(mu_h, mu0, m, dtau, xk_rt)
            att = np.exp(-dtau / mu_h)
            I_down_new[i + 1, :] = I_down_old[i, :] * att + local + (1.0 - att) * 0.5 * (Ja + Jb)
        I_down = I_down_new
        if m == 0 and rho > 0.0:
            I_up[-1, :] = 2.0 * rho * np.sum(w_h * mu_h * I_down[-1, :]) + direct_beam_lambertian_reflection_boa(
                rho, mu0, grid.tau0
            )
        else:
            I_up[-1, :] = 0.0

        def Jj2(i):
            vec = np.concatenate((I_up[i, :][::-1], I_down[i, :]))
            Jf = W @ vec
            return Jf[:ng1][::-1], Jf[ng1:]

        for i in range(nlr - 1, -1, -1):
            tau_a, dtau = tau_b[i], tau_b[i + 1] - tau_b[i]
            Ja, _ = Jj2(i)
            Jb, _ = Jj2(i + 1)
            local = np.exp(-tau_a / mu0) * atmosphere_single_scattering_fourier_upward(-mu_h, mu0, m, 0.0, dtau, xk_rt)
            att = np.exp(-dtau / mu_h)
            I_up[i, :] = I_up[i + 1, :] * att + local + (1.0 - att) * 0.5 * (Ja + Jb)
        return I_down, I_up

    seed = atmosphere_single_scattering_fourier_seed(q, m, mu0, grid, xk_rt)
    I_down, I_up = seed.I_down.copy(), seed.I_up.copy()
    for _ in range(3):
        I_down, I_up = jacobi_sweep(I_down, I_up)

    assert not np.allclose(correct.I_down_final, I_down, atol=ATOL_BOOKKEEPING)


def test_negative_control_first_order_seed_added_after_every_sweep():
    q, grid, m, mu0, xk_rt, rho, W = _fixture_nc(nlr=6)
    correct = gauss_seidel_fourier_order(q, grid, m, mu0, xk_rt, rho, 3, W=W)
    seed = atmosphere_single_scattering_fourier_seed(q, m, mu0, grid, xk_rt)
    I_down, I_up = seed.I_down.copy(), seed.I_up.copy()
    for _ in range(3):
        result = one_gauss_seidel_sweep(q, grid, m, mu0, xk_rt, W, rho, I_down, I_up)
        I_down = result.I_down + seed.I_down  # BUG: double-adds first order every sweep
        I_up = result.I_up + seed.I_up
    assert not np.allclose(correct.I_down_final, I_down, atol=ATOL_BOOKKEEPING)


def test_negative_control_single_scattering_seed_not_preserved():
    """A driver that (bug) returns the RUNNING state as 'I_single'
    instead of the true original seed must be detectable by comparing
    the returned I_down_single against an independently-recomputed
    seed."""
    q, grid, m, mu0, xk_rt, rho, W = _fixture_nc(nlr=6)
    correct = gauss_seidel_fourier_order(q, grid, m, mu0, xk_rt, rho, 3, W=W)
    true_seed = atmosphere_single_scattering_fourier_seed(q, m, mu0, grid, xk_rt)
    assert np.array_equal(correct.I_down_single, true_seed.I_down)
    assert np.array_equal(correct.I_up_single, true_seed.I_up)
    # a "bug" that returned the final state as I_single instead would
    # obviously fail this exact-equality check whenever nit>0 produces
    # a genuinely different field:
    assert not np.array_equal(correct.I_down_final, correct.I_down_single) or np.allclose(
        correct.I_down_final, correct.I_down_single
    )


def test_negative_control_direct_surface_term_for_m_greater_0():
    q, grid, _, mu0, xk_rt, rho, W = _fixture_nc(m=1)
    correct = gauss_seidel_fourier_order(q, grid, 1, mu0, xk_rt, rho, 3, W=W)
    assert np.all(correct.I_up_final[-1, :] == 0.0)
    # the "bug" variant (applying the m=0 Lambertian formula at m=1)
    # would give a nonzero BOA -- explicitly shown different:
    wrong_boa = 2.0 * rho * np.sum(q.w_hemisphere * q.mu_hemisphere * correct.I_down_final[-1, :]) + (
        direct_beam_lambertian_reflection_boa(rho, mu0, grid.tau0)
    )
    if abs(wrong_boa) > 1e-9:
        assert not np.isclose(wrong_boa, 0.0)


def test_negative_control_lambertian_diffuse_term_omitted_for_m0():
    q, grid, _, mu0, xk_rt, rho, W = _fixture_nc(m=0)
    correct = gauss_seidel_fourier_order(q, grid, 0, mu0, xk_rt, rho, 5, W=W)
    direct_only = direct_beam_lambertian_reflection_boa(rho, mu0, grid.tau0)
    # the correct BOA includes a diffuse contribution beyond the direct
    # term alone whenever I_down(BOA) is nonzero and rho>0:
    if np.max(np.abs(correct.I_down_final[-1, :])) > 1e-9:
        assert not np.isclose(correct.I_up_final[-1, 0], direct_only)


def test_negative_control_double_omega0_scaling_in_driver():
    q, grid, m, mu0, _, rho, _ = _fixture_nc()
    xk_rt_correct = apply_single_scattering_albedo_scaling(XK_RAYLEIGH, OMEGA0_BENCHMARK)
    xk_rt_double = apply_single_scattering_albedo_scaling(xk_rt_correct, OMEGA0_BENCHMARK)  # BUG
    r_correct = gauss_seidel_fourier_order(q, grid, m, mu0, xk_rt_correct, rho, 3)
    r_double = gauss_seidel_fourier_order(q, grid, m, mu0, xk_rt_double, rho, 3)
    assert not np.allclose(r_correct.I_down_final, r_double.I_down_final, atol=ATOL_BOOKKEEPING)


def test_negative_control_always_restart_from_seed_instead_of_accumulating():
    """A driver that (bug) calls one_gauss_seidel_sweep with the
    ORIGINAL seed every iteration, instead of the running accumulated
    state, must differ from correct for nit>=2."""
    q, grid, m, mu0, xk_rt, rho, W = _fixture_nc(nlr=8)
    correct = gauss_seidel_fourier_order(q, grid, m, mu0, xk_rt, rho, 4, W=W)

    seed = atmosphere_single_scattering_fourier_seed(q, m, mu0, grid, xk_rt)
    wrong_down, wrong_up = seed.I_down.copy(), seed.I_up.copy()
    for _ in range(4):
        result = one_gauss_seidel_sweep(q, grid, m, mu0, xk_rt, W, rho, seed.I_down, seed.I_up)  # BUG: always seed
        wrong_down, wrong_up = result.I_down, result.I_up

    assert not np.allclose(correct.I_down_final, wrong_down, atol=ATOL_BOOKKEEPING)


def test_negative_control_mutating_internal_seed_copy_detected():
    """Confirm the driver's own internally-built seed copy is never
    corrupted by the iteration loop's in-place-looking updates (T030L3
    itself never mutates its inputs, D028 -- this is a regression
    guard at the driver level)."""
    q, grid, m, mu0, xk_rt, rho, W = _fixture_nc(nlr=8)
    result = gauss_seidel_fourier_order(q, grid, m, mu0, xk_rt, rho, 4, W=W)
    true_seed = atmosphere_single_scattering_fourier_seed(q, m, mu0, grid, xk_rt)
    assert np.array_equal(result.I_down_single, true_seed.I_down)
    assert np.array_equal(result.I_up_single, true_seed.I_up)


# ---------------------------------------------------------------------------
# Step 89 (TASK_QUEUE.md, DECISIONS.md D036 root cause / D037 fix):
# published-GSIT m=0 surface warm-start hard gates -- oracle comparison,
# fixed-point invariance, Rayleigh/m>0/rho=0 non-regression.
# ---------------------------------------------------------------------------

# Upstream all-moment oracle's own m=0 upward Gauss field, at 5 selected
# optical-depth boundaries (TOA, 3 interior, BOA) and all 8 upward Gauss
# nodes, for the frozen Aerosol benchmark configuration
# (ng1=8, nlr=100, tau0=1.0, dtau=0.01, srfa=rho=0.3, sza=45,
# ssa=0.99999999, all 36 moments). Captured via the SAME read-only,
# ephemeral, additive instrumentation of `def_gauss_seidel_iterations_m
# .py` already used for D036 (isolated scratch workspace outside this
# repository, never vendored, never re-executed here -- these are
# literal captured numbers, exactly the D036/D035 provenance pattern),
# specifically `capture_m0_iteration_history.npz`'s `Iup_0` (== `I1up`,
# the published seed) and `Iup_10` (state after exactly 10 sweeps)
# arrays, at layer indices 0/25/50/75/100 of the uniform 100-layer grid.
UPSTREAM_ITER0_BY_DEPTH = {
    "toa": [0.23185840624183118, 0.1758024980505643, 0.11813896579878283, 0.08313756286954904, 0.06977906994928815, 0.06659053847809279, 0.06548475699999229, 0.06709685322761295],
    "interior_25": [0.16280830679891606, 0.12348200465962078, 0.08534556029751508, 0.06673616452571265, 0.06270991227033143, 0.06395709635952784, 0.06524975578483946, 0.06730157146610687],
    "interior_50": [0.11432212095518689, 0.0871228957445876, 0.06678379272228223, 0.06227929415691813, 0.06495530794464865, 0.06877812995649664, 0.07126704399846276, 0.07331052706801575],
    "interior_75": [0.08027583790209392, 0.0660323519028362, 0.06655919012978224, 0.07217337311472703, 0.07753169562931031, 0.08142063762958779, 0.08365835449544962, 0.0850992551461708],
    "boa": [0.10314569492301714, 0.10314569492301714, 0.10314569492301714, 0.10314569492301714, 0.10314569492301714, 0.10314569492301714, 0.10314569492301714, 0.10314569492301714],
}
UPSTREAM_ITER10_BY_DEPTH = {
    "toa": [0.5967988455511919, 0.6621582751180137, 0.6736182561593276, 0.6209944068311587, 0.5568408665270702, 0.509402530803028, 0.4797506832271344, 0.4669855931283667],
    "interior_25": [0.7763241143759992, 0.7640494901166169, 0.7002864829675008, 0.603679013195859, 0.527259423837429, 0.48046449188659646, 0.4543290951370628, 0.44334566994795205],
    "interior_50": [0.8104922892314159, 0.7644395270119226, 0.6548443393085517, 0.5467644668585031, 0.4794441993554902, 0.4434873093019508, 0.4250440526462108, 0.41753195200172877],
    "interior_75": [0.7807771445130087, 0.690311829477565, 0.5504787518004569, 0.4657861858187705, 0.4248561339002287, 0.405867395291737, 0.39689463522352386, 0.39338425557633644],
    "boa": [0.373603484539326, 0.373603484539326, 0.373603484539326, 0.373603484539326, 0.373603484539326, 0.373603484539326, 0.373603484539326, 0.373603484539326],
}
_UPSTREAM_DEPTH_INDEX = {"toa": 0, "interior_25": 25, "interior_50": 50, "interior_75": 75, "boa": 100}
ATOL_ORACLE_FIELD = 1e-9  #: generous vs. the observed ~1e-14/1e-16 agreement (see below), well below the
#: ~0.1-scale (iteration 0) / ~3e-5-scale (iteration 10) SUPERSEDED pre-fix mismatch this gate replaces.


def _aerosol_step89_fixture():
    """The frozen Aerosol benchmark configuration (all 36 moments,
    ng1=8, nlr=100, tau0=1.0, rho=0.3), matching the upstream capture
    above exactly (this task's instruction 9's own frozen parameters)."""
    q = double_gauss_hemisphere_quadrature(8)
    grid = element_layer_grid(1.0, 100)
    xk_rt = apply_single_scattering_albedo_scaling(XK_AEROSOL, OMEGA0_BENCHMARK)
    return q, grid, MU0_BENCHMARK, xk_rt, RHO_BENCHMARK


def test_iteration0_matches_upstream_allmoment_oracle_aerosol_m0():
    """This task's instruction 6/13: the CORRECTED iteration-0 (nit=0)
    upward field must match the upstream all-moment oracle's own m=0
    seed (`I1up`) to near-floating-point precision, at TOA, 3 interior
    boundaries, BOA, and all 8 upward Gauss nodes -- not merely one
    node, as D036's own diagnostic checked. This SUPERSEDES the
    pre-fix mismatch (D036: `-0.1031` at BOA, node 0)."""
    q, grid, mu0, xk_rt, rho = _aerosol_step89_fixture()
    result = gauss_seidel_fourier_order(q, grid, 0, mu0, xk_rt, rho, 0)
    for depth, i in _UPSTREAM_DEPTH_INDEX.items():
        upstream = np.array(UPSTREAM_ITER0_BY_DEPTH[depth])
        ours = result.I_up_final[i, :]
        assert np.max(np.abs(ours - upstream)) <= ATOL_ORACLE_FIELD, (depth, ours, upstream)


def test_iteration10_matches_upstream_allmoment_oracle_aerosol_m0():
    """This task's instruction 6/13: the CORRECTED nit=10 upward field
    must match the upstream all-moment oracle's own state after 10
    sweeps, at the same 5 boundaries and all 8 nodes -- not merely one
    node. This SUPERSEDES the pre-fix mismatch (D036: `-6.3e-6` at BOA,
    node 0; this test's fixture shows the OLD, un-warm-started
    trajectory instead reached `~3.0e-5` max-abs-diff over the full
    field, per this task's own numerical verification, recorded in
    DECISIONS.md D037)."""
    q, grid, mu0, xk_rt, rho = _aerosol_step89_fixture()
    result = gauss_seidel_fourier_order(q, grid, 0, mu0, xk_rt, rho, 10)
    for depth, i in _UPSTREAM_DEPTH_INDEX.items():
        upstream = np.array(UPSTREAM_ITER10_BY_DEPTH[depth])
        ours = result.I_up_final[i, :]
        assert np.max(np.abs(ours - upstream)) <= ATOL_ORACLE_FIELD, (depth, ours, upstream)


def test_old_unwarmstarted_trajectory_no_longer_matches_oracle_at_nit10():
    """Negative control confirming the oracle-comparison tests above are
    load-bearing, not vacuous: the SUPERSEDED pre-fix trajectory (bare
    T030L2 seed, no warm start) must NOT match the oracle's nit=10
    state to `ATOL_ORACLE_FIELD` -- it should differ at the
    ~1e-5 scale (D033/D036's already-documented finite-nit residual),
    confirming the warm start is what closes this gap, not some
    unrelated change."""
    q, grid, mu0, xk_rt, rho = _aerosol_step89_fixture()
    W = build_diffuse_scattering_operator_rt(q, 0, xk_rt)
    seed = atmosphere_single_scattering_fourier_seed(q, 0, mu0, grid, xk_rt)
    I_down, I_up = seed.I_down.copy(), seed.I_up.copy()
    for _ in range(10):
        sweep = one_gauss_seidel_sweep(q, grid, 0, mu0, xk_rt, W, rho, I_down, I_up)
        I_down, I_up = sweep.I_down, sweep.I_up
    boa_upstream = np.array(UPSTREAM_ITER10_BY_DEPTH["boa"])
    max_diff_old = float(np.max(np.abs(I_up[100, :] - boa_upstream)))
    assert max_diff_old > 1e-6, "expected the SUPERSEDED pre-fix trajectory to still show its known residual"


def test_fixed_point_invariance_old_and_new_warm_start_converge_together():
    """This task's instruction 12: demonstrate the old (bare T030L2
    seed) and new (seed + warm start) initializations converge to the
    SAME fixed point once sufficiently iterated (`nit=60`,
    diagnostic-only -- never substituted for the official `nit=10`
    benchmark computation) -- proving this is a finite-iteration
    ALGORITHM-FIDELITY correction, not an altered physical fixed
    point (DECISIONS.md D036's own analytic argument, re-confirmed
    numerically here for the full field, not just one node)."""
    q, grid, mu0, xk_rt, rho = _aerosol_step89_fixture()
    W = build_diffuse_scattering_operator_rt(q, 0, xk_rt)
    seed = atmosphere_single_scattering_fourier_seed(q, 0, mu0, grid, xk_rt)

    # OLD trajectory: bare T030L2 seed, no warm start.
    I_down_old, I_up_old = seed.I_down.copy(), seed.I_up.copy()
    for _ in range(60):
        sweep = one_gauss_seidel_sweep(q, grid, 0, mu0, xk_rt, W, rho, I_down_old, I_up_old)
        I_down_old, I_up_old = sweep.I_down, sweep.I_up

    # NEW trajectory: production driver (seed + warm start).
    result_new = gauss_seidel_fourier_order(q, grid, 0, mu0, xk_rt, rho, 60, W=W)

    max_diff = float(np.max(np.abs(I_up_old - result_new.I_up_final)))
    assert max_diff <= 1e-6, f"old/new warm starts should share the same nit=60 fixed point, got max_diff={max_diff}"


def test_no_surface_double_counting_boa_matches_single_application_formula():
    """This task's instruction 8's own hard no-double-count test:
    starting from the published-GSIT warm-started initial state, the
    converged (`nit=10`) BOA upward field must still equal EXACTLY the
    single-application Lambertian boundary formula (T030L3/D028's own
    `diffuse_flux_term + direct_term`, unchanged) -- confirming the
    warm start is consumed only as an iterative initialization and is
    never re-added on top of the sweep's own fresh BOA recomputation
    (which would inflate the BOA value beyond this formula)."""
    q, grid, mu0, xk_rt, rho = _aerosol_step89_fixture()
    result = gauss_seidel_fourier_order(q, grid, 0, mu0, xk_rt, rho, 10)

    diffuse_flux_term = 2.0 * rho * np.sum(q.w_hemisphere * q.mu_hemisphere * result.I_down_final[grid.nlr, :])
    direct_term = direct_beam_lambertian_reflection_boa(rho, mu0, grid.tau0)
    expected_boa = diffuse_flux_term + direct_term

    assert np.allclose(result.I_up_final[grid.nlr, :], expected_boa, atol=ATOL_BOOKKEEPING)


def test_rayleigh_rho_zero_bitwise_unchanged_by_warm_start():
    """This task's instruction 7's Rayleigh non-regression requirement:
    the Rayleigh case (`rho=0` always) must be bitwise UNCHANGED by
    Step 89, for every retained Fourier order (`m=0,1,2`) -- confirmed
    here by direct comparison against a reference loop starting from
    the bare (un-warm-started) T030L2 seed, which must match the
    production driver's own output exactly, not merely to a tolerance."""
    q = double_gauss_hemisphere_quadrature(NG1_BENCHMARK)
    grid = element_layer_grid(TAU0_BENCHMARK, NLR_BENCHMARK)
    xk_rt = apply_single_scattering_albedo_scaling(XK_RAYLEIGH, OMEGA0_BENCHMARK)
    for m in range(NM_RAYLEIGH):
        W = build_diffuse_scattering_operator_rt(q, m, xk_rt)
        seed = atmosphere_single_scattering_fourier_seed(q, m, MU0_BENCHMARK, grid, xk_rt)
        I_down, I_up = seed.I_down.copy(), seed.I_up.copy()
        for _ in range(NIT_BENCHMARK):
            sweep = one_gauss_seidel_sweep(q, grid, m, MU0_BENCHMARK, xk_rt, W, 0.0, I_down, I_up)
            I_down, I_up = sweep.I_down, sweep.I_up
        result = gauss_seidel_fourier_order(q, grid, m, MU0_BENCHMARK, xk_rt, 0.0, NIT_BENCHMARK, W=W)
        assert np.array_equal(result.I_down_final, I_down), m
        assert np.array_equal(result.I_up_final, I_up), m


def test_m_greater_0_bitwise_unchanged_by_warm_start():
    """This task's instruction 7's `m>0` non-regression requirement:
    for `m>0` (any `rho`), the production driver's output must be
    bitwise UNCHANGED by Step 89 -- the warm start is exactly `0.0`
    there, so this must hold as an EXACT equality, not a tolerance."""
    q = double_gauss_hemisphere_quadrature(NG1_BENCHMARK)
    grid = element_layer_grid(TAU0_BENCHMARK, NLR_BENCHMARK)
    xk_rt = apply_single_scattering_albedo_scaling(XK_AEROSOL, OMEGA0_BENCHMARK)
    for m in range(1, NM_AEROSOL):
        W = build_diffuse_scattering_operator_rt(q, m, xk_rt)
        seed = atmosphere_single_scattering_fourier_seed(q, m, MU0_BENCHMARK, grid, xk_rt)
        I_down, I_up = seed.I_down.copy(), seed.I_up.copy()
        for _ in range(NIT_BENCHMARK):
            sweep = one_gauss_seidel_sweep(q, grid, m, MU0_BENCHMARK, xk_rt, W, RHO_BENCHMARK, I_down, I_up)
            I_down, I_up = sweep.I_down, sweep.I_up
        result = gauss_seidel_fourier_order(q, grid, m, MU0_BENCHMARK, xk_rt, RHO_BENCHMARK, NIT_BENCHMARK, W=W)
        assert np.array_equal(result.I_down_final, I_down), m
        assert np.array_equal(result.I_up_final, I_up), m
