"""Ingestion engine for ESA Venus Express VIRTIS-M calibrated (.CAL) and geometry (.GEO) cubes."""

from pathlib import Path
from typing import Union
import numpy as np

from venus_rt.pds.data_models import (
    VIRTISObservationCube,
    VIRTISPixelGeometry,
    VIRTISSpectralCalibration,
)
from venus_rt.pds.pds3_label import read_pds3_label_from_file


def _nominal_virtis_m_ir_wavelengths(n_bands: int = 432) -> np.ndarray:
    """Generate nominal calibrated wavelength grid for VIRTIS-M-IR (1.02 to 5.19 um)."""
    # Nominal linear dispersion: 1.024 um to 5.188 um over 432 channels (delta_lambda ~ 9.66 nm)
    return np.linspace(1.024, 5.188, n_bands)


def load_virtis_m_cube(
    cal_path: Union[str, Path],
    geo_path: Union[str, Path, None] = None,
    use_memmap: bool = True,
) -> VIRTISObservationCube:
    """Load and calibrate a VIRTIS-M hyperspectral cube (.CAL) and its geometry planes (.GEO).

    Args:
        cal_path: Path to the .CAL file.
        geo_path: Path to the .GEO file. If None, looks for matching .GEO in the same directory.
        use_memmap: If True, uses np.memmap for zero-copy memory mapping.

    Returns:
        VIRTISObservationCube containing calibrated radiance and aligned viewing geometry.
    """
    cal_file = Path(cal_path)
    if not cal_file.exists():
        raise FileNotFoundError(f"VIRTIS .CAL file not found: {cal_file}")

    if geo_path is None:
        geo_file = cal_file.with_suffix(".GEO")
    else:
        geo_file = Path(geo_path)

    if not geo_file.exists():
        raise FileNotFoundError(f"VIRTIS .GEO file not found: {geo_file}")

    cube_id = cal_file.stem

    # 1. Parse .CAL label
    label_cal, _ = read_pds3_label_from_file(cal_file)
    record_bytes_cal = label_cal.record_bytes
    qube_ptr_cal = label_cal.get_pointer("^QUBE")
    if qube_ptr_cal is None:
        raise ValueError(f"Missing ^QUBE pointer in CAL label: {cal_file}")
    offset_cal = (int(qube_ptr_cal) - 1) * record_bytes_cal

    qube_cal = label_cal.find_object("QUBE")
    if qube_cal is None:
        raise ValueError("Missing QUBE object in CAL label")

    core_items_cal = qube_cal.get("CORE_ITEMS")
    if not core_items_cal or len(core_items_cal) != 3:
        raise ValueError(f"Invalid CORE_ITEMS in CAL label: {core_items_cal}")
    n_bands = int(core_items_cal[0])
    n_samples = int(core_items_cal[1])
    n_lines = int(core_items_cal[2])

    suffix_items_cal = qube_cal.get("SUFFIX_ITEMS", [0, 0, 0])
    suffix_bands = int(suffix_items_cal[0]) if len(suffix_items_cal) > 0 else 0
    raw_bands = n_bands + suffix_bands

    core_base_cal = float(qube_cal.get("CORE_BASE", 0.0))
    core_mult_cal = float(qube_cal.get("CORE_MULTIPLIER", 1.0))

    # 2. Ingest .CAL binary data
    # In PDS3 / VIRTIS QUBE Fortran-major layout:
    # Axis order in file: BAND (fastest), SAMPLE, LINE (slowest).
    # In C-contiguous layout: shape = (n_lines, n_samples, raw_bands).
    file_size_cal = cal_file.stat().st_size
    expected_core_bytes = n_lines * n_samples * raw_bands * 4

    if file_size_cal >= offset_cal + expected_core_bytes:
        if use_memmap:
            raw_cal = np.memmap(
                cal_file,
                dtype=">f4",
                mode="r",
                offset=offset_cal,
                shape=(n_lines, n_samples, raw_bands),
            )
            # Copy core radiance to mutable array to apply masking
            radiance = np.array(raw_cal[:, :, :n_bands], dtype=np.float32)
        else:
            with open(cal_file, "rb") as f:
                f.seek(offset_cal)
                raw_bytes = f.read(expected_core_bytes)
            raw_cal = np.frombuffer(raw_bytes, dtype=">f4").reshape((n_lines, n_samples, raw_bands))
            radiance = np.array(raw_cal[:, :, :n_bands], dtype=np.float32)
    else:
        # Partial file during testing / streaming
        available_floats = (file_size_cal - offset_cal) // 4
        available_lines = min(n_lines, available_floats // (n_samples * raw_bands))
        radiance = np.full((n_lines, n_samples, n_bands), np.nan, dtype=np.float32)
        if available_lines > 0:
            raw_cal = np.memmap(
                cal_file,
                dtype=">f4",
                mode="r",
                offset=offset_cal,
                shape=(available_lines, n_samples, raw_bands),
            )
            radiance[:available_lines, :, :] = np.array(raw_cal[:, :, :n_bands], dtype=np.float32)

    # Apply scaling
    if core_mult_cal != 1.0 or core_base_cal != 0.0:
        radiance = radiance * core_mult_cal + core_base_cal

    # Handle fill / saturation / negative sentinel values
    radiance[radiance <= -999.0] = np.nan

    # Requirement: The first 8 samples of the CCD are "blind" and must be masked or set to NaN
    radiance[:, :8, :] = np.nan

    # 3. Wavelength calibration
    # Attempt to read exact calibrated wavelengths from bottom planes if available
    wavelengths = None
    fwhm = None
    if file_size_cal >= offset_cal + expected_core_bytes + (3 * n_bands * n_samples * 4):
        try:
            bottom_offset = offset_cal + expected_core_bytes
            bottom_data = np.memmap(
                cal_file,
                dtype=">f4",
                mode="r",
                offset=bottom_offset,
                shape=(3, n_samples, n_bands),
            )
            # Plane 0: wavelength, Plane 1: FWHM
            w_candidate = np.array(bottom_data[0, 0, :], dtype=np.float64)
            if np.all(w_candidate > 0.5) and np.all(w_candidate < 6.0):
                wavelengths = w_candidate
                fwhm = np.array(bottom_data[1, 0, :], dtype=np.float64)
        except Exception:
            wavelengths = None

    if wavelengths is None:
        wavelengths = _nominal_virtis_m_ir_wavelengths(n_bands)

    wavenumbers = 10000.0 / wavelengths
    spectral_cal = VIRTISSpectralCalibration(
        wavelengths_um=wavelengths,
        fwhm_um=fwhm,
        wavenumbers_cm_inv=wavenumbers,
    )

    # 4. Parse .GEO label
    label_geo, _ = read_pds3_label_from_file(geo_file)
    record_bytes_geo = label_geo.record_bytes
    qube_ptr_geo = label_geo.get_pointer("^QUBE")
    if qube_ptr_geo is None:
        raise ValueError(f"Missing ^QUBE pointer in GEO label: {geo_file}")
    offset_geo = (int(qube_ptr_geo) - 1) * record_bytes_geo

    qube_geo = label_geo.find_object("QUBE")
    if qube_geo is None:
        raise ValueError("Missing QUBE object in GEO label")

    core_items_geo = qube_geo.get("CORE_ITEMS")
    if not core_items_geo or len(core_items_geo) != 3:
        raise ValueError(f"Invalid CORE_ITEMS in GEO label: {core_items_geo}")
    n_geo_bands = int(core_items_geo[0])
    geo_samples = int(core_items_geo[1])
    geo_lines = int(core_items_geo[2])

    if geo_samples != n_samples or geo_lines != n_lines:
        raise ValueError(
            f"Dimension mismatch between CAL ({n_lines}, {n_samples}) and GEO ({geo_lines}, {geo_samples})"
        )

    # 5. Ingest .GEO binary data
    # Shape: (n_lines, n_samples, n_geo_bands) with dtype >i4
    geo_raw = np.memmap(
        geo_file,
        dtype=">i4",
        mode="r",
        offset=offset_geo,
        shape=(n_lines, n_samples, n_geo_bands),
    )

    # Official plane indices:
    # Plane 8: Longitude (scale 0.0001 -> degrees)
    # Plane 9: Latitude (scale 0.0001 -> degrees)
    # Plane 10: Incidence Angle (scale 0.0001 -> degrees)
    # Plane 11: Emergence Angle (scale 0.0001 -> degrees)
    # Plane 12: Phase Angle (scale 0.0001 -> degrees)
    # Plane 13: Surface Elevation (scale 1.0 -> meters)

    def _extract_plane(idx: int, scale: float) -> np.ndarray:
        raw_plane = np.array(geo_raw[:, :, idx], dtype=np.float64)
        raw_plane[raw_plane <= -1000000000.0] = np.nan
        raw_plane[raw_plane >= 2000000000.0] = np.nan
        return raw_plane * scale

    longitude = _extract_plane(8, 0.0001)
    latitude = _extract_plane(9, 0.0001)
    incidence_angle = _extract_plane(10, 0.0001)
    emission_angle = _extract_plane(11, 0.0001)
    phase_angle = _extract_plane(12, 0.0001)
    surface_elevation = _extract_plane(13, 1.0)

    # 6. Quality mask
    # Valid nightside science: non-blind samples, finite incidence/emission,
    # and not all-NaN spectrum
    quality_mask = np.ones((n_lines, n_samples), dtype=bool)
    quality_mask[:, :8] = False
    quality_mask &= np.isfinite(latitude) & np.isfinite(longitude)
    quality_mask &= np.isfinite(incidence_angle) & np.isfinite(emission_angle)
    quality_mask &= (incidence_angle >= 90.0)  # nightside criterion

    return VIRTISObservationCube(
        cube_id=cube_id,
        spectral_calibration=spectral_cal,
        radiance=radiance,
        latitude=latitude,
        longitude=longitude,
        incidence_angle=incidence_angle,
        emission_angle=emission_angle,
        phase_angle=phase_angle,
        surface_elevation=surface_elevation,
        quality_mask=quality_mask,
    )
