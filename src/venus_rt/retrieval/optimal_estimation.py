"""Bayesian Optimal Estimation and Levenberg-Marquardt solver (Rodgers 2000)."""

from typing import Any
import numpy as np

from venus_rt.retrieval.data_models import (
    RetrievalConfig,
    RetrievalResult,
    RetrievalState,
)
from venus_rt.retrieval.jacobian import compute_finite_difference_jacobian


def solve_optimal_estimation(
    wrapper: Any,
    y_obs: np.ndarray,
    config: RetrievalConfig | None = None,
) -> RetrievalResult:
    """Perform non-linear Bayesian optimal estimation retrieval with Levenberg-Marquardt damping.

    Parameters
    ----------
    wrapper : Any
        Forward model evaluator implementing evaluate(state: RetrievalState) -> np.ndarray.
    y_obs : np.ndarray
        Observed spectral radiance vector of shape (M,).
    config : RetrievalConfig, optional
        Inversion configuration, priors, and convergence tolerances. If None, uses defaults.

    Returns
    -------
    RetrievalResult
        Complete posterior state estimate, covariance matrix, averaging kernels, and diagnostics.
    """
    if config is None:
        config = RetrievalConfig()

    y_meas = np.asarray(y_obs, dtype=np.float64)
    m_dim = len(y_meas)

    # 1. Build prior and measurement error covariance matrices
    S_a = config.build_prior_covariance()
    S_a_inv = np.linalg.inv(S_a)

    S_eps = config.build_measurement_covariance(y_meas)
    diag_eps = np.diag(S_eps)
    S_eps_inv = np.diag(1.0 / diag_eps)

    # 2. Initialize state
    state = config.prior_state
    x = state.as_array()
    x_a = config.prior_state.as_array()

    gamma = float(config.initial_gamma)
    converged = False
    chi2_history: list[float] = []

    # Evaluate initial state
    K, y_curr = compute_finite_difference_jacobian(wrapper, state)
    r = y_meas - y_curr
    dx_a = x - x_a
    chi2 = float(r.T @ S_eps_inv @ r + dx_a.T @ S_a_inv @ dx_a)
    initial_cost = chi2
    chi2_history.append(chi2)

    iterations_run = 0

    for iteration in range(config.max_iterations):
        iterations_run += 1

        # Recompute Jacobian at current accepted state if needed
        if iteration > 0:
            K, y_curr = compute_finite_difference_jacobian(wrapper, state, y_current=y_curr)
            r = y_meas - y_curr
            dx_a = x - x_a
            chi2 = float(r.T @ S_eps_inv @ r + dx_a.T @ S_a_inv @ dx_a)

        # 3. Form Bayesian Gauss-Newton Hessian and gradient
        # H = K^T S_eps^-1 K + S_a^-1
        H = K.T @ S_eps_inv @ K + S_a_inv
        g = K.T @ S_eps_inv @ r - S_a_inv @ dx_a

        # Damping matrix D (diagonal of H)
        D = np.diag(np.diag(H))

        # 4. Levenberg-Marquardt step
        H_lm = H + gamma * D
        delta_x = np.linalg.solve(H_lm, g)

        # Trial state with physical boundary guards
        x_trial = x + delta_x
        x_trial[0] = np.clip(x_trial[0], 0.05, 1.0)
        x_trial[1] = np.clip(x_trial[1], -3.0, 3.0)

        state_trial = RetrievalState.from_array(x_trial)
        y_trial = np.asarray(wrapper.evaluate(state_trial), dtype=np.float64)

        r_trial = y_meas - y_trial
        dx_a_trial = x_trial - x_a
        chi2_trial = float(r_trial.T @ S_eps_inv @ r_trial + dx_a_trial.T @ S_a_inv @ dx_a_trial)

        # 5. Step acceptance test
        if chi2_trial < chi2:
            # Accepted step: decrease damping
            cost_drop = chi2 - chi2_trial
            rel_cost_drop = cost_drop / max(chi2, 1e-12)

            # Compute posterior covariance at current Gauss-Newton Hessian
            S_hat = np.linalg.inv(H)
            step_size_norm = float(delta_x.T @ H @ delta_x)

            x = x_trial
            state = state_trial
            y_curr = y_trial
            chi2 = chi2_trial
            chi2_history.append(chi2)

            gamma = max(gamma / 2.0, 1e-4)

            # Convergence test: Rodgers Eq. 5.33
            if step_size_norm < config.convergence_step_tol or rel_cost_drop < config.convergence_cost_tol:
                converged = True
                break
        else:
            # Rejected step: increase damping and try again
            gamma = min(gamma * 4.0, 1e6)
            if gamma >= 1e6:
                break

    # 6. Final Bayesian posterior metrics
    K_final, y_final = compute_finite_difference_jacobian(wrapper, state, y_current=y_curr)
    H_final = K_final.T @ S_eps_inv @ K_final + S_a_inv
    S_hat = np.linalg.inv(H_final)
    G = S_hat @ K_final.T @ S_eps_inv
    A = G @ K_final
    dofs = float(np.trace(A))

    residuals = y_meas - y_final

    return RetrievalResult(
        retrieved_state=state,
        posterior_covariance=S_hat,
        gain_matrix=G,
        averaging_kernel=A,
        dofs=dofs,
        initial_cost=initial_cost,
        final_cost=chi2,
        iterations_run=iterations_run,
        converged=converged,
        modeled_radiance=y_final,
        residuals=residuals,
        chi2_history=chi2_history,
    )
