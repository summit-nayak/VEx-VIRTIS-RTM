"""Exactly one complete Gauss-Seidel sweep (downward -> BOA Lambertian
boundary -> upward) for one Fourier order, for the homogeneous Korkin
single-layer benchmark (T030L3, TASK_QUEUE.md, DECISIONS.md D028).

**Exactly one sweep. No iteration driver.** This module performs one
downward pass, one BOA boundary update, and one upward pass, then
returns. It does NOT implement `for itr in range(nit)`, convergence
monitoring, fixed-point stopping, the `nit=10` benchmark loop, a direct
linear-system solver, or any benchmark comparison -- all of that is
T030L4's scope.

Coordinate convention (T030, DECISIONS.md D011 onward -- restated by
every prior T030 module):

    tau = 0       TOA, tau = tau0    BOA, tau increasing downward
    mu < 0        ascending / upward-propagating / TOA-observed
    mu > 0        descending / downward-propagating / BOA-observed
    mu0 = cos(SZA) > 0   downward direct-beam propagation cosine
    xk_rt                T030G level-D (omega0/2-scaled) moments ONLY

-------------------------------------------------------------------------
Discrete state (T030L0/D025 item 1, restated here for this module's own
concrete data structure)
-------------------------------------------------------------------------

For one Fourier order `m`: two arrays, `I_down`/`I_up`, each shape
`(nlr+1, ng1)` (T030E interfaces x T030C per-hemisphere magnitudes).
Row `0` = TOA, row `nlr` = BOA. Column `j` is keyed to
`quadrature.mu_hemisphere[j]` -- `I_down[:, j]` is the descending
direction `+mu_hemisphere[j]`, `I_up[:, j]` is the ascending direction
`-mu_hemisphere[j]` -- **identical convention to T030L2's own
`FourierSingleScatteringSeed`** (D027), so a T030L2 seed's `I_down`/
`I_up` fields may be passed directly as this module's own
`I_down_in`/`I_up_in` arguments.

-------------------------------------------------------------------------
Explicit mu_full <-> (I_up, I_down) packing (this task's instruction 2)
-------------------------------------------------------------------------

T030L1's diffuse scattering operator `W` acts on an intensity vector
ordered exactly like T030C's `quadrature.mu_full` (D013:
``mu_full = concatenate((-mu_hemisphere[::-1], mu_hemisphere))`` --
ascending block **reversed**, descending block in `mu_hemisphere`'s own
order). This is **not** index-aligned with the `mu_hemisphere`-keyed
`(I_up, I_down)` representation above (T030L1/D026's own finding,
reconfirmed here): `mu_full[k]` for `k < ng1` equals
`-mu_hemisphere[ng1-1-k]`, not `-mu_hemisphere[k]`.

`pack_to_mu_full`/`unpack_from_mu_full` below implement this mapping
explicitly, by directly mirroring T030C's own documented construction
(not an independently-invented convention) -- verified in
`tests/korkin/test_gauss_seidel_sweep.py` with unique sentinel values
(each node's own signed `mu` value used as its own sentinel payload),
confirming `pack_to_mu_full(-mu_hemisphere, mu_hemisphere, q) ==
q.mu_full` exactly, and an exact round-trip identity. This project's
own ordering is used throughout -- the published listing's `T`/`R`
block-reuse trick (which relies on a *different* index alignment,
D026) is never invoked here.

-------------------------------------------------------------------------
Local (per-layer) first-order term vs. element-integrated diffuse term
(this task's "CRITICAL BOOKKEEPING CLARIFICATION" and instruction 3/5)
-------------------------------------------------------------------------

Each layer update contains three, and only three, additive
contributions -- never conflated:

**A. Attenuated inherited intensity**: ``I(tau_a, mu) * exp(-delta_tau/|mu|)``.

**B. Exact local first-order (direct-solar) contribution**, generated
*only* within `[tau_a, tau_b]` and delivered to the far interface --
**not** T030L2's own whole-atmosphere seed (using that directly here
would double-count everything already carried by term A). Exactly
T030I's own already-validated per-layer trick (D022), generalized to
Fourier order `m` via T030L2's own closed forms evaluated at the
*local* layer thickness `delta_tau` (not the interface's absolute
depth), then attenuated by the beam's already-accumulated
`exp(-tau_a/mu0)`:

    downward: exp(-tau_a/mu0) * atmosphere_single_scattering_fourier_downward(mu, mu0, m, delta_tau, xk_rt)
    upward:   exp(-tau_a/mu0) * atmosphere_single_scattering_fourier_upward(mu, mu0, m, 0.0, delta_tau, xk_rt)

(the upward call's own `tau=0, tau0=delta_tau` reduces algebraically to
T030H's own upward-TOA closed form for a slab of thickness `delta_tau`,
exactly as required -- see T030L2/D027's own "at tau=0 reduces to
T030H" identity, reused here at the per-layer scale). Reusing T030L2's
already-`expm1`-stabilized functions this way means **no new
subtractive cancellation near `mu ~= mu0` is introduced** (this task's
instruction 3).

**C. Element-integrated diffuse re-scattering contribution**
(T030L0/D025 item 3's frozen source-integration rule): the diffuse
source `J = W @ I` (T030L1) is treated as constant across the thin
layer, equal to the arithmetic mean of its values at the layer's own
two boundary interfaces, `J_bar = 0.5*(J_a + J_b)`, then integrated
exactly via the standard extinction kernel:

    (1 - exp(-delta_tau/|mu|)) * J_bar

**Bookkeeping invariant, verified explicitly in tests (this task's
instruction 12)**: with `W` identically zero (diffuse re-scattering
disabled) but `xk_rt` nonzero (term B active), one full sweep started
from T030L2's own seed reproduces that seed EXACTLY at every interface
-- confirming term B is neither lost (by the attenuation/overwrite in
term A) nor double-counted (by also adding the complete T030L2 field
on top).

-------------------------------------------------------------------------
Gauss-Seidel update ordering (this task's instructions 6-8)
-------------------------------------------------------------------------

**Downward sweep** (TOA -> BOA, `i = 0 .. nlr-1` updates `I_down[i+1,
:]` from `I_down[i, :]`): at the point layer `i` is processed,
`I_down[i, :]` has *already* been overwritten by this same downward
sweep's own previous step (or is the fixed TOA boundary `0` at `i=0`);
`I_down[i+1, :]` is still the input/previous-iteration value (about to
be overwritten); `I_up[i, :]` and `I_up[i+1, :]` are **both** still the
input/previous-iteration value, because the upward sweep for this same
complete sweep has not run yet. The private working array is
overwritten in place (`I_down[i+1, :] = ...`) so the very next layer
sees the fresh value immediately -- true Gauss-Seidel reuse, not
Jacobi-style simultaneous updates (this task's instruction 9 provides
an explicit negative-control test proving this in-place reuse is
load-bearing, not merely documented).

**BOA Lambertian boundary** (applied once, between the two sweeps):
`m=0` only, using the just-completed downward sweep's own fresh
`I_down[nlr, :]` and T030J's already-validated direct-beam term; `m>0`
sets `I_up[nlr, :] = 0` exactly (a Lambertian BRDF has no azimuthal
dependence beyond `m=0`, T030L0/D025 item 6).

**Upward sweep** (BOA -> TOA, `i = nlr-1 .. 0` updates `I_up[i, :]`
from `I_up[i+1, :]`): `I_up[i+1, :]` has already been overwritten by
this same upward sweep's own previous step (or is the just-set BOA
boundary value at `i=nlr-1`); `I_up[i, :]` is still the input/
previous-iteration value (about to be overwritten); `I_down[i, :]` and
`I_down[i+1, :]` are **both** already the fresh, fully-updated values
from this same complete sweep's own downward pass (which ran to
completion before the upward sweep began) -- this is precisely what
this task calls the intentionally hybrid/asymmetric character of one
complete sweep: downward updates happen first, and the upward sweep
immediately benefits from the newest downward solution throughout, not
merely at the boundary.
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np

from venus_rt.rt.korkin_single_layer.diffuse_scattering_operator import (
    apply_diffuse_scattering_operator,
)
from venus_rt.rt.korkin_single_layer.direct_beam_surface_reflection import (
    _validated_rho,
    direct_beam_lambertian_reflection_boa,
)
from venus_rt.rt.korkin_single_layer.fourier_single_scattering import (
    atmosphere_single_scattering_fourier_downward,
    atmosphere_single_scattering_fourier_upward,
)
from venus_rt.rt.korkin_single_layer.optical_depth_grid import ElementLayerGrid
from venus_rt.rt.korkin_single_layer.phase_moment_scaling import _validated_1d_finite
from venus_rt.rt.korkin_single_layer.quadrature import DoubleGaussQuadrature
from venus_rt.rt.korkin_single_layer.single_scattering import _validated_mu0

__all__ = [
    "GaussSeidelSweepResult",
    "pack_to_mu_full",
    "unpack_from_mu_full",
    "one_gauss_seidel_sweep",
]


def _validated_fourier_order(m) -> int:
    if isinstance(m, bool) or not isinstance(m, (int, np.integer)):
        raise ValueError(f"m must be a plain (non-bool) integer, got {m!r}")
    if m < 0:
        raise ValueError(f"m must be >= 0, got {m!r}")
    return int(m)


def _validated_quadrature(quadrature) -> DoubleGaussQuadrature:
    if not isinstance(quadrature, DoubleGaussQuadrature):
        raise ValueError(f"quadrature must be a DoubleGaussQuadrature (T030C), got {type(quadrature)!r}")
    return quadrature


def _validated_grid(grid) -> ElementLayerGrid:
    if not isinstance(grid, ElementLayerGrid):
        raise ValueError(f"grid must be an ElementLayerGrid (T030E), got {type(grid)!r}")
    return grid


def pack_to_mu_full(I_up_row, I_down_row, quadrature: DoubleGaussQuadrature) -> np.ndarray:
    """Pack one `mu_hemisphere`-keyed direction row-pair
    (`I_up_row[j]` at `-mu_hemisphere[j]`, `I_down_row[j]` at
    `+mu_hemisphere[j]`) into a single vector ordered exactly like
    `quadrature.mu_full` (this task's instruction 2).

    Directly mirrors T030C's own documented construction,
    ``mu_full = concatenate((-mu_hemisphere[::-1], mu_hemisphere))``
    (D013) -- the ascending block is `I_up_row` **reversed**, the
    descending block is `I_down_row` unchanged.

    Parameters
    ----------
    I_up_row, I_down_row : array_like, shape ``(ng1,)``
    quadrature : DoubleGaussQuadrature
        Only `ng1` is used, to validate shapes; never mutated.

    Returns
    -------
    numpy.ndarray, shape ``(2*ng1,)``
        A new array (inputs never mutated).
    """
    quadrature = _validated_quadrature(quadrature)
    up_arr = np.asarray(I_up_row, dtype=float)
    down_arr = np.asarray(I_down_row, dtype=float)
    ng1 = quadrature.ng1
    if up_arr.shape != (ng1,):
        raise ValueError(f"I_up_row must have shape ({ng1},), got {up_arr.shape!r}")
    if down_arr.shape != (ng1,):
        raise ValueError(f"I_down_row must have shape ({ng1},), got {down_arr.shape!r}")
    return np.concatenate((up_arr[::-1], down_arr))


def unpack_from_mu_full(vector, quadrature: DoubleGaussQuadrature):
    """Inverse of `pack_to_mu_full` -- split a `mu_full`-ordered vector
    back into `mu_hemisphere`-keyed `(I_up_row, I_down_row)` (this
    task's instruction 2). Exact round-trip with `pack_to_mu_full`
    (verified in tests with unique sentinel values).

    Parameters
    ----------
    vector : array_like, shape ``(2*ng1,)``
    quadrature : DoubleGaussQuadrature
        Only `ng1` is used; never mutated.

    Returns
    -------
    (numpy.ndarray, numpy.ndarray)
        `(I_up_row, I_down_row)`, each shape ``(ng1,)`` -- new arrays,
        never views that alias a mutable caller array in a way that
        would let a caller silently corrupt `vector`.
    """
    quadrature = _validated_quadrature(quadrature)
    vec_arr = np.asarray(vector, dtype=float)
    ng1 = quadrature.ng1
    if vec_arr.shape != (2 * ng1,):
        raise ValueError(f"vector must have shape ({2 * ng1},), got {vec_arr.shape!r}")
    I_up_row = np.array(vec_arr[:ng1][::-1], copy=True)
    I_down_row = np.array(vec_arr[ng1:], copy=True)
    return I_up_row, I_down_row


@dataclass(frozen=True)
class GaussSeidelSweepResult:
    """The state after exactly one complete Gauss-Seidel sweep
    (downward -> BOA -> upward) for one Fourier order (this task's
    instruction 1).

    Attributes
    ----------
    m : int
    I_down : numpy.ndarray, shape ``(nlr+1, ng1)``
        ``I_down[0, :] == 0`` exactly (TOA).
    I_up : numpy.ndarray, shape ``(nlr+1, ng1)``
        ``I_up[nlr, :]`` set by the BOA Lambertian boundary (this
        task's instruction 7) -- exactly `0` for `m>0` or `rho=0`.
    """

    m: int
    I_down: np.ndarray
    I_up: np.ndarray


def one_gauss_seidel_sweep(
    quadrature: DoubleGaussQuadrature,
    grid: ElementLayerGrid,
    m,
    mu0,
    xk_rt,
    W,
    rho,
    I_down_in,
    I_up_in,
) -> GaussSeidelSweepResult:
    """Perform exactly one complete Gauss-Seidel sweep (downward -> BOA
    Lambertian boundary -> upward) for one Fourier order `m` (this
    task's core objective). **No iteration driver** -- call this once;
    T030L4 is responsible for any repeated invocation.

    Parameters
    ----------
    quadrature : DoubleGaussQuadrature
        T030C double-Gauss quadrature. Never mutated.
    grid : ElementLayerGrid
        T030E optical-depth grid. Never mutated.
    m : int
        Fourier order, ``>= 0``.
    mu0 : float
        Direct-beam propagation-direction cosine, ``0 < mu0 <= 1``.
    xk_rt : array_like, 1-D
        Single-scattering-albedo-scaled (T030G level-D) Legendre
        moments -- used ONLY for the local first-order layer term (see
        module docstring). Never mutated.
    W : array_like, shape ``(2*ng1, 2*ng1)``
        The diffuse scattering operator for this SAME Fourier order
        `m` (T030L1, `build_diffuse_scattering_operator_rt(quadrature,
        m, xk_rt)`), passed in explicitly rather than rebuilt
        internally -- this both avoids rebuilding `W` on every sweep
        (T030L4 will build it once per Fourier order) and permits an
        explicit, test-only zero-`W` injection to isolate the local
        first-order term from diffuse re-scattering (this task's
        instruction 12) without conflating that with the unrelated
        physical limit `omega0=0` (which would also zero the local
        term). **Production callers must build `W` from the SAME `m`
        and `xk_rt` passed here** -- this function cannot verify that
        correspondence itself. Never mutated.
    rho : float
        Lambertian surface albedo, ``0 <= rho <= 1``.
    I_down_in, I_up_in : array_like, shape ``(nlr+1, ng1)``
        The input state (e.g. T030L2's own `FourierSingleScatteringSeed
        .I_down`/`.I_up`, or a previous sweep's `GaussSeidelSweepResult
        .I_down`/`.I_up`). **Never mutated** -- private working copies
        are made internally and updated sequentially in place to
        implement true Gauss-Seidel semantics (this task's instruction
        1).

    Returns
    -------
    GaussSeidelSweepResult
    """
    quadrature = _validated_quadrature(quadrature)
    grid = _validated_grid(grid)
    m = _validated_fourier_order(m)
    mu0_val = _validated_mu0(mu0)
    xk_rt_arr = _validated_1d_finite(xk_rt, "xk_rt")
    rho_val = _validated_rho(rho)

    ng1 = quadrature.ng1
    nlr = grid.nlr

    W_arr = np.asarray(W, dtype=float)
    if W_arr.shape != (2 * ng1, 2 * ng1):
        raise ValueError(f"W must have shape ({2 * ng1}, {2 * ng1}), got {W_arr.shape!r}")
    if not np.all(np.isfinite(W_arr)):
        raise ValueError("W must be finite")

    I_down_in_arr = np.asarray(I_down_in, dtype=float)
    I_up_in_arr = np.asarray(I_up_in, dtype=float)
    expected_shape = (nlr + 1, ng1)
    if I_down_in_arr.shape != expected_shape:
        raise ValueError(f"I_down_in must have shape {expected_shape}, got {I_down_in_arr.shape!r}")
    if I_up_in_arr.shape != expected_shape:
        raise ValueError(f"I_up_in must have shape {expected_shape}, got {I_up_in_arr.shape!r}")
    if not np.all(np.isfinite(I_down_in_arr)) or not np.all(np.isfinite(I_up_in_arr)):
        raise ValueError("I_down_in/I_up_in must be finite")

    mu_h = quadrature.mu_hemisphere  # read-only use
    tau_b_arr = grid.tau_boundaries  # read-only use
    tau0_val = grid.tau0

    # Private working copies -- never mutate caller-owned arrays.
    I_down = np.array(I_down_in_arr, dtype=float, copy=True)
    I_up = np.array(I_up_in_arr, dtype=float, copy=True)

    # Enforce the exact TOA diffuse boundary condition (this task's
    # instruction 6) regardless of whatever was passed in at row 0.
    I_down[0, :] = 0.0

    def diffuse_source_at(i: int):
        """J = W @ I at interface i, in mu_hemisphere-keyed
        (up, down) form, reading the CURRENT (possibly just-updated)
        working arrays -- this is what makes the caller's choice of
        *when* to call this function (before/after an update)
        semantically meaningful (Gauss-Seidel vs. stale reuse)."""
        vec = pack_to_mu_full(I_up[i, :], I_down[i, :], quadrature)
        J_full = apply_diffuse_scattering_operator(W_arr, vec)
        return unpack_from_mu_full(J_full, quadrature)

    # --- Downward sweep: TOA -> BOA ---
    for i in range(nlr):
        tau_a = float(tau_b_arr[i])
        delta_tau = float(tau_b_arr[i + 1] - tau_b_arr[i])

        _, J_a_down = diffuse_source_at(i)  # I_down[i,:] fresh (this sweep); I_up[i,:] stale (prev iter)
        _, J_b_down = diffuse_source_at(i + 1)  # I_down[i+1,:] stale (prev iter); I_up[i+1,:] stale (prev iter)
        J_bar_down = 0.5 * (J_a_down + J_b_down)

        local_ss = np.exp(-tau_a / mu0_val) * atmosphere_single_scattering_fourier_downward(
            mu_h, mu0_val, m, delta_tau, xk_rt_arr
        )
        attenuation = np.exp(-delta_tau / mu_h)

        I_down[i + 1, :] = I_down[i, :] * attenuation + local_ss + (1.0 - attenuation) * J_bar_down

    # --- BOA Lambertian boundary (this task's instruction 7) ---
    if m == 0 and rho_val > 0.0:
        diffuse_flux_term = 2.0 * rho_val * np.sum(quadrature.w_hemisphere * mu_h * I_down[nlr, :])
        direct_term = direct_beam_lambertian_reflection_boa(rho_val, mu0_val, tau0_val)
        I_up[nlr, :] = diffuse_flux_term + direct_term  # isotropic: identical for every column
    else:
        I_up[nlr, :] = 0.0

    # --- Upward sweep: BOA -> TOA ---
    for i in range(nlr - 1, -1, -1):
        tau_a = float(tau_b_arr[i])
        delta_tau = float(tau_b_arr[i + 1] - tau_b_arr[i])

        J_a_up, _ = diffuse_source_at(i)  # I_up[i,:] stale (prev iter); I_down[i,:] already fresh (this sweep's downward pass)
        J_b_up, _ = diffuse_source_at(i + 1)  # I_up[i+1,:] fresh (this upward sweep, or the BOA seed); I_down[i+1,:] fresh
        J_bar_up = 0.5 * (J_a_up + J_b_up)

        local_ss = np.exp(-tau_a / mu0_val) * atmosphere_single_scattering_fourier_upward(
            -mu_h, mu0_val, m, 0.0, delta_tau, xk_rt_arr
        )
        attenuation = np.exp(-delta_tau / mu_h)

        I_up[i, :] = I_up[i + 1, :] * attenuation + local_ss + (1.0 - attenuation) * J_bar_up

    return GaussSeidelSweepResult(m=m, I_down=I_down, I_up=I_up)
