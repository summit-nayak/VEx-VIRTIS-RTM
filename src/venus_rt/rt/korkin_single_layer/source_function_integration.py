"""Source-function integration at an arbitrary (non-Gauss-node) viewing
direction, for one fixed Fourier order, from the completed T030L4
Gauss-node solution (T030M, TASK_QUEUE.md, DECISIONS.md D030).

**No Gauss-Seidel iteration is performed here.** This module consumes
an already-converged `GaussSeidelIterationResult` (T030L4) and computes
the RTE solution at a user-supplied direction cosine `mu` (which need
not, and generally does not, coincide with a T030C Gauss node) by
formal integration of the source function along the ray -- exactly
Korkin Sec. 3.6.2's own primary-source semantics (module docstring
below), never by interpolating the Gauss-node field.

Coordinate convention (T030, DECISIONS.md D011 onward -- restated by
every prior T030 module):

    tau = 0       TOA, tau = tau0    BOA, tau increasing downward
    mu < 0        ascending / upward-propagating / TOA-observed
    mu > 0        descending / downward-propagating / BOA-observed
    mu0 = cos(SZA) > 0   downward direct-beam propagation cosine
    xk_rt                T030G level-D (omega0/2-scaled) moments ONLY

-------------------------------------------------------------------------
Primary-source semantics (frozen; this task's governing instruction,
Korkin Sec. 3.6.2)
-------------------------------------------------------------------------

Once the RTE is solved at all Gauss directions and optical-depth
boundaries (T030L4), an arbitrary direction is solved by
source-function integration only: no further Gauss-Seidel iteration is
performed at that direction, scattering INTO the user direction comes
only from the already-known Gauss-node field, integration over `tau`
uses the same element-layer formal solution T030L3 already uses, and
the routine returns the exact single-scattering component separately
so a later Fourier accumulation (T030N) does not double-count first
order.

-------------------------------------------------------------------------
Three, and only three, additive layer contributions (mirroring
T030L3/D028's own bookkeeping, generalized to an arbitrary outgoing
`mu` instead of a Gauss node)
-------------------------------------------------------------------------

**A. Attenuated inherited intensity**: ``I(tau_a) * exp(-dtau/|mu|)``.

**B. Exact local first-order (direct-solar) contribution**, generated
only within the current layer and delivered to the far interface --
T030L2's own closed forms (`atmosphere_single_scattering_fourier_
downward`/`_upward`), evaluated at the LOCAL layer thickness `dtau`
(not the interface's absolute depth) and attenuated by
``exp(-tau_a/mu0)`` -- identical structure to
`gauss_seidel_sweep.one_gauss_seidel_sweep`'s own term B, evaluated
here at the arbitrary requested `mu` rather than a Gauss-node array
(both closed forms already accept an arbitrary `mu`, T030L2/D027 --
no new mathematics is introduced for this generalization).

**C. Element-integrated diffuse re-scattering contribution**: the
user-direction diffuse source `J_mid^m(mu)` (this module's own
`user_direction_scattering_row`/`gauss_field_layer_midpoints`, this
task's instructions 2/3), held constant across the thin layer at the
layer's own midpoint value, integrated exactly via the same extinction
kernel T030L3 uses: ``(1 - exp(-dtau/|mu|)) * J_mid``.

-------------------------------------------------------------------------
User-direction scattering row (this task's instruction 3)
-------------------------------------------------------------------------

For arbitrary user `mu` and each Gauss node `mu_full[j]` (T030C's full,
combined ascending+descending set):

    P_user,j^m = p_rt^m(mu, mu_full[j])      (T030K, phase_fourier_moment_rt_xk)
    W_user,j^m = w_full[j] * P_user,j^m      -- weight on the INCOMING node j, exactly
                                                  T030L1's own W_ij=w_j*P_ij convention
                                                  (D026), generalized to an arbitrary
                                                  row index instead of a Gauss-node row

For each layer midpoint (this task's instruction 2 -- the arithmetic
mean of the packed boundary fields, reusing T030L3's own verified
`pack_to_mu_full`, NOT a separately-averaged pair of already-scattered
`J` values -- the two are algebraically identical by linearity of the
scattering row, but this module follows the frozen instruction's own
order of operations so the code reads exactly as specified):

    I_mid_full[i, :] = 0.5 * (packed_boundary_field[i, :] + packed_boundary_field[i+1, :])
    J_mid[i] = sum_j W_user_j * I_mid_full[i, j]

This diffuse source row does NOT include the direct solar beam (this
task's instruction 3) -- the direct-solar first-order term remains
term B above, computed separately from T030L2's own closed forms, never
folded into `W_user`/`J_mid`.

-------------------------------------------------------------------------
Exact single-scattering bookkeeping (this task's instructions 5-7)
-------------------------------------------------------------------------

`I_single^m` at every boundary (not merely the requested TOA/BOA end)
is computed directly from the SAME whole-atmosphere closed forms
T030L2/T030H already validate
(`atmosphere_single_scattering_fourier_downward`/`_upward`), evaluated
at the arbitrary requested `mu` and the boundary's own absolute `tau` --
**atmosphere only, no surface term** (neither closed form accepts a
surface-albedo argument, T030L2/D027's own structural guarantee,
inherited unchanged here). `I_2plus = I_total - I_single` at every
boundary. Because `I_single` never includes any surface contribution,
subtracting it never removes surface-reflected radiation either (this
task's instruction 7's "IMPORTANT SURFACE BOOKKEEPING") -- for `m=0`
upward results, `I_2plus` legitimately retains the direct-solar beam
reflected by the surface and its subsequent atmospheric scattering, the
diffuse-Lambertian atmosphere-surface bookkeeping already carried by
the T030L4 Gauss field.

-------------------------------------------------------------------------
m=0 BOA surface boundary for the upward integration (this task's
instruction 6, reusing T030J/T030L3's own validated boundary
mathematics verbatim)
-------------------------------------------------------------------------

    I_surface = 2*rho * sum_j [w_hemisphere_j * mu_hemisphere_j * I_down_final(BOA, j)]
              + direct_beam_lambertian_reflection_boa(rho, mu0, tau0)

using the T030L4 `gs_result.I_down_final` row at BOA directly (the
already-converged Gauss-node field) -- this boundary is isotropic
(independent of the requested upward `mu`) by construction, matching
`one_gauss_seidel_sweep`'s own BOA update exactly. For `m>0`,
`I_total^m(BOA) = 0` exactly (a Lambertian BRDF has no azimuthal
dependence beyond `m=0`).

-------------------------------------------------------------------------
Test-only diffuse-source override (this task's instruction 11,
"first-order recovery gate")
-------------------------------------------------------------------------

Both integration functions accept an optional `W_user_row` parameter
(mirroring `one_gauss_seidel_sweep`'s own explicit `W` parameter,
T030L3/D028) so a test can inject an all-zero row to disable diffuse
re-scattering INTO the user direction while leaving the local
first-order term (B) and the independent `I_single` closed form fully
active -- isolating exactly the "first-order recovery" identity this
task's instruction 11 requires (`I_total == I_single`, i.e.
`I_2plus == 0`, for `rho=0`), without conflating that with the
unrelated physical limit `xk_rt=0` (instruction 12, which this module
does not special-case: `xk_rt=0` makes both `W_user_row` and the local
first-order term vanish naturally through the same formulas, not
through a separate code path).
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np

from venus_rt.rt.korkin_single_layer.direct_beam_surface_reflection import (
    _validated_rho,
    direct_beam_lambertian_reflection_boa,
)
from venus_rt.rt.korkin_single_layer.fourier_single_scattering import (
    atmosphere_single_scattering_fourier_downward,
    atmosphere_single_scattering_fourier_upward,
)
from venus_rt.rt.korkin_single_layer.gauss_seidel_iteration import GaussSeidelIterationResult
from venus_rt.rt.korkin_single_layer.gauss_seidel_sweep import (
    _validated_fourier_order,
    _validated_grid,
    _validated_quadrature,
    pack_to_mu_full,
)
from venus_rt.rt.korkin_single_layer.optical_depth_grid import ElementLayerGrid
from venus_rt.rt.korkin_single_layer.phase_fourier import phase_fourier_moment_rt_xk
from venus_rt.rt.korkin_single_layer.phase_moment_scaling import _validated_1d_finite
from venus_rt.rt.korkin_single_layer.quadrature import DoubleGaussQuadrature
from venus_rt.rt.korkin_single_layer.single_scattering import _validated_mu0

__all__ = [
    "ArbitraryDirectionSourceIntegrationResult",
    "user_direction_scattering_row",
    "gauss_field_layer_midpoints",
    "layer_midpoint_diffuse_source",
    "source_function_integration_downward",
    "source_function_integration_upward",
    "arbitrary_direction_source_function_integration",
]

_MU_DOMAIN_ATOL = 1e-12


def _validated_user_mu(mu) -> float:
    if isinstance(mu, bool) or not isinstance(mu, (int, float, np.integer, np.floating)):
        raise ValueError(f"mu must be a plain (non-bool) real scalar, got {mu!r}")
    mu_val = float(mu)
    if not np.isfinite(mu_val):
        raise ValueError(f"mu must be finite, got {mu!r}")
    if abs(mu_val) > 1.0 + _MU_DOMAIN_ATOL:
        raise ValueError(f"mu must lie in [-1, 1], got {mu!r}")
    if mu_val == 0.0:
        raise ValueError("mu must not be exactly 0 (horizon direction is not a valid viewing direction)")
    return mu_val


def _validated_gs_result(gs_result, quadrature: DoubleGaussQuadrature, grid: ElementLayerGrid, m: int) -> GaussSeidelIterationResult:
    if not isinstance(gs_result, GaussSeidelIterationResult):
        raise ValueError(
            f"gs_result must be a GaussSeidelIterationResult (T030L4), got {type(gs_result)!r}"
        )
    if gs_result.m != m:
        raise ValueError(f"gs_result.m ({gs_result.m!r}) does not match the requested m ({m!r})")
    expected_shape = (grid.nlr + 1, quadrature.ng1)
    for field_name in ("I_down_final", "I_up_final", "I_down_single", "I_up_single"):
        arr = getattr(gs_result, field_name)
        if arr.shape != expected_shape:
            raise ValueError(
                f"gs_result.{field_name} must have shape {expected_shape} "
                f"(grid.nlr+1, quadrature.ng1), got {arr.shape!r}"
            )
        if not np.all(np.isfinite(arr)):
            raise ValueError(f"gs_result.{field_name} must be finite")
    return gs_result


def user_direction_scattering_row(quadrature: DoubleGaussQuadrature, m, mu, xk_rt) -> np.ndarray:
    """`W_user,j^m = w_full[j] * p_rt^m(mu, mu_full[j])` (module
    docstring, "User-direction scattering row") -- this task's
    instruction 3, kept as its own testable function (instruction 4's
    independent-oracle validation targets exactly this row).

    Parameters
    ----------
    quadrature : DoubleGaussQuadrature
        T030C double-Gauss quadrature. `mu_full`/`w_full` are read;
        never mutated.
    m : int
        Fourier order, ``>= 0``.
    mu : float
        Arbitrary (not necessarily Gauss-node) requested viewing
        direction cosine, in ``[-1, 1]`` and ``!= 0``.
    xk_rt : array_like, 1-D
        Single-scattering-albedo-scaled (T030G level-D) Legendre
        moments.

    Returns
    -------
    numpy.ndarray, shape ``(2*ng1,)``
        Ordered exactly like `quadrature.mu_full`.
    """
    quadrature = _validated_quadrature(quadrature)
    m = _validated_fourier_order(m)
    mu_val = _validated_user_mu(mu)
    xk_rt_arr = _validated_1d_finite(xk_rt, "xk_rt")

    mu_full = quadrature.mu_full  # read-only use
    P_user = phase_fourier_moment_rt_xk(mu_val, mu_full, m, xk_rt_arr)
    return np.array(quadrature.w_full * P_user, dtype=float, copy=True)


def gauss_field_layer_midpoints(
    grid: ElementLayerGrid, quadrature: DoubleGaussQuadrature, gs_result: GaussSeidelIterationResult
) -> np.ndarray:
    """`I_mid_full[i, :]`, the T030L4-final accumulated Gauss field at
    every element-layer midpoint, packed into `mu_full` order (this
    task's instruction 2).

    For each layer `i = 0 .. nlr-1`:

        I_mid_full[i, :] = 0.5 * (packed(I_down_final[i], I_up_final[i])
                                   + packed(I_down_final[i+1], I_up_final[i+1]))

    using T030L3's own verified `pack_to_mu_full` (never re-derived).
    **Uses the final (post-`nit`-sweep) T030L4 field -- never the
    single-scattering seed** (`gs_result.I_down_final`/`I_up_final`,
    not `I_down_single`/`I_up_single`).

    Parameters
    ----------
    grid : ElementLayerGrid
        T030E optical-depth grid. Only `nlr` is used; never mutated.
    quadrature : DoubleGaussQuadrature
        T030C double-Gauss quadrature. Never mutated.
    gs_result : GaussSeidelIterationResult
        A completed T030L4 result. Never mutated.

    Returns
    -------
    numpy.ndarray, shape ``(nlr, 2*ng1)``
    """
    quadrature = _validated_quadrature(quadrature)
    grid = _validated_grid(grid)
    nlr = grid.nlr
    ng1 = quadrature.ng1

    packed_boundaries = np.empty((nlr + 1, 2 * ng1), dtype=float)
    for i in range(nlr + 1):
        packed_boundaries[i, :] = pack_to_mu_full(
            gs_result.I_up_final[i, :], gs_result.I_down_final[i, :], quadrature
        )

    return 0.5 * (packed_boundaries[:-1, :] + packed_boundaries[1:, :])


def layer_midpoint_diffuse_source(I_mid_full: np.ndarray, W_user_row: np.ndarray) -> np.ndarray:
    """`J_mid[i] = sum_j W_user_j * I_mid_full[i, j]` (this task's
    instruction 3) -- a thin, non-mutating matrix-vector product,
    kept as its own function so tests can inject a deliberately-wrong
    `W_user_row` (negative controls, this task's instruction 18) or a
    zero row (the first-order-recovery gate, instruction 11).

    Parameters
    ----------
    I_mid_full : numpy.ndarray, shape ``(nlr, 2*ng1)``
        From `gauss_field_layer_midpoints`.
    W_user_row : numpy.ndarray, shape ``(2*ng1,)``
        From `user_direction_scattering_row` (or a test-injected
        variant).

    Returns
    -------
    numpy.ndarray, shape ``(nlr,)``
    """
    I_mid_arr = np.asarray(I_mid_full, dtype=float)
    W_arr = np.asarray(W_user_row, dtype=float)
    if I_mid_arr.ndim != 2:
        raise ValueError(f"I_mid_full must be 2-D, got shape {I_mid_arr.shape!r}")
    if W_arr.shape != (I_mid_arr.shape[1],):
        raise ValueError(
            f"W_user_row must have shape ({I_mid_arr.shape[1]},), got {W_arr.shape!r}"
        )
    if not np.all(np.isfinite(I_mid_arr)) or not np.all(np.isfinite(W_arr)):
        raise ValueError("I_mid_full and W_user_row must be finite")
    return I_mid_arr @ W_arr


@dataclass(frozen=True)
class ArbitraryDirectionSourceIntegrationResult:
    """Source-function-integration result at one arbitrary direction,
    one Fourier order (this task's core objective/instruction 1).

    Attributes
    ----------
    m : int
    mu : float
        The requested (arbitrary, not necessarily Gauss-node) direction
        cosine.
    mu0 : float
    tau_boundaries : numpy.ndarray, shape ``(nlr+1,)``
        TOA-to-BOA ordered (row 0 = TOA, row nlr = BOA), regardless of
        whether the integration itself proceeded TOA->BOA (`mu>0`) or
        BOA->TOA (`mu<0`) -- a copy of `grid.tau_boundaries`.
    I_total : numpy.ndarray, shape ``(nlr+1,)``
        Total accumulated Fourier intensity at this direction, at
        every interface, TOA-to-BOA ordered.
    I_single : numpy.ndarray, shape ``(nlr+1,)``
        Exact (atmosphere-only) Fourier single scattering at this
        direction, at every interface, from the SAME whole-atmosphere
        T030L2/T030H closed form evaluated at each boundary's own
        absolute `tau` (never the per-layer local term used inside the
        recurrence) -- TOA-to-BOA ordered.
    I_2plus : numpy.ndarray, shape ``(nlr+1,)``
        ``I_total - I_single``, elementwise (this task's instruction
        7 -- surface contributions are never separately removed).
    boundary : str
        ``"BOA"`` for a downward (``mu>0``) request, ``"TOA"`` for an
        upward (``mu<0``) request -- the end this task's instructions 5
        /6 call "the requested boundary".
    I_total_boundary, I_single_boundary, I_2plus_boundary : float
        The three quantities above, evaluated at `boundary`
        (``I_total[-1]``/`I_single[-1]`/`I_2plus[-1]` for `"BOA"`,
        ``I_total[0]``/`I_single[0]`/`I_2plus[0]` for `"TOA"`).
    J_mid : numpy.ndarray, shape ``(nlr,)``
        The user-direction diffuse source at each layer midpoint
        (diagnostic; this task's instruction 19 error-category
        separation).
    W_user_row : numpy.ndarray, shape ``(2*ng1,)``
        The user-direction scattering row actually used (diagnostic/
        negative-control support).
    """

    m: int
    mu: float
    mu0: float
    tau_boundaries: np.ndarray
    I_total: np.ndarray
    I_single: np.ndarray
    I_2plus: np.ndarray
    boundary: str
    I_total_boundary: float
    I_single_boundary: float
    I_2plus_boundary: float
    J_mid: np.ndarray
    W_user_row: np.ndarray


def _resolve_W_user_row(quadrature, m, mu_val, xk_rt_arr, W_user_row):
    if W_user_row is None:
        return user_direction_scattering_row(quadrature, m, mu_val, xk_rt_arr)
    W_arr = np.array(W_user_row, dtype=float, copy=True)
    if W_arr.shape != (2 * quadrature.ng1,):
        raise ValueError(f"W_user_row must have shape ({2 * quadrature.ng1},), got {W_arr.shape!r}")
    if not np.all(np.isfinite(W_arr)):
        raise ValueError("W_user_row must be finite")
    return W_arr


def source_function_integration_downward(
    quadrature: DoubleGaussQuadrature,
    grid: ElementLayerGrid,
    m,
    mu,
    mu0,
    xk_rt,
    gs_result: GaussSeidelIterationResult,
    *,
    W_user_row=None,
) -> ArbitraryDirectionSourceIntegrationResult:
    """Downward (``mu > 0``) source-function integration, TOA -> BOA
    (this task's instruction 5): ``I_total(TOA) = 0``, then for each
    layer ``[tau_i, tau_{i+1}]``::

        I_next = I_current * exp(-dtau/mu)
                 + exp(-tau_i/mu0) * atmosphere_single_scattering_fourier_downward(mu, mu0, m, dtau, xk_rt)
                 + (1 - exp(-dtau/mu)) * J_mid[i]

    Parameters
    ----------
    quadrature : DoubleGaussQuadrature
    grid : ElementLayerGrid
    m : int
        Fourier order, ``>= 0``. Must match `gs_result.m`.
    mu : float
        Requested viewing direction cosine, strictly ``> 0``.
    mu0 : float
        Direct-beam propagation-direction cosine, ``0 < mu0 <= 1``.
    xk_rt : array_like, 1-D
        RT-scaled (level-D) Legendre moments.
    gs_result : GaussSeidelIterationResult
        Completed T030L4 result for this SAME `m`.
    W_user_row : array_like, shape ``(2*ng1,)``, optional
        Test-only override for the user-direction scattering row (this
        task's instruction 11/18); built internally via
        `user_direction_scattering_row` when omitted.

    Returns
    -------
    ArbitraryDirectionSourceIntegrationResult
    """
    quadrature = _validated_quadrature(quadrature)
    grid = _validated_grid(grid)
    m = _validated_fourier_order(m)
    mu_val = _validated_user_mu(mu)
    if mu_val <= 0.0:
        raise ValueError(f"source_function_integration_downward requires mu > 0, got {mu!r}")
    mu0_val = _validated_mu0(mu0)
    xk_rt_arr = _validated_1d_finite(xk_rt, "xk_rt")
    gs_result = _validated_gs_result(gs_result, quadrature, grid, m)

    W_user = _resolve_W_user_row(quadrature, m, mu_val, xk_rt_arr, W_user_row)
    I_mid_full = gauss_field_layer_midpoints(grid, quadrature, gs_result)
    J_mid = layer_midpoint_diffuse_source(I_mid_full, W_user)

    tau_b = grid.tau_boundaries
    nlr = grid.nlr
    I_total = np.zeros(nlr + 1, dtype=float)
    for i in range(nlr):
        tau_a = float(tau_b[i])
        dtau = float(tau_b[i + 1] - tau_b[i])
        local_ss = np.exp(-tau_a / mu0_val) * atmosphere_single_scattering_fourier_downward(
            mu_val, mu0_val, m, dtau, xk_rt_arr
        )
        attenuation = np.exp(-dtau / mu_val)
        I_total[i + 1] = I_total[i] * attenuation + local_ss + (1.0 - attenuation) * J_mid[i]

    I_single = atmosphere_single_scattering_fourier_downward(mu_val, mu0_val, m, tau_b, xk_rt_arr)
    I_single = np.asarray(I_single, dtype=float)
    I_2plus = I_total - I_single

    return ArbitraryDirectionSourceIntegrationResult(
        m=m,
        mu=mu_val,
        mu0=mu0_val,
        tau_boundaries=np.array(tau_b, dtype=float, copy=True),
        I_total=I_total,
        I_single=I_single,
        I_2plus=I_2plus,
        boundary="BOA",
        I_total_boundary=float(I_total[-1]),
        I_single_boundary=float(I_single[-1]),
        I_2plus_boundary=float(I_2plus[-1]),
        J_mid=J_mid,
        W_user_row=W_user,
    )


def source_function_integration_upward(
    quadrature: DoubleGaussQuadrature,
    grid: ElementLayerGrid,
    m,
    mu,
    mu0,
    xk_rt,
    rho,
    gs_result: GaussSeidelIterationResult,
    *,
    W_user_row=None,
) -> ArbitraryDirectionSourceIntegrationResult:
    """Upward (``mu < 0``) source-function integration, BOA -> TOA
    (this task's instruction 6), ``mup = abs(mu)``.

    BOA boundary: for `m=0`, the isotropic surface intensity (T030J/
    T030L3's own validated boundary, reusing `gs_result.I_down_final`
    at BOA directly -- independent of the requested `mu`)::

        I_total(BOA) = 2*rho*sum_j[w_j*mu_j*I_down_final(BOA,j)]
                       + direct_beam_lambertian_reflection_boa(rho, mu0, tau0)

    For `m>0`, ``I_total(BOA) = 0`` exactly. Then, for each layer
    ``[tau_i, tau_{i+1}]`` (BOA -> TOA)::

        I_next = I_current * exp(-dtau/mup)
                 + exp(-tau_i/mu0) * atmosphere_single_scattering_fourier_upward(mu, mu0, m, 0.0, dtau, xk_rt)
                 + (1 - exp(-dtau/mup)) * J_mid[i]

    At TOA, `I_single^m_TOA` is subtracted (atmosphere-only, this
    task's instruction 7 -- surface reflection is never subtracted).

    Parameters
    ----------
    quadrature, grid, m, mu0, xk_rt, gs_result, W_user_row
        As `source_function_integration_downward`.
    mu : float
        Requested viewing direction cosine, strictly ``< 0``.
    rho : float
        Lambertian surface albedo, ``0 <= rho <= 1``.

    Returns
    -------
    ArbitraryDirectionSourceIntegrationResult
    """
    quadrature = _validated_quadrature(quadrature)
    grid = _validated_grid(grid)
    m = _validated_fourier_order(m)
    mu_val = _validated_user_mu(mu)
    if mu_val >= 0.0:
        raise ValueError(f"source_function_integration_upward requires mu < 0, got {mu!r}")
    mu0_val = _validated_mu0(mu0)
    xk_rt_arr = _validated_1d_finite(xk_rt, "xk_rt")
    rho_val = _validated_rho(rho)
    gs_result = _validated_gs_result(gs_result, quadrature, grid, m)

    W_user = _resolve_W_user_row(quadrature, m, mu_val, xk_rt_arr, W_user_row)
    I_mid_full = gauss_field_layer_midpoints(grid, quadrature, gs_result)
    J_mid = layer_midpoint_diffuse_source(I_mid_full, W_user)

    tau_b = grid.tau_boundaries
    tau0_val = grid.tau0
    nlr = grid.nlr
    mup_val = -mu_val

    I_total = np.zeros(nlr + 1, dtype=float)
    if m == 0 and rho_val > 0.0:
        diffuse_flux_term = 2.0 * rho_val * np.sum(
            quadrature.w_hemisphere * quadrature.mu_hemisphere * gs_result.I_down_final[nlr, :]
        )
        direct_term = direct_beam_lambertian_reflection_boa(rho_val, mu0_val, tau0_val)
        I_total[nlr] = diffuse_flux_term + direct_term
    else:
        I_total[nlr] = 0.0

    for i in range(nlr - 1, -1, -1):
        tau_a = float(tau_b[i])
        dtau = float(tau_b[i + 1] - tau_b[i])
        local_ss = np.exp(-tau_a / mu0_val) * atmosphere_single_scattering_fourier_upward(
            mu_val, mu0_val, m, 0.0, dtau, xk_rt_arr
        )
        attenuation = np.exp(-dtau / mup_val)
        I_total[i] = I_total[i + 1] * attenuation + local_ss + (1.0 - attenuation) * J_mid[i]

    I_single = atmosphere_single_scattering_fourier_upward(mu_val, mu0_val, m, tau_b, tau0_val, xk_rt_arr)
    I_single = np.asarray(I_single, dtype=float)
    I_2plus = I_total - I_single

    return ArbitraryDirectionSourceIntegrationResult(
        m=m,
        mu=mu_val,
        mu0=mu0_val,
        tau_boundaries=np.array(tau_b, dtype=float, copy=True),
        I_total=I_total,
        I_single=I_single,
        I_2plus=I_2plus,
        boundary="TOA",
        I_total_boundary=float(I_total[0]),
        I_single_boundary=float(I_single[0]),
        I_2plus_boundary=float(I_2plus[0]),
        J_mid=J_mid,
        W_user_row=W_user,
    )


def arbitrary_direction_source_function_integration(
    quadrature: DoubleGaussQuadrature,
    grid: ElementLayerGrid,
    m,
    mu,
    mu0,
    xk_rt,
    rho,
    gs_result: GaussSeidelIterationResult,
    *,
    W_user_row=None,
) -> ArbitraryDirectionSourceIntegrationResult:
    """Dispatch to `source_function_integration_downward` (``mu>0``) or
    `source_function_integration_upward` (``mu<0``) by the sign of
    `mu` -- ``mu=0`` is rejected (this task's instruction 14).

    Parameters
    ----------
    As the two direction-specific functions; `rho` is accepted
    unconditionally (validated, but only used for `mu<0`).

    Returns
    -------
    ArbitraryDirectionSourceIntegrationResult
    """
    mu_val = _validated_user_mu(mu)
    if mu_val > 0.0:
        return source_function_integration_downward(
            quadrature, grid, m, mu_val, mu0, xk_rt, gs_result, W_user_row=W_user_row
        )
    return source_function_integration_upward(
        quadrature, grid, m, mu_val, mu0, xk_rt, rho, gs_result, W_user_row=W_user_row
    )
