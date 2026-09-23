"""T120: unit/thermodynamic validation of the Planck spectral-radiance
module (`venus_rt.rt.thermal.planck`, TASK_QUEUE.md T120, DECISIONS.md
D051, THERMAL_RT_SPEC.md §11-12).

Every comparison here is against one of:
(a) the independent 50-digit `decimal` oracle
    (`venus_rt.validation.planck_oracle`, own constants, never calls
    production);
(b) analytic limits (Rayleigh-Jeans, Wien) and analytic integrals
    (Stefan-Boltzmann, with sigma_SB DERIVED here from the exact
    h/c/k_B; Wien displacement, with the constant DERIVED here by
    root-finding);
(c) exact coordinate-Jacobian identities between representations,
    pointwise and band-integrated;
(d) structural checks (no solar/Korkin import, no pi anywhere);
(e) bridges to the already-validated T100/T110 thermal modules.

Pre-registered oracle tolerance (fixed before any comparison was run):
``rel_err <= 1e-14 * (1 + x)`` with ``x`` the dimensionless Planck
exponent. Justification: the exponent is formed from 3 double-rounded
constants and ~3 floating-point operations (|dx/x| <~ 8 eps), which
perturbs B by ~x*|dx/x| for x >> 1, plus ~10 eps from the prefactor and
Bose-Einstein factor -- i.e. ~(10 + 8x) eps ~ (2.2 + 1.8x)e-15. The
chosen bound gives ~4x headroom over that estimate; it grows with x
because the problem's own condition number does, not because of any
defect in the formula.
"""

from __future__ import annotations

import ast
import inspect
import math
import warnings
from decimal import Decimal, localcontext

import numpy as np
import pytest
from scipy.optimize import brentq, minimize_scalar

from venus_rt.physics import constants as phys_constants
from venus_rt.rt.korkin_single_layer.quadrature import double_gauss_hemisphere_quadrature
from venus_rt.rt.thermal import planck as planck_mod
from venus_rt.rt.thermal.absorption_only import thermal_absorption_downward, thermal_absorption_upward
from venus_rt.rt.thermal.planck import (
    INVERSE_METRES_PER_INVERSE_CENTIMETRE,
    METRES_PER_MICROMETRE,
    PLANCK_REPRESENTATION_UNITS,
    planck_frequency_hz,
    planck_wavelength_m,
    planck_wavelength_um,
    planck_wavenumber_cm_inv,
    planck_wavenumber_m_inv,
)
from venus_rt.rt.thermal.surface_boundary import (
    lambertian_thermal_surface_from_flux,
    lambertian_thermal_surface_from_quadrature,
)
from venus_rt.validation import assert_deterministic
from venus_rt.validation.planck_oracle import (
    oracle_exponent_wavelength_m,
    oracle_planck_frequency_hz,
    oracle_planck_wavelength_m,
    oracle_planck_wavenumber_m_inv,
)

# Exact SI defining constants, written independently here (not imported).
H = 6.62607015e-34
C = 299792458.0
K_B = 1.380649e-23

# Oracle comparisons are relative only where the true value is a normal
# double comfortably above underflow; below this the production value
# must itself be <= this bound (it has underflowed, legitimately).
UNDERFLOW_FLOOR = 1e-290

API_FUNCTIONS = {
    "planck_wavelength_m": planck_wavelength_m,
    "planck_wavelength_um": planck_wavelength_um,
    "planck_frequency_hz": planck_frequency_hz,
    "planck_wavenumber_m_inv": planck_wavenumber_m_inv,
    "planck_wavenumber_cm_inv": planck_wavenumber_cm_inv,
}


def rel_tol(x: float) -> float:
    """Pre-registered oracle tolerance (module docstring)."""
    return 1e-14 * (1.0 + x)


def _D(value) -> Decimal:
    return Decimal(float(value))


def oracle_in_api_units(api: str, temperature_k: float, coord: float) -> Decimal:
    """Oracle value in the SAME coordinate/density unit as the named API,
    with the unit conversion done in 50-digit Decimal arithmetic."""
    with localcontext() as ctx:
        ctx.prec = 50
        T = _D(temperature_k)
        q = _D(coord)
        if api == "planck_wavelength_m":
            return oracle_planck_wavelength_m(T, q)
        if api == "planck_wavelength_um":
            return oracle_planck_wavelength_m(T, q * Decimal("1e-6")) * Decimal("1e-6")
        if api == "planck_frequency_hz":
            return oracle_planck_frequency_hz(T, q)
        if api == "planck_wavenumber_m_inv":
            return oracle_planck_wavenumber_m_inv(T, q)
        if api == "planck_wavenumber_cm_inv":
            return oracle_planck_wavenumber_m_inv(T, q * 100) * 100
    raise KeyError(api)


def coord_in_api_units(api: str, wavelength_m: float) -> float:
    """The coordinate value of the physical point `wavelength_m` in the
    API's own unit."""
    return {
        "planck_wavelength_m": wavelength_m,
        "planck_wavelength_um": wavelength_m * 1e6,
        "planck_frequency_hz": C / wavelength_m,
        "planck_wavenumber_m_inv": 1.0 / wavelength_m,
        "planck_wavenumber_cm_inv": 1.0 / wavelength_m / 100.0,
    }[api]


# ---------------------------------------------------------------------------
# Instruction 2: exact SI constants, centralized
# ---------------------------------------------------------------------------


def test_si_constants_are_the_exact_2019_defining_values():
    assert phys_constants.PLANCK_CONSTANT_J_S == 6.62607015e-34
    assert phys_constants.SPEED_OF_LIGHT_M_PER_S == 299792458.0
    assert phys_constants.BOLTZMANN_CONSTANT_J_PER_K == 1.380649e-23
    # The float literals round-trip the exact decimal definitions.
    assert repr(phys_constants.PLANCK_CONSTANT_J_S) == "6.62607015e-34"
    assert repr(phys_constants.BOLTZMANN_CONSTANT_J_PER_K) == "1.380649e-23"


def test_planck_module_uses_the_centralized_constants():
    assert planck_mod._H is phys_constants.PLANCK_CONSTANT_J_S
    assert planck_mod._C is phys_constants.SPEED_OF_LIGHT_M_PER_S
    assert planck_mod._K is phys_constants.BOLTZMANN_CONSTANT_J_PER_K


def test_oracle_constants_match_centralized_constants():
    import venus_rt.validation.planck_oracle as oracle_mod

    assert float(Decimal(oracle_mod._H)) == phys_constants.PLANCK_CONSTANT_J_S
    assert float(Decimal(oracle_mod._C)) == phys_constants.SPEED_OF_LIGHT_M_PER_S
    assert float(Decimal(oracle_mod._K)) == phys_constants.BOLTZMANN_CONSTANT_J_PER_K


# ---------------------------------------------------------------------------
# Instructions 9/35/36: explicit unit-named APIs and unit metadata
# ---------------------------------------------------------------------------


def test_unit_metadata_covers_every_public_api_exactly():
    public_planck = {n for n in planck_mod.__all__ if n.startswith("planck_")}
    assert set(PLANCK_REPRESENTATION_UNITS) == public_planck == set(API_FUNCTIONS)
    expected = {
        "planck_wavelength_m": ("m", "W m^-2 sr^-1 m^-1"),
        "planck_wavelength_um": ("um", "W m^-2 sr^-1 um^-1"),
        "planck_frequency_hz": ("Hz", "W m^-2 sr^-1 Hz^-1"),
        "planck_wavenumber_m_inv": ("m^-1", "W m^-2 sr^-1 (m^-1)^-1"),
        "planck_wavenumber_cm_inv": ("cm^-1", "W m^-2 sr^-1 (cm^-1)^-1"),
    }
    for api, (coord_unit, radiance_unit) in expected.items():
        assert PLANCK_REPRESENTATION_UNITS[api]["coordinate_unit"] == coord_unit
        assert PLANCK_REPRESENTATION_UNITS[api]["radiance_unit"] == radiance_unit
        doc = API_FUNCTIONS[api].__doc__
        assert radiance_unit in doc, f"{api} docstring must state its output unit {radiance_unit!r}"


def test_unit_metadata_is_immutable():
    with pytest.raises(TypeError):
        PLANCK_REPRESENTATION_UNITS["planck_wavelength_m"] = {}  # type: ignore[index]


def test_no_ambiguous_generic_planck_entry_point():
    assert not hasattr(planck_mod, "planck")
    for name in planck_mod.__all__:
        obj = getattr(planck_mod, name)
        if callable(obj):
            params = list(inspect.signature(obj).parameters)
            assert params[0] == "temperature_k"
            assert len(params) == 2
            # the coordinate parameter's name states its unit
            assert params[1] in {"wavelength_m", "wavelength_um", "frequency_hz", "wavenumber_m_inv", "wavenumber_cm_inv"}


def test_same_number_means_different_physics_in_different_apis():
    """Instruction 36: the value 1.0 is never re-interpreted by magnitude."""
    b_m = float(planck_wavelength_m(300.0, 1.0))  # 1 m wavelength
    b_um = float(planck_wavelength_um(300.0, 1.0))  # 1 um wavelength
    b_cm = float(planck_wavenumber_cm_inv(300.0, 1.0))  # 1 cm^-1 = 1 cm wavelength
    assert float(oracle_in_api_units("planck_wavelength_m", 300.0, 1.0)) == pytest.approx(b_m, rel=1e-13)
    assert float(oracle_in_api_units("planck_wavelength_um", 300.0, 1.0)) == pytest.approx(b_um, rel=1e-13)
    assert float(oracle_in_api_units("planck_wavenumber_cm_inv", 300.0, 1.0)) == pytest.approx(b_cm, rel=1e-13)
    assert len({b_m, b_um, b_cm}) == 3


# ---------------------------------------------------------------------------
# Instructions 10/11: domain validation
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("api", sorted(API_FUNCTIONS))
@pytest.mark.parametrize("bad_T", [0.0, -1.0, np.nan, np.inf, -np.inf])
def test_rejects_invalid_temperature(api, bad_T):
    with pytest.raises(ValueError):
        API_FUNCTIONS[api](bad_T, 1.0)
    with pytest.raises(ValueError):
        API_FUNCTIONS[api](np.array([300.0, bad_T]), 1.0)


@pytest.mark.parametrize("api", sorted(API_FUNCTIONS))
@pytest.mark.parametrize("bad_coord", [0.0, -1.0, np.nan, np.inf, -np.inf])
def test_rejects_invalid_spectral_coordinate(api, bad_coord):
    with pytest.raises(ValueError):
        API_FUNCTIONS[api](300.0, bad_coord)
    with pytest.raises(ValueError):
        API_FUNCTIONS[api](300.0, np.array([1.0, bad_coord]))


@pytest.mark.parametrize("api", sorted(API_FUNCTIONS))
def test_rejects_multidimensional_or_empty_inputs(api):
    f = API_FUNCTIONS[api]
    with pytest.raises(ValueError):
        f(np.full((2, 2), 300.0), 1.0)
    with pytest.raises(ValueError):
        f(300.0, np.ones((2, 2)))
    with pytest.raises(ValueError):
        f(np.array([]), 1.0)
    with pytest.raises(ValueError):
        f(300.0, np.array([]))


def test_unrepresentable_extreme_input_raises_instead_of_inf():
    # lambda*T ~ 1e310 m K: x underflows to 0 in double precision.
    with pytest.raises(FloatingPointError):
        planck_wavelength_m(1e10, 1e300)


# ---------------------------------------------------------------------------
# Instructions 12/13/29/31: shapes, scalars, vectorization, immutability
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("api", sorted(API_FUNCTIONS))
def test_output_shape_semantics(api):
    f = API_FUNCTIONS[api]
    coord = np.array([1.0, 2.0, 3.0])
    temps = np.array([150.0, 300.0])
    assert f(300.0, 2.0).shape == ()
    assert isinstance(f(300.0, 2.0), np.ndarray)
    assert f(300.0, coord).shape == (3,)
    assert f(temps, 2.0).shape == (2,)
    assert f(temps, coord).shape == (2, 3)
    # length-1 arrays keep their axis (no silent squeezing)
    assert f(np.array([300.0]), coord).shape == (1, 3)
    assert f(temps, np.array([2.0])).shape == (2, 1)


def test_shape_is_outer_product_even_when_lengths_coincide():
    """Equal-length T and grid must NOT be broadcast elementwise."""
    temps = np.array([200.0, 400.0, 800.0])
    wl = np.array([2.0, 5.0, 10.0])
    B = planck_wavelength_um(temps, wl)
    assert B.shape == (3, 3)
    for i, T in enumerate(temps):
        for j, lam in enumerate(wl):
            assert B[i, j] == float(planck_wavelength_um(T, lam))


@pytest.mark.parametrize("api", sorted(API_FUNCTIONS))
def test_temperature_profile_vectorization_matches_scalar_calls(api):
    f = API_FUNCTIONS[api]
    temps = np.array([150.0, 250.0, 300.0, 500.0, 735.0])
    wl_m = np.geomspace(0.8e-6, 50e-6, 23)
    coord = np.array([coord_in_api_units(api, w) for w in wl_m])
    B = f(temps, coord)
    assert B.shape == (5, 23)
    scalar = np.array([[float(f(T, q)) for q in coord] for T in temps])
    np.testing.assert_allclose(B, scalar, rtol=1e-15, atol=0.0)


@pytest.mark.parametrize("api", sorted(API_FUNCTIONS))
def test_outputs_read_only_and_inputs_unmutated(api):
    f = API_FUNCTIONS[api]
    temps = np.array([200.0, 300.0])
    coord = np.array([1.0, 2.0, 3.0])
    temps_copy, coord_copy = temps.copy(), coord.copy()
    B = f(temps, coord)
    np.testing.assert_array_equal(temps, temps_copy)
    np.testing.assert_array_equal(coord, coord_copy)
    assert temps.flags.writeable and coord.flags.writeable
    assert not B.flags.writeable
    with pytest.raises(ValueError):
        B[0, 0] = 1.0
    assert not f(300.0, 2.0).flags.writeable


@pytest.mark.parametrize("api", sorted(API_FUNCTIONS))
def test_no_cross_spectral_coupling(api):
    f = API_FUNCTIONS[api]
    coord = np.array([1.0, 2.0, 3.0, 4.0, 5.0])
    B0 = f(300.0, coord)
    coord2 = coord.copy()
    coord2[2] = 7.5
    B1 = f(300.0, coord2)
    mask = np.arange(5) != 2
    np.testing.assert_array_equal(B0[mask], B1[mask])
    assert B0[2] != B1[2]
    # grid subset / reordering does not change any value
    np.testing.assert_array_equal(f(300.0, coord[::-1]), B0[::-1])
    np.testing.assert_array_equal(f(300.0, coord[[1, 3]]), B0[[1, 3]])


def test_deterministic_repeatability():
    temps = np.array([150.0, 735.0])
    wl = np.geomspace(0.5, 30.0, 17)
    assert_deterministic(lambda: planck_wavelength_um(temps, wl))


# ---------------------------------------------------------------------------
# Instructions 18/19/20: independent high-precision oracle and regressions
# ---------------------------------------------------------------------------

ORACLE_TEMPERATURES_K = np.geomspace(50.0, 10000.0, 13)
ORACLE_WAVELENGTHS_M = np.geomspace(0.1e-6, 1e-2, 51)


@pytest.mark.parametrize("api", sorted(API_FUNCTIONS))
def test_high_precision_oracle_grid(api):
    f = API_FUNCTIONS[api]
    coords = np.array([coord_in_api_units(api, w) for w in ORACLE_WAVELENGTHS_M])
    B = f(ORACLE_TEMPERATURES_K, coords)
    n_compared = 0
    for i, T in enumerate(ORACLE_TEMPERATURES_K):
        for j, w in enumerate(ORACLE_WAVELENGTHS_M):
            ref = oracle_in_api_units(api, T, coords[j])
            x = float(oracle_exponent_wavelength_m(T, w))
            if ref < Decimal(UNDERFLOW_FLOOR):
                assert 0.0 <= B[i, j] <= UNDERFLOW_FLOOR
                continue
            rel = abs((Decimal(float(B[i, j])) - ref) / ref)
            assert float(rel) <= rel_tol(x), f"{api} T={T} lambda={w}: rel err {float(rel):.3e} > {rel_tol(x):.3e} (x={x:.3g})"
            n_compared += 1
    assert n_compared > 500  # the grid is genuinely exercised, not vacuous


def test_regression_300K_10um():
    """Human-readable regression point (instruction 19)."""
    b = float(planck_wavelength_um(300.0, 10.0))
    ref = float(oracle_in_api_units("planck_wavelength_um", 300.0, 10.0))
    assert b == pytest.approx(ref, rel=1e-14)
    assert b == pytest.approx(9.9240333300707, rel=1e-13)  # frozen value, W m^-2 sr^-1 um^-1
    assert ref == pytest.approx(9.9240333300707, rel=1e-13)


def test_regression_735K_1p02um_planck_only():
    """Planck-function regression point ONLY (instruction 20). Not a
    Venus surface radiance: no emissivity, no atmosphere."""
    b = float(planck_wavelength_um(735.0, 1.02))
    ref = float(oracle_in_api_units("planck_wavelength_um", 735.0, 1.02))
    assert b == pytest.approx(ref, rel=1e-13)
    assert b == pytest.approx(0.499138700673, rel=1e-11)  # frozen value, W m^-2 sr^-1 um^-1
    assert ref == pytest.approx(0.499138700673, rel=1e-11)


def test_oracle_near_large_x_branch_switch():
    """Both Bose-Einstein branches agree with the oracle across x=50."""
    T = 300.0
    for x in [49.0, 49.999, 50.0, 50.001, 51.0, 200.0, 600.0]:
        lam = H * C / (x * K_B * T)
        b = float(planck_wavelength_m(T, lam))
        ref = oracle_planck_wavelength_m(T, lam)
        x_exact = float(oracle_exponent_wavelength_m(T, lam))
        assert float(abs((Decimal(b) - ref) / ref)) <= rel_tol(x_exact)


# ---------------------------------------------------------------------------
# Instructions 8/21: pointwise Jacobian identities / representation invariance
# ---------------------------------------------------------------------------


def _pointwise_jacobian_errors(temperatures, wavelengths_m):
    max_err = {"nu_vs_lambda": 0.0, "sigma_vs_lambda": 0.0, "sigma_vs_nu": 0.0, "cm_vs_m_inv": 0.0, "um_vs_m": 0.0}
    for T in temperatures:
        for lam in wavelengths_m:
            x = H * C / (lam * K_B * T)
            b_lam = float(planck_wavelength_m(T, lam))
            if b_lam < UNDERFLOW_FLOOR:
                continue
            b_nu = float(planck_frequency_hz(T, C / lam))
            b_sig = float(planck_wavenumber_m_inv(T, 1.0 / lam))
            b_cm = float(planck_wavenumber_cm_inv(T, 1.0 / lam / 100.0))
            b_um = float(planck_wavelength_um(T, lam * 1e6))
            pairs = {
                "nu_vs_lambda": (b_nu, b_lam * lam**2 / C),
                "sigma_vs_lambda": (b_sig, b_lam * lam**2),
                "sigma_vs_nu": (b_sig, C * b_nu),
                "cm_vs_m_inv": (b_cm, 100.0 * b_sig),
                "um_vs_m": (b_um, 1e-6 * b_lam),
            }
            for key, (a, b) in pairs.items():
                err = abs(a / b - 1.0) / (1.0 + x)
                max_err[key] = max(max_err[key], err)
    return max_err


def test_pointwise_jacobian_identities():
    temps = np.array([50.0, 150.0, 300.0, 735.0, 2000.0, 10000.0])
    wl = np.geomspace(0.1e-6, 1e-2, 97)
    errs = _pointwise_jacobian_errors(temps, wl)
    for key, err in errs.items():
        # err is normalized by (1+x): same pre-registered scaling as the oracle tolerance
        assert err <= 1e-14, f"{key}: normalized Jacobian error {err:.3e}"


def test_jacobian_negative_controls_detect_classic_unit_errors():
    """The identities are not vacuous: common mistakes are detected by
    orders of magnitude."""
    T, lam = 735.0, 1.02e-6
    b_lam = float(planck_wavelength_m(T, lam))
    b_um = float(planck_wavelength_um(T, lam * 1e6))
    b_sig = float(planck_wavenumber_m_inv(T, 1.0 / lam))
    b_cm = float(planck_wavenumber_cm_inv(T, 1.0 / lam / 100.0))
    b_nu = float(planck_frequency_hz(T, C / lam))
    # per-m density mislabelled as per-um: off by 1e6
    assert b_lam / b_um == pytest.approx(1e6, rel=1e-14)
    # per-m^-1 density mislabelled as per-cm^-1: off by 100
    assert b_cm / b_sig == pytest.approx(100.0, rel=1e-14)
    # forgetting the Jacobian (B_nu "=" B_lambda) is wildly wrong
    assert abs(b_nu / b_lam - 1.0) > 1e3 or abs(b_lam / b_nu - 1.0) > 1e3
    # angular wavenumber (2*pi/lambda) is NOT the spectroscopic wavenumber
    b_ang = float(planck_wavenumber_m_inv(T, 2.0 * math.pi / lam))
    assert abs(b_ang / b_sig - 1.0) > 0.5


# ---------------------------------------------------------------------------
# Instructions 22/23/24: finite-band energy invariance across representations
# ---------------------------------------------------------------------------


def _gauss_legendre_integral(f, a, b, n=200):
    nodes, weights = np.polynomial.legendre.leggauss(n)
    x = 0.5 * (b - a) * nodes + 0.5 * (b + a)
    return 0.5 * (b - a) * float(np.dot(weights, f(x)))


def band_radiance_all_representations(T, lam1_m, lam2_m):
    """Integrated radiance (W m^-2 sr^-1) over the SAME physical band,
    integrated in each representation's own coordinate. Reversed
    orientation (nu, sigma decrease as lambda increases) is handled by
    always integrating from the smaller to the larger coordinate value."""
    return {
        "lambda_m": _gauss_legendre_integral(lambda l: planck_wavelength_m(T, l), lam1_m, lam2_m),
        "lambda_um": _gauss_legendre_integral(lambda l: planck_wavelength_um(T, l), lam1_m * 1e6, lam2_m * 1e6),
        "nu_hz": _gauss_legendre_integral(lambda v: planck_frequency_hz(T, v), C / lam2_m, C / lam1_m),
        "sigma_m_inv": _gauss_legendre_integral(lambda s: planck_wavenumber_m_inv(T, s), 1.0 / lam2_m, 1.0 / lam1_m),
        "sigma_cm_inv": _gauss_legendre_integral(
            lambda s: planck_wavenumber_cm_inv(T, s), 1.0 / lam2_m / 100.0, 1.0 / lam1_m / 100.0
        ),
    }


BANDS = [
    (735.0, 1.00e-6, 1.05e-6),
    (735.0, 1.0e-6, 1.3e-6),
    (300.0, 8e-6, 12e-6),
    (150.0, 5e-6, 50e-6),
    (5000.0, 0.3e-6, 0.8e-6),
]


@pytest.mark.parametrize("T,lam1,lam2", BANDS)
def test_finite_band_integral_invariance(T, lam1, lam2):
    vals = band_radiance_all_representations(T, lam1, lam2)
    ref = vals["lambda_m"]
    assert ref > 0.0
    for key, v in vals.items():
        assert v == pytest.approx(ref, rel=1e-12), f"{key}: {v!r} vs lambda_m {ref!r}"


@pytest.mark.parametrize("T,lam1,lam2", BANDS)
def test_per_m_vs_per_um_integral(T, lam1, lam2):
    vals = band_radiance_all_representations(T, lam1, lam2)
    assert vals["lambda_um"] == pytest.approx(vals["lambda_m"], rel=1e-12)
    # negative control: integrating per-m density over um coordinates is off by 1e6
    wrong = _gauss_legendre_integral(lambda l: planck_wavelength_m(T, l * 1e-6), lam1 * 1e6, lam2 * 1e6)
    assert wrong / vals["lambda_m"] == pytest.approx(1e6, rel=1e-10)


@pytest.mark.parametrize("T,lam1,lam2", BANDS)
def test_per_m_inv_vs_per_cm_inv_integral(T, lam1, lam2):
    vals = band_radiance_all_representations(T, lam1, lam2)
    assert vals["sigma_cm_inv"] == pytest.approx(vals["sigma_m_inv"], rel=1e-12)
    # negative control: coordinate converted but density not rescaled -> off by 100
    wrong = _gauss_legendre_integral(
        lambda s: planck_wavenumber_m_inv(T, s * 100.0), 1.0 / lam2 / 100.0, 1.0 / lam1 / 100.0
    )
    assert vals["sigma_m_inv"] / wrong == pytest.approx(100.0, rel=1e-10)


# ---------------------------------------------------------------------------
# Instruction 25: Stefan-Boltzmann
# ---------------------------------------------------------------------------


def stefan_boltzmann_constant_derived():
    """sigma_SB = 2 pi^5 k_B^4 / (15 h^3 c^2), derived from the exact
    h/c/k_B (no tabulated sigma_SB value is used)."""
    return 2.0 * math.pi**5 * K_B**4 / (15.0 * H**3 * C**2)


def integrate_log_domain(f, lo, hi, n_panels=400, n_nodes=20):
    """Integral of f(y) dy over [lo, hi] via u = ln y, composite Gauss-
    Legendre on uniform panels in u. Same fixed domain for every T."""
    edges = np.linspace(math.log(lo), math.log(hi), n_panels + 1)
    nodes, weights = np.polynomial.legendre.leggauss(n_nodes)
    total = 0.0
    for a, b in zip(edges[:-1], edges[1:]):
        u = 0.5 * (b - a) * nodes + 0.5 * (b + a)
        y = np.exp(u)
        total += 0.5 * (b - a) * float(np.dot(weights, f(y) * y))
    return total


SB_TEMPERATURES = [100.0, 300.0, 735.0, 1000.0, 5772.0]
SB_WAVELENGTH_DOMAIN_M = (1e-9, 1.0)  # fixed for all T (never tuned per temperature)


def test_stefan_boltzmann_constant_derivation():
    # 50-digit Decimal derivation of the same expression agrees with the float one
    with localcontext() as ctx:
        ctx.prec = 50
        pi = Decimal("3.14159265358979323846264338327950288419716939937510")
        h, c, k = Decimal("6.62607015e-34"), Decimal(299792458), Decimal("1.380649e-23")
        sb_dec = 2 * pi**5 * k**4 / (15 * h**3 * c**2)
    assert stefan_boltzmann_constant_derived() == pytest.approx(float(sb_dec), rel=1e-14)


@pytest.mark.parametrize("T", SB_TEMPERATURES)
def test_stefan_boltzmann_wavelength_integral(T):
    lo, hi = SB_WAVELENGTH_DOMAIN_M
    integral = integrate_log_domain(lambda l: planck_wavelength_m(T, l), lo, hi)
    expected = stefan_boltzmann_constant_derived() * T**4 / math.pi
    assert integral == pytest.approx(expected, rel=1e-10)


@pytest.mark.parametrize("T", SB_TEMPERATURES)
def test_stefan_boltzmann_frequency_and_wavenumber_integrals(T):
    lo, hi = SB_WAVELENGTH_DOMAIN_M
    expected = stefan_boltzmann_constant_derived() * T**4 / math.pi
    i_nu = integrate_log_domain(lambda v: planck_frequency_hz(T, v), C / hi, C / lo)
    i_cm = integrate_log_domain(lambda s: planck_wavenumber_cm_inv(T, s), 1.0 / hi / 100.0, 1.0 / lo / 100.0)
    assert i_nu == pytest.approx(expected, rel=1e-10)
    assert i_cm == pytest.approx(expected, rel=1e-10)


def test_pi_B_is_hemispheric_flux_only_when_intended():
    """Instruction 37: integrated radiance is sigma T^4/pi (per sr); only
    pi * that equals the hemispheric blackbody flux sigma T^4."""
    T = 735.0
    L = integrate_log_domain(lambda l: planck_wavelength_m(T, l), *SB_WAVELENGTH_DOMAIN_M)
    sigma_t4 = stefan_boltzmann_constant_derived() * T**4
    assert math.pi * L == pytest.approx(sigma_t4, rel=1e-10)
    assert abs(L / sigma_t4 - 1.0) > 0.5  # B itself is NOT flux-normalized


# ---------------------------------------------------------------------------
# Instruction 26: Wien displacement (diagnostic)
# ---------------------------------------------------------------------------

WIEN_B_SUPPLIED_M_K = 2.897771955e-3  # value supplied in the T120 task instruction


def wien_peak_exponent(power: int) -> float:
    """Root of x = power*(1 - exp(-x)): power=5 for B_lambda, 3 for B_nu."""
    return brentq(lambda x: x + power * np.expm1(-x), 1.0, 10.0, xtol=1e-15, rtol=4 * np.finfo(float).eps)


def test_wien_displacement_constant_derivation():
    b = H * C / (K_B * wien_peak_exponent(5))
    assert b == pytest.approx(WIEN_B_SUPPLIED_M_K, rel=2e-10)


@pytest.mark.parametrize("T", [100.0, 300.0, 735.0, 1000.0, 5772.0])
def test_wien_displacement_numerical_peak(T):
    res = minimize_scalar(
        lambda u: -float(planck_wavelength_m(T, math.exp(u))),
        bounds=(math.log(0.1e-6), math.log(1e-2)),
        method="bounded",
        options={"xatol": 1e-12},
    )
    lam_max = math.exp(res.x)
    # a flat quadratic maximum: argmax accuracy ~ sqrt(eps)
    assert lam_max * T == pytest.approx(WIEN_B_SUPPLIED_M_K, rel=1e-6)


def test_peak_location_is_representation_dependent():
    """B_lambda and B_nu peak at DIFFERENT physical wavelengths: density
    maxima are not coordinate invariant (instruction 26)."""
    T = 735.0
    lam_peak_from_B_lambda = H * C / (K_B * T * wien_peak_exponent(5))
    nu_peak = wien_peak_exponent(3) * K_B * T / H
    lam_of_nu_peak = C / nu_peak
    ratio = lam_of_nu_peak / lam_peak_from_B_lambda
    assert ratio == pytest.approx(wien_peak_exponent(5) / wien_peak_exponent(3), rel=1e-14)
    assert ratio > 1.7  # ~1.76: not a small numerical discrepancy
    # and the production B_nu really is maximal at nu_peak
    nus = nu_peak * np.array([0.99, 1.0, 1.01])
    b = planck_frequency_hz(T, nus)
    assert b[1] > b[0] and b[1] > b[2]


# ---------------------------------------------------------------------------
# Instructions 14/15/16/17: numerical stability, RJ and Wien limits
# ---------------------------------------------------------------------------


def test_rayleigh_jeans_limit_convergence():
    T = 300.0
    prev = None
    for x in [1e-1, 1e-2, 1e-3, 1e-4, 1e-6, 1e-8]:
        nu = x * K_B * T / H
        lam = C / nu
        b_nu = float(planck_frequency_hz(T, nu))
        b_lam = float(planck_wavelength_m(T, lam))
        rj_nu = 2.0 * K_B * T * nu**2 / C**2
        rj_lam = 2.0 * C * K_B * T / lam**4
        d_nu = b_nu / rj_nu - 1.0
        d_lam = b_lam / rj_lam - 1.0
        # 1/(e^x - 1) = 1/x - 1/2 + x/12 - ...  =>  B/B_RJ - 1 = -x/2 + x^2/12 + O(x^4)
        assert d_nu == pytest.approx(-x / 2 + x**2 / 12, abs=x**4 + 1e-14)
        assert d_lam == pytest.approx(-x / 2 + x**2 / 12, abs=x**4 + 1e-14)
        if prev is not None:
            assert abs(d_nu) < abs(prev)
        prev = d_nu


def test_expm1_needed_negative_control():
    """Naive exp(x)-1 loses accuracy in the RJ regime; production does not."""
    T, x = 300.0, 1e-10
    nu = x * K_B * T / H
    ref = oracle_planck_frequency_hz(T, nu)
    prod = float(planck_frequency_hz(T, nu))
    naive = 2.0 * H * nu**3 / C**2 / (math.exp(H * nu / (K_B * T)) - 1.0)
    assert float(abs((Decimal(prod) - ref) / ref)) < 1e-14
    assert float(abs((Decimal(naive) - ref) / ref)) > 1e-8


def test_wien_limit():
    T = 735.0
    for x in [20.0, 40.0, 100.0, 300.0]:
        nu = x * K_B * T / H
        lam = C / nu
        wien_nu = 2.0 * H * nu**3 / C**2 * math.exp(-x)
        wien_lam = 2.0 * H * C**2 / lam**5 * math.exp(-x)
        # B/B_Wien = 1/(1 - e^-x) = 1 + e^-x + ...
        assert float(planck_frequency_hz(T, nu)) / wien_nu - 1.0 == pytest.approx(math.exp(-x), abs=2 * math.exp(-2 * x) + rel_tol(x))
        assert float(planck_wavelength_m(T, lam)) / wien_lam - 1.0 == pytest.approx(math.exp(-x), abs=2 * math.exp(-2 * x) + rel_tol(x))


def test_large_exponent_no_overflow_no_nan_no_warning():
    temps = np.array([10.0, 50.0])
    wl = np.array([1e-9, 1e-8, 1e-7])  # x up to ~1.4e6
    with warnings.catch_warnings():
        warnings.simplefilter("error")
        B = planck_wavelength_m(temps, wl)
        B_nu = planck_frequency_hz(temps, C / wl)
        B_cm = planck_wavenumber_cm_inv(temps, 1.0 / wl / 100.0)
    for arr in (B, B_nu, B_cm):
        assert np.all(np.isfinite(arr))
        assert np.all(arr >= 0.0)
    assert B[0, 0] == 0.0  # exp(-x) underflowed -> exactly zero


def test_extreme_prefactor_overflow_with_underflowed_exponent_is_zero_not_nan():
    with warnings.catch_warnings():
        warnings.simplefilter("error")
        assert float(planck_wavelength_m(50.0, 1e-300)) == 0.0


# ---------------------------------------------------------------------------
# Instructions 27/28: positivity and temperature monotonicity
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("api", sorted(API_FUNCTIONS))
def test_positivity_and_finiteness(api):
    coords = np.array([coord_in_api_units(api, w) for w in ORACLE_WAVELENGTHS_M])
    B = API_FUNCTIONS[api](ORACLE_TEMPERATURES_K, coords)
    assert np.all(np.isfinite(B))
    assert np.all(B >= 0.0)
    # strictly positive wherever the true value is representable
    lam_T = np.outer(ORACLE_TEMPERATURES_K, ORACLE_WAVELENGTHS_M)
    x = H * C / (K_B * lam_T)
    assert np.all(B[x < 600.0] > 0.0)


@pytest.mark.parametrize("api", sorted(API_FUNCTIONS))
def test_strict_temperature_monotonicity(api):
    temps = np.array([50.0, 100.0, 150.0, 250.0, 300.0, 500.0, 735.0, 1000.0, 3000.0, 10000.0])
    wl = np.geomspace(0.5e-6, 1e-2, 40)
    coords = np.array([coord_in_api_units(api, w) for w in wl])
    B = API_FUNCTIONS[api](temps, coords)
    x_hot = H * C / (K_B * np.outer(temps, wl))
    representable = x_hot[:-1] < 600.0  # compare only where B(T1) has not underflowed
    diffs = np.diff(B, axis=0)
    assert np.all(diffs[representable] > 0.0)
    assert np.all(diffs >= 0.0)


# ---------------------------------------------------------------------------
# Instructions 37/38: no pi normalization, no solar/Korkin dependency
# ---------------------------------------------------------------------------


def _ast_names(module):
    tree = ast.parse(inspect.getsource(module))
    imported, names = set(), set()
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom) and node.module:
            imported.add(node.module)
        elif isinstance(node, ast.Import):
            imported.update(alias.name for alias in node.names)
        elif isinstance(node, ast.Attribute):
            names.add(node.attr)
        elif isinstance(node, ast.Name):
            names.add(node.id)
    return imported, names


def test_planck_module_structural_independence_and_no_pi():
    imported, names = _ast_names(planck_mod)
    assert imported <= {"__future__", "types", "numpy", "venus_rt.physics.constants"}, imported
    for forbidden in ("korkin_single_layer", "multilayer", "absorption_only", "surface_boundary", "scipy"):
        assert not any(forbidden in m for m in imported)
    for forbidden_name in (
        "pi",
        "TOA_INCIDENT_FLUX_I0",
        "BENCHMARK_UNIT_FLUX_CONVERSION_FACTOR",
        "internal_intensity_to_unit_toa_flux",
    ):
        assert forbidden_name not in names, f"forbidden symbol {forbidden_name!r} referenced in thermal.planck"


def test_constants_and_oracle_modules_are_independent():
    imported, names = _ast_names(phys_constants)
    assert imported <= {"__future__"}
    import venus_rt.validation.planck_oracle as oracle_mod

    imported, names = _ast_names(oracle_mod)
    assert imported <= {"__future__", "decimal"}, imported
    assert "pi" not in names


def test_t100_and_t110_remain_planck_free():
    import venus_rt.rt.thermal.absorption_only as t100
    import venus_rt.rt.thermal.surface_boundary as t110

    for mod in (t100, t110):
        imported, _ = _ast_names(mod)
        assert not any("planck" in m or "physics.constants" in m for m in imported)


def test_no_pi_physics_check():
    """B matches the pi-free oracle; B/pi, B*pi, B/(2pi), B*2pi do not."""
    b = float(planck_wavelength_um(300.0, 10.0))
    ref = float(oracle_in_api_units("planck_wavelength_um", 300.0, 10.0))
    assert b == pytest.approx(ref, rel=1e-14)
    for factor in (math.pi, 1 / math.pi, 2 * math.pi, 1 / (2 * math.pi)):
        assert abs(b * factor / ref - 1.0) > 0.5


# ---------------------------------------------------------------------------
# Instructions 32/33/34: bridges to T110 and T100
# ---------------------------------------------------------------------------

BRIDGE_WL_UM = np.array([1.02, 1.10, 1.18, 2.3, 4.0, 10.0])


def test_bridge_t110_black_surface():
    B_surface = planck_wavelength_um(735.0, BRIDGE_WL_UM)
    F_down = np.linspace(0.0, 5.0, BRIDGE_WL_UM.size)  # irrelevant for epsilon=1
    surf = lambertian_thermal_surface_from_flux(1.0, B_surface, F_down)
    np.testing.assert_array_equal(surf.I_up_surface, B_surface)
    # vacuum above: T100 carries it unchanged to TOA
    up = thermal_absorption_upward(-0.6, np.zeros((1, BRIDGE_WL_UM.size)), np.zeros((1, BRIDGE_WL_UM.size)), surf.I_up_surface)
    np.testing.assert_array_equal(up.emergent_radiance, B_surface)


def test_bridge_t110_grey_surface_no_downwelling():
    B_surface = planck_wavelength_um(735.0, BRIDGE_WL_UM)
    eps = np.array([0.95, 0.9, 0.85, 0.8, 0.7, 0.5])
    surf = lambertian_thermal_surface_from_flux(eps, B_surface, np.zeros(BRIDGE_WL_UM.size))
    np.testing.assert_array_equal(surf.I_up_surface, eps * B_surface)


def test_bridge_t100_layer_temperature_profile():
    temps = np.array([230.0, 300.0, 400.0, 520.0, 650.0, 735.0])  # TOA -> BOA, synthetic
    n_layers = temps.size
    source = planck_wavelength_um(temps, BRIDGE_WL_UM)
    assert source.shape == (n_layers, BRIDGE_WL_UM.size)  # B[layer, spectral]
    dtau = np.random.default_rng(120).uniform(0.0, 1.5, size=source.shape)
    down = thermal_absorption_downward(0.7, dtau, source, np.zeros(BRIDGE_WL_UM.size))
    up = thermal_absorption_upward(-0.7, dtau, source, planck_wavelength_um(735.0, BRIDGE_WL_UM))
    for r in (down, up):
        assert r.intensity_at_boundaries.shape == (n_layers + 1, BRIDGE_WL_UM.size)
        assert np.all(np.isfinite(r.intensity_at_boundaries))
        assert np.all(r.intensity_at_boundaries >= 0.0)
        assert np.all(r.intensity_at_boundaries <= source.max(axis=0) * (1 + 1e-14))


def test_bridge_t100_unit_consistency_through_transport():
    """T100 is linear in source/boundary, so a per-cm^-1 calculation must
    equal the per-um one times the pointwise Jacobian
    B_cm = 1e-4 * lambda_um^2 * B_um (per spectral point)."""
    temps = np.array([230.0, 400.0, 735.0])
    dtau = np.random.default_rng(7).uniform(0.0, 2.0, size=(3, BRIDGE_WL_UM.size))
    sigma_cm = 1e4 / BRIDGE_WL_UM
    jac = 1e-4 * BRIDGE_WL_UM**2
    np.testing.assert_allclose(planck_wavenumber_cm_inv(735.0, sigma_cm), jac * planck_wavelength_um(735.0, BRIDGE_WL_UM), rtol=1e-13)
    r_um = thermal_absorption_upward(-0.5, dtau, planck_wavelength_um(temps, BRIDGE_WL_UM), planck_wavelength_um(735.0, BRIDGE_WL_UM))
    r_cm = thermal_absorption_upward(-0.5, dtau, planck_wavenumber_cm_inv(temps, sigma_cm), planck_wavenumber_cm_inv(735.0, sigma_cm))
    np.testing.assert_allclose(r_cm.intensity_at_boundaries, jac * r_um.intensity_at_boundaries, rtol=1e-12)


def run_isothermal_column(T, api, coord, dtau, eps, ng1=4):
    """T100 down -> T110 surface -> T100 up with every source, the surface
    and the TOA boundary set to Planck(T) from T120. Returns the full
    downward/upward boundary fields and the Planck reference."""
    B = API_FUNCTIONS[api](T, coord)
    n_layers = dtau.shape[0]
    source = API_FUNCTIONS[api](np.full(n_layers, T), coord)
    q = double_gauss_hemisphere_quadrature(ng1)
    down_fields, up_fields = [], []
    I_down_boa = np.empty((q.mu_hemisphere.size, coord.size))
    for j, mu in enumerate(q.mu_hemisphere):
        r = thermal_absorption_downward(float(mu), dtau, source, B)
        down_fields.append(r.intensity_at_boundaries)
        I_down_boa[j] = r.emergent_radiance
    surf = lambertian_thermal_surface_from_quadrature(eps, B, q.mu_hemisphere, q.w_hemisphere, I_down_boa)
    for mu in q.mu_hemisphere:
        up_fields.append(thermal_absorption_upward(-float(mu), dtau, source, surf.I_up_surface).intensity_at_boundaries)
    return B, np.array(down_fields), surf, np.array(up_fields)


@pytest.mark.parametrize("eps_value", [0.0, 0.3, 0.7, 1.0])
@pytest.mark.parametrize("api", ["planck_wavelength_um", "planck_wavenumber_cm_inv", "planck_frequency_hz"])
def test_isothermal_t100_t110_t120_equilibrium(api, eps_value):
    T = 735.0
    coord = np.array([coord_in_api_units(api, w * 1e-6) for w in BRIDGE_WL_UM])
    dtau = np.random.default_rng(34).uniform(0.0, 3.0, size=(7, coord.size))
    dtau[2] = 0.0  # include a vacuum layer
    dtau[5] *= 50.0  # and an optically thick one
    B, down, surf, up = run_isothermal_column(T, api, coord, dtau, np.full(coord.size, eps_value))
    for field in (down, up):
        np.testing.assert_allclose(field, np.broadcast_to(B, field.shape), rtol=1e-13, atol=0.0)
    np.testing.assert_allclose(surf.I_up_surface, B, rtol=1e-13, atol=0.0)
    np.testing.assert_allclose(surf.F_down, np.pi * B, rtol=1e-13, atol=0.0)
