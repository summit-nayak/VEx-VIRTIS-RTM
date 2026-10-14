"""Acceptance tests for T260 Micro-Step T260.2b (Refractive Index & Mie Engine Foundation).

Validates:
  - SulfuricAcidRefractiveIndex interpolation across wavelength/wavenumber;
  - Strict preservation of k >= 0 (non-negativity of absorption index);
  - Safe handling of out-of-bounds queries;
  - Bohren-Huffman single-particle scattering energy conservation and physical bounds;
  - Polydisperse Mie integration normalization against exact analytical size distribution moments;
  - Modal optical properties for Modes 1, 2, and 3 in the 1.0 - 2.5 um near-IR window.
"""

from __future__ import annotations

import math
import numpy as np
import pytest

from venus_rt.aerosol import (
    ModalSizeDistribution,
    SulfuricAcidRefractiveIndex,
    bhmie_single_particle,
    compute_modal_optical_properties,
)


# =============================================================================
# 1. SulfuricAcidRefractiveIndex Interpolation & Bounds Tests
# =============================================================================


class TestSulfuricAcidRefractiveIndex:
    """Test suite for aqueous H2SO4 complex refractive index interpolation."""

    @pytest.fixture
    def mock_near_ir_refractive_index(self) -> SulfuricAcidRefractiveIndex:
        """Create mock refractive index subset for the 1.0 - 2.5 um near-IR window."""
        wl = np.array([1.0, 1.18, 1.40, 1.74, 2.0, 2.3, 2.5])
        n = np.array([1.425, 1.423, 1.420, 1.415, 1.410, 1.417, 1.420])
        k = np.array([1.8e-6, 4.5e-6, 4.5e-5, 1.6e-4, 4.0e-4, 1.4e-3, 2.2e-3])
        return SulfuricAcidRefractiveIndex.from_arrays(wavelengths_um=wl, n=n, k=k)

    def test_exact_node_interpolation(
        self, mock_near_ir_refractive_index: SulfuricAcidRefractiveIndex
    ) -> None:
        """Verify interpolation matches exact values at tabulated nodes."""
        m_118 = mock_near_ir_refractive_index.interpolate(wavelength_um=1.18)
        assert math.isclose(m_118.real, 1.423, rel_tol=1e-12)
        assert math.isclose(m_118.imag, 4.5e-6, rel_tol=1e-12)

        m_174 = mock_near_ir_refractive_index.interpolate(wavelength_um=1.74)
        assert math.isclose(m_174.real, 1.415, rel_tol=1e-12)
        assert math.isclose(m_174.imag, 1.6e-4, rel_tol=1e-12)

    def test_wavenumber_wavelength_equivalence(
        self, mock_near_ir_refractive_index: SulfuricAcidRefractiveIndex
    ) -> None:
        """Verify querying by wavenumber nu = 10000 / lambda gives identical result to wavelength."""
        # Test at 1.18 um (nu = 8474.576 cm^-1)
        wl = 1.18
        wn = 10000.0 / wl

        m_from_wl = mock_near_ir_refractive_index.interpolate(wavelength_um=wl)
        m_from_wn = mock_near_ir_refractive_index.interpolate(wavenumber_cm_inv=wn)

        assert math.isclose(m_from_wl.real, m_from_wn.real, rel_tol=1e-12)
        assert math.isclose(m_from_wl.imag, m_from_wn.imag, rel_tol=1e-12)

    def test_k_non_negativity_preserved_strictly(
        self, mock_near_ir_refractive_index: SulfuricAcidRefractiveIndex
    ) -> None:
        """Verify k >= 0 is strictly preserved across dense intermediate grid."""
        query_grid = np.linspace(1.0, 2.5, 100)
        m_arr = mock_near_ir_refractive_index.interpolate(wavelength_um=query_grid)

        assert isinstance(m_arr, np.ndarray)
        assert m_arr.shape == (100,)
        assert np.all(m_arr.real > 1.0)
        assert np.all(m_arr.imag >= 0.0)

    def test_out_of_bounds_handling(
        self, mock_near_ir_refractive_index: SulfuricAcidRefractiveIndex
    ) -> None:
        """Verify strict out-of-bounds error handling and safe clamping when allowed."""
        # Query below min (0.8 um < 1.0 um)
        with pytest.raises(ValueError, match="out of bounds"):
            mock_near_ir_refractive_index.interpolate(wavelength_um=0.8)

        # Query above max (3.0 um > 2.5 um)
        with pytest.raises(ValueError, match="out of bounds"):
            mock_near_ir_refractive_index.interpolate(wavelength_um=3.0)

        # Query wavenumber below min (3000 cm^-1 corresponds to 3.33 um > 2.5 um)
        with pytest.raises(ValueError, match="out of bounds"):
            mock_near_ir_refractive_index.interpolate(wavenumber_cm_inv=3000.0)

        # Safe clamping with allow_extrapolation=True
        m_clamped_low = mock_near_ir_refractive_index.interpolate(
            wavelength_um=0.8, allow_extrapolation=True
        )
        assert math.isclose(m_clamped_low.real, 1.425, rel_tol=1e-12)
        assert m_clamped_low.imag >= 0.0

        m_clamped_high = mock_near_ir_refractive_index.interpolate(
            wavelength_um=3.0, allow_extrapolation=True
        )
        assert math.isclose(m_clamped_high.real, 1.420, rel_tol=1e-12)
        assert m_clamped_high.imag >= 0.0

    def test_authoritative_palmer_williams_loading(self) -> None:
        """Verify loading authoritative Palmer & Williams 1975 75% H2SO4 CSV."""
        pw = SulfuricAcidRefractiveIndex.from_palmer_williams_1975()
        assert pw.min_wavelength_um <= 0.36
        assert pw.max_wavelength_um >= 25.0

        # Check Venus nightside transparency window (1.18 um)
        m_118 = pw.interpolate(wavelength_um=1.18)
        assert math.isclose(m_118.real, 1.423, abs_tol=0.005)
        assert math.isclose(m_118.imag, 4.5e-6, rel_tol=0.1)

        # Check 2.3 um window
        m_230 = pw.interpolate(wavelength_um=2.30)
        assert math.isclose(m_230.real, 1.417, abs_tol=0.005)
        assert math.isclose(m_230.imag, 1.4e-3, rel_tol=0.1)


# =============================================================================
# 2. Mie Scattering Engine & Normalization Tests
# =============================================================================


class TestMieScatteringEngine:
    """Test suite for single-particle and polydisperse Mie integration."""

    @pytest.mark.parametrize(
        "x, m",
        [
            (0.1, 1.42 + 0.0j),
            (1.0, 1.42 + 1e-4j),
            (2.0, 1.42 + 1e-3j),
            (5.0, 1.42 + 1e-2j),
            (10.0, 1.42 + 0.1j),
        ],
    )
    def test_bhmie_energy_conservation(self, x: float, m: complex) -> None:
        """Verify Qext >= Qsca and asymmetry parameter g is physically bounded [-1, 1]."""
        qext, qsca, g = bhmie_single_particle(x, m)

        assert qext >= qsca - 1e-12, f"Qext ({qext}) must be >= Qsca ({qsca})"
        assert qsca >= 0.0
        assert qext >= 0.0
        assert -1.0 <= g <= 1.0

        if m.imag == 0.0:
            assert math.isclose(qext, qsca, rel_tol=1e-6)

    def test_mie_integration_cross_section_normalization_synthetic(self) -> None:
        """Verify polydisperse integration exactly normalizes cross sections.

        Mathematical Invariant:
        If Qext(r) == Q0 (constant), then C_ext must equal:
            C_ext = Q0 * pi * <r^2> * 1e-8 cm^2
        where <r^2> = mode.moment(2).
        """
        mode = ModalSizeDistribution.mode_1()
        exact_m2 = mode.moment(2)

        # 1. Test with mock Mie returning Qext = 1.0, Qsca = 0.8, g = 0.6
        mock_mie = lambda x, m: (1.0, 0.8, 0.6)

        props = compute_modal_optical_properties(
            wavelength_um=1.0,
            m=1.42 + 1e-4j,
            mode=mode,
            n_radii=300,
            single_particle_mie_fn=mock_mie,
        )

        expected_c_ext = 1.0 * np.pi * exact_m2 * 1.0e-8
        expected_c_sca = 0.8 * np.pi * exact_m2 * 1.0e-8

        assert math.isclose(props.c_ext_cm2, expected_c_ext, rel_tol=1e-3)
        assert math.isclose(props.c_sca_cm2, expected_c_sca, rel_tol=1e-3)
        assert math.isclose(props.omega0, 0.8, rel_tol=1e-6)
        assert math.isclose(props.asymmetry_g, 0.6, rel_tol=1e-6)

        # Check Level C phase moment normalization
        assert math.isclose(props.phase_moments[0], 1.0, rel_tol=1e-12)
        assert math.isclose(props.phase_moments[1], 3.0 * 0.6, rel_tol=1e-12)

    def test_modal_optical_properties_modes_1_2_3_at_1_18um(self) -> None:
        """Verify modal optical properties for Modes 1, 2, and 3 at 1.18 um."""
        pw = SulfuricAcidRefractiveIndex.from_palmer_williams_1975()
        m_118 = pw.interpolate(wavelength_um=1.18)

        m1_props = compute_modal_optical_properties(1.18, m_118, ModalSizeDistribution.mode_1())
        m2_props = compute_modal_optical_properties(1.18, m_118, ModalSizeDistribution.mode_2())
        m3_props = compute_modal_optical_properties(1.18, m_118, ModalSizeDistribution.mode_3())

        # 1. Extinction cross section hierarchy: Mode 3 >> Mode 2 >> Mode 1
        assert m3_props.c_ext_cm2 > m2_props.c_ext_cm2 > m1_props.c_ext_cm2
        assert m3_props.c_ext_cm2 / m1_props.c_ext_cm2 > 100.0

        # 2. In 1.18 um transparency window, sulfuric acid absorption is negligible (k ~ 4.5e-6)
        # So omega0 should be very close to 1.0 for all modes
        assert m1_props.omega0 > 0.999
        assert m2_props.omega0 > 0.999
        assert m3_props.omega0 > 0.995

        # 3. Asymmetry factor g hierarchy:
        # Mode 1 has moderate g, Mode 2 has intermediate g, and Mode 3 has high forward scattering g
        assert 0.20 < m1_props.asymmetry_g < 0.65
        assert 0.35 < m2_props.asymmetry_g < 0.75
        assert 0.65 < m3_props.asymmetry_g < 0.95
        assert m3_props.asymmetry_g > m2_props.asymmetry_g

        # 4. Phase moments Level C normalization
        for props in (m1_props, m2_props, m3_props):
            assert math.isclose(props.phase_moments[0], 1.0, rel_tol=1e-12)
            assert math.isclose(props.phase_moments[1], 3.0 * props.asymmetry_g, rel_tol=1e-12)
            assert len(props.phase_moments) == 16
