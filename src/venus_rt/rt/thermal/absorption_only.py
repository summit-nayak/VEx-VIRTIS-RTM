"""Exact piecewise-constant formal solution for a plane-parallel,
NON-SCATTERING thermal radiative-transfer problem, with a prescribed
(not necessarily Planck) per-layer source radiance (T100, CLAUDE.md §3
stage 5, TASK_QUEUE.md T100, DECISIONS.md D049).

**This is the first thermal RT stage. No scattering exists here** (CLAUDE.md
§3's development hierarchy places thermal atmospheric emission, stage 5,
strictly before the thermally-emitting-and-reflecting boundary, stage 6, and
long before H2SO4 aerosol/cloud scattering, stage 11). `tau_ext = tau_abs`
identically -- no `omega0`, no phase moments, no diffuse-scattering
operator, no Gauss-Seidel iteration exists anywhere in this module. The
formal solution below is EXACT and non-iterative for a piecewise-constant
source, not an approximation.

-------------------------------------------------------------------------
Architectural separation from the solar/Korkin RT stack (this task's own
instruction 1, a hard boundary -- verified structurally by this module's
own test suite, which asserts no `2*pi`/benchmark-normalization symbol is
importable from this module)
-------------------------------------------------------------------------

This module operates in PHYSICAL SPECTRAL-RADIANCE UNITS, whatever unit
the caller's own `source_radiance`/boundary-radiance arrays are already
expressed in (e.g. W m^-2 sr^-1 (spectral-unit)^-1) -- every output is in
that SAME unit, unchanged. It imports NOTHING from `venus_rt.rt.
korkin_single_layer` or `venus_rt.rt.multilayer` (no `TOA_INCIDENT_FLUX_
I0=2*pi`, no `BENCHMARK_UNIT_FLUX_CONVERSION_FACTOR`, no Fourier
coefficients, no scattering operators, no single-scattering albedo, no
phase functions, no direct solar beam) -- the solar/Korkin GSIT stack
(T030/T040, already validated V1-V3) and this thermal stack are
architecturally independent from this task onward, sharing only
`venus_rt.validation`'s own generic, RT-vocabulary-free utilities
(`beer_lambert_transmittance`, a pure `exp(-tau)` kernel with no
directionality/emission/boundary concept of its own, T010/D008).

-------------------------------------------------------------------------
Governing equation and layer recurrence (this task's own instructions 2/6/7)
-------------------------------------------------------------------------

Coordinate convention (matching T030/T040's own already-established
project convention, restated here for this module's own self-contained
documentation): `tau` increases downward from TOA; `mu > 0` denotes
downward propagation; `mu < 0` denotes upward propagation (`mup =
abs(mu)`).

For a non-scattering, LTE-like medium, ``mu * dI/dtau = S - I``. For one
homogeneous layer of optical thickness `dtau` and constant source
radiance `S`, integrating this exactly along the direction of
propagation gives the closed form

    I_out = I_in * exp(-dtau/|mu|) + S * (1 - exp(-dtau/|mu|))

implemented here with the numerically stable, cancellation-free
`1 - exp(-x) = -expm1(-x)` form (this task's own instruction 2) --
`t = exp(-x)` (`beer_lambert_transmittance`, T010/D008, reused unchanged)
and `b = -expm1(-x)` are computed INDEPENDENTLY, never as `b = 1 - t`,
so no subtractive cancellation is introduced for small `x`.

**Downward** (`mu > 0`, TOA -> BOA, boundary `0` = TOA, this task's
instruction 6): ``I_down[0,:] = I_TOA``; for layer `k = 0..n_layers-1`,
``I_down[k+1,:] = I_down[k,:]*t_k + S[k,:]*b_k``.

**Upward** (`mu < 0`, BOA -> TOA, boundary `n_layers` = BOA, this task's
instruction 7): ``I_up[n_layers,:] = I_BOA``; for layer `k =
n_layers-1..0`, ``I_up[k,:] = I_up[k+1,:]*t_k + S[k,:]*b_k`` (using
`mup=abs(mu)` for `t_k`/`b_k`).

-------------------------------------------------------------------------
Boundary conditions are caller-supplied inputs, never solver-decided
(this task's own instruction 8)
-------------------------------------------------------------------------

`I_TOA`/`I_BOA` are plain function arguments. This module contains no
surface-temperature, surface-emissivity, or downwelling-reflection
physics of any kind -- those belong to a later stage (CLAUDE.md §3 stage
6, "thermally emitting and reflecting lower boundary").

-------------------------------------------------------------------------
Spectral-array conventions (this task's own instruction 4)
-------------------------------------------------------------------------

`delta_tau_abs`/`source_radiance` both have shape ``(n_layers,
n_spectral)``; boundary radiance has shape ``(n_spectral,)``. Every
spectral point is solved as a completely independent scalar RT problem
(the per-layer recurrence above is applied column-wise, with no
cross-spectral-index coupling anywhere in the arithmetic) -- verified
explicitly by this module's own test suite (this task's instruction 22).
`n_spectral=1` is supported naturally, with no special-casing.

-------------------------------------------------------------------------
Domain validation (this task's own instruction 10, explicit choice
recorded)
-------------------------------------------------------------------------

`delta_tau_abs` must be finite and `>= 0` (a negative optical depth has
no physical meaning, `beer_lambert_transmittance`'s own already-validated
rule, reused unchanged). `mu` must be finite and satisfy `0 < |mu| <= 1`
(`mu=0`, a physically degenerate grazing ray, is always rejected, never
silently clipped, matching T020/T030's own established convention).
**`source_radiance` and the boundary radiance are both REQUIRED to be
`>= 0`** (this task's own instruction 10's explicit choice, documented
here as required): a physical spectral radiance cannot be negative, and
this solver is intended to operate on physically meaningful inputs
throughout the project's later Venus-specific stages -- silently
accepting a negative "radiance" would risk masking an upstream unit or
sign-convention bug rather than surfacing it immediately at this, the
first, thermal-RT entry point.
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np

from venus_rt.validation import beer_lambert_transmittance

__all__ = [
    "ThermalAbsorptionResult",
    "thermal_absorption_downward",
    "thermal_absorption_upward",
    "thermal_absorption_formal_solution",
]


def _validated_directional_mu(mu, *, direction: str) -> float:
    if isinstance(mu, bool) or not isinstance(mu, (int, float, np.integer, np.floating)):
        raise ValueError(f"mu must be a plain (non-bool) real scalar, got {mu!r}")
    mu_val = float(mu)
    if not np.isfinite(mu_val):
        raise ValueError(f"mu must be finite, got {mu!r}")
    if direction == "downward":
        if not (0.0 < mu_val <= 1.0):
            raise ValueError(f"thermal_absorption_downward requires 0 < mu <= 1, got {mu!r}")
    elif direction == "upward":
        if not (-1.0 <= mu_val < 0.0):
            raise ValueError(f"thermal_absorption_upward requires -1 <= mu < 0, got {mu!r}")
    else:  # pragma: no cover -- internal invariant
        raise AssertionError(direction)
    return mu_val


def _validated_generic_mu(mu) -> float:
    if isinstance(mu, bool) or not isinstance(mu, (int, float, np.integer, np.floating)):
        raise ValueError(f"mu must be a plain (non-bool) real scalar, got {mu!r}")
    mu_val = float(mu)
    if not np.isfinite(mu_val):
        raise ValueError(f"mu must be finite, got {mu!r}")
    if not (0.0 < abs(mu_val) <= 1.0):
        raise ValueError(f"mu must satisfy 0 < |mu| <= 1 (mu=0 has no propagation direction), got {mu!r}")
    return mu_val


def _validated_delta_tau_abs(delta_tau_abs) -> np.ndarray:
    arr = np.array(delta_tau_abs, dtype=float, copy=True)
    if arr.ndim != 2:
        raise ValueError(f"delta_tau_abs must be 2-D, shape (n_layers, n_spectral), got shape {arr.shape!r}")
    n_layers, n_spectral = arr.shape
    if n_layers < 1:
        raise ValueError("delta_tau_abs must have at least one layer (n_layers >= 1)")
    if n_spectral < 1:
        raise ValueError("delta_tau_abs must have at least one spectral point (n_spectral >= 1)")
    if not np.all(np.isfinite(arr)):
        raise ValueError("delta_tau_abs must be finite")
    if np.any(arr < 0.0):
        raise ValueError("delta_tau_abs must be >= 0 (no scattering optical depth exists in T100 -- tau_ext=tau_abs)")
    arr.setflags(write=False)
    return arr


def _validated_source_radiance(source_radiance, expected_shape) -> np.ndarray:
    arr = np.array(source_radiance, dtype=float, copy=True)
    if arr.shape != expected_shape:
        raise ValueError(f"source_radiance must have shape {expected_shape} (matching delta_tau_abs), got {arr.shape!r}")
    if not np.all(np.isfinite(arr)):
        raise ValueError("source_radiance must be finite")
    if np.any(arr < 0.0):
        raise ValueError(
            "source_radiance must be >= 0 -- this solver requires physically meaningful (non-negative) "
            "radiance inputs throughout; a negative value is rejected rather than silently propagated "
            "(this task's own explicit instruction 10 choice, module docstring)"
        )
    arr.setflags(write=False)
    return arr


def _validated_boundary_radiance(boundary_radiance, n_spectral) -> np.ndarray:
    arr = np.array(boundary_radiance, dtype=float, copy=True)
    if arr.ndim != 1 or arr.shape[0] != n_spectral:
        raise ValueError(f"boundary radiance must have shape ({n_spectral},), got {arr.shape!r}")
    if not np.all(np.isfinite(arr)):
        raise ValueError("boundary radiance must be finite")
    if np.any(arr < 0.0):
        raise ValueError("boundary radiance must be >= 0 (same non-negative-radiance requirement as source_radiance)")
    arr.setflags(write=False)
    return arr


@dataclass(frozen=True)
class ThermalAbsorptionResult:
    """The exact piecewise-constant formal solution for one direction,
    one absorption/source profile, at every spectral point (this task's
    instruction 26).

    Attributes
    ----------
    mu : float
        Signed direction cosine actually used (`>0` downward, `<0` upward).
    direction : str
        ``"downward"`` or ``"upward"``.
    delta_tau_abs : numpy.ndarray, shape ``(n_layers, n_spectral)``
        Read-only copy of the input.
    source_radiance : numpy.ndarray, shape ``(n_layers, n_spectral)``
        Read-only copy of the input.
    boundary_radiance : numpy.ndarray, shape ``(n_spectral,)``
        The input boundary condition (`I_TOA` for downward, `I_BOA` for
        upward), read-only.
    intensity_at_boundaries : numpy.ndarray, shape ``(n_layers + 1, n_spectral)``
        The radiance at every layer boundary, TOA-to-BOA ordered
        regardless of solve direction (index 0 = TOA, index `n_layers` =
        BOA) -- read-only.
    """

    mu: float
    direction: str
    delta_tau_abs: np.ndarray
    source_radiance: np.ndarray
    boundary_radiance: np.ndarray
    intensity_at_boundaries: np.ndarray

    @property
    def emergent_radiance(self) -> np.ndarray:
        """The radiance at the FAR boundary from the input boundary
        condition -- BOA for a downward solve, TOA for an upward solve."""
        if self.direction == "downward":
            return self.intensity_at_boundaries[-1, :]
        return self.intensity_at_boundaries[0, :]


def thermal_absorption_downward(mu, delta_tau_abs, source_radiance, I_toa) -> ThermalAbsorptionResult:
    """Downward (`mu > 0`) exact formal solution, TOA -> BOA (this
    task's instruction 6).

    Parameters
    ----------
    mu : float
        Direction cosine, strictly ``0 < mu <= 1``.
    delta_tau_abs : array_like, shape ``(n_layers, n_spectral)``
        Per-layer absorption optical thickness, ``>= 0``.
    source_radiance : array_like, shape ``(n_layers, n_spectral)``
        Per-layer source radiance, ``>= 0``.
    I_toa : array_like, shape ``(n_spectral,)``
        Downward radiance entering at TOA (`tau=0`), ``>= 0``.

    Returns
    -------
    ThermalAbsorptionResult
    """
    mu_val = _validated_directional_mu(mu, direction="downward")
    dtau = _validated_delta_tau_abs(delta_tau_abs)
    n_layers, n_spectral = dtau.shape
    source = _validated_source_radiance(source_radiance, dtau.shape)
    boundary = _validated_boundary_radiance(I_toa, n_spectral)

    I = np.empty((n_layers + 1, n_spectral), dtype=float)
    I[0, :] = boundary
    for k in range(n_layers):
        x = dtau[k, :] / mu_val
        t_k = beer_lambert_transmittance(x)
        b_k = -np.expm1(-x)
        I[k + 1, :] = I[k, :] * t_k + source[k, :] * b_k
    I.setflags(write=False)

    return ThermalAbsorptionResult(
        mu=mu_val, direction="downward", delta_tau_abs=dtau, source_radiance=source,
        boundary_radiance=boundary, intensity_at_boundaries=I,
    )


def thermal_absorption_upward(mu, delta_tau_abs, source_radiance, I_boa) -> ThermalAbsorptionResult:
    """Upward (`mu < 0`) exact formal solution, BOA -> TOA (this task's
    instruction 7), `mup = abs(mu)`.

    Parameters
    ----------
    mu : float
        Direction cosine, strictly ``-1 <= mu < 0``.
    delta_tau_abs, source_radiance
        As `thermal_absorption_downward`.
    I_boa : array_like, shape ``(n_spectral,)``
        Upward radiance entering at BOA (`tau=tau_total`), ``>= 0``.

    Returns
    -------
    ThermalAbsorptionResult
    """
    mu_val = _validated_directional_mu(mu, direction="upward")
    mup_val = abs(mu_val)
    dtau = _validated_delta_tau_abs(delta_tau_abs)
    n_layers, n_spectral = dtau.shape
    source = _validated_source_radiance(source_radiance, dtau.shape)
    boundary = _validated_boundary_radiance(I_boa, n_spectral)

    I = np.empty((n_layers + 1, n_spectral), dtype=float)
    I[n_layers, :] = boundary
    for k in range(n_layers - 1, -1, -1):
        x = dtau[k, :] / mup_val
        t_k = beer_lambert_transmittance(x)
        b_k = -np.expm1(-x)
        I[k, :] = I[k + 1, :] * t_k + source[k, :] * b_k
    I.setflags(write=False)

    return ThermalAbsorptionResult(
        mu=mu_val, direction="upward", delta_tau_abs=dtau, source_radiance=source,
        boundary_radiance=boundary, intensity_at_boundaries=I,
    )


def thermal_absorption_formal_solution(mu, delta_tau_abs, source_radiance, boundary_radiance) -> ThermalAbsorptionResult:
    """Dispatch to `thermal_absorption_downward` (``mu>0``) or
    `thermal_absorption_upward` (``mu<0``) by the sign of `mu` --
    ``mu=0`` is rejected.

    Returns
    -------
    ThermalAbsorptionResult
    """
    mu_val = _validated_generic_mu(mu)
    if mu_val > 0.0:
        return thermal_absorption_downward(mu_val, delta_tau_abs, source_radiance, boundary_radiance)
    return thermal_absorption_upward(mu_val, delta_tau_abs, source_radiance, boundary_radiance)
