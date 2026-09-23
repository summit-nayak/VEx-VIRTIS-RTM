"""Exact SI defining constants used by the thermal-source physics (T120,
DECISIONS.md D051, THERMAL_RT_SPEC.md §11).

Since the 2019 redefinition of the SI base units, the Planck constant,
the speed of light in vacuum and the Boltzmann constant are EXACT by
definition (SI Brochure, 9th edition, BIPM 2019, Table 1). The values
below are those defining numbers written out in full -- they are not
rounded textbook values and must not be replaced by rounded ones.

Only the double-precision rounding of these exact decimal numbers
(inherent to IEEE-754 floats, ~1e-16 relative) separates the values
used at runtime from the exact definitions. The independent
high-precision oracle (`venus_rt.validation.planck_oracle`) carries its
OWN copies of these same decimal strings and never imports this module.

This module holds constants only -- no Planck function, no radiative
transfer. Derived quantities (e.g. `h*c/k_B`) are formed where they are
used, so their derivation stays visible.
"""

from __future__ import annotations

__all__ = [
    "PLANCK_CONSTANT_J_S",
    "SPEED_OF_LIGHT_M_PER_S",
    "BOLTZMANN_CONSTANT_J_PER_K",
]

# h, exact since 2019-05-20 (SI defining constant), J s.
PLANCK_CONSTANT_J_S: float = 6.62607015e-34

# c, exact since 1983 (SI defining constant), m s^-1.
SPEED_OF_LIGHT_M_PER_S: float = 299792458.0

# k_B, exact since 2019-05-20 (SI defining constant), J K^-1.
BOLTZMANN_CONSTANT_J_PER_K: float = 1.380649e-23
