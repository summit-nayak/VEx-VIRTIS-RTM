"""Venus cloud and aerosol vertical stratification model (T260, DECISIONS.md D068).

Implements the standard 5-region Venus cloud vertical stratification following
Esposito et al. (1983) and Pollack et al. (1980):
  - Upper Haze:      70.0 km < z <= 90.0 km (Mode 1 only)
  - Upper Cloud:     57.0 km <= z <= 70.0 km (Modes 1 and 2)
  - Middle Cloud:    50.5 km <= z <  57.0 km (Modes 1, 2, and 3 / 2')
  - Lower Cloud:     47.5 km <= z <  50.5 km (Modes 1, 2, and 3)
  - Sub-cloud Haze:  31.0 km <= z <  47.5 km (Mode 1 only, tapering to 0 at 31 km)
  - Clear atmosphere: z < 31.0 km or z > 90.0 km (all densities = 0)
"""

from __future__ import annotations

from dataclasses import dataclass, field
import math
from typing import Mapping, Sequence
import numpy as np

from venus_rt.atmosphere.data_models import AtmosphericLayers


# Vertical region boundary constants [km]
Z_SUB_CLOUD_BOTTOM_KM: float = 31.0
Z_LOWER_CLOUD_BOTTOM_KM: float = 47.5
Z_MIDDLE_CLOUD_BOTTOM_KM: float = 50.5
Z_UPPER_CLOUD_BOTTOM_KM: float = 57.0
Z_UPPER_CLOUD_TOP_KM: float = 70.0
Z_UPPER_HAZE_TOP_KM: float = 90.0

# Conversion factor from km to cm
KM_TO_CM: float = 1.0e5


@dataclass(frozen=True)
class CloudDeckNominalDensities:
    """Nominal particle number densities :math:`N_i` [particles :math:`\\text{cm}^{-3}`] per deck."""

    # Upper Haze (70 - 90 km): Mode 1 base density at 70 km and scale height [km]
    upper_haze_n1_base: float = 100.0
    upper_haze_scale_height_km: float = 4.0

    # Upper Cloud (57 - 70 km)
    upper_cloud_n1: float = 300.0
    upper_cloud_n2: float = 150.0

    # Middle Cloud (50.5 - 57 km)
    middle_cloud_n1: float = 150.0
    middle_cloud_n2: float = 80.0
    middle_cloud_n3: float = 25.0

    # Lower Cloud (47.5 - 50.5 km)
    lower_cloud_n1: float = 100.0
    lower_cloud_n2: float = 40.0
    lower_cloud_n3: float = 80.0

    # Sub-cloud Haze (31 - 47.5 km): Mode 1 density at 47.5 km tapering linearly to 31 km
    sub_cloud_n1_top: float = 20.0


@dataclass(frozen=True)
class VenusCloudStratification:
    """Vertical cloud deck stratification and modal density model for Venus.

    Parameters
    ----------
    z_sub_cloud_bottom : float
        Base of the sub-cloud haze deck [km] (default 31.0 km).
    z_lower_cloud_bottom : float
        Base of the lower cloud deck [km] (default 47.5 km).
    z_middle_cloud_bottom : float
        Base of the middle cloud deck [km] (default 50.5 km).
    z_upper_cloud_bottom : float
        Base of the upper cloud deck [km] (default 57.0 km).
    z_upper_cloud_top : float
        Top of the upper cloud deck [km] (default 70.0 km).
    z_upper_haze_top : float
        Top of the upper haze layer [km] (default 90.0 km).
    nominal_densities : CloudDeckNominalDensities
        Nominal particle number densities per cloud deck.
    """

    z_sub_cloud_bottom: float = Z_SUB_CLOUD_BOTTOM_KM
    z_lower_cloud_bottom: float = Z_LOWER_CLOUD_BOTTOM_KM
    z_middle_cloud_bottom: float = Z_MIDDLE_CLOUD_BOTTOM_KM
    z_upper_cloud_bottom: float = Z_UPPER_CLOUD_BOTTOM_KM
    z_upper_cloud_top: float = Z_UPPER_CLOUD_TOP_KM
    z_upper_haze_top: float = Z_UPPER_HAZE_TOP_KM
    nominal_densities: CloudDeckNominalDensities = field(default_factory=CloudDeckNominalDensities)

    def __post_init__(self) -> None:
        bounds = [
            self.z_sub_cloud_bottom,
            self.z_lower_cloud_bottom,
            self.z_middle_cloud_bottom,
            self.z_upper_cloud_bottom,
            self.z_upper_cloud_top,
            self.z_upper_haze_top,
        ]
        if any(not math.isfinite(b) or b < 0.0 for b in bounds):
            raise ValueError("All vertical cloud deck boundaries must be positive finite numbers.")
        if any(b1 >= b2 for b1, b2 in zip(bounds[:-1], bounds[1:])):
            raise ValueError(
                f"Cloud deck boundaries must be strictly increasing; got {bounds}"
            )

    def number_densities_cm3(
        self, z_km: float | Sequence[float] | np.ndarray
    ) -> dict[str, float | np.ndarray]:
        """Compute modal particle number densities :math:`N_i(z)` in :math:`\\text{cm}^{-3}`.

        Parameters
        ----------
        z_km : float | Sequence[float] | np.ndarray
            Altitude(s) in kilometers.

        Returns
        -------
        dict[str, float | np.ndarray]
            Dictionary mapping mode names ('mode_1', 'mode_2', 'mode_3') to
            number densities in :math:`\\text{cm}^{-3}`. Matches input scalar or array shape.
        """
        is_scalar = np.isscalar(z_km)
        z = np.atleast_1d(np.asarray(z_km, dtype=np.float64))

        n1 = np.zeros_like(z)
        n2 = np.zeros_like(z)
        n3 = np.zeros_like(z)

        nom = self.nominal_densities

        # 1. Sub-cloud haze: 31.0 <= z < 47.5 km (Mode 1 tapering linearly from 47.5 km to 31.0 km)
        mask_sub = (z >= self.z_sub_cloud_bottom) & (z < self.z_lower_cloud_bottom)
        if np.any(mask_sub):
            z_sub = z[mask_sub]
            taper = (z_sub - self.z_sub_cloud_bottom) / (
                self.z_lower_cloud_bottom - self.z_sub_cloud_bottom
            )
            n1[mask_sub] = nom.sub_cloud_n1_top * taper

        # 2. Lower cloud deck: 47.5 <= z < 50.5 km (Modes 1, 2, and 3)
        mask_lower = (z >= self.z_lower_cloud_bottom) & (z < self.z_middle_cloud_bottom)
        if np.any(mask_lower):
            n1[mask_lower] = nom.lower_cloud_n1
            n2[mask_lower] = nom.lower_cloud_n2
            n3[mask_lower] = nom.lower_cloud_n3

        # 3. Middle cloud deck: 50.5 <= z < 57.0 km (Modes 1, 2, and 3)
        mask_mid = (z >= self.z_middle_cloud_bottom) & (z < self.z_upper_cloud_bottom)
        if np.any(mask_mid):
            n1[mask_mid] = nom.middle_cloud_n1
            n2[mask_mid] = nom.middle_cloud_n2
            n3[mask_mid] = nom.middle_cloud_n3

        # 4. Upper cloud deck: 57.0 <= z <= 70.0 km (Modes 1 and 2, Mode 3 = 0)
        mask_upper = (z >= self.z_upper_cloud_bottom) & (z <= self.z_upper_cloud_top)
        if np.any(mask_upper):
            n1[mask_upper] = nom.upper_cloud_n1
            n2[mask_upper] = nom.upper_cloud_n2

        # 5. Upper haze: 70.0 < z <= 90.0 km (Mode 1 with scale height decay, Modes 2 and 3 = 0)
        mask_haze = (z > self.z_upper_cloud_top) & (z <= self.z_upper_haze_top)
        if np.any(mask_haze):
            dz = z[mask_haze] - self.z_upper_cloud_top
            n1[mask_haze] = nom.upper_haze_n1_base * np.exp(-dz / nom.upper_haze_scale_height_km)

        # Altitudes z < 31.0 or z > 90.0 remain 0.0

        if is_scalar:
            return {
                "mode_1": float(n1[0]),
                "mode_2": float(n2[0]),
                "mode_3": float(n3[0]),
            }

        return {
            "mode_1": n1,
            "mode_2": n2,
            "mode_3": n3,
        }

    def layer_column_densities_cm2(
        self, layers: AtmosphericLayers
    ) -> dict[str, np.ndarray]:
        """Compute modal layer column number densities :math:`\\Delta N_{\\text{col}, i}` in :math:`\\text{cm}^{-2}`.

        Parameters
        ----------
        layers : AtmosphericLayers
            Discretized atmospheric layers (from T200, DECISIONS.md D061).

        Returns
        -------
        dict[str, np.ndarray]
            Dictionary mapping mode name to 1D array of column number densities
            in :math:`\\text{cm}^{-2}`, shape (layers.n_layers,).
        """
        z_mid = layers.z_mid_km
        dz_km = layers.delta_z_km

        densities_mid = self.number_densities_cm3(z_mid)
        dz_cm = dz_km * KM_TO_CM

        return {
            mode: densities_mid[mode] * dz_cm
            for mode in ("mode_1", "mode_2", "mode_3")
        }
