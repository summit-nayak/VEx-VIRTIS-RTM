"""T140: validation of the independent-line CO2 Voigt absorption kernel
(`venus_rt.spectroscopy.{partition_function,line_intensity,broadening,
voigt,absorption}`, SPECTROSCOPY_SPEC.md §6-§10 and §15, DECISIONS.md D053).

Every comparison is against an independent oracle
(`venus_rt.validation.spectroscopy_oracle`, which never imports
production spectroscopy code), an analytic limit, or an exact
algebraic identity. All inputs are SYNTHETIC. No HITEMP/TIPS data,
network access or login is used.

Pre-registered tolerances (fixed before the comparisons were run; D053):
* S(T)/S_ref vs 50-digit oracle: rel <= 1e-14·(1 + |a| + |ln r|), where
  a = c2 E''|1/T − 1/T_ref| and r = S/S_ref (exponent conditioning).
* sigma_G, gamma_L, number density vs 50-digit oracle: rel <= 1e-14.
* Voigt (wofz) vs numerical convolution: rel <= 1e-9 (bounded by the
  oracle quadrature, epsrel 1e-13 per sub-interval).
* Gaussian limit (gamma_L = 0): rel <= 1e-13 for |x| <= 10 sigma_G.
* Untruncated profile area and ∫sigma_line = S(T): |rel| <= 1e-10.
* Optical depth cm-route vs m-route: rel <= 1e-15.
* Grid convergence: observed trapezoid order in [1.8, 2.2].
"""

from __future__ import annotations

import ast
import inspect
import math
import warnings
from decimal import Decimal
from pathlib import Path

import numpy as np
import pytest
from scipy.integrate import quad

from venus_rt.spectroscopy import absorption as absmod
from venus_rt.spectroscopy import broadening, line_intensity, partition_function, voigt
from venus_rt.spectroscopy.absorption import (
    PRESSURE_SHIFT_POLICY,
    SpectralLine,
    absorption_coefficient_cm_inv,
    line_cross_section,
    line_set_cross_section,
    line_state,
    optical_depth_from_alpha_cm_inv,
    optical_depth_from_alpha_m_inv,
    spectral_line_from_par_record,
    validate_wavenumber_grid,
)
from venus_rt.spectroscopy.broadening import (
    GAUSSIAN_HWHM_PER_SIGMA,
    doppler_hwhm_from_sigma,
    doppler_sigma_cm_inv,
    lorentz_hwhm_cm_inv,
)
from venus_rt.spectroscopy.co2_isotopologues import isotopologue_by_afgl, renormalized_line_intensity
from venus_rt.spectroscopy.hitran_par import parse_par_lines
from venus_rt.spectroscopy.line_intensity import (
    abundance_scale,
    line_intensity_at_temperature,
    line_intensity_ratio,
)
from venus_rt.spectroscopy.partition_function import PartitionFunctionTable
from venus_rt.spectroscopy.units import (
    HITRAN_REFERENCE_TEMPERATURE_K,
    SECOND_RADIATION_CONSTANT_CM_K,
    absorption_coefficient_cm_inv_to_m_inv,
    ideal_gas_number_density_per_cm3,
)
from venus_rt.spectroscopy.voigt import voigt_profile
from venus_rt.validation.spectroscopy_oracle import (
    oracle_doppler_sigma_cm_inv,
    oracle_gaussian,
    oracle_linear_interpolation,
    oracle_line_intensity_ratio,
    oracle_lorentz_hwhm_cm_inv,
    oracle_lorentzian,
    oracle_number_density_per_cm3,
    oracle_voigt_convolution,
)

FIXTURE = Path(__file__).parent / "fixtures" / "synthetic_co2_hitran160.par"
ISO626 = isotopologue_by_afgl("626")
ISO838 = isotopologue_by_afgl("838")
ATM = 101325.0


def synthetic_q(T):
    """Nonlinear, positive, synthetic Q(T) (NOT a real partition function)."""
    T = np.asarray(T, dtype=float)
    return 1.0 + 0.9 * T + 2.0e-4 * T**2 + 5.0 * np.sqrt(T)


def synthetic_table(t_min=50.0, t_max=3500.0, step=1.0) -> PartitionFunctionTable:
    T = np.arange(t_min, t_max + 0.5 * step, step)
    return PartitionFunctionTable(T, synthetic_q(T))


def line626(**kw) -> SpectralLine:
    base = dict(
        nu0_cm_inv=9803.921569,
        s_ref=1.234e-25,
        e_lower_cm_inv=1234.5678,
        gamma_air=0.0712,
        gamma_self=0.093,
        n_air=0.72,
        isotopologue_id=ISO626.local_id,
        molar_mass_g_per_mol=ISO626.molar_mass_g_per_mol,
        reference_abundance=ISO626.terrestrial_abundance,
    )
    base.update(kw)
    return SpectralLine(**base)


TABLE = synthetic_table()


def state_for(line, T=735.0, p_total=ATM, p_co2=ATM, mode="database_native", a=None, table=TABLE):
    return line_state(
        line,
        temperature_k=T,
        p_total_pa=p_total,
        p_co2_pa=p_co2,
        partition_function=table,
        abundance_mode=mode,
        planetary_abundance=a,
    )


# ---------------------------------------------------------------------------
# Instructions 2/43: architecture, no HITEMP/TIPS dependency
# ---------------------------------------------------------------------------


def _imports(mod):
    tree = ast.parse(inspect.getsource(mod))
    out = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom) and node.module:
            out.add(node.module)
        elif isinstance(node, ast.Import):
            out.update(a.name for a in node.names)
    return out


@pytest.mark.parametrize("mod", [partition_function, line_intensity, broadening, voigt, absmod])
def test_kernel_modules_are_architecturally_independent(mod):
    allowed_prefixes = ("__future__", "math", "numpy", "scipy.special", "dataclasses", "collections.abc",
                        "venus_rt.spectroscopy", "venus_rt.physics.constants")
    for m in _imports(mod):
        assert m.startswith(allowed_prefixes), f"{mod.__name__} imports {m}"
        for forbidden in ("rt.thermal", "korkin", "multilayer", "venus_rt.venus", "arts", "planck"):
            assert forbidden not in m


def test_oracle_module_does_not_import_production_spectroscopy():
    import venus_rt.validation.spectroscopy_oracle as om

    for m in _imports(om):
        assert not m.startswith("venus_rt"), m


def test_no_hitemp_or_tips_files_are_read():
    for mod in (partition_function, line_intensity, broadening, voigt, absmod):
        src = inspect.getsource(mod)
        assert "q7.txt" not in src and "HITEMP2024.par" not in src and "open(" not in src


# ---------------------------------------------------------------------------
# Instructions 4/5: partition-function table
# ---------------------------------------------------------------------------


def test_partition_table_validation():
    T = np.array([100.0, 200.0, 300.0])
    Q = np.array([10.0, 20.0, 30.0])
    PartitionFunctionTable(T, Q)
    bad = [
        (T[:2], Q),  # length mismatch
        (np.array([100.0, 100.0, 300.0]), Q),  # not strictly increasing
        (T[::-1], Q),  # descending
        (np.array([0.0, 200.0, 300.0]), Q),  # T <= 0
        (T, np.array([10.0, 0.0, 30.0])),  # Q <= 0
        (T, np.array([10.0, np.nan, 30.0])),
        (np.array([[100.0, 200.0]]), np.array([[1.0, 2.0]])),  # 2-D
        (np.array([100.0]), np.array([1.0])),  # one node
    ]
    for t, q in bad:
        with pytest.raises(ValueError):
            PartitionFunctionTable(t, q)


def test_partition_table_is_immutable_and_copies_inputs():
    T = np.array([100.0, 200.0, 300.0])
    Q = np.array([10.0, 20.0, 30.0])
    tab = PartitionFunctionTable(T, Q)
    T[0] = 1.0
    assert tab.temperature_grid_k[0] == 100.0
    with pytest.raises(ValueError):
        tab.q_values[0] = 5.0
    with pytest.raises(Exception):
        tab.q_values = Q  # frozen dataclass


def test_partition_exact_at_nodes_and_linear_between():
    tab = PartitionFunctionTable([100.0, 200.0, 400.0], [10.0, 30.0, 20.0])
    for t, q in [(100.0, 10.0), (200.0, 30.0), (400.0, 20.0)]:
        assert float(tab.q(t)) == q
    assert float(tab.q(150.0)) == 20.0  # midpoint
    assert float(tab.q(300.0)) == 25.0
    assert float(tab.q(125.0)) == 15.0
    for t in [117.3, 233.3, 399.99]:
        assert float(tab.q(t)) == pytest.approx(float(oracle_linear_interpolation([100, 200, 400], [10, 30, 20], t)), rel=1e-15)


def test_partition_exact_for_linear_q():
    T = np.linspace(100.0, 3000.0, 30)
    tab = PartitionFunctionTable(T, 3.0 + 0.5 * T)
    t = np.linspace(100.0, 3000.0, 997)
    np.testing.assert_allclose(tab.q(t), 3.0 + 0.5 * t, rtol=1e-14)


def test_partition_out_of_range_rejected_never_extrapolated():
    tab = PartitionFunctionTable([100.0, 200.0], [1.0, 2.0])
    for t in [99.999, 200.001, np.nan, np.inf]:
        with pytest.raises(ValueError):
            tab.q(t)
    with pytest.raises(ValueError):
        tab.q(np.array([150.0, 250.0]))


def interpolation_error(step):
    """Max relative error of linear interpolation of the nonlinear synthetic
    Q over 100-3000 K, evaluated at node midpoints (the worst case)."""
    tab = synthetic_table(100.0, 3000.0, step)
    mids = 0.5 * (tab.temperature_grid_k[1:] + tab.temperature_grid_k[:-1])
    return float(np.max(np.abs(tab.q(mids) / synthetic_q(mids) - 1.0)))


def test_partition_interpolation_error_is_quantified_and_second_order():
    steps = [1.0, 2.0, 5.0, 10.0, 25.0]
    errs = [interpolation_error(h) for h in steps]
    assert all(e > 0.0 for e in errs)  # NOT exact for nonlinear Q
    assert errs == sorted(errs)
    # Rigorous bound for linear interpolation: |err| <= h^2/8 · max|Q''| over the
    # cell; the worst cell is the first one (|Q''| largest at low T), and its
    # midpoint moves with h, so the finite-h order drifts slightly below 2.
    for h, e in zip(steps, errs):
        t = np.linspace(100.0, 100.0 + h, 201)
        q2_max = float(np.max(np.abs(4.0e-4 - 1.25 * t**-1.5)))  # analytic Q'' of synthetic_q
        assert e <= h**2 / 8.0 * q2_max / float(synthetic_q(100.0)) * (1 + 1e-9)
    # at the TIPS 1 K spacing the error for this synthetic Q is tiny but non-zero
    assert errs[0] < 1e-6


def test_partition_interpolation_order_on_constant_curvature_q():
    """For Q = a + bT + cT^2 the midpoint error of linear interpolation is
    exactly (Q(T0) + Q(T0+h))/2 - Q(T0+h/2) = c h^2/4 = h^2/8 · Q''
    in every cell: a clean second-order error, independent of T0."""
    a, b, c = 1.0, 0.9, 2.0e-4
    for h in [1.0, 2.0, 5.0, 10.0, 25.0]:
        T = np.arange(100.0, 3000.0 + 0.5 * h, h)
        tab = PartitionFunctionTable(T, a + b * T + c * T**2)
        mids = 0.5 * (T[1:] + T[:-1])
        err_abs = tab.q(mids) - (a + b * mids + c * mids**2)
        np.testing.assert_allclose(err_abs, c * h**2 / 4.0, rtol=1e-6)


# ---------------------------------------------------------------------------
# Instructions 6-11: S(T)
# ---------------------------------------------------------------------------


def test_reference_temperature_and_c2_are_central():
    assert HITRAN_REFERENCE_TEMPERATURE_K == 296.0
    assert SECOND_RADIATION_CONSTANT_CM_K == pytest.approx(1.4387768775039337, rel=1e-15)
    for mod in (line_intensity, broadening, absmod):
        src = inspect.getsource(mod)
        assert "296.0" not in src.replace("HITRAN_REFERENCE_TEMPERATURE_K", "")
        assert "1.4387" not in src


def test_s_t_ref_identity_exact():
    for S in [1e-30, 1e-25, 1e-19]:
        for E in [0.0, 1.0, 1000.0, 10000.0]:
            for nu in [10.0, 667.0, 2349.0, 9803.92, 12000.0]:
                s = float(line_intensity_at_temperature(S, nu, E, 296.0, 286.094, 286.094))
                assert s == pytest.approx(S, rel=2e-16)


S_T_GRID_T = [100.0, 150.0, 200.0, 250.0, 296.0, 400.0, 500.0, 735.0, 1000.0, 1500.0, 2000.0, 3000.0]
S_T_GRID_NU = [500.0, 2349.0, 5000.0, 8000.0, 9803.92, 10500.0]
S_T_GRID_E = [0.0, 10.0, 100.0, 1000.0, 3000.0, 6000.0, 10000.0]


def test_s_t_high_precision_oracle_grid():
    q_ref = 286.094
    n = 0
    for T in S_T_GRID_T:
        q_t = q_ref * (T / 296.0) ** 1.5 + 1.0  # synthetic positive Q(T)
        for nu in S_T_GRID_NU:
            for E in S_T_GRID_E:
                r = float(line_intensity_ratio(nu, E, T, q_ref, q_t))
                ref = oracle_line_intensity_ratio(nu, E, T, q_ref, q_t)
                a = SECOND_RADIATION_CONSTANT_CM_K * E * abs(1 / T - 1 / 296.0)
                tol = 1e-14 * (1.0 + a + abs(math.log(float(ref))))
                rel = float(abs((Decimal(r) - ref) / ref))
                assert rel <= tol, (T, nu, E, rel, tol)
                n += 1
    assert n == len(S_T_GRID_T) * len(S_T_GRID_NU) * len(S_T_GRID_E)


def test_s_t_stimulated_emission_uses_expm1_regime():
    """Tiny c2 nu/T: naive (1-exp(-x)) would lose digits; production does not."""
    nu, T = 1e-6, 3000.0
    r = float(line_intensity_ratio(nu, 0.0, T, 1.0, 1.0))
    ref = oracle_line_intensity_ratio(nu, 0.0, T, 1.0, 1.0)
    assert float(abs((Decimal(r) - ref) / ref)) < 1e-14


def test_s_t_underflow_is_deterministic_zero_without_nan_or_warning():
    with warnings.catch_warnings():
        warnings.simplefilter("error")
        s = float(line_intensity_at_temperature(1e-25, 9800.0, 1.0e6, 100.0, 1.0, 1.0))
    assert s == 0.0


def test_s_t_input_validation():
    good = dict(s_ref=1e-25, nu0_cm_inv=9800.0, e_lower_cm_inv=100.0, temperature_k=300.0, q_ref=1.0, q_t=1.0)
    for key, bad in [("s_ref", 0.0), ("s_ref", -1.0), ("nu0_cm_inv", 0.0), ("e_lower_cm_inv", -1.0),
                     ("temperature_k", 0.0), ("q_ref", 0.0), ("q_t", -1.0), ("temperature_k", np.nan)]:
        kw = dict(good)
        kw[key] = bad
        with pytest.raises(ValueError):
            line_intensity_at_temperature(**kw)


def test_s_t_physical_sanity_boltzmann_factor():
    """At fixed Q, a higher-E'' line gains relatively more when heated."""
    lo = float(line_intensity_ratio(9800.0, 0.0, 735.0, 1.0, 1.0))
    hi = float(line_intensity_ratio(9800.0, 3000.0, 735.0, 1.0, 1.0))
    assert hi > lo


# ---------------------------------------------------------------------------
# Instruction 12/33: abundance scale and number-density bookkeeping
# ---------------------------------------------------------------------------


def test_abundance_scale_modes():
    assert abundance_scale("database_native", ISO626.terrestrial_abundance) == 1.0
    s = abundance_scale("planetary_renormalized", ISO626.terrestrial_abundance, 0.9)
    assert s == pytest.approx(0.9 / ISO626.terrestrial_abundance, rel=1e-15)
    # consistent with the T130 helper
    assert s * 1e-25 == pytest.approx(float(renormalized_line_intensity(1e-25, ISO626.terrestrial_abundance, 0.9)), rel=1e-15)


def test_abundance_scale_rejections():
    with pytest.raises(ValueError):
        abundance_scale("planetary_renormalized", 0.98)  # missing planetary abundance
    with pytest.raises(ValueError):
        abundance_scale("database_native", 0.98, 0.9)  # native mode takes none
    for bad in (0.0, -0.1, 1.5, np.nan):
        with pytest.raises(ValueError):
            abundance_scale("planetary_renormalized", 0.98, bad)
        with pytest.raises(ValueError):
            abundance_scale("database_native", bad)
    with pytest.raises(ValueError):
        abundance_scale("venus_default", 0.98)


def test_abundance_scaling_is_separate_from_temperature_scaling():
    st_native = state_for(line626())
    st_renorm = state_for(line626(), mode="planetary_renormalized", a=0.5)
    assert st_renorm.s_t == st_native.s_t
    assert st_renorm.s_effective == pytest.approx(st_native.s_t * 0.5 / ISO626.terrestrial_abundance, rel=1e-15)


def test_abundance_double_count_negative_control():
    """Correct: alpha = n_CO2_total · S_ref·a/I_a · phi. Wrong: also using
    n_iso = a·n_CO2 applies a twice and is detectably different."""
    a = 0.9
    n_total = float(ideal_gas_number_density_per_cm3(ATM, 735.0))
    st = state_for(line626(), mode="planetary_renormalized", a=a)
    grid = np.linspace(9803.0, 9804.8, 181)
    sigma = line_cross_section(grid, st, wing_cutoff_cm_inv=5.0)
    alpha_correct = absorption_coefficient_cm_inv(n_total, sigma)
    alpha_double = absorption_coefficient_cm_inv(a * n_total, sigma)
    # equivalent per-isotopologue route: n_iso · (S_ref / I_a)
    st_unweighted = state_for(line626(), mode="planetary_renormalized", a=1.0)
    alpha_iso_route = absorption_coefficient_cm_inv(a * n_total, line_cross_section(grid, st_unweighted, wing_cutoff_cm_inv=5.0))
    np.testing.assert_allclose(alpha_iso_route, alpha_correct, rtol=1e-14)
    ratio = alpha_double[alpha_correct > 0] / alpha_correct[alpha_correct > 0]
    np.testing.assert_allclose(ratio, a, rtol=1e-14)
    assert abs(ratio[0] - 1.0) > 0.05


# ---------------------------------------------------------------------------
# Instructions 13-15: molecular mass and Doppler width
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("iso", [ISO626, ISO838])
@pytest.mark.parametrize("T", [100.0, 296.0, 735.0, 3000.0])
@pytest.mark.parametrize("nu", [667.0, 9803.92, 10500.0])
def test_doppler_sigma_vs_oracle(iso, T, nu):
    s = float(doppler_sigma_cm_inv(nu, T, iso.molar_mass_g_per_mol))
    ref = float(oracle_doppler_sigma_cm_inv(nu, T, iso.molar_mass_g_per_mol))
    assert s == pytest.approx(ref, rel=1e-14)


def test_doppler_scaling_laws_and_isotopologue_mass():
    base = float(doppler_sigma_cm_inv(9800.0, 400.0, ISO626.molar_mass_g_per_mol))
    assert float(doppler_sigma_cm_inv(2 * 9800.0, 400.0, ISO626.molar_mass_g_per_mol)) == pytest.approx(2 * base, rel=1e-15)
    assert float(doppler_sigma_cm_inv(9800.0, 4 * 400.0, ISO626.molar_mass_g_per_mol)) == pytest.approx(2 * base, rel=1e-15)
    heavy = float(doppler_sigma_cm_inv(9800.0, 400.0, ISO838.molar_mass_g_per_mol))
    assert heavy / base == pytest.approx(math.sqrt(ISO626.molar_mass_g_per_mol / ISO838.molar_mass_g_per_mol), rel=1e-15)
    assert heavy < base


def test_doppler_hwhm_is_reporting_only_conversion():
    assert GAUSSIAN_HWHM_PER_SIGMA == pytest.approx(math.sqrt(2 * math.log(2)), rel=1e-16)
    s = 0.0123
    h = float(doppler_hwhm_from_sigma(s))
    # the Gaussian really falls to half maximum at the HWHM
    assert oracle_gaussian(h, s) / oracle_gaussian(0.0, s) == pytest.approx(0.5, rel=1e-14)
    # line_state stores sigma, not HWHM
    st = state_for(line626(), p_total=0.0, p_co2=0.0)
    assert st.sigma_g_cm_inv == pytest.approx(float(doppler_sigma_cm_inv(9803.921569, 735.0, ISO626.molar_mass_g_per_mol)), rel=1e-15)


# ---------------------------------------------------------------------------
# Instructions 16-19: pressure inputs, Lorentz width, no shift
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("T", [150.0, 296.0, 735.0])
@pytest.mark.parametrize("p_total,p_co2", [(ATM, ATM), (3.0e5, 2.9e5), (1.0e5, 0.0), (9.0e6, 8.7e6)])
def test_lorentz_vs_oracle(T, p_total, p_co2):
    g = float(lorentz_hwhm_cm_inv(0.0712, 0.093, 0.72, T, p_total, p_co2))
    ref = float(oracle_lorentz_hwhm_cm_inv(0.0712, 0.093, 0.72, T, p_total, p_co2))
    assert g == pytest.approx(ref, rel=1e-14)


def test_lorentz_limits():
    ga, gs, n = 0.0712, 0.093, 0.72
    # A zero pressure
    assert float(lorentz_hwhm_cm_inv(ga, gs, n, 500.0, 0.0, 0.0)) == 0.0
    # B pure CO2
    assert float(lorentz_hwhm_cm_inv(ga, gs, n, 296.0, ATM, ATM)) == pytest.approx(gs, rel=1e-15)
    assert float(lorentz_hwhm_cm_inv(99.0, gs, n, 296.0, ATM, ATM)) == pytest.approx(gs, rel=1e-15)
    # C no CO2
    assert float(lorentz_hwhm_cm_inv(ga, 99.0, n, 296.0, ATM, 0.0)) == pytest.approx(ga, rel=1e-15)
    # D doubling pressure at fixed composition
    g1 = float(lorentz_hwhm_cm_inv(ga, gs, n, 600.0, 2.0e5, 1.5e5))
    g2 = float(lorentz_hwhm_cm_inv(ga, gs, n, 600.0, 4.0e5, 3.0e5))
    assert g2 == pytest.approx(2 * g1, rel=1e-15)
    # E temperature scaling (296/T)^n_air applied to BOTH terms (baseline)
    g296 = float(lorentz_hwhm_cm_inv(ga, gs, n, 296.0, 2.0e5, 1.5e5))
    assert g1 == pytest.approx(g296 * (296.0 / 600.0) ** n, rel=1e-15)


def test_lorentz_pressure_validation_and_no_self_exponent():
    for p_tot, p_co2 in [(1e5, 2e5), (1e5, -1.0), (-1.0, 0.0), (np.nan, 0.0)]:
        with pytest.raises(ValueError):
            lorentz_hwhm_cm_inv(0.07, 0.09, 0.7, 300.0, p_tot, p_co2)
    params = inspect.signature(lorentz_hwhm_cm_inv).parameters
    assert "n_self" not in params
    assert set(params) == {"gamma_air", "gamma_self", "n_air", "temperature_k", "p_total_pa", "p_co2_pa"}


def test_no_pressure_shift():
    line = line626()
    st = state_for(line, p_total=9.0e6, p_co2=9.0e6)
    assert st.nu_center_cm_inv == line.nu0_cm_inv
    assert st.pressure_shift_applied is False
    assert "nu_center = nu0" in PRESSURE_SHIFT_POLICY
    rec = parse_par_lines(FIXTURE.read_text().splitlines())[0]
    assert rec.delta_air != 0.0  # the record HAS a shift...
    assert state_for(spectral_line_from_par_record(rec)).nu_center_cm_inv == rec.nu  # ...not applied


# ---------------------------------------------------------------------------
# Instructions 20-24: Voigt profile
# ---------------------------------------------------------------------------

VOIGT_REGIMES = {
    "gaussian_dominated": (0.0122, 0.0005),
    "comparable": (0.0122, 0.0122),
    "lorentz_dominated": (0.0122, 1.5),
}


@pytest.mark.parametrize("regime", sorted(VOIGT_REGIMES))
def test_voigt_vs_independent_convolution_oracle(regime):
    s, g = VOIGT_REGIMES[regime]
    w = s + g
    for x in [0.0, 0.2 * s, s, 2 * w, 5 * w, 20 * w, 100 * w]:
        p = float(voigt_profile(x, 0.0, s, g))
        o = oracle_voigt_convolution(x, s, g)
        assert p == pytest.approx(o, rel=1e-9), (regime, x)


@pytest.mark.parametrize("regime", sorted(VOIGT_REGIMES))
def test_voigt_untruncated_area_is_one(regime):
    s, g = VOIGT_REGIMES[regime]
    w = s + g
    f = lambda x: float(voigt_profile(x, 0.0, s, g))  # noqa: E731
    core, _ = quad(f, -50 * w, 50 * w, points=[0.0], epsabs=0.0, epsrel=1e-13, limit=500)
    tail, _ = quad(f, 50 * w, np.inf, epsabs=0.0, epsrel=1e-12, limit=500)
    assert core + 2 * tail == pytest.approx(1.0, abs=1e-10)


def test_voigt_gaussian_limit():
    s = 0.0122
    x = np.linspace(-10 * s, 10 * s, 401)
    p = voigt_profile(x, 0.0, s, 0.0)
    ref = np.array([oracle_gaussian(v, s) for v in x])
    np.testing.assert_allclose(p, ref, rtol=1e-13)


def test_voigt_lorentz_dominated_limit_diagnostic():
    s, g = 1e-3, 1.0
    for x in [0.0, 1.0, 5.0, 30.0]:
        p = float(voigt_profile(x, 0.0, s, g))
        ref = oracle_lorentzian(x, g)
        # leading correction is O((sigma/gamma)^2) = 1e-6
        assert abs(p / ref - 1.0) < 5e-6


def test_voigt_center_symmetry_and_translation():
    s, g = 0.0122, 0.05
    x = np.linspace(0.0, 1.0, 51)
    np.testing.assert_array_equal(voigt_profile(x, 0.0, s, g), voigt_profile(-x, 0.0, s, g))
    np.testing.assert_allclose(voigt_profile(9800.0 + x, 9800.0, s, g), voigt_profile(x, 0.0, s, g), rtol=1e-9)


def test_voigt_input_validation_and_positivity():
    with pytest.raises(ValueError):
        voigt_profile(0.0, 0.0, 0.0, 0.1)  # sigma must be > 0
    with pytest.raises(ValueError):
        voigt_profile(0.0, 0.0, 0.01, -0.1)
    with pytest.raises(ValueError):
        voigt_profile(np.nan, 0.0, 0.01, 0.1)
    x = np.linspace(-1e3, 1e3, 20001)
    for s, g in VOIGT_REGIMES.values():
        assert np.all(voigt_profile(x, 0.0, s, g) >= 0.0)


# ---------------------------------------------------------------------------
# Instructions 25-29: cross section, area, cutoff and grid convergence
# ---------------------------------------------------------------------------

AREA_CASES = [
    (296.0, 0.0, 0.0),  # zero pressure: pure Doppler
    (296.0, ATM, ATM),
    (735.0, ATM, ATM),
    (735.0, 5.0e6, 4.8e6),
    (150.0, 1.0e4, 1.0e4),
]


@pytest.mark.parametrize("T,p_tot,p_co2", AREA_CASES)
def test_integrated_cross_section_equals_s_t(T, p_tot, p_co2):
    st = state_for(line626(), T=T, p_total=p_tot, p_co2=p_co2)
    c = st.nu_center_cm_inv
    w = st.sigma_g_cm_inv + st.gamma_l_cm_inv
    f = lambda nu: float(st.cross_section_untruncated(nu))  # noqa: E731
    core, _ = quad(f, c - 50 * w, c + 50 * w, points=[c], epsabs=0.0, epsrel=1e-13, limit=500)
    if st.gamma_l_cm_inv > 0:
        tail_hi, _ = quad(f, c + 50 * w, np.inf, epsabs=0.0, epsrel=1e-12, limit=500)
        tail_lo, _ = quad(f, -np.inf, c - 50 * w, epsabs=0.0, epsrel=1e-12, limit=500)
    else:
        tail_hi = tail_lo = 0.0
    assert (core + tail_hi + tail_lo) / st.s_effective == pytest.approx(1.0, abs=1e-10)


def truncated_area_fraction(st, W):
    c = st.nu_center_cm_inv
    f = lambda nu: float(voigt_profile(nu, c, st.sigma_g_cm_inv, st.gamma_l_cm_inv))  # noqa: E731
    val, _ = quad(f, c - W, c + W, points=[c], epsabs=0.0, epsrel=1e-13, limit=1000)
    return val


@pytest.mark.parametrize("T,p_tot,p_co2", [(735.0, ATM, ATM), (735.0, 5.0e6, 4.8e6)])
def test_cutoff_area_convergence(T, p_tot, p_co2):
    st = state_for(line626(), T=T, p_total=p_tot, p_co2=p_co2)
    w = st.sigma_g_cm_inv + st.gamma_l_cm_inv
    ks = [1, 3, 10, 30, 100, 300, 1000]
    areas = [truncated_area_fraction(st, k * w) for k in ks]
    assert all(b > a for a, b in zip(areas, areas[1:]))  # monotone increase
    assert all(a < 1.0 for a in areas)  # truncation always loses area, never renormalized
    missing = [1.0 - a for a in areas]
    assert missing[-1] < 1e-3
    # asymptotically the missing area is the Lorentzian tail 2*gamma/(pi*W)
    W = ks[-1] * w
    assert missing[-1] / (2 * st.gamma_l_cm_inv / (math.pi * W)) == pytest.approx(1.0, rel=0.01)


def test_truncated_line_is_not_renormalized_and_zero_outside_cutoff():
    st = state_for(line626(), p_total=5.0e6, p_co2=5.0e6)
    W = 3.0
    grid = np.linspace(st.nu_center_cm_inv - 10.0, st.nu_center_cm_inv + 10.0, 20001)
    sig = line_cross_section(grid, st, wing_cutoff_cm_inv=W)
    outside = np.abs(grid - st.nu_center_cm_inv) > W
    assert np.all(sig[outside] == 0.0)
    inside = ~outside
    np.testing.assert_allclose(sig[inside], st.cross_section_untruncated(grid[inside]), rtol=1e-15)


def test_wing_cutoff_is_mandatory():
    st = state_for(line626())
    grid = np.linspace(9800.0, 9808.0, 11)
    with pytest.raises(TypeError):
        line_cross_section(grid, st)  # type: ignore[call-arg]
    with pytest.raises(TypeError):
        line_set_cross_section(grid, [st])  # type: ignore[call-arg]
    for bad in (0.0, -1.0, np.inf, np.nan):
        with pytest.raises(ValueError):
            line_cross_section(grid, st, wing_cutoff_cm_inv=bad)
    for fn in (line_cross_section, line_set_cross_section):
        p = inspect.signature(fn).parameters["wing_cutoff_cm_inv"]
        assert p.default is inspect.Parameter.empty and p.kind is inspect.Parameter.KEYWORD_ONLY


def test_grid_convergence_separate_from_cutoff_error():
    st = state_for(line626(), p_total=ATM, p_co2=ATM)
    c = st.nu_center_cm_inv
    W = 50 * (st.sigma_g_cm_inv + st.gamma_l_cm_inv)
    exact_truncated = truncated_area_fraction(st, W) * st.s_effective
    errs, hs = [], []
    for k in range(6, 12):
        n = 2**k + 1
        grid = np.linspace(c - W, c + W, n)
        sig = line_cross_section(grid, st, wing_cutoff_cm_inv=W)
        errs.append(abs(np.trapezoid(sig, grid) / exact_truncated - 1.0))
        hs.append(grid[1] - grid[0])
    orders = [math.log(errs[i] / errs[i + 1]) / math.log(hs[i] / hs[i + 1]) for i in range(len(errs) - 1)]
    assert 1.8 < orders[-1] < 2.2
    assert errs[-1] < 1e-7
    # the cutoff error is separate and larger than the finest grid error here
    assert 1.0 - exact_truncated / st.s_effective > errs[-1]


# ---------------------------------------------------------------------------
# Instructions 30-35: number density, alpha, tau
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("p,T", [(1.0, 100.0), (ATM, 296.0), (9.2e6, 735.0), (123.4, 3000.0)])
def test_number_density_vs_oracle(p, T):
    assert float(ideal_gas_number_density_per_cm3(p, T)) == pytest.approx(float(oracle_number_density_per_cm3(p, T)), rel=1e-14)


def test_number_density_scaling():
    n = float(ideal_gas_number_density_per_cm3(ATM, 500.0))
    assert float(ideal_gas_number_density_per_cm3(3 * ATM, 500.0)) == pytest.approx(3 * n, rel=1e-15)
    assert float(ideal_gas_number_density_per_cm3(ATM, 1000.0)) == pytest.approx(n / 2, rel=1e-15)
    # Pa -> cm^-3: n_m3 / 1e6
    assert n == pytest.approx(ATM / (1.380649e-23 * 500.0) / 1.0e6, rel=1e-15)


def test_alpha_units_and_si_boundary():
    sigma = np.array([0.0, 1e-24, 3e-22])
    n = 2.5e19
    alpha = absorption_coefficient_cm_inv(n, sigma)
    np.testing.assert_array_equal(alpha, n * sigma)
    np.testing.assert_allclose(absorption_coefficient_cm_inv_to_m_inv(alpha), 100.0 * alpha, rtol=1e-16)
    with pytest.raises(ValueError):
        absorption_coefficient_cm_inv(-1.0, sigma)
    with pytest.raises(ValueError):
        absorption_coefficient_cm_inv(n, np.array([-1e-30]))


def test_optical_depth_cm_vs_m_route():
    alpha_cm = np.array([0.0, 1.3e-7, 4.2e-3, 0.77])
    for L_m in [0.0, 1.0, 1234.5, 5.0e4]:
        tau_cm = optical_depth_from_alpha_cm_inv(alpha_cm, L_m * 100.0)
        tau_m = optical_depth_from_alpha_m_inv(absorption_coefficient_cm_inv_to_m_inv(alpha_cm), L_m)
        np.testing.assert_allclose(tau_m, tau_cm, rtol=1e-15, atol=0.0)
    assert np.all(optical_depth_from_alpha_cm_inv(alpha_cm, 0.0) == 0.0)
    for bad in (-1.0, np.nan, np.inf):
        with pytest.raises(ValueError):
            optical_depth_from_alpha_cm_inv(alpha_cm, bad)
        with pytest.raises(ValueError):
            optical_depth_from_alpha_m_inv(alpha_cm, bad)


# ---------------------------------------------------------------------------
# Instruction 37: single-line end-to-end oracle
# ---------------------------------------------------------------------------


def test_single_line_end_to_end_oracle():
    T, p_tot, p_co2, L_cm = 735.0, 3.0e5, 2.85e5, 2.5e4
    line = line626()
    # independent Q interpolation on the same synthetic nodes
    nodes_T = TABLE.temperature_grid_k
    nodes_Q = TABLE.q_values
    i = int(np.searchsorted(nodes_T, T))
    q_t_o = oracle_linear_interpolation(nodes_T[i - 1 : i + 1], nodes_Q[i - 1 : i + 1], T)
    j = int(np.searchsorted(nodes_T, 296.0))
    q_r_o = oracle_linear_interpolation(nodes_T[j - 1 : j + 1], nodes_Q[j - 1 : j + 1], 296.0)
    s_o = Decimal(line.s_ref) * oracle_line_intensity_ratio(line.nu0_cm_inv, line.e_lower_cm_inv, T, q_r_o, q_t_o)
    sg_o = float(oracle_doppler_sigma_cm_inv(line.nu0_cm_inv, T, line.molar_mass_g_per_mol))
    gl_o = float(oracle_lorentz_hwhm_cm_inv(line.gamma_air, line.gamma_self, line.n_air, T, p_tot, p_co2))
    n_o = float(oracle_number_density_per_cm3(p_co2, T))

    st = state_for(line, T=T, p_total=p_tot, p_co2=p_co2)
    assert st.q_t == pytest.approx(float(q_t_o), rel=1e-15)
    assert st.q_ref == pytest.approx(float(q_r_o), rel=1e-15)
    assert st.s_t == pytest.approx(float(s_o), rel=1e-13)
    assert st.sigma_g_cm_inv == pytest.approx(sg_o, rel=1e-14)
    assert st.gamma_l_cm_inv == pytest.approx(gl_o, rel=1e-14)
    n = float(ideal_gas_number_density_per_cm3(p_co2, T))
    assert n == pytest.approx(n_o, rel=1e-14)

    offsets = [0.0, 0.01, 0.1, 0.5, 2.0]
    grid = np.array([line.nu0_cm_inv + d for d in offsets])
    sig = line_cross_section(grid, st, wing_cutoff_cm_inv=10.0)
    tau = optical_depth_from_alpha_cm_inv(absorption_coefficient_cm_inv(n, sig), L_cm)
    for k, d in enumerate(offsets):
        dx = grid[k] - line.nu0_cm_inv  # exact offset the production code sees
        phi_o = oracle_voigt_convolution(dx, sg_o, gl_o)
        sig_o = float(s_o) * phi_o
        tau_o = n_o * sig_o * L_cm
        assert sig[k] == pytest.approx(sig_o, rel=1e-9)
        assert tau[k] == pytest.approx(tau_o, rel=1e-9)


# ---------------------------------------------------------------------------
# Instructions 38-42: small line set
# ---------------------------------------------------------------------------


def small_line_set():
    recs = parse_par_lines(FIXTURE.read_text().splitlines())
    lines = [spectral_line_from_par_record(r) for r in recs]
    # plus three synthetic 626 lines near 9804 cm^-1
    lines += [line626(nu0_cm_inv=9804.3, s_ref=5e-26), line626(nu0_cm_inv=9803.1, s_ref=2e-25, e_lower_cm_inv=10.0),
              line626(nu0_cm_inv=9806.0, s_ref=7e-27, gamma_self=0.12)]
    return lines


def tables_for(lines):
    return {ln.isotopologue_id: TABLE for ln in lines}


def states_for(lines, T=735.0, p=2.0e5):
    return [state_for(ln, T=T, p_total=p, p_co2=p, table=TABLE) for ln in lines]


GRID = np.linspace(9800.0, 9810.0, 4001)


def test_superposition_exact_and_permutation_invariant():
    states = states_for(small_line_set())
    W = 5.0
    total = line_set_cross_section(GRID, states, wing_cutoff_cm_inv=W)
    summed = sum(line_cross_section(GRID, s, wing_cutoff_cm_inv=W) for s in states)
    np.testing.assert_allclose(total, summed, rtol=1e-14, atol=0.0)
    rng = np.random.default_rng(140)
    for _ in range(5):
        perm = [states[i] for i in rng.permutation(len(states))]
        np.testing.assert_allclose(line_set_cross_section(GRID, perm, wing_cutoff_cm_inv=W), total, rtol=1e-14, atol=0.0)


def test_duplicating_a_line_doubles_only_its_contribution():
    states = states_for(small_line_set())
    W = 5.0
    total = line_set_cross_section(GRID, states, wing_cutoff_cm_inv=W)
    dup = line_set_cross_section(GRID, states + [states[-2]], wing_cutoff_cm_inv=W)
    np.testing.assert_allclose(dup - total, line_cross_section(GRID, states[-2], wing_cutoff_cm_inv=W), rtol=1e-12, atol=1e-40)


def test_line_outside_every_cutoff_contributes_zero():
    states = states_for(small_line_set())
    W = 5.0
    # fixture lines at 8000, 8333, 10500, 10000 cm^-1 are > W from the 9800-9810 grid
    far = [s for s in states if min(abs(s.nu_center_cm_inv - GRID[0]), abs(s.nu_center_cm_inv - GRID[-1])) > W
           and not (GRID[0] <= s.nu_center_cm_inv <= GRID[-1])]
    assert len(far) >= 3
    assert np.all(line_set_cross_section(GRID, far, wing_cutoff_cm_inv=W) == 0.0)
    near = [s for s in states if s not in far]
    np.testing.assert_array_equal(
        line_set_cross_section(GRID, near + far, wing_cutoff_cm_inv=W), line_set_cross_section(GRID, near, wing_cutoff_cm_inv=W)
    )


def test_heavier_isotopologue_from_fixture_uses_its_own_mass():
    recs = parse_par_lines(FIXTURE.read_text().splitlines())
    ln = spectral_line_from_par_record(recs[2])  # iso '0' -> 838
    assert ln.molar_mass_g_per_mol == ISO838.molar_mass_g_per_mol
    assert ln.reference_abundance == ISO838.terrestrial_abundance


def test_grid_rules():
    st = state_for(line626())
    for bad in (np.array([9801.0, 9800.0]), np.array([9800.0, 9800.0]), np.array([[9800.0, 9801.0]]),
                np.array([]), np.array([9800.0, np.nan]), np.array([-1.0, 1.0])):
        with pytest.raises(ValueError):
            validate_wavenumber_grid(bad)
        with pytest.raises(ValueError):
            line_cross_section(bad, st, wing_cutoff_cm_inv=1.0)


def test_positivity_through_the_chain():
    states = states_for(small_line_set())
    sig = line_set_cross_section(GRID, states, wing_cutoff_cm_inv=5.0)
    alpha = absorption_coefficient_cm_inv(1e19, sig)
    tau = optical_depth_from_alpha_cm_inv(alpha, 1e5)
    for st in states:
        assert st.s_t >= 0 and st.sigma_g_cm_inv > 0 and st.gamma_l_cm_inv >= 0
    for arr in (sig, alpha, tau):
        assert np.all(arr >= 0.0) and np.all(np.isfinite(arr))


def test_line_set_does_not_allocate_line_by_grid_matrix(monkeypatch):
    """Each line is evaluated only on its own cutoff slice."""
    calls = []
    orig = voigt.voigt_profile

    def spy(nu, *a, **k):
        calls.append(np.size(nu))
        return orig(nu, *a, **k)

    monkeypatch.setattr(absmod, "voigt_profile", spy)
    states = states_for(small_line_set())
    line_set_cross_section(GRID, states, wing_cutoff_cm_inv=0.5)
    assert max(calls) < GRID.size


# ---------------------------------------------------------------------------
# Instruction 36: software bridge to T100
# ---------------------------------------------------------------------------


def test_bridge_to_t100_optical_depth_and_transport():
    from venus_rt.rt.thermal.absorption_only import thermal_absorption_upward
    from venus_rt.rt.thermal.planck import planck_wavenumber_cm_inv

    layers = [(735.0, 9.0e6, 8.7e6, 2.0e5), (500.0, 1.0e6, 9.6e5, 3.0e5), (300.0, 1.0e5, 9.6e4, 5.0e5)]  # (T, p, p_co2, path_cm)
    grid = np.linspace(9800.0, 9810.0, 801)
    lines = small_line_set()
    dtau = np.empty((len(layers), grid.size))
    temps = []
    for k, (T, p, pc, L) in enumerate(layers):
        states = [state_for(ln, T=T, p_total=p, p_co2=pc, table=TABLE) for ln in lines]
        sig = line_set_cross_section(grid, states, wing_cutoff_cm_inv=5.0)
        alpha_m = absorption_coefficient_cm_inv_to_m_inv(
            absorption_coefficient_cm_inv(float(ideal_gas_number_density_per_cm3(pc, T)), sig)
        )
        dtau[k] = optical_depth_from_alpha_m_inv(alpha_m, L / 100.0)
        temps.append(T)
    dtau_toa_first = dtau[::-1]  # T100 layers ordered TOA -> BOA
    source = planck_wavenumber_cm_inv(np.array(temps[::-1]), grid)
    res = thermal_absorption_upward(-0.8, dtau_toa_first, source, planck_wavenumber_cm_inv(735.0, grid))
    assert dtau.shape == (3, grid.size)
    assert res.intensity_at_boundaries.shape == (4, grid.size)
    assert np.all(np.isfinite(res.intensity_at_boundaries)) and np.all(res.intensity_at_boundaries >= 0.0)
    assert np.all(dtau >= 0.0) and dtau.max() > 0.0
