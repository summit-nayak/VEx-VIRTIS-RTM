"""Physics validation tests for T270 Micro-Step T270.2a.

Validates:
- T1: solve_multilayer_thermal_gsit with omega0 = 0 matches the pure-absorption
      T100 analytical solution (thermal_absorption_upward) to machine precision;
- T2: Increasing surface emissivity epsilon_surf linearly scales emergent radiance
      when delta_tau = 0;
- T3: Adding scattering (omega0 > 0) with a cold boundary reduces the TOA radiance
      compared to pure transmission (vacuum limit), with monotonic cloud optical
      depth suppression;
- Coupled layer property combination and Planck source functions.
"""

from __future__ import annotations

import numpy as np
import pytest

from venus_rt.aerosol.data_models import AerosolLayerProperties
from venus_rt.atmosphere import build_venus_atmosphere
from venus_rt.forward.coupled_layer import (
    CoupledLayerProperties,
    compute_coupled_layer_properties,
)
from venus_rt.forward.thermal_source import (
    compute_layer_planck_radiance,
    compute_surface_planck_radiance,
)
from venus_rt.rt.multilayer.thermal_solver import (
    MultilayerThermalGSITResult,
    solve_multilayer_thermal_gsit,
)
from venus_rt.rt.thermal.absorption_only import thermal_absorption_upward


class TestCoupledLayerProperties:
    """Test suite for coupled layer properties combination."""

    def test_coupled_layer_combination_and_bounds(self) -> None:
        """Verify delta_tau addition, omega0 mixing, and phase moment inheritance."""
        n_layers = 5
        n_moments = 4

        gas_tau = np.array([0.1, 0.2, 0.0, 0.5, 0.0], dtype=float)
        aer_ext = np.array([0.2, 0.3, 0.4, 0.0, 0.0], dtype=float)
        aer_sca = np.array([0.18, 0.27, 0.36, 0.0, 0.0], dtype=float)
        aer_abs = aer_ext - aer_sca

        pm = np.zeros((n_layers, n_moments), dtype=float)
        pm[:, 0] = 1.0
        pm[:, 1] = 0.7

        w0 = np.zeros(n_layers, dtype=float)
        valid = aer_ext > 0
        w0[valid] = aer_sca[valid] / aer_ext[valid]

        aerosol_props = AerosolLayerProperties(
            delta_tau_ext=aer_ext,
            omega0=w0,
            phase_moments=pm,
        )

        coupled = compute_coupled_layer_properties(gas_tau, aerosol_props)

        assert coupled.n_layers == n_layers
        assert coupled.n_moments == n_moments

        # 1. Additive total optical depth
        expected_tau = gas_tau + aer_ext
        assert np.allclose(coupled.delta_tau, expected_tau, atol=1e-15)

        # 2. Coupled single-scattering albedo
        # Layer 0: aer_sca = 0.18, total = 0.3 -> omega0 = 0.6
        assert np.isclose(coupled.omega0[0], 0.18 / 0.3, atol=1e-15)
        # Layer 2: gas = 0, aer_ext = 0.4, aer_sca = 0.36 -> omega0 = 0.9
        assert np.isclose(coupled.omega0[2], 0.9, atol=1e-15)
        # Layer 3: gas = 0.5, aer = 0 -> omega0 = 0.0
        assert np.isclose(coupled.omega0[3], 0.0, atol=1e-15)
        # Layer 4: gas = 0, aer = 0 -> omega0 = 0.0 safely
        assert np.isclose(coupled.omega0[4], 0.0, atol=1e-15)

        # 3. Phase moments preserved
        assert np.allclose(coupled.phase_moments[:, 0], 1.0, atol=1e-15)
        assert np.allclose(coupled.phase_moments[:, 1], 0.7, atol=1e-15)


class TestThermalSourceFunctions:
    """Test suite for Planck radiance source functions."""

    def test_layer_planck_radiance_evaluation(self) -> None:
        """Verify Planck radiance at Venus atmospheric layer temperatures."""
        atm = build_venus_atmosphere()
        wn = 8474.6  # 1.18 um window

        layer_radiance = compute_layer_planck_radiance(atm.layers, wn)
        assert layer_radiance.shape == (atm.layers.n_layers,)
        assert np.all(layer_radiance >= 0.0)
        assert np.all(np.isfinite(layer_radiance))

        # AtmosphericLayers is ordered BOA to TOA (z=0 to z=100 km)
        # Deep lower atmosphere (layer 0, ~735 K) should have much higher Planck radiance
        # than upper mesosphere (layer 99, ~180 K)
        assert layer_radiance[0] > layer_radiance[-1]
        assert layer_radiance[0] / layer_radiance[-1] > 1e10

        # Surface Planck radiance (z=0 km, 735.3 K) vs layer 0 midpoint (z=0.5 km, ~731.3 K)
        surf_radiance = compute_surface_planck_radiance(atm.surface_temperature_k, wn)
        assert np.isclose(surf_radiance, layer_radiance[0], rtol=0.10)


class TestCoupledThermalSolverPhysics:
    """Physics validation suite for solve_multilayer_thermal_gsit."""

    def test_t1_pure_absorption_exact_equivalence_with_t100(self) -> None:
        """T1: Prove solve_multilayer_thermal_gsit with omega0 = 0 matches T100 formal solution.

        Compares solve_multilayer_thermal_gsit against thermal_absorption_upward
        across arbitrary inhomogeneous layers for both nadir and off-nadir viewing.
        """
        n_layers = 8
        delta_tau = np.array([0.05, 0.12, 0.35, 0.80, 1.20, 0.45, 0.10, 0.02], dtype=float)
        omega0 = np.zeros(n_layers, dtype=float)  # strictly pure absorption

        # Phase moments (isotropic dummy moments)
        phase_moments = tuple(np.array([1.0], dtype=float) for _ in range(n_layers))

        # Inhomogeneous layer Planck radiances [W m^-2 sr^-1 (cm^-1)^-1]
        layer_planck = np.array(
            [1.2e-6, 3.5e-6, 8.1e-6, 2.4e-5, 6.7e-5, 1.8e-4, 4.5e-4, 9.2e-4],
            dtype=float,
        )
        b_surf = 1.5e-3
        surface_emissivity = 1.0  # blackbody surface

        for mu_obs in [-1.0, -0.85, -0.60, -0.35]:
            # Multilayer thermal GSIT solve
            # Note: dtau_max controls element splitting; analytical equivalence holds
            # for any dtau_max because unscattered slab transmission is invariant under sub-division.
            thermal_result = solve_multilayer_thermal_gsit(
                delta_tau=delta_tau,
                omega0=omega0,
                phase_moments=phase_moments,
                layer_planck_radiance=layer_planck,
                surface_planck_radiance=b_surf,
                surface_emissivity=surface_emissivity,
                mu_toa=mu_obs,
                ng1=8,
                nit=0,  # nit=0 or >0 gives identical result when omega0=0
                dtau_max=0.05,
            )

            # T100 analytical formal solution (thermal_absorption_upward)
            # T100 accepts delta_tau_abs shape (n_layers, n_spectral), source (n_layers, n_spectral)
            t100_result = thermal_absorption_upward(
                mu=mu_obs,
                delta_tau_abs=delta_tau[:, np.newaxis],
                source_radiance=layer_planck[:, np.newaxis],
                I_boa=np.array([b_surf * surface_emissivity], dtype=float),
            )
            expected_radiance = float(t100_result.intensity_at_boundaries[0, 0])
            actual_radiance = float(thermal_result.toa_radiance[0])

            # Assert exact agreement to machine precision (< 1e-12 relative difference)
            rel_diff = abs(actual_radiance - expected_radiance) / expected_radiance
            assert rel_diff < 1e-12, (
                f"At mu={mu_obs}: thermal GSIT ({actual_radiance:.15e}) differs from "
                f"T100 ({expected_radiance:.15e}) by {rel_diff:.2e}"
            )
            assert np.isclose(actual_radiance, expected_radiance, atol=1e-15, rtol=1e-12)

    def test_t2_surface_emissivity_linear_scaling_at_zero_optical_depth(self) -> None:
        """T2: Prove increasing surface emissivity linearly scales emergent radiance when delta_tau = 0."""
        n_layers = 3
        delta_tau = np.zeros(n_layers, dtype=float)
        omega0 = np.zeros(n_layers, dtype=float)
        phase_moments = tuple(np.array([1.0], dtype=float) for _ in range(n_layers))
        layer_planck = np.zeros(n_layers, dtype=float)
        b_surf = 2.5e-4

        emissivities = [0.0, 0.2, 0.4, 0.6, 0.8, 1.0]
        radiances = []

        for eps in emissivities:
            res = solve_multilayer_thermal_gsit(
                delta_tau=delta_tau,
                omega0=omega0,
                phase_moments=phase_moments,
                layer_planck_radiance=layer_planck,
                surface_planck_radiance=b_surf,
                surface_emissivity=eps,
                mu_toa=-1.0,
                ng1=8,
                nit=5,
            )
            rad = float(res.toa_radiance[0])
            radiances.append(rad)
            # Pure transmission through zero optical depth: I_TOA = eps * B_surf
            expected = eps * b_surf
            assert np.isclose(rad, expected, atol=1e-15, rtol=1e-12)

        # Verify linear slope dI / d_eps == B_surf
        rad_arr = np.array(radiances)
        slopes = np.diff(rad_arr) / np.diff(emissivities)
        assert np.allclose(slopes, b_surf, atol=1e-15, rtol=1e-12)

    def test_t3_scattering_cold_boundary_reduces_toa_radiance_vs_vacuum(self) -> None:
        """T3: Prove adding scattering with cold boundary reduces TOA radiance vs pure transmission."""
        n_layers = 4
        # Hot surface, cold atmosphere and cold upper boundary
        b_surf = 1.0e-3
        surface_emissivity = 1.0
        layer_planck = np.zeros(n_layers, dtype=float)  # cold atmosphere

        # Anisotropic aerosol phase moments (forward-peaked cloud droplets, g = 0.7)
        pm_layer = np.array([1.0, 3.0 * 0.7, 5.0 * 0.7**2, 7.0 * 0.7**3], dtype=float)
        phase_moments = tuple(pm_layer for _ in range(n_layers))

        # Vacuum / pure transmission baseline (delta_tau = 0)
        res_vacuum = solve_multilayer_thermal_gsit(
            delta_tau=np.zeros(n_layers),
            omega0=np.zeros(n_layers),
            phase_moments=phase_moments,
            layer_planck_radiance=layer_planck,
            surface_planck_radiance=b_surf,
            surface_emissivity=surface_emissivity,
            mu_toa=-1.0,
        )
        i_vacuum = float(res_vacuum.toa_radiance[0])
        assert np.isclose(i_vacuum, b_surf, atol=1e-15)

        # Monotonic cloud optical depth suppression
        cloud_tau_levels = [0.2, 0.5, 1.0, 2.0, 5.0]
        previous_radiance = i_vacuum

        for total_tau in cloud_tau_levels:
            # Distribute optical depth across layers
            delta_tau = np.full(n_layers, total_tau / n_layers)
            omega0 = np.full(n_layers, 0.95)  # highly scattering cloud droplets

            res = solve_multilayer_thermal_gsit(
                delta_tau=delta_tau,
                omega0=omega0,
                phase_moments=phase_moments,
                layer_planck_radiance=layer_planck,
                surface_planck_radiance=b_surf,
                surface_emissivity=surface_emissivity,
                mu_toa=-1.0,
                ng1=8,
                nit=15,
                dtau_max=0.02,
            )
            i_toa = float(res.toa_radiance[0])

            # 1. Bounded: 0 < I_TOA < I_vacuum
            assert 0.0 < i_toa < i_vacuum, f"Expected 0 < {i_toa} < {i_vacuum}"

            # 2. Monotonically decreasing with increasing cloud optical depth
            assert i_toa < previous_radiance, (
                f"Expected monotonic decrease with tau={total_tau}: "
                f"current {i_toa:.6e} >= previous {previous_radiance:.6e}"
            )
            previous_radiance = i_toa
