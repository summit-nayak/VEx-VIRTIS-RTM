"""Vertically inhomogeneous (multilayer) scalar radiative-transfer package
(T040, TASK_QUEUE.md, DECISIONS.md D038).

Provides:
- Multilayer multiple-scattering solar GSIT solver: ``solve_multilayer_gsit`` (T250)
- Multilayer multiple-scattering thermal GSIT solver: ``solve_multilayer_thermal_gsit`` (T270)
"""

from __future__ import annotations

from venus_rt.rt.multilayer.solver import (
    MultilayerGSITConfig,
    MultilayerGSITResult,
    solve_multilayer_gsit,
)
from venus_rt.rt.multilayer.thermal_solver import (
    MultilayerThermalGSITResult,
    solve_multilayer_thermal_gsit,
)

__all__ = [
    "MultilayerGSITConfig",
    "MultilayerGSITResult",
    "MultilayerThermalGSITResult",
    "solve_multilayer_gsit",
    "solve_multilayer_thermal_gsit",
]
