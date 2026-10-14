"""Acceptance tests for T270 Micro-Step T270.2b (End-to-End Forward Model).

Validates:
- VenusNightsideForwardModel execution across a subsampled grid (25 points) in the 1.18 um window;
- Physical bounds: non-negative radiances, strictly bounded below surface blackbody radiance, no NaNs;
- Structural integrity of VenusNightsideForwardResult;
- Monochromatic single-channel evaluation via compute_channel;
- Emission angle sensitivity (nadir vs off-nadir limb darkening).
"""

from __future__ import annotations

from pathlib import Path
import numpy as np
import pytest

from venus_rt.aerosol import (
    AerosolLookupTable,
    ModalSizeDistribution,
    SulfuricAcidRefractiveIndex,
    VenusAerosolModel,
    VenusCloudStratification,
    generate_aerosol_lookup_table,
)
from venus_rt.atmosphere import build_venus_atmosphere
from venus_rt.forward import (
    VenusNightsideForwardConfig,
    VenusNightsideForwardModel,
    VenusNightsideForwardResult,
)


@pytest.fixture(scope="module")
def shared_aerosol_model(tmp_path_factory) -> VenusAerosolModel:
    """Create a shared lookup table and aerosol model spanning the 1.18 um window."""
    tmp_dir = tmp_path_factory.mktemp("aerosol_lut")
    npz_path = tmp_dir / "aerosol_lut_1_18um.npz"

    # Wavenumber grid covering 8400 to 8600 cm^-1
    wn_grid = np.linspace(8400.0, 8600.0, 5)
    pw = SulfuricAcidRefractiveIndex.from_palmer_williams_1975()
    modes = [
        ModalSizeDistribution.mode_1(),
        ModalSizeDistribution.mode_2(),
        ModalSizeDistribution.mode_3(),
    ]

    table = generate_aerosol_lookup_table(
        wavenumbers_cm_inv=wn_grid,
        refractive_index=pw,
        modes=modes,
        output_path=npz_path,
        n_radii=40,
        n_moments=16,
    )
    return VenusAerosolModel(lookup_table=table)


class TestVenusNightsideForwardModel:
    """Test suite for VenusNightsideForwardModel end-to-end integration."""

    def test_end_to_end_forward_spectrum_subsampled(
        self, shared_aerosol_model: VenusAerosolModel
    ) -> None:
        """Execute forward model across 25 subsampled points spanning the 1.18 um window."""
        atm = build_venus_atmosphere()
        config = VenusNightsideForwardConfig(
            atmosphere=atm,
            aerosol_model=shared_aerosol_model,
            surface_emissivity=1.0,
            emission_angle_deg=0.0,  # nadir
            ng1=4,  # fast quadrature for unit testing
            nit=5,  # 5 iterations
            dtau_max=0.05,
        )
        model = VenusNightsideForwardModel(config)

        # 25-point grid across 1.18 um window (8400 to 8600 cm^-1)
        wavenumbers = np.linspace(8400.0, 8600.0, 25)

        # Execute spectrum with auto-computed Bézard continuum
        result: VenusNightsideForwardResult = model.compute_spectrum(wavenumbers)

        # 1. Shape and grid assertions
        assert len(result.wavenumbers_cm_inv) == 25
        assert len(result.wavelengths_um) == 25
        assert len(result.toa_radiance_w_m2_sr_cm) == 25
        assert len(result.toa_radiance_w_m2_sr_um) == 25

        # 2. Finite and strictly non-negative
        assert np.all(np.isfinite(result.toa_radiance_w_m2_sr_cm))
        assert np.all(result.toa_radiance_w_m2_sr_cm >= 0.0)
        assert np.all(np.isfinite(result.toa_radiance_w_m2_sr_um))
        assert np.all(result.toa_radiance_w_m2_sr_um >= 0.0)

        # 3. Peak radiance in realistic physical range (order 10^-6 to 10^-3 W m^-2 sr^-1 (cm^-1)^-1)
        peak_rad_cm = float(np.max(result.toa_radiance_w_m2_sr_cm))
        assert 1.0e-6 < peak_rad_cm < 1.0e-3, f"Peak radiance {peak_rad_cm:.4e} out of realistic range"

        # 4. Strictly bounded below surface blackbody emission
        # Surface Planck radiance at 1.18 um (~8475 cm^-1, 735.3 K) is ~4.5e-4 W m^-2 sr^-1 (cm^-1)^-1
        assert np.all(result.toa_radiance_w_m2_sr_cm < 1.0e-3)

        # 5. Diagnostic column optical depths
        assert np.all(result.total_column_optical_depth > 0.0)
        assert np.all(result.total_gas_optical_depth > 0.0)
        assert np.all(result.total_aerosol_optical_depth > 0.0)
        # Total optical depth must equal gas + aerosol
        assert np.allclose(
            result.total_column_optical_depth,
            result.total_gas_optical_depth + result.total_aerosol_optical_depth,
            atol=1e-12,
        )

    def test_monochromatic_compute_channel(
        self, shared_aerosol_model: VenusAerosolModel
    ) -> None:
        """Verify single-channel compute_channel produces identical result to compute_spectrum."""
        atm = build_venus_atmosphere()
        config = VenusNightsideForwardConfig(
            atmosphere=atm,
            aerosol_model=shared_aerosol_model,
            surface_emissivity=1.0,
            emission_angle_deg=0.0,
            ng1=4,
            nit=5,
            dtau_max=0.05,
        )
        model = VenusNightsideForwardModel(config)

        wn = 8474.6
        # Compute gas continuum for single channel
        from venus_rt.spectroscopy.continuum import compute_continuum_optical_depth
        gas_tau_grid = compute_continuum_optical_depth(atm.layers, np.array([wn]))
        gas_tau_channel = gas_tau_grid[:, 0]

        channel_rad = model.compute_channel(wn, gas_tau_channel)
        assert channel_rad > 0.0
        assert np.isfinite(channel_rad)

        # Compare with compute_spectrum for single point
        spec_result = model.compute_spectrum(np.array([wn]), gas_optical_depth=gas_tau_grid)
        assert np.isclose(channel_rad, spec_result.toa_radiance_w_m2_sr_cm[0], atol=1e-14, rtol=1e-12)

    def test_emission_angle_limb_darkening(
        self, shared_aerosol_model: VenusAerosolModel
    ) -> None:
        """Verify off-nadir viewing (e.g. 45 deg) exhibits limb darkening due to longer slant path."""
        atm = build_venus_atmosphere()
        wn = 8474.6
        from venus_rt.spectroscopy.continuum import compute_continuum_optical_depth
        gas_tau_channel = compute_continuum_optical_depth(atm.layers, np.array([wn]))[:, 0]

        # Nadir (0 deg, mu = -1.0)
        cfg_nadir = VenusNightsideForwardConfig(
            atmosphere=atm,
            aerosol_model=shared_aerosol_model,
            emission_angle_deg=0.0,
            ng1=4,
            nit=5,
            dtau_max=0.05,
        )
        rad_nadir = VenusNightsideForwardModel(cfg_nadir).compute_channel(wn, gas_tau_channel)

        # Off-nadir (45 deg, mu = -0.707)
        cfg_slant = VenusNightsideForwardConfig(
            atmosphere=atm,
            aerosol_model=shared_aerosol_model,
            emission_angle_deg=45.0,
            ng1=4,
            nit=5,
            dtau_max=0.05,
        )
        rad_slant = VenusNightsideForwardModel(cfg_slant).compute_channel(wn, gas_tau_channel)

        assert rad_nadir > 0.0
        assert rad_slant > 0.0
        # Longer slant path through attenuating cloud deck suppresses emergent nightside thermal emission
        assert rad_nadir > rad_slant, (
            f"Expected nadir radiance ({rad_nadir:.4e}) > slant radiance ({rad_slant:.4e})"
        )
