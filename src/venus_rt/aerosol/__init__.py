"""Venus cloud and aerosol optical properties package (T260, DECISIONS.md D068).

Micro-Step T260.2a:
  - ModalSizeDistribution: Log-Normal droplet size distributions with exact analytic moments.
  - AerosolLayerProperties: Discretized layer aerosol optical properties container.
  - AerosolLookupTable: Precomputed modal optical lookup table adapter.
  - VenusCloudStratification: 5-region vertical cloud deck stratification and column mapping.

Micro-Step T260.2b:
  - SulfuricAcidRefractiveIndex: Complex refractive index interpolator (Palmer & Williams 1975).
  - ModalOpticalProperties: Integrated polydisperse modal optical properties.
  - bhmie_single_particle: Single-particle Bohren-Huffman Mie algorithm.
  - compute_modal_optical_properties: Modal polydisperse size-integrated Mie scattering engine.

Micro-Step T260.2c:
  - generate_aerosol_lookup_table: Offline lookup table generator (.npz).
  - VenusAerosolModel: Runtime coupled aerosol model producing layer optical properties.
"""

from __future__ import annotations

from venus_rt.aerosol.data_models import (
    AerosolLayerProperties,
    AerosolLookupTable,
    ModalSizeDistribution,
)
from venus_rt.aerosol.mie import (
    ModalOpticalProperties,
    bhmie_single_particle,
    compute_modal_optical_properties,
)
from venus_rt.aerosol.model import (
    VenusAerosolModel,
)
from venus_rt.aerosol.refractive_index import (
    SulfuricAcidRefractiveIndex,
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
from venus_rt.aerosol.table_generator import (
    generate_aerosol_lookup_table,
)

__all__ = [
    "AerosolLayerProperties",
    "AerosolLookupTable",
    "CloudDeckNominalDensities",
    "ModalOpticalProperties",
    "ModalSizeDistribution",
    "SulfuricAcidRefractiveIndex",
    "VenusAerosolModel",
    "VenusCloudStratification",
    "Z_LOWER_CLOUD_BOTTOM_KM",
    "Z_MIDDLE_CLOUD_BOTTOM_KM",
    "Z_SUB_CLOUD_BOTTOM_KM",
    "Z_UPPER_CLOUD_BOTTOM_KM",
    "Z_UPPER_CLOUD_TOP_KM",
    "Z_UPPER_HAZE_TOP_KM",
    "bhmie_single_particle",
    "compute_modal_optical_properties",
    "generate_aerosol_lookup_table",
]
