"""T030L2 (V2 pre-benchmark): exact-mathematics validation of the
per-Fourier-order atmospheric single-scattering seed
(`venus_rt.rt.korkin_single_layer.fourier_single_scattering`).

**Atmosphere only.** No surface term of any kind exists in the
production module (verified structurally below). This module's closed
forms are compared against: (a) T030H's own already-validated closed
form at `tau=tau0`/`tau=0` (the `m`-summed, or single-`m` special-case,
consistency check); (b) an independent `scipy.integrate.quad` numerical
integration of the raw formal source integral (never calling the
production closed-form functions, this task's instruction 6); (c) an
independent numerical azimuthal projection of T030F/T030H's own full
(non-Fourier-decomposed) single-scattering intensity (this task's
instruction 7); (d) exact boundary/isotropic/structural identities.

-------------------------------------------------------------------------
IMPORTANT SCIENTIFIC FINDING, reported per this task's own governing
instruction rather than papered over (see DECISIONS.md D027)
-------------------------------------------------------------------------

This task's instruction 11 states "m=1 must be zero because x1=0 and
there is no l>=1 odd contribution capable of producing the Rayleigh m=1
component under the degree-2 symmetric phase function." **This premise
is factually incorrect and is not implemented here.** T030K's own
addition-theorem-derived Fourier moment `p^m(mu,mu')=sum_{l=m}^K
xk_l*Q_l^m(mu)*Q_l^m(mu')` requires only `l>=m`, with no parity/oddness
restriction on `l` -- Rayleigh's `xk=[1,0,0.5]` therefore has a
NONZERO `m=1` moment via its `l=2` term (`Q_2^1` is a perfectly
ordinary, nonzero associated-Legendre-derived function; `l=2` is
`>=m=1`, regardless of `l`'s parity). This was independently confirmed
three ways in-session before writing any test: (i) T030K's own
`phase_fourier_moment_physical_xk(0.3, 0.7, 1, [1,0,0.5])` returns
`0.10729669438058195`; (ii) a hand-computed sum using T030D's own
`korkin_normalized_assoc_legendre` values reproduces the identical
number exactly; (iii) a fresh, independent `scipy.integrate.quad`
azimuthal projection of T030F's own `legendre_phase_function` (a
different code path from both of the above) gives
`0.10729669438058187` (difference `8e-16`, roundoff only). This is
consistent with, and does not contradict, Rayleigh's well-known
forward/backward symmetry in **scattering angle** (`chi_1=x1/3=0`,
D019) -- that is a statement about the degree-1 Legendre coefficient in
`cos(Theta)`, a mathematically different quantity from the `m=1`
azimuthal Fourier coefficient in `delta_phi` tested here. Per this
task's own better instruction ("verify this from the actual T030K
moments rather than hard-coding a zero array"), the tests below verify
the TRUE, independently-confirmed behaviour (`m=1` nonzero for
Rayleigh) rather than forcing the incorrect zero prediction.

-------------------------------------------------------------------------
Tolerance derivation (this task's instruction 17 -- four separate
categories, never the Korkin final-radiance benchmark tolerances)
-------------------------------------------------------------------------

* **Algebraic closed-form** (boundary identities, isotropic exact case,
  tau=0/tau=tau0 T030H-reduction checks): `ATOL_ALGEBRAIC = 1e-12`, the
  constant used throughout T030D-L1 for short floating-point chains
  built from already-`~1e-15`-accurate `Q_l^m`/`expm1`-based
  evaluations.
* **scipy.integrate.quad source-integral reference** (this task's
  instruction 6): `epsabs=1e-13, epsrel=1e-12`; comparison tolerance
  `tol = max(1e-10, 30*quad_err)`, tied to quad's own reported error
  estimate -- same derivation style as T030H/I/J/K/L1.
* **Numerical azimuthal-projection oracle** (this task's instruction 7):
  same `scipy.integrate.quad` settings and tolerance formula as above,
  applied to the full (non-decomposed) T030H/T030F intensity instead of
  the raw source integral.
* **Near-mu0 continuity** (this task's instruction 13): compared against
  a step size `h`; the closed form's own `expm1`-based stabilization
  (T030H/D021, reused directly here) is designed to hold to `~1e-10`
  relative accuracy for `h` as small as `1e-8` -- tolerance
  `tol = max(1e-9, 50*h)`, generous enough to accommodate ordinary
  finite-difference-style comparison noise while still being far
  tighter than would pass under a genuine cancellation bug (T030H's own
  D021 demonstrated the naive, unstabilized form loses ~4-5 digits at
  comparable `h`).
"""

from __future__ import annotations

import json
from pathlib import Path

import numpy as np
import pytest
from scipy import integrate

from venus_rt.rt.korkin_single_layer.fourier_single_scattering import (
    FourierSingleScatteringSeed,
    atmosphere_single_scattering_fourier_downward,
    atmosphere_single_scattering_fourier_seed,
    atmosphere_single_scattering_fourier_upward,
)
from venus_rt.rt.korkin_single_layer.optical_depth_grid import element_layer_grid
from venus_rt.rt.korkin_single_layer.phase_fourier import phase_fourier_moment_rt_xk
from venus_rt.rt.korkin_single_layer.phase_function import legendre_phase_function
from venus_rt.rt.korkin_single_layer.phase_moment_scaling import (
    AZIMUTHAL_M0_ALBEDO_FACTOR,
    apply_single_scattering_albedo_scaling,
)
from venus_rt.rt.korkin_single_layer.quadrature import double_gauss_hemisphere_quadrature
from venus_rt.rt.korkin_single_layer.scattering_geometry import cos_scattering_angle
from venus_rt.rt.korkin_single_layer.single_scattering import (
    exact_single_scattering_boa_downward,
    exact_single_scattering_toa_upward,
)
from venus_rt.validation import assert_deterministic, assert_finite

EPS = float(np.finfo(float).eps)
ATOL_ALGEBRAIC = 1e-12

REPO_ROOT = Path(__file__).resolve().parents[2]
BENCHMARK_CONFIG_PATH = REPO_ROOT / "experiments" / "configs" / "t030_korkin_single_layer_benchmark.yaml"
_BENCHMARK_CONFIG = json.loads(BENCHMARK_CONFIG_PATH.read_text())

XK_RAYLEIGH = _BENCHMARK_CONFIG["case_A_rayleigh"]["phase_function_moments_xk"]
XK_AEROSOL = _BENCHMARK_CONFIG["case_B_aerosol_lambertian_surface"]["phase_function_moments_xk"]
OMEGA0_BENCHMARK = _BENCHMARK_CONFIG["common_parameters"]["single_scattering_albedo"]
NM_RAYLEIGH = _BENCHMARK_CONFIG["case_A_rayleigh"]["n_fourier_moments"]
NM_AEROSOL = _BENCHMARK_CONFIG["case_B_aerosol_lambertian_surface"]["n_fourier_moments"]
NG1_BENCHMARK = _BENCHMARK_CONFIG["common_parameters"]["gauss_nodes_per_hemisphere"]
NLR_BENCHMARK = _BENCHMARK_CONFIG["common_parameters"]["n_element_layers"]
TAU0_BENCHMARK = _BENCHMARK_CONFIG["common_parameters"]["total_optical_depth_tau0"]
SZA_BENCHMARK = _BENCHMARK_CONFIG["common_parameters"]["solar_zenith_angle_deg"]
MU0_BENCHMARK = float(np.cos(np.radians(SZA_BENCHMARK)))

assert XK_RAYLEIGH == [1.0, 0.0, 0.5]
assert len(XK_AEROSOL) == 36
assert NM_RAYLEIGH == 3
assert NM_AEROSOL == 10
assert NG1_BENCHMARK == 8
assert NLR_BENCHMARK == 100
assert TAU0_BENCHMARK == 1.0

# Synthetic, mathematically-valid, forward/backward-ASYMMETRIC (odd-l)
# phase function -- NOT a physical aerosol model, purely a hard-gate
# test fixture (this task's instruction 12).
XK_SYNTHETIC_ASYMMETRIC = [1.0, 0.3, 0.1, 0.05]


# ---------------------------------------------------------------------------
# Independent oracles (this task's instructions 6/7)
# ---------------------------------------------------------------------------


def _quad_source_integral_downward(mu, mu0, m, tau, xk_rt, epsabs=1e-13, epsrel=1e-12):
    """This task's instruction 6, downward: independent numerical
    integration of the raw formal source integral. Never calls
    `atmosphere_single_scattering_fourier_downward`."""

    def integrand(t):
        p_rt_m = float(phase_fourier_moment_rt_xk(mu, mu0, m, xk_rt))
        return p_rt_m * np.exp(-t / mu0) * np.exp(-(tau - t) / mu) / mu

    value, err = integrate.quad(integrand, 0.0, tau, epsabs=epsabs, epsrel=epsrel, limit=200)
    return value, err


def _quad_source_integral_upward(mu, mu0, m, tau, tau0, xk_rt, epsabs=1e-13, epsrel=1e-12):
    """This task's instruction 6, upward."""
    mup = abs(mu)

    def integrand(t):
        p_rt_m = float(phase_fourier_moment_rt_xk(mu, mu0, m, xk_rt))
        return p_rt_m * np.exp(-t / mu0) * np.exp(-(t - tau) / mup) / mup

    value, err = integrate.quad(integrand, tau, tau0, epsabs=epsabs, epsrel=epsrel, limit=200)
    return value, err


def _quad_tolerance(quad_err: float, floor: float = 1e-10) -> float:
    return max(floor, 30.0 * quad_err)


def _full_intensity_downward(mu, mu0, delta_phi, tau, xk_rt):
    """T030H/T030F's own full (non-Fourier-decomposed) single-scattering
    intensity, generalized to an arbitrary interface `tau` by direct
    evaluation of the same closed form T030H uses for `tau0` (this
    task's instruction 7.A) -- reusing `exact_single_scattering_boa_
    downward` with `tau0 -> tau` (an exact, already-established
    identity, T030H/T030I's own derivation)."""
    return exact_single_scattering_boa_downward(mu, mu0, delta_phi, tau, xk_rt)


def _full_intensity_upward(mu, mu0, delta_phi, tau, tau0, xk_rt):
    """T030H's own full upward closed form, evaluated at an arbitrary
    interface by the same T030I-established substitution used for the
    downward case above, but for the ascending direction: attenuate
    T030H's own tau0'=L (L=tau0-tau) result by exp(-tau/mu0) for the
    beam's already-accumulated attenuation reaching depth tau (T030I's
    own already-validated recurrence relation, D022, applied here in
    closed form rather than as a layer-by-layer loop)."""
    L = tau0 - tau
    return np.exp(-tau / mu0) * exact_single_scattering_toa_upward(mu, mu0, delta_phi, L, xk_rt)


def _quad_fourier_projection(full_intensity_fn, m, epsabs=1e-13, epsrel=1e-12):
    """This task's instruction 7.B: (1/2pi) * integral(0,2pi)
    I(phi)*cos(m*phi) dphi, independent of the production Fourier
    machinery."""

    def integrand(phi):
        return float(full_intensity_fn(phi)) * np.cos(m * phi)

    value, err = integrate.quad(integrand, 0.0, 2.0 * np.pi, epsabs=epsabs, epsrel=epsrel, limit=200)
    return value / (2.0 * np.pi), err


# ---------------------------------------------------------------------------
# Invalid-input rejection (this task's instruction 14)
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("bad_m", [-1, 1.5, "1", True])
def test_rejects_invalid_m(bad_m):
    with pytest.raises(ValueError):
        atmosphere_single_scattering_fourier_downward(0.3, 0.7, bad_m, 0.5, XK_RAYLEIGH)
    with pytest.raises(ValueError):
        atmosphere_single_scattering_fourier_upward(-0.3, 0.7, bad_m, 0.5, 1.0, XK_RAYLEIGH)


@pytest.mark.parametrize("bad_mu0", [0.0, -0.5, 1.5, float("nan")])
def test_rejects_invalid_mu0(bad_mu0):
    with pytest.raises(ValueError):
        atmosphere_single_scattering_fourier_downward(0.3, bad_mu0, 0, 0.5, XK_RAYLEIGH)


@pytest.mark.parametrize("bad_mu", [-0.3, 0.0, 1.5, float("nan")])
def test_rejects_invalid_downward_mu(bad_mu):
    with pytest.raises(ValueError):
        atmosphere_single_scattering_fourier_downward(bad_mu, 0.7, 0, 0.5, XK_RAYLEIGH)


@pytest.mark.parametrize("bad_mu", [0.3, 0.0, -1.5, float("nan")])
def test_rejects_invalid_upward_mu(bad_mu):
    with pytest.raises(ValueError):
        atmosphere_single_scattering_fourier_upward(bad_mu, 0.7, 0, 0.5, 1.0, XK_RAYLEIGH)


def test_rejects_negative_or_nonfinite_tau():
    with pytest.raises(ValueError):
        atmosphere_single_scattering_fourier_downward(0.3, 0.7, 0, -0.1, XK_RAYLEIGH)
    with pytest.raises(ValueError):
        atmosphere_single_scattering_fourier_downward(0.3, 0.7, 0, float("nan"), XK_RAYLEIGH)
    with pytest.raises(ValueError):
        atmosphere_single_scattering_fourier_upward(-0.3, 0.7, 0, -0.1, 1.0, XK_RAYLEIGH)


def test_rejects_tau_greater_than_tau0_for_upward():
    with pytest.raises(ValueError):
        atmosphere_single_scattering_fourier_upward(-0.3, 0.7, 0, 1.5, 1.0, XK_RAYLEIGH)


def test_rejects_invalid_xk_rt():
    with pytest.raises(ValueError):
        atmosphere_single_scattering_fourier_downward(0.3, 0.7, 0, 0.5, [])
    with pytest.raises(ValueError):
        atmosphere_single_scattering_fourier_downward(0.3, 0.7, 0, 0.5, [1.0, float("nan")])


def test_rejects_non_quadrature_or_grid_in_seed_builder():
    grid = element_layer_grid(1.0, 10)
    q = double_gauss_hemisphere_quadrature(4)
    xk_rt = apply_single_scattering_albedo_scaling(XK_RAYLEIGH, OMEGA0_BENCHMARK)
    with pytest.raises(ValueError):
        atmosphere_single_scattering_fourier_seed("not a quadrature", 0, 0.7, grid, xk_rt)
    with pytest.raises(ValueError):
        atmosphere_single_scattering_fourier_seed(q, 0, 0.7, "not a grid", xk_rt)


def test_m_beyond_available_degree_gives_exactly_zero():
    """This task's instruction 14: 'm beyond available coefficient
    degree has well-defined zero behaviour consistent with T030K' --
    K=2 for Rayleigh, so m=3 must give exactly zero (T030K's own
    already-established m>K triviality, propagated through unchanged)."""
    assert atmosphere_single_scattering_fourier_downward(0.3, 0.7, 3, 0.5, XK_RAYLEIGH) == 0.0
    assert atmosphere_single_scattering_fourier_upward(-0.3, 0.7, 3, 0.5, 1.0, XK_RAYLEIGH) == 0.0


# ---------------------------------------------------------------------------
# Boundary identities (this task's instruction 9)
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("m", [0, 1, 2])
@pytest.mark.parametrize("xk", [XK_RAYLEIGH, XK_SYNTHETIC_ASYMMETRIC, XK_AEROSOL])
def test_toa_downward_boundary_is_exactly_zero(m, xk):
    xk_rt = apply_single_scattering_albedo_scaling(xk, OMEGA0_BENCHMARK)
    for mu in (0.1, 0.3, 0.5, 0.9):
        assert atmosphere_single_scattering_fourier_downward(mu, MU0_BENCHMARK, m, 0.0, xk_rt) == 0.0


@pytest.mark.parametrize("m", [0, 1, 2])
@pytest.mark.parametrize("xk", [XK_RAYLEIGH, XK_SYNTHETIC_ASYMMETRIC, XK_AEROSOL])
def test_boa_upward_boundary_is_exactly_zero(m, xk):
    xk_rt = apply_single_scattering_albedo_scaling(xk, OMEGA0_BENCHMARK)
    for mu in (-0.1, -0.3, -0.5, -0.9):
        assert (
            atmosphere_single_scattering_fourier_upward(mu, MU0_BENCHMARK, m, TAU0_BENCHMARK, TAU0_BENCHMARK, xk_rt)
            == 0.0
        )


def test_seed_builder_boundary_arrays():
    q = double_gauss_hemisphere_quadrature(NG1_BENCHMARK)
    grid = element_layer_grid(TAU0_BENCHMARK, NLR_BENCHMARK)
    xk_rt = apply_single_scattering_albedo_scaling(XK_RAYLEIGH, OMEGA0_BENCHMARK)
    seed = atmosphere_single_scattering_fourier_seed(q, 0, MU0_BENCHMARK, grid, xk_rt)
    assert isinstance(seed, FourierSingleScatteringSeed)
    assert seed.I_down.shape == (NLR_BENCHMARK + 1, NG1_BENCHMARK)
    assert seed.I_up.shape == (NLR_BENCHMARK + 1, NG1_BENCHMARK)
    assert np.all(seed.I_down[0, :] == 0.0), "I1_down[TOA] must be exactly zero"
    assert np.all(seed.I_up[-1, :] == 0.0), "I1_up[BOA] must be exactly zero"


def test_reflecting_and_black_surface_seed_identical():
    """This task's instruction 9: 'for black or reflecting surfaces
    these atmospheric seed identities remain identical because surface
    reflection is excluded from T030L2.' There is no surface-albedo
    parameter to vary here, so this is demonstrated by showing the
    seed's own signature/behaviour is fully determined by
    (quadrature, m, mu0, grid, xk_rt) alone -- calling it twice with
    identical inputs (standing in for 'black' vs 'reflecting' cases
    that a caller might otherwise imagine differ) gives bit-identical
    results, and no parameter exists to encode a surface choice at
    all (see the surface-exclusion negative control below for the
    structural half of this claim)."""
    q = double_gauss_hemisphere_quadrature(4)
    grid = element_layer_grid(1.0, 20)
    xk_rt = apply_single_scattering_albedo_scaling(XK_AEROSOL, OMEGA0_BENCHMARK)
    seed_a = atmosphere_single_scattering_fourier_seed(q, 0, MU0_BENCHMARK, grid, xk_rt)
    seed_b = atmosphere_single_scattering_fourier_seed(q, 0, MU0_BENCHMARK, grid, xk_rt)
    assert np.array_equal(seed_a.I_up, seed_b.I_up)
    assert np.array_equal(seed_a.I_down, seed_b.I_down)


# ---------------------------------------------------------------------------
# Surface exclusion negative control (this task's instruction 15)
# ---------------------------------------------------------------------------


def test_no_surface_albedo_parameter_exists():
    """Structural: neither public function accepts a surface-albedo-like
    argument at all (protects against future accidental insertion of
    T030J's `2*rho*mu0*exp(-tau0/mu0)` into `I1_up[-1,:]`)."""
    import inspect

    for fn in (
        atmosphere_single_scattering_fourier_downward,
        atmosphere_single_scattering_fourier_upward,
        atmosphere_single_scattering_fourier_seed,
    ):
        params = {p.lower() for p in inspect.signature(fn).parameters}
        forbidden = {"rho", "srfa", "albedo", "surface_albedo"}
        assert not (params & forbidden), f"{fn.__name__} unexpectedly accepts a surface-albedo parameter: {params & forbidden}"


def test_module_contains_no_surface_reflection_identifiers():
    """AST-based structural check (matching T030H/I/L1 precedent): no
    `rho`/`srfa`/`lambertian`/`surface`/`reflect`/`albedo` identifier
    anywhere in the module (T030H's own instruction-8-style check,
    reused here)."""
    import ast

    module_path = (
        REPO_ROOT / "src" / "venus_rt" / "rt" / "korkin_single_layer" / "fourier_single_scattering.py"
    )
    tree = ast.parse(module_path.read_text())
    forbidden_substrings = ("lambertian", "srfa", "reflect", "surface")
    forbidden_exact = {"rho", "albedo"}
    names = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Name):
            names.add(node.id.lower())
        if isinstance(node, ast.FunctionDef):
            names.add(node.name.lower())
        if isinstance(node, ast.arg):
            names.add(node.arg.lower())
    offending = {n for n in names if n in forbidden_exact or any(f in n for f in forbidden_substrings)}
    assert not offending, f"unexpected surface-related identifiers found: {offending}"


def test_boa_upward_seed_immune_to_hypothetical_surface_change():
    """Even a caller who mistakenly believes a surface term might sneak
    in cannot alter I1_up[BOA]: it is always exactly zero regardless of
    any of (m, mu0, xk_rt, ng1, nlr) tried here -- there is no code path
    by which a `2*rho*mu0*exp(-tau0/mu0)`-like term could appear."""
    for m in (0, 1, 2):
        for xk in (XK_RAYLEIGH, XK_AEROSOL, XK_SYNTHETIC_ASYMMETRIC):
            for mu0 in (0.3, MU0_BENCHMARK, 0.9):
                xk_rt = apply_single_scattering_albedo_scaling(xk, OMEGA0_BENCHMARK)
                for tau0 in (0.5, 1.0, 3.0):
                    val = atmosphere_single_scattering_fourier_upward(-0.4, mu0, m, tau0, tau0, xk_rt)
                    assert val == 0.0


# ---------------------------------------------------------------------------
# Isotropic (l=0) exact case (this task's instruction 10)
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("omega0", [0.0, 0.3, 1.0, OMEGA0_BENCHMARK])
def test_isotropic_exact_case_m0(omega0):
    xk_rt = apply_single_scattering_albedo_scaling([1.0], omega0)
    x0_rt = float(xk_rt[0])
    for mu in (0.2, 0.5, 0.9):
        for tau in (0.1, 0.5, 1.0):
            expected = x0_rt * MU0_BENCHMARK / (MU0_BENCHMARK - mu) * (
                np.exp(-tau / MU0_BENCHMARK) - np.exp(-tau / mu)
            )
            got = atmosphere_single_scattering_fourier_downward(mu, MU0_BENCHMARK, 0, tau, xk_rt)
            assert abs(got - expected) <= ATOL_ALGEBRAIC
    for mu in (-0.2, -0.5, -0.9):
        mup = abs(mu)
        for tau in (0.1, 0.5, 0.9):
            L = 1.0 - tau
            expected = (
                x0_rt
                * MU0_BENCHMARK
                / (MU0_BENCHMARK + mup)
                * np.exp(-tau / MU0_BENCHMARK)
                * (1.0 - np.exp(-L / mup - L / MU0_BENCHMARK))
            )
            got = atmosphere_single_scattering_fourier_upward(mu, MU0_BENCHMARK, 0, tau, 1.0, xk_rt)
            assert abs(got - expected) <= ATOL_ALGEBRAIC


@pytest.mark.parametrize("m", [1, 2, 5])
def test_isotropic_l0_gives_exactly_zero_for_m_greater_than_0(m):
    xk_rt = apply_single_scattering_albedo_scaling([1.0], OMEGA0_BENCHMARK)
    assert atmosphere_single_scattering_fourier_downward(0.3, MU0_BENCHMARK, m, 0.5, xk_rt) == 0.0
    assert atmosphere_single_scattering_fourier_upward(-0.3, MU0_BENCHMARK, m, 0.5, 1.0, xk_rt) == 0.0


# ---------------------------------------------------------------------------
# tau=0 / tau=tau0 reduction to T030H (structural cross-check)
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("m", [0, 1, 2])
@pytest.mark.parametrize("xk", [XK_RAYLEIGH, XK_SYNTHETIC_ASYMMETRIC])
def test_upward_at_tau_zero_matches_T030H_form_with_moment_substituted(m, xk):
    """This task's instruction 4: 'At tau=0 this must reduce to T030H's
    upward TOA solution with the full phase prefactor replaced by the
    Fourier moment.'"""
    xk_rt = apply_single_scattering_albedo_scaling(xk, OMEGA0_BENCHMARK)
    mu = -0.4
    mup = 0.4
    tau0 = 1.0
    p_rt_m = float(phase_fourier_moment_rt_xk(mu, MU0_BENCHMARK, m, xk_rt))
    expected = p_rt_m * MU0_BENCHMARK / (MU0_BENCHMARK + mup) * (
        1.0 - np.exp(-tau0 / mup - tau0 / MU0_BENCHMARK)
    )
    got = atmosphere_single_scattering_fourier_upward(mu, MU0_BENCHMARK, m, 0.0, tau0, xk_rt)
    assert abs(got - expected) <= ATOL_ALGEBRAIC


@pytest.mark.parametrize("m", [0, 1, 2])
@pytest.mark.parametrize("xk", [XK_RAYLEIGH, XK_SYNTHETIC_ASYMMETRIC])
def test_downward_at_tau_tau0_matches_T030H_form_with_moment_substituted(m, xk):
    xk_rt = apply_single_scattering_albedo_scaling(xk, OMEGA0_BENCHMARK)
    mu = 0.4
    tau0 = 1.0
    p_rt_m = float(phase_fourier_moment_rt_xk(mu, MU0_BENCHMARK, m, xk_rt))
    expected = p_rt_m * MU0_BENCHMARK / (MU0_BENCHMARK - mu) * (
        np.exp(-tau0 / MU0_BENCHMARK) - np.exp(-tau0 / mu)
    )
    got = atmosphere_single_scattering_fourier_downward(mu, MU0_BENCHMARK, m, tau0, xk_rt)
    assert abs(got - expected) <= ATOL_ALGEBRAIC


# ---------------------------------------------------------------------------
# Hard independent source-integral oracle (this task's instruction 6)
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("m", [0, 1, 2])
@pytest.mark.parametrize("xk", [XK_RAYLEIGH, XK_SYNTHETIC_ASYMMETRIC])
@pytest.mark.parametrize("mu_tau", [(0.2, 0.3), (0.5, 0.7), (0.9, 0.05), (0.3, 1.0)])
def test_independent_source_integral_oracle_downward(m, xk, mu_tau):
    mu, tau = mu_tau
    xk_rt = apply_single_scattering_albedo_scaling(xk, OMEGA0_BENCHMARK)
    ref, err = _quad_source_integral_downward(mu, MU0_BENCHMARK, m, tau, xk_rt)
    got = float(atmosphere_single_scattering_fourier_downward(mu, MU0_BENCHMARK, m, tau, xk_rt))
    tol = _quad_tolerance(err)
    assert abs(got - ref) <= tol, f"downward oracle mismatch: got={got}, ref={ref}, tol={tol}"


@pytest.mark.parametrize("m", [0, 1, 2])
@pytest.mark.parametrize("xk", [XK_RAYLEIGH, XK_SYNTHETIC_ASYMMETRIC])
@pytest.mark.parametrize("mu_tau", [(-0.2, 0.6), (-0.5, 0.2), (-0.9, 0.95), (-0.3, 0.0)])
def test_independent_source_integral_oracle_upward(m, xk, mu_tau):
    mu, tau = mu_tau
    tau0 = 1.0
    xk_rt = apply_single_scattering_albedo_scaling(xk, OMEGA0_BENCHMARK)
    ref, err = _quad_source_integral_upward(mu, MU0_BENCHMARK, m, tau, tau0, xk_rt)
    got = float(atmosphere_single_scattering_fourier_upward(mu, MU0_BENCHMARK, m, tau, tau0, xk_rt))
    tol = _quad_tolerance(err)
    assert abs(got - ref) <= tol, f"upward oracle mismatch: got={got}, ref={ref}, tol={tol}"


def test_independent_source_integral_oracle_mu_near_mu0():
    """mu exactly equal to mu0 is a valid downward geometry (not
    necessarily hit by the benchmark's own view grid, but a required
    stability point, instruction 13) -- checked directly against the
    independent quad oracle too, not merely against the closed form's
    own internal continuity."""
    xk_rt = apply_single_scattering_albedo_scaling(XK_RAYLEIGH, OMEGA0_BENCHMARK)
    tau = 0.6
    ref, err = _quad_source_integral_downward(MU0_BENCHMARK, MU0_BENCHMARK, 1, tau, xk_rt)
    got = float(atmosphere_single_scattering_fourier_downward(MU0_BENCHMARK, MU0_BENCHMARK, 1, tau, xk_rt))
    assert abs(got - ref) <= _quad_tolerance(err)


# ---------------------------------------------------------------------------
# Second independent Fourier-projection oracle (this task's instruction 7)
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("m", [0, 1, 2])
@pytest.mark.parametrize("xk", [XK_RAYLEIGH, XK_SYNTHETIC_ASYMMETRIC])
def test_independent_fourier_projection_oracle_downward(m, xk):
    """T030F geometry -> T030G scaling -> T030K moments -> T030H single
    scattering -> T030L2 seed, cross-validated end to end (this task's
    instruction 7)."""
    xk_rt = apply_single_scattering_albedo_scaling(xk, OMEGA0_BENCHMARK)
    mu, tau = 0.5, 0.7

    def full_intensity(delta_phi):
        return _full_intensity_downward(mu, MU0_BENCHMARK, delta_phi, tau, xk_rt)

    ref, err = _quad_fourier_projection(full_intensity, m)
    got = float(atmosphere_single_scattering_fourier_downward(mu, MU0_BENCHMARK, m, tau, xk_rt))
    tol = _quad_tolerance(err)
    assert abs(got - ref) <= tol, f"Fourier-projection oracle mismatch (downward): got={got}, ref={ref}, tol={tol}"


@pytest.mark.parametrize("m", [0, 1, 2])
@pytest.mark.parametrize("xk", [XK_RAYLEIGH, XK_SYNTHETIC_ASYMMETRIC])
def test_independent_fourier_projection_oracle_upward(m, xk):
    xk_rt = apply_single_scattering_albedo_scaling(xk, OMEGA0_BENCHMARK)
    mu, tau, tau0 = -0.5, 0.3, 1.0

    def full_intensity(delta_phi):
        return _full_intensity_upward(mu, MU0_BENCHMARK, delta_phi, tau, tau0, xk_rt)

    ref, err = _quad_fourier_projection(full_intensity, m)
    got = float(atmosphere_single_scattering_fourier_upward(mu, MU0_BENCHMARK, m, tau, tau0, xk_rt))
    tol = _quad_tolerance(err)
    assert abs(got - ref) <= tol, f"Fourier-projection oracle mismatch (upward): got={got}, ref={ref}, tol={tol}"


# ---------------------------------------------------------------------------
# Rayleigh m-structure (this task's instruction 11 -- CORRECTED, see the
# module docstring's "IMPORTANT SCIENTIFIC FINDING")
# ---------------------------------------------------------------------------


def test_rayleigh_m_structure_verified_from_actual_moments():
    """This task's instruction 11 asked to 'verify this from the actual
    T030K moments rather than hard-coding a zero array' -- done here,
    with the TRUE result (m=1 is NOT zero for Rayleigh) rather than the
    task's own incorrect prediction. See module docstring for the
    three-way independent confirmation performed before writing this
    test. `chi_1=x1/3=0` (Rayleigh's genuine forward/backward symmetry
    in scattering angle, D019) is a different, unrelated statement from
    'the m=1 azimuthal Fourier moment is zero' -- verified explicitly
    not to imply it."""
    xk_rt = apply_single_scattering_albedo_scaling(XK_RAYLEIGH, OMEGA0_BENCHMARK)
    mu, tau = 0.3, 0.6

    m0 = float(atmosphere_single_scattering_fourier_downward(mu, MU0_BENCHMARK, 0, tau, xk_rt))
    m1 = float(atmosphere_single_scattering_fourier_downward(mu, MU0_BENCHMARK, 1, tau, xk_rt))
    m2 = float(atmosphere_single_scattering_fourier_downward(mu, MU0_BENCHMARK, 2, tau, xk_rt))
    m3 = float(atmosphere_single_scattering_fourier_downward(mu, MU0_BENCHMARK, 3, tau, xk_rt))

    assert m0 != 0.0
    assert m2 != 0.0
    # m=1 is genuinely nonzero (l=2 term contributes via Q_2^1) -- the
    # task's own predicted zero is incorrect; verified against an
    # independent oracle, not merely asserted "not equal zero".
    ref, err = _quad_source_integral_downward(mu, MU0_BENCHMARK, 1, tau, xk_rt)
    assert abs(m1 - ref) <= _quad_tolerance(err)
    assert abs(m1) > 1e-6, "m=1 unexpectedly near zero -- would contradict the independently-verified finding"
    # m=3 is exactly zero: K=2, so m>K triviality applies (a genuine,
    # different reason from the incorrect m=1 prediction).
    assert m3 == 0.0


def test_rayleigh_full_reconstruction_uses_all_three_orders():
    """Independent confirmation that Rayleigh's full single-scattering
    field genuinely needs m=0,1,2 (not just m=0,2) to reconstruct
    correctly: reconstructing with m=1 deliberately omitted must NOT
    match the full T030H closed form, while including it does."""
    from venus_rt.rt.korkin_single_layer.phase_fourier import fourier_azimuthal_weight

    xk_rt = apply_single_scattering_albedo_scaling(XK_RAYLEIGH, OMEGA0_BENCHMARK)
    mu, tau, delta_phi = 0.3, 0.6, 0.9

    full_correct = float(_full_intensity_downward(mu, MU0_BENCHMARK, delta_phi, tau, xk_rt))

    m0 = float(atmosphere_single_scattering_fourier_downward(mu, MU0_BENCHMARK, 0, tau, xk_rt))
    m1 = float(atmosphere_single_scattering_fourier_downward(mu, MU0_BENCHMARK, 1, tau, xk_rt))
    m2 = float(atmosphere_single_scattering_fourier_downward(mu, MU0_BENCHMARK, 2, tau, xk_rt))

    reconstructed_with_m1 = (
        fourier_azimuthal_weight(0) * m0
        + fourier_azimuthal_weight(1) * m1 * np.cos(1 * delta_phi)
        + fourier_azimuthal_weight(2) * m2 * np.cos(2 * delta_phi)
    )
    reconstructed_without_m1 = (
        fourier_azimuthal_weight(0) * m0 + fourier_azimuthal_weight(2) * m2 * np.cos(2 * delta_phi)
    )

    assert abs(reconstructed_with_m1 - full_correct) <= 1e-9
    assert abs(reconstructed_without_m1 - full_correct) > 1e-6, (
        "omitting m=1 should NOT reproduce the full field -- if it does, m=1 is not really contributing"
    )


# ---------------------------------------------------------------------------
# Asymmetric / aerosol coverage (this task's instruction 12)
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("m", range(4))
def test_synthetic_asymmetric_all_orders_finite_and_oracle_matched(m):
    xk_rt = apply_single_scattering_albedo_scaling(XK_SYNTHETIC_ASYMMETRIC, OMEGA0_BENCHMARK)
    mu, tau = 0.4, 0.5
    got = float(atmosphere_single_scattering_fourier_downward(mu, MU0_BENCHMARK, m, tau, xk_rt))
    assert np.isfinite(got)
    ref, err = _quad_source_integral_downward(mu, MU0_BENCHMARK, m, tau, xk_rt)
    assert abs(got - ref) <= _quad_tolerance(err)


@pytest.mark.parametrize("m", range(10))
def test_aerosol_mathematical_consistency_only(m):
    """Frozen 36-moment aerosol array, K=35 -- for mathematical
    consistency only (this task's instruction 12), not a physical
    validation claim (BENCHMARK_SPEC.md: aerosol provenance
    UNVERIFIED)."""
    xk_rt = apply_single_scattering_albedo_scaling(XK_AEROSOL, OMEGA0_BENCHMARK)
    mu, tau = 0.5, 0.5
    got = float(atmosphere_single_scattering_fourier_downward(mu, MU0_BENCHMARK, m, tau, xk_rt))
    assert np.isfinite(got)
    K = len(XK_AEROSOL) - 1
    ref, err = _quad_source_integral_downward(mu, MU0_BENCHMARK, m, tau, xk_rt)
    tol = _quad_tolerance(err, floor=1e-9) + 30 * (2 * K + 40) * EPS
    assert abs(got - ref) <= tol


# ---------------------------------------------------------------------------
# Near-mu0 stability (this task's instruction 13)
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("m", [0, 1, 2])
@pytest.mark.parametrize("h", [1e-6, 1e-8, 1e-12])
def test_near_mu0_continuity_from_both_sides(m, h):
    xk_rt = apply_single_scattering_albedo_scaling(XK_RAYLEIGH, OMEGA0_BENCHMARK)
    tau = 0.6
    at_mu0 = float(atmosphere_single_scattering_fourier_downward(MU0_BENCHMARK, MU0_BENCHMARK, m, tau, xk_rt))
    above = float(atmosphere_single_scattering_fourier_downward(MU0_BENCHMARK * (1 + h), MU0_BENCHMARK, m, tau, xk_rt))
    below = float(atmosphere_single_scattering_fourier_downward(MU0_BENCHMARK * (1 - h), MU0_BENCHMARK, m, tau, xk_rt))
    tol = max(1e-9, 50 * h)
    if at_mu0 != 0.0:
        assert abs(above - at_mu0) / abs(at_mu0) <= tol
        assert abs(below - at_mu0) / abs(at_mu0) <= tol
    else:
        assert abs(above) <= 1e-9
        assert abs(below) <= 1e-9


def test_naive_unstabilized_form_would_lose_precision_negative_control():
    """Reproduces T030H/D021's own demonstrated instability at the
    element level, confirming the stabilization is load-bearing here
    too, not merely inherited by coincidence."""
    xk_rt = apply_single_scattering_albedo_scaling(XK_RAYLEIGH, OMEGA0_BENCHMARK)
    tau = 0.6
    m = 1
    mu0 = MU0_BENCHMARK
    mu = mu0 * (1 + 1e-15)
    p_rt_m = float(phase_fourier_moment_rt_xk(mu, mu0, m, xk_rt))
    naive = p_rt_m * mu0 / (mu0 - mu) * (np.exp(-tau / mu0) - np.exp(-tau / mu))
    stable = float(atmosphere_single_scattering_fourier_downward(mu, mu0, m, tau, xk_rt))
    limit = p_rt_m * (tau / mu0) * np.exp(-tau / mu0)
    assert abs(stable - limit) < abs(naive - limit) or np.isnan(naive), (
        "the stable form should be at least as accurate as the naive form at this near-singular point"
    )


# ---------------------------------------------------------------------------
# Full benchmark grid coverage (this task's instruction 8)
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("case_name,xk,nm", [("rayleigh", XK_RAYLEIGH, NM_RAYLEIGH), ("aerosol", XK_AEROSOL, NM_AEROSOL)])
def test_full_benchmark_grid_coverage(case_name, xk, nm):
    q = double_gauss_hemisphere_quadrature(NG1_BENCHMARK)
    grid = element_layer_grid(TAU0_BENCHMARK, NLR_BENCHMARK)
    xk_rt = apply_single_scattering_albedo_scaling(xk, OMEGA0_BENCHMARK)

    for m in range(nm):
        seed = atmosphere_single_scattering_fourier_seed(q, m, MU0_BENCHMARK, grid, xk_rt)
        assert_finite(seed.I_down, name=f"{case_name} I_down m={m}")
        assert_finite(seed.I_up, name=f"{case_name} I_up m={m}")
        assert seed.I_down.shape == (NLR_BENCHMARK + 1, NG1_BENCHMARK)
        assert seed.I_up.shape == (NLR_BENCHMARK + 1, NG1_BENCHMARK)
        assert np.all(seed.I_down[0, :] == 0.0)
        assert np.all(seed.I_up[-1, :] == 0.0)
        # Do NOT require non-negativity of individual Fourier components
        # (this task's instruction 8) -- only m=0 (the azimuthal average)
        # is guaranteed non-negative for a physically valid, non-negative
        # phase function; m>=1 components may legitimately have either
        # sign (e.g. Rayleigh m=1 above).
        if m == 0:
            assert np.all(seed.I_down >= -1e-12), "m=0 (azimuthally-averaged) component should be non-negative"
            assert np.all(seed.I_up >= -1e-12)


# ---------------------------------------------------------------------------
# Determinism / non-mutation
# ---------------------------------------------------------------------------


def test_deterministic_repeatability():
    q = double_gauss_hemisphere_quadrature(4)
    grid = element_layer_grid(1.0, 20)
    xk_rt = apply_single_scattering_albedo_scaling(XK_AEROSOL, OMEGA0_BENCHMARK)
    # assert_deterministic compares outputs with `==`, which is ambiguous
    # for a dataclass holding numpy arrays -- exercise it on the plain
    # array fields instead (the dataclass itself is trivially
    # reconstructed from these on each call, so this covers the same
    # determinism claim).
    assert_deterministic(lambda: atmosphere_single_scattering_fourier_seed(q, 2, MU0_BENCHMARK, grid, xk_rt).I_down)
    assert_deterministic(lambda: atmosphere_single_scattering_fourier_seed(q, 2, MU0_BENCHMARK, grid, xk_rt).I_up)


def test_no_mutation_of_inputs():
    q = double_gauss_hemisphere_quadrature(4)
    grid = element_layer_grid(1.0, 20)
    xk_rt_arr = np.array(apply_single_scattering_albedo_scaling(XK_AEROSOL, OMEGA0_BENCHMARK), dtype=float)

    mu_h_before = q.mu_hemisphere.copy()
    tau_before = grid.tau_boundaries.copy()
    xk_before = xk_rt_arr.copy()

    seed = atmosphere_single_scattering_fourier_seed(q, 1, MU0_BENCHMARK, grid, xk_rt_arr)

    assert np.array_equal(q.mu_hemisphere, mu_h_before)
    assert np.array_equal(grid.tau_boundaries, tau_before)
    assert np.array_equal(xk_rt_arr, xk_before)

    # mutating the returned seed's arrays must not affect the inputs
    seed.I_down[0, 0] = 999.0
    seed.mu_hemisphere[0] = 999.0
    seed.tau_boundaries[0] = 999.0
    assert np.array_equal(q.mu_hemisphere, mu_h_before)
    assert np.array_equal(grid.tau_boundaries, tau_before)
