"""Coupled Venus nightside emission forward model (T270, DECISIONS.md D070).

Integrates:
- Atmospheric thermodynamic profile (T200, AtmosphericLayers)
- Gaseous line and continuum absorption (T210, T220)
- Multimodal sulfuric acid aerosol and cloud scattering (T260, VenusAerosolModel)
- High-order multilayer Gauss-Seidel multiple-scattering solver (T250, solve_multilayer_thermal_gsit)
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Optional, Sequence, Union
import numpy as np

from venus_rt.aerosol.model import VenusAerosolModel
from venus_rt.atmosphere.data_models import VenusAtmosphere
from venus_rt.forward.coupled_layer import (
    CoupledLayerProperties,
    compute_coupled_layer_properties,
)
from venus_rt.forward.thermal_source import (
    compute_layer_planck_radiance,
    compute_surface_planck_radiance,
)
from venus_rt.rt.multilayer.thermal_solver import (
    MultilayerThermalGSITResult,
    solve_multilayer_thermal_gsit,
)
from venus_rt.spectroscopy.continuum import compute_continuum_optical_depth
from venus_rt.spectroscopy.opacity_coupling import CoupledAtmosphericOpticalDepth


@dataclass(frozen=True)
class VenusNightsideForwardConfig:
    """Configuration for the coupled Venus nightside emission forward model.

    Attributes
    ----------
    atmosphere : VenusAtmosphere
        Atmospheric structure (levels, layers, temperature/pressure profiles) from T200.
    aerosol_model : VenusAerosolModel
        Runtime sulfuric acid multimodal cloud and haze scattering model from T260.
    surface_emissivity : float, default 1.0
        Surface thermal emissivity epsilon_surf in [0.0, 1.0].
        Lambertian surface reflectivity is rho_surf = 1.0 - epsilon_surf.
    surface_temperature_k : float or None, default None
        Surface temperature in Kelvin. If None, defaults to the lowest level
        temperature from atmosphere (e.g., 735.3 K in VIRA-1985).
    emission_angle_deg : float, default 0.0
        Viewing emission angle theta_em in degrees [0, 85). Nadir = 0.0 (mu = -1.0).
    ng1 : int, default 8
        Double-Gauss quadrature streams per hemisphere (total: 2*ng1 = 16 streams).
    nit : int, default 10
        Number of Gauss-Seidel multiple-scattering iteration sweeps.
    dtau_max : float, default 0.01
        Maximum optical depth per element for sub-layer numerical splitting.
    """

    atmosphere: VenusAtmosphere
    aerosol_model: VenusAerosolModel
    surface_emissivity: float = 1.0
    surface_temperature_k: Optional[float] = None
    emission_angle_deg: float = 0.0
    ng1: int = 8
    nit: int = 10
    dtau_max: float = 0.01

    def __post_init__(self) -> None:
        eps = float(self.surface_emissivity)
        if not (0.0 <= eps <= 1.0) or not np.isfinite(eps):
            raise ValueError(f"surface_emissivity must be in [0.0, 1.0], got {eps}")

        t_surf = (
            float(self.surface_temperature_k)
            if self.surface_temperature_k is not None
            else float(self.atmosphere.surface_temperature_k)
        )
        if t_surf <= 0.0 or not np.isfinite(t_surf):
            raise ValueError(f"surface_temperature_k must be positive finite float, got {t_surf}")

        em_ang = float(self.emission_angle_deg)
        if not (0.0 <= em_ang < 85.0) or not np.isfinite(em_ang):
            raise ValueError(f"emission_angle_deg must be in [0.0, 85.0), got {em_ang}")

        ng1_val = int(self.ng1)
        if ng1_val < 1:
            raise ValueError(f"ng1 must be positive integer, got {ng1_val}")

        nit_val = int(self.nit)
        if nit_val < 0:
            raise ValueError(f"nit must be non-negative integer, got {nit_val}")

        dtau_val = float(self.dtau_max)
        if dtau_val <= 0.0 or not np.isfinite(dtau_val):
            raise ValueError(f"dtau_max must be positive float, got {dtau_val}")

        object.__setattr__(self, "surface_emissivity", eps)
        object.__setattr__(self, "surface_temperature_k", t_surf)
        object.__setattr__(self, "emission_angle_deg", em_ang)
        object.__setattr__(self, "ng1", ng1_val)
        object.__setattr__(self, "nit", nit_val)
        object.__setattr__(self, "dtau_max", dtau_val)


@dataclass(frozen=True)
class VenusNightsideForwardResult:
    """Spectral outputs and diagnostic optical depths from forward model solve.

    Attributes
    ----------
    wavenumbers_cm_inv : np.ndarray, shape (n_channels,)
        Spectral wavenumber grid [cm^-1].
    wavelengths_um : np.ndarray, shape (n_channels,)
        Spectral wavelength grid [um].
    toa_radiance_w_m2_sr_cm : np.ndarray, shape (n_channels,)
        Emergent Top-Of-Atmosphere spectral radiance in W m^-2 sr^-1 (cm^-1)^-1.
    toa_radiance_w_m2_sr_um : np.ndarray, shape (n_channels,)
        Emergent Top-Of-Atmosphere spectral radiance in W m^-2 sr^-1 um^-1.
    total_column_optical_depth : np.ndarray, shape (n_channels,)
        Total column optical depth (gas + aerosol extinction).
    total_gas_optical_depth : np.ndarray, shape (n_channels,)
        Column gas optical depth (line absorption + CIA continuum).
    total_aerosol_optical_depth : np.ndarray, shape (n_channels,)
        Column aerosol extinction optical depth.
    config : VenusNightsideForwardConfig
        Configuration used for this run.
    """

    wavenumbers_cm_inv: np.ndarray
    wavelengths_um: np.ndarray
    toa_radiance_w_m2_sr_cm: np.ndarray
    toa_radiance_w_m2_sr_um: np.ndarray
    total_column_optical_depth: np.ndarray
    total_gas_optical_depth: np.ndarray
    total_aerosol_optical_depth: np.ndarray
    config: VenusNightsideForwardConfig

    def __post_init__(self) -> None:
        wn = np.asarray(self.wavenumbers_cm_inv, dtype=np.float64)
        lam = np.asarray(self.wavelengths_um, dtype=np.float64)
        rad_cm = np.asarray(self.toa_radiance_w_m2_sr_cm, dtype=np.float64)
        rad_um = np.asarray(self.toa_radiance_w_m2_sr_um, dtype=np.float64)
        tau_tot = np.asarray(self.total_column_optical_depth, dtype=np.float64)
        tau_gas = np.asarray(self.total_gas_optical_depth, dtype=np.float64)
        tau_aer = np.asarray(self.total_aerosol_optical_depth, dtype=np.float64)

        n = len(wn)
        for name, arr in [
            ("wavelengths_um", lam),
            ("toa_radiance_w_m2_sr_cm", rad_cm),
            ("toa_radiance_w_m2_sr_um", rad_um),
            ("total_column_optical_depth", tau_tot),
            ("total_gas_optical_depth", tau_gas),
            ("total_aerosol_optical_depth", tau_aer),
        ]:
            if arr.shape != (n,):
                raise ValueError(f"{name} shape {arr.shape} does not match wavenumber length {n}")

        if np.any(rad_cm < 0.0) or not np.all(np.isfinite(rad_cm)):
            raise ValueError("toa_radiance_w_m2_sr_cm contains negative or non-finite values")

        wn.setflags(write=False)
        lam.setflags(write=False)
        rad_cm.setflags(write=False)
        rad_um.setflags(write=False)
        tau_tot.setflags(write=False)
        tau_gas.setflags(write=False)
        tau_aer.setflags(write=False)

        object.__setattr__(self, "wavenumbers_cm_inv", wn)
        object.__setattr__(self, "wavelengths_um", lam)
        object.__setattr__(self, "toa_radiance_w_m2_sr_cm", rad_cm)
        object.__setattr__(self, "toa_radiance_w_m2_sr_um", rad_um)
        object.__setattr__(self, "total_column_optical_depth", tau_tot)
        object.__setattr__(self, "total_gas_optical_depth", tau_gas)
        object.__setattr__(self, "total_aerosol_optical_depth", tau_aer)


class VenusNightsideForwardModel:
    """Coupled forward model integrating gas opacity, cloud aerosols, and multiple scattering."""

    def __init__(self, config: VenusNightsideForwardConfig) -> None:
        """Initialize the forward model with validated configuration."""
        self.config = config
        self._layers = config.atmosphere.layers
        self._n_layers = self._layers.n_layers
        self._mu_toa = -float(np.cos(np.radians(config.emission_angle_deg)))

    @property
    def layers(self):
        """Atmospheric layers (BOA to TOA ordering)."""
        return self._layers

    def compute_channel(
        self,
        wavenumber_cm_inv: float,
        gas_delta_tau_atmosphere: np.ndarray,
    ) -> float:
        """Compute emergent TOA spectral radiance for a single monochromatic channel.

        Parameters
        ----------
        wavenumber_cm_inv : float
            Channel wavenumber [cm^-1].
        gas_delta_tau_atmosphere : np.ndarray, shape (n_layers,)
            Layer gas absorption optical depths in AtmosphericLayers coordinate ordering
            (layer 0 at surface, layer n_layers-1 at TOA).

        Returns
        -------
        float
            Emergent TOA radiance in W m^-2 sr^-1 (cm^-1)^-1.
        """
        wn = float(wavenumber_cm_inv)
        gas_tau = np.asarray(gas_delta_tau_atmosphere, dtype=np.float64)
        if gas_tau.shape != (self._n_layers,):
            raise ValueError(
                f"gas_delta_tau_atmosphere shape {gas_tau.shape} must match n_layers ({self._n_layers})"
            )

        # 1. Aerosol layer properties (BOA to TOA)
        aer_props = self.config.aerosol_model.compute_layer_properties(
            self._layers, wavenumber_cm_inv=wn
        )

        # 2. Coupled layer combination (BOA to TOA)
        coupled = compute_coupled_layer_properties(gas_tau, aer_props)

        # 3. Layer Planck emission (BOA to TOA)
        layer_planck = compute_layer_planck_radiance(self._layers, wn)

        # 4. Surface Planck emission
        surf_planck = compute_surface_planck_radiance(self.config.surface_temperature_k, wn)

        # 5. Coordinate reversal for RT solver (TOA to BOA: index 0 at TOA, index n_layers-1 at BOA)
        delta_tau_t100 = coupled.delta_tau[::-1]
        omega0_t100 = coupled.omega0[::-1]
        phase_moments_t100 = coupled.phase_moments[::-1]
        layer_planck_t100 = layer_planck[::-1]

        # 6. Solve thermal multiple-scattering GSIT
        res = solve_multilayer_thermal_gsit(
            delta_tau=delta_tau_t100,
            omega0=omega0_t100,
            phase_moments=phase_moments_t100,
            layer_planck_radiance=layer_planck_t100,
            surface_planck_radiance=surf_planck,
            surface_emissivity=self.config.surface_emissivity,
            mu_toa=self._mu_toa,
            ng1=self.config.ng1,
            nit=self.config.nit,
            dtau_max=self.config.dtau_max,
        )

        return float(res.toa_radiance[0])

    def compute_spectrum(
        self,
        wavenumbers_cm_inv: Sequence[float] | np.ndarray,
        gas_optical_depth: Optional[Union[CoupledAtmosphericOpticalDepth, np.ndarray]] = None,
    ) -> VenusNightsideForwardResult:
        """Execute the forward model across a spectral grid.

        Parameters
        ----------
        wavenumbers_cm_inv : Sequence[float] | np.ndarray
            Spectral wavenumber grid.
        gas_optical_depth : CoupledAtmosphericOpticalDepth or np.ndarray or None, optional
            Precomputed gaseous opacities from T220. If None, Bézard (2011) CO2 CIA
            continuum opacity is automatically evaluated across the grid.
            If np.ndarray, must have shape (n_layers, n_wavenumbers) in AtmosphericLayers
            order (BOA to TOA).

        Returns
        -------
        VenusNightsideForwardResult
        """
        wavenumbers = np.asarray(wavenumbers_cm_inv, dtype=np.float64)
        if wavenumbers.ndim != 1 or len(wavenumbers) == 0:
            raise ValueError(f"wavenumbers_cm_inv must be non-empty 1D array, got {wavenumbers.shape}")

        n_wn = len(wavenumbers)

        # Prepare gas opacity array in AtmosphericLayers order (n_layers, n_wn)
        if gas_optical_depth is None:
            gas_tau_grid = compute_continuum_optical_depth(self._layers, wavenumbers)
        elif isinstance(gas_optical_depth, CoupledAtmosphericOpticalDepth):
            if len(gas_optical_depth.wavenumber_grid_cm_inv) != n_wn or not np.allclose(
                gas_optical_depth.wavenumber_grid_cm_inv, wavenumbers, atol=1e-4
            ):
                raise ValueError("CoupledAtmosphericOpticalDepth grid does not match wavenumbers")
            gas_tau_grid = gas_optical_depth.delta_tau_atmosphere
        else:
            arr = np.asarray(gas_optical_depth, dtype=np.float64)
            if arr.shape != (self._n_layers, n_wn):
                raise ValueError(
                    f"gas_optical_depth shape {arr.shape} must be ({self._n_layers}, {n_wn})"
                )
            gas_tau_grid = arr

        # Allocate result buffers
        toa_rad_cm = np.zeros(n_wn, dtype=np.float64)
        col_tau_tot = np.zeros(n_wn, dtype=np.float64)
        col_tau_gas = np.zeros(n_wn, dtype=np.float64)
        col_tau_aer = np.zeros(n_wn, dtype=np.float64)

        # Sequential monochromatic execution maintaining O(1) channel memory
        for i, wn in enumerate(wavenumbers):
            gas_tau_i = gas_tau_grid[:, i]

            # Aerosol properties
            aer_props = self.config.aerosol_model.compute_layer_properties(
                self._layers, wavenumber_cm_inv=wn
            )

            # Coupled layer combination
            coupled = compute_coupled_layer_properties(gas_tau_i, aer_props)

            # Thermal sources
            layer_planck = compute_layer_planck_radiance(self._layers, wn)
            surf_planck = compute_surface_planck_radiance(self.config.surface_temperature_k, wn)

            # Invert coordinates for RT solver (TOA to BOA)
            delta_tau_t100 = coupled.delta_tau[::-1]
            omega0_t100 = coupled.omega0[::-1]
            phase_moments_t100 = coupled.phase_moments[::-1]
            layer_planck_t100 = layer_planck[::-1]

            # RT Multiple Scattering Solve
            res = solve_multilayer_thermal_gsit(
                delta_tau=delta_tau_t100,
                omega0=omega0_t100,
                phase_moments=phase_moments_t100,
                layer_planck_radiance=layer_planck_t100,
                surface_planck_radiance=surf_planck,
                surface_emissivity=self.config.surface_emissivity,
                mu_toa=self._mu_toa,
                ng1=self.config.ng1,
                nit=self.config.nit,
                dtau_max=self.config.dtau_max,
            )

            toa_rad_cm[i] = float(res.toa_radiance[0])
            col_tau_tot[i] = float(np.sum(coupled.delta_tau))
            col_tau_gas[i] = float(np.sum(gas_tau_i))
            col_tau_aer[i] = float(np.sum(aer_props.delta_tau_ext))

        # Conversions to wavelength grid and radiance in per-micron units:
        # lambda [um] = 1.0e4 / nu [cm^-1]
        # I_lambda = I_nu * |dnu/dlambda| = I_nu * (nu^2 / 1.0e4)
        wavelengths_um = 1.0e4 / wavenumbers
        jacobian_nu_to_lambda = (wavenumbers**2) / 1.0e4
        toa_rad_um = toa_rad_cm * jacobian_nu_to_lambda

        return VenusNightsideForwardResult(
            wavenumbers_cm_inv=wavenumbers,
            wavelengths_um=wavelengths_um,
            toa_radiance_w_m2_sr_cm=toa_rad_cm,
            toa_radiance_w_m2_sr_um=toa_rad_um,
            total_column_optical_depth=col_tau_tot,
            total_gas_optical_depth=col_tau_gas,
            total_aerosol_optical_depth=col_tau_aer,
            config=self.config,
        )
