"""Acceptance tests for VIRTIS Orbit 112 PDS3 data cube ingestion."""

from pathlib import Path
import numpy as np
import pytest

from venus_rt.pds.data_models import VIRTISObservationCube, VIRTISPixelGeometry
from venus_rt.pds.pds3_label import read_pds3_label_from_file
from venus_rt.pds.virtis_cube import load_virtis_m_cube

CAL_FILE = Path("data/virtis/VI0112_01.CAL")
GEO_FILE = Path("data/virtis/VI0112_01.GEO")


@pytest.fixture(scope="module")
def orbit_112_cube() -> VIRTISObservationCube:
    """Load the Orbit 112 observation cube."""
    if not CAL_FILE.exists() or not GEO_FILE.exists():
        pytest.skip(f"Orbit 112 data files not found: {CAL_FILE}, {GEO_FILE}")
    return load_virtis_m_cube(CAL_FILE, GEO_FILE, use_memmap=True)


def test_t300_pds3_label_parsing():
    """Verify that PDS3 labels are correctly parsed with headers, pointers, and dimensions."""
    if not CAL_FILE.exists() or not GEO_FILE.exists():
        pytest.skip("Orbit 112 files not found")

    label_cal, byte_len_cal = read_pds3_label_from_file(CAL_FILE)
    assert label_cal.record_bytes == 512
    assert label_cal.get_pointer("^QUBE") == 15
    qube_cal = label_cal.find_object("QUBE")
    assert qube_cal is not None
    assert qube_cal.get("CORE_ITEMS") == [432, 256, 556]
    assert qube_cal.get("CORE_ITEM_TYPE") == "REAL"
    assert qube_cal.get("AXIS_NAME") == ["BAND", "SAMPLE", "LINE"]

    label_geo, byte_len_geo = read_pds3_label_from_file(GEO_FILE)
    assert label_geo.record_bytes == 512
    assert label_geo.get_pointer("^QUBE") == 10
    qube_geo = label_geo.find_object("QUBE")
    assert qube_geo is not None
    assert qube_geo.get("CORE_ITEMS") == [33, 256, 556]


def test_t300_cube_dimensions_and_metadata(orbit_112_cube: VIRTISObservationCube):
    """Verify spatial/spectral dimensions of the ingested Orbit 112 cube."""
    cube = orbit_112_cube
    assert cube.cube_id == "VI0112_01"

    # Dimensions: (n_lines=556, n_samples=256, n_bands=432)
    assert cube.n_lines == 556
    assert cube.n_samples == 256
    assert cube.n_bands == 432
    assert cube.radiance.shape == (556, 256, 432)

    # Geometry grids
    assert cube.latitude.shape == (556, 256)
    assert cube.longitude.shape == (556, 256)
    assert cube.incidence_angle.shape == (556, 256)
    assert cube.emission_angle.shape == (556, 256)
    assert cube.phase_angle.shape == (556, 256)
    assert cube.surface_elevation.shape == (556, 256)
    assert cube.quality_mask.shape == (556, 256)


def test_t300_blind_samples_masked(orbit_112_cube: VIRTISObservationCube):
    """Verify that the first 8 CCD blind samples are masked to NaN."""
    cube = orbit_112_cube
    # Samples 0..7 must be NaN across all lines and bands
    assert np.all(np.isnan(cube.radiance[:, :8, :]))
    # Quality mask must be False for blind samples
    assert np.all(~cube.quality_mask[:, :8])


def test_t300_geometric_bounds(orbit_112_cube: VIRTISObservationCube):
    """Verify that planetocentric coordinates and viewing angles are physically bounded."""
    cube = orbit_112_cube
    valid = cube.quality_mask

    # Latitude in [-90, 90]
    lat_valid = cube.latitude[valid]
    assert np.all(lat_valid >= -90.0)
    assert np.all(lat_valid <= 90.0)
    # Themis/Phoebe region is in the southern hemisphere
    assert np.all(lat_valid < 0.0)

    # Longitude in [0, 360]
    lon_valid = cube.longitude[valid]
    assert np.all(lon_valid >= 0.0)
    assert np.all(lon_valid <= 360.0)

    # Incidence angle: nightside data must have theta_inc > 90 deg
    inc_valid = cube.incidence_angle[valid]
    assert np.all(inc_valid >= 90.0)
    assert np.all(inc_valid <= 180.0)

    # Emission angle in [0, 90]
    em_valid = cube.emission_angle[valid]
    assert np.all(em_valid >= 0.0)
    assert np.all(em_valid <= 90.0)

    # Phase angle in [0, 180]
    phase_valid = cube.phase_angle[valid]
    assert np.all(phase_valid >= 0.0)
    assert np.all(phase_valid <= 180.0)


def test_t300_extract_nightside_spectrum(orbit_112_cube: VIRTISObservationCube):
    """Verify extraction of calibrated nightside spectra and viewing geometry."""
    cube = orbit_112_cube
    night_pixels = cube.get_nightside_pixels(min_incidence_deg=95.0, max_emission_deg=60.0)
    assert len(night_pixels) > 1000

    # Pick a representative nightside pixel
    line, sample = night_pixels[500]
    spectrum, geom = cube.get_pixel_spectrum(line, sample)

    assert isinstance(geom, VIRTISPixelGeometry)
    assert geom.is_nightside
    assert geom.incidence_angle_deg >= 95.0
    assert geom.emission_angle_deg <= 60.0
    assert 0.5 <= geom.mu_emission <= 1.0

    assert spectrum.shape == (432,)
    # Non-blind pixel: non-zero radiances should exist in transparency windows
    idx_118 = int(np.argmin(np.abs(cube.spectral_calibration.wavelengths_um - 1.18)))
    rad_118 = spectrum[idx_118]
    if np.isfinite(rad_118):
        assert rad_118 > 0.0
        # Physical VIRTIS 1.18 um nightside radiance range: ~0.001 to 0.5 W m^-2 sr^-1 um^-1
        assert 0.001 < rad_118 < 1.0


def test_t300_radiance_unit_conversion(orbit_112_cube: VIRTISObservationCube):
    """Verify conversion from W m^-2 sr^-1 um^-1 to W m^-2 sr^-1 (cm^-1)^-1."""
    cube = orbit_112_cube
    rad_nu = cube.to_wavenumber_radiance()
    assert rad_nu.shape == cube.radiance.shape

    # For a representative wavelength 1.18 um:
    # I_nu = I_lambda * (1.18^2 / 10000) ~ I_lambda * 1.39e-4
    idx_118 = int(np.argmin(np.abs(cube.spectral_calibration.wavelengths_um - 1.18)))
    lam = cube.spectral_calibration.wavelengths_um[idx_118]
    factor = (lam ** 2) / 10000.0

    finite_mask = np.isfinite(cube.radiance[:, :, idx_118])
    if np.any(finite_mask):
        ratio = rad_nu[finite_mask, idx_118] / cube.radiance[finite_mask, idx_118]
        np.testing.assert_allclose(ratio, factor, rtol=1e-5)
