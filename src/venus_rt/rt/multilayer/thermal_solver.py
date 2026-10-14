"""Multilayer Gauss-Seidel Iteration (GSIT) thermal emission multiple-scattering solver.

Implements full inhomogeneous thermal multiple scattering in vertically stratified
planetary atmospheres (T270, DECISIONS.md D070).

This solver generalizes the multiple-scattering iteration to accept and integrate:
1. Isotropic Planck layer blackbody emission: S_e = (1 - omega_{0, e}) * B_nu(T_e)
2. Surface thermal boundary emission: I_BOA = epsilon_surf * B_nu(T_surf)
3. Lambertian surface reflection: rho_surf = 1 - epsilon_surf
4. Azimuthally symmetric (m=0) multiple-scattering Fourier mode (nm=1)
5. Physical diffuse warm-start ensuring rapid convergence through optically thick cloud decks.

Coordinate conventions:
    tau = 0          TOA
    tau = tau_total  BOA (surface)
    mu < 0           ascending / upward-propagating (TOA-observed)
    mu > 0           descending / downward-propagating (BOA-observed)
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Sequence
import numpy as np

from venus_rt.rt.korkin_single_layer.gauss_seidel_sweep import (
    apply_diffuse_scattering_operator,
    pack_to_mu_full,
    unpack_from_mu_full,
)
from venus_rt.rt.korkin_single_layer.quadrature import double_gauss_hemisphere_quadrature
from venus_rt.rt.multilayer.element_grid import multilayer_element_grid
from venus_rt.rt.multilayer.fourier_scattering import multilayer_fourier_operator_library
from venus_rt.rt.multilayer.solver import (
    _MU_DOMAIN_ATOL,
    _DEFAULT_DTAU_MAX,
    _build_vertical_profile,
    _validated_mu_toa,
)
from venus_rt.rt.multilayer.source_function_integration import (
    _validated_user_mu,
    multilayer_user_direction_scattering_rows_by_layer,
)


@dataclass(frozen=True)
class MultilayerThermalGSITResult:
    """Output intensities and diagnostics from multilayer thermal GSIT solve.

    Attributes
    ----------
    toa_radiance : np.ndarray, shape (n_mu_toa,)
        Total emergent spectral radiance at TOA in physical units
        [W m^-2 sr^-1 (cm^-1)^-1] along mu_toa directions.
    mu_toa : np.ndarray, shape (n_mu_toa,)
        Observation direction cosines (mu < 0) at TOA.
    surface_radiance : float
        Surface emitted Planck radiance epsilon_surf * B_surf [W m^-2 sr^-1 (cm^-1)^-1].
    surface_emissivity : float
        Surface emissivity epsilon_surf in [0.0, 1.0].
    n_elements : int
        Total number of element sub-layers in the discretized grid.
    nit : int
        Number of Gauss-Seidel multiple-scattering iteration sweeps.
    ng1 : int
        Gauss quadrature nodes per hemisphere.
    """

    toa_radiance: np.ndarray
    mu_toa: np.ndarray
    surface_radiance: float
    surface_emissivity: float
    n_elements: int
    nit: int
    ng1: int


def solve_multilayer_thermal_gsit(
    delta_tau: Sequence[float] | np.ndarray,
    omega0: Sequence[float] | np.ndarray,
    phase_moments: Sequence,
    layer_planck_radiance: Sequence[float] | np.ndarray,
    surface_planck_radiance: float,
    surface_emissivity: float = 1.0,
    *,
    mu_toa: Sequence[float] | np.ndarray | float = -1.0,
    ng1: int = 8,
    nit: int = 10,
    dtau_max: float = _DEFAULT_DTAU_MAX,
) -> MultilayerThermalGSITResult:
    """Solve thermal multiple scattering in a vertically inhomogeneous atmosphere.

    Parameters
    ----------
    delta_tau : sequence of float, length n_layers
        Per-layer total extinction optical depth (>= 0), ordered TOA -> BOA
        (index 0 at TOA, index n_layers-1 at surface).
    omega0 : sequence of float, length n_layers
        Per-layer single-scattering albedo in [0, 1], ordered TOA -> BOA.
    phase_moments : sequence of array_like, length n_layers
        Per-layer Level-C Legendre phase moments (x_0 = 1.0), ordered TOA -> BOA.
    layer_planck_radiance : sequence of float, length n_layers
        Per-layer midpoint Planck radiance B_nu(T_k) in W m^-2 sr^-1 (cm^-1)^-1,
        ordered TOA -> BOA.
    surface_planck_radiance : float
        Surface Planck radiance B_nu(T_surf) in W m^-2 sr^-1 (cm^-1)^-1.
    surface_emissivity : float, default 1.0
        Surface emissivity epsilon_surf in [0, 1]. Lambertian reflectivity is
        rho_surf = 1.0 - epsilon_surf.
    mu_toa : sequence of float or scalar float, default -1.0
        Ascending observation direction cosines at TOA, strictly in [-1, 0).
        -1.0 corresponds to nadir viewing.
    ng1 : int, default 8
        Double-Gauss quadrature nodes per hemisphere (total: 2*ng1).
    nit : int, default 10
        Number of Gauss-Seidel multiple-scattering iteration sweeps.
    dtau_max : float, default 0.01
        Maximum optical depth per element for sub-layer numerical splitting.

    Returns
    -------
    MultilayerThermalGSITResult
    """
    # ---- 1. Validate inputs ----
    if np.isscalar(mu_toa):
        mu_toa_seq = (float(mu_toa),)
    else:
        mu_toa_seq = mu_toa
    mu_toa_arr = _validated_mu_toa(mu_toa_seq)

    delta_tau_arr = np.asarray(delta_tau, dtype=np.float64)
    if delta_tau_arr.ndim != 1 or delta_tau_arr.size < 1:
        raise ValueError(f"delta_tau must be a non-empty 1D array, got shape {delta_tau_arr.shape}")
    if np.any(delta_tau_arr < 0.0) or not np.all(np.isfinite(delta_tau_arr)):
        raise ValueError("delta_tau values must be finite and >= 0")

    n_layers = int(delta_tau_arr.size)

    omega0_arr = np.asarray(omega0, dtype=np.float64)
    if omega0_arr.shape != delta_tau_arr.shape:
        raise ValueError(
            f"omega0 shape {omega0_arr.shape} must match delta_tau shape {delta_tau_arr.shape}"
        )
    if np.any(omega0_arr < 0.0) or np.any(omega0_arr > 1.0) or not np.all(np.isfinite(omega0_arr)):
        raise ValueError("omega0 values must be finite and in [0, 1]")

    if len(phase_moments) != n_layers:
        raise ValueError(
            f"phase_moments length ({len(phase_moments)}) must match n_layers ({n_layers})"
        )

    layer_planck_arr = np.asarray(layer_planck_radiance, dtype=np.float64)
    if layer_planck_arr.shape != delta_tau_arr.shape:
        raise ValueError(
            f"layer_planck_radiance shape {layer_planck_arr.shape} must match delta_tau shape {delta_tau_arr.shape}"
        )
    if np.any(layer_planck_arr < 0.0) or not np.all(np.isfinite(layer_planck_arr)):
        raise ValueError("layer_planck_radiance values must be finite and >= 0")

    b_surf = float(surface_planck_radiance)
    if b_surf < 0.0 or not np.isfinite(b_surf):
        raise ValueError(f"surface_planck_radiance must be finite and >= 0, got {b_surf}")

    eps_surf = float(surface_emissivity)
    if not (0.0 <= eps_surf <= 1.0) or not np.isfinite(eps_surf):
        raise ValueError(f"surface_emissivity must be in [0, 1], got {eps_surf}")
    rho_surf = 1.0 - eps_surf

    ng1_int = int(ng1)
    if ng1_int < 1:
        raise ValueError(f"ng1 must be positive integer, got {ng1}")

    nit_int = int(nit)
    if nit_int < 0:
        raise ValueError(f"nit must be non-negative integer, got {nit}")

    dtau_max_val = float(dtau_max)
    if dtau_max_val <= 0.0 or not np.isfinite(dtau_max_val):
        raise ValueError(f"dtau_max must be positive float, got {dtau_max}")

    # ---- 2. Build physical profile and numerical grid ----
    profile = _build_vertical_profile(delta_tau_arr, omega0_arr, phase_moments, rho_surf)
    grid = multilayer_element_grid(profile, dtau_max_val)
    quadrature = double_gauss_hemisphere_quadrature(ng1_int)
    # Azimuthal symmetry (m=0 only): nm=1
    operator_library = multilayer_fourier_operator_library(grid, quadrature, nm=1)

    n_elements = grid.n_elements
    mu_h = quadrature.mu_hemisphere
    w_h = quadrature.w_hemisphere

    # ---- 3. Precompute element thermal sources ----
    # S_e = (1 - omega_{0, e}) * B_e
    s_therm_e = np.empty(n_elements, dtype=np.float64)
    w0_e = np.empty(n_elements, dtype=np.float64)
    g_e = np.empty(n_elements, dtype=np.float64)
    for e in range(n_elements):
        parent_k = int(grid.element_parent_layer[e])
        b_k = layer_planck_arr[parent_k]
        w0_k = omega0_arr[parent_k]
        w0_e[e] = w0_k
        pm_k = phase_moments[parent_k]
        g_e[e] = float(pm_k[1] / 3.0) if len(pm_k) > 1 else 0.0
        s_therm_e[e] = (1.0 - w0_k) * b_k

    has_scattering = bool(np.any(omega0_arr > 0.0))

    # ---- 4. Setup Gauss-Seidel state arrays (n_elements + 1, ng1) ----
    I_down = np.zeros((n_elements + 1, ng1_int), dtype=np.float64)
    I_up = np.zeros((n_elements + 1, ng1_int), dtype=np.float64)

    if not has_scattering:
        # Pure absorption mode: exact formal Beer-Lambert solution seed
        I_down[0, :] = 0.0
        for e in range(n_elements):
            dtau = float(grid.element_delta_tau_ext[e])
            att = np.exp(-dtau / mu_h)
            I_down[e + 1, :] = I_down[e, :] * att + (1.0 - att) * s_therm_e[e]

        diffuse_boa_refl = 2.0 * rho_surf * np.sum(w_h * mu_h * I_down[n_elements, :])
        I_up[n_elements, :] = eps_surf * b_surf + diffuse_boa_refl

        for e in range(n_elements - 1, -1, -1):
            dtau = float(grid.element_delta_tau_ext[e])
            att = np.exp(-dtau / mu_h)
            I_up[e, :] = I_up[e + 1, :] * att + (1.0 - att) * s_therm_e[e]
    else:
        # Multiple-scattering mode: diffuse warm start
        tau_e = grid.element_delta_tau_ext
        tau_star_e = (1.0 - w0_e * g_e) * tau_e
        tau_star_cum = np.zeros(n_elements + 1, dtype=np.float64)
        tau_star_cum[1:] = np.cumsum(tau_star_e)
        tau_star_total = tau_star_cum[-1]

        k_diff_e = np.sqrt(3.0 * np.maximum(0.0, 1.0 - w0_e) * np.maximum(0.0, 1.0 - w0_e * g_e))
        diff_od_from_boa = np.zeros(n_elements + 1, dtype=np.float64)
        for e in range(n_elements - 1, -1, -1):
            diff_od_from_boa[e] = diff_od_from_boa[e + 1] + k_diff_e[e] * tau_e[e]

        denom = 1.0 + 0.75 * tau_star_total
        t_diff_boundary = np.exp(-diff_od_from_boa) * (1.0 + 0.75 * tau_star_cum) / denom

        for i in range(n_elements + 1):
            diff_rad = eps_surf * b_surf * t_diff_boundary[i]
            parent = int(grid.element_parent_layer[min(i, n_elements - 1)])
            therm_rad = s_therm_e[min(i, n_elements - 1)]
            I_up[i, :] = diff_rad + therm_rad
            if i > 0 and denom > 1.0:
                r_down = (0.75 * tau_star_cum[i]) / (1.0 + 0.75 * tau_star_cum[i])
                I_down[i, :] = diff_rad * r_down + therm_rad

    # ---- 5. Gauss-Seidel sweeps (m = 0) ----
    if has_scattering and nit_int > 0:
        for _ in range(nit_int):
            # Downward sweep (TOA -> BOA)
            I_down[0, :] = 0.0
            for e in range(n_elements):
                dtau = float(grid.element_delta_tau_ext[e])
                att = np.exp(-dtau / mu_h)
                operator = operator_library.operator_for_element(e, m=0)
                W = operator.W

                vec_a = pack_to_mu_full(I_up[e, :], I_down[e, :], quadrature)
                J_a_dn = unpack_from_mu_full(apply_diffuse_scattering_operator(W, vec_a), quadrature)[1]

                vec_b = pack_to_mu_full(I_up[e + 1, :], I_down[e + 1, :], quadrature)
                J_b_dn = unpack_from_mu_full(apply_diffuse_scattering_operator(W, vec_b), quadrature)[1]

                J_bar_dn = 0.5 * (J_a_dn + J_b_dn) + s_therm_e[e]
                I_down[e + 1, :] = I_down[e, :] * att + (1.0 - att) * J_bar_dn

            # BOA Lambertian boundary
            diffuse_boa_refl = 2.0 * rho_surf * np.sum(w_h * mu_h * I_down[n_elements, :])
            I_up[n_elements, :] = eps_surf * b_surf + diffuse_boa_refl

            # Upward sweep (BOA -> TOA)
            for e in range(n_elements - 1, -1, -1):
                dtau = float(grid.element_delta_tau_ext[e])
                att = np.exp(-dtau / mu_h)
                operator = operator_library.operator_for_element(e, m=0)
                W = operator.W

                vec_a = pack_to_mu_full(I_up[e, :], I_down[e, :], quadrature)
                J_a_up = unpack_from_mu_full(apply_diffuse_scattering_operator(W, vec_a), quadrature)[0]

                vec_b = pack_to_mu_full(I_up[e + 1, :], I_down[e + 1, :], quadrature)
                J_b_up = unpack_from_mu_full(apply_diffuse_scattering_operator(W, vec_b), quadrature)[0]

                J_bar_up = 0.5 * (J_a_up + J_b_up) + s_therm_e[e]
                I_up[e, :] = I_up[e + 1, :] * att + (1.0 - att) * J_bar_up

    # ---- 6. Source Function Integration (SFI) to observer direction(s) ----
    I_mid_up = 0.5 * (I_up[:-1, :] + I_up[1:, :])
    I_mid_down = 0.5 * (I_down[:-1, :] + I_down[1:, :])

    boa_upward_flux = eps_surf * b_surf + 2.0 * rho_surf * np.sum(w_h * mu_h * I_down[n_elements, :])

    toa_radiances = []
    for mu in mu_toa_arr:
        mu_val = _validated_user_mu(mu)
        mup = -mu_val  # positive cosine along upward line of sight

        # Build user-direction scattering matrix row per physical layer
        W_user_rows = multilayer_user_direction_scattering_rows_by_layer(
            operator_library, m=0, mu=mu_val
        )

        # Midpoint diffuse source function + internal thermal emission
        J_mid = np.empty(n_elements, dtype=np.float64)
        for e in range(n_elements):
            parent_k = int(grid.element_parent_layer[e])
            vec_mid = pack_to_mu_full(I_mid_up[e, :], I_mid_down[e, :], quadrature)
            J_scat = float(W_user_rows[parent_k] @ vec_mid)
            J_mid[e] = J_scat + s_therm_e[e]

        # Integrate from BOA upward to TOA
        I_obs = float(boa_upward_flux)
        for e in range(n_elements - 1, -1, -1):
            dtau = float(grid.element_delta_tau_ext[e])
            att = np.exp(-dtau / mup)
            I_obs = I_obs * att + (1.0 - att) * J_mid[e]

        toa_radiances.append(I_obs)

    return MultilayerThermalGSITResult(
        toa_radiance=np.array(toa_radiances, dtype=np.float64),
        mu_toa=mu_toa_arr,
        surface_radiance=eps_surf * b_surf,
        surface_emissivity=eps_surf,
        n_elements=n_elements,
        nit=nit_int,
        ng1=ng1_int,
    )
