"""Acceptance tests for T210 Venus Continuum Absorption (CIA) interface (D062).

Test coverage:
  - T1: Amagat density calculation matches exact analytic STP values and number densities.
  - T2: Exact numerical coefficients for Bezard2011 and Fedorova2015 across 1.02, 1.10, 1.18, and 1.74 µm.
  - T3: Strict window masking (returns 0.0 outside defined window bounds).
  - T4: Hydrostatic column-density consistency and layer subdivision invariance.
  - T5: Temperature dependence scaling factor (T_ref / T)^eta.
  - Custom ConstantScalingContinuumModel and input validation.
"""

from __future__ import annotations

import math
import numpy as np
import pytest

from venus_rt.atmosphere import build_venus_atmosphere
from venus_rt.atmosphere.data_models import AtmosphericLayers
from venus_rt.physics.constants import BOLTZMANN_CONSTANT_J_PER_K
from venus_rt.spectroscopy import (
    AMAGAT_DENSITY_MOLECULES_PER_CM3,
    AMAGAT_DENSITY_MOLECULES_PER_M3,
    STANDARD_PRESSURE_BAR,
    STANDARD_PRESSURE_PA,
    STANDARD_TEMPERATURE_K,
    Bezard2011ContinuumModel,
    CalibratedWindowContinuumModel,
    ConstantScalingContinuumModel,
    Fedorova2015ContinuumModel,
    WindowContinuumSpec,
    WindowedEmpiricalContinuumModel,
    compute_continuum_optical_depth,
    compute_layer_amagat_density,
)


# =============================================================================
# T1: Amagat density calculation against exact analytic STP values
# =============================================================================


def test_t1_amagat_density_stp_exact() -> None:
    """T1: Verify amagat density matches exact analytic 1.0 at STP."""
    # Standard temperature and pressure: T0 = 273.15 K, P0 = 1.01325 bar
    d_stp = compute_layer_amagat_density(
        pressure_bar=STANDARD_PRESSURE_BAR,
        temperature_k=STANDARD_TEMPERATURE_K,
        x_co2=1.0,
    )
    assert d_stp == pytest.approx(1.0, rel=1e-15)

    # With Venus nominal CO2 volume mixing ratio (0.965)
    d_venus_stp = compute_layer_amagat_density(
        pressure_bar=STANDARD_PRESSURE_BAR,
        temperature_k=STANDARD_TEMPERATURE_K,
        x_co2=0.965,
    )
    assert d_venus_stp == pytest.approx(0.965, rel=1e-15)


def test_t1_amagat_number_density_consistency() -> None:
    """T1: Verify d_amagat * n0 equals P / (k_B * T) to double precision."""
    # Test random atmospheric condition (e.g. Venus surface ~ 92 bar, 735 K)
    p_bar = 92.10
    t_k = 735.30
    x_co2 = 0.965

    d_amagat = compute_layer_amagat_density(p_bar, t_k, x_co2=x_co2)

    # Number density in molecules / m^3:
    n_co2_m3_from_amagat = d_amagat * AMAGAT_DENSITY_MOLECULES_PER_M3

    # Number density directly from ideal gas law:
    p_pa = p_bar * 1.0e5
    n_co2_m3_from_ideal_gas = (p_pa / (BOLTZMANN_CONSTANT_J_PER_K * t_k)) * x_co2

    # Should match to machine precision
    assert n_co2_m3_from_amagat == pytest.approx(n_co2_m3_from_ideal_gas, rel=1e-14)

    # In cm^-3 units:
    n_co2_cm3_from_amagat = d_amagat * AMAGAT_DENSITY_MOLECULES_PER_CM3
    assert n_co2_cm3_from_amagat == pytest.approx(n_co2_m3_from_ideal_gas * 1.0e-6, rel=1e-14)


def test_t1_amagat_scaling_properties() -> None:
    """T1: Verify linear scaling in pressure and inverse scaling in temperature."""
    p_arr = np.array([1.0, 2.0, 5.0, 10.0]) * STANDARD_PRESSURE_BAR
    t_arr = np.array([1.0, 1.0, 1.0, 1.0]) * STANDARD_TEMPERATURE_K
    d_arr = compute_layer_amagat_density(p_arr, t_arr)

    assert np.allclose(d_arr, [1.0, 2.0, 5.0, 10.0], rtol=1e-15)

    # Inverse temperature
    p_single = STANDARD_PRESSURE_BAR
    t_arr2 = np.array([273.15, 273.15 * 2, 273.15 * 4])
    d_arr2 = compute_layer_amagat_density(p_single, t_arr2)
    assert np.allclose(d_arr2, [1.0, 0.5, 0.25], rtol=1e-15)


# =============================================================================
# T2: Exact numerical coefficients for Bézard (2011) and Fedorova (2015)
# =============================================================================


def test_t2_bezard_2011_coefficients() -> None:
    """T2: Test Bezard2011ContinuumModel returns exact literature coefficients."""
    model = Bezard2011ContinuumModel(temp_exponent=0.0)

    # Midpoints of the four near-infrared windows:
    # 1.74 um: 5747 cm^-1
    # 1.18 um: 8475 cm^-1
    # 1.10 um: 9091 cm^-1
    # 1.02 um: 9804 cm^-1
    wn_centers = np.array([5747.0, 8475.0, 9091.0, 9804.0])
    temp_k = np.array([300.0, 500.0, 700.0])

    k_cont = model.evaluate_k_cont(wn_centers, temp_k)
    assert k_cont.shape == (3, 4)

    # Temperature independence (eta = 0.0)
    for layer_idx in range(3):
        # 1.74 um
        assert k_cont[layer_idx, 0] == pytest.approx(5.50e-9, rel=1e-14)
        # 1.18 um
        assert k_cont[layer_idx, 1] == pytest.approx(0.70e-9, rel=1e-14)
        # 1.10 um
        assert k_cont[layer_idx, 2] == pytest.approx(0.70e-9, rel=1e-14)
        # 1.02 um
        assert k_cont[layer_idx, 3] == pytest.approx(0.50e-9, rel=1e-14)


def test_t2_fedorova_2015_coefficients() -> None:
    """T2: Test Fedorova2015ContinuumModel returns exact updated coefficients."""
    model = Fedorova2015ContinuumModel(temp_exponent=0.0)

    wn_centers = np.array([5747.0, 8475.0, 9091.0, 9804.0])
    temp_k = np.array([400.0])

    k_cont = model.evaluate_k_cont(wn_centers, temp_k)

    # 1.74 um
    assert k_cont[0, 0] == pytest.approx(5.50e-9, rel=1e-14)
    # 1.18 um (Fedorova 2015: 0.40e-9 vs Bezard 0.70e-9)
    assert k_cont[0, 1] == pytest.approx(0.40e-9, rel=1e-14)
    # 1.10 um (Fedorova 2015: 0.45e-9 vs Bezard 0.70e-9)
    assert k_cont[0, 2] == pytest.approx(0.45e-9, rel=1e-14)
    # 1.02 um
    assert k_cont[0, 3] == pytest.approx(0.50e-9, rel=1e-14)


# =============================================================================
# T3: Strict window masking (zero outside window bounds)
# =============================================================================


def test_t3_strict_window_masking() -> None:
    """T3: Verify k_cont is strictly 0.0 outside defined window bounds."""
    model = Bezard2011ContinuumModel()
    temp_k = np.array([500.0])

    # Out-of-window test points:
    # between 1.74 um and 1.18 um: 6000, 7000, 8000 cm^-1
    # between 1.18 um and 1.10 um: 8700 cm^-1
    # between 1.10 um and 1.02 um: 9400 cm^-1
    # above 1.02 um: 10000, 10500 cm^-1
    # below 1.74 um: 5000 cm^-1
    out_of_window_wn = np.array([5000.0, 6000.0, 7000.0, 8000.0, 8700.0, 9400.0, 10000.0, 10500.0])
    k_cont = model.evaluate_k_cont(out_of_window_wn, temp_k)

    assert np.all(k_cont == 0.0)

    # Boundary checks:
    # 1.18 um window is [8400.0, 8600.0]
    edge_wn = np.array([8399.9, 8400.0, 8600.0, 8600.1])
    edge_k = model.evaluate_k_cont(edge_wn, temp_k)[0]

    assert edge_k[0] == 0.0
    assert edge_k[1] == pytest.approx(0.70e-9, rel=1e-14)
    assert edge_k[2] == pytest.approx(0.70e-9, rel=1e-14)
    assert edge_k[3] == 0.0


# =============================================================================
# T4: Hydrostatic column-density consistency and layer subdivision invariance
# =============================================================================


def test_t4_hydrostatic_subdivision_invariance() -> None:
    """T4: Test optical depth conservation under hydrostatic layer subdivision."""
    # Create a uniform single layer
    # Pressure drop delta_P = 2.0 bar, temperature = 500 K, gravity = 8.87 m/s^2
    dp_bar = 2.0
    dp_pa = dp_bar * 1.0e5
    g = 8.87
    dm_kg_m2 = dp_pa / g
    mean_mol_mass_kg = 43.45e-3 / 6.02214076e23
    dn_mol_cm2 = (dm_kg_m2 / mean_mol_mass_kg) * 1.0e-4

    single_layer = AtmosphericLayers(
        z_mid_km=np.array([5.0]),
        p_mid_bar=np.array([50.0]),
        t_mid_k=np.array([500.0]),
        delta_z_km=np.array([1.0]),
        delta_m_kg_m2=np.array([dm_kg_m2]),
        delta_n_mol_cm2=np.array([dn_mol_cm2]),
        g_mid=np.array([g]),
        vmr={"CO2": np.array([0.965])},
    )

    # Subdivide into two equal sub-layers with identical T, P_mid, and split mass
    subdivided_layers = AtmosphericLayers(
        z_mid_km=np.array([4.75, 5.25]),
        p_mid_bar=np.array([50.0, 50.0]),
        t_mid_k=np.array([500.0, 500.0]),
        delta_z_km=np.array([0.5, 0.5]),
        delta_m_kg_m2=np.array([dm_kg_m2 / 2.0, dm_kg_m2 / 2.0]),
        delta_n_mol_cm2=np.array([dn_mol_cm2 / 2.0, dn_mol_cm2 / 2.0]),
        g_mid=np.array([g, g]),
        vmr={"CO2": np.array([0.965, 0.965])},
    )

    wn = np.array([8500.0, 9800.0])  # inside 1.18 and 1.02 um windows
    tau_single = compute_continuum_optical_depth(single_layer, wn)
    tau_subdivided = compute_continuum_optical_depth(subdivided_layers, wn)

    # Shape checks
    assert tau_single.shape == (1, 2)
    assert tau_subdivided.shape == (2, 2)

    # Sum of subdivided layer optical depths must equal single layer to machine precision
    sum_subdivided_tau = np.sum(tau_subdivided, axis=0)
    assert np.allclose(sum_subdivided_tau, tau_single[0], rtol=1e-14)


def test_t4_venus_atmosphere_continuum_profile() -> None:
    """T4: Test continuum optical depth evaluation across the full Venus atmosphere."""
    atm = build_venus_atmosphere()

    # Query across 1.18 um window (8400 to 8600 cm^-1)
    wn = np.linspace(8400.0, 8600.0, 10)
    tau_cont = compute_continuum_optical_depth(atm.layers, wn)

    assert tau_cont.shape == (atm.n_layers, 10)

    # All values must be non-negative
    assert np.all(tau_cont >= 0.0)

    # Optical depth is concentrated in the deep troposphere (layers near surface)
    # Layer 0 (0 to 1 km) must have much higher opacity than layer 50 (~50 km)
    assert np.all(tau_cont[0] > 100.0 * tau_cont[50])

    # Mesosphere opacity (z > 70 km) is vanishingly small (< 1e-6)
    assert np.all(tau_cont[70:] < 1e-6)

    # Column integrated continuum optical depth at 1.18 um:
    total_tau_118 = np.sum(tau_cont[:, 0])
    # In Venus 1.18 um window, typical total 2-way continuum optical depth is ~0.1 to 0.4
    assert 0.05 < total_tau_118 < 1.0


# =============================================================================
# T5: Temperature dependence scaling factor
# =============================================================================


def test_t5_temperature_dependence_scaling() -> None:
    """T5: Test (T_ref / T)^eta scaling when eta != 0.0."""
    t_ref = 296.0
    eta = 1.0
    model = Bezard2011ContinuumModel(temp_exponent=eta, t_ref_k=t_ref)

    wn = np.array([8500.0])  # inside 1.18 um window
    temp_k = np.array([t_ref, 2.0 * t_ref, 0.5 * t_ref])

    k_cont = model.evaluate_k_cont(wn, temp_k)

    # At T = T_ref, k_cont is exactly nominal (0.70e-9)
    assert k_cont[0, 0] == pytest.approx(0.70e-9, rel=1e-14)

    # At T = 2 * T_ref, k_cont is halved
    assert k_cont[1, 0] == pytest.approx(0.70e-9 * 0.5, rel=1e-14)

    # At T = 0.5 * T_ref, k_cont is doubled
    assert k_cont[2, 0] == pytest.approx(0.70e-9 * 2.0, rel=1e-14)


def test_t5_temperature_dependence_optical_depth() -> None:
    """T5: Verify temperature dependence propagates into optical depth."""
    atm = build_venus_atmosphere()
    wn = np.array([8500.0])

    model_eta0 = Bezard2011ContinuumModel(temp_exponent=0.0)
    model_eta1 = Bezard2011ContinuumModel(temp_exponent=1.0, t_ref_k=296.0)

    tau_eta0 = compute_continuum_optical_depth(atm.layers, wn, model=model_eta0)
    tau_eta1 = compute_continuum_optical_depth(atm.layers, wn, model=model_eta1)

    # Deep atmosphere has T ~ 730 K > 296 K, so eta=1 reduces k_cont
    ratio_bottom = tau_eta1[0, 0] / tau_eta0[0, 0]
    expected_ratio_bottom = 296.0 / atm.layers.t_mid_k[0]
    assert ratio_bottom == pytest.approx(expected_ratio_bottom, rel=1e-14)


# =============================================================================
# Custom ConstantScalingContinuumModel and Error Handling
# =============================================================================


def test_constant_scaling_continuum_model() -> None:
    """Test ConstantScalingContinuumModel uniform and window-bound evaluation."""
    # Uniform model (no window bounds)
    model_uniform = ConstantScalingContinuumModel(k_cont_cm_inv_amagat_sq=1.2e-9)
    wn = np.array([5000.0, 7000.0, 9000.0, 11000.0])
    temp = np.array([300.0, 600.0])

    k_val = model_uniform.evaluate_k_cont(wn, temp)
    assert k_val.shape == (2, 4)
    assert np.allclose(k_val, 1.2e-9)

    # Window-restricted model
    model_win = ConstantScalingContinuumModel(
        k_cont_cm_inv_amagat_sq=2.5e-9,
        wavenumber_min_cm_inv=8000.0,
        wavenumber_max_cm_inv=10000.0,
    )
    k_win = model_win.evaluate_k_cont(wn, temp)
    assert np.all(k_win[:, [0, 1, 3]] == 0.0)
    assert np.allclose(k_win[:, 2], 2.5e-9)


def test_input_validation_errors() -> None:
    """Test input validation across continuum classes and functions."""
    # WindowContinuumSpec invalid bounds
    with pytest.raises(ValueError, match="strictly less than"):
        WindowContinuumSpec(
            name="bad",
            wavenumber_min_cm_inv=9000.0,
            wavenumber_max_cm_inv=8000.0,
            k_cont_cm_inv_amagat_sq=1e-9,
        )

    # Negative k_cont
    with pytest.raises(ValueError, match="non-negative"):
        WindowContinuumSpec(
            name="bad",
            wavenumber_min_cm_inv=8000.0,
            wavenumber_max_cm_inv=9000.0,
            k_cont_cm_inv_amagat_sq=-1e-9,
        )

    # Negative temperature
    with pytest.raises(ValueError, match="strictly positive"):
        compute_layer_amagat_density(pressure_bar=1.0, temperature_k=-10.0)

    # Invalid VMR
    with pytest.raises(ValueError, match="between 0.0 and 1.0"):
        compute_layer_amagat_density(pressure_bar=1.0, temperature_k=300.0, x_co2=1.5)


def test_calibrated_window_continuum_model() -> None:
    """Test CalibratedWindowContinuumModel core transparency and wing opacity."""
    model = CalibratedWindowContinuumModel()
    wn_core = np.array([8450.0])  # ~1.183 um (exact window center)
    wn_wings = np.array([8250.0, 8700.0])  # window wings
    temp_ref = np.array([296.0])

    k_core = model.evaluate_k_cont(wn_core, temp_ref)
    k_wings = model.evaluate_k_cont(wn_wings, temp_ref)

    # Core at T_ref should equal base core value
    assert k_core[0, 0] == pytest.approx(0.38e-9, rel=1e-5)
    # Wings must have strictly higher opacity than the core
    assert np.all(k_wings[0] > k_core[0, 0])
    # Far wings saturate at maximum extinction cap (2.5e-9 amagat^-2 cm^-1)
    k_far = model.evaluate_k_cont(np.array([7000.0, 10000.0]), temp_ref)
    assert np.allclose(k_far, 2.5e-9)


def test_calibrated_window_continuum_model_multi_window() -> None:
    """Test CalibratedWindowContinuumModel for 1.02 um and 1.10 um windows."""
    temp_ref = np.array([296.0])

    # 1.02 um window
    m_102 = CalibratedWindowContinuumModel.for_window("1.02um")
    k_core_102 = m_102.evaluate_k_cont(np.array([9766.0]), temp_ref)
    k_wing_102 = m_102.evaluate_k_cont(np.array([9500.0, 10000.0]), temp_ref)
    assert k_core_102[0, 0] == pytest.approx(0.50e-9, rel=1e-5)
    assert np.all(k_wing_102[0] > k_core_102[0, 0])

    # 1.10 um window
    m_110 = CalibratedWindowContinuumModel.for_window("1.10um")
    k_core_110 = m_110.evaluate_k_cont(np.array([9080.0]), temp_ref)
    k_wing_110 = m_110.evaluate_k_cont(np.array([8900.0, 9250.0]), temp_ref)
    assert k_core_110[0, 0] == pytest.approx(0.48e-9, rel=1e-5)
    assert np.all(k_wing_110[0] > k_core_110[0, 0])


