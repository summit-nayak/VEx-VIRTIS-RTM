"""Single-Layer Korkin Gauss-Seidel Multiple-Scattering Solver (T240).

This module provides the high-level, public entry point for solving multiple
scattering in a single homogeneous atmospheric slab using the Gauss-Seidel
Iteration (GSIT) method (Korkin et al., 2022 CPC).

Coordinate convention (T030, DECISIONS.md D011-D037):
    tau = 0       TOA, tau = tau0    BOA, tau increasing downward
    mu < 0        ascending / upward-propagating / TOA-observed radiation
    mu > 0        descending / downward-propagating / BOA-observed radiation
    mu0 = cos(SZA) > 0   downward direct-beam propagation cosine
    phi           relative azimuth angle (phi - phi0) in radians / degrees
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Sequence

import numpy as np

from venus_rt.rt.korkin_single_layer.benchmark_adapter import (
    exact_single_scattering_full,
    i2plus_components_by_mu,
    internal_intensity_to_unit_toa_flux,
    reconstruct_2plus,
    solve_fourier_orders,
)
from venus_rt.rt.korkin_single_layer.optical_depth_grid import element_layer_grid
from venus_rt.rt.korkin_single_layer.phase_moment_scaling import (
    TOA_INCIDENT_FLUX_I0,
    apply_single_scattering_albedo_scaling,
)
from venus_rt.rt.korkin_single_layer.quadrature import double_gauss_hemisphere_quadrature

__all__ = [
    "SingleLayerGSITConfig",
    "SingleLayerGSITResult",
    "solve_single_layer_gsit",
]

_MU_DOMAIN_ATOL = 1e-12


@dataclass(frozen=True)
class SingleLayerGSITConfig:
    """Configuration parameters for single-layer GSIT multiple-scattering solver.

    Attributes
    ----------
    tau0 : float
        Total optical thickness of the atmospheric layer (tau0 > 0).
    omega0 : float
        Single-scattering albedo (0 <= omega0 <= 1).
    phase_moments : np.ndarray
        Legendre expansion moments x_k of the phase function,
        pre-scaled by (2k+1) where x_0 = 1.0 (shape: L+1,).
    sza_deg : float
        Solar Zenith Angle in degrees (0 <= sza_deg < 90).
    surface_albedo : float
        Bottom boundary Lambertian surface albedo rho in [0, 1].
    ng1 : int
        Gauss quadrature nodes per hemisphere (total nodes: 2*ng1).
    nlr : int
        Number of vertical element layers (dtau = tau0 / nlr).
    nit : int
        Number of Gauss-Seidel iteration sweeps.
    nm : int
        Number of retained azimuthal Fourier orders (m = 0 .. nm-1).
    normalize_unit_flux : bool
        If True, scales emergent intensities by 1 / (2*pi) to match
        the unit TOA incident flux convention (F_0 = 1).
        If False, returns intensities in internal units (I_0 = 2*pi).
    """

    tau0: float
    omega0: float
    phase_moments: np.ndarray
    sza_deg: float
    surface_albedo: float = 0.0
    ng1: int = 8
    nlr: int = 100
    nit: int = 10
    nm: int = 16
    normalize_unit_flux: bool = True

    def __post_init__(self) -> None:
        if isinstance(self.tau0, bool) or not isinstance(self.tau0, (int, float, np.integer, np.floating)):
            raise TypeError(f"tau0 must be a real number, got {self.tau0!r}")
        tau0_val = float(self.tau0)
        if not np.isfinite(tau0_val) or tau0_val <= 0.0:
            raise ValueError(f"tau0 must be finite and > 0, got {tau0_val}")
        object.__setattr__(self, "tau0", tau0_val)

        if isinstance(self.omega0, bool) or not isinstance(self.omega0, (int, float, np.integer, np.floating)):
            raise TypeError(f"omega0 must be a real number, got {self.omega0!r}")
        omega0_val = float(self.omega0)
        if not np.isfinite(omega0_val) or not (0.0 <= omega0_val <= 1.0):
            raise ValueError(f"omega0 must be in [0, 1], got {omega0_val}")
        object.__setattr__(self, "omega0", omega0_val)

        moments_arr = np.asarray(self.phase_moments, dtype=float)
        if moments_arr.ndim != 1 or len(moments_arr) < 1:
            raise ValueError(f"phase_moments must be a non-empty 1D array, got shape {moments_arr.shape}")
        if not np.all(np.isfinite(moments_arr)):
            raise ValueError("phase_moments must contain only finite numbers")
        if not np.isclose(moments_arr[0], 1.0, atol=1e-5):
            raise ValueError(f"phase_moments[0] must be 1.0 (unscaled moment), got {moments_arr[0]}")
        moments_arr.setflags(write=False)
        object.__setattr__(self, "phase_moments", moments_arr)

        if isinstance(self.sza_deg, bool) or not isinstance(self.sza_deg, (int, float, np.integer, np.floating)):
            raise TypeError(f"sza_deg must be a real number, got {self.sza_deg!r}")
        sza_val = float(self.sza_deg)
        if not np.isfinite(sza_val) or not (0.0 <= sza_val < 90.0):
            raise ValueError(f"sza_deg must be in [0, 90), got {sza_val}")
        object.__setattr__(self, "sza_deg", sza_val)

        if isinstance(self.surface_albedo, bool) or not isinstance(self.surface_albedo, (int, float, np.integer, np.floating)):
            raise TypeError(f"surface_albedo must be a real number, got {self.surface_albedo!r}")
        albedo_val = float(self.surface_albedo)
        if not np.isfinite(albedo_val) or not (0.0 <= albedo_val <= 1.0):
            raise ValueError(f"surface_albedo must be in [0, 1], got {albedo_val}")
        object.__setattr__(self, "surface_albedo", albedo_val)

        if not isinstance(self.ng1, (int, np.integer)) or self.ng1 < 1:
            raise ValueError(f"ng1 must be an integer >= 1, got {self.ng1!r}")
        object.__setattr__(self, "ng1", int(self.ng1))

        if not isinstance(self.nlr, (int, np.integer)) or self.nlr < 1:
            raise ValueError(f"nlr must be an integer >= 1, got {self.nlr!r}")
        object.__setattr__(self, "nlr", int(self.nlr))

        if not isinstance(self.nit, (int, np.integer)) or self.nit < 0:
            raise ValueError(f"nit must be an integer >= 0, got {self.nit!r}")
        object.__setattr__(self, "nit", int(self.nit))

        if not isinstance(self.nm, (int, np.integer)) or self.nm < 1:
            raise ValueError(f"nm must be an integer >= 1, got {self.nm!r}")
        object.__setattr__(self, "nm", int(self.nm))

        object.__setattr__(self, "normalize_unit_flux", bool(self.normalize_unit_flux))


@dataclass(frozen=True)
class SingleLayerGSITResult:
    """Output intensities and diagnostics from single-layer GSIT solve.

    Attributes
    ----------
    toa_intensity : np.ndarray
        Top-Of-Atmosphere emergent intensity I_TOA(mu, phi) [ascending, mu < 0],
        shape (n_mu_toa, n_phi).
    boa_intensity : np.ndarray
        Bottom-Of-Atmosphere transmitted intensity I_BOA(mu, phi) [descending, mu > 0],
        shape (n_mu_boa, n_phi).
    mu_toa : np.ndarray
        Ascending direction cosines (strictly negative, shape (n_mu_toa,)).
    mu_boa : np.ndarray
        Descending direction cosines (strictly positive, shape (n_mu_boa,)).
    azimuth_deg : np.ndarray
        Relative azimuth angles in degrees (phi - phi_0, shape (n_phi,)).
    i_single_toa : np.ndarray
        Exact unexpanded single-scattering component at TOA, shape (n_mu_toa, n_phi).
    i_2plus_toa : np.ndarray
        Reconstructed multiple-scattering residual at TOA, shape (n_mu_toa, n_phi).
    i_single_boa : np.ndarray
        Exact unexpanded single-scattering component at BOA, shape (n_mu_boa, n_phi).
    i_2plus_boa : np.ndarray
        Reconstructed multiple-scattering residual at BOA, shape (n_mu_boa, n_phi).
    config : SingleLayerGSITConfig
        The frozen configuration used for the solve.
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
    config: SingleLayerGSITConfig

    @property
    def mu0(self) -> float:
        """Direct solar beam direction cosine mu0 = cos(SZA)."""
        return float(np.cos(np.radians(self.config.sza_deg)))

    @property
    def direct_transmission(self) -> float:
        """Direct solar beam transmittance through the slab, exp(-tau0 / mu0)."""
        return float(np.exp(-self.config.tau0 / self.mu0))

    @property
    def direct_boa_flux(self) -> float:
        """Transmitted direct solar beam flux reaching BOA.

        Under normalize_unit_flux=True (F0 = 1), this is mu0 * exp(-tau0 / mu0).
        Under internal normalization (I0 = 2*pi), this is 2*pi * mu0 * exp(-tau0 / mu0).
        """
        f0 = 1.0 if self.config.normalize_unit_flux else TOA_INCIDENT_FLUX_I0
        return float(f0 * self.mu0 * np.exp(-self.config.tau0 / self.mu0))

    @property
    def incident_flux(self) -> float:
        """Incident solar flux at TOA, mu0 * F0."""
        f0 = 1.0 if self.config.normalize_unit_flux else TOA_INCIDENT_FLUX_I0
        return float(f0 * self.mu0)


def _validate_mu_toa(mu_toa: Sequence[float] | np.ndarray) -> np.ndarray:
    arr = np.asarray(mu_toa, dtype=float)
    if arr.ndim != 1 or len(arr) < 1:
        raise ValueError(f"mu_toa must be a non-empty 1D sequence, got shape {arr.shape}")
    if not np.all(np.isfinite(arr)):
        raise ValueError("mu_toa must contain only finite numbers")
    if not np.all((arr < 0.0) & (arr >= -1.0 - _MU_DOMAIN_ATOL)):
        raise ValueError(f"mu_toa direction cosines must be in [-1, 0), got {arr}")
    return arr


def _validate_mu_boa(mu_boa: Sequence[float] | np.ndarray) -> np.ndarray:
    arr = np.asarray(mu_boa, dtype=float)
    if arr.ndim != 1 or len(arr) < 1:
        raise ValueError(f"mu_boa must be a non-empty 1D sequence, got shape {arr.shape}")
    if not np.all(np.isfinite(arr)):
        raise ValueError("mu_boa must contain only finite numbers")
    if not np.all((arr > 0.0) & (arr <= 1.0 + _MU_DOMAIN_ATOL)):
        raise ValueError(f"mu_boa direction cosines must be in (0, 1], got {arr}")
    return arr


def _validate_azimuth_deg(azimuth_deg: Sequence[float] | np.ndarray) -> np.ndarray:
    arr = np.asarray(azimuth_deg, dtype=float)
    if arr.ndim != 1 or len(arr) < 1:
        raise ValueError(f"azimuth_deg must be a non-empty 1D sequence, got shape {arr.shape}")
    if not np.all(np.isfinite(arr)):
        raise ValueError("azimuth_deg must contain only finite numbers")
    return arr


def solve_single_layer_gsit(
    tau0: float,
    omega0: float,
    phase_moments: Sequence[float] | np.ndarray,
    sza_deg: float,
    *,
    mu_toa: Sequence[float] | np.ndarray = (-0.2, -0.3, -0.4, -0.5, -0.6, -0.7, -0.8, -0.9),
    mu_boa: Sequence[float] | np.ndarray = (0.2, 0.3, 0.4, 0.5, 0.6, 0.7, 0.8, 0.9),
    azimuth_deg: Sequence[float] | np.ndarray = (0.0, 45.0, 90.0, 135.0, 180.0),
    surface_albedo: float = 0.0,
    ng1: int = 8,
    nlr: int = 100,
    nit: int = 10,
    nm: int | None = None,
    normalize_unit_flux: bool = True,
) -> SingleLayerGSITResult:
    """Solve multiple scattering in a single homogeneous atmospheric slab using GSIT.

    Parameters
    ----------
    tau0 : float
        Total layer optical thickness (> 0).
    omega0 : float
        Single-scattering albedo (0 <= omega0 <= 1).
    phase_moments : Sequence[float] | np.ndarray
        (2k+1)-scaled Legendre moments x_k of the scattering phase function.
    sza_deg : float
        Solar Zenith Angle in degrees [0, 90).
    mu_toa : Sequence[float] | np.ndarray, optional
        Ascending direction cosines (mu < 0) for TOA observation.
    mu_boa : Sequence[float] | np.ndarray, optional
        Descending direction cosines (mu > 0) for BOA observation.
    azimuth_deg : Sequence[float] | np.ndarray, optional
        Relative azimuth angles (phi - phi_0) in degrees.
    surface_albedo : float, default=0.0
        Bottom boundary Lambertian reflectance rho in [0, 1].
    ng1 : int, default=8
        Gauss quadrature nodes per hemisphere (total 2*ng1 nodes).
    nlr : int, default=100
        Number of vertical element layers.
    nit : int, default=10
        Number of Gauss-Seidel iteration sweeps.
    nm : int | None, default=None
        Number of Fourier orders. If None, uses min(len(phase_moments), 2*ng1).
    normalize_unit_flux : bool, default=True
        If True, normalizes output by 1/(2*pi) to match unit incident flux (F_0 = 1).
        If False, returns intensities in internal units (I_0 = 2*pi).

    Returns
    -------
    SingleLayerGSITResult
        Complete container with emergent TOA and BOA intensities and components.
    """
    mu_toa_arr = _validate_mu_toa(mu_toa)
    mu_boa_arr = _validate_mu_boa(mu_boa)
    azimuth_deg_arr = _validate_azimuth_deg(azimuth_deg)

    moments_raw = np.asarray(phase_moments, dtype=float)
    if nm is None:
        nm_eff = min(len(moments_raw), 2 * int(ng1))
    else:
        nm_eff = int(nm)

    config = SingleLayerGSITConfig(
        tau0=tau0,
        omega0=omega0,
        phase_moments=moments_raw,
        sza_deg=sza_deg,
        surface_albedo=surface_albedo,
        ng1=ng1,
        nlr=nlr,
        nit=nit,
        nm=nm_eff,
        normalize_unit_flux=normalize_unit_flux,
    )

    quadrature = double_gauss_hemisphere_quadrature(config.ng1)
    grid = element_layer_grid(config.tau0, config.nlr)
    mu0 = float(np.cos(np.radians(config.sza_deg)))
    xk_rt = apply_single_scattering_albedo_scaling(config.phase_moments, config.omega0)

    # Solve Gauss-Seidel iteration across all Fourier orders m = 0 .. nm-1
    gs_results = solve_fourier_orders(
        quadrature,
        grid,
        mu0,
        xk_rt,
        config.surface_albedo,
        config.nm,
        config.nit,
    )

    # Compute Fourier multiple-scattering boundary components for all requested mu
    unique_mu = sorted({float(m) for m in np.concatenate((mu_toa_arr, mu_boa_arr))})
    i2plus_by_mu = i2plus_components_by_mu(
        quadrature,
        grid,
        mu0,
        xk_rt,
        config.surface_albedo,
        gs_results,
        unique_mu,
    )

    n_mu_toa = len(mu_toa_arr)
    n_mu_boa = len(mu_boa_arr)
    n_phi = len(azimuth_deg_arr)
    phi_rad_arr = np.radians(azimuth_deg_arr)

    i_single_toa = np.empty((n_mu_toa, n_phi), dtype=float)
    i_2plus_toa = np.empty((n_mu_toa, n_phi), dtype=float)
    toa_intensity = np.empty((n_mu_toa, n_phi), dtype=float)

    for i, mu in enumerate(mu_toa_arr):
        comps = i2plus_by_mu[float(mu)]
        for j, phi in enumerate(phi_rad_arr):
            i_ss = exact_single_scattering_full(mu, mu0, phi, config.tau0, xk_rt)
            i_2p = reconstruct_2plus(comps, phi)
            i_tot = i_ss + i_2p
            if config.normalize_unit_flux:
                i_ss = internal_intensity_to_unit_toa_flux(i_ss)
                i_2p = internal_intensity_to_unit_toa_flux(i_2p)
                i_tot = internal_intensity_to_unit_toa_flux(i_tot)
            i_single_toa[i, j] = i_ss
            i_2plus_toa[i, j] = i_2p
            toa_intensity[i, j] = i_tot

    i_single_boa = np.empty((n_mu_boa, n_phi), dtype=float)
    i_2plus_boa = np.empty((n_mu_boa, n_phi), dtype=float)
    boa_intensity = np.empty((n_mu_boa, n_phi), dtype=float)

    for i, mu in enumerate(mu_boa_arr):
        comps = i2plus_by_mu[float(mu)]
        for j, phi in enumerate(phi_rad_arr):
            i_ss = exact_single_scattering_full(mu, mu0, phi, config.tau0, xk_rt)
            i_2p = reconstruct_2plus(comps, phi)
            i_tot = i_ss + i_2p
            if config.normalize_unit_flux:
                i_ss = internal_intensity_to_unit_toa_flux(i_ss)
                i_2p = internal_intensity_to_unit_toa_flux(i_2p)
                i_tot = internal_intensity_to_unit_toa_flux(i_tot)
            i_single_boa[i, j] = i_ss
            i_2plus_boa[i, j] = i_2p
            boa_intensity[i, j] = i_tot

    return SingleLayerGSITResult(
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
    )
