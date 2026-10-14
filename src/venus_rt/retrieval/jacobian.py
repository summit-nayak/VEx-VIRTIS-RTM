"""Finite-difference Jacobian calculation K = dy / dx for retrieval state vector."""

from typing import Any
import numpy as np

from venus_rt.retrieval.data_models import RetrievalState


def compute_finite_difference_jacobian(
    wrapper: Any,
    state: RetrievalState,
    y_current: np.ndarray | None = None,
    delta_emissivity: float = 0.01,
    delta_ln_cloud: float = 0.01,
    method: str = "forward",
) -> tuple[np.ndarray, np.ndarray]:
    """Compute weighting function / Jacobian matrix K = [dy/d_eps, dy/d_z].

    Parameters
    ----------
    wrapper : Any
        Forward model evaluator providing evaluate(state) -> np.ndarray of shape (M,).
    state : RetrievalState
        Base retrieval state x = [epsilon, ln(s_cloud)].
    y_current : np.ndarray, optional
        Pre-evaluated base measurement vector F(x). If None, evaluated on the fly.
    delta_emissivity : float, default 0.01
        Finite difference step size for surface emissivity.
    delta_ln_cloud : float, default 0.01
        Finite difference step size for ln(cloud optical depth scaling).
    method : {"forward", "central"}, default "forward"
        Finite difference scheme.

    Returns
    -------
    K : np.ndarray, shape (M, 2)
        Jacobian matrix K = [dF/d_eps, dF/d_z].
    y_base : np.ndarray, shape (M,)
        Base forward model measurement vector F(x).
    """
    if y_current is None:
        y_base = np.asarray(wrapper.evaluate(state), dtype=np.float64)
    else:
        y_base = np.asarray(y_current, dtype=np.float64)

    eps = state.emissivity
    z = state.ln_cloud_scale

    if method == "central":
        # Two-sided central differences
        s_eps_plus = RetrievalState(emissivity=eps + delta_emissivity, ln_cloud_scale=z)
        s_eps_minus = RetrievalState(emissivity=eps - delta_emissivity, ln_cloud_scale=z)
        y_eps_plus = np.asarray(wrapper.evaluate(s_eps_plus), dtype=np.float64)
        y_eps_minus = np.asarray(wrapper.evaluate(s_eps_minus), dtype=np.float64)
        d_eps = (y_eps_plus - y_eps_minus) / (2.0 * delta_emissivity)

        s_z_plus = RetrievalState(emissivity=eps, ln_cloud_scale=z + delta_ln_cloud)
        s_z_minus = RetrievalState(emissivity=eps, ln_cloud_scale=z - delta_ln_cloud)
        y_z_plus = np.asarray(wrapper.evaluate(s_z_plus), dtype=np.float64)
        y_z_minus = np.asarray(wrapper.evaluate(s_z_minus), dtype=np.float64)
        d_z = (y_z_plus - y_z_minus) / (2.0 * delta_ln_cloud)
    else:
        # One-sided forward differences
        s_eps = RetrievalState(emissivity=eps + delta_emissivity, ln_cloud_scale=z)
        y_eps = np.asarray(wrapper.evaluate(s_eps), dtype=np.float64)
        d_eps = (y_eps - y_base) / delta_emissivity

        s_z = RetrievalState(emissivity=eps, ln_cloud_scale=z + delta_ln_cloud)
        y_z = np.asarray(wrapper.evaluate(s_z), dtype=np.float64)
        d_z = (y_z - y_base) / delta_ln_cloud

    K = np.column_stack([d_eps, d_z])
    return K, y_base
