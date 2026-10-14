"""Closed-loop mathematical validation tests for Bayesian Optimal Estimation engine (T310.2a)."""

import numpy as np
import pytest

from venus_rt.retrieval.data_models import (
    RetrievalConfig,
    RetrievalResult,
    RetrievalState,
)
from venus_rt.retrieval.jacobian import compute_finite_difference_jacobian
from venus_rt.retrieval.optimal_estimation import solve_optimal_estimation


class MockLinearForwardWrapper:
    """Mock forward model wrapper: y_i = epsilon_surf * i + ln(s_cloud) for i = 1 ... M."""

    def __init__(self, num_channels: int = 6):
        self.num_channels = num_channels
        self.channel_indices = np.arange(1, num_channels + 1, dtype=np.float64)

    def evaluate(self, state: RetrievalState) -> np.ndarray:
        # y_i = eps * i + ln(s_cloud)
        return state.emissivity * self.channel_indices + state.ln_cloud_scale


def test_finite_difference_jacobian():
    """Verify finite-difference Jacobian matches analytical derivative exactly."""
    wrapper = MockLinearForwardWrapper(num_channels=6)
    state = RetrievalState(emissivity=0.8, ln_cloud_scale=0.1)

    # Analytical Jacobian:
    # dy_i / d_eps = i
    # dy_i / d_z = 1.0
    k_analytical = np.column_stack([np.arange(1, 7, dtype=np.float64), np.ones(6, dtype=np.float64)])

    # Forward difference
    k_fwd, y_fwd = compute_finite_difference_jacobian(wrapper, state, method="forward")
    assert np.allclose(k_fwd, k_analytical, atol=1e-6)
    assert np.allclose(y_fwd, wrapper.evaluate(state))

    # Central difference
    k_cen, y_cen = compute_finite_difference_jacobian(wrapper, state, method="central")
    assert np.allclose(k_cen, k_analytical, atol=1e-8)


def test_optimal_estimation_closed_loop_recovery():
    """Verify Levenberg-Marquardt solver recovers known true state from a bad prior."""
    wrapper = MockLinearForwardWrapper(num_channels=6)

    # True state: epsilon = 0.9, ln(s_cloud) = 0.2
    true_state = RetrievalState(emissivity=0.9, ln_cloud_scale=0.2)
    y_obs = wrapper.evaluate(true_state)

    # Bad prior: epsilon = 0.5, ln(s_cloud) = 0.0
    prior_state = RetrievalState(emissivity=0.5, ln_cloud_scale=0.0)

    # Broad prior so retrieval is driven by measurement data
    config = RetrievalConfig(
        prior_state=prior_state,
        prior_emissivity_std=1.0,
        prior_ln_cloud_std=2.0,
        ner_floor=1.0e-3,
        relative_radiometric_err=0.03,
        max_iterations=15,
        initial_gamma=1.0,
        convergence_step_tol=1e-4,
        convergence_cost_tol=1e-5,
    )

    result = solve_optimal_estimation(wrapper, y_obs, config)

    # Assert convergence
    assert result.converged is True
    assert result.iterations_run >= 1
    assert result.final_cost < result.initial_cost

    # Assert accurate state recovery
    assert np.isclose(result.retrieved_state.emissivity, 0.9, atol=1e-3)
    assert np.isclose(result.retrieved_state.ln_cloud_scale, 0.2, atol=1e-3)

    # Assert residuals are near zero
    assert np.allclose(result.residuals, 0.0, atol=1e-3)

    # Assert posterior properties
    assert result.posterior_covariance.shape == (2, 2)
    assert result.averaging_kernel.shape == (2, 2)
    assert result.gain_matrix.shape == (2, 6)
    # Degrees of freedom for signal should be close to 2 (both parameters well-constrained)
    assert 1.9 <= result.dofs <= 2.01


def test_optimal_estimation_physical_guards():
    """Verify that retrieval respects parameter boundaries."""
    wrapper = MockLinearForwardWrapper(num_channels=6)

    # Extreme unphysical observation attempting to push emissivity > 1.0
    y_obs = np.ones(6) * 100.0

    prior_state = RetrievalState(emissivity=0.85, ln_cloud_scale=0.0)
    config = RetrievalConfig(
        prior_state=prior_state,
        max_iterations=5,
    )

    result = solve_optimal_estimation(wrapper, y_obs, config)
    assert 0.05 <= result.retrieved_state.emissivity <= 1.0
    assert -3.0 <= result.retrieved_state.ln_cloud_scale <= 3.0
