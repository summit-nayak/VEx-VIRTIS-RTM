"""High-level Multilayer Gauss-Seidel Iteration (GSIT) multiple-scattering
solver for vertically inhomogeneous atmospheres (T250, DECISIONS.md D066).

This module provides the public entry point ``solve_multilayer_gsit``, which
accepts per-layer physical properties (extinction optical depths, single-
scattering albedos, phase-function moments), solar/surface geometry, and
solver controls, and returns emergent TOA and BOA intensities decomposed into
exact single-scattering and diffuse (2+) components.

**Memory contract (T250.2b requirement):**
The working Gauss-Seidel state is two arrays of shape ``(n_elements+1, ng1)``
-- O(nlr * ng1) -- updated **in-place** one sweep at a time.  No per-iteration
snapshot of the full field is ever retained (``return_field_history=False`` is
always passed to the T040H driver). Total memory footprint scales as
O(nlr * ng1), NOT as O(nlr * ng1 * nit).

Coordinate conventions (inherited from T030/T040, DECISIONS.md D011-D037):
    tau = 0       TOA, tau = tau_total   BOA, tau increasing downward
    mu < 0        ascending / upward-propagating (TOA-observed)
    mu > 0        descending / downward-propagating (BOA-observed)
    mu0 = cos(SZA) > 0   downward direct-beam direction cosine
    phi           relative azimuth angle (phi - phi0) in radians

Allowed modules (T250 spec):
    src/venus_rt/rt/multilayer/solver.py   -- this file
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Optional, Sequence

import numpy as np

from venus_rt.rt.korkin_single_layer.benchmark_adapter import (
    internal_intensity_to_unit_toa_flux,
)
from venus_rt.rt.korkin_single_layer.quadrature import double_gauss_hemisphere_quadrature
from venus_rt.rt.korkin_single_layer.scattering_geometry import mu0_from_solar_zenith_angle_deg
from venus_rt.rt.multilayer.benchmark_adapter import (
    i2plus_results_by_mu,
    reconstruct_2plus_value,
    solve_fourier_orders,
)
from venus_rt.rt.multilayer.element_grid import multilayer_element_grid
from venus_rt.rt.multilayer.fourier_scattering import multilayer_fourier_operator_library
from venus_rt.rt.multilayer.single_scattering import (
    multilayer_downward_single_scattering,
    multilayer_upward_single_scattering,
)
from venus_rt.rt.multilayer.vertical_profile import (
    LambertianSurface,
    PhaseMomentLibrary,
    lambertian_surface,
    phase_moment_library,
    vertical_profile,
)

__all__ = [
    "MultilayerGSITConfig",
    "MultilayerGSITResult",
    "solve_multilayer_gsit",
]

_MU_DOMAIN_ATOL = 1e-12
_DEFAULT_DTAU_MAX = 0.01


# ---------------------------------------------------------------------------
# Config
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class MultilayerGSITConfig:
    """Configuration for the multilayer GSIT multiple-scattering solver.

    Attributes
    ----------
    delta_tau : np.ndarray, shape (n_layers,)
        Per-layer total extinction optical depth (>= 0 for each layer).
    omega0 : np.ndarray, shape (n_layers,)
        Per-layer single-scattering albedo in [0, 1].
    phase_moments : tuple of np.ndarray
        Per-layer (2l+1)-scaled physical Legendre phase-function moments
        (level-C convention, x_0 = 1.0). Length n_layers; each entry is a
        1-D array of arbitrary length.
    sza_deg : float
        Solar Zenith Angle in degrees, [0, 90).
    surface_albedo : float
        Lambertian surface albedo rho in [0, 1].
    ng1 : int
        Gauss quadrature nodes per hemisphere (total: 2*ng1).
    nlr : int
        Total number of element sub-layers across all physical layers
        (approximate; actual count is determined by dtau_max splitting).
        Stored for documentation only -- the actual grid is controlled by
        dtau_max.
    nit : int
        Number of Gauss-Seidel iteration sweeps (>= 0).
    nm : int
        Number of retained azimuthal Fourier orders (m = 0 .. nm-1).
    dtau_max : float
        Maximum element optical thickness for the physical-to-element split
        (default 0.01).
    normalize_unit_flux : bool
        If True, output intensities are normalized by 1/(2*pi) to match unit
        incident solar flux (F_0 = 1). If False, returns internal I_0=2*pi
        units.
    """

    delta_tau: np.ndarray
    omega0: np.ndarray
    phase_moments: tuple  # tuple of np.ndarray, length n_layers
    sza_deg: float
    surface_albedo: float
    ng1: int
    nlr: int
    nit: int
    nm: int
    dtau_max: float
    normalize_unit_flux: bool

    @property
    def n_layers(self) -> int:
        return int(self.delta_tau.shape[0])


# ---------------------------------------------------------------------------
# Result
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class MultilayerGSITResult:
    """Output intensities and diagnostics from the multilayer GSIT solve.

    Attributes
    ----------
    toa_intensity : np.ndarray, shape (n_mu_toa, n_phi)
        Total emergent TOA intensity (exact single + 2+), ascending (mu < 0).
    boa_intensity : np.ndarray, shape (n_mu_boa, n_phi)
        Total transmitted BOA intensity (exact single + 2+), descending (mu > 0).
    mu_toa : np.ndarray, shape (n_mu_toa,)
        Ascending (mu < 0) observation direction cosines at TOA.
    mu_boa : np.ndarray, shape (n_mu_boa,)
        Descending (mu > 0) observation direction cosines at BOA.
    azimuth_deg : np.ndarray, shape (n_phi,)
        Relative azimuth angles in degrees (phi - phi0).
    i_single_toa : np.ndarray, shape (n_mu_toa, n_phi)
        Exact atmospheric single-scattering component at TOA.
    i_2plus_toa : np.ndarray, shape (n_mu_toa, n_phi)
        Diffuse (2nd-and-higher-order) component at TOA, including surface
        direct reflection (for rho > 0) in the m=0 residual.
    i_single_boa : np.ndarray, shape (n_mu_boa, n_phi)
        Exact atmospheric single-scattering component at BOA.
    i_2plus_boa : np.ndarray, shape (n_mu_boa, n_phi)
        Diffuse component at BOA.
    config : MultilayerGSITConfig
        The frozen configuration used for the solve.
    n_elements : int
        Total number of element sub-layers in the discretized grid.
    """

    toa_intensity: np.ndarray
    boa_intensity: np.ndarray
    mu_toa: np.ndarray
    mu_boa: np.ndarray
    azimuth_deg: np.ndarray
    i_single_toa: np.ndarray
    i_2plus_toa: np.ndarray
    i_single_boa: np.ndarray
    i_2plus_boa: np.ndarray
    config: MultilayerGSITConfig
    n_elements: int

    @property
    def mu0(self) -> float:
        """Direct solar beam direction cosine mu0 = cos(SZA)."""
        return float(np.cos(np.radians(self.config.sza_deg)))

    @property
    def direct_transmission(self) -> float:
        """Total column direct solar beam transmittance, exp(-tau_total / mu0)."""
        tau_total = float(np.sum(self.config.delta_tau))
        return float(np.exp(-tau_total / self.mu0))


# ---------------------------------------------------------------------------
# Input validation helpers
# ---------------------------------------------------------------------------


def _validated_mu_toa(mu_toa) -> np.ndarray:
    arr = np.asarray(mu_toa, dtype=float)
    if arr.ndim != 1 or arr.size < 1:
        raise ValueError(f"mu_toa must be a non-empty 1-D sequence, got shape {arr.shape}")
    if not np.all(np.isfinite(arr)):
        raise ValueError("mu_toa must contain only finite values")
    if not np.all((arr < 0.0) & (arr >= -1.0 - _MU_DOMAIN_ATOL)):
        raise ValueError(f"mu_toa direction cosines must be in [-1, 0), got {arr}")
    return arr


def _validated_mu_boa(mu_boa) -> np.ndarray:
    arr = np.asarray(mu_boa, dtype=float)
    if arr.ndim != 1 or arr.size < 1:
        raise ValueError(f"mu_boa must be a non-empty 1-D sequence, got shape {arr.shape}")
    if not np.all(np.isfinite(arr)):
        raise ValueError("mu_boa must contain only finite values")
    if not np.all((arr > 0.0) & (arr <= 1.0 + _MU_DOMAIN_ATOL)):
        raise ValueError(f"mu_boa direction cosines must be in (0, 1], got {arr}")
    return arr


def _validated_azimuth_deg(azimuth_deg) -> np.ndarray:
    arr = np.asarray(azimuth_deg, dtype=float)
    if arr.ndim != 1 or arr.size < 1:
        raise ValueError(f"azimuth_deg must be a non-empty 1-D sequence, got shape {arr.shape}")
    if not np.all(np.isfinite(arr)):
        raise ValueError("azimuth_deg must contain only finite values")
    return arr


def _build_vertical_profile(
    delta_tau: np.ndarray,
    omega0: np.ndarray,
    phase_moments_per_layer: Sequence,
    surface_albedo: float,
):
    """Build a ``VerticalProfile`` from raw per-layer arrays.

    Uses a pure scattering decomposition:
        delta_tau_rayleigh_scat = omega0 * delta_tau  (all scattering lumped here)
        delta_tau_aerosol_scat  = 0
        delta_tau_aerosol_abs   = 0
        delta_tau_gas_abs       = (1 - omega0) * delta_tau

    This is internally equivalent to the full mixed-species profile used by
    the T040B benchmark adapter while keeping the solver strictly physics-
    agnostic (T250 D066).

    A dummy descending altitude grid is synthesised (n_layers+1 levels,
    uniform 1-km spacing from n_layers km down to 0 km) since ``vertical_
    profile`` requires strictly decreasing altitudes -- the RT solve is
    entirely altitude-agnostic.
    """
    n_layers = delta_tau.shape[0]

    # Validate per-layer moment arrays and build a per-layer PhaseMomentLibrary
    moments_list = []
    for k, raw in enumerate(phase_moments_per_layer):
        arr = np.asarray(raw, dtype=float)
        if arr.ndim != 1 or arr.size < 1:
            raise ValueError(f"phase_moments[{k}] must be a non-empty 1-D array, got shape {arr.shape}")
        if not np.all(np.isfinite(arr)):
            raise ValueError(f"phase_moments[{k}] must contain only finite values")
        if not np.isclose(arr[0], 1.0, atol=1e-5):
            raise ValueError(
                f"phase_moments[{k}][0] must be 1.0 (normalized), got {arr[0]}"
            )
        moments_list.append(arr)

    # Build one PhaseMomentLibrary entry per unique moment array; deduplicate
    # by identity to avoid unnecessary copies (typical usage: shared moments
    # across all layers).
    table_entries = []
    layer_idx = np.zeros(n_layers, dtype=np.int64)
    _id_to_table = {}
    for k, arr in enumerate(moments_list):
        obj_id = id(arr)
        # Use object id for deduplication; fall back to value equality for
        # copied arrays (e.g. the sanity test may produce distinct objects).
        matched = False
        for existing_id, tidx in _id_to_table.items():
            if existing_id == obj_id or (
                table_entries[tidx].shape == arr.shape
                and np.array_equal(table_entries[tidx], arr)
            ):
                layer_idx[k] = tidx
                matched = True
                break
        if not matched:
            tidx = len(table_entries)
            table_entries.append(arr)
            _id_to_table[obj_id] = tidx
            layer_idx[k] = tidx

    pml = phase_moment_library(table_entries, layer_idx)

    # Dummy altitude grid: n_layers km (TOA) down to 0 km (BOA), 1 km spacing
    altitude_km = np.linspace(float(n_layers), 0.0, n_layers + 1)

    # Optical depth decomposition: lump all scattering into rayleigh_scat,
    # all absorption into gas_abs.
    delta_tau_scat = omega0 * delta_tau
    delta_tau_abs = (1.0 - omega0) * delta_tau

    return vertical_profile(
        altitude_km=altitude_km,
        delta_tau_rayleigh_scat=delta_tau_scat,
        delta_tau_aerosol_scat=np.zeros(n_layers),
        delta_tau_aerosol_abs=np.zeros(n_layers),
        delta_tau_gas_abs=delta_tau_abs,
        rayleigh_phase_moments=pml,
        aerosol_phase_moments=None,
        surface=lambertian_surface(surface_albedo),
        metadata={"source": "solve_multilayer_gsit"},
    )


# ---------------------------------------------------------------------------
# Main solver entry point
# ---------------------------------------------------------------------------


def solve_multilayer_gsit(
    delta_tau: Sequence | np.ndarray,
    omega0: Sequence | np.ndarray,
    phase_moments: Sequence,
    sza_deg: float,
    *,
    mu_toa: Sequence | np.ndarray = (-0.2, -0.3, -0.4, -0.5, -0.6, -0.7, -0.8, -0.9),
    mu_boa: Sequence | np.ndarray = (0.2, 0.3, 0.4, 0.5, 0.6, 0.7, 0.8, 0.9),
    azimuth_deg: Sequence | np.ndarray = (0.0, 45.0, 90.0, 135.0, 180.0),
    surface_albedo: float = 0.0,
    ng1: int = 8,
    nit: int = 10,
    nm: int | None = None,
    dtau_max: float = _DEFAULT_DTAU_MAX,
    normalize_unit_flux: bool = True,
) -> MultilayerGSITResult:
    """Solve multiple scattering in a vertically inhomogeneous atmosphere.

    Implements the Gauss-Seidel Iteration (GSIT) method (Korkin et al.,
    2022 CPC) generalised to N coupled physical layers.

    Memory footprint: O(n_elements * ng1) -- the GS working arrays are two
    matrices of shape (n_elements+1, ng1), updated **in-place** one sweep at
    a time. No per-iteration snapshots are retained (``return_field_history``
    is always False).

    Parameters
    ----------
    delta_tau : sequence of float, length n_layers
        Per-layer total extinction optical depth (>= 0).
    omega0 : sequence of float, length n_layers
        Per-layer single-scattering albedo in [0, 1].
    phase_moments : sequence of array_like, length n_layers
        Per-layer (2l+1)-scaled Legendre phase-function moments.  Each entry
        is a 1-D sequence; entry[0] must be 1.0 (normalized convention).
        Entries may be shared across layers.
    sza_deg : float
        Solar Zenith Angle in degrees [0, 90).
    mu_toa : sequence of float, optional
        Ascending (mu < 0) observation direction cosines at TOA.
    mu_boa : sequence of float, optional
        Descending (mu > 0) observation direction cosines at BOA.
    azimuth_deg : sequence of float, optional
        Relative azimuth angles (phi - phi0) in degrees.
    surface_albedo : float, default 0.0
        Lambertian surface albedo rho in [0, 1].
    ng1 : int, default 8
        Gauss quadrature nodes per hemisphere.
    nit : int, default 10
        Number of Gauss-Seidel sweeps.
    nm : int or None, default None
        Number of azimuthal Fourier orders.  If None, defaults to
        ``min(max_phase_moment_length, 2*ng1)``.
    dtau_max : float, default 0.01
        Maximum element optical thickness for layer splitting.
    normalize_unit_flux : bool, default True
        If True, normalize output by 1/(2*pi) to match unit incident flux.

    Returns
    -------
    MultilayerGSITResult
    """
    # ---- validate inputs ----
    mu_toa_arr = _validated_mu_toa(mu_toa)
    mu_boa_arr = _validated_mu_boa(mu_boa)
    azimuth_deg_arr = _validated_azimuth_deg(azimuth_deg)

    delta_tau_arr = np.asarray(delta_tau, dtype=float)
    if delta_tau_arr.ndim != 1 or delta_tau_arr.size < 1:
        raise ValueError(f"delta_tau must be a non-empty 1-D sequence, got shape {delta_tau_arr.shape}")
    if not np.all(np.isfinite(delta_tau_arr)):
        raise ValueError("delta_tau must contain only finite values")
    if np.any(delta_tau_arr < 0.0):
        raise ValueError("delta_tau values must be >= 0")

    omega0_arr = np.asarray(omega0, dtype=float)
    if omega0_arr.shape != delta_tau_arr.shape:
        raise ValueError(
            f"omega0 must have the same length as delta_tau ({delta_tau_arr.size}), "
            f"got {omega0_arr.shape}"
        )
    if not np.all(np.isfinite(omega0_arr)):
        raise ValueError("omega0 must contain only finite values")
    if not np.all((omega0_arr >= 0.0) & (omega0_arr <= 1.0)):
        raise ValueError("omega0 values must be in [0, 1]")

    n_layers = int(delta_tau_arr.size)

    if len(phase_moments) != n_layers:
        raise ValueError(
            f"phase_moments must have length n_layers={n_layers}, got {len(phase_moments)}"
        )

    # Validate sza_deg
    sza_val = float(sza_deg)
    if not np.isfinite(sza_val) or not (0.0 <= sza_val < 90.0):
        raise ValueError(f"sza_deg must be in [0, 90), got {sza_val}")

    # Validate surface_albedo
    albedo_val = float(surface_albedo)
    if not np.isfinite(albedo_val) or not (0.0 <= albedo_val <= 1.0):
        raise ValueError(f"surface_albedo must be in [0, 1], got {albedo_val}")

    if not isinstance(ng1, (int, np.integer)) or ng1 < 1:
        raise ValueError(f"ng1 must be a positive integer, got {ng1!r}")
    ng1_int = int(ng1)

    if not isinstance(nit, (int, np.integer)) or nit < 0:
        raise ValueError(f"nit must be a non-negative integer, got {nit!r}")
    nit_int = int(nit)

    dtau_max_val = float(dtau_max)
    if not np.isfinite(dtau_max_val) or dtau_max_val <= 0.0:
        raise ValueError(f"dtau_max must be a positive finite float, got {dtau_max_val}")

    # Determine nm
    max_moment_len = max(len(np.asarray(pm, dtype=float)) for pm in phase_moments)
    if nm is None:
        nm_int = min(max_moment_len, 2 * ng1_int)
    else:
        if not isinstance(nm, (int, np.integer)) or nm < 1:
            raise ValueError(f"nm must be a positive integer, got {nm!r}")
        nm_int = int(nm)

    # ---- build config ----
    moments_normalized = tuple(np.asarray(pm, dtype=float) for pm in phase_moments)
    config = MultilayerGSITConfig(
        delta_tau=delta_tau_arr,
        omega0=omega0_arr,
        phase_moments=moments_normalized,
        sza_deg=sza_val,
        surface_albedo=albedo_val,
        ng1=ng1_int,
        nlr=0,  # placeholder; actual count determined by dtau_max
        nit=nit_int,
        nm=nm_int,
        dtau_max=dtau_max_val,
        normalize_unit_flux=normalize_unit_flux,
    )

    # ---- build physical model ----
    profile = _build_vertical_profile(delta_tau_arr, omega0_arr, moments_normalized, albedo_val)
    grid = multilayer_element_grid(profile, dtau_max_val)
    quadrature = double_gauss_hemisphere_quadrature(ng1_int)
    operator_library = multilayer_fourier_operator_library(grid, quadrature, nm=nm_int)
    mu0 = mu0_from_solar_zenith_angle_deg(sza_val)

    n_elements = grid.n_elements

    # ---- Gauss-Seidel solve for all Fourier orders ----
    # Memory: only the FINAL (I_down, I_up) state is retained per Fourier
    # order -- no field history is stored.  gs_results is a dict of
    # MultilayerGaussSeidelIterationResult objects, each storing only the
    # final state arrays plus scalar diagnostics.
    gs_results = solve_fourier_orders(operator_library, mu0, nm_int, nit_int)

    # ---- collect all unique mu values for SFI ----
    all_mu_set = sorted({float(m) for m in np.concatenate((mu_toa_arr, mu_boa_arr))})

    # i2plus_cache: dict[float mu -> list of MultilayerSourceIntegrationResult,
    #                    length nm]
    # Each result stores boundary_intensity shape (n_elements+1,) -- one
    # array per Fourier order, per mu.
    i2plus_cache = i2plus_results_by_mu(operator_library, mu0, gs_results, all_mu_set)

    # ---- TOA boundary index and BOA boundary index ----
    # TOA = element boundary 0 (physical level 0)
    # BOA = element boundary n_elements (physical level n_layers)
    toa_idx = grid.element_boundary_index_for_physical_level(0)
    boa_idx = grid.element_boundary_index_for_physical_level(profile.n_layers)

    n_mu_toa = len(mu_toa_arr)
    n_mu_boa = len(mu_boa_arr)
    n_phi = len(azimuth_deg_arr)
    phi_rad_arr = np.radians(azimuth_deg_arr)

    # ---- assemble TOA output ----
    # Single-scattering: atmosphere-only (NOT total_first_order), batch over
    # all mu_toa at once.  Use broadcasting mu_toa[:, None] x phi[None, :]
    # so the result has shape (n_boundaries, n_mu_toa, n_phi).
    ss_toa_result = multilayer_upward_single_scattering(
        grid,
        mu_toa_arr[:, np.newaxis],  # (n_mu_toa, 1) broadcasts with phi (1, n_phi)
        mu0,
        phi_rad_arr[np.newaxis, :],  # (1, n_phi)
    )
    # shape: (n_elements+1, n_mu_toa, n_phi) -> extract TOA level
    single_toa_batch = ss_toa_result.atmospheric_boundary_intensity[toa_idx, :, :]  # (n_mu_toa, n_phi)

    i_single_toa = np.empty((n_mu_toa, n_phi), dtype=float)
    i_2plus_toa = np.empty((n_mu_toa, n_phi), dtype=float)
    toa_intensity = np.empty((n_mu_toa, n_phi), dtype=float)

    for i, mu in enumerate(mu_toa_arr):
        mu_key = float(mu)
        i2plus_list = i2plus_cache[mu_key]
        for j, phi in enumerate(phi_rad_arr):
            i_ss = float(single_toa_batch[i, j])
            i2_m = np.array(
                [res.boundary_intensity[toa_idx] for res in i2plus_list], dtype=float
            )
            i_2p = reconstruct_2plus_value(i2_m, float(phi))
            i_tot = i_ss + i_2p
            if normalize_unit_flux:
                i_ss = internal_intensity_to_unit_toa_flux(i_ss)
                i_2p = internal_intensity_to_unit_toa_flux(i_2p)
                i_tot = internal_intensity_to_unit_toa_flux(i_tot)
            i_single_toa[i, j] = i_ss
            i_2plus_toa[i, j] = i_2p
            toa_intensity[i, j] = i_tot

    # ---- assemble BOA output ----
    ss_boa_result = multilayer_downward_single_scattering(
        grid,
        mu_boa_arr[:, np.newaxis],  # (n_mu_boa, 1) broadcasts with phi (1, n_phi)
        mu0,
        phi_rad_arr[np.newaxis, :],  # (1, n_phi)
    )
    single_boa_batch = ss_boa_result.boundary_intensity[boa_idx, :, :]  # (n_mu_boa, n_phi)

    i_single_boa = np.empty((n_mu_boa, n_phi), dtype=float)
    i_2plus_boa = np.empty((n_mu_boa, n_phi), dtype=float)
    boa_intensity = np.empty((n_mu_boa, n_phi), dtype=float)

    for i, mu in enumerate(mu_boa_arr):
        mu_key = float(mu)
        i2plus_list = i2plus_cache[mu_key]
        for j, phi in enumerate(phi_rad_arr):
            i_ss = float(single_boa_batch[i, j])
            i2_m = np.array(
                [res.boundary_intensity[boa_idx] for res in i2plus_list], dtype=float
            )
            i_2p = reconstruct_2plus_value(i2_m, float(phi))
            i_tot = i_ss + i_2p
            if normalize_unit_flux:
                i_ss = internal_intensity_to_unit_toa_flux(i_ss)
                i_2p = internal_intensity_to_unit_toa_flux(i_2p)
                i_tot = internal_intensity_to_unit_toa_flux(i_tot)
            i_single_boa[i, j] = i_ss
            i_2plus_boa[i, j] = i_2p
            boa_intensity[i, j] = i_tot

    return MultilayerGSITResult(
        toa_intensity=toa_intensity,
        boa_intensity=boa_intensity,
        mu_toa=mu_toa_arr,
        mu_boa=mu_boa_arr,
        azimuth_deg=azimuth_deg_arr,
        i_single_toa=i_single_toa,
        i_2plus_toa=i_2plus_toa,
        i_single_boa=i_single_boa,
        i_2plus_boa=i_2plus_boa,
        config=config,
        n_elements=n_elements,
    )
