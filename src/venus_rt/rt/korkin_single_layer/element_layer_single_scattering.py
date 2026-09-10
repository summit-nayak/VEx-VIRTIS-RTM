"""Atmosphere-only element-layer propagation of single-scattered
intensity at optical-depth interfaces, for the homogeneous Korkin
single-layer benchmark (T030I, TASK_QUEUE.md, DECISIONS.md D022).

**Atmosphere only.** No surface term of any kind (Lambertian or
otherwise) is present — that remains T030J's scope. No Fourier
decomposition, associated-Legendre scattering matrix, multiple-scattering
source term, or Gauss-Seidel iteration exists here — those are T030K/L/M.

Coordinate convention (T030, DECISIONS.md D011/D012/D017/D018/D020/D021 —
the same convention restated by every prior T030 module):

    tau = 0       TOA, tau = tau0    BOA, tau increasing downward
    mu < 0        ascending / upward-propagating / TOA-observed
    mu > 0        descending / downward-propagating / BOA-observed
    mu0 = cos(SZA) > 0   downward direct-beam propagation cosine
    xk_rt                T030G level-D (omega0/2-scaled) moments ONLY

-------------------------------------------------------------------------
IMPORTANT SCIENTIFIC CLARIFICATION (this task's explicit instruction,
DECISIONS.md D022 -- supersedes T030B/D012's original framing)
-------------------------------------------------------------------------

T030B (D012) originally described this subtask as demonstrating
"convergence to [T030H's] closed-form solution as layer count increases"
-- implying an ordinary numerical-discretisation convergence study with a
nonzero truncation error shrinking at some order in `nlr`. **This is
superseded.** For a *homogeneous* atmosphere with a purely analytic
single-scattering source (no approximation anywhere in the per-layer
integral), splitting the formal integral `integral(0,tau0)` into
`sum_i integral(tau_i, tau_i+1)` over any partition is an **exact**
algebraic identity, not an approximation -- there is no discretisation
error to converge away, at any `nlr`. This is verified below both
analytically (the per-layer closed form is derived directly from T030H's
own exact formula, not from any linearised or truncated approximation)
and numerically (`tests/korkin/test_element_layer_single_scattering.py`,
`nlr` from 1 to 1000: observed endpoint deviation from T030H's exact
whole-atmosphere result grows only as `O(nlr * eps)`, the ordinary
floating-point accumulation bound for summing `nlr` terms -- not as any
positive power of `1/nlr`, which a genuine truncation error would show).
The correct validation target is therefore **element-partition
invariance / exact agreement with T030H**, not a Richardson convergence
order -- and `venus_rt.validation.convergence.richardson_observed_order`
is deliberately NOT used here (this task's own instruction 6: "do not
force the Richardson-order utility onto an exact partition of an
analytic integral").

-------------------------------------------------------------------------
Recurrence derivation (TASK_QUEUE.md T030I instruction 1 -- derived here
from the formal RTE integral, not copied from upstream `gsit` structure)
-------------------------------------------------------------------------

For a layer spanning `[tau_a, tau_b]`, `delta_tau = tau_b - tau_a`, the
single-scattering source at absolute depth `t` (measured from the true
TOA, not from the layer's own top) is, exactly as in T030H,

    J(t, mu, phi) = p_rt(cosTheta) * exp(-t / mu0)

**(C) Direct-beam depth factor.** Writing `t = tau_a + s`, `s in
[0, delta_tau]`, the direct-beam attenuation splits as
`exp(-t/mu0) = exp(-tau_a/mu0) * exp(-s/mu0)` -- the `exp(-tau_a/mu0)`
factor is the beam's *already-accumulated* attenuation on reaching the
top of this layer, distinct from the layer-local `exp(-s/mu0)` the
in-layer integral itself produces. Losing this factor (i.e. treating
every layer as though it begins at TOA, `tau_a=0`) is exactly the
indexing/physics bug this task's instruction 8 asks to be tested for.

**(A) Boundary-attenuation + (B) layer-local source, downward
(mu > 0).** The standard formal solution across the layer is

    I(tau_b, mu) = I(tau_a, mu) * exp(-delta_tau/mu)      [A: inherited, attenuated]
                 + integral(tau_a, tau_b) J(t,mu) * exp(-(tau_b-t)/mu) dt/mu   [B: layer-local]

Substituting `t = tau_a + s` into the layer-local integral and comparing
directly against T030H's own downward closed form
(`exact_single_scattering_boa_downward`, derived in D021 as
`integral(0, tau0') J(s) * exp(-(tau0'-s)/mu) ds/mu` for a homogeneous
slab of thickness `tau0'` with the direct beam *starting fresh* at the
slab's own top) shows the layer-local integral here is **exactly**
`exp(-tau_a/mu0)` times T030H's own downward function evaluated with
`tau0' = delta_tau` (worked out algebraically in DECISIONS.md D022, not
merely asserted -- the elementary exponential integral
`integral(0,delta_tau) exp(s*k) ds` from T030H's own derivation appears
verbatim here with `tau0' -> delta_tau`). Hence:

    I(tau_b, mu) = I(tau_a, mu) * exp(-delta_tau/mu)
                 + exp(-tau_a/mu0) * exact_single_scattering_boa_downward(
                       mu, mu0, relative_azimuth, delta_tau, xk_rt)

with boundary condition `I(0, mu>0) = 0` (T030H's own TOA boundary
condition, BENCHMARK_SPEC.md Section 1). This directly reuses T030H's
already-derived, already-numerically-stable closed form -- including its
own `mu -> mu0` stabilisation -- rather than reintroducing the naive
subtractive expression at the element-layer scale (this task's
instruction 3).

**Upward (mu < 0, mup = -mu), symmetric derivation.** By the same
substitution and comparison against T030H's upward closed form:

    I(tau_a, mu) = I(tau_b, mu) * exp(-delta_tau/mup)
                 + exp(-tau_a/mu0) * exact_single_scattering_toa_upward(
                       mu, mu0, relative_azimuth, delta_tau, xk_rt)

with boundary condition `I(tau0, mu<0) = 0` (atmosphere-only: no surface
term to seed an upward field at BOA, this task's instruction 4 -- T030J's
scope, not implemented here). Note the *same* `exp(-tau_a/mu0)` prefactor
(the layer's TOA-side boundary optical depth), for the same physical
reason: the direct beam has always travelled from the true TOA, regardless
of which direction the scattered photon is later observed leaving in.

Both relations were verified algebraically against T030H's own worked
derivation (D021) and numerically (this task; see the validation
artifact) before being adopted as the production recurrence.
"""

from __future__ import annotations

import numpy as np

from venus_rt.rt.korkin_single_layer.optical_depth_grid import ElementLayerGrid
from venus_rt.rt.korkin_single_layer.single_scattering import (
    _validated_downward_mu,
    _validated_mu0,
    _validated_upward_mu,
    exact_single_scattering_boa_downward,
    exact_single_scattering_toa_upward,
)

__all__ = [
    "element_layer_downward_boundary_intensities",
    "element_layer_upward_boundary_intensities",
]


def _validated_grid(grid) -> ElementLayerGrid:
    if not isinstance(grid, ElementLayerGrid):
        raise ValueError(f"grid must be an ElementLayerGrid (T030E), got {type(grid)!r}")
    return grid


def _broadcast_shape(mu_arr: np.ndarray, az_arr: np.ndarray) -> tuple:
    return np.broadcast_shapes(mu_arr.shape, az_arr.shape)


def element_layer_downward_boundary_intensities(mu, mu0, relative_azimuth, grid, xk_rt):
    """Downward (descending, mu > 0) single-scattered atmospheric
    intensity at every element-layer boundary, TOA to BOA.

    Boundary condition: ``result[0] == 0`` exactly (T030H's own TOA
    boundary condition -- no diffuse radiation entering from space).

    Parameters
    ----------
    mu : array_like
        Observed propagation-direction cosine(s), strictly ``> 0``.
    mu0 : float
        Direct-beam propagation-direction cosine, ``0 < mu0 <= 1``.
    relative_azimuth : array_like
        ``phi - phi0``, radians.
    grid : ElementLayerGrid
        T030E element-layer optical-depth grid (``tau_boundaries[0]==0``
        TOA, ``tau_boundaries[nlr]==tau0`` BOA).
    xk_rt : array_like, 1-D
        Single-scattering-albedo-scaled ("RT-scaled", T030G level D)
        Legendre moments. **Not** the physical (level-C) ``xk`` -- see
        T030H's module docstring for the same contract, reused here
        unchanged (this task's instruction 11).

    Returns
    -------
    numpy.ndarray, shape ``(grid.nlr + 1,) + broadcast(mu, relative_azimuth)``
        ``result[0]`` is the TOA boundary (``tau=0``, exactly zero),
        ``result[grid.nlr]`` is the BOA boundary (``tau=tau0``). Index
        ``j`` corresponds exactly to ``grid.tau_boundaries[j]``.
    """
    grid = _validated_grid(grid)
    mu_arr = _validated_downward_mu(mu)
    mu0_val = _validated_mu0(mu0)
    az_arr = np.asarray(relative_azimuth, dtype=float)
    if not np.all(np.isfinite(az_arr)):
        raise ValueError("relative_azimuth must be finite")

    shape = _broadcast_shape(mu_arr, az_arr)
    boundaries = np.zeros((grid.nlr + 1,) + shape, dtype=float)
    current = np.zeros(shape, dtype=float)  # I(0, mu) = 0, T030H's own TOA boundary condition

    for i in range(grid.nlr):
        tau_a = float(grid.tau_boundaries[i])
        delta_tau = float(grid.layer_thickness[i])
        layer_source = np.exp(-tau_a / mu0_val) * exact_single_scattering_boa_downward(
            mu_arr, mu0_val, az_arr, delta_tau, xk_rt
        )
        current = current * np.exp(-delta_tau / mu_arr) + layer_source
        boundaries[i + 1] = current

    return boundaries


def element_layer_upward_boundary_intensities(mu, mu0, relative_azimuth, grid, xk_rt):
    """Upward (ascending, mu < 0) single-scattered atmospheric intensity
    at every element-layer boundary, BOA to TOA. **Atmosphere only -- no
    surface reflection** (T030J's scope; this task's instruction 4/12).

    Boundary condition: ``result[grid.nlr] == 0`` exactly (no surface
    term to seed an upward field at BOA).

    Parameters
    ----------
    mu : array_like
        Observed propagation-direction cosine(s), strictly ``< 0``.
    mu0 : float
        Direct-beam propagation-direction cosine, ``0 < mu0 <= 1``.
    relative_azimuth : array_like
        ``phi - phi0``, radians.
    grid : ElementLayerGrid
        T030E element-layer optical-depth grid.
    xk_rt : array_like, 1-D
        Single-scattering-albedo-scaled ("RT-scaled", T030G level D)
        Legendre moments. **Not** the physical (level-C) ``xk``.

    Returns
    -------
    numpy.ndarray, shape ``(grid.nlr + 1,) + broadcast(mu, relative_azimuth)``
        ``result[grid.nlr]`` is the BOA boundary (``tau=tau0``, exactly
        zero), ``result[0]`` is the TOA boundary (``tau=0``). Index ``j``
        corresponds exactly to ``grid.tau_boundaries[j]``.
    """
    grid = _validated_grid(grid)
    mu_arr = _validated_upward_mu(mu)
    mu0_val = _validated_mu0(mu0)
    az_arr = np.asarray(relative_azimuth, dtype=float)
    if not np.all(np.isfinite(az_arr)):
        raise ValueError("relative_azimuth must be finite")

    mup_arr = -mu_arr
    shape = _broadcast_shape(mu_arr, az_arr)
    boundaries = np.zeros((grid.nlr + 1,) + shape, dtype=float)
    current = np.zeros(shape, dtype=float)  # I(tau0, mu<0) = 0, no surface term (T030J's scope)
    boundaries[grid.nlr] = current

    for i in range(grid.nlr - 1, -1, -1):
        tau_a = float(grid.tau_boundaries[i])
        delta_tau = float(grid.layer_thickness[i])
        layer_source = np.exp(-tau_a / mu0_val) * exact_single_scattering_toa_upward(
            mu_arr, mu0_val, az_arr, delta_tau, xk_rt
        )
        current = current * np.exp(-delta_tau / mup_arr) + layer_source
        boundaries[i] = current

    return boundaries
