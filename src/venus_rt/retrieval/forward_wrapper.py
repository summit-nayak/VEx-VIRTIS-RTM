"""Forward model wrapper mapping retrieval state vector to synthetic VIRTIS radiances."""

from dataclasses import dataclass, replace
from typing import Sequence, Union
import numpy as np

from venus_rt.aerosol.data_models import AerosolLayerProperties
from venus_rt.forward.forward_model import (
    VenusNightsideForwardConfig,
    VenusNightsideForwardModel,
)
from venus_rt.pds.data_models import VIRTISPixelGeometry
from venus_rt.retrieval.data_models import RetrievalState


class ScaledAerosolModel:
    """Wrapper that scales bulk cloud and aerosol layer extinction optical depths."""

    def __init__(self, base_model, scale_factor: float) -> None:
        self.base_model = base_model
        self.scale_factor = max(float(scale_factor), 1e-4)

    def compute_layer_properties(
        self,
        layers,
        wavenumber_cm_inv: float | Sequence[float] | np.ndarray | None = None,
        wavelength_um: float | Sequence[float] | np.ndarray | None = None,
    ) -> AerosolLayerProperties:
        base_props = self.base_model.compute_layer_properties(
            layers, wavenumber_cm_inv=wavenumber_cm_inv, wavelength_um=wavelength_um
        )
        return AerosolLayerProperties(
            delta_tau_ext=base_props.delta_tau_ext * self.scale_factor,
            omega0=base_props.omega0,
            phase_moments=base_props.phase_moments,
        )


class VIRTISForwardModelWrapper:
    """Forward model evaluator for VIRTIS spectral channels and viewing geometry."""

    def __init__(
        self,
        base_forward_model: VenusNightsideForwardModel,
        channel_wavelengths_um: Sequence[float] | np.ndarray,
        geometry: VIRTISPixelGeometry | None = None,
    ) -> None:
        self.base_model = base_forward_model
        self.channel_wavelengths_um = np.asarray(channel_wavelengths_um, dtype=np.float64)
        self.geometry = geometry
        self.wavenumbers_cm_inv = 10000.0 / self.channel_wavelengths_um

    def evaluate(self, state: RetrievalState) -> np.ndarray:
        """Map retrieval state x -> synthetic spectral radiance y [W m^-2 sr^-1 um^-1].

        Parameters
        ----------
        state : RetrievalState
            State vector containing surface emissivity and ln(cloud_scale).

        Returns
        -------
        np.ndarray
            Modeled spectral radiance of shape (M,) matching channel_wavelengths_um.
        """
        cloud_factor = state.cloud_scale
        emissivity = np.clip(float(state.emissivity), 0.05, 1.0)

        # Scale aerosol optical depths
        scaled_aerosols = ScaledAerosolModel(self.base_model.config.aerosol_model, cloud_factor)

        emission_angle = (
            float(self.geometry.emission_angle_deg)
            if self.geometry is not None
            else float(self.base_model.config.emission_angle_deg)
        )

        # Configure forward model instance
        config = replace(
            self.base_model.config,
            surface_emissivity=emissivity,
            aerosol_model=scaled_aerosols,
            emission_angle_deg=emission_angle,
        )

        model = VenusNightsideForwardModel(config)
        result = model.compute_spectrum(self.wavenumbers_cm_inv)
        return np.array(result.toa_radiance_w_m2_sr_um, dtype=np.float64)
