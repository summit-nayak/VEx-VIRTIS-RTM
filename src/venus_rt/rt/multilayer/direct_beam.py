"""Direct (unscattered) solar-beam Beer-Lambert propagation through a
multilayer element grid (T040D, TASK_QUEUE.md,
`tests/korkin/MULTILAYER_BENCHMARK_SPEC.md` §10).

**Beer-Lambert attenuation of the unscattered incident beam only.**
This module computes NOTHING but the dimensionless direct-beam
transmission factor ``exp(-tau/mu0)`` at requested cumulative optical
depths. It does not touch single scattering, phase functions, Fourier
scattering operators, Gauss-Seidel sweeps, source-function integration,
or surface radiance -- those are later T040 stages (T040E onward).

-------------------------------------------------------------------------
Governing equation
-------------------------------------------------------------------------

For the downward solar-beam propagation-direction cosine
``mu0 = cos(SZA)``, ``0 < mu0 <= 1``, and cumulative EXTINCTION optical
depth ``tau`` measured from TOA (``tau=0``, increasing downward):

    T_sun(tau) = exp(-tau / mu0)

the standard Beer-Lambert transmission of the unscattered beam. This is
algebraically identical to T030's own already-validated direct-beam
attenuation factor (`venus_rt.rt.korkin_single_layer.
direct_beam_surface_reflection.direct_beam_lambertian_reflection_boa`'s
own internal ``exp(-tau0/mu0)`` term, D023) -- this module's own
`_validated_mu0`/`_validated_tau` are intentionally NOT imported from
that module (see "Domain semantics" below) but compute the identical
quantity, verified by a direct cross-check test (this task's own
instruction 14, "direct surface-beam bridge").

**Total extinction, not scattering optical depth (this task's own
instruction 7):** ``tau`` here is always cumulative TOTAL EXTINCTION
optical depth (Rayleigh scattering + aerosol scattering + gas
absorption + aerosol absorption, `VerticalProfile.delta_tau_ext`/
`MultilayerElementGrid.element_delta_tau_ext`/`.tau_element_boundary`,
already built from total extinction by T040B/T040C, never re-derived
here). This module never inspects single-scattering albedo or phase
moments -- for a fixed total extinction, the direct-beam transmission
is IDENTICAL regardless of how that extinction splits between
absorption and scattering (this task's own instruction 9, tested).

-------------------------------------------------------------------------
No normalization, no RT source terms (this task's own instructions 20/22)
-------------------------------------------------------------------------

This module returns attenuation/transmission ONLY -- a dimensionless
number in ``(0, 1]``. It never multiplies by, applies, or even imports:

* ``omega0`` / single-scattering albedo;
* any phase function or phase-moment array;
* ``TOA_INCIDENT_FLUX_I0 = 2*pi`` (T030G/D019/D020) or the upstream
  `gsit_multilayer` ``Fo = 4*pi`` convention (`MULTILAYER_BENCHMARK_SPEC.md`
  §16);
* any benchmark-output ``/(2*pi)`` unit-flux conversion (T030N/D032);
* Lambertian surface reflectance or any other surface factor.

Those all belong to later stages (T040E+ for scattering-source
quantities, a future benchmark adapter for output normalization). If
this module ever needs to import phase-moment or scattering-operator
code, that is a sign the architecture has drifted from this task's own
scope (this task's own instruction 22) -- it imports only NumPy and
`MultilayerElementGrid`.

-------------------------------------------------------------------------
No direct beam as a discrete stream (this task's own instruction 21)
-------------------------------------------------------------------------

The direct beam is represented here purely analytically, by `mu0` and a
transmission factor -- it is never inserted into, or conflated with,
any diffuse Gauss-quadrature angular stream. This distinction matters
for later exact single-scattering and Fourier-operator treatment
(T040E/F), which must keep the direct beam as an external analytic
source, exactly as T030H/T030L2 already do for the single-layer solver.

-------------------------------------------------------------------------
Domain semantics (this task's own instruction 10 -- an intentional,
documented divergence from T030's own `_validated_mu0`)
-------------------------------------------------------------------------

T030's own `single_scattering._validated_mu0` tolerates `mu0` up to
`1 + 1e-12` and silently clips it to exactly `1.0`, to absorb harmless
floating-point noise from an upstream `cos(...)` computation. This
task's own instructions are explicit that T040D must NOT silently clip
invalid geometry -- `mu0` must satisfy `0 < mu0 <= 1` EXACTLY, and
`mu0 > 1` (however slightly) is rejected, not clipped. `tau` must be
finite and `>= 0`; a non-finite `tau` (`NaN`/`+inf`) is rejected --
`exp(-tau/mu0)` underflowing to exactly `0.0` for a very large but
FINITE `tau` is expected and accepted (this task's own instruction 10).
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np

from venus_rt.rt.multilayer.element_grid import MultilayerElementGrid

__all__ = [
    "direct_beam_transmission",
    "MultilayerDirectBeam",
    "multilayer_direct_beam",
]


def _validated_mu0(mu0) -> float:
    if isinstance(mu0, bool) or not isinstance(mu0, (int, float, np.integer, np.floating)):
        raise ValueError(f"mu0 must be a plain (non-bool) real number, got {mu0!r}")
    mu0 = float(mu0)
    if not np.isfinite(mu0):
        raise ValueError(f"mu0 must be finite, got {mu0!r}")
    if not (0.0 < mu0 <= 1.0):
        raise ValueError(
            f"mu0 must satisfy 0 < mu0 <= 1 (downward direct-beam cosine), got {mu0!r} "
            f"-- this module never silently clips invalid geometry"
        )
    return mu0


def _validated_tau(tau) -> np.ndarray:
    tau_arr = np.asarray(tau, dtype=float)
    if not np.all(np.isfinite(tau_arr)):
        raise ValueError("tau must be finite (non-finite tau is rejected, not silently propagated)")
    if np.any(tau_arr < 0.0):
        raise ValueError("tau must be non-negative (cumulative extinction optical depth cannot be negative)")
    return tau_arr


def direct_beam_transmission(tau, mu0):
    """The Beer-Lambert direct-beam transmission factor
    ``exp(-tau / mu0)`` (module docstring, "Governing equation").

    Independent of any benchmark, grid, or atmospheric profile -- a
    pure function of `tau` (cumulative TOTAL EXTINCTION optical depth,
    caller's responsibility, this task's own instruction 7) and `mu0`.

    Parameters
    ----------
    tau : array_like
        Cumulative extinction optical depth(s) from TOA, `>= 0`,
        finite. Scalar or array.
    mu0 : float
        Direct-beam propagation-direction cosine, `0 < mu0 <= 1`.

    Returns
    -------
    numpy.ndarray or numpy.floating
        `exp(-tau/mu0)`, same shape as `tau`. Exactly `1.0` at
        `tau=0`; non-increasing as `tau` increases; may underflow to
        exactly `0.0` for very large (but finite) `tau` -- this is
        acceptable numerical behaviour, not an error (this task's own
        instruction 10).
    """
    mu0_val = _validated_mu0(mu0)
    tau_arr = _validated_tau(tau)
    return np.exp(-tau_arr / mu0_val)


@dataclass(frozen=True)
class MultilayerDirectBeam:
    """The direct-beam transmission field over an entire
    `MultilayerElementGrid`, for one solar-illumination direction.

    Construct via `multilayer_direct_beam(...)` -- do not build this
    dataclass directly.

    Attributes
    ----------
    grid : MultilayerElementGrid
        The element grid this transmission field was computed for.
        Reused UNCHANGED -- never copied or duplicated (mirrors T040C's
        own "the profile remains the source of truth" convention,
        DECISIONS.md D040).
    mu0 : float
        The direct-beam propagation-direction cosine used.
    boundary_transmission : numpy.ndarray, shape (n_element_boundaries,)
        ``exp(-tau_element_boundary[j] / mu0)`` at every element
        boundary (module docstring, "Element-boundary transmission").
        `boundary_transmission[0] == 1.0` exactly (`tau_element_
        boundary[0] == 0.0`); the last entry is the BOA transmission.
    element_transmission : numpy.ndarray, shape (n_elements,)
        ``exp(-element_delta_tau_ext[j] / mu0)``, the transmission
        ACROSS a single element (module docstring, "Element-local
        transmission") -- `boundary_transmission[j+1] ==
        boundary_transmission[j] * element_transmission[j]` to tight
        floating-point accuracy (a semigroup/partition-invariance
        identity, this task's own instruction 15).
    physical_level_transmission : numpy.ndarray, shape (n_levels,)
        ``boundary_transmission`` evaluated at exactly the physical
        levels' own mapped element-boundary indices
        (`grid.physical_level_element_index`, T040C, §9) -- never
        interpolated, never independently re-accumulated from
        `profile.tau_level` under a different convention (this task's
        own instruction 6).
    """

    grid: MultilayerElementGrid
    mu0: float
    boundary_transmission: np.ndarray
    element_transmission: np.ndarray
    physical_level_transmission: np.ndarray

    def transmission_at_physical_level(self, level: int) -> float:
        """`physical_level_transmission[level]`, with range validation."""
        if not (0 <= level < self.physical_level_transmission.shape[0]):
            raise ValueError(
                f"physical level index {level!r} out of range "
                f"[0, {self.physical_level_transmission.shape[0]})"
            )
        return float(self.physical_level_transmission[level])


def multilayer_direct_beam(grid: MultilayerElementGrid, mu0: float) -> MultilayerDirectBeam:
    """Compute the direct-beam transmission field over `grid` for
    illumination direction `mu0`.

    Parameters
    ----------
    grid : MultilayerElementGrid
        An already-validated (T040C) element grid.
    mu0 : float
        Direct-beam propagation-direction cosine, `0 < mu0 <= 1`.

    Returns
    -------
    MultilayerDirectBeam
    """
    if not isinstance(grid, MultilayerElementGrid):
        raise ValueError(f"grid must be a MultilayerElementGrid, got {type(grid)!r}")
    mu0_val = _validated_mu0(mu0)

    boundary_transmission = direct_beam_transmission(grid.tau_element_boundary, mu0_val)
    element_transmission = direct_beam_transmission(grid.element_delta_tau_ext, mu0_val)
    physical_level_transmission = np.array(
        boundary_transmission[grid.physical_level_element_index], copy=True
    )

    boundary_transmission = np.array(boundary_transmission, copy=True)
    element_transmission = np.array(element_transmission, copy=True)

    boundary_transmission.setflags(write=False)
    element_transmission.setflags(write=False)
    physical_level_transmission.setflags(write=False)

    return MultilayerDirectBeam(
        grid=grid,
        mu0=mu0_val,
        boundary_transmission=boundary_transmission,
        element_transmission=element_transmission,
        physical_level_transmission=physical_level_transmission,
    )
