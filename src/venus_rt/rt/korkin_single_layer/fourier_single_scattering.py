"""Per-Fourier-order atmospheric single-scattering intensity field, at
every optical-depth interface and every Gauss direction (T030L2,
TASK_QUEUE.md, DECISIONS.md D027).

**Atmosphere only.** This module implements ONLY the exact,
closed-form, single-scattering contribution of the attenuated direct
solar beam, decomposed into one fixed azimuthal Fourier order `m`. It
does NOT include any surface term of any kind: no T030J direct-beam
Lambertian reflection, no diffuse Lambertian reflection, no
atmosphere-surface bouncing (verified structurally --
``tests/korkin/test_fourier_single_scattering.py`` checks by AST/
signature inspection that no `rho`/`srfa`/`albedo`/`lambertian`/
`surface` identifier appears anywhere in this module, and by direct
computation that the BOA upward seed is always exactly zero). This
field is the T030L0/D025-frozen initial state for the later
Gauss-Seidel iteration (T030L4) -- the published algorithm's own
``I1up``/``I1dn`` arrays, generalized here to one arbitrary Fourier
order `m` rather than the full (all-orders) azimuthal reconstruction.

**Not T030I.** T030I (`element_layer_single_scattering.py`) computes
the FULL, azimuth-dependent (not Fourier-decomposed) single-scattering
intensity via an element-layer recurrence. T030L2 computes an
INDIVIDUAL Fourier-order component directly, via the analytic T030K
moment `p_rt^m(mu, mu0)` used as a plain scalar prefactor -- no
recurrence, no per-layer accumulation loop, and no numerical
azimuthal projection of T030I's own output anywhere in the production
code path (this task's instruction 5). The direct closed form below is
evaluated independently at every interface, exactly as T030H already
does for the single whole-atmosphere boundary `tau0`, generalized here
to an arbitrary interface `tau` and an arbitrary Fourier order `m`.

Coordinate convention (T030, DECISIONS.md D011 onward -- restated by
every prior T030 module):

    tau = 0       TOA, tau = tau0    BOA, tau increasing downward
    mu < 0        ascending / upward-propagating / TOA-observed
    mu > 0        descending / downward-propagating / BOA-observed
    mu0 = cos(SZA) > 0   downward direct-beam propagation cosine
    xk_rt                T030G level-D (omega0/2-scaled) moments ONLY

-------------------------------------------------------------------------
Coefficient/Fourier-moment contract (this task's instruction 2)
-------------------------------------------------------------------------

Every function here accepts ONLY `xk_rt` (T030G level-D moments,
`xk_rt_l = (omega0/2)*xk_l`) and internally obtains the per-Fourier-
order phase moment via T030K's own, already-validated
`phase_fourier_moment_rt_xk(mu, mu0, m, xk_rt)` -- never `omega0`, never
a bare physical (level-C) `xk`. **No further scaling is applied here**:
no extra `omega0`, no extra `1/2`, no `(2-delta_m0)` Fourier-
reconstruction weight, no factor of `2`, no `pi`. The `(2-delta_m0)`
reconstruction weight belongs to the later azimuthal reconstruction
step (T030K's `fourier_azimuthal_weight`/`reconstruct_fourier_cosine_
series`, consumed by T030L3+/T030M), never inside one Fourier
component's own value -- exactly the same structural separation T030G/
T030K already established for the multiple-scattering source (T030L0/
D025 item 2) and enforced again here for single scattering.

-------------------------------------------------------------------------
Downward closed form (this task's instruction 3 -- T030H's own downward
mathematics, whole-atmosphere boundary `tau0` generalized to an
arbitrary interface `tau`, phase prefactor generalized to `p_rt^m`)
-------------------------------------------------------------------------

For descending (`mu > 0`) radiation observed at interface depth `tau`,
with zero diffuse radiation entering at TOA (`I(0, mu>0) = 0`), the
formal solution integrating from TOA to `tau` is

    I1_down^m(tau, mu) = integral(0, tau) p_rt^m(mu,mu0) * exp(-t/mu0) * exp(-(tau-t)/mu) dt/mu

Evaluating the elementary exponential integral (worked out explicitly,
matching T030H/D021's own derivation with `tau0 -> tau`): for `mu !=
mu0`,

    I1_down^m(tau, mu) = p_rt^m(mu,mu0) * mu0/(mu0-mu) * [exp(-tau/mu0) - exp(-tau/mu)]

and, as `mu -> mu0` (L'Hopital / direct Taylor expansion of the same
integral),

    I1_down^m(tau, mu0) = p_rt^m(mu0,mu0) * (tau/mu0) * exp(-tau/mu0)

Both are evaluated here via the **same numerically stable, `expm1`-
based, branch-minimal reformulation T030H already established** (D021):
writing `z = tau*(1/mu0 - 1/mu)`,

    I1_down^m(tau, mu) = p_rt^m(mu,mu0) * tau * exp(-tau/mu0) * ratio(z) / mu

with `ratio(z) = expm1(z)/z` for `z != 0`, `ratio(0) = 1` exactly --
`single_scattering._expm1_ratio` is reused directly, not re-derived or
duplicated (this task's instruction 3, "do not introduce a fitted
epsilon"; the only conditional is the mathematically exact equality
`z == 0`). Exact boundary: `I1_down^m(0, mu) = 0` for every `mu`, `m`
(the `tau` factor itself vanishes at `tau=0`, with every other factor
finite -- no separate boundary-condition code path is needed).

-------------------------------------------------------------------------
Upward closed form (this task's instruction 4 -- independently
re-derived here from the formal source integral, not merely accepted)
-------------------------------------------------------------------------

For ascending (`mu < 0`, `mup = -mu > 0`) radiation observed at
interface depth `tau`, with zero diffuse radiation entering at BOA
(`I(tau0, mu<0) = 0`, atmosphere-only -- T030J's surface-reflection
scope is excluded here by construction), the formal solution
integrating upward from `tau0` to `tau` is

    I1_up^m(tau, mu) = integral(tau, tau0) p_rt^m(mu,mu0) * exp(-t/mu0) * exp(-(t-tau)/mup) dt/mup

Writing `a = 1/mu0 + 1/mup` (always strictly positive -- `mu0, mup >
0`, so this integral has **no** singularity/branch to guard, unlike the
downward case):

    integral(tau, tau0) exp(-t*a) dt = [exp(-tau*a) - exp(-tau0*a)] / a

so, substituting and simplifying (`exp(tau/mup)*exp(-tau*a) =
exp(-tau/mu0)`; `exp(tau/mup)*exp(-tau0*a) = exp(-tau/mu0)*exp(-L/mup -
L/mu0)` with `L = tau0 - tau`, using `tau0 = tau + L`):

    I1_up^m(tau, mu) = p_rt^m(mu,mu0) * mu0/(mu0+mup) * exp(-tau/mu0) * [1 - exp(-L/mup - L/mu0)]

-- **independently re-derived here** (worked out from the formal
integral above in this session, then confirmed to match this task's
own supplied target formula exactly, not the other way around). Exact
boundary: `I1_up^m(tau0, mu) = 0` (`L=0` there, so the bracket vanishes
identically, `1 - exp(0) = 0` exactly). At `tau=0`, `L=tau0`, and this
reduces EXACTLY to T030H's own upward TOA closed form (case A, D021)
with the full phase prefactor `p_rt(cosTheta)` replaced by the
Fourier-order moment `p_rt^m(mu,mu0)` -- confirmed both algebraically
above and numerically (`tests/korkin/test_fourier_single_scattering.py`).
The bracket `1 - exp(-x)` (`x = L/mup + L/mu0 >= 0`) is evaluated via
`-numpy.expm1(-x)`, the same optically-thin-limit stabilization T030H's
own case A already uses -- a minor, always-safe precision improvement,
not a required singularity guard (there is no singularity here to
guard against, unlike the downward `mu -> mu0` case).
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np

from venus_rt.rt.korkin_single_layer.optical_depth_grid import ElementLayerGrid
from venus_rt.rt.korkin_single_layer.phase_fourier import phase_fourier_moment_rt_xk
from venus_rt.rt.korkin_single_layer.phase_moment_scaling import _validated_1d_finite
from venus_rt.rt.korkin_single_layer.quadrature import DoubleGaussQuadrature
from venus_rt.rt.korkin_single_layer.single_scattering import _expm1_ratio, _validated_mu0

__all__ = [
    "FourierSingleScatteringSeed",
    "atmosphere_single_scattering_fourier_downward",
    "atmosphere_single_scattering_fourier_upward",
    "atmosphere_single_scattering_fourier_seed",
]


def _validated_fourier_order(m) -> int:
    if isinstance(m, bool) or not isinstance(m, (int, np.integer)):
        raise ValueError(f"m must be a plain (non-bool) integer, got {m!r}")
    if m < 0:
        raise ValueError(f"m must be >= 0, got {m!r}")
    return int(m)


def _validated_tau_scalar_or_array(tau, name: str = "tau") -> np.ndarray:
    tau_arr = np.asarray(tau, dtype=float)
    if not np.all(np.isfinite(tau_arr)):
        raise ValueError(f"{name} must be finite")
    if not np.all(tau_arr >= 0.0):
        raise ValueError(f"{name} must be >= 0, got {tau!r}")
    return tau_arr


def _validated_downward_mu_generic(mu) -> np.ndarray:
    mu_arr = np.asarray(mu, dtype=float)
    if not np.all(np.isfinite(mu_arr)):
        raise ValueError("mu must be finite")
    if not np.all((mu_arr > 0.0) & (mu_arr <= 1.0 + 1e-12)):
        raise ValueError(f"downward (descending) API requires mu strictly > 0 and <= 1, got {mu!r}")
    return mu_arr


def _validated_upward_mu_generic(mu) -> np.ndarray:
    mu_arr = np.asarray(mu, dtype=float)
    if not np.all(np.isfinite(mu_arr)):
        raise ValueError("mu must be finite")
    if not np.all((mu_arr < 0.0) & (mu_arr >= -1.0 - 1e-12)):
        raise ValueError(f"upward (ascending) API requires mu strictly < 0 and >= -1, got {mu!r}")
    return mu_arr


def atmosphere_single_scattering_fourier_downward(mu, mu0, m, tau, xk_rt):
    """`I1_down^m(tau, mu)` -- exact atmospheric single-scattering
    Fourier component, descending (`mu > 0`), at an arbitrary interface
    depth `tau` (module docstring, "Downward closed form").

    Parameters
    ----------
    mu : array_like
        Observed propagation-direction cosine(s), strictly ``> 0``.
    mu0 : float
        Direct-beam propagation-direction cosine, ``0 < mu0 <= 1``.
    m : int
        Fourier order, ``>= 0``. ``m`` beyond the available coefficient
        degree gives exactly ``0.0`` (T030K's own `m > K` triviality,
        propagated through unchanged -- no special-casing needed here).
    tau : array_like
        Interface optical depth(s) from TOA, ``>= 0``. ``tau=0`` gives
        exactly ``0.0`` (TOA boundary).
    xk_rt : array_like, 1-D
        Single-scattering-albedo-scaled (T030G level-D) Legendre
        moments. **Not** the physical (level-C) ``xk``.

    Returns
    -------
    numpy.ndarray or float
        Broadcast over `mu` and `tau`.
    """
    mu_arr = _validated_downward_mu_generic(mu)
    mu0_val = _validated_mu0(mu0)
    m = _validated_fourier_order(m)
    tau_arr = _validated_tau_scalar_or_array(tau)
    xk_rt_arr = _validated_1d_finite(xk_rt, "xk_rt")

    p_rt_m = phase_fourier_moment_rt_xk(mu_arr, mu0_val, m, xk_rt_arr)

    z = tau_arr * (1.0 / mu0_val - 1.0 / mu_arr)
    ratio = _expm1_ratio(z)
    return p_rt_m * tau_arr * np.exp(-tau_arr / mu0_val) * ratio / mu_arr


def atmosphere_single_scattering_fourier_upward(mu, mu0, m, tau, tau0, xk_rt):
    """`I1_up^m(tau, mu)` -- exact atmospheric single-scattering
    Fourier component, ascending (`mu < 0`), at an arbitrary interface
    depth `tau` (module docstring, "Upward closed form"). **Atmosphere
    only** -- no surface term (T030J's scope, excluded by construction:
    this function accepts no surface-albedo argument at all).

    Parameters
    ----------
    mu : array_like
        Observed propagation-direction cosine(s), strictly ``< 0``.
    mu0 : float
        Direct-beam propagation-direction cosine, ``0 < mu0 <= 1``.
    m : int
        Fourier order, ``>= 0``.
    tau : array_like
        Interface optical depth(s) from TOA, ``0 <= tau <= tau0``.
        ``tau=tau0`` gives exactly ``0.0`` (BOA boundary, atmosphere
        only).
    tau0 : float
        Total column optical depth, ``>= 0``.
    xk_rt : array_like, 1-D
        Single-scattering-albedo-scaled (T030G level-D) Legendre
        moments.

    Returns
    -------
    numpy.ndarray or float
        Broadcast over `mu` and `tau`.
    """
    mu_arr = _validated_upward_mu_generic(mu)
    mu0_val = _validated_mu0(mu0)
    m = _validated_fourier_order(m)
    tau0_val = _validated_tau_scalar_or_array(tau0, "tau0")
    if tau0_val.ndim != 0:
        raise ValueError(f"tau0 must be a scalar, got shape {tau0_val.shape!r}")
    tau0_val = float(tau0_val)
    tau_arr = _validated_tau_scalar_or_array(tau)
    if np.any(tau_arr > tau0_val + 1e-12):
        raise ValueError(f"tau must satisfy 0 <= tau <= tau0 ({tau0_val!r}), got {tau!r}")
    xk_rt_arr = _validated_1d_finite(xk_rt, "xk_rt")

    mup_arr = -mu_arr
    p_rt_m = phase_fourier_moment_rt_xk(mu_arr, mu0_val, m, xk_rt_arr)

    L = tau0_val - tau_arr  # >= 0 by construction
    x = L / mup_arr + L / mu0_val
    bracket = -np.expm1(-x)  # = 1 - exp(-x), stable for small |x|
    return p_rt_m * (mu0_val / (mu0_val + mup_arr)) * np.exp(-tau_arr / mu0_val) * bracket


@dataclass(frozen=True)
class FourierSingleScatteringSeed:
    """The per-Fourier-order atmospheric single-scattering seed at
    every T030E interface and every T030C per-hemisphere Gauss node
    (this task's instruction 1/16).

    Attributes
    ----------
    m : int
        The Fourier order this seed was built for.
    mu0 : float
        Direct-beam propagation-direction cosine used.
    tau_boundaries : numpy.ndarray, shape ``(nlr+1,)``
        T030E's own interface grid (``tau_boundaries[0]=0`` TOA,
        ``tau_boundaries[nlr]=tau0`` BOA) -- identical array object
        semantics to `ElementLayerGrid.tau_boundaries`.
    mu_hemisphere : numpy.ndarray, shape ``(ng1,)``
        T030C's own per-hemisphere node **magnitudes** (`>0`). Column
        ``j`` of both `I_down` and `I_up` below corresponds to this
        magnitude: the descending direction ``+mu_hemisphere[j]`` for
        `I_down`, the ascending direction ``-mu_hemisphere[j]`` for
        `I_up` -- the explicit sign/index convention this task's
        instruction 1/16 requires, recorded here rather than left
        implicit. **Not** T030C's combined `mu_full` -- a future
        combination step (T030L3+) that needs `mu_full`-indexed arrays
        must map through this `mu_hemisphere` array explicitly (T030C's
        own documented `mu_full` construction is
        ``concatenate((-mu_hemisphere[::-1], mu_hemisphere))``, D013 --
        i.e. `mu_full[j]` for the ascending block corresponds to
        `mu_hemisphere[ng1-1-j]`, and `mu_full[ng1+j]` for the
        descending block corresponds to `mu_hemisphere[j]` directly;
        this project's own T030L1/D026 finding that the two blocks are
        NOT simply index-aligned applies equally here and must not be
        silently assumed away by a future consumer).
    I_down : numpy.ndarray, shape ``(nlr+1, ng1)``
        ``I_down[i, j] = I1_down^m(tau_boundaries[i], +mu_hemisphere[j])``.
        ``I_down[0, :] == 0`` exactly (TOA).
    I_up : numpy.ndarray, shape ``(nlr+1, ng1)``
        ``I_up[i, j] = I1_up^m(tau_boundaries[i], -mu_hemisphere[j])``.
        ``I_up[nlr, :] == 0`` exactly (BOA, atmosphere-only).
    """

    m: int
    mu0: float
    tau_boundaries: np.ndarray
    mu_hemisphere: np.ndarray
    I_down: np.ndarray
    I_up: np.ndarray


def atmosphere_single_scattering_fourier_seed(
    quadrature: DoubleGaussQuadrature, m, mu0, grid: ElementLayerGrid, xk_rt
) -> FourierSingleScatteringSeed:
    """Build the complete `FourierSingleScatteringSeed` for one Fourier
    order `m`, evaluating `atmosphere_single_scattering_fourier_downward`/
    `_upward` at every T030E interface and every T030C per-hemisphere
    Gauss node directly (no recurrence, no layer loop -- this task's
    instruction 5).

    Parameters
    ----------
    quadrature : DoubleGaussQuadrature
        T030C double-Gauss quadrature. Only `mu_hemisphere` is read;
        never mutated.
    m : int
        Fourier order, ``>= 0``.
    mu0 : float
        Direct-beam propagation-direction cosine, ``0 < mu0 <= 1``.
    grid : ElementLayerGrid
        T030E optical-depth grid. Only `tau_boundaries`/`tau0` are
        read; never mutated.
    xk_rt : array_like, 1-D
        Single-scattering-albedo-scaled (T030G level-D) Legendre
        moments.

    Returns
    -------
    FourierSingleScatteringSeed
    """
    if not isinstance(quadrature, DoubleGaussQuadrature):
        raise ValueError(f"quadrature must be a DoubleGaussQuadrature (T030C), got {type(quadrature)!r}")
    if not isinstance(grid, ElementLayerGrid):
        raise ValueError(f"grid must be an ElementLayerGrid (T030E), got {type(grid)!r}")
    m = _validated_fourier_order(m)
    mu0_val = _validated_mu0(mu0)
    xk_rt_arr = _validated_1d_finite(xk_rt, "xk_rt")

    mu_hemisphere = quadrature.mu_hemisphere  # read-only use
    tau_boundaries = grid.tau_boundaries  # read-only use

    tau_col = tau_boundaries[:, np.newaxis]  # (nlr+1, 1)
    mu_row = mu_hemisphere[np.newaxis, :]  # (1, ng1)

    I_down = atmosphere_single_scattering_fourier_downward(
        mu_row, mu0_val, m, tau_col, xk_rt_arr
    )
    I_up = atmosphere_single_scattering_fourier_upward(
        -mu_row, mu0_val, m, tau_col, grid.tau0, xk_rt_arr
    )

    return FourierSingleScatteringSeed(
        m=m,
        mu0=mu0_val,
        tau_boundaries=np.array(tau_boundaries, dtype=float, copy=True),
        mu_hemisphere=np.array(mu_hemisphere, dtype=float, copy=True),
        I_down=np.array(I_down, dtype=float, copy=True),
        I_up=np.array(I_up, dtype=float, copy=True),
    )
