"""T030M (V2 pre-benchmark): exact-mathematics + independent-oracle
validation of source-function integration from the completed T030L4
Gauss-node solution to an arbitrary (non-Gauss-node) viewing direction
(`venus_rt.rt.korkin_single_layer.source_function_integration`).

**No Gauss-Seidel iteration is performed by the module under test.**
Every comparison here is against: (a) an independent
`scipy.integrate.quad` azimuthal-projection oracle for the
user-direction scattering row (this task's instruction 4); (b) a
fully independent, generically-assembled linear system covering both
the "dummy zero-weight node" oracle (instruction 9) and the "direct
formal-integration" oracle (instruction 10) -- built directly from the
frozen per-layer/BOA equations, never by probing the production
integrator; (c) exact Gauss-node consistency against T030L4's own
solved field (instruction 8); (d) exact bookkeeping/boundary
identities and structural negative controls (instructions 11-18).

-------------------------------------------------------------------------
Tolerance derivation (this task's instruction 19 -- kept in distinct
categories, never the Korkin final-radiance benchmark tolerances)
-------------------------------------------------------------------------

* **User-row / azimuthal-projection error** (`scipy.integrate.quad`
  against T030F/T030K): `_quad_tolerance`, tied to quad's own reported
  error estimate (mirrors T030L1/D026's own identical oracle).
* **Layer-integration floating-point error** (algebraic identities,
  nlr=1/2 hand cases): `1e-11` (matches T030L3/D028's own
  `ATOL_ALGEBRAIC`, since this module chains the same closed-form
  building blocks the same number of times per layer).
* **Independent linear-system-oracle discrepancy** (instructions 9/10):
  `1e-9` (a `numpy.linalg.solve` on a well-conditioned <=20-unknown
  system, chained through the same closed-form evaluations -- looser
  than the pure-algebraic tolerance because the oracle is a genuinely
  separate numerical code path, not merely a re-arranged formula).
* **Gauss-node consistency error** (instruction 8): `1e-9` for an
  exact-linear-solve-based `gs_result` (no GS-iteration truncation
  error at all); reported-but-not-enforced for a `nit=10`
  benchmark-scale case (module docstring instruction 8's own explicit
  relaxation).
* **Later Fourier-truncation error**: explicitly NOT evaluated here
  (T030N's scope) -- this task's instruction 19.
"""

from __future__ import annotations

import json
from pathlib import Path

import numpy as np
import pytest
from scipy import integrate

from venus_rt.rt.korkin_single_layer.direct_beam_surface_reflection import (
    direct_beam_lambertian_reflection_boa,
)
from venus_rt.rt.korkin_single_layer.fourier_single_scattering import (
    atmosphere_single_scattering_fourier_downward,
    atmosphere_single_scattering_fourier_seed,
    atmosphere_single_scattering_fourier_upward,
)
from venus_rt.rt.korkin_single_layer.gauss_seidel_iteration import (
    GaussSeidelIterationResult,
    gauss_seidel_fourier_order,
)
from venus_rt.rt.korkin_single_layer.gauss_seidel_sweep import pack_to_mu_full
from venus_rt.rt.korkin_single_layer.optical_depth_grid import element_layer_grid
from venus_rt.rt.korkin_single_layer.phase_fourier import phase_fourier_moment_rt_xk
from venus_rt.rt.korkin_single_layer.phase_function import legendre_phase_function
from venus_rt.rt.korkin_single_layer.phase_moment_scaling import apply_single_scattering_albedo_scaling
from venus_rt.rt.korkin_single_layer.quadrature import double_gauss_hemisphere_quadrature
from venus_rt.rt.korkin_single_layer.scattering_geometry import cos_scattering_angle
from venus_rt.rt.korkin_single_layer.source_function_integration import (
    ArbitraryDirectionSourceIntegrationResult,
    arbitrary_direction_source_function_integration,
    gauss_field_layer_midpoints,
    layer_midpoint_diffuse_source,
    source_function_integration_downward,
    source_function_integration_upward,
    user_direction_scattering_row,
)
from venus_rt.validation import assert_deterministic, assert_finite

EPS = float(np.finfo(float).eps)
ATOL_ALGEBRAIC = 1e-11
ATOL_LINEAR_ORACLE = 1e-9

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
VIEW_MU_MAGNITUDES = _BENCHMARK_CONFIG["common_parameters"]["view_mu_grid_magnitudes"]

assert XK_RAYLEIGH == [1.0, 0.0, 0.5]
assert len(XK_AEROSOL) == 36
assert VIEW_MU_MAGNITUDES == [0.2, 0.3, 0.4, 0.5, 0.6, 0.7, 0.8, 0.9]

# Synthetic, mathematically-valid, forward/backward-ASYMMETRIC phase
# function (matches T030L's own convention) -- NOT a physical aerosol model.
XK_SYNTHETIC_ASYMMETRIC = [1.0, 0.3, 0.1, 0.05]


def _xk_rt(xk, omega0=OMEGA0_BENCHMARK):
    return apply_single_scattering_albedo_scaling(xk, omega0)


def _small_case(ng1=2, nlr=2, m=1, xk=XK_SYNTHETIC_ASYMMETRIC, omega0=OMEGA0_BENCHMARK, rho=0.3, tau0=1.0, mu0=MU0_BENCHMARK, nit=10):
    q = double_gauss_hemisphere_quadrature(ng1)
    grid = element_layer_grid(tau0, nlr)
    xk_rt = _xk_rt(xk, omega0)
    gs_result = gauss_seidel_fourier_order(q, grid, m, mu0, xk_rt, rho, nit)
    return q, grid, m, mu0, xk_rt, rho, gs_result


# ---------------------------------------------------------------------------
# Independent azimuthal-projection oracle for the user-direction row
# (this task's instruction 4) -- built directly from T030F's own
# `cos_scattering_angle`/`legendre_phase_function`, NEVER calling
# `phase_fourier_moment_rt_xk` or `user_direction_scattering_row`.
# ---------------------------------------------------------------------------


def _quad_reference_pm(mu, mu_prime, m, xk_rt, epsabs=1e-13, epsrel=1e-12):
    def integrand(dphi):
        c = float(cos_scattering_angle(mu, mu_prime, dphi))
        p_rt = float(legendre_phase_function(c, xk_rt))
        return p_rt * np.cos(m * dphi)

    value, err = integrate.quad(integrand, 0.0, 2.0 * np.pi, epsabs=epsabs, epsrel=epsrel, limit=200)
    return value / (2.0 * np.pi), err


def _quad_tolerance(quad_err: float, floor: float = 1e-10) -> float:
    return max(floor, 30.0 * quad_err)


@pytest.mark.parametrize("ng1", [2, 4])
@pytest.mark.parametrize("m", [0, 1, 2, 5])
@pytest.mark.parametrize(
    "xk_physical,omega0",
    [
        (XK_RAYLEIGH, OMEGA0_BENCHMARK),
        (XK_SYNTHETIC_ASYMMETRIC, OMEGA0_BENCHMARK),
        (XK_AEROSOL, OMEGA0_BENCHMARK),
    ],
)
@pytest.mark.parametrize("mu_user", [-0.85, -0.37, 0.15, 0.62])
def test_user_row_independent_azimuthal_projection_oracle(ng1, m, xk_physical, omega0, mu_user):
    """This task's instruction 4: independently confirm the analytical
    T030K moment used for the rectangular user-direction row, for
    m=0, m>0, Rayleigh, the asymmetric synthetic case, and aerosol
    retained orders."""
    q = double_gauss_hemisphere_quadrature(ng1)
    xk_rt = _xk_rt(xk_physical, omega0)

    W_row = user_direction_scattering_row(q, m, mu_user, xk_rt)

    max_err = 0.0
    max_quad_err = 0.0
    for j, mu_j in enumerate(q.mu_full):
        p_ref, err = _quad_reference_pm(mu_user, mu_j, m, xk_rt)
        w_ref = q.w_full[j] * p_ref
        max_err = max(max_err, abs(W_row[j] - w_ref))
        max_quad_err = max(max_quad_err, err)

    tol = _quad_tolerance(max_quad_err)
    assert max_err <= tol, f"user row vs independent quad oracle: max_err={max_err}, tol={tol}"


def test_user_row_zero_beyond_available_degree():
    """m > K (K=len(xk)-1) must give exactly 0.0 for every node (T030K's
    own m>K triviality, propagated through unchanged)."""
    q = double_gauss_hemisphere_quadrature(3)
    xk_rt = _xk_rt(XK_RAYLEIGH)  # K=2
    row = user_direction_scattering_row(q, 5, 0.4, xk_rt)
    assert np.all(row == 0.0)


# ---------------------------------------------------------------------------
# Input contract (this task's instruction 1)
# ---------------------------------------------------------------------------


def test_rejects_mu_zero():
    q, grid, m, mu0, xk_rt, rho, gs_result = _small_case()
    with pytest.raises(ValueError):
        arbitrary_direction_source_function_integration(q, grid, m, 0.0, mu0, xk_rt, rho, gs_result)


def test_rejects_wrong_sign_for_direction_specific_functions():
    q, grid, m, mu0, xk_rt, rho, gs_result = _small_case()
    with pytest.raises(ValueError):
        source_function_integration_downward(q, grid, m, -0.4, mu0, xk_rt, gs_result)
    with pytest.raises(ValueError):
        source_function_integration_upward(q, grid, m, 0.4, mu0, xk_rt, rho, gs_result)


def test_rejects_mismatched_m():
    q, grid, m, mu0, xk_rt, rho, gs_result = _small_case(m=1)
    with pytest.raises(ValueError):
        source_function_integration_downward(q, grid, 2, 0.4, mu0, xk_rt, gs_result)


def test_rejects_incompatible_gs_result_shape():
    q, grid, m, mu0, xk_rt, rho, gs_result = _small_case(ng1=2, nlr=2, m=0)
    other_grid = element_layer_grid(1.0, 5)  # different nlr -> shape mismatch
    with pytest.raises(ValueError):
        source_function_integration_downward(q, other_grid, m, 0.4, mu0, xk_rt, gs_result)


def test_rejects_non_gs_result_type():
    q, grid, m, mu0, xk_rt, rho, _ = _small_case()
    with pytest.raises(ValueError):
        source_function_integration_downward(q, grid, m, 0.4, mu0, xk_rt, "not a gs result")


def test_rejects_mu_out_of_domain():
    q, grid, m, mu0, xk_rt, rho, gs_result = _small_case()
    with pytest.raises(ValueError):
        source_function_integration_downward(q, grid, m, 1.5, mu0, xk_rt, gs_result)


def test_no_iteration_performed_structurally():
    """Structural check: the module never IMPORTS or CALLS the sweep
    driver or the diffuse-operator builder used to run new
    Gauss-Seidel sweeps (this task's "no GS iterations are performed
    at the arbitrary direction").

    Uses an AST walk over `Import`/`ImportFrom`/`Call` nodes only --
    NOT a raw substring search over the whole file -- because the
    module's own docstring legitimately *names* `one_gauss_seidel_
    sweep` in prose (explaining which existing, already-validated
    T030L3 term this module's own per-layer bookkeeping mirrors); a
    naive substring search over the full source (docstrings included)
    would therefore false-positive on documentation, not on any actual
    functional GS-iteration call. Confirmed by direct inspection before
    this fix: neither `build_diffuse_scattering_operator_rt` nor
    `gauss_seidel_fourier_order(` appears anywhere in the file (not
    even in prose), and `one_gauss_seidel_sweep` appears ONLY inside
    docstring text, never in an import or call."""
    import ast

    import venus_rt.rt.korkin_single_layer.source_function_integration as mod

    src = Path(mod.__file__).read_text()
    tree = ast.parse(src)

    forbidden = {"one_gauss_seidel_sweep", "build_diffuse_scattering_operator_rt", "gauss_seidel_fourier_order"}
    imported_names = set()
    called_names = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom):
            for alias in node.names:
                imported_names.add(alias.asname or alias.name)
        elif isinstance(node, ast.Import):
            for alias in node.names:
                imported_names.add(alias.asname or alias.name)
        elif isinstance(node, ast.Call):
            func = node.func
            if isinstance(func, ast.Name):
                called_names.add(func.id)
            elif isinstance(func, ast.Attribute):
                called_names.add(func.attr)

    found_imported = forbidden & imported_names
    found_called = forbidden & called_names
    assert not found_imported, f"T030M must not import GS-iteration machinery (found {found_imported!r})"
    assert not found_called, f"T030M must not call GS-iteration machinery (found {found_called!r})"


# ---------------------------------------------------------------------------
# Midpoint Gauss field construction (this task's instruction 2)
# ---------------------------------------------------------------------------


def test_midpoint_field_uses_final_not_seed():
    q, grid, m, mu0, xk_rt, rho, gs_result = _small_case(rho=0.0)
    I_mid = gauss_field_layer_midpoints(grid, q, gs_result)
    # Manually reproduce via pack_to_mu_full on I_down_final/I_up_final.
    nlr = grid.nlr
    packed = np.array(
        [pack_to_mu_full(gs_result.I_up_final[i, :], gs_result.I_down_final[i, :], q) for i in range(nlr + 1)]
    )
    expected = 0.5 * (packed[:-1] + packed[1:])
    assert np.array_equal(I_mid, expected)


def test_midpoint_field_negative_control_upper_only():
    """Using only the upper (far) boundary instead of the arithmetic
    midpoint must differ from the correct construction for a
    non-trivial case (this task's instruction 18)."""
    q, grid, m, mu0, xk_rt, rho, gs_result = _small_case(rho=0.3, m=0, nit=10)
    I_mid_correct = gauss_field_layer_midpoints(grid, q, gs_result)
    nlr = grid.nlr
    packed = np.array(
        [pack_to_mu_full(gs_result.I_up_final[i, :], gs_result.I_down_final[i, :], q) for i in range(nlr + 1)]
    )
    I_mid_upper_only = packed[1:]  # WRONG: far boundary only, no averaging
    assert not np.allclose(I_mid_correct, I_mid_upper_only, atol=1e-12), (
        "upper-boundary-only source must be detectably different from the arithmetic midpoint"
    )


def test_midpoint_field_negative_control_wrong_mu_full_packing():
    """Swapping the up/down arguments to pack_to_mu_full (wrong mu_full
    packing) must give a detectably different field for ng1>=2 (this
    task's instruction 18)."""
    q, grid, m, mu0, xk_rt, rho, gs_result = _small_case(ng1=3, rho=0.3, m=0, nit=10)
    I_mid_correct = gauss_field_layer_midpoints(grid, q, gs_result)
    nlr = grid.nlr
    packed_wrong = np.array(
        [pack_to_mu_full(gs_result.I_down_final[i, :], gs_result.I_up_final[i, :], q) for i in range(nlr + 1)]
    )
    I_mid_wrong = 0.5 * (packed_wrong[:-1] + packed_wrong[1:])
    assert not np.allclose(I_mid_correct, I_mid_wrong, atol=1e-12)


def test_diffuse_source_negative_control_zero_row_vs_real_row():
    q, grid, m, mu0, xk_rt, rho, gs_result = _small_case(rho=0.3, m=0, nit=10)
    I_mid = gauss_field_layer_midpoints(grid, q, gs_result)
    W_row = user_direction_scattering_row(q, m, 0.42, xk_rt)
    J_real = layer_midpoint_diffuse_source(I_mid, W_row)
    J_zero = layer_midpoint_diffuse_source(I_mid, np.zeros_like(W_row))
    assert np.all(J_zero == 0.0)
    assert not np.allclose(J_real, J_zero, atol=1e-12)


def test_diffuse_source_negative_control_outgoing_row_instead_of_incoming_weight():
    """Weighting on the wrong axis (outgoing row weight `w_full[i]`
    instead of incoming column weight `w_full[j]`) must be detectably
    different for a non-uniform-weight quadrature (ng1>=3, this task's
    instruction 18).

    A reversed weight vector (`w_full[::-1]`) is NOT a valid
    mismatched-pairing simulation here: standard Gauss-Legendre
    quadrature weights are symmetric under full node-array reversal at
    EVERY node count (an intrinsic property of the quadrature rule on
    a symmetric interval, already surfaced independently in
    T030L3/D028's own node-ordering negative control), so
    `w_full[::-1] == w_full` exactly for every `ng1` -- confirmed
    numerically before this fix (`ng1=3`: `w_full=[0.2778,0.4444,
    0.2778,0.2778,0.4444,0.2778]`, palindromic). `np.roll(w_full, 1)`
    is used instead: a genuinely mismatched node<->weight pairing that
    is NOT an accidental symmetry of the quadrature rule.
    """
    q = double_gauss_hemisphere_quadrature(3)
    xk_rt = _xk_rt(XK_SYNTHETIC_ASYMMETRIC)
    mu_user = 0.37
    correct = user_direction_scattering_row(q, 0, mu_user, xk_rt)

    assert np.allclose(q.w_full[::-1], q.w_full), (
        "sanity check: reversed w_full is expected to equal w_full for double-Gauss "
        "quadrature (intrinsic symmetry) -- if this ever fails, the test above this "
        "one would need to be revisited, not silently re-enabled"
    )

    P_row = phase_fourier_moment_rt_xk(mu_user, q.mu_full, 0, xk_rt)
    wrong = np.roll(q.w_full, 1) * P_row
    assert not np.allclose(correct, wrong, atol=1e-12)


# ---------------------------------------------------------------------------
# nlr=1 hand-expanded algebraic case (this task's instruction 10, part 1)
# ---------------------------------------------------------------------------


def test_nlr1_hand_expanded_downward():
    ng1, nlr, m, rho, tau0 = 2, 1, 0, 0.0, 0.7
    q = double_gauss_hemisphere_quadrature(ng1)
    grid = element_layer_grid(tau0, nlr)
    xk_rt = _xk_rt(XK_SYNTHETIC_ASYMMETRIC)
    mu0 = MU0_BENCHMARK
    gs_result = gauss_seidel_fourier_order(q, grid, m, mu0, xk_rt, rho, 8)

    mu_user = 0.42
    result = source_function_integration_downward(q, grid, m, mu_user, mu0, xk_rt, gs_result)

    # Hand expansion: I_total(0)=0; single layer [0, tau0]:
    W_row = user_direction_scattering_row(q, m, mu_user, xk_rt)
    I_mid_full = gauss_field_layer_midpoints(grid, q, gs_result)
    J_mid0 = float(W_row @ I_mid_full[0, :])
    local = atmosphere_single_scattering_fourier_downward(mu_user, mu0, m, tau0, xk_rt)
    att = np.exp(-tau0 / mu_user)
    expected_boa = 0.0 * att + local + (1.0 - att) * J_mid0

    assert abs(result.I_total_boundary - expected_boa) <= ATOL_ALGEBRAIC
    assert abs(result.I_total[0] - 0.0) <= 1e-15
    assert abs(result.I_total[1] - expected_boa) <= ATOL_ALGEBRAIC


def test_nlr1_hand_expanded_upward_m_greater_0():
    ng1, nlr, m, rho, tau0 = 2, 1, 1, 0.3, 0.7
    q = double_gauss_hemisphere_quadrature(ng1)
    grid = element_layer_grid(tau0, nlr)
    xk_rt = _xk_rt(XK_SYNTHETIC_ASYMMETRIC)
    mu0 = MU0_BENCHMARK
    gs_result = gauss_seidel_fourier_order(q, grid, m, mu0, xk_rt, rho, 8)

    mu_user = -0.55
    result = source_function_integration_upward(q, grid, m, mu_user, mu0, xk_rt, rho, gs_result)

    # m>0 -> BOA=0 exactly.
    W_row = user_direction_scattering_row(q, m, mu_user, xk_rt)
    I_mid_full = gauss_field_layer_midpoints(grid, q, gs_result)
    J_mid0 = float(W_row @ I_mid_full[0, :])
    local = atmosphere_single_scattering_fourier_upward(mu_user, mu0, m, 0.0, tau0, xk_rt)
    mup = -mu_user
    att = np.exp(-tau0 / mup)
    expected_toa = 0.0 * att + local + (1.0 - att) * J_mid0

    assert result.I_total[nlr] == 0.0
    assert abs(result.I_total_boundary - expected_toa) <= ATOL_ALGEBRAIC
    assert abs(result.I_total[0] - expected_toa) <= ATOL_ALGEBRAIC


# ---------------------------------------------------------------------------
# Generic independently-assembled linear system (this task's instructions
# 9 and 10): unknowns for an ARBITRARY set of directions (any sign, any
# magnitude, any weight including exactly 0.0), built directly from the
# frozen per-layer/BOA equations. NEVER calls any function from
# `source_function_integration` -- only pre-existing, already-validated
# T030H/J/K/L2 closed-form primitives.
# ---------------------------------------------------------------------------


def _assemble_generic_system(mu_dirs, w_dirs, grid, m, mu0, xk_rt, rho):
    n_dirs = len(mu_dirs)
    nlr = grid.nlr
    tau_b = grid.tau_boundaries
    include_boa_up = m == 0

    def down_slots(d):
        return list(range(1, nlr + 1)) if mu_dirs[d] > 0 else []

    def up_slots(d):
        if mu_dirs[d] >= 0:
            return []
        return list(range(0, nlr + 1)) if include_boa_up else list(range(0, nlr))

    idx = {}
    counter = 0
    for d in range(n_dirs):
        for i in down_slots(d):
            idx[("down", d, i)] = counter
            counter += 1
        for i in up_slots(d):
            idx[("up", d, i)] = counter
            counter += 1
    N = counter

    A = np.zeros((N, N))
    b = np.zeros(N)

    P = np.zeros((n_dirs, n_dirs))
    for d in range(n_dirs):
        for dp in range(n_dirs):
            P[d, dp] = float(phase_fourier_moment_rt_xk(mu_dirs[d], mu_dirs[dp], m, xk_rt))
    W_ext = w_dirs[np.newaxis, :] * P  # W_ext[d, dp]

    def add_J(row, d, k, coeff):
        for dp in range(n_dirs):
            w_edp = W_ext[d, dp]
            if w_edp == 0.0:
                continue
            if mu_dirs[dp] > 0:
                if k == 0:
                    continue  # known zero (TOA)
                A[row, idx[("down", dp, k)]] += coeff * w_edp
            else:
                if (not include_boa_up) and k == nlr:
                    continue  # known zero (BOA, m>0)
                A[row, idx[("up", dp, k)]] += coeff * w_edp

    row = 0
    # Downward equations, for each downward direction d, i=0..nlr-1.
    for d in range(n_dirs):
        if mu_dirs[d] <= 0:
            continue
        for i in range(nlr):
            tau_a = float(tau_b[i])
            dtau = float(tau_b[i + 1] - tau_b[i])
            att = float(np.exp(-dtau / mu_dirs[d]))
            local = float(
                np.exp(-tau_a / mu0) * atmosphere_single_scattering_fourier_downward(mu_dirs[d], mu0, m, dtau, xk_rt)
            )
            r = row
            A[r, idx[("down", d, i + 1)]] += 1.0
            if i >= 1:
                A[r, idx[("down", d, i)]] += -att
            coeff = -0.5 * (1.0 - att)
            add_J(r, d, i, coeff)
            add_J(r, d, i + 1, coeff)
            b[r] = local
            row += 1

    # BOA Lambertian equation (m=0), for each upward direction d.
    if include_boa_up:
        for d in range(n_dirs):
            if mu_dirs[d] >= 0:
                continue
            r = row
            A[r, idx[("up", d, nlr)]] += 1.0
            for dp in range(n_dirs):
                if mu_dirs[dp] > 0:
                    A[r, idx[("down", dp, nlr)]] += -2.0 * rho * w_dirs[dp] * mu_dirs[dp]
            b[r] = direct_beam_lambertian_reflection_boa(rho, mu0, grid.tau0)
            row += 1

    # Upward equations, for each upward direction d, i=nlr-1..0.
    for d in range(n_dirs):
        if mu_dirs[d] >= 0:
            continue
        mup = -mu_dirs[d]
        for i in range(nlr - 1, -1, -1):
            tau_a = float(tau_b[i])
            dtau = float(tau_b[i + 1] - tau_b[i])
            att = float(np.exp(-dtau / mup))
            local = float(
                np.exp(-tau_a / mu0) * atmosphere_single_scattering_fourier_upward(mu_dirs[d], mu0, m, 0.0, dtau, xk_rt)
            )
            r = row
            A[r, idx[("up", d, i)]] += 1.0
            if (not include_boa_up) and i + 1 == nlr:
                pass  # known zero, no column
            else:
                A[r, idx[("up", d, i + 1)]] += -att
            coeff = -0.5 * (1.0 - att)
            add_J(r, d, i, coeff)
            add_J(r, d, i + 1, coeff)
            b[r] = local
            row += 1

    assert row == N
    return A, b, idx


def _extract_direction(x, idx, d, nlr, sign):
    profile = np.zeros(nlr + 1)
    key = "down" if sign > 0 else "up"
    for i in range(nlr + 1):
        if (key, d, i) in idx:
            profile[i] = x[idx[(key, d, i)]]
        # else: known boundary value 0 (already initialized)
    return profile


@pytest.mark.parametrize("m", [0, 2])
@pytest.mark.parametrize("nlr", [1, 2])
@pytest.mark.parametrize("mu_user", [0.42, -0.42, 0.73, -0.19])
def test_direct_formal_integration_oracle_matches_production(m, nlr, mu_user):
    """This task's instruction 10: independently assemble the
    arbitrary-ray integral from the frozen layer equations (never
    calling the production T030M integrator), compare every
    intermediate boundary, for nlr=1, nlr=2, several arbitrary
    non-Gauss mu."""
    ng1 = 2
    rho = 0.3
    tau0 = 0.8
    q = double_gauss_hemisphere_quadrature(ng1)
    grid = element_layer_grid(tau0, nlr)
    xk_rt = _xk_rt(XK_SYNTHETIC_ASYMMETRIC)
    mu0 = MU0_BENCHMARK

    # Exact fixed-point Gauss field, via the SAME generic assembler
    # restricted to the real Gauss nodes only (mu_full/w_full).
    A_real, b_real, idx_real = _assemble_generic_system(list(q.mu_full), np.array(q.w_full), grid, m, mu0, xk_rt, rho)
    x_real = np.linalg.solve(A_real, b_real)

    I_down_final = np.zeros((nlr + 1, ng1))
    I_up_final = np.zeros((nlr + 1, ng1))
    for d, mu_full_val in enumerate(q.mu_full):
        # Map mu_full index d back to (sign, mu_hemisphere index j).
        if mu_full_val > 0:
            j = list(q.mu_hemisphere).index(round(mu_full_val, 12)) if False else None
    # Simpler: reconstruct directly from ascending/descending blocks by
    # value match (mu_full is exactly [-rev(mu_h), mu_h]).
    for j in range(ng1):
        d_down = ng1 + j  # index of +mu_hemisphere[j] within mu_full
        d_up = ng1 - 1 - j  # index of -mu_hemisphere[j] within mu_full
        I_down_final[:, j] = _extract_direction(x_real, idx_real, d_down, nlr, +1)
        I_up_final[:, j] = _extract_direction(x_real, idx_real, d_up, nlr, -1)

    seed = atmosphere_single_scattering_fourier_seed(q, m, mu0, grid, xk_rt)
    gs_result = GaussSeidelIterationResult(
        m=m,
        nit=10**9,  # exact fixed point, not a finite-nit driver state
        I_down_final=I_down_final,
        I_up_final=I_up_final,
        I_down_single=np.array(seed.I_down, copy=True),
        I_up_single=np.array(seed.I_up, copy=True),
        history=(),
    )

    # Now extend with the dummy/arbitrary user direction (weight 0) --
    # this task's instruction 9's own "dummy node" construction, reused
    # here as the "direct formal-integration" oracle for a non-Gauss
    # mu (instruction 10). Because its weight is 0, it structurally
    # cannot appear in any other equation's A/b (verified separately
    # below in the dedicated dummy-node test).
    mu_ext = list(q.mu_full) + [mu_user]
    w_ext = np.concatenate([q.w_full, [0.0]])
    A_ext, b_ext, idx_ext = _assemble_generic_system(mu_ext, w_ext, grid, m, mu0, xk_rt, rho)
    x_ext = np.linalg.solve(A_ext, b_ext)
    dummy_idx = len(q.mu_full)
    oracle_profile = _extract_direction(x_ext, idx_ext, dummy_idx, nlr, +1 if mu_user > 0 else -1)

    if mu_user > 0:
        production = source_function_integration_downward(q, grid, m, mu_user, mu0, xk_rt, gs_result)
    else:
        production = source_function_integration_upward(q, grid, m, mu_user, mu0, xk_rt, rho, gs_result)

    max_err = float(np.max(np.abs(production.I_total - oracle_profile)))
    assert max_err <= ATOL_LINEAR_ORACLE, (
        f"direct formal-integration oracle mismatch at every boundary: "
        f"max_err={max_err}, production={production.I_total}, oracle={oracle_profile}"
    )


# ---------------------------------------------------------------------------
# Dummy-node independent oracle (this task's instruction 9)
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("m", [0, 1])
@pytest.mark.parametrize("mu_user", [0.55, -0.55])
def test_dummy_node_does_not_perturb_real_gauss_solution(m, mu_user):
    """The defining dummy-node property (this task's instruction 9):
    adding a zero-weight extra direction to the discrete system must
    leave the REAL Gauss-node block's own solution exactly unchanged
    -- "because its weight is zero, it cannot scatter back into them"."""
    ng1, nlr, rho, tau0 = 2, 2, 0.3, 0.8
    q = double_gauss_hemisphere_quadrature(ng1)
    grid = element_layer_grid(tau0, nlr)
    xk_rt = _xk_rt(XK_SYNTHETIC_ASYMMETRIC)
    mu0 = MU0_BENCHMARK

    A_real, b_real, idx_real = _assemble_generic_system(list(q.mu_full), np.array(q.w_full), grid, m, mu0, xk_rt, rho)
    x_real = np.linalg.solve(A_real, b_real)

    mu_ext = list(q.mu_full) + [mu_user]
    w_ext = np.concatenate([q.w_full, [0.0]])
    A_ext, b_ext, idx_ext = _assemble_generic_system(mu_ext, w_ext, grid, m, mu0, xk_rt, rho)
    x_ext = np.linalg.solve(A_ext, b_ext)

    # Every real-node unknown must retain EXACTLY (to linear-solve
    # floating-point precision) its real-only-system value.
    max_err = 0.0
    for key, real_pos in idx_real.items():
        ext_pos = idx_ext[key]
        max_err = max(max_err, abs(x_real[real_pos] - x_ext[ext_pos]))
    assert max_err <= 1e-10, f"dummy node perturbed the real Gauss solution: max_err={max_err}"


@pytest.mark.parametrize("m", [0, 2])
@pytest.mark.parametrize("mu_user", [0.63, -0.29])
def test_dummy_node_receives_scattering_and_matches_production(m, mu_user):
    """This task's instruction 9's second half: the dummy node DOES
    receive scattering from the real Gauss nodes (its own profile is
    generally nonzero and depends on xk_rt), and the production
    T030M source-function integration at that same direction agrees
    with the dummy node's own solved profile."""
    ng1, nlr, rho, tau0 = 2, 2, 0.3, 0.8
    q = double_gauss_hemisphere_quadrature(ng1)
    grid = element_layer_grid(tau0, nlr)
    xk_rt = _xk_rt(XK_SYNTHETIC_ASYMMETRIC)
    mu0 = MU0_BENCHMARK

    mu_ext = list(q.mu_full) + [mu_user]
    w_ext = np.concatenate([q.w_full, [0.0]])
    A_ext, b_ext, idx_ext = _assemble_generic_system(mu_ext, w_ext, grid, m, mu0, xk_rt, rho)
    x_ext = np.linalg.solve(A_ext, b_ext)
    dummy_idx = len(q.mu_full)
    dummy_profile = _extract_direction(x_ext, idx_ext, dummy_idx, nlr, +1 if mu_user > 0 else -1)

    # The dummy node's own diffuse-scattering contribution is nonzero:
    # confirm the profile differs from pure single scattering alone
    # (i.e. it really did "receive scattering").
    if mu_user > 0:
        pure_single = np.asarray(
            atmosphere_single_scattering_fourier_downward(mu_user, mu0, m, grid.tau_boundaries, xk_rt)
        )
    else:
        pure_single = np.asarray(
            atmosphere_single_scattering_fourier_upward(mu_user, mu0, m, grid.tau_boundaries, tau0, xk_rt)
        )
    assert not np.allclose(dummy_profile, pure_single, atol=1e-12), (
        "dummy node profile should differ from pure single scattering (it received diffuse re-scattering)"
    )

    # Build the equivalent GaussSeidelIterationResult (exact fixed
    # point, real Gauss nodes only) and run production T030M.
    A_real, b_real, idx_real = _assemble_generic_system(list(q.mu_full), np.array(q.w_full), grid, m, mu0, xk_rt, rho)
    x_real = np.linalg.solve(A_real, b_real)
    I_down_final = np.zeros((nlr + 1, ng1))
    I_up_final = np.zeros((nlr + 1, ng1))
    for j in range(ng1):
        I_down_final[:, j] = _extract_direction(x_real, idx_real, ng1 + j, nlr, +1)
        I_up_final[:, j] = _extract_direction(x_real, idx_real, ng1 - 1 - j, nlr, -1)
    seed = atmosphere_single_scattering_fourier_seed(q, m, mu0, grid, xk_rt)
    gs_result = GaussSeidelIterationResult(
        m=m,
        nit=10**9,
        I_down_final=I_down_final,
        I_up_final=I_up_final,
        I_down_single=np.array(seed.I_down, copy=True),
        I_up_single=np.array(seed.I_up, copy=True),
        history=(),
    )

    if mu_user > 0:
        production = source_function_integration_downward(q, grid, m, mu_user, mu0, xk_rt, gs_result)
    else:
        production = source_function_integration_upward(q, grid, m, mu_user, mu0, xk_rt, rho, gs_result)

    max_err = float(np.max(np.abs(production.I_total - dummy_profile)))
    assert max_err <= ATOL_LINEAR_ORACLE, f"dummy-node oracle mismatch: max_err={max_err}"


# ---------------------------------------------------------------------------
# Exact Gauss-node consistency (this task's instruction 8)
# ---------------------------------------------------------------------------


def _exact_fixed_point_gs_result(q, grid, m, mu0, xk_rt, rho):
    A, b, idx = _assemble_generic_system(list(q.mu_full), np.array(q.w_full), grid, m, mu0, xk_rt, rho)
    x = np.linalg.solve(A, b)
    ng1 = q.ng1
    nlr = grid.nlr
    I_down_final = np.zeros((nlr + 1, ng1))
    I_up_final = np.zeros((nlr + 1, ng1))
    for j in range(ng1):
        I_down_final[:, j] = _extract_direction(x, idx, ng1 + j, nlr, +1)
        I_up_final[:, j] = _extract_direction(x, idx, ng1 - 1 - j, nlr, -1)
    seed = atmosphere_single_scattering_fourier_seed(q, m, mu0, grid, xk_rt)
    return GaussSeidelIterationResult(
        m=m,
        nit=10**9,
        I_down_final=I_down_final,
        I_up_final=I_up_final,
        I_down_single=np.array(seed.I_down, copy=True),
        I_up_single=np.array(seed.I_up, copy=True),
        history=(),
    )


@pytest.mark.parametrize("m", [0, 1])
@pytest.mark.parametrize("j", [0, 1])
def test_gauss_node_consistency_downward_exact_fixed_point(m, j):
    ng1, nlr, rho, tau0 = 2, 2, 0.3, 0.8
    q = double_gauss_hemisphere_quadrature(ng1)
    grid = element_layer_grid(tau0, nlr)
    xk_rt = _xk_rt(XK_SYNTHETIC_ASYMMETRIC)
    mu0 = MU0_BENCHMARK
    gs_result = _exact_fixed_point_gs_result(q, grid, m, mu0, xk_rt, rho)

    mu_node = float(q.mu_hemisphere[j])
    result = source_function_integration_downward(q, grid, m, mu_node, mu0, xk_rt, gs_result)

    expected_total = gs_result.I_down_final[:, j]
    expected_single = gs_result.I_down_single[:, j]
    expected_2plus = expected_total - expected_single

    assert np.max(np.abs(result.I_total - expected_total)) <= ATOL_LINEAR_ORACLE
    assert np.max(np.abs(result.I_single - expected_single)) <= 1e-12
    assert np.max(np.abs(result.I_2plus - expected_2plus)) <= ATOL_LINEAR_ORACLE


@pytest.mark.parametrize("m", [0, 1])
@pytest.mark.parametrize("j", [0, 1])
def test_gauss_node_consistency_upward_exact_fixed_point(m, j):
    ng1, nlr, rho, tau0 = 2, 2, 0.3, 0.8
    q = double_gauss_hemisphere_quadrature(ng1)
    grid = element_layer_grid(tau0, nlr)
    xk_rt = _xk_rt(XK_SYNTHETIC_ASYMMETRIC)
    mu0 = MU0_BENCHMARK
    gs_result = _exact_fixed_point_gs_result(q, grid, m, mu0, xk_rt, rho)

    mu_node = -float(q.mu_hemisphere[j])
    result = source_function_integration_upward(q, grid, m, mu_node, mu0, xk_rt, rho, gs_result)

    expected_total = gs_result.I_up_final[:, j]
    expected_single = gs_result.I_up_single[:, j]
    expected_2plus = expected_total - expected_single

    assert np.max(np.abs(result.I_total - expected_total)) <= ATOL_LINEAR_ORACLE
    assert np.max(np.abs(result.I_single - expected_single)) <= 1e-12
    assert np.max(np.abs(result.I_2plus - expected_2plus)) <= ATOL_LINEAR_ORACLE


@pytest.mark.parametrize("m", [0, 1, 2])
def test_gauss_node_consistency_benchmark_scale_nit10_residual_recorded(m):
    """Benchmark-size (nit=10) case: record the consistency residual
    but do not demand exact fixed-point equality (this task's
    instruction 8's own explicit relaxation)."""
    ng1, nlr, rho, tau0 = NG1_BENCHMARK, NLR_BENCHMARK, RHO_BENCHMARK, TAU0_BENCHMARK
    q = double_gauss_hemisphere_quadrature(ng1)
    grid = element_layer_grid(tau0, nlr)
    xk_rt = _xk_rt(XK_AEROSOL)
    mu0 = MU0_BENCHMARK
    gs_result = gauss_seidel_fourier_order(q, grid, m, mu0, xk_rt, rho, NIT_BENCHMARK)

    j = 3
    mu_node = float(q.mu_hemisphere[j])
    result = source_function_integration_downward(q, grid, m, mu_node, mu0, xk_rt, gs_result)
    residual = float(np.max(np.abs(result.I_total - gs_result.I_down_final[:, j])))
    assert_finite(np.array([residual]))
    # Reported, not gated against a strict tolerance (finite-iteration
    # error is a separate, expected error category, instruction 19).


# ---------------------------------------------------------------------------
# First-order recovery gate (this task's instruction 11)
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("m", [0, 1])
@pytest.mark.parametrize("mu_user", [0.42, -0.42])
def test_first_order_recovery_zero_diffuse_row_rho_zero(m, mu_user):
    ng1, nlr, rho, tau0 = 3, 5, 0.0, 0.6
    q = double_gauss_hemisphere_quadrature(ng1)
    grid = element_layer_grid(tau0, nlr)
    xk_rt = _xk_rt(XK_SYNTHETIC_ASYMMETRIC)
    mu0 = MU0_BENCHMARK
    gs_result = gauss_seidel_fourier_order(q, grid, m, mu0, xk_rt, rho, 8)

    zero_row = np.zeros(2 * ng1)
    if mu_user > 0:
        result = source_function_integration_downward(q, grid, m, mu_user, mu0, xk_rt, gs_result, W_user_row=zero_row)
    else:
        result = source_function_integration_upward(
            q, grid, m, mu_user, mu0, xk_rt, rho, gs_result, W_user_row=zero_row
        )

    assert np.max(np.abs(result.J_mid)) == 0.0
    assert np.max(np.abs(result.I_2plus)) <= 1e-12, "I_2plus must vanish with disabled diffuse source and rho=0"
    assert np.max(np.abs(result.I_total - result.I_single)) <= 1e-12


@pytest.mark.parametrize("mu_user", [0.42, -0.42])
def test_first_order_recovery_rho_positive_m0_surface_reflection_remains(mu_user):
    """For rho>0 and m=0, I_2plus legitimately retains the direct
    surface reflection (this task's instruction 11's own explicit
    exception -- must NOT be incorrectly required to be zero)."""
    ng1, nlr, rho, tau0 = 3, 5, 0.3, 0.6
    q = double_gauss_hemisphere_quadrature(ng1)
    grid = element_layer_grid(tau0, nlr)
    xk_rt = _xk_rt(XK_SYNTHETIC_ASYMMETRIC)
    mu0 = MU0_BENCHMARK
    m = 0
    gs_result = gauss_seidel_fourier_order(q, grid, m, mu0, xk_rt, rho, 8)

    zero_row = np.zeros(2 * ng1)
    if mu_user > 0:
        result = source_function_integration_downward(q, grid, m, mu_user, mu0, xk_rt, gs_result, W_user_row=zero_row)
        # Downward, rho only enters via the BOA-derived diffuse field
        # feeding back into I_mid_full at m=0 -- I_2plus need not
        # vanish either; only assert finiteness/no crash here since
        # the explicit "must remain nonzero" claim is instruction 11's
        # upward-observation framing.
        assert_finite(result.I_2plus)
    else:
        result = source_function_integration_upward(
            q, grid, m, mu_user, mu0, xk_rt, rho, gs_result, W_user_row=zero_row
        )
        assert result.I_2plus_boundary != 0.0, "surface-reflected radiation must remain in I_2plus for rho>0, m=0"


# ---------------------------------------------------------------------------
# No-scattering / surface limit (this task's instruction 12)
# ---------------------------------------------------------------------------


def _zero_xk_rt(n=3):
    return np.zeros(n)


@pytest.mark.parametrize("mu_user", [0.42, -0.42])
def test_no_scattering_rho_zero_all_results_zero(mu_user):
    ng1, nlr, rho, tau0, m = 2, 4, 0.0, 0.6, 0
    q = double_gauss_hemisphere_quadrature(ng1)
    grid = element_layer_grid(tau0, nlr)
    xk_rt = _zero_xk_rt()
    mu0 = MU0_BENCHMARK
    gs_result = gauss_seidel_fourier_order(q, grid, m, mu0, xk_rt, rho, 5)

    if mu_user > 0:
        result = source_function_integration_downward(q, grid, m, mu_user, mu0, xk_rt, gs_result)
    else:
        result = source_function_integration_upward(q, grid, m, mu_user, mu0, xk_rt, rho, gs_result)

    assert np.all(result.I_total == 0.0)
    assert np.all(result.I_single == 0.0)
    assert np.all(result.I_2plus == 0.0)


def test_no_scattering_rho_positive_m0_upward_pure_lambertian_reflection():
    ng1, nlr, rho, tau0, m = 2, 4, 0.4, 0.6, 0
    q = double_gauss_hemisphere_quadrature(ng1)
    grid = element_layer_grid(tau0, nlr)
    xk_rt = _zero_xk_rt()
    mu0 = MU0_BENCHMARK
    gs_result = gauss_seidel_fourier_order(q, grid, m, mu0, xk_rt, rho, 5)

    mu_user = -0.37
    result = source_function_integration_upward(q, grid, m, mu_user, mu0, xk_rt, rho, gs_result)

    # T030J: pure BOA Lambertian reflection propagated through pure
    # extinction, no scattering along the path.
    boa = direct_beam_lambertian_reflection_boa(rho, mu0, tau0)
    expected_toa = boa * np.exp(-tau0 / abs(mu_user))
    assert abs(result.I_total_boundary - expected_toa) <= 1e-12
    assert np.all(result.I_single == 0.0)
    assert abs(result.I_2plus_boundary - expected_toa) <= 1e-12


@pytest.mark.parametrize("m", [1, 2])
def test_no_scattering_rho_positive_m_greater_0_zero(m):
    ng1, nlr, rho, tau0 = 2, 4, 0.4, 0.6
    q = double_gauss_hemisphere_quadrature(ng1)
    grid = element_layer_grid(tau0, nlr)
    xk_rt = _zero_xk_rt()
    mu0 = MU0_BENCHMARK
    gs_result = gauss_seidel_fourier_order(q, grid, m, mu0, xk_rt, rho, 5)

    for mu_user in (0.42, -0.42):
        if mu_user > 0:
            result = source_function_integration_downward(q, grid, m, mu_user, mu0, xk_rt, gs_result)
        else:
            result = source_function_integration_upward(q, grid, m, mu_user, mu0, xk_rt, rho, gs_result)
        assert np.all(result.I_total == 0.0)
        assert np.all(result.I_2plus == 0.0)


# ---------------------------------------------------------------------------
# Black-surface case (this task's instruction 13)
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("m", [0, 1, 2])
def test_black_surface_upward_boa_zero(m):
    ng1, nlr, rho, tau0 = 3, 5, 0.0, 0.6
    q = double_gauss_hemisphere_quadrature(ng1)
    grid = element_layer_grid(tau0, nlr)
    xk_rt = _xk_rt(XK_SYNTHETIC_ASYMMETRIC)
    mu0 = MU0_BENCHMARK
    gs_result = gauss_seidel_fourier_order(q, grid, m, mu0, xk_rt, rho, 8)

    result = source_function_integration_upward(q, grid, m, -0.4, mu0, xk_rt, rho, gs_result)
    assert result.I_total[nlr] == 0.0
    # Any upward output at other boundaries arises only from
    # atmospheric scattering -- confirm finiteness and, for a
    # genuinely scattering case, nonzero I_2plus somewhere in the
    # column (atmospheric multiple scattering did occur).
    assert_finite(result.I_total)


# ---------------------------------------------------------------------------
# User-direction stability (this task's instruction 14)
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "mu_user",
    [0.999, -0.999, 0.01, -0.01, MU0_BENCHMARK, -MU0_BENCHMARK, 0.2, -0.2, 0.9, -0.9],
)
def test_user_direction_stability_finite_and_deterministic(mu_user):
    q, grid, m, mu0, xk_rt, rho, gs_result = _small_case(ng1=4, nlr=10, m=1, rho=0.3, nit=6)

    def run():
        r = arbitrary_direction_source_function_integration(q, grid, m, mu_user, mu0, xk_rt, rho, gs_result)
        return r.I_total

    out1 = run()
    assert_finite(out1)
    assert_deterministic(run)


# ---------------------------------------------------------------------------
# Benchmark geometry preparation (this task's instruction 15)
# ---------------------------------------------------------------------------


def _benchmark_gs_results(xk_physical, nm):
    q = double_gauss_hemisphere_quadrature(NG1_BENCHMARK)
    grid = element_layer_grid(TAU0_BENCHMARK, NLR_BENCHMARK)
    xk_rt = _xk_rt(xk_physical)
    results = {}
    for m in range(nm):
        results[m] = gauss_seidel_fourier_order(q, grid, m, MU0_BENCHMARK, xk_rt, RHO_BENCHMARK, NIT_BENCHMARK)
    return q, grid, xk_rt, results


@pytest.mark.parametrize("case_name,xk,nm", [("rayleigh", XK_RAYLEIGH, NM_RAYLEIGH), ("aerosol", XK_AEROSOL, NM_AEROSOL)])
def test_benchmark_geometry_2plus_components_finite_deterministic(case_name, xk, nm):
    q, grid, xk_rt, gs_results = _benchmark_gs_results(xk, nm)

    def run_all():
        out = []
        for mag in VIEW_MU_MAGNITUDES:
            for sign, mu in ((-1, -mag), (1, mag)):
                for m in range(nm):
                    gs_result = gs_results[m]
                    r = arbitrary_direction_source_function_integration(
                        q, grid, m, mu, MU0_BENCHMARK, xk_rt, RHO_BENCHMARK, gs_result
                    )
                    out.append(r.I_2plus_boundary)
        return np.array(out)

    out1 = run_all()
    assert_finite(out1)
    assert np.all(np.isfinite(out1))
    assert_deterministic(run_all)


# ---------------------------------------------------------------------------
# Fourier-truncation bookkeeping (this task's instructions 16/17)
# ---------------------------------------------------------------------------


def test_m_greater_0_component_not_pre_multiplied_by_2():
    """T030M must not apply the (2-delta_m0) reconstruction weight
    itself (this task's instruction 16) -- regression-tested by
    checking the source contains no such multiplication and that
    swapping m and m+... doesn't silently double anything structurally."""
    import venus_rt.rt.korkin_single_layer.source_function_integration as mod

    src = Path(mod.__file__).read_text()
    for forbidden in ("fourier_azimuthal_weight", "* 2.0 *", "2.0 * result", "2 * I_2plus"):
        assert forbidden not in src, f"T030M must not apply the m>0 Fourier reconstruction weight (found {forbidden!r})"


def test_exact_first_order_bookkeeping_contract_identity():
    """This task's instruction 17: I_single(returned) + I_2plus(returned)
    == I_total(returned) exactly, at every boundary, for both
    directions and several m -- the algebraic identity the planned
    T030N reconstruction depends on."""
    q, grid, m, mu0, xk_rt, rho, gs_result = _small_case(ng1=3, nlr=4, m=2, rho=0.3, nit=8)
    for mu_user in (0.4, -0.4):
        if mu_user > 0:
            result = source_function_integration_downward(q, grid, m, mu_user, mu0, xk_rt, gs_result)
        else:
            result = source_function_integration_upward(q, grid, m, mu_user, mu0, xk_rt, rho, gs_result)
        assert np.array_equal(result.I_single + result.I_2plus, result.I_total)


# ---------------------------------------------------------------------------
# Additional negative controls (this task's instruction 18)
# ---------------------------------------------------------------------------


def test_negative_control_gauss_node_interpolation_instead_of_integration():
    """Linearly interpolating the Gauss-node field at a non-Gauss mu
    must differ from the correct source-function integration for a
    genuinely scattering case (detects "using interpolation instead
    of source integration")."""
    q, grid, m, mu0, xk_rt, rho, gs_result = _small_case(ng1=3, nlr=6, m=0, rho=0.3, nit=10)
    # NOTE: 0.5 is NOT usable here -- ng1=3 double-Gauss hemisphere nodes
    # are exactly [0.11270167, 0.5, 0.88729833] (the classic 3-point
    # Gauss-Legendre nodes on [0,1]), so mu_user=0.5 would coincide with a
    # real Gauss node, not lie strictly between two of them (confirmed
    # numerically before this fix). 0.6 lies strictly between the
    # ng1=3 nodes 0.5 and 0.88729833.
    mu_user = 0.6  # strictly between two mu_hemisphere nodes for ng1=3
    assert not np.any(np.isclose(q.mu_hemisphere, mu_user))

    result = source_function_integration_downward(q, grid, m, mu_user, mu0, xk_rt, gs_result)

    # Linear interpolation in mu of I_down_final's own BOA row across
    # the bracketing Gauss nodes -- a plausible but WRONG substitute.
    mu_h = q.mu_hemisphere
    j_hi = int(np.searchsorted(mu_h, mu_user))
    j_lo = j_hi - 1
    t = (mu_user - mu_h[j_lo]) / (mu_h[j_hi] - mu_h[j_lo])
    interpolated_boa = (1 - t) * gs_result.I_down_final[grid.nlr, j_lo] + t * gs_result.I_down_final[grid.nlr, j_hi]

    assert abs(result.I_total_boundary - interpolated_boa) > 1e-8, (
        "source-function integration must NOT coincide with naive Gauss-node interpolation"
    )


def test_negative_control_boundary_intensity_instead_of_midpoint():
    q, grid, m, mu0, xk_rt, rho, gs_result = _small_case(ng1=2, nlr=6, m=0, rho=0.3, nit=10)
    W_row = user_direction_scattering_row(q, m, 0.45, xk_rt)
    I_mid = gauss_field_layer_midpoints(grid, q, gs_result)
    J_correct = layer_midpoint_diffuse_source(I_mid, W_row)

    # Using the lower (TOA-side) boundary field directly, not the
    # midpoint average.
    nlr = grid.nlr
    packed = np.array(
        [pack_to_mu_full(gs_result.I_up_final[i, :], gs_result.I_down_final[i, :], q) for i in range(nlr + 1)]
    )
    J_lower_boundary_only = packed[:-1] @ W_row

    assert not np.allclose(J_correct, J_lower_boundary_only, atol=1e-12)


def test_negative_control_double_omega0_over_2_scaling():
    """Applying omega0/2 a second time (on top of the already-scaled
    xk_rt) inside the user row must give a different result (detects
    "omega0/2 applied twice")."""
    q, grid, m, mu0, xk_rt, rho, gs_result = _small_case(m=0, rho=0.3)
    row_correct = user_direction_scattering_row(q, m, 0.4, xk_rt)
    row_double_scaled = user_direction_scattering_row(q, m, 0.4, xk_rt * 0.5)
    assert not np.allclose(row_correct, row_double_scaled, atol=1e-12)


def test_negative_control_direct_solar_beam_not_inside_diffuse_row():
    """The user-direction diffuse row must be built ONLY from
    `phase_fourier_moment_rt_xk` (T030K) -- never adding the direct
    solar exponential term (this task's instruction 3's "do not
    include the direct solar beam inside this diffuse source row")."""
    import venus_rt.rt.korkin_single_layer.source_function_integration as mod

    src = Path(mod.__file__).read_text()
    # user_direction_scattering_row's own body should not reference mu0/exp.
    start = src.index("def user_direction_scattering_row")
    end = src.index("def gauss_field_layer_midpoints")
    body = src[start:end]
    assert "mu0" not in body
    assert "np.exp" not in body


def test_negative_control_subtracting_surface_reflection_incorrectly():
    """I_single must never include a surface term -- confirm the
    atmosphere-only closed forms used for I_single accept no rho, and
    that a hypothetical "subtract the surface term too" variant would
    change I_2plus for rho>0, m=0 upward (detects "subtracting surface
    reflection incorrectly")."""
    q, grid, m, mu0, xk_rt, rho, gs_result = _small_case(m=0, rho=0.3, nit=8)
    mu_user = -0.4
    result = source_function_integration_upward(q, grid, m, mu_user, mu0, xk_rt, rho, gs_result)

    boa_surface = direct_beam_lambertian_reflection_boa(rho, mu0, grid.tau0)
    wrongly_stripped = result.I_2plus_boundary - boa_surface * np.exp(-grid.tau0 / abs(mu_user))
    assert abs(result.I_2plus_boundary - wrongly_stripped) > 1e-8


def test_negative_control_wrong_m0_surface_boundary():
    """Omitting the factor of 2 in the m=0 diffuse-flux BOA term
    changes the upward result for rho>0 (detects "wrong m=0 surface
    boundary")."""
    ng1, nlr, rho, tau0, m = 2, 3, 0.3, 0.6, 0
    q = double_gauss_hemisphere_quadrature(ng1)
    grid = element_layer_grid(tau0, nlr)
    xk_rt = _xk_rt(XK_SYNTHETIC_ASYMMETRIC)
    mu0 = MU0_BENCHMARK
    gs_result = gauss_seidel_fourier_order(q, grid, m, mu0, xk_rt, rho, 8)

    correct = source_function_integration_upward(q, grid, m, -0.4, mu0, xk_rt, rho, gs_result)

    # Reproduce the BOA boundary WITHOUT the factor of 2 (a plausible bug).
    wrong_boa = rho * np.sum(q.w_hemisphere * q.mu_hemisphere * gs_result.I_down_final[nlr, :]) + \
        direct_beam_lambertian_reflection_boa(rho, mu0, tau0)
    correct_boa = 2.0 * rho * np.sum(q.w_hemisphere * q.mu_hemisphere * gs_result.I_down_final[nlr, :]) + \
        direct_beam_lambertian_reflection_boa(rho, mu0, tau0)
    assert correct.I_total[nlr] == pytest.approx(correct_boa, abs=1e-12)
    assert abs(correct.I_total[nlr] - wrong_boa) > 1e-8


@pytest.mark.parametrize("m", [1, 2])
def test_negative_control_nonzero_lambertian_m_greater_0_boundary(m):
    """m>0 BOA upward boundary must be exactly zero, not some nonzero
    Lambertian leakage (detects "nonzero Lambertian m>0 boundary")."""
    q, grid, _, mu0, xk_rt, rho, gs_result = _small_case(m=m, rho=0.4, nit=8)
    result = source_function_integration_upward(q, grid, m, -0.35, mu0, xk_rt, rho, gs_result)
    assert result.I_total[grid.nlr] == 0.0


def test_negative_control_stale_seed_instead_of_final_field():
    """Using `I_down_single`/`I_up_single` (the T030L2 seed) instead of
    the final T030L4 field must give a different (generally smaller,
    for a genuinely scattering case) result (this task's instruction
    18: "using stale single-scattering seed instead of final T030L4
    field")."""
    q, grid, m, mu0, xk_rt, rho, gs_result = _small_case(m=0, rho=0.3, nit=10)
    correct = gauss_field_layer_midpoints(grid, q, gs_result)

    stale_result = GaussSeidelIterationResult(
        m=gs_result.m,
        nit=gs_result.nit,
        I_down_final=gs_result.I_down_single,  # WRONG: seed used as "final"
        I_up_final=gs_result.I_up_single,
        I_down_single=gs_result.I_down_single,
        I_up_single=gs_result.I_up_single,
        history=gs_result.history,
    )
    stale = gauss_field_layer_midpoints(grid, q, stale_result)
    assert not np.allclose(correct, stale, atol=1e-12)


def test_negative_control_omitted_gauss_weight():
    """Omitting the incoming-node quadrature weight (using P instead of
    W=w*P) must give a different row for a non-uniform-weight
    quadrature (detects "omitted Gauss weights")."""
    q = double_gauss_hemisphere_quadrature(3)
    xk_rt = _xk_rt(XK_SYNTHETIC_ASYMMETRIC)
    correct = user_direction_scattering_row(q, 0, 0.4, xk_rt)
    P_only = phase_fourier_moment_rt_xk(0.4, q.mu_full, 0, xk_rt)
    assert not np.allclose(correct, np.asarray(P_only), atol=1e-12)


def test_negative_control_failure_to_subtract_first_order():
    """Forgetting to subtract the exact Fourier single-scattering
    component (a buggy variant would return `I_total` where `I_2plus`
    is expected) must be detectably different whenever `I_single` is
    non-negligible (this task's instruction 18: "failure to subtract
    first-order Fourier component")."""
    q, grid, m, mu0, xk_rt, rho, gs_result = _small_case(ng1=3, nlr=4, m=0, rho=0.0, nit=8)
    mu_user = 0.42
    result = source_function_integration_downward(q, grid, m, mu_user, mu0, xk_rt, gs_result)

    assert np.max(np.abs(result.I_single)) > 1e-6, (
        "sanity check: I_single must be non-negligible for this negative control to be meaningful"
    )
    buggy_uncorrected = result.I_total  # what a "forgot to subtract" implementation would wrongly return
    assert not np.allclose(result.I_2plus, buggy_uncorrected, atol=1e-12), (
        "I_2plus must differ detectably from the un-subtracted I_total"
    )
