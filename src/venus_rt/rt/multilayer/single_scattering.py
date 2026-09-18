"""Exact first-order (single) scattering through a vertically
inhomogeneous atmosphere (T040E, TASK_QUEUE.md,
`tests/korkin/MULTILAYER_BENCHMARK_SPEC.md` §10).

**Exact single scattering only -- no multiple scattering, no Fourier
decomposition.** This module computes the unscattered direct beam's
FIRST scattering event, evaluated in full physical (mu, azimuth) space
using every available phase moment -- never a Fourier-truncated
reconstruction (this task's own instructions 4/20/30). It contains NO
Legendre-`Q_l^m` associated-function code, NO per-Fourier-order
scattering matrix, and NO Gauss-Seidel iteration -- those are T040F
onward.

-------------------------------------------------------------------------
Normalization (this task's own instruction 2)
-------------------------------------------------------------------------

This module reuses this project's OWN already-validated internal
convention (T030G/D019/D020: ``I0_internal = 2*pi``,
``xk_rt = (omega/2) * xk``) for BOTH the effective phase-moment scaling
below AND every closed-form evaluation -- it does NOT adopt the upstream
`gsit_multilayer` reference's own different-but-equivalent internal
convention (`Fo = 4*pi`, raw un-albedo-scaled moments scaled separately
at every use, `MULTILAYER_BENCHMARK_SPEC.md` §16). This is the SAME
architectural decision T040A/D038 already made and pre-registered for
the whole of T040 ("T040 will REUSE this project's own already-validated
`I0=2*pi` convention... rather than adopt `Fo=4*pi`/raw-moments"); this
module is the first T040 module to actually exercise that convention
under genuinely layer-varying optical properties, not merely a single
homogeneous column. The two conventions are mathematically equivalent
(a pure re-factoring of where the same `omega/2` scaling factor is
placed) and become numerically comparable only after the known final
unit-flux conversion (`I_unit_flux = I_internal / (2*pi)`,
this task's own instruction 21) -- which this module never applies
internally (see "Unit-flux conversion" below).

-------------------------------------------------------------------------
Effective layer phase function (this task's own instruction 3)
-------------------------------------------------------------------------

For each physical layer, the RT-scaled ("level D") phase moments used by
every closed-form evaluation are built in two steps, reusing
already-validated pure functions UNCHANGED (never reimplemented here):

    xk_eff = venus_rt.rt.multilayer.vertical_profile.
             effective_scattering_phase_moments(profile, layer)   [T040B]

    xk_rt  = venus_rt.rt.korkin_single_layer.phase_moment_scaling.
             apply_single_scattering_albedo_scaling(
                 xk_eff, profile.single_scattering_albedo[layer])  [T030G]

using the layer's own FULL, untruncated effective moments (T040B's own
scattering-optical-depth-weighted mixing rule, with deterministic zero
padding for differing Rayleigh/aerosol array lengths) and its own local
single-scattering albedo (`omega = tau_scat/tau_ext`). **No moment
truncation of any kind is applied anywhere in this module** (this task's
own instruction 20) -- `xk_eff` always carries every physical moment the
profile provides.

For a ZERO-SCATTERING physical layer (`omega == 0` -- pure absorption or
vacuum), `layer_rt_scaled_phase_moments` returns a trivial `[0.0]`
array WITHOUT calling `effective_scattering_phase_moments` at all (which
would otherwise raise, by T040B's own explicit design, since no
effective scattering phase function is defined for a non-scattering
layer) -- the resulting `p_rt` is then identically zero for every
geometry, exactly the physically correct "no local scattering source"
behaviour (this task's own instruction 15), with no NaN/0-over-0 path.

Every ELEMENT (artificial child of a physical layer, T040C) inherits its
PARENT PHYSICAL LAYER'S `xk_rt` array UNCHANGED -- `xk_rt` is computed
exactly ONCE per physical layer (never once per element, this task's own
instruction 14) and looked up by every element sharing that layer via
`grid.element_parent_layer`.

-------------------------------------------------------------------------
Exact phase geometry (this task's own instruction 4)
-------------------------------------------------------------------------

Reuses T030F's own already-validated geometry UNCHANGED:
``cos_scattering_angle(mu, mu0, relative_azimuth)`` and
``legendre_phase_function(cos_theta, xk_rt)`` (the full ordinary-Legendre
reconstruction from ALL supplied moments, no `(2l+1)` factor since
`xk_rt` already carries it). No Fourier expansion of the user-direction
phase function is performed anywhere in this module.

-------------------------------------------------------------------------
Local closed forms and recurrences (this task's own instructions 5-8)
-------------------------------------------------------------------------

**Reused directly, UNCHANGED, from T030H** (`exact_single_scattering_
boa_downward`, `exact_single_scattering_toa_upward`) -- this module never
reimplements the numerically delicate `mu -> mu0` `expm1`-stabilized
evaluation T030H/D021 already derived and validated. For an element
spanning `[tau_a, tau_b]`, `delta_tau = tau_b - tau_a`, with
`Tsun(tau_a) = exp(-tau_a/mu0)` (T040D's own direct-beam factor, reused
conceptually though not re-imported here -- this module recomputes it
inline via `exp(-tau_a/mu0)`, an elementary, non-duplicative one-line
expression, not a reimplementation of T040D's own grid-aware machinery):

    I_local_dn(delta_tau, mu)  = Tsun(tau_a) * exact_single_scattering_boa_downward(mu, mu0, dphi, delta_tau, xk_rt)
    I_local_up(delta_tau, mu)  = Tsun(tau_a) * exact_single_scattering_toa_upward(mu, mu0, dphi, delta_tau, xk_rt)

Downward atmospheric recurrence (TOA to BOA, `I_dn(TOA) = 0`):

    I_dn[j+1] = I_dn[j] * exp(-delta_tau_j/mu) + I_local_dn(delta_tau_j, mu)

Upward ATMOSPHERIC recurrence (BOA to TOA, `I_up_atm(BOA) = 0`, no
surface term of any kind):

    I_up_atm[j] = I_up_atm[j+1] * exp(-delta_tau_j/mup) + I_local_up(delta_tau_j, mu)

These are EXACTLY T030I's own already-validated recurrences
(`element_layer_downward_boundary_intensities`/`element_layer_upward_
boundary_intensities`, D022), generalized here ONLY in that `xk_rt` and
`delta_tau`/`tau_a` are looked up PER ELEMENT via T040C's own grid
(`grid.element_parent_layer`, `grid.tau_element_boundary`,
`grid.element_delta_tau_ext`) instead of being constant across one
T030E `ElementLayerGrid`. Reducing `grid` to a single homogeneous
physical layer therefore reproduces T030I's own result EXACTLY -- the
recurrence structure itself is unchanged, not merely similar.

-------------------------------------------------------------------------
Direct surface first-order term, kept structurally separate (this task's
own instructions 9-11)
-------------------------------------------------------------------------

The direct solar beam reflected ONCE by a Lambertian surface is reused
UNCHANGED from T030J/Step-89 (`direct_beam_surface_reflection.
direct_surface_warm_start_upward`, D023/D036/D037) at Fourier order
``m=0`` (its azimuthal indicator is then exactly `1.0`, matching this
term's own isotropic-in-azimuth physical nature) -- this module never
recomputes `2*rho*mu0*exp(-tau0/mu0)` itself:

    I_surface_direct_BOA          = direct_beam_lambertian_reflection_boa(rho, mu0, tau0)
    I_surface_direct(tau, mup)    = direct_surface_warm_start_upward(0, rho, mu0, tau0, tau, mup)

with `rho = grid.profile.surface.albedo` (read directly from the already
-validated profile, never a separately-supplied, potentially
inconsistent parameter -- this task's own instruction 12's "avoid
duplicated editable atmospheric state").

This term is **NEVER added inside the atmospheric recurrence** -- it is
computed and exposed as a SEPARATE field
(`MultilayerSingleScatteringUpward.direct_surface_boundary_intensity`),
combined with the atmospheric field ONLY via the explicitly-named
`total_first_order_boundary_intensity` property (this task's own
instruction 31: never call the sum "total radiance" unqualified). It
contains ONLY the direct-beam-reflected-once term -- no diffuse
atmospheric downward intensity reflected by the surface, no repeated
atmosphere-surface coupling, no multiple scattering (this task's own
instruction 11 -- those are later Gauss-Seidel-stage concerns).

-------------------------------------------------------------------------
Unit-flux conversion (this task's own instruction 21 -- diagnostic only,
never applied inside this module)
-------------------------------------------------------------------------

Every intensity this module returns remains in the PROJECT's internal
``I0=2*pi`` normalization. `internal_intensity_to_unit_toa_flux` (T030N,
`benchmark_adapter.py`, D032) is the already-validated
`I_unit_flux = I_internal / (2*pi)` conversion; this module never applies
it internally -- diagnostic comparison against unit-flux-normalized
external data is a caller's/benchmark-adapter's responsibility, exactly
as T030N already established for the single-layer case.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Optional

import numpy as np

from venus_rt.rt.korkin_single_layer.direct_beam_surface_reflection import (
    direct_beam_lambertian_reflection_boa,
    direct_surface_warm_start_upward,
)
from venus_rt.rt.korkin_single_layer.phase_moment_scaling import (
    apply_single_scattering_albedo_scaling,
)
from venus_rt.rt.korkin_single_layer.single_scattering import (
    exact_single_scattering_boa_downward,
    exact_single_scattering_toa_upward,
)
from venus_rt.rt.multilayer.direct_beam import _validated_mu0
from venus_rt.rt.multilayer.element_grid import MultilayerElementGrid
from venus_rt.rt.multilayer.vertical_profile import effective_scattering_phase_moments

__all__ = [
    "layer_rt_scaled_phase_moments",
    "MultilayerSingleScatteringDownward",
    "MultilayerSingleScatteringUpward",
    "multilayer_downward_single_scattering",
    "multilayer_upward_single_scattering",
]

#: Zero-scattering-layer RT-scaled moment array (module docstring,
#: "Effective layer phase function"): a single `0.0` coefficient makes
#: `legendre_phase_function` return exactly `0.0` for every geometry,
#: with no truncation/renormalization/NaN path.
_ZERO_SCATTERING_XK_RT = np.array([0.0])


def _validated_downward_mu(mu) -> np.ndarray:
    mu_arr = np.asarray(mu, dtype=float)
    if not np.all(np.isfinite(mu_arr)):
        raise ValueError("mu must be finite")
    if not np.all((mu_arr > 0.0) & (mu_arr <= 1.0)):
        raise ValueError(f"downward (descending) mu must satisfy 0 < mu <= 1, got {mu!r}")
    return mu_arr


def _validated_upward_mu(mu) -> np.ndarray:
    mu_arr = np.asarray(mu, dtype=float)
    if not np.all(np.isfinite(mu_arr)):
        raise ValueError("mu must be finite")
    if not np.all((mu_arr >= -1.0) & (mu_arr < 0.0)):
        raise ValueError(f"upward (ascending) mu must satisfy -1 <= mu < 0, got {mu!r}")
    return mu_arr


def _validated_relative_azimuth(relative_azimuth) -> np.ndarray:
    az_arr = np.asarray(relative_azimuth, dtype=float)
    if not np.all(np.isfinite(az_arr)):
        raise ValueError("relative_azimuth must be finite")
    return az_arr


def _validated_grid(grid) -> MultilayerElementGrid:
    if not isinstance(grid, MultilayerElementGrid):
        raise ValueError(f"grid must be a MultilayerElementGrid, got {type(grid)!r}")
    return grid


def layer_rt_scaled_phase_moments(profile, layer: int) -> np.ndarray:
    """The RT-scaled ("level D") phase moments `xk_rt` for physical
    layer `layer` (module docstring, "Effective layer phase function").

    Returns `_ZERO_SCATTERING_XK_RT` (`[0.0]`) for a zero-scattering
    layer, without calling `effective_scattering_phase_moments` (which
    would otherwise raise for zero total scattering).
    """
    ssa = float(profile.single_scattering_albedo[layer])
    if ssa <= 0.0:
        return _ZERO_SCATTERING_XK_RT
    xk_eff = effective_scattering_phase_moments(profile, layer)
    return apply_single_scattering_albedo_scaling(xk_eff, ssa)


def _layer_xk_rt_table(profile) -> list:
    return [layer_rt_scaled_phase_moments(profile, i) for i in range(profile.n_layers)]


@dataclass(frozen=True)
class MultilayerSingleScatteringDownward:
    """Exact atmospheric first-scattering intensity, descending
    direction, at every element boundary.

    There is no surface component for a downward-observed direction --
    surface-reflected radiance is inherently upward-propagating.

    Attributes
    ----------
    grid : MultilayerElementGrid
        The element grid this result was computed over. Reused
        unchanged.
    mu0 : float
        Direct-beam propagation-direction cosine.
    mu : numpy.ndarray
        Observed (descending) propagation-direction cosine(s), `>0`.
    relative_azimuth : numpy.ndarray
        `phi - phi0`, radians.
    boundary_intensity : numpy.ndarray, shape (n_element_boundaries,) + broadcast(mu, relative_azimuth)
        `boundary_intensity[0] == 0` exactly (T030H's own TOA boundary
        condition: no diffuse radiation entering from space).
    """

    grid: MultilayerElementGrid
    mu0: float
    mu: np.ndarray
    relative_azimuth: np.ndarray
    boundary_intensity: np.ndarray

    def intensity_at_physical_level(self, level: int):
        """`boundary_intensity` at physical level `level`'s own EXACT
        element-boundary index (T040C, never interpolated)."""
        idx = self.grid.element_boundary_index_for_physical_level(level)
        return self.boundary_intensity[idx]


@dataclass(frozen=True)
class MultilayerSingleScatteringUpward:
    """Exact first-order intensity, ascending direction, at every
    element boundary -- ATMOSPHERIC single scattering and the direct
    surface-reflected term kept as two structurally SEPARATE fields
    (this task's own instructions 9-11/31).

    Attributes
    ----------
    grid : MultilayerElementGrid
    mu0 : float
    mu : numpy.ndarray
        Observed (ascending) propagation-direction cosine(s), `<0`.
    relative_azimuth : numpy.ndarray
    atmospheric_boundary_intensity : numpy.ndarray
        Component (A): atmosphere-only single scattering.
        `atmospheric_boundary_intensity[-1] == 0` exactly (no surface
        term to seed an upward field at BOA) -- INDEPENDENT of `rho`.
    direct_surface_boundary_intensity : numpy.ndarray
        Component (B): the direct solar beam reflected ONCE by the
        Lambertian surface (`profile.surface.albedo`), propagated
        upward. Contains no diffuse-surface-reflection or multiple-
        scattering contribution (this task's own instruction 11).
    """

    grid: MultilayerElementGrid
    mu0: float
    mu: np.ndarray
    relative_azimuth: np.ndarray
    atmospheric_boundary_intensity: np.ndarray
    direct_surface_boundary_intensity: np.ndarray

    @property
    def total_first_order_boundary_intensity(self) -> np.ndarray:
        """`atmospheric_boundary_intensity + direct_surface_boundary_
        intensity` -- the FULL first-order field (single-scattered
        atmosphere + one direct-surface reflection). Explicitly NOT
        called "total radiance": no second-order or higher photon exists
        anywhere in this module (this task's own instruction 31)."""
        return self.atmospheric_boundary_intensity + self.direct_surface_boundary_intensity

    def atmospheric_intensity_at_physical_level(self, level: int):
        idx = self.grid.element_boundary_index_for_physical_level(level)
        return self.atmospheric_boundary_intensity[idx]

    def direct_surface_intensity_at_physical_level(self, level: int):
        idx = self.grid.element_boundary_index_for_physical_level(level)
        return self.direct_surface_boundary_intensity[idx]

    def total_first_order_intensity_at_physical_level(self, level: int):
        idx = self.grid.element_boundary_index_for_physical_level(level)
        return self.total_first_order_boundary_intensity[idx]


def multilayer_downward_single_scattering(
    grid: MultilayerElementGrid, mu, mu0: float, relative_azimuth
) -> MultilayerSingleScatteringDownward:
    """Exact atmospheric first-scattering intensity, descending
    direction, at every element boundary of `grid` (module docstring,
    "Local closed forms and recurrences").

    Parameters
    ----------
    grid : MultilayerElementGrid
    mu : array_like
        Observed (descending) propagation-direction cosine(s), `0 < mu <= 1`.
    mu0 : float
        Direct-beam propagation-direction cosine, `0 < mu0 <= 1`.
    relative_azimuth : array_like
        `phi - phi0`, radians.

    Returns
    -------
    MultilayerSingleScatteringDownward
    """
    grid = _validated_grid(grid)
    mu_arr = _validated_downward_mu(mu)
    mu0_val = _validated_mu0(mu0)
    az_arr = _validated_relative_azimuth(relative_azimuth)

    profile = grid.profile
    xk_rt_table = _layer_xk_rt_table(profile)

    shape = np.broadcast_shapes(mu_arr.shape, az_arr.shape)
    boundaries = np.zeros((grid.n_elements + 1,) + shape, dtype=float)
    current = np.zeros(shape, dtype=float)  # I_dn(TOA) = 0

    for j in range(grid.n_elements):
        tau_a = float(grid.tau_element_boundary[j])
        delta_tau = float(grid.element_delta_tau_ext[j])
        layer = int(grid.element_parent_layer[j])
        xk_rt = xk_rt_table[layer]

        layer_source = np.exp(-tau_a / mu0_val) * exact_single_scattering_boa_downward(
            mu_arr, mu0_val, az_arr, delta_tau, xk_rt
        )
        current = current * np.exp(-delta_tau / mu_arr) + layer_source
        boundaries[j + 1] = current

    boundaries.setflags(write=False)

    return MultilayerSingleScatteringDownward(
        grid=grid,
        mu0=mu0_val,
        mu=mu_arr,
        relative_azimuth=az_arr,
        boundary_intensity=boundaries,
    )


def multilayer_upward_single_scattering(
    grid: MultilayerElementGrid, mu, mu0: float, relative_azimuth
) -> MultilayerSingleScatteringUpward:
    """Exact first-order intensity, ascending direction, at every
    element boundary of `grid` -- atmospheric single scattering (module
    docstring, "Local closed forms and recurrences") and the direct
    surface-reflected term (module docstring, "Direct surface first-
    order term") kept as two separate result fields.

    Parameters
    ----------
    grid : MultilayerElementGrid
    mu : array_like
        Observed (ascending) propagation-direction cosine(s), `-1 <= mu < 0`.
    mu0 : float
        Direct-beam propagation-direction cosine, `0 < mu0 <= 1`.
    relative_azimuth : array_like
        `phi - phi0`, radians.

    Returns
    -------
    MultilayerSingleScatteringUpward
    """
    grid = _validated_grid(grid)
    mu_arr = _validated_upward_mu(mu)
    mu0_val = _validated_mu0(mu0)
    az_arr = _validated_relative_azimuth(relative_azimuth)

    profile = grid.profile
    xk_rt_table = _layer_xk_rt_table(profile)

    shape = np.broadcast_shapes(mu_arr.shape, az_arr.shape)
    mup_arr = -mu_arr

    boundaries = np.zeros((grid.n_elements + 1,) + shape, dtype=float)
    current = np.zeros(shape, dtype=float)  # I_up_atm(BOA) = 0 -- no surface term
    boundaries[grid.n_elements] = current

    for j in range(grid.n_elements - 1, -1, -1):
        tau_a = float(grid.tau_element_boundary[j])
        delta_tau = float(grid.element_delta_tau_ext[j])
        layer = int(grid.element_parent_layer[j])
        xk_rt = xk_rt_table[layer]

        layer_source = np.exp(-tau_a / mu0_val) * exact_single_scattering_toa_upward(
            mu_arr, mu0_val, az_arr, delta_tau, xk_rt
        )
        current = current * np.exp(-delta_tau / mup_arr) + layer_source
        boundaries[j] = current

    boundaries.setflags(write=False)

    # Direct-surface first-order term (module docstring, "Direct surface
    # first-order term") -- reused UNCHANGED from T030J/Step-89 at m=0.
    rho = profile.surface.albedo
    tau0 = profile.tau_total
    tau_boundary_col = grid.tau_element_boundary.reshape((-1,) + (1,) * mup_arr.ndim)
    mup_broadcast = np.broadcast_to(mup_arr, shape)
    direct_surface = direct_surface_warm_start_upward(0, rho, mu0_val, tau0, tau_boundary_col, mup_broadcast)
    direct_surface = np.array(direct_surface, copy=True)
    direct_surface.setflags(write=False)

    return MultilayerSingleScatteringUpward(
        grid=grid,
        mu0=mu0_val,
        mu=mu_arr,
        relative_azimuth=az_arr,
        atmospheric_boundary_intensity=boundaries,
        direct_surface_boundary_intensity=direct_surface,
    )
