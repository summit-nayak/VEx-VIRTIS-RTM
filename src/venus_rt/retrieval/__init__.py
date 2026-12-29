"""Optimal Estimation Retrieval Module for Venus-RT.

Provides forward model wrapping, numerical Jacobian computation,
and Rodgers (2000) Bayesian Optimal Estimation with Levenberg-Marquardt damping
for nightside spectral window retrievals.
"""

from venus_rt.retrieval.data_models import (
    RetrievalConfig,
    RetrievalResult,
    RetrievalState,
)
from venus_rt.retrieval.forward_wrapper import (
    ScaledAerosolModel,
    VIRTISForwardModelWrapper,
    WindowBandDefinition,
    WINDOW_CONFIGS,
)
from venus_rt.retrieval.jacobian import (
    compute_finite_difference_jacobian,
)
from venus_rt.retrieval.optimal_estimation import (
    solve_optimal_estimation,
)

__all__ = [
    "RetrievalConfig",
    "RetrievalResult",
    "RetrievalState",
    "ScaledAerosolModel",
    "VIRTISForwardModelWrapper",
    "WindowBandDefinition",
    "WINDOW_CONFIGS",
    "compute_finite_difference_jacobian",
    "solve_optimal_estimation",
]
