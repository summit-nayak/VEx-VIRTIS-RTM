"""Opaque Lambertian thermal surface boundary condition, in physical
spectral-radiance units (T110, CLAUDE.md §3 stage 6, TASK_QUEUE.md T110,
DECISIONS.md D050).

**Deliberate scope choice (this task's own instruction, "IMPORTANT SCOPE
CHOICE"): NO Planck function exists here.** `B_surface` (the surface's
own blackbody-like spectral radiance) is a plain CALLER-SUPPLIED array,
in whatever physical spectral-radiance unit the caller's own T100
`source_radiance`/boundary arrays already use. A later task maps
`surface_temperature -> B_surface` with its own explicit spectral-unit
validation -- kept fully separate so Planck-unit conventions never
contaminate this module's own boundary-condition validation. No
Boltzmann constant, Planck constant, speed of light, temperature input
used in an equation, or wavelength/wavenumber conversion exists anywhere
in this module.

-------------------------------------------------------------------------
Architectural independence (same precedent as T100/`absorption_only.py`,
D049)
-------------------------------------------------------------------------

This module imports nothing from `venus_rt.rt.korkin_single_layer` or
`venus_rt.rt.multilayer`, and does not compute atmospheric transport of
any kind (T100 or a later thermal-scattering solver supplies the
downwelling field/flux this module consumes, this task's own instruction
15 -- "keep responsibilities separate"). `mu_hemisphere`/`w_hemisphere`
are accepted as plain, generic arrays (any quadrature satisfying the
documented hemisphere-measure convention below) -- this module has no
dependency on `DoubleGaussQuadrature` or any other Korkin-specific type.

-------------------------------------------------------------------------
Governing physical boundary equation (this task's own instructions 1-3)
-------------------------------------------------------------------------

For an opaque Lambertian surface with spectral emissivity `epsilon`
(``0 <= epsilon <= 1``), Kirchhoff's law gives the spectral hemispherical
reflectivity ``rho = 1 - epsilon`` (this module freezes this relation --
this task's own instruction 6, "do not support an independent
reflectivity parameter"). For downwelling hemispheric spectral
irradiance `F_down`, the upward Lambertian spectral radiance (isotropic
over the upward hemisphere) is

    I_up_surface = epsilon * B_surface + rho * F_down / pi

**This `/pi` is standard Lambertian-BRDF radiometry** (`I_reflected =
rho * F_down / pi`, the definition of a perfectly diffuse reflector) --
it has NOTHING to do with T030/T040's own `I0=2*pi` internal solar-RT
normalization or the `/2*pi` benchmark-output unit-flux conversion
(`internal_intensity_to_unit_toa_flux`, T030N/D032). Those live entirely
inside the solar/Korkin GSIT stack, never imported here (this task's own
instruction 2's explicit "add documentation/tests protecting this
distinction" -- see `tests/analytic/test_thermal_surface_boundary.py
::test_no_solar_benchmark_normalization_dependency` and
`::test_2pi_negative_control_breaks_equilibrium_and_flux_conservation`).

-------------------------------------------------------------------------
Hemispheric downward flux from a discrete angular field (this task's own
instructions 3/21)
-------------------------------------------------------------------------

For an azimuth-symmetric downward radiance field, ``F_down = 2*pi *
integral_0^1 mu * I_down(mu) dmu``. With a hemisphere quadrature
satisfying ``sum(w_hemisphere) == 1`` (the SAME convention T030C's own
`double_gauss_hemisphere_quadrature` already establishes and validates,
reused here only as a NUMERIC CONVENTION, never as a code/type
dependency):

    F_down ~= 2*pi * sum_j( w_j * mu_j * I_down_j )

so the reflected radiance becomes ``I_reflected ~= 2*rho*sum_j(w_j*mu_j
*I_down_j)`` -- the leading factor `2` here comes ENTIRELY from
`2*pi` (hemispheric azimuthal integration) divided by the Lambertian
`pi`, and is a NUMERIC COINCIDENCE with T030L3's own `2*rho*sum(...)`
BOA-boundary formula (T030J/D023), not the same physics -- that
project's own `2` traces to `I0_internal=2*pi` (an arbitrary internal
solar-flux normalization choice), while this module's own `2` traces to
"hemisphere solid angle / Lambertian pi" (a physical radiometric
identity, true regardless of any RT normalization convention). Conflating
the two would be a scientifically meaningful error (module docstring,
distinguishing this from D023's own analogous factor-of-2 discussion for
the solar case).

-------------------------------------------------------------------------
Spectral-array conventions (this task's own instructions 5/13)
-------------------------------------------------------------------------

    epsilon.shape    = (n_spectral,) or scalar (broadcast explicitly)
    B_surface.shape  = (n_spectral,)
    F_down.shape     = (n_spectral,)
    I_down.shape     = (n_mu, n_spectral)   (quadrature-based API only)

`B_surface`/`I_down` are spectral RADIANCE; `F_down` is spectral
IRRADIANCE/FLUX; `I_up_surface` is spectral RADIANCE. This module makes
no assumption about per-wavelength/per-wavenumber/per-frequency spectral
convention -- only dimensional consistency between the caller's own
inputs is required.

-------------------------------------------------------------------------
Domain validation (this task's own instructions 25/26)
-------------------------------------------------------------------------

`epsilon`: finite, ``0 <= epsilon <= 1``, never silently clipped.
`B_surface`/`F_down`/`I_down`: finite, ``>= 0`` -- this module follows
T100's own established policy (D049) of rejecting negative thermal
radiance/flux rather than silently propagating it.
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np

__all__ = [
    "ThermalSurfaceBoundaryResult",
    "hemispheric_downward_flux",
    "lambertian_thermal_surface_from_flux",
    "lambertian_thermal_surface_from_quadrature",
]

_HEMISPHERE_WEIGHT_SUM_ATOL = 1e-10


def _validated_radiance_1d(name: str, arr) -> np.ndarray:
    a = np.array(arr, dtype=float, copy=True)
    if a.ndim != 1 or a.shape[0] < 1:
        raise ValueError(f"{name} must be a 1-D array with at least one spectral point, got shape {a.shape!r}")
    if not np.all(np.isfinite(a)):
        raise ValueError(f"{name} must be finite")
    if np.any(a < 0.0):
        raise ValueError(
            f"{name} must be >= 0 -- negative thermal radiance/flux is rejected, never silently propagated "
            "(matching T100/D049's own established policy)"
        )
    a.setflags(write=False)
    return a


def _validated_epsilon(epsilon, n_spectral: int) -> np.ndarray:
    a = np.asarray(epsilon, dtype=float)
    if a.ndim == 0:
        a = np.full(n_spectral, float(a))
    else:
        if a.shape != (n_spectral,):
            raise ValueError(f"epsilon must be scalar or shape ({n_spectral},) matching B_surface, got shape {a.shape!r}")
        a = np.array(a, dtype=float, copy=True)
    if not np.all(np.isfinite(a)):
        raise ValueError("epsilon must be finite")
    if np.any((a < 0.0) | (a > 1.0)):
        raise ValueError(f"epsilon must satisfy 0 <= epsilon <= 1, never silently clipped, got {epsilon!r}")
    a.setflags(write=False)
    return a


def _validated_hemisphere_angles(mu_hemisphere, w_hemisphere):
    mu = np.array(mu_hemisphere, dtype=float, copy=True)
    w = np.array(w_hemisphere, dtype=float, copy=True)
    if mu.ndim != 1 or mu.shape[0] < 1:
        raise ValueError(f"mu_hemisphere must be a non-empty 1-D array, got shape {mu.shape!r}")
    if w.shape != mu.shape:
        raise ValueError(f"w_hemisphere must have the same shape as mu_hemisphere, got {w.shape!r} vs {mu.shape!r}")
    if not np.all(np.isfinite(mu)) or not np.all(np.isfinite(w)):
        raise ValueError("mu_hemisphere/w_hemisphere must be finite")
    if not np.all((mu > 0.0) & (mu <= 1.0)):
        raise ValueError("mu_hemisphere must satisfy 0 < mu <= 1 (downward hemisphere direction magnitudes)")
    if np.any(w <= 0.0):
        raise ValueError("w_hemisphere must be strictly positive")
    if abs(float(np.sum(w)) - 1.0) > _HEMISPHERE_WEIGHT_SUM_ATOL:
        raise ValueError(
            "w_hemisphere must sum to 1 (the hemisphere-measure-normalized quadrature convention this "
            f"module's own 2*pi*sum(w*mu*I) flux formula assumes), got sum={float(np.sum(w))!r}"
        )
    mu.setflags(write=False)
    w.setflags(write=False)
    return mu, w


def hemispheric_downward_flux(mu_hemisphere, w_hemisphere, I_down) -> np.ndarray:
    """``F_down = 2*pi * sum_j(w_j * mu_j * I_down_j)`` (this task's
    instructions 3/21), a generic, Korkin-independent helper.

    Parameters
    ----------
    mu_hemisphere : array_like, shape ``(n_mu,)``
        Downward direction-cosine MAGNITUDES, ``0 < mu <= 1``.
    w_hemisphere : array_like, shape ``(n_mu,)``
        Quadrature weights, strictly positive, ``sum(w_hemisphere)==1``
        (the hemisphere-measure-normalized convention T030C's own
        `double_gauss_hemisphere_quadrature` already establishes --
        reused here as a NUMERIC CONVENTION only, no code dependency).
    I_down : array_like, shape ``(n_mu, n_spectral)``
        Downward radiance samples at each `mu_hemisphere` node, ``>= 0``.

    Returns
    -------
    numpy.ndarray, shape ``(n_spectral,)``, read-only.
    """
    mu, w = _validated_hemisphere_angles(mu_hemisphere, w_hemisphere)
    n_mu = mu.shape[0]
    I = np.array(I_down, dtype=float, copy=True)
    if I.ndim != 2 or I.shape[0] != n_mu:
        raise ValueError(f"I_down must have shape ({n_mu}, n_spectral), got {I.shape!r}")
    if I.shape[1] < 1:
        raise ValueError("I_down must have at least one spectral point")
    if not np.all(np.isfinite(I)):
        raise ValueError("I_down must be finite")
    if np.any(I < 0.0):
        raise ValueError("I_down must be >= 0 (negative thermal radiance is rejected)")

    F = 2.0 * np.pi * ((w * mu) @ I)
    F = np.array(F, dtype=float, copy=True)
    F.setflags(write=False)
    return F


@dataclass(frozen=True)
class ThermalSurfaceBoundaryResult:
    """The opaque Lambertian thermal surface boundary condition, at
    every spectral point (this task's own instruction 4).

    Attributes
    ----------
    epsilon : numpy.ndarray, shape ``(n_spectral,)``
        Spectral emissivity actually used (after any scalar broadcast).
    rho : numpy.ndarray, shape ``(n_spectral,)``
        ``1 - epsilon`` (Kirchhoff's law, frozen -- never an independent
        parameter).
    B_surface : numpy.ndarray, shape ``(n_spectral,)``
        The caller-supplied surface blackbody-like spectral radiance.
    F_down : numpy.ndarray, shape ``(n_spectral,)``
        The downwelling hemispheric spectral irradiance/flux actually
        used.
    I_up_surface : numpy.ndarray, shape ``(n_spectral,)``
        The isotropic upward surface spectral radiance -- this is the
        BOA boundary condition to feed into T100's own
        `thermal_absorption_upward`'s `I_boa` argument.
    """

    epsilon: np.ndarray
    rho: np.ndarray
    B_surface: np.ndarray
    F_down: np.ndarray
    I_up_surface: np.ndarray


def lambertian_thermal_surface_from_flux(epsilon, B_surface, F_down) -> ThermalSurfaceBoundaryResult:
    """``I_up_surface = epsilon*B_surface + (1-epsilon)*F_down/pi``
    (this task's instruction 1), given an already-computed downwelling
    flux.

    Parameters
    ----------
    epsilon : array_like, scalar or shape ``(n_spectral,)``
        Spectral emissivity, ``0 <= epsilon <= 1``.
    B_surface : array_like, shape ``(n_spectral,)``
        Surface blackbody-like spectral radiance, ``>= 0``.
    F_down : array_like, shape ``(n_spectral,)``
        Downwelling hemispheric spectral irradiance/flux, ``>= 0``.

    Returns
    -------
    ThermalSurfaceBoundaryResult
    """
    B = _validated_radiance_1d("B_surface", B_surface)
    n_spectral = B.shape[0]
    eps = _validated_epsilon(epsilon, n_spectral)
    F = _validated_radiance_1d("F_down", F_down)
    if F.shape[0] != n_spectral:
        raise ValueError(f"F_down must have shape ({n_spectral},) matching B_surface, got {F.shape!r}")

    rho = 1.0 - eps
    I_up = eps * B + rho * F / np.pi
    I_up = np.array(I_up, dtype=float, copy=True)
    I_up.setflags(write=False)
    rho = np.array(rho, dtype=float, copy=True)
    rho.setflags(write=False)

    return ThermalSurfaceBoundaryResult(epsilon=eps, rho=rho, B_surface=B, F_down=F, I_up_surface=I_up)


def lambertian_thermal_surface_from_quadrature(
    epsilon, B_surface, mu_hemisphere, w_hemisphere, I_down
) -> ThermalSurfaceBoundaryResult:
    """As `lambertian_thermal_surface_from_flux`, computing `F_down`
    internally via `hemispheric_downward_flux` (this task's instruction
    12's own flux-based/quadrature-based equivalence, satisfied by
    construction -- both APIs share the SAME `lambertian_thermal_
    surface_from_flux` call).

    Parameters
    ----------
    epsilon, B_surface
        As `lambertian_thermal_surface_from_flux`.
    mu_hemisphere, w_hemisphere, I_down
        As `hemispheric_downward_flux`.

    Returns
    -------
    ThermalSurfaceBoundaryResult
    """
    F_down = hemispheric_downward_flux(mu_hemisphere, w_hemisphere, I_down)
    return lambertian_thermal_surface_from_flux(epsilon, B_surface, F_down)
