"""T030L1 (V2 pre-benchmark): exact-mathematics validation of the fixed-
Fourier-order discrete diffuse scattering operator
(`venus_rt.rt.korkin_single_layer.diffuse_scattering_operator`).

No optical-depth sweep, no Gauss-Seidel iteration, no direct-solar
source, no benchmark radiance comparison. Every comparison here is
against: (a) algebraic identities of `P`/`W` themselves (reciprocity,
weighted reciprocity, shape, finiteness, non-mutation, determinism);
(b) the exact isotropic (`l=0`) closed-form normalization chain
(DECISIONS.md D025/D026 item 6); (c) an independent `scipy.integrate.
quad` azimuthal-projection oracle built directly from T030F's own
`cos_scattering_angle`/`legendre_phase_function` -- a genuinely
separate code path that never calls `phase_fourier_moment_rt_xk` or
this module's own `build_phase_fourier_matrix_rt`/
`build_diffuse_scattering_operator_rt` (this task's instruction 7).

-------------------------------------------------------------------------
Tolerance derivation (this task's instruction 12 -- separate categories,
never the Korkin final-radiance benchmark tolerances)
-------------------------------------------------------------------------

* **Algebraic matrix identities** (`P` reciprocity, weighted `W`
  reciprocity, isotropic exact case): `ATOL_ALGEBRAIC = 1e-12`, the same
  constant T030D-K use throughout for short floating-point chains built
  from already-`~1e-15`-accurate `Q_l^m` evaluations (T030D) and a
  handful of additional multiplications/additions -- consistent with
  T030K's own `ATOL_CLOSED_FORM`.
* **Numerical azimuthal-projection oracle**: `scipy.integrate.quad` at
  `epsabs=1e-13, epsrel=1e-12` (identical settings to T030K's own
  independent oracle, D024); comparison tolerance `tol = max(1e-10,
  30*quad_err)`, tied to quad's own reported error estimate -- same
  derivation style as T030H/I/J/K. For the frozen 36-moment aerosol
  array (`K=35`, mathematical-consistency-only coverage, per this
  task's instruction 8), an additional `30*(2*K+40)*eps` term is added,
  matching T030D/T030K's own high-degree accumulation bound.
* **Matrix-vector accumulation** (`apply_diffuse_scattering_operator`,
  `J = W @ I`): ordinary floating-point summation of `2*ng1` terms,
  `tol = 20 * (2*ng1) * eps * max(1, |J|)` -- the same recursive-
  summation bound style used throughout T030C/D (Higham).
"""

from __future__ import annotations

import json
from pathlib import Path

import numpy as np
import pytest
from scipy import integrate

from venus_rt.rt.korkin_single_layer.diffuse_scattering_operator import (
    apply_diffuse_scattering_operator,
    build_diffuse_scattering_operator_rt,
    build_phase_fourier_matrix_rt,
)
from venus_rt.rt.korkin_single_layer.phase_fourier import phase_fourier_moment_rt_xk
from venus_rt.rt.korkin_single_layer.phase_function import legendre_phase_function
from venus_rt.rt.korkin_single_layer.phase_moment_scaling import (
    AZIMUTHAL_M0_ALBEDO_FACTOR,
    apply_single_scattering_albedo_scaling,
)
from venus_rt.rt.korkin_single_layer.quadrature import double_gauss_hemisphere_quadrature
from venus_rt.rt.korkin_single_layer.scattering_geometry import cos_scattering_angle
from venus_rt.validation import assert_deterministic, assert_finite

EPS = float(np.finfo(float).eps)
ATOL_ALGEBRAIC = 1e-12

REPO_ROOT = Path(__file__).resolve().parents[2]
BENCHMARK_CONFIG_PATH = REPO_ROOT / "experiments" / "configs" / "t030_korkin_single_layer_benchmark.yaml"
_BENCHMARK_CONFIG = json.loads(BENCHMARK_CONFIG_PATH.read_text())

XK_RAYLEIGH = _BENCHMARK_CONFIG["case_A_rayleigh"]["phase_function_moments_xk"]
XK_AEROSOL = _BENCHMARK_CONFIG["case_B_aerosol_lambertian_surface"]["phase_function_moments_xk"]
OMEGA0_BENCHMARK = _BENCHMARK_CONFIG["common_parameters"]["single_scattering_albedo"]

assert XK_RAYLEIGH == [1.0, 0.0, 0.5]
assert len(XK_AEROSOL) == 36

# Synthetic, mathematically-valid, forward/backward-ASYMMETRIC phase
# function (this task's instruction 8) -- NOT a physical aerosol model.
XK_SYNTHETIC_ASYMMETRIC = [1.0, 0.3, 0.1, 0.05]


def _quad_reference_pm(mu, mu_prime, m, xk_rt, epsabs=1e-13, epsrel=1e-12):
    """Independent azimuthal-projection oracle (this task's instruction
    7.B): p_rt^m(mu,mu') = (1/2pi) * integral(0,2pi) p_rt(mu,mu',dphi) *
    cos(m*dphi) d(dphi), built directly from T030F's
    `cos_scattering_angle`/`legendre_phase_function` -- NEVER calls
    `phase_fourier_moment_rt_xk` or this module's production
    matrix-builder functions."""

    def integrand(dphi):
        c = float(cos_scattering_angle(mu, mu_prime, dphi))
        p_rt = float(legendre_phase_function(c, xk_rt))
        return p_rt * np.cos(m * dphi)

    value, err = integrate.quad(integrand, 0.0, 2.0 * np.pi, epsabs=epsabs, epsrel=epsrel, limit=200)
    return value / (2.0 * np.pi), err


def _quad_tolerance(quad_err: float, floor: float = 1e-10) -> float:
    return max(floor, 30.0 * quad_err)


def _reference_W(quadrature, m, xk_rt):
    """Independent reference W built entirely from `_quad_reference_pm`
    (this task's instruction 7.C) -- reuses only `quadrature.w_full`
    (an already-validated T030C primitive, not part of what is being
    tested here), never the production `P`/`W` builders."""
    n = 2 * quadrature.ng1
    W_ref = np.zeros((n, n))
    max_quad_err = 0.0
    for i in range(n):
        for j in range(n):
            p_ref, err = _quad_reference_pm(quadrature.mu_full[i], quadrature.mu_full[j], m, xk_rt)
            W_ref[i, j] = quadrature.w_full[j] * p_ref
            max_quad_err = max(max_quad_err, err)
    return W_ref, max_quad_err


# ---------------------------------------------------------------------------
# Invalid-input rejection
# ---------------------------------------------------------------------------


def test_rejects_non_quadrature_object():
    with pytest.raises(ValueError):
        build_phase_fourier_matrix_rt("not a quadrature", 0, XK_RAYLEIGH)
    with pytest.raises(ValueError):
        build_diffuse_scattering_operator_rt(None, 0, XK_RAYLEIGH)


@pytest.mark.parametrize("bad_m", [-1, 1.5, "1", True])
def test_rejects_invalid_m(bad_m):
    q = double_gauss_hemisphere_quadrature(2)
    with pytest.raises(ValueError):
        build_phase_fourier_matrix_rt(q, bad_m, XK_RAYLEIGH)


def test_rejects_invalid_xk_rt():
    q = double_gauss_hemisphere_quadrature(2)
    with pytest.raises(ValueError):
        build_phase_fourier_matrix_rt(q, 0, [])
    with pytest.raises(ValueError):
        build_phase_fourier_matrix_rt(q, 0, [1.0, float("nan")])


def test_apply_rejects_shape_mismatch():
    q = double_gauss_hemisphere_quadrature(2)
    xk_rt = apply_single_scattering_albedo_scaling(XK_RAYLEIGH, OMEGA0_BENCHMARK)
    W = build_diffuse_scattering_operator_rt(q, 0, xk_rt)
    with pytest.raises(ValueError):
        apply_diffuse_scattering_operator(W, np.ones(2 * q.ng1 + 1))
    with pytest.raises(ValueError):
        apply_diffuse_scattering_operator(np.ones((3, 4)), np.ones(4))
    with pytest.raises(ValueError):
        apply_diffuse_scattering_operator(W, [1.0, float("nan")] + [0.0] * (2 * q.ng1 - 2))


# ---------------------------------------------------------------------------
# Shape, finiteness, determinism, non-mutation
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("ng1", [1, 2, 3, 8])
def test_P_and_W_shape(ng1):
    q = double_gauss_hemisphere_quadrature(ng1)
    xk_rt = apply_single_scattering_albedo_scaling(XK_RAYLEIGH, OMEGA0_BENCHMARK)
    P = build_phase_fourier_matrix_rt(q, 0, xk_rt)
    W = build_diffuse_scattering_operator_rt(q, 0, xk_rt)
    assert P.shape == (2 * ng1, 2 * ng1)
    assert W.shape == (2 * ng1, 2 * ng1)
    assert_finite(P, name="P")
    assert_finite(W, name="W")


def test_deterministic_repeatability():
    q = double_gauss_hemisphere_quadrature(4)
    xk_rt = apply_single_scattering_albedo_scaling(XK_AEROSOL, OMEGA0_BENCHMARK)
    assert_deterministic(lambda: build_diffuse_scattering_operator_rt(q, 2, xk_rt))
    W = build_diffuse_scattering_operator_rt(q, 2, xk_rt)
    I = np.linspace(0.1, 1.0, 2 * q.ng1)
    assert_deterministic(lambda: apply_diffuse_scattering_operator(W, I))


def test_no_mutation_of_inputs():
    q = double_gauss_hemisphere_quadrature(3)
    xk_rt = apply_single_scattering_albedo_scaling(XK_AEROSOL, OMEGA0_BENCHMARK)
    xk_rt_arr = np.array(xk_rt, dtype=float)
    mu_before = q.mu_full.copy()
    w_before = q.w_full.copy()
    xk_before = xk_rt_arr.copy()

    P = build_phase_fourier_matrix_rt(q, 1, xk_rt_arr)
    W = build_diffuse_scattering_operator_rt(q, 1, xk_rt_arr)
    I = np.linspace(-1.0, 1.0, 2 * q.ng1)
    I_before = I.copy()
    _ = apply_diffuse_scattering_operator(W, I)

    assert np.array_equal(q.mu_full, mu_before)
    assert np.array_equal(q.w_full, w_before)
    assert np.array_equal(xk_rt_arr, xk_before)
    assert np.array_equal(I, I_before)
    # Mutating the returned P/W must not affect the quadrature's own arrays.
    P[0, 0] = 12345.0
    W[0, 0] = 12345.0
    assert np.array_equal(q.mu_full, mu_before)
    assert np.array_equal(q.w_full, w_before)


# ---------------------------------------------------------------------------
# P reciprocity and W weighted reciprocity (this task's instruction 5)
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("ng1", [1, 2, 3, 8])
@pytest.mark.parametrize("m", [0, 1, 2])
@pytest.mark.parametrize("xk", [XK_RAYLEIGH, XK_SYNTHETIC_ASYMMETRIC, XK_AEROSOL])
def test_P_is_exactly_symmetric(ng1, m, xk):
    q = double_gauss_hemisphere_quadrature(ng1)
    xk_rt = apply_single_scattering_albedo_scaling(xk, OMEGA0_BENCHMARK)
    P = build_phase_fourier_matrix_rt(q, m, xk_rt)
    max_err = float(np.max(np.abs(P - P.T)))
    assert max_err <= ATOL_ALGEBRAIC, f"P not symmetric: max|P-P.T|={max_err}"


@pytest.mark.parametrize("ng1", [1, 2, 3, 8])
@pytest.mark.parametrize("m", [0, 1, 3])
@pytest.mark.parametrize("xk", [XK_RAYLEIGH, XK_SYNTHETIC_ASYMMETRIC, XK_AEROSOL])
def test_W_weighted_reciprocity(ng1, m, xk):
    """w_i*W_ij == w_j*W_ji for every i,j -- the CORRECT identity
    (this task's "IMPORTANT CORRECTION TO FREEZE"), not ordinary W
    symmetry."""
    q = double_gauss_hemisphere_quadrature(ng1)
    xk_rt = apply_single_scattering_albedo_scaling(xk, OMEGA0_BENCHMARK)
    W = build_diffuse_scattering_operator_rt(q, m, xk_rt)
    lhs = q.w_full[:, np.newaxis] * W
    rhs = q.w_full[np.newaxis, :] * W.T
    max_err = float(np.max(np.abs(lhs - rhs)))
    assert max_err <= ATOL_ALGEBRAIC, f"weighted reciprocity violated: max err={max_err}"


@pytest.mark.parametrize("ng1", [3, 8])
def test_ordinary_W_symmetry_is_NOT_a_general_invariant(ng1):
    """Explicit demonstration, this task's instruction 5/9: for a
    double-Gauss quadrature with genuinely distinct per-node weights
    (ng1=1 and ng1=2 both happen to give uniform per-hemisphere Gauss
    weights -- a known special property of 1- and 2-point Gauss-Legendre
    quadrature, not a design choice here -- so ng1>=3 is used to
    demonstrate the general case), W == W.T is FALSE in general -- only
    the weighted reciprocity identity (tested above) holds. Asserting
    ordinary W symmetry as a general invariant would be scientifically
    incorrect."""
    q = double_gauss_hemisphere_quadrature(ng1)
    # Sanity precondition: weights must actually be non-uniform, or this
    # test would be vacuous.
    assert not np.allclose(q.w_full, q.w_full[0]), "test precondition failed: weights are uniform"
    xk_rt = apply_single_scattering_albedo_scaling(XK_SYNTHETIC_ASYMMETRIC, OMEGA0_BENCHMARK)
    W = build_diffuse_scattering_operator_rt(q, 1, xk_rt)
    assert not np.allclose(W, W.T), "W was found ordinarily symmetric -- test fixture no longer discriminates"


def test_ng1_equal_1_W_is_trivially_symmetric_special_case():
    """ng1=1 gives only 2 nodes total, one per hemisphere -- the two
    hemisphere weights need not coincide in general, so even here W
    need not be symmetric; this is recorded as a boundary case, not
    assumed either way."""
    q = double_gauss_hemisphere_quadrature(1)
    xk_rt = apply_single_scattering_albedo_scaling(XK_RAYLEIGH, OMEGA0_BENCHMARK)
    W = build_diffuse_scattering_operator_rt(q, 0, xk_rt)
    lhs = q.w_full[:, np.newaxis] * W
    rhs = q.w_full[np.newaxis, :] * W.T
    assert float(np.max(np.abs(lhs - rhs))) <= ATOL_ALGEBRAIC


# ---------------------------------------------------------------------------
# Isotropic (l=0) exact normalization chain (this task's instruction 6)
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("ng1", [1, 2, 3, 8])
@pytest.mark.parametrize("omega0", [0.0, 0.3, 1.0, OMEGA0_BENCHMARK])
def test_isotropic_exact_case_m0(ng1, omega0):
    q = double_gauss_hemisphere_quadrature(ng1)
    xk_physical_l0 = [1.0]  # pure l=0, physical (level-C) normalized phase function
    xk_rt = apply_single_scattering_albedo_scaling(xk_physical_l0, omega0)
    x0_rt = float(xk_rt[0])
    assert abs(x0_rt - omega0 * AZIMUTHAL_M0_ALBEDO_FACTOR) <= ATOL_ALGEBRAIC

    P = build_phase_fourier_matrix_rt(q, 0, xk_rt)
    assert np.max(np.abs(P - x0_rt)) <= ATOL_ALGEBRAIC, "P_ij must equal x0_rt for every i,j at m=0, l=0"

    W = build_diffuse_scattering_operator_rt(q, 0, xk_rt)
    I_ones = np.ones(2 * ng1)
    J = apply_diffuse_scattering_operator(W, I_ones)
    # J_i = x0_rt * sum_j w_j = x0_rt * 2 (sum(w_full)==2, T030C/D013) = omega0, for every i.
    expected = omega0
    max_err = float(np.max(np.abs(J - expected)))
    tol = 20 * (2 * ng1) * EPS * max(1.0, abs(expected))
    assert max_err <= max(ATOL_ALGEBRAIC, tol), f"isotropic J chain failed: max_err={max_err}, expected={expected}"
    # direction-independence, explicitly
    assert np.max(np.abs(J - J[0])) <= ATOL_ALGEBRAIC


@pytest.mark.parametrize("ng1", [1, 2, 3])
@pytest.mark.parametrize("m", [1, 2, 5])
def test_isotropic_l0_gives_exactly_zero_for_m_greater_than_0(ng1, m):
    q = double_gauss_hemisphere_quadrature(ng1)
    xk_rt = apply_single_scattering_albedo_scaling([1.0], OMEGA0_BENCHMARK)
    P = build_phase_fourier_matrix_rt(q, m, xk_rt)
    assert np.all(P == 0.0), "pure l=0 phase function must give an exactly-zero Fourier operator for m>0"
    W = build_diffuse_scattering_operator_rt(q, m, xk_rt)
    assert np.all(W == 0.0)
    J = apply_diffuse_scattering_operator(W, np.ones(2 * ng1))
    assert np.all(J == 0.0)


# ---------------------------------------------------------------------------
# Independent numerical-azimuth oracle (this task's instruction 7)
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("ng1", [2, 3])
@pytest.mark.parametrize("m", [0, 1, 2])
@pytest.mark.parametrize(
    "xk_physical",
    [XK_RAYLEIGH, XK_SYNTHETIC_ASYMMETRIC],
)
@pytest.mark.parametrize("omega0", [0.0, 1.0, OMEGA0_BENCHMARK])
def test_independent_azimuthal_projection_oracle(ng1, m, xk_physical, omega0):
    """Primary independent gate: an oracle built ONLY from T030F's
    cos_scattering_angle/legendre_phase_function + scipy.integrate.quad
    -- never calling phase_fourier_moment_rt_xk or this module's own
    production builders (this task's instruction 7)."""
    q = double_gauss_hemisphere_quadrature(ng1)
    xk_rt = apply_single_scattering_albedo_scaling(xk_physical, omega0)

    W_production = build_diffuse_scattering_operator_rt(q, m, xk_rt)
    W_ref, max_quad_err = _reference_W(q, m, xk_rt)

    tol = _quad_tolerance(max_quad_err)
    max_err = float(np.max(np.abs(W_production - W_ref)))
    assert max_err <= tol, f"W vs independent azimuthal-projection oracle: max_err={max_err}, tol={tol}"

    I = np.linspace(0.2, 1.7, 2 * ng1)
    J_production = apply_diffuse_scattering_operator(W_production, I)
    J_ref = W_ref @ I
    max_err_J = float(np.max(np.abs(J_production - J_ref)))
    assert max_err_J <= tol * (2 * ng1), "J vs independent-reference source mismatch"


def test_independent_oracle_aerosol_mathematical_consistency_only():
    """Frozen 36-moment aerosol array, K=35 -- for mathematical
    consistency only (this task's instruction 8), not a physical
    validation claim (BENCHMARK_SPEC.md: aerosol provenance UNVERIFIED)."""
    q = double_gauss_hemisphere_quadrature(2)
    K = len(XK_AEROSOL) - 1
    xk_rt = apply_single_scattering_albedo_scaling(XK_AEROSOL, OMEGA0_BENCHMARK)
    m = 3
    W_production = build_diffuse_scattering_operator_rt(q, m, xk_rt)
    W_ref, max_quad_err = _reference_W(q, m, xk_rt)
    tol = _quad_tolerance(max_quad_err, floor=1e-9) + 30 * (2 * K + 40) * EPS
    max_err = float(np.max(np.abs(W_production - W_ref)))
    assert max_err <= tol, f"aerosol consistency check failed: max_err={max_err}, tol={tol}"


# ---------------------------------------------------------------------------
# omega0 = 0 / omega0 = 1 / benchmark omega0 coverage (this task's
# instruction 8)
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("ng1", [2, 8])
def test_omega0_zero_gives_all_zero_operator(ng1):
    q = double_gauss_hemisphere_quadrature(ng1)
    xk_rt = apply_single_scattering_albedo_scaling(XK_AEROSOL, 0.0)
    W = build_diffuse_scattering_operator_rt(q, 0, xk_rt)
    assert np.all(W == 0.0)
    J = apply_diffuse_scattering_operator(W, np.ones(2 * ng1))
    assert np.all(J == 0.0)


@pytest.mark.parametrize("ng1", [2, 8])
@pytest.mark.parametrize("m", [0, 2])
def test_omega0_one_gives_exactly_half_physical_operator(ng1, m):
    q = double_gauss_hemisphere_quadrature(ng1)
    xk_rt_full_albedo = apply_single_scattering_albedo_scaling(XK_AEROSOL, 1.0)
    P_full = build_phase_fourier_matrix_rt(q, m, xk_rt_full_albedo)
    # Direct physical-level moment computation via T030K itself, scaled
    # by 0.5 externally, as an algebraic cross-check (not the oracle).
    from venus_rt.rt.korkin_single_layer.phase_fourier import phase_fourier_moment_physical_xk

    mu = q.mu_full
    P_phys = phase_fourier_moment_physical_xk(mu[:, None], mu[None, :], m, XK_AEROSOL)
    assert np.max(np.abs(P_full - 0.5 * P_phys)) <= ATOL_ALGEBRAIC


# ---------------------------------------------------------------------------
# Negative controls (this task's instruction 9)
# ---------------------------------------------------------------------------


def _fixture(ng1=3, m=1, xk=XK_SYNTHETIC_ASYMMETRIC, omega0=OMEGA0_BENCHMARK):
    q = double_gauss_hemisphere_quadrature(ng1)
    xk_rt = apply_single_scattering_albedo_scaling(xk, omega0)
    W = build_diffuse_scattering_operator_rt(q, m, xk_rt)
    return q, xk_rt, W


def test_negative_control_weight_on_outgoing_row_instead_of_incoming_column():
    q, xk_rt, W_correct = _fixture()
    P = build_phase_fourier_matrix_rt(q, 1, xk_rt)
    W_wrong = q.w_full[:, np.newaxis] * P  # BUG: weight on row i, not column j
    assert not np.allclose(W_wrong, W_correct, atol=ATOL_ALGEBRAIC), (
        "row-weighted (bug) operator must differ from the correct column-weighted operator"
    )


def test_negative_control_omitted_quadrature_weight():
    q, xk_rt, W_correct = _fixture()
    P = build_phase_fourier_matrix_rt(q, 1, xk_rt)
    assert not np.allclose(P, W_correct, atol=ATOL_ALGEBRAIC), "unweighted P must differ from weighted W"


def test_negative_control_weight_applied_twice():
    q, xk_rt, W_correct = _fixture()
    P = build_phase_fourier_matrix_rt(q, 1, xk_rt)
    W_wrong = (q.w_full[np.newaxis, :] ** 2) * P
    assert not np.allclose(W_wrong, W_correct, atol=ATOL_ALGEBRAIC), (
        "double-weighted operator must differ from the correctly single-weighted operator"
    )


@pytest.mark.parametrize("m", [1, 2])
def test_negative_control_accidental_fourier_reconstruction_factor_2(m):
    """The (2-delta_m0) reconstruction weight must NOT be folded into
    the scattering-source operator itself (D025 item 2: no leftover
    factor of 2 anywhere in J_i^m)."""
    q, xk_rt, W_correct = _fixture(m=m)
    W_wrong = 2.0 * W_correct
    assert not np.allclose(W_wrong, W_correct, atol=ATOL_ALGEBRAIC)
    # And the correct operator must NOT already equal the doubled one
    # under the independent oracle either -- guards against a bug where
    # the "correct" fixture itself silently contains the extra factor.
    W_ref, max_quad_err = _reference_W(q, m, xk_rt)
    tol = _quad_tolerance(max_quad_err)
    assert np.max(np.abs(W_correct - W_ref)) <= tol
    assert np.max(np.abs(2.0 * W_ref - W_ref)) > tol  # sanity: 2x is genuinely different at this scale


def test_negative_control_double_omega0_scaling():
    q = double_gauss_hemisphere_quadrature(3)
    omega0 = OMEGA0_BENCHMARK
    xk_rt_correct = apply_single_scattering_albedo_scaling(XK_SYNTHETIC_ASYMMETRIC, omega0)
    xk_rt_double_scaled = apply_single_scattering_albedo_scaling(xk_rt_correct, omega0)  # BUG: scaled twice
    W_correct = build_diffuse_scattering_operator_rt(q, 1, xk_rt_correct)
    W_wrong = build_diffuse_scattering_operator_rt(q, 1, xk_rt_double_scaled)
    assert not np.allclose(W_wrong, W_correct, atol=ATOL_ALGEBRAIC)


def test_negative_control_physical_level_c_passed_as_level_d():
    q = double_gauss_hemisphere_quadrature(3)
    omega0 = 0.5  # deliberately != 1 so level-C vs level-D genuinely differ
    xk_rt_correct = apply_single_scattering_albedo_scaling(XK_SYNTHETIC_ASYMMETRIC, omega0)
    W_correct = build_diffuse_scattering_operator_rt(q, 1, xk_rt_correct)
    W_wrong = build_diffuse_scattering_operator_rt(q, 1, XK_SYNTHETIC_ASYMMETRIC)  # BUG: bare level-C xk
    assert not np.allclose(W_wrong, W_correct, atol=ATOL_ALGEBRAIC)


def test_negative_control_wrong_fourier_order():
    q, xk_rt, W_m1 = _fixture(m=1)
    W_m2 = build_diffuse_scattering_operator_rt(q, 2, xk_rt)
    assert not np.allclose(W_m1, W_m2, atol=ATOL_ALGEBRAIC)


def test_negative_control_angular_node_reordering_inconsistency():
    """Shuffling mu_full/w_full inconsistently (i.e. not as a matched
    pair) must produce numerically wrong results relative to the
    correctly-paired construction."""
    q = double_gauss_hemisphere_quadrature(4)
    xk_rt = apply_single_scattering_albedo_scaling(XK_SYNTHETIC_ASYMMETRIC, OMEGA0_BENCHMARK)
    W_correct = build_diffuse_scattering_operator_rt(q, 1, xk_rt)

    # Build a P matrix using a permuted mu ordering, but keep w_full in
    # its ORIGINAL (unpermuted) order -- an inconsistent pairing.
    perm = np.array([3, 1, 0, 2, 5, 4, 6, 7][: 2 * q.ng1])
    mu_shuffled = q.mu_full[perm]
    P_shuffled = phase_fourier_moment_rt_xk(mu_shuffled[:, None], mu_shuffled[None, :], 1, xk_rt)
    W_inconsistent = q.w_full[np.newaxis, :] * P_shuffled  # w_full NOT permuted to match

    assert not np.allclose(W_inconsistent, W_correct, atol=ATOL_ALGEBRAIC), (
        "inconsistently-paired (shuffled mu, unshuffled w) operator must differ from the correct one"
    )


def test_no_direct_solar_term_present():
    """Structural check: apply_diffuse_scattering_operator's output for
    a zero intensity vector must be exactly zero -- confirming no
    direct-beam/single-scattering source term is added anywhere in this
    module (that is T030L2's separate scope)."""
    q, xk_rt, W = _fixture()
    J = apply_diffuse_scattering_operator(W, np.zeros(2 * q.ng1))
    assert np.all(J == 0.0)


def test_module_does_not_reference_optical_depth_or_iteration():
    """AST-based structural check (matching T030E/I's own precedent):
    this module must not import tau/layer/iteration/BOA/surface-related
    identifiers -- confirming no sweep/Gauss-Seidel/boundary code has
    leaked into T030L1's scope."""
    import ast

    module_path = (
        REPO_ROOT
        / "src"
        / "venus_rt"
        / "rt"
        / "korkin_single_layer"
        / "diffuse_scattering_operator.py"
    )
    tree = ast.parse(module_path.read_text())
    # Exact-identifier matches for short/generic tokens (avoids false
    # positives such as "nit" matching inside "finite", or "boa" inside
    # an unrelated word) plus substring matches for longer, RT-specific
    # tokens unlikely to collide with ordinary identifiers.
    forbidden_exact = {"tau", "nlr", "srfa", "boa", "nit", "itr", "sweep", "dtau", "rho"}
    forbidden_substrings = ("lambertian", "gauss_seidel")
    names = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Name):
            names.add(node.id.lower())
        if isinstance(node, ast.FunctionDef):
            names.add(node.name.lower())
        if isinstance(node, ast.arg):
            names.add(node.arg.lower())
    offending = {n for n in names if n in forbidden_exact or any(f in n for f in forbidden_substrings)}
    assert not offending, f"unexpected optical-depth/iteration-related identifiers found: {offending}"
