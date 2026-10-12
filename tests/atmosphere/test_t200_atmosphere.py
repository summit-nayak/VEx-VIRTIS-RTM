"""Acceptance tests for T200 Venus Nominal Atmosphere Interface (TASK_QUEUE.md T200, D061).

Tests coverage:
  - T1: Loading and parsing of frozen VIRA-1985 Table 1 with cryptographic SHA-256 verification.
  - T2: Piecewise linear temperature and log-linear pressure interpolation against exact midpoints.
  - T3: Hydrostatic column-density consistency and effective gravity matching.
  - T4: Topographic surface truncation (arbitrary z_boa) and mass adjustment.
  - T5: Trace gas volume mixing ratio mapping and species molecular column densities.
  - Planck thermal source integration with T120 thermal emission routines.
"""

from __future__ import annotations

import math
from pathlib import Path
import numpy as np
import pytest

from venus_rt.atmosphere import (
    AtmosphericLayers,
    AtmosphericLevels,
    FROZEN_VIRA_1985_SHA256,
    TraceGasScenario,
    VenusAtmosphere,
    build_venus_atmosphere,
    interpolate_vira_profile,
    load_vira_1985_table,
    venus_gravity,
)


# =============================================================================
# T1: Reference table loading and cryptographic verification
# =============================================================================


def test_t1_load_frozen_vira_table() -> None:
    """T1: Verify loading and parsing of authoritative VIRA-1985 Table 1."""
    z_km, t_k, p_bar = load_vira_1985_table()

    # Exact 101 levels: 0 to 100 km at 1 km steps
    assert len(z_km) == 101
    assert len(t_k) == 101
    assert len(p_bar) == 101

    assert np.allclose(z_km, np.arange(101, dtype=np.float64))

    # Surface boundary conditions (0 km)
    assert z_km[0] == 0.0
    assert t_k[0] == pytest.approx(735.30, abs=1e-3)
    assert p_bar[0] == pytest.approx(92.10, abs=1e-3)

    # 1 km midpoint
    assert z_km[1] == 1.0
    assert t_k[1] == pytest.approx(727.70, abs=1e-3)
    assert p_bar[1] == pytest.approx(86.45, abs=1e-3)

    # 32 km boundary (Table B.1 to Table B.2 transition)
    assert z_km[32] == 32.0
    assert t_k[32] == pytest.approx(479.90, abs=1e-3)
    assert p_bar[32] == pytest.approx(7.940, abs=1e-3)

    # 33 km (Table B.2 low-latitude start)
    assert z_km[33] == 33.0
    assert t_k[33] == pytest.approx(471.70, abs=1e-3)
    assert p_bar[33] == pytest.approx(7.211, abs=1e-3)

    # Mesosphere top (100 km)
    assert z_km[100] == 100.0
    assert t_k[100] == pytest.approx(175.00, abs=1e-3)
    assert p_bar[100] < p_bar[99]  # strictly decreasing

    # Monotonicity and physical bounds
    assert np.all(np.diff(z_km) > 0.0)
    assert np.all(np.diff(p_bar) < 0.0)
    assert np.all(t_k > 150.0)
    assert np.all(t_k < 750.0)


def test_t1_checksum_tamper_detection(tmp_path: Path) -> None:
    """T1: Verify that tampered table files trigger cryptographic rejection."""
    tampered_file = tmp_path / "tampered_vira.csv"
    tampered_file.write_text("altitude_km,temperature_k,pressure_bar\n0.0,999.9,99.9\n")

    with pytest.raises(ValueError, match="checksum mismatch"):
        load_vira_1985_table(tampered_file)


# =============================================================================
# T2: Piecewise interpolation validation
# =============================================================================


def test_t2_interpolation_schemes() -> None:
    """T2: Test linear T and log-linear P interpolation against known points."""
    z_raw, t_raw, p_raw = load_vira_1985_table()

    # Query at z = 0.5 km (exact midpoint between 0 km and 1 km)
    z_mid = np.array([0.5])
    t_interp, p_interp = interpolate_vira_profile(z_mid, z_raw, t_raw, p_raw)

    expected_t = 0.5 * (t_raw[0] + t_raw[1])
    expected_p = math.exp(0.5 * (math.log(p_raw[0]) + math.log(p_raw[1])))

    assert t_interp[0] == pytest.approx(expected_t, rel=1e-12)
    assert p_interp[0] == pytest.approx(expected_p, rel=1e-12)

    # Exact match on tabulated node points
    z_nodes = np.array([0.0, 10.0, 50.0, 100.0])
    t_nodes, p_nodes = interpolate_vira_profile(z_nodes, z_raw, t_raw, p_raw)
    assert np.allclose(t_nodes, t_raw[[0, 10, 50, 100]])
    assert np.allclose(p_nodes, p_raw[[0, 10, 50, 100]])


def test_t2_interpolation_out_of_bounds() -> None:
    """T2: Out-of-bounds target altitude raises ValueError."""
    z_raw, t_raw, p_raw = load_vira_1985_table()

    with pytest.raises(ValueError, match="out of VIRA bounds"):
        interpolate_vira_profile(np.array([-0.1]), z_raw, t_raw, p_raw)

    with pytest.raises(ValueError, match="out of VIRA bounds"):
        interpolate_vira_profile(np.array([100.5]), z_raw, t_raw, p_raw)


# =============================================================================
# T3: Hydrostatic column-density consistency
# =============================================================================


def test_t3_hydrostatic_consistency() -> None:
    """T3: Hydrostatic column mass must equal (P_surf - P_TOA) / g_eff."""
    atm = build_venus_atmosphere()

    # Check container shapes
    assert atm.n_levels == 101
    assert atm.n_layers == 100

    # Strict layer-by-layer hydrostatic equilibrium:
    # delta_m_k * bar{g}_k = (P_bot - P_top) * 1e5 Pa
    p_levels_pa = atm.levels.p_bar * 1.0e5
    layer_dp_pa = p_levels_pa[:-1] - p_levels_pa[1:]
    computed_dp_pa = atm.layers.delta_m_kg_m2 * atm.layers.g_mid

    assert np.allclose(layer_dp_pa, computed_dp_pa, rtol=1e-14)

    # Total column mass consistency with effective gravity:
    # total_mass = (P_surf - P_TOA) / g_eff
    total_dp_pa = (atm.levels.p_bar[0] - atm.levels.p_bar[-1]) * 1.0e5
    expected_total_mass = total_dp_pa / atm.effective_gravity_ms2

    assert atm.total_column_mass_kg_m2 == pytest.approx(expected_total_mass, rel=1e-14)

    # Effective gravity must lie strictly between TOA gravity and surface gravity
    g_surf = venus_gravity(0.0)
    g_toa = venus_gravity(100.0)
    assert g_toa < atm.effective_gravity_ms2 < g_surf
    # Since mass is overwhelmingly concentrated in deep troposphere (0-30 km),
    # g_eff must be very close to surface gravity (~8.85 m/s^2)
    assert atm.effective_gravity_ms2 == pytest.approx(8.85, abs=0.03)

    # Check total column mass magnitude: P_surf ~ 92.1 bar = 9.21e6 Pa => mass ~ 1.04e6 kg/m^2
    assert atm.total_column_mass_kg_m2 == pytest.approx(9.21e6 / 8.85, rel=1e-2)


# =============================================================================
# T4: Topographic surface truncation
# =============================================================================


def test_t4_surface_truncation_integer_km() -> None:
    """T4: Truncate atmosphere at z_surf = 1.0 km and verify mass adjustment."""
    atm_full = build_venus_atmosphere(surface_altitude_km=0.0)
    atm_trunc = build_venus_atmosphere(surface_altitude_km=1.0)

    # Level 0 is now exactly 1.0 km
    assert atm_trunc.levels.z_km[0] == 1.0
    assert atm_trunc.surface_altitude_km == 1.0
    assert atm_trunc.n_levels == 100
    assert atm_trunc.n_layers == 99

    # Surface state matches the 1.0 km level of full atmosphere
    assert atm_trunc.surface_temperature_k == pytest.approx(atm_full.levels.t_k[1], rel=1e-14)
    assert atm_trunc.surface_pressure_bar == pytest.approx(atm_full.levels.p_bar[1], rel=1e-14)

    # Total column mass difference must equal the truncated 0--1 km layer mass exactly
    mass_0_to_1 = atm_full.layers.delta_m_kg_m2[0]
    expected_trunc_mass = atm_full.total_column_mass_kg_m2 - mass_0_to_1

    assert atm_trunc.total_column_mass_kg_m2 == pytest.approx(expected_trunc_mass, rel=1e-14)


def test_t4_surface_truncation_non_integer_km() -> None:
    """T4: Truncate atmosphere at an arbitrary non-integer elevation (e.g. 0.75 km)."""
    atm = build_venus_atmosphere(surface_altitude_km=0.75)

    assert atm.levels.z_km[0] == 0.75
    assert atm.surface_altitude_km == 0.75

    # Check that T and P at surface are correctly interpolated between 0 and 1 km
    z_raw, t_raw, p_raw = load_vira_1985_table()
    expected_t, expected_p = interpolate_vira_profile(np.array([0.75]), z_raw, t_raw, p_raw)

    assert atm.surface_temperature_k == pytest.approx(expected_t[0], rel=1e-12)
    assert atm.surface_pressure_bar == pytest.approx(expected_p[0], rel=1e-12)

    # Hydrostatic consistency still holds strictly
    total_dp_pa = (atm.surface_pressure_bar - atm.levels.p_bar[-1]) * 1.0e5
    assert atm.total_column_mass_kg_m2 == pytest.approx(
        total_dp_pa / atm.effective_gravity_ms2, rel=1e-14
    )


# =============================================================================
# T5: Trace gas mixing ratios and species column densities
# =============================================================================


def test_t5_trace_gas_scenarios() -> None:
    """T5: Verify expected trace gas mixing ratios across altitude layers."""
    atm = build_venus_atmosphere()

    vmr = atm.layers.vmr
    z_mid = atm.layers.z_mid_km

    # CO2 and N2 constant throughout
    assert np.allclose(vmr["CO2"], 0.965)
    assert np.allclose(vmr["N2"], 0.035)

    # Deep troposphere checks (z <= 50 km)
    deep_mask = z_mid <= 50.0
    assert np.allclose(vmr["H2O"][deep_mask], 30.0e-6)
    assert np.allclose(vmr["SO2"][deep_mask], 130.0e-6)

    # Deep troposphere CO (z <= 35 km)
    very_deep_mask = z_mid <= 35.0
    assert np.allclose(vmr["CO"][very_deep_mask], 23.0e-6)

    # Mesosphere depletion / enhancement
    meso_mask = z_mid >= 70.0
    assert np.allclose(vmr["H2O"][meso_mask], 1.0e-6)
    assert np.allclose(vmr["SO2"][meso_mask], 0.1e-6)
    assert np.all(vmr["CO"][meso_mask] > 45.0e-6)

    # Partial molecular column densities: delta_N_i = delta_N * X_i
    h2o_column = atm.layers.delta_n_species_cm2("H2O")
    assert np.allclose(h2o_column, atm.layers.delta_n_mol_cm2 * vmr["H2O"])
    assert np.all(h2o_column > 0.0)

    # Mean molecular weight is ~43.45 g/mol
    mean_mol_mass_kg = atm.layers.delta_m_kg_m2 / (atm.layers.delta_n_mol_cm2 * 1.0e4)
    # in g/mol:
    from venus_rt.physics.constants import AVOGADRO_CONSTANT_PER_MOL

    mean_molar_mass_g = mean_mol_mass_kg * AVOGADRO_CONSTANT_PER_MOL * 1.0e3
    assert np.allclose(mean_molar_mass_g, 43.45, atol=0.05)


# =============================================================================
# Planck thermal source integration
# =============================================================================


def test_planck_source_integration() -> None:
    """Test Planck thermal emission source function evaluation."""
    atm = build_venus_atmosphere()

    # VIRTIS transparency window: 8000 to 10000 cm^-1 (1.0 to 1.25 um)
    wavenumbers = np.linspace(8000.0, 10000.0, 50)
    source = atm.planck_source_cm_inv(wavenumbers)

    # Shape must be (n_layers, n_wavenumbers)
    assert source.shape == (atm.n_layers, 50)
    assert np.all(source >= 0.0)

    # Thermal emission decreases with altitude as troposphere cools
    # Layer 0 (hottest, bottom) must have higher emission than Layer 50
    assert np.all(source[0] > source[50])

    # Surface Planck emission
    surf_source = atm.planck_surface_cm_inv(wavenumbers)
    assert surf_source.shape == (50,)
    assert np.all(surf_source > source[0])  # Surface is hotter than layer 0 midpoint

    # Wavelength API check
    wavelengths_um = np.linspace(1.0, 1.2, 20)
    source_um = atm.planck_source_um(wavelengths_um)
    assert source_um.shape == (atm.n_layers, 20)
    surf_um = atm.planck_surface_um(wavelengths_um)
    assert surf_um.shape == (20,)
