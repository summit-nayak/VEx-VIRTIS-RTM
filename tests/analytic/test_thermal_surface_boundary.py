"""T110: exact-mathematics validation of the opaque Lambertian thermal
surface-boundary condition (`venus_rt.rt.thermal.surface_boundary`,
TASK_QUEUE.md T110, DECISIONS.md D050).

**No Planck function exists anywhere in this module or its tests.**
`B_surface` is always a plain caller-supplied array. Every comparison
here is against: (a) analytic Kirchhoff/detailed-balance limits (black
surface, perfect reflector, no-downwelling, isothermal equilibrium); (b)
an independent hand-derived analytic quadrature oracle for a polynomial
angular field; (c) explicit negative controls (wrong Kirchhoff relation,
`/(2*pi)` normalization leakage) that must detectably fail; (d)
structural/architectural checks (no solar/Korkin normalization symbol,
no Planck/Boltzmann constant, importable from this module); (e) an
end-to-end bridge with the already-validated T100 non-scattering thermal
solver (`absorption_only.py`).
"""

from __future__ import annotations

import numpy as np
import pytest

from venus_rt.rt.korkin_single_layer.quadrature import double_gauss_hemisphere_quadrature
from venus_rt.rt.thermal.absorption_only import (
    thermal_absorption_downward,
    thermal_absorption_upward,
)
from venus_rt.rt.thermal.surface_boundary import (
    ThermalSurfaceBoundaryResult,
    hemispheric_downward_flux,
    lambertian_thermal_surface_from_flux,
    lambertian_thermal_surface_from_quadrature,
)
from venus_rt.validation import assert_deterministic

ATOL = 1e-12
ATOL_QUAD = 1e-10


# ---------------------------------------------------------------------------
# Domain validation (this task's own instructions 25/26)
# ---------------------------------------------------------------------------


def test_rejects_epsilon_out_of_range():
    B = np.array([1.0])
    F = np.array([0.5])
    with pytest.raises(ValueError):
        lambertian_thermal_surface_from_flux(-0.1, B, F)
    with pytest.raises(ValueError):
        lambertian_thermal_surface_from_flux(1.1, B, F)


def test_rejects_nonfinite_epsilon():
    B = np.array([1.0])
    F = np.array([0.5])
    with pytest.raises(ValueError):
        lambertian_thermal_surface_from_flux(np.nan, B, F)
    with pytest.raises(ValueError):
        lambertian_thermal_surface_from_flux(np.inf, B, F)


def test_rejects_epsilon_shape_mismatch():
    B = np.array([1.0, 2.0, 3.0])
    F = np.array([0.5, 0.5, 0.5])
    with pytest.raises(ValueError):
        lambertian_thermal_surface_from_flux(np.array([0.2, 0.5]), B, F)


def test_rejects_negative_B_surface():
    with pytest.raises(ValueError):
        lambertian_thermal_surface_from_flux(0.5, np.array([-1.0]), np.array([0.5]))


def test_rejects_negative_F_down():
    with pytest.raises(ValueError):
        lambertian_thermal_surface_from_flux(0.5, np.array([1.0]), np.array([-0.5]))


def test_rejects_nonfinite_B_surface_or_F_down():
    with pytest.raises(ValueError):
        lambertian_thermal_surface_from_flux(0.5, np.array([np.nan]), np.array([0.5]))
    with pytest.raises(ValueError):
        lambertian_thermal_surface_from_flux(0.5, np.array([1.0]), np.array([np.inf]))


def test_rejects_F_down_shape_mismatch():
    with pytest.raises(ValueError):
        lambertian_thermal_surface_from_flux(0.5, np.array([1.0, 2.0]), np.array([0.5]))


def test_quadrature_rejects_negative_I_down():
    q = double_gauss_hemisphere_quadrature(4)
    I_down = -np.ones((4, 1))
    with pytest.raises(ValueError):
        lambertian_thermal_surface_from_quadrature(0.5, np.array([1.0]), q.mu_hemisphere, q.w_hemisphere, I_down)


def test_quadrature_rejects_mu_out_of_hemisphere_range():
    w = np.array([0.5, 0.5])
    I_down = np.ones((2, 1))
    with pytest.raises(ValueError):
        lambertian_thermal_surface_from_quadrature(0.5, np.array([1.0]), np.array([0.0, 0.5]), w, I_down)
    with pytest.raises(ValueError):
        lambertian_thermal_surface_from_quadrature(0.5, np.array([1.0]), np.array([-0.2, 0.5]), w, I_down)
    with pytest.raises(ValueError):
        lambertian_thermal_surface_from_quadrature(0.5, np.array([1.0]), np.array([0.3, 1.5]), w, I_down)


def test_quadrature_rejects_weights_not_summing_to_one():
    mu = np.array([0.3, 0.7])
    w = np.array([0.5, 0.7])  # sums to 1.2, not 1
    I_down = np.ones((2, 1))
    with pytest.raises(ValueError):
        lambertian_thermal_surface_from_quadrature(0.5, np.array([1.0]), mu, w, I_down)


def test_quadrature_rejects_nonpositive_weights():
    mu = np.array([0.3, 0.7])
    w = np.array([0.0, 1.0])
    I_down = np.ones((2, 1))
    with pytest.raises(ValueError):
        lambertian_thermal_surface_from_quadrature(0.5, np.array([1.0]), mu, w, I_down)


def test_quadrature_rejects_wrong_I_down_shape():
    q = double_gauss_hemisphere_quadrature(4)
    with pytest.raises(ValueError):
        lambertian_thermal_surface_from_quadrature(
            0.5, np.array([1.0]), q.mu_hemisphere, q.w_hemisphere, np.ones((3, 1))
        )


# ---------------------------------------------------------------------------
# Black-surface limit (this task's own instruction 7)
# ---------------------------------------------------------------------------


def test_black_surface_limit_flux_api():
    B = np.array([2.5, 7.1, 0.0])
    for F_down in (np.array([0.0, 0.0, 0.0]), np.array([1.0, 5.0, 100.0]), np.array([50.0, 0.1, 3.0])):
        r = lambertian_thermal_surface_from_flux(1.0, B, F_down)
        assert r.rho == pytest.approx(np.zeros(3), abs=ATOL)
        assert r.I_up_surface == pytest.approx(B, abs=ATOL)


def test_black_surface_limit_quadrature_api():
    q = double_gauss_hemisphere_quadrature(6)
    B = np.array([3.3])
    rng = np.random.default_rng(1)
    I_down = rng.uniform(0.0, 10.0, size=(6, 1))
    r = lambertian_thermal_surface_from_quadrature(1.0, B, q.mu_hemisphere, q.w_hemisphere, I_down)
    assert r.I_up_surface == pytest.approx(B, abs=ATOL)


# ---------------------------------------------------------------------------
# Perfectly reflecting limit (this task's own instruction 8)
# ---------------------------------------------------------------------------


def test_perfect_reflector_limit_flux_api():
    B = np.array([9.0, 4.0])  # must not affect the result
    F_down = np.array([3.14159, 6.0])
    r = lambertian_thermal_surface_from_flux(0.0, B, F_down)
    assert r.rho == pytest.approx(np.ones(2), abs=ATOL)
    assert r.I_up_surface == pytest.approx(F_down / np.pi, abs=ATOL)


def test_perfect_reflector_limit_quadrature_api():
    q = double_gauss_hemisphere_quadrature(6)
    B = np.array([123.0])  # must not affect the result
    rng = np.random.default_rng(2)
    I_down = rng.uniform(0.0, 5.0, size=(6, 1))
    r = lambertian_thermal_surface_from_quadrature(0.0, B, q.mu_hemisphere, q.w_hemisphere, I_down)
    expected = 2.0 * ((q.w_hemisphere * q.mu_hemisphere) @ I_down)
    assert r.I_up_surface == pytest.approx(expected, abs=ATOL)


# ---------------------------------------------------------------------------
# No-downwelling limit (this task's own instruction 9)
# ---------------------------------------------------------------------------


def test_no_downwelling_limit():
    B = np.array([5.0, 2.0, 0.0])
    F_down = np.array([0.0, 0.0, 0.0])
    for eps in (0.0, 0.2, 0.5, 0.8, 1.0):
        r = lambertian_thermal_surface_from_flux(eps, B, F_down)
        assert r.I_up_surface == pytest.approx(eps * B, abs=ATOL)


# ---------------------------------------------------------------------------
# Isothermal equilibrium (this task's own instructions 10/11) -- the
# strongest Kirchhoff/detailed-balance invariant
# ---------------------------------------------------------------------------


def test_isothermal_equilibrium_flux_api():
    B = np.array([1.0, 4.4, 273.15])
    F_down = np.pi * B  # isotropic field equal to B everywhere
    max_err = 0.0
    for eps in (0.0, 0.13, 0.25, 0.5, 0.77, 1.0):
        r = lambertian_thermal_surface_from_flux(eps, B, F_down)
        max_err = max(max_err, float(np.max(np.abs(r.I_up_surface - B))))
    assert max_err < ATOL


def test_isothermal_equilibrium_quadrature_api():
    B = np.array([2.5])
    max_err = 0.0
    for ng1 in (1, 2, 4, 8):
        q = double_gauss_hemisphere_quadrature(ng1)
        I_down = np.tile(B, (ng1, 1))  # constant isotropic field I_down_j = B
        F_down = hemispheric_downward_flux(q.mu_hemisphere, q.w_hemisphere, I_down)
        assert F_down == pytest.approx(np.pi * B, abs=ATOL_QUAD)  # instruction 11
        for eps in (0.0, 0.3, 0.6, 1.0):
            r = lambertian_thermal_surface_from_quadrature(eps, B, q.mu_hemisphere, q.w_hemisphere, I_down)
            max_err = max(max_err, float(np.max(np.abs(r.I_up_surface - B))))
    assert max_err < ATOL_QUAD


# ---------------------------------------------------------------------------
# Angular-quadrature convergence against an independent analytic oracle
# (this task's own instruction 22)
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("a,b,c", [(1.0, 2.0, 3.0), (0.5, 0.0, 4.0), (2.0, 1.5, 0.0)])
def test_flux_quadrature_convergence_against_analytic_oracle(a, b, c):
    """I(mu) = a + b*mu + c*mu^2 -> F_down_exact = 2*pi*(a/2 + b/3 + c/4)
    (hand-derived from F_down = 2*pi*integral_0^1 mu*I(mu) dmu)."""
    F_exact = 2.0 * np.pi * (a / 2.0 + b / 3.0 + c / 4.0)

    errors = []
    for ng1 in (1, 2, 3, 5, 8):
        q = double_gauss_hemisphere_quadrature(ng1)
        I_down = (a + b * q.mu_hemisphere + c * q.mu_hemisphere**2).reshape(-1, 1)
        F_num = hemispheric_downward_flux(q.mu_hemisphere, q.w_hemisphere, I_down)
        errors.append(abs(float(F_num[0]) - F_exact))

    # mu*I(mu) has degree 3 in mu; double-Gauss with ng1 nodes per
    # hemisphere is exact for polynomials up to degree 2*ng1-1, so
    # ng1>=2 must reproduce the analytic flux to floating-point precision.
    assert errors[1] < ATOL_QUAD  # ng1=2
    assert errors[-1] < ATOL_QUAD  # ng1=8
    # ng1=1 (exact only up to degree 1) need not be exact for a
    # nontrivial (b or c != 0) field -- demonstrates genuine convergence,
    # not a vacuously-always-exact helper.
    if b != 0.0 or c != 0.0:
        assert errors[0] > 1e-6


# ---------------------------------------------------------------------------
# Flux-based / quadrature-based API equivalence (this task's own
# instruction 12)
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("seed", range(6))
def test_flux_and_quadrature_apis_agree(seed):
    rng = np.random.default_rng(seed)
    ng1 = int(rng.integers(1, 10))
    n_spectral = int(rng.integers(1, 5))
    q = double_gauss_hemisphere_quadrature(ng1)
    I_down = rng.uniform(0.0, 20.0, size=(ng1, n_spectral))
    B = rng.uniform(0.0, 20.0, size=n_spectral)
    eps = rng.uniform(0.0, 1.0, size=n_spectral)

    F_down = hemispheric_downward_flux(q.mu_hemisphere, q.w_hemisphere, I_down)
    r_flux = lambertian_thermal_surface_from_flux(eps, B, F_down)
    r_quad = lambertian_thermal_surface_from_quadrature(eps, B, q.mu_hemisphere, q.w_hemisphere, I_down)

    assert r_flux.F_down == pytest.approx(r_quad.F_down, abs=1e-13)
    assert r_flux.I_up_surface == pytest.approx(r_quad.I_up_surface, abs=1e-13)


# ---------------------------------------------------------------------------
# Surface energy conservation (this task's own instruction 27)
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("seed", range(6))
def test_surface_flux_conservation(seed):
    rng = np.random.default_rng(seed)
    n_spectral = int(rng.integers(1, 6))
    B = rng.uniform(0.0, 15.0, size=n_spectral)
    F_down = rng.uniform(0.0, 15.0, size=n_spectral)
    eps = rng.uniform(0.0, 1.0, size=n_spectral)

    r = lambertian_thermal_surface_from_flux(eps, B, F_down)
    F_emit = np.pi * eps * B
    F_refl = r.rho * F_down
    F_up_expected = F_emit + F_refl
    F_up_actual = np.pi * r.I_up_surface  # isotropic radiance integrated over the upward hemisphere
    assert F_up_actual == pytest.approx(F_up_expected, abs=1e-11)


# ---------------------------------------------------------------------------
# Kirchhoff negative control (this task's own instruction 28) -- proves
# rho=1-epsilon is load-bearing, not decorative
# ---------------------------------------------------------------------------


def test_kirchhoff_negative_control_breaks_equilibrium():
    B = np.array([5.0])
    F_down = np.pi * B
    eps = 0.5

    correct = lambertian_thermal_surface_from_flux(eps, B, F_down)
    assert correct.I_up_surface == pytest.approx(B, abs=ATOL)

    # Deliberately WRONG reflectivity (test-only, never used in
    # production): rho_wrong = 1 - epsilon**2 != 1 - epsilon for eps=0.5.
    rho_wrong = 1.0 - eps**2
    I_up_wrong = eps * B + rho_wrong * F_down / np.pi
    assert abs(float(I_up_wrong[0]) - float(B[0])) > 1e-3  # equilibrium detectably broken


# ---------------------------------------------------------------------------
# 2*pi negative control (this task's own instruction 29) -- proves the
# Lambertian /pi is not interchangeable with a solar-style /(2*pi)
# ---------------------------------------------------------------------------


def test_2pi_negative_control_breaks_equilibrium_and_flux_conservation():
    B = np.array([5.0])
    F_down = np.pi * B
    eps = 0.5
    rho = 1.0 - eps

    correct = lambertian_thermal_surface_from_flux(eps, B, F_down)
    assert correct.I_up_surface == pytest.approx(B, abs=ATOL)

    # Deliberately WRONG normalization (test-only): rho*F_down/(2*pi)
    # instead of rho*F_down/pi.
    I_up_wrong = eps * B + rho * F_down / (2.0 * np.pi)
    assert abs(float(I_up_wrong[0]) - float(B[0])) > 1e-3  # equilibrium broken

    F_up_wrong = np.pi * I_up_wrong
    F_up_correct_conservation = np.pi * eps * B + rho * F_down
    assert abs(float(F_up_wrong[0]) - float(F_up_correct_conservation[0])) > 1e-3  # flux conservation broken


# ---------------------------------------------------------------------------
# Linearity in B_surface and F_down at fixed epsilon (this task's own
# instruction 30)
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("seed", range(6))
def test_linearity_in_B_surface_and_F_down(seed):
    rng = np.random.default_rng(seed)
    n_spectral = int(rng.integers(1, 5))
    eps = rng.uniform(0.0, 1.0, size=n_spectral)
    B1 = rng.uniform(0.0, 10.0, size=n_spectral)
    B2 = rng.uniform(0.0, 10.0, size=n_spectral)
    F1 = rng.uniform(0.0, 10.0, size=n_spectral)
    F2 = rng.uniform(0.0, 10.0, size=n_spectral)
    a = float(rng.uniform(0.0, 1.0))
    b = 1.0 - a  # convex combination keeps inputs non-negative

    r1 = lambertian_thermal_surface_from_flux(eps, B1, F1)
    r2 = lambertian_thermal_surface_from_flux(eps, B2, F2)
    r_comb = lambertian_thermal_surface_from_flux(eps, a * B1 + b * B2, a * F1 + b * F2)

    expected = a * r1.I_up_surface + b * r2.I_up_surface
    assert r_comb.I_up_surface == pytest.approx(expected, abs=1e-11)


# ---------------------------------------------------------------------------
# Isotropy of the Lambertian output (this task's own instruction 23)
# ---------------------------------------------------------------------------


def test_api_has_no_outgoing_mu_dependency():
    import inspect

    for fn in (lambertian_thermal_surface_from_flux, lambertian_thermal_surface_from_quadrature):
        params = set(inspect.signature(fn).parameters)
        assert not any("mu_out" in p or "mu_up" in p or "outgoing" in p for p in params), (
            f"{fn.__name__} exposes an outgoing-direction parameter -- Lambertian output must be isotropic"
        )


# ---------------------------------------------------------------------------
# Spectral emissivity (this task's own instruction 24)
# ---------------------------------------------------------------------------


def test_spectral_emissivity_independence():
    eps = np.array([0.2, 0.5, 0.9])
    B = np.array([10.0, 20.0, 30.0])
    F_down = np.array([3.0, 6.0, 9.0])

    r = lambertian_thermal_surface_from_flux(eps, B, F_down)
    for j in range(3):
        r_j = lambertian_thermal_surface_from_flux(eps[j], B[j : j + 1], F_down[j : j + 1])
        assert r.rho[j] == pytest.approx(1.0 - eps[j], abs=ATOL)
        assert r.I_up_surface[j] == pytest.approx(r_j.I_up_surface[0], abs=ATOL)

    # Perturbing ONE spectral point must not change any other point's result:
    eps_perturbed = eps.copy()
    eps_perturbed[0] = 0.95
    r_perturbed = lambertian_thermal_surface_from_flux(eps_perturbed, B, F_down)
    assert r_perturbed.I_up_surface[1] == pytest.approx(r.I_up_surface[1], abs=ATOL)
    assert r_perturbed.I_up_surface[2] == pytest.approx(r.I_up_surface[2], abs=ATOL)
    assert r_perturbed.I_up_surface[0] != pytest.approx(r.I_up_surface[0], abs=1e-6)


def test_scalar_epsilon_broadcast_matches_explicit_array():
    B = np.array([1.0, 2.0, 3.0])
    F_down = np.array([0.5, 1.0, 1.5])
    r_scalar = lambertian_thermal_surface_from_flux(0.4, B, F_down)
    r_array = lambertian_thermal_surface_from_flux(np.full(3, 0.4), B, F_down)
    assert r_scalar.I_up_surface == pytest.approx(r_array.I_up_surface, abs=ATOL)


# ---------------------------------------------------------------------------
# Immutability (this task's own instruction 31)
# ---------------------------------------------------------------------------


def test_input_arrays_not_mutated():
    B = np.array([1.0, 2.0])
    F_down = np.array([0.5, 1.0])
    eps = np.array([0.3, 0.6])
    B_snap, F_snap, eps_snap = B.copy(), F_down.copy(), eps.copy()
    lambertian_thermal_surface_from_flux(eps, B, F_down)
    assert np.array_equal(B, B_snap)
    assert np.array_equal(F_down, F_snap)
    assert np.array_equal(eps, eps_snap)


def test_result_arrays_are_read_only():
    r = lambertian_thermal_surface_from_flux(0.5, np.array([1.0]), np.array([0.5]))
    with pytest.raises(ValueError):
        r.epsilon[0] = 99.0
    with pytest.raises(ValueError):
        r.rho[0] = 99.0
    with pytest.raises(ValueError):
        r.B_surface[0] = 99.0
    with pytest.raises(ValueError):
        r.F_down[0] = 99.0
    with pytest.raises(ValueError):
        r.I_up_surface[0] = 99.0


def test_hemispheric_downward_flux_result_is_read_only():
    q = double_gauss_hemisphere_quadrature(4)
    F = hemispheric_downward_flux(q.mu_hemisphere, q.w_hemisphere, np.ones((4, 1)))
    with pytest.raises(ValueError):
        F[0] = 99.0


def test_deterministic_repeatability():
    B = np.array([3.0])
    F_down = np.array([1.5])

    def run():
        r = lambertian_thermal_surface_from_flux(0.4, B, F_down)
        return np.array(r.I_up_surface)

    assert_deterministic(run)


# ---------------------------------------------------------------------------
# Architectural independence: no solar/Korkin normalization dependency,
# no Planck/Boltzmann constant (this task's own instructions 2/14)
# ---------------------------------------------------------------------------


def test_no_solar_benchmark_normalization_or_planck_dependency():
    import ast
    import inspect

    import venus_rt.rt.thermal.surface_boundary as mod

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
            f"thermal.surface_boundary must not import from any module containing {forbidden_substr!r}: {imported_modules}"
        )
    assert "scipy.constants" not in imported_modules

    forbidden_names = (
        "TOA_INCIDENT_FLUX_I0",
        "BENCHMARK_UNIT_FLUX_CONVERSION_FACTOR",
        "internal_intensity_to_unit_toa_flux",
        "boltzmann",
        "Boltzmann",
        "planck",
        "Planck",
        "speed_of_light",
        "temperature",
    )
    for name in forbidden_names:
        assert name not in referenced_names, f"forbidden symbol {name!r} referenced in thermal.surface_boundary"


# ---------------------------------------------------------------------------
# T100 + T110 end-to-end bridge (this task's own instructions 16-20)
# ---------------------------------------------------------------------------


def _run_bridged_column(mu_hemisphere, w_hemisphere, dtau_layers, source_layers, I_toa_down, eps, B_surface):
    """A + B + C: T100 downward -> T110 surface -> T100 upward, one mu
    at a time, no iteration (this task's own instruction 16 -- valid
    because the absorption-only atmosphere has no scattering, so the
    surface's reflection of downwelling radiation never feeds back into
    the already-computed downward field)."""
    n_mu = mu_hemisphere.shape[0]
    n_spectral = dtau_layers.shape[1]
    I_down_boa = np.empty((n_mu, n_spectral))
    for j, mu in enumerate(mu_hemisphere):
        r_down = thermal_absorption_downward(float(mu), dtau_layers, source_layers, I_toa_down)
        I_down_boa[j, :] = r_down.emergent_radiance

    surf = lambertian_thermal_surface_from_quadrature(eps, B_surface, mu_hemisphere, w_hemisphere, I_down_boa)

    I_toa_up = np.empty((n_mu, n_spectral))
    for j, mu in enumerate(mu_hemisphere):
        r_up = thermal_absorption_upward(-float(mu), dtau_layers, source_layers, surf.I_up_surface)
        I_toa_up[j, :] = r_up.emergent_radiance

    return I_down_boa, surf, I_toa_up


def test_bridge_vacuum_black_surface():
    q = double_gauss_hemisphere_quadrature(3)
    n_spectral = 2
    dtau = np.zeros((1, n_spectral))  # tau=0
    S = np.zeros((1, n_spectral))  # irrelevant at tau=0
    rng = np.random.default_rng(5)
    I_toa_down = rng.uniform(0.0, 10.0, size=n_spectral)  # must not affect result under epsilon=1
    B = np.array([7.7, 1.1])

    _, surf, I_toa_up = _run_bridged_column(q.mu_hemisphere, q.w_hemisphere, dtau, S, I_toa_down, 1.0, B)

    assert surf.I_up_surface == pytest.approx(B, abs=ATOL)
    for j in range(q.mu_hemisphere.shape[0]):
        assert I_toa_up[j, :] == pytest.approx(B, abs=ATOL)  # instruction 17: exactly B_surface


def test_bridge_vacuum_grey_surface_zero_space_radiance():
    q = double_gauss_hemisphere_quadrature(3)
    n_spectral = 3
    dtau = np.zeros((1, n_spectral))  # tau=0
    S = np.zeros((1, n_spectral))
    I_toa_down = np.zeros(n_spectral)  # instruction 18: zero space radiance
    eps = np.array([0.1, 0.5, 0.9])
    B = np.array([4.0, 8.0, 12.0])

    _, surf, I_toa_up = _run_bridged_column(q.mu_hemisphere, q.w_hemisphere, dtau, S, I_toa_down, eps, B)

    assert surf.F_down == pytest.approx(np.zeros(n_spectral), abs=ATOL)
    assert surf.I_up_surface == pytest.approx(eps * B, abs=ATOL)
    for j in range(q.mu_hemisphere.shape[0]):
        assert I_toa_up[j, :] == pytest.approx(eps * B, abs=ATOL)  # instruction 18: exact


@pytest.mark.parametrize("eps_value", [0.0, 0.3, 0.7, 1.0])
def test_bridge_full_isothermal_column_equilibrium(eps_value):
    """Instruction 19 -- the strongest thermal-equilibrium invariant:
    every layer source, the surface blackbody radiance, and the TOA
    downward boundary all equal B; the ENTIRE field (both directions, at
    every boundary, for arbitrary optical-depth structure and epsilon)
    must remain B."""
    q = double_gauss_hemisphere_quadrature(4)
    n_spectral = 2
    B = np.array([5.0, 11.0])
    rng = np.random.default_rng(9)
    n_layers = 6
    dtau = rng.uniform(0.0, 2.0, size=(n_layers, n_spectral))  # arbitrary optical-depth structure
    S = np.tile(B, (n_layers, 1))  # every layer source = B
    I_toa_down = B.copy()  # TOA downward boundary = B
    eps = np.full(n_spectral, eps_value)

    I_down_boa, surf, I_toa_up = _run_bridged_column(q.mu_hemisphere, q.w_hemisphere, dtau, S, I_toa_down, eps, B)

    assert I_down_boa == pytest.approx(np.tile(B, (q.mu_hemisphere.shape[0], 1)), abs=1e-10)
    assert surf.F_down == pytest.approx(np.pi * B, abs=1e-10)
    assert surf.I_up_surface == pytest.approx(B, abs=1e-10)
    for j in range(q.mu_hemisphere.shape[0]):
        assert I_toa_up[j, :] == pytest.approx(B, abs=1e-10)


def test_bridge_cold_space():
    """Instruction 20: cold space (I_TOA_down=0) above a warm absorbing
    atmosphere and a warm surface."""
    q = double_gauss_hemisphere_quadrature(4)
    n_spectral = 2
    rng = np.random.default_rng(13)
    n_layers = 4
    dtau = rng.uniform(0.2, 2.0, size=(n_layers, n_spectral))
    S = rng.uniform(1.0, 10.0, size=(n_layers, n_spectral))  # warm absorbing atmosphere
    I_toa_down = np.zeros(n_spectral)  # cold space
    eps = np.array([0.4, 0.8])
    B = rng.uniform(1.0, 10.0, size=n_spectral)  # warm surface

    I_down_boa, surf, I_toa_up = _run_bridged_column(q.mu_hemisphere, q.w_hemisphere, dtau, S, I_toa_down, eps, B)

    assert np.all(I_down_boa > 0.0)  # nonzero downwelling BOA radiance from atmospheric emission
    assert np.all(surf.F_down > 0.0)  # grey surface has nonzero flux to reflect
    expected_I_up_surface = eps * B + surf.rho * surf.F_down / np.pi
    assert surf.I_up_surface == pytest.approx(expected_I_up_surface, abs=1e-11)  # emission + reflected
    assert np.all(I_toa_up >= 0.0)  # non-negative emergent TOA radiance
