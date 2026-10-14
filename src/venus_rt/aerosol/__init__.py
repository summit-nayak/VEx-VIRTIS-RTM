"""Venus cloud and aerosol optical properties package (T260, DECISIONS.md D068).

Micro-Step T260.2a:
  - ModalSizeDistribution: Log-Normal droplet size distributions with exact analytic moments.
  - AerosolLayerProperties: Discretized layer aerosol optical properties container.
  - AerosolLookupTable: Precomputed modal optical lookup table adapter.
  - VenusCloudStratification: 5-region vertical cloud deck stratification and column mapping.
"""

from __future__ import annotations

from venus_rt.aerosol.data_models import (
    AerosolLayerProperties,
    AerosolLookupTable,
    ModalSizeDistribution,
)
from venus_rt.aerosol.stratification import (
    CloudDeckNominalDensities,
    VenusCloudStratification,
    Z_LOWER_CLOUD_BOTTOM_KM,
    Z_MIDDLE_CLOUD_BOTTOM_KM,
    Z_SUB_CLOUD_BOTTOM_KM,
    Z_UPPER_CLOUD_BOTTOM_KM,
    Z_UPPER_CLOUD_TOP_KM,
    Z_UPPER_HAZE_TOP_KM,
)

__all__ = [
    "AerosolLayerProperties",
    "AerosolLookupTable",
    "CloudDeckNominalDensities",
    "ModalSizeDistribution",
    "VenusCloudStratification",
    "Z_LOWER_CLOUD_BOTTOM_KM",
    "Z_MIDDLE_CLOUD_BOTTOM_KM",
    "Z_SUB_CLOUD_BOTTOM_KM",
    "Z_UPPER_CLOUD_BOTTOM_KM",
    "Z_UPPER_CLOUD_TOP_KM",
    "Z_UPPER_HAZE_TOP_KM",
]
