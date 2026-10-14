"""Acceptance tests for T260 Micro-Step T260.2a (Aerosol Data Models & Stratification).

Validates:
  - Exact analytic moments, effective radius r_eff, and effective variance v_eff of ModalSizeDistribution;
  - Comparison of analytical moments against numerical Gauss-Kronrod quadrature (scipy.integrate.quad);
  - Domain validation and derived properties of AerosolLayerProperties;
  - AerosolLookupTable stub loading and interpolation;
  - Vertical cloud stratification active modes and number densities at key altitudes;
  - AtmosphericLayers integration with layer_column_densities_cm2.
"""

from __future__ import annotations

import math
import numpy as np
import pytest
from scipy.integrate import quad

from venus_rt.aerosol import (
    AerosolLayerProperties,
    AerosolLookupTable,
    CloudDeckNominalDensities,
    ModalSizeDistribution,
    VenusCloudStratification,
    Z_LOWER_CLOUD_BOTTOM_KM,
    Z_MIDDLE_CLOUD_BOTTOM_KM,
    Z_SUB_CLOUD_BOTTOM_KM,
    Z_UPPER_CLOUD_BOTTOM_KM,
    Z_UPPER_CLOUD_TOP_KM,
    Z_UPPER_HAZE_TOP_KM,
)
from venus_rt.atmosphere import build_venus_atmosphere


# =============================================================================
# 1. ModalSizeDistribution Analytical & Numerical Moment Tests
# =============================================================================


class TestModalSizeDistribution:
    """Test suite for Log-Normal modal size distribution representations."""

    @pytest.mark.parametrize(
        "mode_factory, expected_r_g, expected_sigma_g, expected_r_eff_approx, expected_v_eff_approx",
        [
            (ModalSizeDistribution.mode_1, 0.15, 1.45, 0.21, 0.15),
            (ModalSizeDistribution.mode_2, 1.05, 1.21, 1.15, 0.037),
            (ModalSizeDistribution.mode_2_prime, 1.40, 1.23, 1.56, 0.044),
            (ModalSizeDistribution.mode_3, 3.65, 1.28, 4.26, 0.063),
        ],
    )
    def test_literature_modal_parameters(
        self,
        mode_factory,
        expected_r_g: float,
        expected_sigma_g: float,
        expected_r_eff_approx: float,
        expected_v_eff_approx: float,
    ) -> None:
        """Verify nominal mode parameters match literature baseline values (Esposito 1983, D068)."""
        dist: ModalSizeDistribution = mode_factory()
        assert math.isclose(dist.r_g, expected_r_g, rel_tol=1e-12)
        assert math.isclose(dist.sigma_g, expected_sigma_g, rel_tol=1e-12)

        # Check approximate agreement with literature rounded values
        assert math.isclose(dist.r_eff, expected_r_eff_approx, abs_tol=0.02)
        assert math.isclose(dist.v_eff, expected_v_eff_approx, abs_tol=0.01)

    @pytest.mark.parametrize(
        "r_g, sigma_g",
        [
            (0.15, 1.45),
            (1.05, 1.21),
            (1.40, 1.23),
            (3.65, 1.28),
            (2.0, 1.50),
        ],
    )
    def test_analytical_moment_identities(self, r_g: float, sigma_g: float) -> None:
        """Verify analytical moment formulas satisfy definition of r_eff and v_eff."""
        dist = ModalSizeDistribution(name="test_mode", r_g=r_g, sigma_g=sigma_g)

        m0 = dist.moment(0)
        m1 = dist.moment(1)
        m2 = dist.moment(2)
        m3 = dist.moment(3)
        m4 = dist.moment(4)

        # Normalization
        assert math.isclose(m0, 1.0, rel_tol=1e-12)

        # Hansen & Travis definition of effective radius: <r^3> / <r^2>
        r_eff_from_moments = m3 / m2
        assert math.isclose(dist.r_eff, r_eff_from_moments, rel_tol=1e-12)

        # Hansen & Travis definition of effective variance: (<r^4><r^2> / <r^3>^2) - 1
        v_eff_from_moments = (m4 * m2) / (m3**2) - 1.0
        assert math.isclose(dist.v_eff, v_eff_from_moments, rel_tol=1e-12)

        # Number-mean radius <r>
        assert math.isclose(dist.r_mean, m1, rel_tol=1e-12)

        # Area-mean radius sqrt(<r^2>)
        assert math.isclose(dist.r_area, math.sqrt(m2), rel_tol=1e-12)

        # Volume-mean radius <r^3>^(1/3)
        assert math.isclose(dist.r_volume, m3 ** (1.0 / 3.0), rel_tol=1e-12)

    @pytest.mark.parametrize(
        "mode_factory",
        [
            ModalSizeDistribution.mode_1,
            ModalSizeDistribution.mode_2,
            ModalSizeDistribution.mode_3,
        ],
    )
    def test_numerical_quadrature_cross_check(self, mode_factory) -> None:
        """Cross-check analytical moments against numerical Gauss-Kronrod integration."""
        dist: ModalSizeDistribution = mode_factory()

        # Integrate dn/dr over [0, inf)
        integral_m0, _ = quad(lambda r: dist.evaluate_dn_dr(r), 0.0, np.inf)
        assert math.isclose(integral_m0, dist.moment(0), rel_tol=1e-6)

        # First moment <r>
        integral_m1, _ = quad(lambda r: r * dist.evaluate_dn_dr(r), 0.0, np.inf)
        assert math.isclose(integral_m1, dist.moment(1), rel_tol=1e-6)

        # Second moment <r^2>
        integral_m2, _ = quad(lambda r: (r**2) * dist.evaluate_dn_dr(r), 0.0, np.inf)
        assert math.isclose(integral_m2, dist.moment(2), rel_tol=1e-6)

        # Third moment <r^3>
        integral_m3, _ = quad(lambda r: (r**3) * dist.evaluate_dn_dr(r), 0.0, np.inf)
        assert math.isclose(integral_m3, dist.moment(3), rel_tol=1e-6)

        # Fourth moment <r^4>
        integral_m4, _ = quad(lambda r: (r**4) * dist.evaluate_dn_dr(r), 0.0, np.inf)
        assert math.isclose(integral_m4, dist.moment(4), rel_tol=1e-6)

        # Effective radius from numerical integrals
        r_eff_num = integral_m3 / integral_m2
        assert math.isclose(r_eff_num, dist.r_eff, rel_tol=1e-6)

        # Effective variance from numerical integrals
        v_eff_num = (integral_m4 * integral_m2) / (integral_m3**2) - 1.0
        assert math.isclose(v_eff_num, dist.v_eff, rel_tol=1e-5)

    def test_domain_validation(self) -> None:
        """Verify rejection of non-physical size distribution parameters."""
        with pytest.raises(ValueError, match="strictly positive"):
            ModalSizeDistribution(name="bad", r_g=-0.1, sigma_g=1.2)
        with pytest.raises(ValueError, match="strictly positive"):
            ModalSizeDistribution(name="bad", r_g=0.0, sigma_g=1.2)
        with pytest.raises(ValueError, match="greater than 1.0"):
            ModalSizeDistribution(name="bad", r_g=1.0, sigma_g=1.0)
        with pytest.raises(ValueError, match="greater than 1.0"):
            ModalSizeDistribution(name="bad", r_g=1.0, sigma_g=0.8)
        with pytest.raises(ValueError, match="non-empty string"):
            ModalSizeDistribution(name="", r_g=1.0, sigma_g=1.2)


# =============================================================================
# 2. AerosolLayerProperties Data Model Tests
# =============================================================================


class TestAerosolLayerProperties:
    """Test suite for layer-discretized aerosol optical properties."""

    def test_valid_creation_and_properties(self) -> None:
        """Verify layer optical depth, ssa, and phase moments coupling."""
        n_layers = 10
        n_moments = 16

        tau = np.linspace(0.1, 1.0, n_layers)
        w0 = np.full(n_layers, 0.99)
        pm = np.zeros((n_layers, n_moments))
        pm[:, 0] = 1.0
        pm[:, 1] = 2.1  # g = 2.1 / 3 = 0.70

        props = AerosolLayerProperties(
            delta_tau_ext=tau,
            omega0=w0,
            phase_moments=pm,
        )

        assert props.n_layers == n_layers
        assert props.n_moments == n_moments
        np.testing.assert_allclose(props.delta_tau_sca, tau * 0.99)
        np.testing.assert_allclose(props.delta_tau_abs, tau * 0.01)
        np.testing.assert_allclose(props.asymmetry_g, 0.70)

    def test_invalid_layer_properties_rejection(self) -> None:
        """Verify strict domain validation for unphysical optical properties."""
        tau = np.array([0.1, 0.2])
        w0 = np.array([0.9, 0.9])
        pm = np.array([[1.0, 0.5], [1.0, 0.5]])

        # Negative optical depth
        with pytest.raises(ValueError, match="non-negative"):
            AerosolLayerProperties(
                delta_tau_ext=np.array([-0.1, 0.2]), omega0=w0, phase_moments=pm
            )

        # Omega0 out of range
        with pytest.raises(ValueError, match="bounded in"):
            AerosolLayerProperties(
                delta_tau_ext=tau, omega0=np.array([1.05, 0.9]), phase_moments=pm
            )

        # Phase moments unnormalized (chi_0 != 1.0)
        with pytest.raises(ValueError, match="normalized to 1.0"):
            AerosolLayerProperties(
                delta_tau_ext=tau,
                omega0=w0,
                phase_moments=np.array([[0.5, 0.2], [1.0, 0.2]]),
            )


# =============================================================================
# 3. AerosolLookupTable Stub & Interpolation Tests
# =============================================================================


class TestAerosolLookupTable:
    """Test suite for precomputed lookup table adapter."""

    def test_stub_table_creation_and_interpolation(self) -> None:
        """Verify interpolation against known mock spectral grid."""
        wn = np.array([8000.0, 8500.0, 9000.0])
        wl = 10000.0 / wn

        mock_data = {
            "wavenumbers_cm_inv": wn,
            "wavelengths_um": wl,
            "modal_cross_sections_ext_cm2": {
                "mode_1": np.array([1.0e-9, 2.0e-9, 3.0e-9]),
                "mode_2": np.array([1.0e-8, 2.0e-8, 3.0e-8]),
            },
            "modal_cross_sections_sca_cm2": {
                "mode_1": np.array([0.9e-9, 1.8e-9, 2.7e-9]),
                "mode_2": np.array([0.95e-8, 1.9e-8, 2.85e-8]),
            },
            "modal_phase_moments": {
                "mode_1": np.array([[1.0, 0.5], [1.0, 0.6], [1.0, 0.7]]),
                "mode_2": np.array([[1.0, 2.1], [1.0, 2.2], [1.0, 2.3]]),
            },
        }

        table = AerosolLookupTable.from_npz(mock_data)
        assert len(table.wavenumbers_cm_inv) == 3

        # Interpolate at midpoint 8250 cm^-1
        interp = table.interpolate(wavenumber_cm_inv=8250.0)
        assert "mode_1" in interp
        assert "mode_2" in interp

        assert math.isclose(interp["mode_1"]["c_ext_cm2"][0], 1.5e-9, rel_tol=1e-12)
        assert math.isclose(interp["mode_1"]["omega0"][0], 0.9, rel_tol=1e-12)
        assert math.isclose(interp["mode_1"]["phase_moments"][0, 0], 1.0, rel_tol=1e-12)
        assert math.isclose(interp["mode_1"]["phase_moments"][0, 1], 0.55, rel_tol=1e-12)


# =============================================================================
# 4. VenusCloudStratification Vertical Bounds & Number Density Tests
# =============================================================================


class TestVenusCloudStratification:
    """Test suite for Venus cloud vertical deck stratification and column mapping."""

    @pytest.fixture
    def stratification(self) -> VenusCloudStratification:
        return VenusCloudStratification()

    def test_explicit_vertical_bounds(
        self, stratification: VenusCloudStratification
    ) -> None:
        """Verify boundary constants match Stage 1 design specifications."""
        assert stratification.z_sub_cloud_bottom == 31.0
        assert stratification.z_lower_cloud_bottom == 47.5
        assert stratification.z_middle_cloud_bottom == 50.5
        assert stratification.z_upper_cloud_bottom == 57.0
        assert stratification.z_upper_cloud_top == 70.0
        assert stratification.z_upper_haze_top == 90.0

    def test_active_modes_at_specific_altitudes(
        self, stratification: VenusCloudStratification
    ) -> None:
        """Assert specific altitudes contain the exact required active modes (prompt requirement)."""
        # 1. At 48 km (Lower Cloud Deck: 47.5 - 50.5 km) -> Modes 1, 2, and 3 MUST be present
        d_48 = stratification.number_densities_cm3(48.0)
        assert d_48["mode_1"] > 0.0, "Mode 1 must be present at 48 km"
        assert d_48["mode_2"] > 0.0, "Mode 2 must be present at 48 km"
        assert d_48["mode_3"] > 0.0, "Mode 3 must be present at 48 km"

        # 2. At 80 km (Upper Haze: 70 - 90 km) -> ONLY Mode 1 MUST be present
        d_80 = stratification.number_densities_cm3(80.0)
        assert d_80["mode_1"] > 0.0, "Mode 1 must be present at 80 km"
        assert d_80["mode_2"] == 0.0, "Mode 2 must be 0 at 80 km"
        assert d_80["mode_3"] == 0.0, "Mode 3 must be 0 at 80 km"

        # 3. At 65 km (Upper Cloud: 57 - 70 km) -> Modes 1 and 2 present, Mode 3 == 0
        d_65 = stratification.number_densities_cm3(65.0)
        assert d_65["mode_1"] > 0.0, "Mode 1 must be present at 65 km"
        assert d_65["mode_2"] > 0.0, "Mode 2 must be present at 65 km"
        assert d_65["mode_3"] == 0.0, "Mode 3 must not exist in upper cloud deck"

        # 4. At 53 km (Middle Cloud: 50.5 - 57 km) -> Modes 1, 2, and 3 present
        d_53 = stratification.number_densities_cm3(53.0)
        assert d_53["mode_1"] > 0.0, "Mode 1 must be present at 53 km"
        assert d_53["mode_2"] > 0.0, "Mode 2 must be present at 53 km"
        assert d_53["mode_3"] > 0.0, "Mode 3 must be present at 53 km"

        # 5. At 40 km (Sub-cloud Haze: 31 - 47.5 km) -> Only Mode 1 present
        d_40 = stratification.number_densities_cm3(40.0)
        assert d_40["mode_1"] > 0.0, "Mode 1 must be present at 40 km"
        assert d_40["mode_2"] == 0.0, "Mode 2 must not exist in sub-cloud haze"
        assert d_40["mode_3"] == 0.0, "Mode 3 must not exist in sub-cloud haze"

        # 6. Below sub-cloud haze (z < 31 km) -> All modes = 0
        d_25 = stratification.number_densities_cm3(25.0)
        assert d_25["mode_1"] == 0.0
        assert d_25["mode_2"] == 0.0
        assert d_25["mode_3"] == 0.0

        # 7. Above upper haze (z > 90 km) -> All modes = 0
        d_95 = stratification.number_densities_cm3(95.0)
        assert d_95["mode_1"] == 0.0
        assert d_95["mode_2"] == 0.0
        assert d_95["mode_3"] == 0.0

    def test_vectorized_altitudes(
        self, stratification: VenusCloudStratification
    ) -> None:
        """Verify evaluation over 1D arrays of altitudes."""
        z_grid = np.array([20.0, 40.0, 48.0, 53.0, 65.0, 80.0, 95.0])
        densities = stratification.number_densities_cm3(z_grid)

        assert isinstance(densities["mode_1"], np.ndarray)
        assert len(densities["mode_1"]) == len(z_grid)
        assert densities["mode_1"][0] == 0.0  # 20 km
        assert densities["mode_1"][1] > 0.0   # 40 km
        assert densities["mode_3"][2] > 0.0   # 48 km
        assert densities["mode_3"][3] > 0.0   # 53 km
        assert densities["mode_3"][4] == 0.0  # 65 km
        assert densities["mode_2"][5] == 0.0  # 80 km
        assert densities["mode_1"][6] == 0.0  # 95 km

    def test_atmospheric_layers_column_densities(
        self, stratification: VenusCloudStratification
    ) -> None:
        """Verify integration with AtmosphericLayers and column density computation."""
        atmosphere = build_venus_atmosphere()
        layers = atmosphere.layers

        col_dens = stratification.layer_column_densities_cm2(layers)
        assert set(col_dens.keys()) == {"mode_1", "mode_2", "mode_3"}

        for mode, arr in col_dens.items():
            assert arr.shape == (layers.n_layers,)
            assert np.all(arr >= 0.0)

        # Mode 3 should only be non-zero in layers intersecting middle and lower clouds (47.5 - 57 km)
        z_mid = layers.z_mid_km
        mode_3_active_z = z_mid[col_dens["mode_3"] > 0.0]
        assert len(mode_3_active_z) > 0
        assert np.all(mode_3_active_z >= 47.5)
        assert np.all(mode_3_active_z <= 57.0)

        # Mode 1 should be active from 31 km to 90 km
        mode_1_active_z = z_mid[col_dens["mode_1"] > 0.0]
        assert len(mode_1_active_z) > 0
        assert np.all(mode_1_active_z >= 31.0)
        assert np.all(mode_1_active_z <= 90.0)
