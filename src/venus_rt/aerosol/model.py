"""Venus cloud and aerosol runtime optical model (T260, DECISIONS.md D068).

Implements the unified runtime VenusAerosolModel interface that couples precomputed
modal optical lookup tables with vertical cloud stratification and AtmosphericLayers.
"""

from __future__ import annotations

from dataclasses import dataclass, field
import math
from typing import Any, Sequence
import numpy as np

from venus_rt.aerosol.data_models import AerosolLayerProperties, AerosolLookupTable
from venus_rt.aerosol.stratification import KM_TO_CM, VenusCloudStratification
from venus_rt.atmosphere.data_models import AtmosphericLayers


@dataclass(frozen=True)
class VenusAerosolModel:
    """Runtime cloud and aerosol optical properties model for Venus.

    Couples precomputed modal electromagnetic scattering properties (from
    AerosolLookupTable) with vertical cloud microphysical stratification (from
    VenusCloudStratification) to produce discretized layer optical depths, single-scattering
    albedos, and Level-C phase moments compatible with multiple-scattering solvers (T250).

    Parameters
    ----------
    lookup_table : AerosolLookupTable
        Precomputed modal optical lookup table.
    stratification : VenusCloudStratification, optional
        Vertical deck stratification model (defaults to nominal standard model).
    """

    lookup_table: AerosolLookupTable
    stratification: VenusCloudStratification = field(default_factory=VenusCloudStratification)

    def compute_layer_properties(
        self,
        layers: AtmosphericLayers,
        wavenumber_cm_inv: float | Sequence[float] | np.ndarray | None = None,
        wavelength_um: float | Sequence[float] | np.ndarray | None = None,
    ) -> AerosolLayerProperties:
        """Compute discretized aerosol layer optical properties for radiative transfer solvers.

        Parameters
        ----------
        layers : AtmosphericLayers
            Discretized atmospheric layers (from T200, DECISIONS.md D061).
        wavenumber_cm_inv : float | Sequence[float] | np.ndarray, optional
            Wavenumber(s) in :math:`\\text{cm}^{-1}`.
        wavelength_um : float | Sequence[float] | np.ndarray, optional
            Wavelength(s) in :math:`\\mu\\text{m}`.

        Returns
        -------
        AerosolLayerProperties
            Layer-discretized container with delta_tau_ext, omega0, and phase_moments.
        """
        is_scalar = (wavenumber_cm_inv is not None and np.isscalar(wavenumber_cm_inv)) or (
            wavelength_um is not None and np.isscalar(wavelength_um)
        )

        # 1. Query modal optical properties from lookup table
        modal_interp = self.lookup_table.interpolate(
            wavenumber_cm_inv=wavenumber_cm_inv, wavelength_um=wavelength_um
        )

        # 2. Get modal layer column densities from stratification [particles cm^-2]
        col_dens = self.stratification.layer_column_densities_cm2(layers)

        n_layers = layers.n_layers
        any_mode = next(iter(modal_interp.keys()))
        n_spec = len(modal_interp[any_mode]["c_ext_cm2"])
        n_mom = modal_interp[any_mode]["phase_moments"].shape[1]

        if is_scalar or n_spec == 1:
            # Monochromatic 1D layer arrays: shape (n_layers,)
            tau_ext = np.zeros(n_layers, dtype=np.float64)
            tau_sca = np.zeros(n_layers, dtype=np.float64)
            pm_weighted = np.zeros((n_layers, n_mom), dtype=np.float64)

            for mode_name, density_profile in col_dens.items():
                if mode_name not in modal_interp:
                    continue
                cext = float(modal_interp[mode_name]["c_ext_cm2"][0])
                csca = float(modal_interp[mode_name]["c_sca_cm2"][0])
                pm = modal_interp[mode_name]["phase_moments"][0, :]

                mode_tau_ext = density_profile * cext
                mode_tau_sca = density_profile * csca

                tau_ext += mode_tau_ext
                tau_sca += mode_tau_sca

                # Scattering-weighted moment superposition
                pm_weighted += np.outer(mode_tau_sca, pm)

            with np.errstate(divide="ignore", invalid="ignore"):
                w0 = np.where(tau_ext > 0.0, tau_sca / tau_ext, 0.0)
                pm_combined = np.where(tau_sca[:, None] > 0.0, pm_weighted / tau_sca[:, None], 0.0)

            # Strict normalization guarantees
            w0 = np.clip(w0, 0.0, 1.0)
            pm_combined[:, 0] = 1.0

            return AerosolLayerProperties(
                delta_tau_ext=tau_ext,
                omega0=w0,
                phase_moments=pm_combined,
            )

        # Multi-channel 2D layer arrays: shape (n_layers, n_spec)
        tau_ext_2d = np.zeros((n_layers, n_spec), dtype=np.float64)
        tau_sca_2d = np.zeros((n_layers, n_spec), dtype=np.float64)
        pm_weighted_2d = np.zeros((n_layers, n_spec, n_mom), dtype=np.float64)

        for mode_name, density_profile in col_dens.items():
            if mode_name not in modal_interp:
                continue
            cext = modal_interp[mode_name]["c_ext_cm2"]  # (n_spec,)
            csca = modal_interp[mode_name]["c_sca_cm2"]  # (n_spec,)
            pm = modal_interp[mode_name]["phase_moments"]  # (n_spec, n_mom)

            mode_tau_ext = np.outer(density_profile, cext)  # (n_layers, n_spec)
            mode_tau_sca = np.outer(density_profile, csca)

            tau_ext_2d += mode_tau_ext
            tau_sca_2d += mode_tau_sca

            for i in range(n_spec):
                pm_weighted_2d[:, i, :] += np.outer(mode_tau_sca[:, i], pm[i, :])

        with np.errstate(divide="ignore", invalid="ignore"):
            w0_2d = np.where(tau_ext_2d > 0.0, tau_sca_2d / tau_ext_2d, 0.0)
            pm_combined_2d = np.where(
                tau_sca_2d[:, :, None] > 0.0,
                pm_weighted_2d / tau_sca_2d[:, :, None],
                0.0,
            )

        w0_2d = np.clip(w0_2d, 0.0, 1.0)
        pm_combined_2d[:, :, 0] = 1.0

        return AerosolLayerProperties(
            delta_tau_ext=tau_ext_2d,
            omega0=w0_2d,
            phase_moments=pm_combined_2d,
        )

    def evaluate_extinction_coefficient_km(
        self,
        altitude_km: float | Sequence[float] | np.ndarray,
        wavenumber_cm_inv: float | None = None,
        wavelength_um: float | None = None,
    ) -> float | np.ndarray:
        """Compute the monochromatic total aerosol extinction coefficient :math:`\\beta_{\\text{ext}}(z)` in :math:`\\text{km}^{-1}`.

        .. math::
            \\beta_{\\text{ext}}(z, \\nu) = \\sum_i N_i(z) \\cdot C_{\\text{ext}, i}(\\nu) \\cdot 10^5

        Parameters
        ----------
        altitude_km : float | Sequence[float] | np.ndarray
            Altitude(s) in kilometers.
        wavenumber_cm_inv : float, optional
            Spectral wavenumber in cm^-1.
        wavelength_um : float, optional
            Spectral wavelength in micrometers.

        Returns
        -------
        float | np.ndarray
            Aerosol extinction coefficient :math:`\\beta_{\\text{ext}}` in :math:`\\text{km}^{-1}`.
        """
        is_scalar = np.isscalar(altitude_km)
        z = np.atleast_1d(np.asarray(altitude_km, dtype=np.float64))

        densities = self.stratification.number_densities_cm3(z)
        modal_interp = self.lookup_table.interpolate(
            wavenumber_cm_inv=wavenumber_cm_inv, wavelength_um=wavelength_um
        )

        beta_ext = np.zeros_like(z)

        for mode_name, n_prof in densities.items():
            if mode_name in modal_interp:
                cext_cm2 = float(modal_interp[mode_name]["c_ext_cm2"][0])
                # N [cm^-3] * C_ext [cm^2] = cm^-1; cm^-1 * 1e5 = km^-1
                beta_ext += n_prof * cext_cm2 * KM_TO_CM

        return float(beta_ext[0]) if is_scalar else beta_ext

    def evaluate_optical_properties(
        self,
        altitude_km: float,
        wavenumber_cm_inv: float | None = None,
        wavelength_um: float | None = None,
    ) -> dict[str, Any]:
        """Evaluate complete unified monochromatic aerosol optical properties at a given altitude.

        Returns
        -------
        dict[str, Any]
            Dictionary containing:
            - 'beta_ext_km': extinction coefficient [km^-1];
            - 'beta_sca_km': scattering coefficient [km^-1];
            - 'omega0': single-scattering albedo;
            - 'asymmetry_g': combined asymmetry factor;
            - 'phase_moments': combined Legendre moments.
        """
        z = float(altitude_km)
        densities = self.stratification.number_densities_cm3(z)
        modal_interp = self.lookup_table.interpolate(
            wavenumber_cm_inv=wavenumber_cm_inv, wavelength_um=wavelength_um
        )

        any_mode = next(iter(modal_interp.keys()))
        n_mom = modal_interp[any_mode]["phase_moments"].shape[1]

        beta_ext = 0.0
        beta_sca = 0.0
        pm_weighted = np.zeros(n_mom, dtype=np.float64)

        for mode_name, n_val in densities.items():
            if mode_name in modal_interp:
                cext = float(modal_interp[mode_name]["c_ext_cm2"][0])
                csca = float(modal_interp[mode_name]["c_sca_cm2"][0])
                pm = modal_interp[mode_name]["phase_moments"][0, :]

                m_bext = float(n_val) * cext * KM_TO_CM
                m_bsca = float(n_val) * csca * KM_TO_CM

                beta_ext += m_bext
                beta_sca += m_bsca
                pm_weighted += m_bsca * pm

        omega0 = beta_sca / beta_ext if beta_ext > 0.0 else 0.0
        omega0 = float(np.clip(omega0, 0.0, 1.0))

        if beta_sca > 0.0:
            pm_comb = pm_weighted / beta_sca
            g = float(pm_comb[1] / 3.0)
        else:
            pm_comb = np.zeros(n_mom, dtype=np.float64)
            pm_comb[0] = 1.0
            g = 0.0

        pm_comb[0] = 1.0

        return {
            "beta_ext_km": beta_ext,
            "beta_sca_km": beta_sca,
            "omega0": omega0,
            "asymmetry_g": g,
            "phase_moments": pm_comb,
        }
