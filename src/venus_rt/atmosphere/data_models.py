"""Data models for the Venus atmospheric interface (T200, DECISIONS.md D061).

Provides strictly typed, validated immutable containers for vertical level grids,
discretized homogeneous layer quantities, and the complete VenusAtmosphere model.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Mapping
import numpy as np

from venus_rt.rt.thermal.planck import (
    planck_wavenumber_cm_inv,
    planck_wavelength_um,
)


@dataclass(frozen=True)
class AtmosphericLevels:
    """Atmospheric level boundaries (interfaces between layers).

    Parameters
    ----------
    z_km : np.ndarray
        Altitudes at level boundaries in kilometers, shape (n_levels,),
        strictly ascending (z[0] is surface BOA, z[-1] is TOA).
    p_bar : np.ndarray
        Pressures at level boundaries in bar, shape (n_levels,),
        strictly descending (p[0] is surface pressure).
    t_k : np.ndarray
        Temperatures at level boundaries in Kelvin, shape (n_levels,),
        strictly positive.
    """

    z_km: np.ndarray
    p_bar: np.ndarray
    t_k: np.ndarray

    def __post_init__(self) -> None:
        z = np.asarray(self.z_km, dtype=np.float64)
        p = np.asarray(self.p_bar, dtype=np.float64)
        t = np.asarray(self.t_k, dtype=np.float64)

        if z.ndim != 1 or p.ndim != 1 or t.ndim != 1:
            raise ValueError(
                f"Level arrays must be 1-dimensional; got z.ndim={z.ndim}, "
                f"p.ndim={p.ndim}, t.ndim={t.ndim}"
            )
        if len(z) < 2:
            raise ValueError(f"At least 2 levels required to define layers; got {len(z)}")
        if len(z) != len(p) or len(z) != len(t):
            raise ValueError(
                f"Array length mismatch: len(z)={len(z)}, len(p)={len(p)}, len(t)={len(t)}"
            )
        if np.any(np.diff(z) <= 0.0):
            raise ValueError("Altitudes z_km must be strictly increasing")
        if np.any(np.diff(p) >= 0.0):
            raise ValueError("Pressures p_bar must be strictly decreasing with altitude")
        if np.any(p <= 0.0):
            raise ValueError("Pressures p_bar must be strictly positive")
        if np.any(t <= 0.0):
            raise ValueError("Temperatures t_k must be strictly positive")

        # Re-bind as immutable 1-D float64 contiguous arrays
        object.__setattr__(self, "z_km", np.ascontiguousarray(z))
        object.__setattr__(self, "p_bar", np.ascontiguousarray(p))
        object.__setattr__(self, "t_k", np.ascontiguousarray(t))

    @property
    def n_levels(self) -> int:
        """Number of discrete level boundaries."""
        return len(self.z_km)


@dataclass(frozen=True)
class AtmosphericLayers:
    """Discretized atmospheric layers between level boundaries.

    Parameters
    ----------
    z_mid_km : np.ndarray
        Midpoint altitudes in kilometers, shape (n_layers,).
    p_mid_bar : np.ndarray
        Midpoint pressures in bar (geometric / log-mean midpoint), shape (n_layers,).
    t_mid_k : np.ndarray
        Midpoint temperatures in Kelvin (arithmetic mean), shape (n_layers,).
    delta_z_km : np.ndarray
        Layer thicknesses in kilometers (z_top - z_bottom), shape (n_layers,).
    delta_m_kg_m2 : np.ndarray
        Layer column mass in kg m^-2, computed via hydrostatic integration
        delta_m_k = (P_bottom - P_top) / bar{g}_k, shape (n_layers,).
    delta_n_mol_cm2 : np.ndarray
        Total molecular column density in molecules cm^-2, shape (n_layers,).
    g_mid : np.ndarray
        Gravitational acceleration in m s^-2 at each layer, shape (n_layers,).
    vmr : Mapping[str, np.ndarray]
        Volume mixing ratio profiles mapped by gas chemical formula
        (e.g. 'CO2', 'N2', 'H2O', 'SO2', 'CO'), each array shape (n_layers,).
    """

    z_mid_km: np.ndarray
    p_mid_bar: np.ndarray
    t_mid_k: np.ndarray
    delta_z_km: np.ndarray
    delta_m_kg_m2: np.ndarray
    delta_n_mol_cm2: np.ndarray
    g_mid: np.ndarray
    vmr: Mapping[str, np.ndarray] = field(default_factory=dict)

    def __post_init__(self) -> None:
        z_mid = np.asarray(self.z_mid_km, dtype=np.float64)
        p_mid = np.asarray(self.p_mid_bar, dtype=np.float64)
        t_mid = np.asarray(self.t_mid_k, dtype=np.float64)
        dz = np.asarray(self.delta_z_km, dtype=np.float64)
        dm = np.asarray(self.delta_m_kg_m2, dtype=np.float64)
        dn = np.asarray(self.delta_n_mol_cm2, dtype=np.float64)
        g = np.asarray(self.g_mid, dtype=np.float64)

        n = len(z_mid)
        for name, arr in [
            ("p_mid_bar", p_mid),
            ("t_mid_k", t_mid),
            ("delta_z_km", dz),
            ("delta_m_kg_m2", dm),
            ("delta_n_mol_cm2", dn),
            ("g_mid", g),
        ]:
            if arr.ndim != 1 or len(arr) != n:
                raise ValueError(
                    f"Layer array {name} must be 1D with length {n}; got shape {arr.shape}"
                )

        if np.any(dz <= 0.0):
            raise ValueError("Layer thickness delta_z_km must be strictly positive")
        if np.any(dm <= 0.0):
            raise ValueError("Layer mass delta_m_kg_m2 must be strictly positive")
        if np.any(dn <= 0.0):
            raise ValueError("Molecular column density delta_n_mol_cm2 must be strictly positive")

        vmr_clean: dict[str, np.ndarray] = {}
        for sp, arr in self.vmr.items():
            arr_np = np.asarray(arr, dtype=np.float64)
            if arr_np.ndim != 1 or len(arr_np) != n:
                raise ValueError(
                    f"VMR array for species '{sp}' must be 1D with length {n}; got shape {arr_np.shape}"
                )
            if np.any(arr_np < 0.0) or np.any(arr_np > 1.0):
                raise ValueError(
                    f"VMR for species '{sp}' must be between 0 and 1; got min={arr_np.min()}, max={arr_np.max()}"
                )
            vmr_clean[sp] = np.ascontiguousarray(arr_np)

        object.__setattr__(self, "z_mid_km", np.ascontiguousarray(z_mid))
        object.__setattr__(self, "p_mid_bar", np.ascontiguousarray(p_mid))
        object.__setattr__(self, "t_mid_k", np.ascontiguousarray(t_mid))
        object.__setattr__(self, "delta_z_km", np.ascontiguousarray(dz))
        object.__setattr__(self, "delta_m_kg_m2", np.ascontiguousarray(dm))
        object.__setattr__(self, "delta_n_mol_cm2", np.ascontiguousarray(dn))
        object.__setattr__(self, "g_mid", np.ascontiguousarray(g))
        object.__setattr__(self, "vmr", vmr_clean)

    @property
    def n_layers(self) -> int:
        """Number of discrete layers."""
        return len(self.z_mid_km)

    def delta_n_species_cm2(self, species: str) -> np.ndarray:
        """Partial molecular column density for a given species [molecules cm^-2]."""
        if species not in self.vmr:
            raise KeyError(
                f"Species '{species}' not found in atmosphere VMR profiles. "
                f"Available species: {list(self.vmr.keys())}"
            )
        return self.delta_n_mol_cm2 * self.vmr[species]


@dataclass(frozen=True)
class VenusAtmosphere:
    """Complete physical specification of the Venus nominal atmosphere.

    Combines level boundaries, discretized layers with hydrostatic mass
    and molecular column densities, trace gas composition, and integration
    with the T120 Planck thermal source routines.
    """

    levels: AtmosphericLevels
    layers: AtmosphericLayers
    surface_altitude_km: float
    surface_pressure_bar: float
    surface_temperature_k: float
    total_column_mass_kg_m2: float
    total_column_molecules_cm2: float
    effective_gravity_ms2: float

    @property
    def n_levels(self) -> int:
        return self.levels.n_levels

    @property
    def n_layers(self) -> int:
        return self.layers.n_layers

    def planck_source_cm_inv(self, wavenumber_cm_inv: np.ndarray | float) -> np.ndarray:
        """Planck blackbody radiance for all layers [W m^-2 sr^-1 (cm^-1)^-1].

        Evaluated at layer midpoint temperatures ``t_mid_k``.

        Parameters
        ----------
        wavenumber_cm_inv : np.ndarray | float
            Spectral wavenumbers in cm^-1, shape (n_wavenumbers,) or scalar.

        Returns
        -------
        np.ndarray
            Spectral radiance array of shape (n_layers, n_wavenumbers) or (n_layers,).
        """
        return planck_wavenumber_cm_inv(self.layers.t_mid_k, wavenumber_cm_inv)

    def planck_surface_cm_inv(self, wavenumber_cm_inv: np.ndarray | float) -> np.ndarray:
        """Planck blackbody radiance for the surface boundary [W m^-2 sr^-1 (cm^-1)^-1].

        Evaluated at surface temperature ``surface_temperature_k``.

        Parameters
        ----------
        wavenumber_cm_inv : np.ndarray | float
            Spectral wavenumbers in cm^-1, shape (n_wavenumbers,) or scalar.

        Returns
        -------
        np.ndarray
            Spectral radiance array of shape (n_wavenumbers,) or scalar.
        """
        return planck_wavenumber_cm_inv(self.surface_temperature_k, wavenumber_cm_inv)

    def planck_source_um(self, wavelength_um: np.ndarray | float) -> np.ndarray:
        """Planck blackbody radiance for all layers [W m^-2 sr^-1 um^-1].

        Evaluated at layer midpoint temperatures ``t_mid_k``.

        Parameters
        ----------
        wavelength_um : np.ndarray | float
            Wavelengths in micrometers, shape (n_wavelengths,) or scalar.

        Returns
        -------
        np.ndarray
            Spectral radiance array of shape (n_layers, n_wavelengths) or (n_layers,).
        """
        return planck_wavelength_um(self.layers.t_mid_k, wavelength_um)

    def planck_surface_um(self, wavelength_um: np.ndarray | float) -> np.ndarray:
        """Planck blackbody radiance for the surface boundary [W m^-2 sr^-1 um^-1].

        Evaluated at surface temperature ``surface_temperature_k``.

        Parameters
        ----------
        wavelength_um : np.ndarray | float
            Wavelengths in micrometers, shape (n_wavelengths,) or scalar.

        Returns
        -------
        np.ndarray
            Spectral radiance array of shape (n_wavelengths,) or scalar.
        """
        return planck_wavelength_um(self.surface_temperature_k, wavelength_um)
