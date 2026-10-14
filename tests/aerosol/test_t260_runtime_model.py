"""Acceptance tests for T260 Micro-Step T260.2c (Runtime Model & Lookup Table Integration).

Validates:
  - generate_aerosol_lookup_table creation and compressed .npz archive persistence;
  - VenusAerosolModel runtime integration with AtmosphericLayers (0 to 100 km, 100 layers);
  - Discretized layer optical depth delta_tau_ext, single-scattering albedo omega0 in [0, 1],
    and Level-C phase moments;
  - Stratification mapping verification: beta_ext(48 km) > beta_ext(80 km);
  - Zero aerosol optical depth below 31 km and above 90 km.
"""

from __future__ import annotations

import math
from pathlib import Path
import numpy as np
import pytest

from venus_rt.aerosol import (
    AerosolLayerProperties,
    AerosolLookupTable,
    ModalSizeDistribution,
    SulfuricAcidRefractiveIndex,
    VenusAerosolModel,
    VenusCloudStratification,
    generate_aerosol_lookup_table,
)
from venus_rt.atmosphere import build_venus_atmosphere


class TestVenusAerosolModelRuntime:
    """Test suite for VenusAerosolModel runtime layer properties and lookup tables."""

    @pytest.fixture
    def tiny_3point_lookup_table(self, tmp_path: Path) -> AerosolLookupTable:
        """Generate a 3-point lookup table spanning the 1.18 um window (8400, 8475, 8550 cm^-1)."""
        pw = SulfuricAcidRefractiveIndex.from_palmer_williams_1975()
        wn_grid = np.array([8400.0, 8474.6, 8550.0])  # ~1.190, 1.180, 1.170 um

        modes = [
            ModalSizeDistribution.mode_1(),
            ModalSizeDistribution.mode_2(),
            ModalSizeDistribution.mode_3(),
        ]

        npz_path = tmp_path / "test_lookup_table_1_18um.npz"

        # Use n_radii=50 for fast test execution
        table = generate_aerosol_lookup_table(
            wavenumbers_cm_inv=wn_grid,
            refractive_index=pw,
            modes=modes,
            output_path=npz_path,
            n_radii=50,
            n_moments=16,
        )

        assert npz_path.is_file(), "Lookup table .npz file was not saved."
        reloaded = AerosolLookupTable.from_npz(npz_path)
        assert len(reloaded.wavenumbers_cm_inv) == 3

        return table

    def test_runtime_model_layer_properties_and_bounds(
        self, tiny_3point_lookup_table: AerosolLookupTable
    ) -> None:
        """Verify layer optical depth, omega0 bounds, and phase moments across 100-layer atmosphere."""
        atmosphere = build_venus_atmosphere()
        layers = atmosphere.layers
        assert layers.n_layers == 100

        model = VenusAerosolModel(lookup_table=tiny_3point_lookup_table)

        # Monochromatic calculation at 8474.6 cm^-1 (1.18 um)
        layer_props: AerosolLayerProperties = model.compute_layer_properties(
            layers=layers, wavenumber_cm_inv=8474.6
        )

        assert layer_props.n_layers == 100
        assert layer_props.n_moments == 16

        # 1. Non-negative optical depth
        assert np.all(layer_props.delta_tau_ext >= 0.0)
        assert np.all(layer_props.delta_tau_sca >= 0.0)
        assert np.all(layer_props.delta_tau_abs >= 0.0)

        # 2. Single-scattering albedo omega0 strictly in [0.0, 1.0]
        assert np.all(layer_props.omega0 >= 0.0)
        assert np.all(layer_props.omega0 <= 1.0)

        # In cloud decks, omega0 should be close to 1.0 in the 1.18 um window
        cloud_layers = (layers.z_mid_km >= 47.5) & (layers.z_mid_km <= 70.0)
        assert np.all(layer_props.omega0[cloud_layers] > 0.99)

        # 3. Phase moments: Level-C normalization chi_0 == 1.0
        assert np.allclose(layer_props.phase_moments[:, 0], 1.0, atol=1e-12)

        # 4. Zero aerosol optical depth below 31 km and above 90 km
        below_cloud = layers.z_mid_km < 31.0
        above_haze = layers.z_mid_km > 90.0

        assert np.all(layer_props.delta_tau_ext[below_cloud] == 0.0)
        assert np.all(layer_props.delta_tau_ext[above_haze] == 0.0)

        # 5. Non-zero optical depth in all cloud deck layers
        assert np.all(layer_props.delta_tau_ext[cloud_layers] > 0.0)

    def test_stratification_beta_ext_lower_cloud_vs_upper_haze(
        self, tiny_3point_lookup_table: AerosolLookupTable
    ) -> None:
        """Assert beta_ext at 48 km (Lower Cloud) is strictly greater than at 80 km (Upper Haze)."""
        model = VenusAerosolModel(lookup_table=tiny_3point_lookup_table)

        # Monochromatic query at 1.18 um (8474.6 cm^-1)
        beta_48 = float(model.evaluate_extinction_coefficient_km(48.0, wavenumber_cm_inv=8474.6))
        beta_80 = float(model.evaluate_extinction_coefficient_km(80.0, wavenumber_cm_inv=8474.6))

        # Output properties at 48 km and 80 km
        props_48 = model.evaluate_optical_properties(48.0, wavenumber_cm_inv=8474.6)
        props_80 = model.evaluate_optical_properties(80.0, wavenumber_cm_inv=8474.6)

        assert beta_48 > 0.0, f"beta_ext at 48 km must be > 0; got {beta_48}"
        assert beta_80 > 0.0, f"beta_ext at 80 km must be > 0; got {beta_80}"

        # Lower cloud deck has much higher particle volume and larger Mode 3 particles
        # than the tenuous Mode 1 upper haze
        assert (
            beta_48 > beta_80
        ), f"beta_ext at 48 km ({beta_48:.4f} km^-1) must be > beta_ext at 80 km ({beta_80:.4f} km^-1)"
        assert beta_48 / beta_80 > 10.0, f"Lower cloud should be at least 10x denser than upper haze"

        # Check omega0 bounds from unified evaluate_optical_properties
        assert 0.0 <= props_48["omega0"] <= 1.0
        assert 0.0 <= props_80["omega0"] <= 1.0

        # Check clear atmosphere boundaries
        beta_25 = float(model.evaluate_extinction_coefficient_km(25.0, wavenumber_cm_inv=8474.6))
        beta_95 = float(model.evaluate_extinction_coefficient_km(95.0, wavenumber_cm_inv=8474.6))
        assert beta_25 == 0.0
        assert beta_95 == 0.0

    def test_multi_channel_layer_properties(
        self, tiny_3point_lookup_table: AerosolLookupTable
    ) -> None:
        """Verify multi-channel 2D layer properties evaluation."""
        atmosphere = build_venus_atmosphere()
        layers = atmosphere.layers

        model = VenusAerosolModel(lookup_table=tiny_3point_lookup_table)

        # Multi-channel query across all 3 grid points
        wn_channels = [8400.0, 8474.6, 8550.0]
        layer_props = model.compute_layer_properties(
            layers=layers, wavenumber_cm_inv=wn_channels
        )

        assert layer_props.delta_tau_ext.shape == (100, 3)
        assert layer_props.omega0.shape == (100, 3)
        assert layer_props.phase_moments.shape == (100, 3, 16)

        assert np.all(layer_props.delta_tau_ext >= 0.0)
        assert np.all(layer_props.omega0 >= 0.0)
        assert np.all(layer_props.omega0 <= 1.0)
        assert np.allclose(layer_props.phase_moments[:, :, 0], 1.0, atol=1e-12)
