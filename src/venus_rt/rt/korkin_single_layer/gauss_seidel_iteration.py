"""Fixed-Fourier-order Gauss-Seidel ITERATION DRIVER: `nit` complete
sweeps (T030L3) around the T030L2 single-scattering seed, completing
T030L (T030L4, TASK_QUEUE.md, DECISIONS.md D029).

**Exactly `nit` complete sweeps -- nothing more.** This module wraps
T030L3's already-validated `one_gauss_seidel_sweep` in a plain
`for itr in range(nit):` loop (T030L0/D025's own frozen iteration
semantics, item 8: the published benchmark performs exactly `nit`
complete sweeps, with **no adaptive convergence check** of any kind).
It does NOT implement a direct linear-system solver, does NOT stop
early based on any diagnostic, and does NOT compare against the final
Korkin benchmark table -- diagnostics recorded here (this task's
instruction 5) are informational only and never alter the benchmark
`nit=10` computation's own trajectory.

**Two distinct concepts, kept explicitly separate (this task's own
governing distinction)**:

A. the published benchmark algorithm, which performs exactly `nit`
   complete sweeps and is what this module implements;

B. the mathematical fixed point of the underlying discretized linear
   system -- used ONLY as an independent validation oracle (built
   fresh from the frozen equations in
   `tests/korkin/test_gauss_seidel_iteration.py`, never by probing this
   module or T030L3 with basis vectors) to check that GS iteration, for
   small convergent cases, approaches that fixed point. The benchmark's
   own `nit=10` state is never required, or even expected, to equal
   that fixed point exactly.

Coordinate convention (T030, DECISIONS.md D011 onward): unchanged from
every prior T030 module.

-------------------------------------------------------------------------
Iteration semantics (this task's instructions 2/3, ORIGINAL -- now
SUPERSEDED for this module only by Step 89/D036-D037 below; the
original decision/evidence trail is preserved verbatim, never erased)
-------------------------------------------------------------------------

    iteration 0 state = T030L2 atmospheric single-scattering seed (I_down_single, I_up_single)

    for itr = 1 .. nit:
        (I_down, I_up) = one_gauss_seidel_sweep(..., I_down, I_up)     # T030L3, exactly once per itr

`nit=0` returns the untouched T030L2 seed **exactly** -- no sweep is
performed, and in particular **no BOA Lambertian boundary is imposed**
at `nit=0` (T030L2's own seed is atmosphere-only by construction,
D027; the published algorithm's own boundary condition is applied only
as *part of* a sweep, never as a standalone initialization step -- see
T030L0/D025 item 4/6). `nit=1` means exactly the seed followed by one
call to `one_gauss_seidel_sweep` -- initialization itself is never
counted as "iteration 1".

-------------------------------------------------------------------------
SUPERSEDED, THIS MODULE ONLY: published GSIT `m=0` surface warm-start
(Step 89, TASK_QUEUE.md, DECISIONS.md D036 root cause / D037 fix)
-------------------------------------------------------------------------

D036 traced B008's residual Aerosol discrepancy to its exact origin:
the published `gsit`/`def_gauss_seidel_iterations_m.py` reference
implementation's own `m=0` Gauss-Seidel seed folds the direct-beam
Lambertian surface-reflection term into the UPWARD seed itself, in
addition to (not instead of) recomputing that same term fresh at every
subsequent sweep's own BOA boundary condition. This module's own
seed (above) was atmosphere-only by T030L2/D027's explicit, and still
scientifically correct, design -- **T030L2/`fourier_single_scattering.
py` is NOT changed and remains atmosphere-only** (this task's own
architectural rule). Only THIS driver's own initial-state construction
changes, to match the published algorithm's finite-iteration warm
start:

    iteration 0 downward state = T030L2 seed I_down_single           (UNCHANGED)
    iteration 0 upward   state = T030L2 seed I_up_single
                                  + direct_surface_warm_start_upward(m, rho, mu0, tau0, tau, mu_hemisphere)
                                                                       (m=0, rho>0 only; else exactly 0)

    for itr = 1 .. nit:
        (I_down, I_up) = one_gauss_seidel_sweep(..., I_down, I_up)    # T030L3, unchanged, exactly once per itr

`I_down_single`/`I_up_single` -- the `GaussSeidelIterationResult`
fields consumed by `second_and_higher_order_field` -- remain the
ORIGINAL, unmodified T030L2 seed (never the warm-started state); only
the LOCAL loop variables used to drive the `nit` sweeps are warm-
started. This is a finite-iteration WARM-START/CONVERGENCE-PATH
correction, not a physics change: both the old and new initializations
are internally consistent Gauss-Seidel seeds that provably converge to
the identical fixed point (D036; re-confirmed in this task's own
`test_old_and_new_warm_start_share_fixed_point_at_high_nit`), since
`one_gauss_seidel_sweep`'s own BOA boundary is recomputed fresh, in
full, every single sweep regardless of the seed.

`nit=0` SEMANTICS (this task's instruction 5, explicit choice):
`nit=0` now returns the **fully constructed published-GSIT initial GS
state** (T030L2 seed plus the `m=0`/`rho>0` direct-surface warm start)
-- the "preferred" option that instruction explicitly offers, chosen
here because it requires no extra API surface and because a caller
that wants the PURE T030L2 atmosphere-only seed already has direct
access to it via `atmosphere_single_scattering_fourier_seed` itself
(T030L2's own public API, unaffected by this change). The ORIGINAL
`nit=0` behaviour ("returns the untouched T030L2 seed exactly") is
SUPERSEDED for `m=0, rho>0` only -- for `m>0` or `rho=0`, the warm
start is exactly `0.0` and `nit=0` behaviour is IDENTICAL to before,
bitwise (no regression for those cases).

-------------------------------------------------------------------------
Single / accumulated / second-and-higher-order bookkeeping (this task's
instruction 4, and T030L0/D025 item 9)
-------------------------------------------------------------------------

The returned `GaussSeidelIterationResult` retains the ORIGINAL T030L2
seed (`I_down_single`/`I_up_single`) alongside the post-`nit`-sweep
accumulated field (`I_down_final`/`I_up_final`) -- **first order is
never subtracted, re-added, or otherwise manipulated inside the
iteration loop itself**; the loop only ever calls T030L3 on the
current accumulated state, exactly as T030L3's own layer update already
carries the persistent first-order contribution forward correctly
(T030L3/D028's own HARD bookkeeping gate). `second_and_higher_order_
field` below forms `I_2plus = I_final - I_single` as a pure, separate
post-processing step, for T030M's later use (combining the *exact*,
non-Fourier-truncated T030H/I single-scattering field with this
Fourier-truncated second-and-higher-order residual).
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np

from venus_rt.rt.korkin_single_layer.diffuse_scattering_operator import (
    build_diffuse_scattering_operator_rt,
)
from venus_rt.rt.korkin_single_layer.direct_beam_surface_reflection import (
    _validated_rho,
    direct_surface_warm_start_upward,
)
from venus_rt.rt.korkin_single_layer.fourier_single_scattering import (
    atmosphere_single_scattering_fourier_seed,
)
from venus_rt.rt.korkin_single_layer.gauss_seidel_sweep import (
    _validated_fourier_order,
    _validated_grid,
    _validated_quadrature,
    one_gauss_seidel_sweep,
)
from venus_rt.rt.korkin_single_layer.optical_depth_grid import ElementLayerGrid
from venus_rt.rt.korkin_single_layer.phase_moment_scaling import _validated_1d_finite
from venus_rt.rt.korkin_single_layer.quadrature import DoubleGaussQuadrature
from venus_rt.rt.korkin_single_layer.single_scattering import _validated_mu0

__all__ = [
    "GaussSeidelIterationDiagnostic",
    "GaussSeidelIterationResult",
    "gauss_seidel_fourier_order",
    "second_and_higher_order_field",
]


def _validated_nit(nit) -> int:
    if isinstance(nit, bool) or not isinstance(nit, (int, np.integer)):
        raise ValueError(f"nit must be a plain (non-bool) integer, got {nit!r}")
    if nit < 0:
        raise ValueError(f"nit must be >= 0, got {nit!r}")
    return int(nit)


@dataclass(frozen=True)
class GaussSeidelIterationDiagnostic:
    """Per-iteration diagnostics (this task's instruction 5). **Purely
    informational** -- never consulted by `gauss_seidel_fourier_order`
    itself to alter the loop's trajectory (no early stopping, no
    adaptive behaviour of any kind).

    Attributes
    ----------
    iteration : int
        1-indexed sweep number (`1 .. nit`) that produced this record.
    max_abs_change_down, max_abs_change_up : float
        `max(abs(I_down_new - I_down_old))` / the analogous upward
        quantity, comparing this sweep's output to its input.
    max_abs_change : float
        `max(max_abs_change_down, max_abs_change_up)`.
    relative_change : float
        `max_abs_change / max(1.0, max(abs(I_down_old)), max(abs(I_up_old)))`
        -- an L-infinity-normalized relative change, with a `1.0` floor
        guarding against division by a near-zero state (e.g. very early
        iterations of an optically thin case). This is a cheap,
        iterate-difference-based proxy for a fixed-point residual, NOT
        the rigorous `A@x - b` residual of the underlying linear system
        (that comparison is this task's instruction 11, performed only
        against the independently-assembled small-case oracle in
        `tests/korkin/test_gauss_seidel_iteration.py` -- never computed
        here, since assembling `A`/`b` at benchmark scale is not this
        module's purpose).
    """

    iteration: int
    max_abs_change_down: float
    max_abs_change_up: float
    max_abs_change: float
    relative_change: float


@dataclass(frozen=True)
class GaussSeidelIterationResult:
    """Result of exactly `nit` complete Gauss-Seidel sweeps for one
    Fourier order (this task's instruction 1/4).

    Attributes
    ----------
    m : int
    nit : int
    I_down_final, I_up_final : numpy.ndarray, shape ``(nlr+1, ng1)``
        The state after exactly `nit` sweeps, starting from the
        published-GSIT initial GS state (Step 89/D036-D037): the
        T030L2 seed, with the `m=0`/`rho>0` direct-surface warm start
        (`direct_surface_warm_start_upward`) added to the UPWARD field
        only. At `nit=0`, `I_down_final`/`I_up_final` ARE that initial
        state exactly (independent copies) -- for `m=0, rho>0` this is
        the T030L2 seed PLUS the warm start (SUPERSEDES the original
        "identical to the T030L2 seed" `nit=0` behaviour for this one
        case, module docstring); for `m>0` or `rho=0` the warm start is
        exactly `0.0` and `nit=0` behaviour is bitwise-unchanged.
    I_down_single, I_up_single : numpy.ndarray, shape ``(nlr+1, ng1)``
        The original, UN-warm-started T030L2 atmospheric single-
        scattering seed, retained unmodified alongside the final field
        (never mutated by the iteration loop, and never itself warm-
        started -- only the local loop state is) -- see module
        docstring, "bookkeeping", and Step 89's own "PRESERVE T030L2"
        rule.
    history : tuple of GaussSeidelIterationDiagnostic
        Length `nit`, one entry per completed sweep, in order.
    """

    m: int
    nit: int
    I_down_final: np.ndarray
    I_up_final: np.ndarray
    I_down_single: np.ndarray
    I_up_single: np.ndarray
    history: tuple


def gauss_seidel_fourier_order(
    quadrature: DoubleGaussQuadrature,
    grid: ElementLayerGrid,
    m,
    mu0,
    xk_rt,
    rho,
    nit,
    W=None,
) -> GaussSeidelIterationResult:
    """Run exactly `nit` complete Gauss-Seidel sweeps for one Fourier
    order `m`, starting from the T030L2 atmospheric single-scattering
    seed (this task's core objective). **No adaptive stopping, no
    convergence monitoring alters the computation** -- `nit` is always
    honoured exactly.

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
        moments -- used to build both the T030L2 seed and (if `W` is
        not supplied) the T030L1 diffuse operator. Never mutated.
    rho : float
        Lambertian surface albedo, ``0 <= rho <= 1``.
    nit : int
        Number of complete sweeps, ``>= 0``. `nit=0` returns the
        published-GSIT initial GS state (module docstring, Step
        89/D036-D037): the T030L2 seed for `m>0`/`rho=0`; the T030L2
        seed plus the `m=0`/`rho>0` direct-surface warm start
        otherwise. For the frozen benchmark, `nit` is exactly `10` (a
        caller-supplied value, not hard-coded here -- this module
        places no upper bound on `nit` and no benchmark-specific
        default).
    W : array_like, shape ``(2*ng1, 2*ng1)``, optional
        The T030L1 diffuse scattering operator for this SAME `m` and
        `xk_rt`. If omitted, built once internally via
        `build_diffuse_scattering_operator_rt(quadrature, m, xk_rt)`
        (this task's instruction 1: "construct/receive the T030L1
        operator") -- built exactly once regardless of `nit`, never
        rebuilt per sweep. Passing it explicitly allows a caller (e.g.
        a future outer loop over multiple Fourier orders that already
        has `W` on hand, or a test needing a specific injected `W`) to
        avoid redundant reconstruction; production callers must ensure
        any supplied `W` corresponds to the same `m`/`xk_rt` passed
        here (unverifiable from within this function, per T030L3's own
        identical caveat, D028).

    Returns
    -------
    GaussSeidelIterationResult
    """
    quadrature = _validated_quadrature(quadrature)
    grid = _validated_grid(grid)
    m = _validated_fourier_order(m)
    mu0_val = _validated_mu0(mu0)
    xk_rt_arr = _validated_1d_finite(xk_rt, "xk_rt")
    nit_val = _validated_nit(nit)

    ng1 = quadrature.ng1
    if W is None:
        W_arr = build_diffuse_scattering_operator_rt(quadrature, m, xk_rt_arr)
    else:
        W_arr = np.array(W, dtype=float, copy=True)
        if W_arr.shape != (2 * ng1, 2 * ng1):
            raise ValueError(f"W must have shape ({2 * ng1}, {2 * ng1}), got {W_arr.shape!r}")
        if not np.all(np.isfinite(W_arr)):
            raise ValueError("W must be finite")

    seed = atmosphere_single_scattering_fourier_seed(quadrature, m, mu0_val, grid, xk_rt_arr)
    I_down_single = np.array(seed.I_down, dtype=float, copy=True)
    I_up_single = np.array(seed.I_up, dtype=float, copy=True)

    # rho is validated implicitly by one_gauss_seidel_sweep on the
    # first call below when nit_val > 0; validated explicitly here too
    # so an invalid rho is rejected even at nit=0 (consistent,
    # unsurprising input-contract behaviour regardless of nit), and
    # because the warm-start construction below needs it regardless of
    # nit as well.
    rho_val = _validated_rho(rho)

    # Published-GSIT initial GS state (Step 89, module docstring,
    # DECISIONS.md D036 root cause / D037 fix): fold the m=0/rho>0
    # direct-beam Lambertian surface warm start into the UPWARD local
    # iteration state only. I_down_single/I_up_single (above) are
    # deliberately left untouched -- they remain the pure T030L2 seed
    # for `second_and_higher_order_field`'s own bookkeeping; only the
    # I_down/I_up loop variables below (which actually drive the `nit`
    # sweeps, and which become I_down_final/I_up_final) are warm
    # started. Exactly `0.0` for m>0 or rho=0 (direct_surface_warm_
    # start_upward's own contract), so this is a bitwise no-op for
    # every case except m=0, rho>0.
    tau_col = grid.tau_boundaries[:, np.newaxis]
    mup_row = quadrature.mu_hemisphere[np.newaxis, :]
    I_up_warm_start = direct_surface_warm_start_upward(m, rho_val, mu0_val, grid.tau0, tau_col, mup_row)

    I_down = np.array(I_down_single, dtype=float, copy=True)
    I_up = np.array(I_up_single, dtype=float, copy=True) + I_up_warm_start

    history = []
    for itr in range(1, nit_val + 1):
        prev_down, prev_up = I_down, I_up
        sweep_result = one_gauss_seidel_sweep(quadrature, grid, m, mu0_val, xk_rt_arr, W_arr, rho_val, I_down, I_up)
        I_down, I_up = sweep_result.I_down, sweep_result.I_up

        max_abs_change_down = float(np.max(np.abs(I_down - prev_down)))
        max_abs_change_up = float(np.max(np.abs(I_up - prev_up)))
        max_abs_change = max(max_abs_change_down, max_abs_change_up)
        scale = max(1.0, float(np.max(np.abs(prev_down))), float(np.max(np.abs(prev_up))))
        history.append(
            GaussSeidelIterationDiagnostic(
                iteration=itr,
                max_abs_change_down=max_abs_change_down,
                max_abs_change_up=max_abs_change_up,
                max_abs_change=max_abs_change,
                relative_change=max_abs_change / scale,
            )
        )

    return GaussSeidelIterationResult(
        m=m,
        nit=nit_val,
        I_down_final=I_down,
        I_up_final=I_up,
        I_down_single=I_down_single,
        I_up_single=I_up_single,
        history=tuple(history),
    )


def second_and_higher_order_field(result: GaussSeidelIterationResult):
    """`I_2plus = I_final - I_single` (this task's instruction 4), a
    pure post-processing step -- never computed inside the iteration
    loop itself.

    Parameters
    ----------
    result : GaussSeidelIterationResult

    Returns
    -------
    (numpy.ndarray, numpy.ndarray)
        `(I_down_2plus, I_up_2plus)`, each shape ``(nlr+1, ng1)`` -- new
        arrays (never a view into `result`'s own arrays).
    """
    if not isinstance(result, GaussSeidelIterationResult):
        raise ValueError(f"result must be a GaussSeidelIterationResult (T030L4), got {type(result)!r}")
    I_down_2plus = result.I_down_final - result.I_down_single
    I_up_2plus = result.I_up_final - result.I_up_single
    return I_down_2plus, I_up_2plus
