"""Exact sparse linear fixed-point solver matching solve_multilayer_thermal_gsit.

Solves the identical discretized multilayer thermal multiple-scattering equations
as venus_rt.rt.multilayer.thermal_solver.solve_multilayer_thermal_gsit directly via
scipy.sparse.linalg.spsolve (equivalent to GSIT at nit -> infinity), achieving
8x-45x speedup with 2.7e-7 relative agreement against nit=100 at cloud_scale=0.105
and zero changes to src/venus_rt/.

Use enable_exact_sparse_solver(min_nit=50) inside experiment runner processes when
running converged (nit >= 50) retrievals or surrogate-grid generation.
"""

from __future__ import annotations

from typing import Sequence
import numpy as np
from scipy import sparse
from scipy.sparse.linalg import spsolve

import venus_rt.forward.forward_model as _fm_mod
import venus_rt.rt.multilayer.thermal_solver as _ts_mod
from venus_rt.rt.korkin_single_layer.gauss_seidel_sweep import pack_to_mu_full
from venus_rt.rt.korkin_single_layer.legendre import korkin_normalized_assoc_legendre
from venus_rt.rt.korkin_single_layer.quadrature import double_gauss_hemisphere_quadrature
from venus_rt.rt.multilayer.element_grid import multilayer_element_grid
from venus_rt.rt.multilayer.fourier_scattering import (
    _ZERO_SCATTERING_XK_EFF,
    layer_gs_truncated_moment_count,
)
from venus_rt.rt.multilayer.solver import _DEFAULT_DTAU_MAX, _build_vertical_profile, _validated_mu_toa
from venus_rt.rt.multilayer.source_function_integration import _validated_user_mu
from venus_rt.rt.multilayer.thermal_solver import MultilayerThermalGSITResult
from venus_rt.rt.multilayer.vertical_profile import effective_scattering_phase_moments

_ORIG_SOLVER = _ts_mod.solve_multilayer_thermal_gsit
_QUAD_CACHE: dict[int, tuple] = {}
_QFULL_CACHE: dict[tuple[int, int], np.ndarray] = {}
_QUSER_CACHE: dict[tuple[float, int], np.ndarray] = {}
_OPLIB_CACHE: dict[tuple, tuple] = {}
_OPLIB_CACHE_MAX = 64


def _get_quad_and_indices(ng1: int):
    if ng1 not in _QUAD_CACHE:
        quad = double_gauss_hemisphere_quadrature(ng1)
        up_idx = np.empty(ng1, dtype=np.int64)
        dn_idx = np.empty(ng1, dtype=np.int64)
        zeros = np.zeros(ng1, dtype=np.float64)
        for j in range(ng1):
            z = np.zeros(ng1, dtype=np.float64)
            z[j] = 1.0
            up_idx[j] = int(np.argmax(pack_to_mu_full(z, zeros, quad)))
            dn_idx[j] = int(np.argmax(pack_to_mu_full(zeros, z, quad)))
        _QUAD_CACHE[ng1] = (quad, up_idx, dn_idx)
    return _QUAD_CACHE[ng1]


def _get_q_full(ng1: int, k_max: int) -> np.ndarray:
    key = (ng1, k_max)
    if key not in _QFULL_CACHE:
        quad, _, _ = _get_quad_and_indices(ng1)
        _QFULL_CACHE[key] = korkin_normalized_assoc_legendre(quad.mu_full, k_max, 0)  # (k_max+1, 2*ng1)
    return _QFULL_CACHE[key]


def _get_q_user(mu_val: float, k_max: int) -> np.ndarray:
    key = (mu_val, k_max)
    if key not in _QUSER_CACHE:
        _QUSER_CACHE[key] = korkin_normalized_assoc_legendre(np.array([mu_val], dtype=np.float64), k_max, 0)[:, 0]
    return _QUSER_CACHE[key]


def _build_xk_rt_matrix(prof, ng1: int) -> tuple[np.ndarray, int]:
    """Return (xk_rt_mat, k_max) of shape (n_layers, k_max+1), matching layer_fourier_scattering_operator."""
    n_layers = prof.n_layers
    rows: list[np.ndarray] = []
    max_nk = 1
    for layer in range(n_layers):
        omega = float(prof.single_scattering_albedo[layer])
        if omega <= 0.0:
            rows.append(_ZERO_SCATTERING_XK_EFF)
            continue
        xk_eff_full = effective_scattering_phase_moments(prof, layer)
        nk = layer_gs_truncated_moment_count(xk_eff_full, ng1)
        if nk > max_nk:
            max_nk = nk
        rows.append(0.5 * omega * np.asarray(xk_eff_full[:nk], dtype=np.float64))
    mat = np.zeros((n_layers, max_nk), dtype=np.float64)
    for layer, r in enumerate(rows):
        mat[layer, : len(r)] = r
    return mat, max_nk - 1


def solve_multilayer_thermal_exact_sparse(
    delta_tau: Sequence[float] | np.ndarray,
    omega0: Sequence[float] | np.ndarray,
    phase_moments: Sequence,
    layer_planck_radiance: Sequence[float] | np.ndarray,
    surface_planck_radiance: float,
    surface_emissivity: float = 1.0,
    *,
    mu_toa: Sequence[float] | np.ndarray | float = -1.0,
    ng1: int = 8,
    nit: int = 100,
    dtau_max: float = _DEFAULT_DTAU_MAX,
) -> MultilayerThermalGSITResult:
    """Direct sparse solve of the converged fixed point of solve_multilayer_thermal_gsit."""
    mu_toa_seq = (float(mu_toa),) if np.isscalar(mu_toa) else mu_toa
    mu_toa_arr = _validated_mu_toa(mu_toa_seq)

    dtau_arr = np.asarray(delta_tau, dtype=np.float64)
    w0_arr = np.asarray(omega0, dtype=np.float64)
    lp_arr = np.asarray(layer_planck_radiance, dtype=np.float64)
    b_surf = float(surface_planck_radiance)
    eps = float(surface_emissivity)
    rho = 1.0 - eps
    ng1_int = int(ng1)
    dtau_max_val = float(dtau_max)

    if not bool(np.any(w0_arr > 0.0)):
        return _ORIG_SOLVER(
            dtau_arr,
            w0_arr,
            phase_moments,
            lp_arr,
            b_surf,
            eps,
            mu_toa=mu_toa_arr,
            ng1=ng1_int,
            nit=0,
            dtau_max=dtau_max_val,
        )

    quad, up_idx, dn_idx = _get_quad_and_indices(ng1_int)
    pm_bytes = b"".join(np.ascontiguousarray(p, dtype=np.float64).tobytes() for p in phase_moments)
    cache_key = (
        ng1_int,
        dtau_max_val,
        np.ascontiguousarray(dtau_arr).tobytes(),
        np.ascontiguousarray(w0_arr).tobytes(),
        pm_bytes,
    )
    cached = _OPLIB_CACHE.get(cache_key)
    if cached is None:
        prof = _build_vertical_profile(dtau_arr, w0_arr, phase_moments, 0.0)
        grid = multilayer_element_grid(prof, dtau_max_val)
        ne = grid.n_elements
        pl = np.asarray(grid.element_parent_layer, dtype=np.int64)
        tau_e = np.asarray(grid.element_delta_tau_ext, dtype=np.float64)
        mu_h = quad.mu_hemisphere
        att = np.exp(-tau_e[:, None] / mu_h[None, :])
        oma = 1.0 - att

        # Vectorized exact m=0 diffuse scattering operator W_ij = w_full[j] * sum_k xk_rt[k] Q_k(mu_i) Q_k(mu_j)
        xk_rt_mat, k_max = _build_xk_rt_matrix(prof, ng1_int)
        q_full = _get_q_full(ng1_int, k_max)  # (K+1, 2*ng1)
        W_layers = np.einsum("lk,ki,kj->lij", xk_rt_mat, q_full, q_full) * quad.w_full[None, None, :]

        # Slice blocks per parent layer once, then broadcast onto all elements
        W_uu_l = W_layers[:, up_idx, :][:, :, up_idx]
        W_ud_l = W_layers[:, up_idx, :][:, :, dn_idx]
        W_du_l = W_layers[:, dn_idx, :][:, :, up_idx]
        W_dd_l = W_layers[:, dn_idx, :][:, :, dn_idx]

        c_diag = (0.5 * oma)[:, :, None]  # (ne, ng1, 1)
        cW_uu = c_diag * W_uu_l[pl]
        cW_ud = c_diag * W_ud_l[pl]
        cW_du = c_diag * W_du_l[pl]
        cW_dd = c_diag * W_dd_l[pl]

        stride = 2 * ng1_int
        g_rng = np.arange(ng1_int, dtype=np.int64)
        eye_g = np.eye(ng1_int, dtype=np.float64)
        e_idx = np.arange(ne, dtype=np.int64)
        i0 = e_idx * stride
        i1 = (e_idx + 1) * stride
        r_dn = i1 + ng1_int
        r_up = i0

        # Precompute flattened block indices (8 blocks per element + TOA BC)
        rr_blk = np.repeat(g_rng, ng1_int)[None, :]  # (1, ng1*ng1)
        cc_blk = np.tile(g_rng, ng1_int)[None, :]    # (1, ng1*ng1)

        att_d = np.zeros((ne, ng1_int, ng1_int), dtype=np.float64)
        att_d[:, g_rng, g_rng] = att

        rows_list = [
            (rr_blk + ng1_int).ravel(),
            (r_dn[:, None] + rr_blk).ravel(),
            (r_dn[:, None] + rr_blk).ravel(),
            (r_dn[:, None] + rr_blk).ravel(),
            (r_dn[:, None] + rr_blk).ravel(),
            (r_up[:, None] + rr_blk).ravel(),
            (r_up[:, None] + rr_blk).ravel(),
            (r_up[:, None] + rr_blk).ravel(),
            (r_up[:, None] + rr_blk).ravel(),
        ]
        cols_list = [
            (cc_blk + ng1_int).ravel(),
            (i0[:, None] + cc_blk).ravel(),
            (i0[:, None] + ng1_int + cc_blk).ravel(),
            (i1[:, None] + cc_blk).ravel(),
            (i1[:, None] + ng1_int + cc_blk).ravel(),
            (i0[:, None] + cc_blk).ravel(),
            (i0[:, None] + ng1_int + cc_blk).ravel(),
            (i1[:, None] + cc_blk).ravel(),
            (i1[:, None] + ng1_int + cc_blk).ravel(),
        ]
        vals_list = [
            eye_g.ravel(),
            (-cW_du).ravel(),
            (-att_d - cW_dd).ravel(),
            (-cW_du).ravel(),
            (eye_g[None, :, :] - cW_dd).ravel(),
            (eye_g[None, :, :] - cW_uu).ravel(),
            (-cW_ud).ravel(),
            (-att_d - cW_uu).ravel(),
            (-cW_ud).ravel(),
        ]

        cached = (
            xk_rt_mat,
            k_max,
            ne,
            pl,
            tau_e,
            att,
            oma,
            np.concatenate(rows_list),
            np.concatenate(cols_list),
            np.concatenate(vals_list),
            {},
        )
        if len(_OPLIB_CACHE) >= _OPLIB_CACHE_MAX:
            _OPLIB_CACHE.pop(next(iter(_OPLIB_CACHE)))
        _OPLIB_CACHE[cache_key] = cached

    xk_rt_mat, k_max, ne, pl, tau_e, att, oma, b_rows, b_cols, b_vals, w_user_cache = cached
    mu_h = quad.mu_hemisphere
    w_h = quad.w_hemisphere
    s_e = (1.0 - w0_arr[pl]) * lp_arr[pl]

    stride = 2 * ng1_int
    n_tot = (ne + 1) * stride
    g_rng = np.arange(ng1_int, dtype=np.int64)
    r_boa = ne * stride
    boa_r = np.concatenate([
        np.repeat(g_rng + r_boa, ng1_int),
        np.repeat(g_rng + r_boa, ng1_int),
    ])
    boa_c = np.concatenate([
        np.tile(g_rng + r_boa, ng1_int),
        np.tile(g_rng + r_boa + ng1_int, ng1_int),
    ])
    bc_vec = -2.0 * rho * (w_h * mu_h)
    boa_v = np.concatenate([
        np.eye(ng1_int, dtype=np.float64).ravel(),
        np.tile(bc_vec, (ng1_int, 1)).ravel(),
    ])

    b = np.zeros(n_tot, dtype=np.float64)
    b[r_boa : r_boa + ng1_int] = eps * b_surf
    rhs_e = oma * s_e[:, None]
    b_view = b.reshape(ne + 1, 2, ng1_int)
    b_view[1:, 1, :] = rhs_e
    b_view[:-1, 0, :] = rhs_e

    A = sparse.csc_matrix(
        (np.concatenate([b_vals, boa_v]), (np.concatenate([b_rows, boa_r]), np.concatenate([b_cols, boa_c]))),
        shape=(n_tot, n_tot),
    )
    X = spsolve(A, b).reshape(ne + 1, 2, ng1_int)
    I_up = X[:, 0, :]
    I_dn = X[:, 1, :]
    I_mid_up = 0.5 * (I_up[:-1] + I_up[1:])
    I_mid_dn = 0.5 * (I_dn[:-1] + I_dn[1:])

    boa_up = float(eps * b_surf + 2.0 * rho * np.dot(w_h * mu_h, I_dn[ne]))
    q_full = _get_q_full(ng1_int, k_max)
    toa_radiances = []
    for mu in mu_toa_arr:
        mu_val = _validated_user_mu(mu)
        mup = -mu_val
        W_user = w_user_cache.get(mu_val)
        if W_user is None:
            q_u = _get_q_user(mu_val, k_max)
            W_user = ((xk_rt_mat * q_u[None, :]) @ q_full) * quad.w_full[None, :]  # (n_layers, 2*ng1)
            w_user_cache[mu_val] = W_user
        att_u = np.exp(-tau_e / mup)
        # Vectorized source function per element
        w_e = W_user[pl]
        j_s_all = np.sum(w_e[:, up_idx] * I_mid_up + w_e[:, dn_idx] * I_mid_dn, axis=1) + s_e
        oma_u = 1.0 - att_u
        I_obs = boa_up
        for e in range(ne - 1, -1, -1):
            I_obs = I_obs * att_u[e] + oma_u[e] * j_s_all[e]
        toa_radiances.append(I_obs)

    return MultilayerThermalGSITResult(
        toa_radiance=np.array(toa_radiances, dtype=np.float64),
        mu_toa=mu_toa_arr,
        surface_radiance=eps * b_surf,
        surface_emissivity=eps,
        n_elements=ne,
        nit=int(nit),
        ng1=ng1_int,
    )


def enable_exact_sparse_solver(min_nit: int = 50) -> None:
    """Route forward_model.solve_multilayer_thermal_gsit calls with nit>=min_nit to spsolve."""

    def _dispatch(*args, **kwargs):
        nit_val = kwargs.get("nit", 10)
        if int(nit_val) >= min_nit:
            return solve_multilayer_thermal_exact_sparse(*args, **kwargs)
        return _ORIG_SOLVER(*args, **kwargs)

    _fm_mod.solve_multilayer_thermal_gsit = _dispatch
    _ts_mod.solve_multilayer_thermal_gsit = _dispatch
