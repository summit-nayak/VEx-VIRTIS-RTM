"""Coupled layer optical properties combining gas absorption and aerosol scattering.

Implements layer combination (T270, DECISIONS.md D070):
    delta_tau_tot = delta_tau_gas + delta_tau_aer_ext
    omega0_coupled = delta_tau_aer_sca / delta_tau_tot
    phase_moments = aerosol_phase_moments (Level-C normalization, chi_0 = 1.0)
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Sequence
import numpy as np

from venus_rt.aerosol.data_models import AerosolLayerProperties


@dataclass(frozen=True)
class CoupledLayerProperties:
    """Discretized atmospheric layer properties combining gas and aerosol opacities.

    Attributes
    ----------
    delta_tau : np.ndarray, shape (n_layers,)
        Combined layer extinction optical depths (>= 0).
    omega0 : np.ndarray, shape (n_layers,)
        Combined single-scattering albedos in [0.0, 1.0].
    phase_moments : np.ndarray, shape (n_layers, n_moments)
        Level-C Legendre phase moments (chi_0 = 1.0).
    n_layers : int
        Number of atmospheric layers.
    n_moments : int
        Number of retained Legendre phase moments.
    """

    delta_tau: np.ndarray
    omega0: np.ndarray
    phase_moments: np.ndarray
    n_layers: int
    n_moments: int

    def __post_init__(self) -> None:
        tau = np.asarray(self.delta_tau, dtype=np.float64)
        w0 = np.asarray(self.omega0, dtype=np.float64)
        pm = np.asarray(self.phase_moments, dtype=np.float64)

        if tau.ndim != 1 or tau.size != self.n_layers:
            raise ValueError(f"delta_tau must be 1D with length {self.n_layers}, got {tau.shape}")
        if w0.shape != tau.shape:
            raise ValueError(f"omega0 shape {w0.shape} must match delta_tau shape {tau.shape}")
        if pm.shape != (self.n_layers, self.n_moments):
            raise ValueError(
                f"phase_moments shape {pm.shape} must be ({self.n_layers}, {self.n_moments})"
            )
        if np.any(tau < 0.0) or not np.all(np.isfinite(tau)):
            raise ValueError("delta_tau values must be finite and >= 0")
        if np.any(w0 < 0.0) or np.any(w0 > 1.0) or not np.all(np.isfinite(w0)):
            raise ValueError("omega0 values must be finite and in [0.0, 1.0]")
        if self.n_layers > 0 and not np.allclose(pm[:, 0], 1.0, atol=1e-5):
            raise ValueError("phase_moments[:, 0] must be normalized to 1.0 (Level-C convention)")

        tau.setflags(write=False)
        w0.setflags(write=False)
        pm.setflags(write=False)

        object.__setattr__(self, "delta_tau", tau)
        object.__setattr__(self, "omega0", w0)
        object.__setattr__(self, "phase_moments", pm)


def compute_coupled_layer_properties(
    gas_delta_tau: Sequence[float] | np.ndarray,
    aerosol_properties: AerosolLayerProperties,
) -> CoupledLayerProperties:
    """Compute combined atmospheric layer optical properties.

    Combines monochromatic gas absorption optical depth with aerosol extinction
    and scattering optical depths:
        delta_tau_tot = delta_tau_gas + delta_tau_aer_ext
        omega0_coupled = delta_tau_aer_sca / delta_tau_tot
        phase_moments = aerosol_properties.phase_moments

    Gas is assumed non-scattering in the near-infrared, so aerosol phase moments
    characterize the entire scattering phase function.

    Parameters
    ----------
    gas_delta_tau : Sequence[float] | np.ndarray, shape (n_layers,)
        Monochromatic gaseous absorption optical depth per layer (>= 0).
    aerosol_properties : AerosolLayerProperties
        Discretized aerosol layer properties from VenusAerosolModel.

    Returns
    -------
    CoupledLayerProperties
        Combined layer optical depth, single-scattering albedo, and phase moments.
    """
    gas_tau = np.asarray(gas_delta_tau, dtype=np.float64)
    if gas_tau.ndim != 1:
        raise ValueError(f"gas_delta_tau must be a 1D array, got shape {gas_tau.shape}")
    if gas_tau.size != aerosol_properties.n_layers:
        raise ValueError(
            f"gas_delta_tau length ({gas_tau.size}) must match aerosol_properties.n_layers "
            f"({aerosol_properties.n_layers})"
        )
    if np.any(gas_tau < 0.0) or not np.all(np.isfinite(gas_tau)):
        raise ValueError("gas_delta_tau values must be finite and >= 0")

    # Combined total extinction optical depth
    delta_tau_tot = gas_tau + aerosol_properties.delta_tau_ext

    # Combined single-scattering albedo: omega0 = delta_tau_sca / delta_tau_tot
    # Enforce omega0 = 0.0 safely when delta_tau_tot == 0.0
    omega0_coupled = np.zeros(aerosol_properties.n_layers, dtype=np.float64)
    non_zero = delta_tau_tot > 0.0
    omega0_coupled[non_zero] = (
        aerosol_properties.delta_tau_sca[non_zero] / delta_tau_tot[non_zero]
    )
    # Clip to [0.0, 1.0] against machine precision rounding
    omega0_coupled = np.clip(omega0_coupled, 0.0, 1.0)

    # Aerosol phase moments copied directly
    phase_moments = np.array(aerosol_properties.phase_moments, dtype=np.float64, copy=True)

    return CoupledLayerProperties(
        delta_tau=delta_tau_tot,
        omega0=omega0_coupled,
        phase_moments=phase_moments,
        n_layers=aerosol_properties.n_layers,
        n_moments=aerosol_properties.n_moments,
    )
