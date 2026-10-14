"""Data models for VIRTIS observation cubes and geometry planes."""

from dataclasses import dataclass
import numpy as np


@dataclass(frozen=True)
class VIRTISPixelGeometry:
    """Per-pixel viewing geometry and planetocentric coordinates."""

    emission_angle_deg: float      # theta_em (deg) [0, 90]
    incidence_angle_deg: float     # theta_inc (deg) [0, 180] (nightside: > 90)
    phase_angle_deg: float         # alpha (deg) [0, 180]
    latitude_deg: float            # planetocentric latitude (deg) [-90, 90]
    longitude_deg: float           # planetocentric longitude (deg) [0, 360]
    surface_elevation_m: float = 0.0  # elevation above 6051.8 km reference sphere (m)

    @property
    def mu_emission(self) -> float:
        """Cosine of the emission angle mu = cos(theta_em) for forward modeling."""
        return float(np.cos(np.radians(self.emission_angle_deg)))

    @property
    def is_nightside(self) -> bool:
        """True if solar incidence angle > 95 deg, strictly excluding day and twilight."""
        return self.incidence_angle_deg > 95.0


@dataclass(frozen=True)
class VIRTISSpectralCalibration:
    """Spectral calibration mapping band indices to physical wavelength / wavenumber."""

    wavelengths_um: np.ndarray       # shape: (n_bands,), micrometers
    fwhm_um: np.ndarray | None       # shape: (n_bands,) or None
    wavenumbers_cm_inv: np.ndarray   # shape: (n_bands,), cm^-1 (10000 / lambda_um)

    @property
    def n_bands(self) -> int:
        return len(self.wavelengths_um)


@dataclass
class VIRTISObservationCube:
    """Complete calibrated VIRTIS-M/H observation cube with spatial/spectral geometry."""

    cube_id: str                              # e.g., "VI0112_01"
    spectral_calibration: VIRTISSpectralCalibration
    radiance: np.ndarray                      # shape: (n_lines, n_samples, n_bands) in W m^-2 sr^-1 um^-1
    latitude: np.ndarray                      # shape: (n_lines, n_samples) in degrees
    longitude: np.ndarray                     # shape: (n_lines, n_samples) in degrees
    incidence_angle: np.ndarray               # shape: (n_lines, n_samples) in degrees
    emission_angle: np.ndarray                # shape: (n_lines, n_samples) in degrees
    phase_angle: np.ndarray                   # shape: (n_lines, n_samples) in degrees
    surface_elevation: np.ndarray             # shape: (n_lines, n_samples) in meters
    quality_mask: np.ndarray                  # shape: (n_lines, n_samples) bool, True if valid nightside

    @property
    def n_lines(self) -> int:
        return self.radiance.shape[0]

    @property
    def n_samples(self) -> int:
        return self.radiance.shape[1]

    @property
    def n_bands(self) -> int:
        return self.radiance.shape[2]

    def get_pixel_spectrum(self, line: int, sample: int) -> tuple[np.ndarray, VIRTISPixelGeometry]:
        """Extract calibrated monochromatic spectrum and viewing geometry for a specific pixel.

        Returns:
            (spectrum, geometry):
                spectrum: 1D array of radiances in W m^-2 sr^-1 um^-1 of shape (n_bands,)
                geometry: VIRTISPixelGeometry
        """
        spectrum = self.radiance[line, sample, :].copy()
        geom = VIRTISPixelGeometry(
            emission_angle_deg=float(self.emission_angle[line, sample]),
            incidence_angle_deg=float(self.incidence_angle[line, sample]),
            phase_angle_deg=float(self.phase_angle[line, sample]),
            latitude_deg=float(self.latitude[line, sample]),
            longitude_deg=float(self.longitude[line, sample]),
            surface_elevation_m=float(self.surface_elevation[line, sample]),
        )
        return spectrum, geom

    def get_nightside_pixels(
        self,
        min_incidence_deg: float = 95.0,
        max_emission_deg: float = 75.0,
    ) -> list[tuple[int, int]]:
        """Return list of (line, sample) indices satisfying nightside observation criteria."""
        valid_indices = []
        for l in range(self.n_lines):
            for s in range(self.n_samples):
                if not self.quality_mask[l, s]:
                    continue
                inc = self.incidence_angle[l, s]
                em = self.emission_angle[l, s]
                if np.isnan(inc) or np.isnan(em):
                    continue
                if inc >= min_incidence_deg and em <= max_emission_deg:
                    valid_indices.append((l, s))
        return valid_indices

    def to_wavenumber_radiance(self) -> np.ndarray:
        """Convert 3D radiance array from W m^-2 sr^-1 um^-1 to W m^-2 sr^-1 (cm^-1)^-1.

        Uses the Jacobian identity:
            I_nu [W m^-2 sr^-1 (cm^-1)^-1] = I_lambda [W m^-2 sr^-1 um^-1] * (lambda_um^2 / 10^4)
        """
        lam = self.spectral_calibration.wavelengths_um
        factor = (lam ** 2) / 10000.0  # shape: (n_bands,)
        return self.radiance * factor[np.newaxis, np.newaxis, :]
