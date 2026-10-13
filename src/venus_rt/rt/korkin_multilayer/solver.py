"""Alias wrapper: re-exports the multilayer GSIT solver from
``venus_rt.rt.multilayer.solver`` (T250, DECISIONS.md D066).

All production logic lives there; this module exists solely so that the
project can import from either of:

    from venus_rt.rt.multilayer.solver import solve_multilayer_gsit
    from venus_rt.rt.korkin_multilayer.solver import solve_multilayer_gsit
"""
from venus_rt.rt.multilayer.solver import (  # noqa: F401
    MultilayerGSITConfig,
    MultilayerGSITResult,
    solve_multilayer_gsit,
)

__all__ = [
    "MultilayerGSITConfig",
    "MultilayerGSITResult",
    "solve_multilayer_gsit",
]
