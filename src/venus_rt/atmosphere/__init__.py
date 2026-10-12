"""Venus Atmospheric Interface (T200, DECISIONS.md D061).

Provides authoritative vertical atmospheric profiling, hydrostatic layer
discretization, trace gas composition scenarios, and seamless integration
with the T120 Planck blackbody thermal solver for Venus radiative transfer.
"""

from __future__ import annotations

from venus_rt.atmosphere.builder import (
    FROZEN_VIRA_1985_SHA256,
    build_venus_atmosphere,
    interpolate_vira_profile,
    load_vira_1985_table,
    venus_gravity,
)
from venus_rt.atmosphere.composition import (
    MOLAR_MASS_KG_PER_MOL,
    TraceGasScenario,
)
from venus_rt.atmosphere.data_models import (
    AtmosphericLayers,
    AtmosphericLevels,
    VenusAtmosphere,
)

__all__ = [
    "AtmosphericLevels",
    "AtmosphericLayers",
    "VenusAtmosphere",
    "TraceGasScenario",
    "MOLAR_MASS_KG_PER_MOL",
    "FROZEN_VIRA_1985_SHA256",
    "load_vira_1985_table",
    "interpolate_vira_profile",
    "venus_gravity",
    "build_venus_atmosphere",
]
