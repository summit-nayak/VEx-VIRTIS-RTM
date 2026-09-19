"""Exactly one multilayer Gauss-Seidel sweep (downward -> BOA Lambertian
boundary -> upward) for one Fourier order `m`, through a vertically
inhomogeneous element grid (T040G, TASK_QUEUE.md,
`tests/korkin/MULTILAYER_BENCHMARK_SPEC.md` §11/§12).

**Exactly one sweep. No iteration driver.** This module generalizes
T030L3's already-validated `one_gauss_seidel_sweep`
(`venus_rt.rt.korkin_single_layer.gauss_seidel_sweep`) to a per-element,
per-physical-layer scattering operator/local-source lookup (T040F/T040C)
while keeping the SAME state representation, packing convention, and
Gauss-Seidel update order T030L3 already established and validated
(D028). It does NOT implement the iterative driver, the `nit`-loop, the
`m=0` direct-surface warm start, arbitrary-direction source-function
integration, or the final MYSTIC benchmark comparison -- all T040H
onward.

Coordinate convention (T030/T040, restated by every prior module):

    tau = 0       TOA, tau = tau0    BOA, tau increasing downward
    mu < 0        ascending / upward-propagating / TOA-observed
    mu > 0        descending / downward-propagating / BOA-observed
    mu0 = cos(SZA) > 0   downward direct-beam propagation cosine

-------------------------------------------------------------------------
Internal GS direct-source moment semantics -- FROZEN FROM PRIMARY
EVIDENCE, not assumed (this task's instruction 2)
-------------------------------------------------------------------------

Before writing this module, the archived read-only `korkins/gsit_
multilayer` reference (commit `6f24ca35e1c139c394108e91f69d5b9a42951d66`,
`gsitm.py`) was inspected directly. `main_gsit.py` computes
``nk = min(nxk, 2*ng1)`` and calls ``gsitm(..., xk[:, 0:nk], ..., nk)`` --
the SAME truncated moment slice is used, inside `gsitm`, for BOTH:

* the per-physical-layer diffuse operator `wpij` (T040F's `W`), AND
* the per-element-layer LOCAL first-order source (`p[ilro,:]`, consumed
  by `I11dn`/`I11up` via `sglscatdnm`/`sglscatupm` -- the archived
  reference's own analogue of T030L2's `atmosphere_single_scattering_
  fourier_downward`/`_upward`).

There is no separate, untruncated moment array anywhere inside `gsitm`'s
own internal Gauss-Seidel state -- `xmom = xk[ilro, :]` (already sliced
to `nk` by the caller) is the ONLY phase-moment source used to build both
`p` (local first-order) and `wpij` (diffuse operator) at lines 92-101 of
`gsitm.py`. This CONFIRMS this task's own expected answer: **the GS-node
direct-solar source uses T040F's own GS-truncated `xk_rt_gs`** (via
`LayerFourierScatteringOperator.xk_rt_gs`, already built once per
physical layer/Fourier order by T040F) -- never T040E's separate, fully
untruncated `xk_eff_full`/`xk_rt` (T040E, unchanged, is reserved for the
FINAL exact single-scattering reconstruction, a later, T040I-stage
concern, never for this internal GS local source). No contradiction was
found; this module therefore reuses `LayerFourierScatteringOperator.
xk_rt_gs`/`.W` UNCHANGED for both the local first-order term and the
diffuse source, exactly as T040F already built them -- see
`tests/korkin/MULTILAYER_BENCHMARK_SPEC.md` §11/§13 for the same
finding, independently re-confirmed here.

-------------------------------------------------------------------------
State shape (this task's instruction 3)
-------------------------------------------------------------------------

For one Fourier order `m`, two arrays `I_down`/`I_up`, each shape
``(n_element_layers + 1, ng1)`` -- `ng1` from the quadrature the supplied
`operator_library` (T040F) was itself built over. Columns are keyed to
`quadrature.mu_hemisphere` magnitude ordering (identical convention to
T030L2/L3). Boundary `0` = TOA, boundary `n_element_layers` = BOA.

-------------------------------------------------------------------------
Input state / output state (this task's instruction 4)
-------------------------------------------------------------------------

Accepts an existing `(I_down_in, I_up_in)` state (e.g. a T040E-derived
seed reshaped to this per-Fourier-order form, or a previous sweep's own
result) and returns a NEW state after exactly one complete downward
sweep, BOA surface update, and upward sweep. Caller arrays are never
mutated -- private working copies are made internally. The iteration-0
warm start (T040H's own scope) is never constructed here.

-------------------------------------------------------------------------
Packing to full angular order (this task's instruction 5)
-------------------------------------------------------------------------

Reuses T030L3's own already-validated `pack_to_mu_full`/`unpack_from_
mu_full` UNCHANGED (`I_full = concatenate([I_up[::-1], I_down])`,
`mu_full = [-mu_hemisphere[::-1], +mu_hemisphere]`) -- never
reimplemented here, never T030's `mu_full` packing bypassed.

-------------------------------------------------------------------------
Element-specific operator lookup (this task's instruction 6)
-------------------------------------------------------------------------

For element `e`: ``operator = operator_library.operator_for_element(e,
m)`` (T040F) -- resolves ``grid.element_parent_layer[e]`` internally and
returns the SAME (never copied, never rebuilt) `LayerFourierScattering
Operator` object every other element of that physical layer resolves to.
This module never reconstructs `P`/`W` and never builds a per-element
matrix copy.

-------------------------------------------------------------------------
Diffuse source (this task's instruction 7)
-------------------------------------------------------------------------

For element `e` spanning boundaries `e -> e+1`, BOTH endpoint diffuse
sources are evaluated with the SAME parent-layer operator (`e`'s own
operator, looked up once per element):

    J_a = W_e @ I_full(boundary e)
    J_b = W_e @ I_full(boundary e+1)
    Jbar = 0.5 * (J_a + J_b)

At a physical interface, the element above and the element below
therefore evaluate the SAME stored boundary intensity with DIFFERENT `W`
matrices (their own parent layers' own operators) -- this is intentional
(this task's own instruction 7/15): intensity itself is stored once per
element boundary; only the material-dependent source operator differs by
which element's own update is being computed.

-------------------------------------------------------------------------
Local transport coefficient / direct solar Fourier source (this task's
instructions 8-9)
-------------------------------------------------------------------------

For direction magnitude `mu_j > 0` and element thickness `dtau_e`:
`a = exp(-dtau_e/mu_j)`, diffuse contribution `(1-a)*Jbar_j`. The local
first-order (direct-solar) term reuses T030L2's own already-validated,
`expm1`-stabilized closed forms UNCHANGED
(`atmosphere_single_scattering_fourier_downward`/`_upward`), evaluated at
the element's own local thickness and attenuated by the beam's own
already-accumulated `exp(-tau_a/mu0)` -- exactly T030L3's own per-layer
term, generalized only in that `xk_rt` is looked up per element via the
operator library instead of being one global array.

-------------------------------------------------------------------------
Downward/upward update, BOA surface (this task's instructions 10-14)
-------------------------------------------------------------------------

Identical structure and newest/old Gauss-Seidel ordering to T030L3
(D028), restated here only for the multilayer generalization:

**Downward sweep** (TOA -> BOA): at element `e`'s own update,
`I_down[e,:]` is already fresh (this same downward sweep's own previous
step, or the enforced TOA zero); `I_down[e+1,:]`, `I_up[e,:]`,
`I_up[e+1,:]` are all still the input/previous-iteration value.

**BOA Lambertian boundary** (applied once, between the two sweeps):
`m=0` only, using T030J/Step-89's already-validated
`direct_beam_lambertian_reflection_boa` UNCHANGED, with
`rho = grid.profile.surface.albedo` (read directly from the profile,
never a separately-supplied parameter -- this task's own instruction 12)
and `tau0 = grid.profile.tau_total` (the TOTAL column optical depth,
identical role to T030's `tau0`). The direct solar surface term appears
in this boundary formula exactly once per sweep -- never accumulated,
never added again inside the upward sweep's own per-element update
(this task's instruction 13). `m>0` sets `I_up[BOA,:] = 0` exactly.

**Upward sweep** (BOA -> TOA): at element `e`'s own update,
`I_up[e+1,:]` is already fresh (this same upward sweep's own previous
step, or the just-set BOA boundary); `I_up[e,:]` is still the input/
previous-iteration value; `I_down[e,:]`/`I_down[e+1,:]` are BOTH already
the fresh, fully-updated values from the completed downward pass.

-------------------------------------------------------------------------
Physical-interface / zero-scattering / vacuum-element behaviour (this
task's instructions 15-17)
-------------------------------------------------------------------------

Intensity is stored ONCE at each element boundary -- no separate top/
bottom copies are created at a physical interface (module docstring,
"Diffuse source", above). For a pure-absorbing physical layer
(`W == 0`, local source `== 0` by T040F's own zero-scattering-layer
convention), one sweep reduces exactly to Beer-Lambert attenuation of
the existing diffuse field. For a zero-thickness/zero-extinction
element (`dtau_e == 0`), attenuation is exactly `1`, the local source is
exactly `0` (T030L2's own exact `tau=0` boundary), and the diffuse
transport term is exactly `0` (`1 - exp(0) = 0`) -- an exact identity
map, consistent with T040C's own vacuum-layer convention.

-------------------------------------------------------------------------
Immutability / determinism (this task's instruction 28)
-------------------------------------------------------------------------

`I_down_in`/`I_up_in` are never mutated (private copies are made
internally); the returned `I_down`/`I_up` arrays are marked read-only.
Repeated calls with identical input are deterministic (pure NumPy
arithmetic, no randomness, no mutable module-level state).
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np

from venus_rt.rt.korkin_single_layer.diffuse_scattering_operator import (
    apply_diffuse_scattering_operator,
)
from venus_rt.rt.korkin_single_layer.direct_beam_surface_reflection import (
    direct_beam_lambertian_reflection_boa,
)
from venus_rt.rt.korkin_single_layer.fourier_single_scattering import (
    atmosphere_single_scattering_fourier_downward,
    atmosphere_single_scattering_fourier_upward,
)
from venus_rt.rt.korkin_single_layer.gauss_seidel_sweep import (
    pack_to_mu_full,
    unpack_from_mu_full,
)
from venus_rt.rt.multilayer.direct_beam import _validated_mu0
from venus_rt.rt.multilayer.fourier_scattering import MultilayerFourierOperatorLibrary

__all__ = [
    "MultilayerGaussSeidelSweepResult",
    "one_multilayer_gauss_seidel_sweep",
    "local_direct_source_downward",
    "local_direct_source_upward",
]


def local_direct_source_downward(tau_a, delta_tau, m, mu0, xk_rt, mu_h):
    """The local (per-element) direct-solar Fourier source for the
    DOWNWARD direction, shared verbatim between this module's own sweep
    and T040H's atmospheric single-scattering seed builder (T040H's own
    instruction 4: "use the same internal local-direct helper/equations
    as T040G so the two implementations cannot silently drift").
    Reuses T030L2's already-validated, `expm1`-stabilized closed form
    UNCHANGED, attenuated by the beam's own already-accumulated
    ``exp(-tau_a/mu0)``.
    """
    return np.exp(-tau_a / mu0) * atmosphere_single_scattering_fourier_downward(mu_h, mu0, m, delta_tau, xk_rt)


def local_direct_source_upward(tau_a, delta_tau, m, mu0, xk_rt, mu_h):
    """The local (per-element) direct-solar Fourier source for the
    UPWARD (atmosphere-only) direction -- see `local_direct_source_
    downward` above. Reuses T030L2's own `tau=0, tau0=delta_tau`
    reduction UNCHANGED.
    """
    return np.exp(-tau_a / mu0) * atmosphere_single_scattering_fourier_upward(-mu_h, mu0, m, 0.0, delta_tau, xk_rt)


def _validated_fourier_order(m) -> int:
    if isinstance(m, bool) or not isinstance(m, (int, np.integer)):
        raise ValueError(f"m must be a plain (non-bool) integer, got {m!r}")
    if m < 0:
        raise ValueError(f"m must be >= 0, got {m!r}")
    return int(m)


def _validated_operator_library(operator_library) -> MultilayerFourierOperatorLibrary:
    if not isinstance(operator_library, MultilayerFourierOperatorLibrary):
        raise ValueError(
            "operator_library must be a MultilayerFourierOperatorLibrary (T040F), "
            f"got {type(operator_library)!r}"
        )
    return operator_library


@dataclass(frozen=True)
class MultilayerGaussSeidelSweepResult:
    """The state after exactly one complete multilayer Gauss-Seidel
    sweep (downward -> BOA -> upward) for one Fourier order.

    Attributes
    ----------
    m : int
    I_down : numpy.ndarray, shape ``(n_elements + 1, ng1)``
        ``I_down[0, :] == 0`` exactly (TOA).
    I_up : numpy.ndarray, shape ``(n_elements + 1, ng1)``
        ``I_up[n_elements, :]`` set by the BOA Lambertian boundary --
        exactly ``0`` for `m>0` or a zero-albedo surface.
    """

    m: int
    I_down: np.ndarray
    I_up: np.ndarray


def one_multilayer_gauss_seidel_sweep(
    operator_library: MultilayerFourierOperatorLibrary,
    m,
    mu0,
    I_down_in,
    I_up_in,
) -> MultilayerGaussSeidelSweepResult:
    """Perform exactly one complete multilayer Gauss-Seidel sweep
    (downward -> BOA Lambertian boundary -> upward) for one Fourier
    order `m` (this task's core objective). **No iteration driver** --
    call this once; T040H is responsible for any repeated invocation.

    Parameters
    ----------
    operator_library : MultilayerFourierOperatorLibrary
        T040F's already-built per-physical-layer, per-Fourier-order
        operator library. Provides `grid` (T040C, hence `profile`,
        T040B) and `quadrature` (T030C) -- both read from this single
        object rather than accepted as separate, potentially
        inconsistent arguments (this module's own deliberate API
        choice: T030L3's own `W`/`m`/`xk_rt` correspondence could not be
        verified internally, this module avoids that class of caller
        error entirely by deriving everything geometry/operator-related
        from one already-self-consistent object). Never mutated.
    m : int
        Fourier order, ``>= 0``. Must be ``< operator_library.nm``.
    mu0 : float
        Direct-beam propagation-direction cosine. Validated via
        `multilayer.direct_beam._validated_mu0` (strict ``0 < mu0 <=
        1``, no silent clipping -- this task's own multilayer-module
        convention, T040D/T040E).
    I_down_in, I_up_in : array_like, shape ``(n_elements + 1, ng1)``
        The input state. **Never mutated** -- private working copies are
        made internally and updated sequentially in place to implement
        true Gauss-Seidel semantics.

    Returns
    -------
    MultilayerGaussSeidelSweepResult
    """
    operator_library = _validated_operator_library(operator_library)
    m = _validated_fourier_order(m)
    if m >= operator_library.nm:
        raise ValueError(f"m={m!r} is out of range for operator_library.nm={operator_library.nm!r}")
    mu0_val = _validated_mu0(mu0)

    grid = operator_library.grid
    quadrature = operator_library.quadrature
    ng1 = quadrature.ng1
    n_elements = grid.n_elements

    I_down_in_arr = np.asarray(I_down_in, dtype=float)
    I_up_in_arr = np.asarray(I_up_in, dtype=float)
    expected_shape = (n_elements + 1, ng1)
    if I_down_in_arr.shape != expected_shape:
        raise ValueError(f"I_down_in must have shape {expected_shape}, got {I_down_in_arr.shape!r}")
    if I_up_in_arr.shape != expected_shape:
        raise ValueError(f"I_up_in must have shape {expected_shape}, got {I_up_in_arr.shape!r}")
    if not np.all(np.isfinite(I_down_in_arr)) or not np.all(np.isfinite(I_up_in_arr)):
        raise ValueError("I_down_in/I_up_in must be finite")

    mu_h = quadrature.mu_hemisphere  # read-only use
    w_h = quadrature.w_hemisphere  # read-only use
    tau_b = grid.tau_element_boundary  # read-only use
    tau0_val = float(grid.profile.tau_total)
    rho_val = float(grid.profile.surface.albedo)

    # Private working copies -- never mutate caller-owned arrays.
    I_down = np.array(I_down_in_arr, dtype=float, copy=True)
    I_up = np.array(I_up_in_arr, dtype=float, copy=True)

    # Enforce the exact TOA diffuse boundary condition regardless of
    # whatever was passed in at row 0.
    I_down[0, :] = 0.0

    def diffuse_source_at(W, i: int):
        """J = W @ I at element boundary i, in mu_hemisphere-keyed
        (up, down) form, reading the CURRENT (possibly just-updated)
        working arrays -- `W` is the CALLING element's own operator,
        supplied explicitly so the same element's update always uses
        the SAME parent-layer operator at both of its own boundaries
        (module docstring, "Diffuse source")."""
        vec = pack_to_mu_full(I_up[i, :], I_down[i, :], quadrature)
        J_full = apply_diffuse_scattering_operator(W, vec)
        return unpack_from_mu_full(J_full, quadrature)

    # --- Downward sweep: TOA -> BOA ---
    for e in range(n_elements):
        tau_a = float(tau_b[e])
        delta_tau = float(grid.element_delta_tau_ext[e])
        operator = operator_library.operator_for_element(e, m)
        xk_rt = operator.xk_rt_gs
        W = operator.W

        _, J_a_down = diffuse_source_at(W, e)  # I_down[e,:] fresh (this sweep); I_up[e,:] stale (prev iter)
        _, J_b_down = diffuse_source_at(W, e + 1)  # both stale (prev iter)
        J_bar_down = 0.5 * (J_a_down + J_b_down)

        local_ss = local_direct_source_downward(tau_a, delta_tau, m, mu0_val, xk_rt, mu_h)
        attenuation = np.exp(-delta_tau / mu_h)

        I_down[e + 1, :] = I_down[e, :] * attenuation + local_ss + (1.0 - attenuation) * J_bar_down

    # --- BOA Lambertian boundary (this task's instruction 12/13) ---
    if m == 0 and rho_val > 0.0:
        diffuse_flux_term = 2.0 * rho_val * np.sum(w_h * mu_h * I_down[n_elements, :])
        direct_term = direct_beam_lambertian_reflection_boa(rho_val, mu0_val, tau0_val)
        I_up[n_elements, :] = diffuse_flux_term + direct_term  # isotropic: identical for every column
    else:
        I_up[n_elements, :] = 0.0

    # --- Upward sweep: BOA -> TOA ---
    for e in range(n_elements - 1, -1, -1):
        tau_a = float(tau_b[e])
        delta_tau = float(grid.element_delta_tau_ext[e])
        operator = operator_library.operator_for_element(e, m)
        xk_rt = operator.xk_rt_gs
        W = operator.W

        J_a_up, _ = diffuse_source_at(W, e)  # I_up[e,:] stale (prev iter); I_down[e,:] already fresh
        J_b_up, _ = diffuse_source_at(W, e + 1)  # I_up[e+1,:] fresh (this upward sweep, or BOA); I_down[e+1,:] fresh
        J_bar_up = 0.5 * (J_a_up + J_b_up)

        local_ss = local_direct_source_upward(tau_a, delta_tau, m, mu0_val, xk_rt, mu_h)
        attenuation = np.exp(-delta_tau / mu_h)

        I_up[e, :] = I_up[e + 1, :] * attenuation + local_ss + (1.0 - attenuation) * J_bar_up

    I_down.setflags(write=False)
    I_up.setflags(write=False)

    return MultilayerGaussSeidelSweepResult(m=m, I_down=I_down, I_up=I_up)
