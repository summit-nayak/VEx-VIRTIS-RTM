"""Venus atmospheric chemical composition and trace gas scenarios (T200, D061).

Provides authoritative mixing ratio profiles for primary constituents
(CO2, N2) and key trace gases (H2O, SO2, CO, OCS) relevant to Venus
radiative transfer and the 1.02--1.18 um nightside surface transparency windows.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Mapping
import numpy as np

from venus_rt.physics.constants import AVOGADRO_CONSTANT_PER_MOL

# Molar masses in kg / mol (exact IUPAC atomic weights)
MOLAR_MASS_KG_PER_MOL: Mapping[str, float] = {
    "CO2": 0.0440095,
    "N2": 0.0280134,
    "H2O": 0.01801528,
    "SO2": 0.064066,
    "CO": 0.0280101,
    "OCS": 0.06007,
    "HCl": 0.03646,
    "HF": 0.020006,
}


@dataclass(frozen=True)
class TraceGasScenario:
    """Atmospheric composition and trace gas vertical scenario.

    Parameters
    ----------
    co2_vmr : float
        Carbon dioxide volume mixing ratio, default 0.965 (96.5%).
    n2_vmr : float
        Molecular nitrogen volume mixing ratio, default 0.035 (3.5%).
    h2o_deep_ppm : float
        Water vapor volume mixing ratio in the deep troposphere (0--50 km),
        default 30.0 ppm (30e-6).
    so2_deep_ppm : float
        Sulfur dioxide volume mixing ratio below clouds (0--50 km),
        default 130.0 ppm (130e-6).
    co_deep_ppm : float
        Carbon monoxide volume mixing ratio in deep troposphere (0--35 km),
        default 23.0 ppm (23e-6).
    ocs_deep_ppm : float
        Carbonyl sulfide volume mixing ratio below 30 km, default 4.0 ppm.
    """

    co2_vmr: float = 0.965
    n2_vmr: float = 0.035
    h2o_deep_ppm: float = 30.0
    so2_deep_ppm: float = 130.0
    co_deep_ppm: float = 23.0
    ocs_deep_ppm: float = 4.0

    def __post_init__(self) -> None:
        if self.co2_vmr <= 0.0 or self.n2_vmr <= 0.0:
            raise ValueError("CO2 and N2 mixing ratios must be strictly positive")
        if self.h2o_deep_ppm < 0.0 or self.so2_deep_ppm < 0.0 or self.co_deep_ppm < 0.0:
            raise ValueError("Trace gas mixing ratios must be non-negative")

    def build_vmr_profiles(self, z_mid_km: np.ndarray) -> dict[str, np.ndarray]:
        """Construct vertical volume mixing ratio profiles for all layers.

        Parameters
        ----------
        z_mid_km : np.ndarray
            Midpoint altitudes of atmospheric layers in km.

        Returns
        -------
        dict[str, np.ndarray]
            Dictionary of species formula to 1-D array of VMR per layer.
        """
        z = np.asarray(z_mid_km, dtype=np.float64)
        n = len(z)

        # CO2 and N2: well-mixed throughout 0--100 km
        co2 = np.full(n, self.co2_vmr, dtype=np.float64)
        n2 = np.full(n, self.n2_vmr, dtype=np.float64)

        # H2O: 30 ppm deep troposphere (z <= 50 km); decreases above clouds to ~1 ppm at 70 km
        h2o_deep = self.h2o_deep_ppm * 1e-6
        h2o_meso = 1.0 * 1e-6
        h2o = np.where(
            z <= 50.0,
            h2o_deep,
            np.where(
                z >= 70.0,
                h2o_meso,
                h2o_deep * 10.0 ** (-np.log10(h2o_deep / h2o_meso) * (z - 50.0) / 20.0),
            ),
        )

        # SO2: 130 ppm below clouds (z <= 50 km); photochemically destroyed above (drops to ~0.1 ppm)
        so2_deep = self.so2_deep_ppm * 1e-6
        so2_meso = 0.1 * 1e-6
        so2 = np.where(
            z <= 50.0,
            so2_deep,
            np.where(
                z >= 70.0,
                so2_meso,
                so2_deep * 10.0 ** (-np.log10(so2_deep / so2_meso) * (z - 50.0) / 20.0),
            ),
        )

        # CO: 23 ppm deep troposphere (z <= 35 km); rises to 45 ppm at 50 km and ~1000 ppm at 100 km
        co_deep = self.co_deep_ppm * 1e-6
        co_50 = 45.0 * 1e-6
        co_top = 1000.0 * 1e-6
        co = np.where(
            z <= 35.0,
            co_deep,
            np.where(
                z <= 50.0,
                co_deep + (co_50 - co_deep) * (z - 35.0) / 15.0,
                co_50 * 10.0 ** (np.log10(co_top / co_50) * (z - 50.0) / 50.0),
            ),
        )

        # OCS: 4 ppm in deep troposphere (z <= 30 km); decreases rapidly above
        ocs_deep = self.ocs_deep_ppm * 1e-6
        ocs = np.where(z <= 30.0, ocs_deep, ocs_deep * np.exp(-(z - 30.0) / 5.0))

        return {
            "CO2": np.ascontiguousarray(co2),
            "N2": np.ascontiguousarray(n2),
            "H2O": np.ascontiguousarray(h2o),
            "SO2": np.ascontiguousarray(so2),
            "CO": np.ascontiguousarray(co),
            "OCS": np.ascontiguousarray(ocs),
        }

    def mean_molecular_mass(self, vmr: Mapping[str, np.ndarray]) -> np.ndarray:
        """Calculate mean molecular mass in kg / molecule for each layer.

        bar{m}_k = (sum_i X_{i, k} M_i) / N_A

        Parameters
        ----------
        vmr : Mapping[str, np.ndarray]
            Volume mixing ratio profiles for species.

        Returns
        -------
        np.ndarray
            Mean molecular mass in kg / molecule, shape (n_layers,).
        """
        # Sum molar masses weighted by VMR
        first_arr = next(iter(vmr.values()))
        molar_mass_kg_per_mol = np.zeros_like(first_arr, dtype=np.float64)

        for sp, arr in vmr.items():
            if sp in MOLAR_MASS_KG_PER_MOL:
                molar_mass_kg_per_mol += arr * MOLAR_MASS_KG_PER_MOL[sp]
            else:
                # Default to CO2 molar mass if unknown trace gas
                molar_mass_kg_per_mol += arr * MOLAR_MASS_KG_PER_MOL["CO2"]

        # Convert kg / mol to kg / molecule
        return molar_mass_kg_per_mol / AVOGADRO_CONSTANT_PER_MOL
