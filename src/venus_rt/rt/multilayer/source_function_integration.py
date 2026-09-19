"""Source-function integration of the T040H Gauss-node Fourier field to
an arbitrary (non-Gauss-node) user viewing direction, or to an internal
physical level, for one fixed Fourier order (T040I, TASK_QUEUE.md,
`tests/korkin/MULTILAYER_BENCHMARK_SPEC.md` §11/§15/§28).

**Returns a second-and-higher-order ("2+") Fourier coefficient only --
no azimuthal `cos(m*phi)` reconstruction, no combination with T040E's
exact single scattering, no final benchmark radiance.** T040J owns
both of those later steps.

-------------------------------------------------------------------------
Source-integration moment semantics -- FROZEN FROM PRIMARY EVIDENCE, not
assumed (this task's instruction 2, a mandatory evidence gate)
-------------------------------------------------------------------------

Before writing this module, the archived read-only `korkins/gsit_
multilayer` reference (commit `6f24ca35e1c139c394108e91f69d5b9a42951d66`)
was inspected directly, specifically `gsit.py` (the TRUE top-level
orchestrator -- `main_gsit.py`'s own `__main__` block, previously
identified as the "authoritative case definitions" driver for BENCHMARK
PROFILE SELECTION per T040A/D038, never itself calls `srcfintdn`/
`srcfintup`/`sglscat`; it only reproduces the Gauss-node field for a
crude illustrative plot. `gsit.py`'s own `gsit(...)` function is the
driver that actually performs source-function integration and exact
single scattering and combines them -- the only place in the whole
repository where this combination happens):

    nk = min(nxk, ng2)                                              # gsit.py line 50
    Imup, Imdn = gsitm(m, nit, ..., xk[:, 0:nk], nlro, nk, srfa)     # line 86-87 -- GS solve, TRUNCATED
    I2mdn = srcfintdn(m, mu, mu0, Img05, ..., xk[:, 0:nk], nlro, nk) # line 97-98 -- SFI, TRUNCATED (SAME slice)
    I2mup = srcfintup(m, mu, mu0, Img05, ..., xk[:, 0:nk], nlro, nk, Igboa, srfa)  # line 108-109 -- SFI, TRUNCATED
    I1up, I1dn = sglscat(tau, ssa, nlro, xk, nxk, mu0, ...)         # line 118 -- EXACT single, FULL (untruncated)

This is unambiguous, not merely "the same as T040F assumed without
checking" (this task's own explicit warning): `srcfintdn`/`srcfintup`
receive the IDENTICAL `xk[:, 0:nk]` slice as the GS solve itself --
`nol, nk = xk[:, 0:nk].shape` inside each function, and `xmom =
xk[iol, :]` (the already-truncated slice) is the ONLY moment source used
to build each function's own internal `wpij` (the diffuse-source
weighting). `sglscat`, by contrast, receives the FULL `xk`/`nxk` on the
very next line. **Answer: A -- the GS-truncated moment set, exactly
T040F's own `xk_rt_gs` (`nk=min(len(xk_eff),2*ng1)`), never T040E's
separate untruncated moments.** No contradiction with the expected
answer was found; no STOP was required. This module therefore reuses
`LayerFourierScatteringOperator.xk_rt_gs` (T040F, already computed once
per physical layer/Fourier order) for the user-direction scattering row
below -- it builds NO new phase-moment library and never touches T040E's
own full-moment `xk_eff`/`xk_rt` machinery (`single_scattering.py`,
unchanged, unused here). See `tests/korkin/MULTILAYER_BENCHMARK_SPEC.md`
§28 for the same finding recorded at the specification level.

**Surface-boundary bookkeeping deliberately diverges from the archived
reference's own I1/I2 split (this task's own instruction 4, "preserve
the EXISTING PROJECT convention")**: `srcfintup`'s own BOA term is
`2*srfa*dot(Igboa, mup*w)` ONLY ("no direct sunbeam bouncing", its own
comment) -- upstream's own `sglscat`/`I1up` already folds the direct
surface reflection into "single scattering" there. This project's own
`single_scattering.py` (T040E) keeps the direct-surface term
STRUCTURALLY SEPARATE from exact atmospheric single scattering (never
folded in, `direct_surface_boundary_intensity` vs
`atmospheric_boundary_intensity`, D042) -- exactly mirroring T030M/D030's
own already-validated convention, where `I_single` is atmosphere-only by
construction and `I_2plus = I_total - I_single` therefore legitimately
retains the FULL Lambertian surface term (direct + diffuse). This
module's own BOA boundary (instruction 11) therefore includes BOTH
terms, unlike upstream's own narrower `I2up` -- a deliberate,
already-frozen project convention difference, not an oversight.

-------------------------------------------------------------------------
Direct 2+ bookkeeping (this task's instructions 3/26) -- no local
direct-solar term anywhere in this module's own production recurrence
-------------------------------------------------------------------------

Reuses the archived reference's own `srcfintdn`/`srcfintup` algebraic
STRUCTURE (not code): the recurrence never adds a local first-order
term (their own comment, "SS is neither added nor subtracted") -- by
linearity of the diffuse-source operator this directly produces the
2+-only field, without an "add total, then subtract single" step. This
module therefore never imports `single_scattering.py` (T040E) or
`gauss_seidel_sweep.local_direct_source_downward`/`_upward` (T040G) in
its own production recurrence -- those remain reserved for (a) later
final-radiance assembly (T040J), and (b) this task's own test-only
add/subtract-single equivalence oracle (instruction 20), which proves
the two routes agree without shipping two competing production paths.

-------------------------------------------------------------------------
"2+" meaning, restated for the arbitrary-direction case (this task's
instruction 4, mirroring T040H/D045's own already-frozen rule)
-------------------------------------------------------------------------

For `m=0` over a reflecting surface, the returned coefficient legitimately
contains: direct surface reflection; diffuse atmospheric radiation
reflected by the surface; atmosphere-surface coupling; atmospheric
second-and-higher scattering -- a residual relative to EXACT ATMOSPHERIC
single scattering (T040E), never with the surface term subtracted back
out.

-------------------------------------------------------------------------
User-direction scattering row / element midpoint source (this task's
instructions 7/9/13)
-------------------------------------------------------------------------

Reuses T030M's own already-validated, generic
`user_direction_scattering_row`/`layer_midpoint_diffuse_source`
UNCHANGED (`P_user,j^m = p_rt^m(mu,mu_full[j])`, `W_user,j^m =
w_full[j]*P_user,j^m`, `J_mid = I_mid_full @ W_user`) -- neither function
has any grid-specific logic, so they generalize to the multilayer case
with zero modification. What IS new here is the PER-ELEMENT lookup:
each element `e` uses its own parent PHYSICAL layer's own `xk_rt_gs`
(T040F) to build its own `W_user_row` -- at a physical interface, the
element above and the element below may therefore use DIFFERENT
material rows on the SAME stored boundary field (this task's own
instruction 9's "this is intentional", exactly the same convention
T040G/T040H already established for the diffuse operator itself).
`W_user_row` is built ONCE PER (physical layer, m, mu) and cached for
the duration of one integration call (this task's own instruction 29) --
never rebuilt per element.

-------------------------------------------------------------------------
Gauss-field packing (this task's instruction 8)
-------------------------------------------------------------------------

Uses the FINAL T040H Gauss field (`gs_result.I_down_final`/`I_up_final`)
-- never the atmospheric single seed or a stale iteration -- packed via
T030L3's own already-validated `pack_to_mu_full`, at every element
boundary, then arithmetically averaged per element (this task's own
instruction 9).
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np

from venus_rt.rt.korkin_single_layer.direct_beam_surface_reflection import (
    direct_beam_lambertian_reflection_boa,
)
from venus_rt.rt.korkin_single_layer.gauss_seidel_sweep import pack_to_mu_full
from venus_rt.rt.korkin_single_layer.source_function_integration import (
    layer_midpoint_diffuse_source,
    user_direction_scattering_row,
)
from venus_rt.rt.multilayer.direct_beam import _validated_mu0
from venus_rt.rt.multilayer.element_grid import MultilayerElementGrid
from venus_rt.rt.multilayer.fourier_scattering import MultilayerFourierOperatorLibrary
from venus_rt.rt.multilayer.gauss_seidel_iteration import MultilayerGaussSeidelIterationResult

__all__ = [
    "MultilayerSourceIntegrationResult",
    "multilayer_gauss_field_layer_midpoints",
    "multilayer_user_direction_scattering_rows_by_layer",
    "multilayer_source_function_integration_downward",
    "multilayer_source_function_integration_upward",
    "multilayer_arbitrary_direction_source_function_integration",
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


def _validated_gs_result(gs_result, operator_library, m: int) -> MultilayerGaussSeidelIterationResult:
    if not isinstance(gs_result, MultilayerGaussSeidelIterationResult):
        raise ValueError(
            f"gs_result must be a MultilayerGaussSeidelIterationResult (T040H), got {type(gs_result)!r}"
        )
    if gs_result.m != m:
        raise ValueError(f"gs_result.m ({gs_result.m!r}) does not match the requested m ({m!r})")
    grid = operator_library.grid
    expected_shape = (grid.n_elements + 1, operator_library.quadrature.ng1)
    for field_name in ("I_down_final", "I_up_final"):
        arr = getattr(gs_result, field_name)
        if arr.shape != expected_shape:
            raise ValueError(f"gs_result.{field_name} must have shape {expected_shape}, got {arr.shape!r}")
        if not np.all(np.isfinite(arr)):
            raise ValueError(f"gs_result.{field_name} must be finite")
    return gs_result


def multilayer_gauss_field_layer_midpoints(
    operator_library: MultilayerFourierOperatorLibrary, gs_result: MultilayerGaussSeidelIterationResult
) -> np.ndarray:
    """`I_mid_full[e, :]`, the T040H-FINAL accumulated Gauss field at
    every element midpoint, packed into `mu_full` order (this task's
    instructions 8-9). Uses `gs_result.I_down_final`/`I_up_final` --
    never `I_down_single`/`I_up_single`/`I_down_initial`/`I_up_initial`.

    Parameters
    ----------
    operator_library : MultilayerFourierOperatorLibrary
        Only `grid.n_elements`/`quadrature` are read; never mutated.
    gs_result : MultilayerGaussSeidelIterationResult
        A completed T040H result. Never mutated.

    Returns
    -------
    numpy.ndarray, shape ``(n_elements, 2*ng1)``
    """
    operator_library = _validated_operator_library(operator_library)
    grid = operator_library.grid
    quadrature = operator_library.quadrature
    n_elements = grid.n_elements
    ng1 = quadrature.ng1

    packed_boundaries = np.empty((n_elements + 1, 2 * ng1), dtype=float)
    for i in range(n_elements + 1):
        packed_boundaries[i, :] = pack_to_mu_full(gs_result.I_up_final[i, :], gs_result.I_down_final[i, :], quadrature)

    return 0.5 * (packed_boundaries[:-1, :] + packed_boundaries[1:, :])


def multilayer_user_direction_scattering_rows_by_layer(
    operator_library: MultilayerFourierOperatorLibrary, m, mu
) -> list:
    """Build the per-PHYSICAL-layer user-direction scattering row
    (T030M's own `user_direction_scattering_row`, reused UNCHANGED),
    using each layer's own T040F `xk_rt_gs` (this task's own instruction
    2's answer/instruction 13) -- built ONCE per physical layer, cached
    for the duration of one integration call (instruction 29), never
    rebuilt per element.

    Parameters
    ----------
    operator_library : MultilayerFourierOperatorLibrary
    m : int
        Fourier order, ``>= 0``. Must be ``< operator_library.nm``.
    mu : float
        Arbitrary user viewing-direction cosine, validated.

    Returns
    -------
    list of numpy.ndarray
        Length ``grid.n_physical_layers``, each shape ``(2*ng1,)``.
    """
    operator_library = _validated_operator_library(operator_library)
    m = _validated_fourier_order(m)
    if m >= operator_library.nm:
        raise ValueError(f"m={m!r} is out of range for operator_library.nm={operator_library.nm!r}")
    mu_val = _validated_user_mu(mu)
    quadrature = operator_library.quadrature
    n_layers = operator_library.grid.n_physical_layers

    return [
        user_direction_scattering_row(quadrature, m, mu_val, operator_library.operator_for_layer(layer, m).xk_rt_gs)
        for layer in range(n_layers)
    ]


@dataclass(frozen=True)
class MultilayerSourceIntegrationResult:
    """Second-and-higher-order ("2+") Fourier coefficient at every
    element boundary, one Fourier order, one arbitrary user direction
    (this task's core objective).

    Attributes
    ----------
    m : int
    mu : float
        The requested user direction cosine.
    direction : str
        ``"downward"`` (``mu>0``) or ``"upward"`` (``mu<0``).
    boundary_intensity : numpy.ndarray, shape ``(n_elements + 1,)``
        The 2+ coefficient at every element boundary, TOA-to-BOA
        ordered (index 0 = TOA, index ``n_elements`` = BOA), regardless
        of integration direction.
    J_mid : numpy.ndarray, shape ``(n_elements,)``
        Diagnostic: the per-element diffuse source actually used.
    """

    grid: MultilayerElementGrid
    m: int
    mu: float
    direction: str
    boundary_intensity: np.ndarray
    J_mid: np.ndarray

    def intensity_at_physical_level(self, level: int) -> float:
        """`boundary_intensity` at physical level `level`'s own EXACT
        element-boundary index (T040C, never interpolated -- this
        task's instructions 6/23)."""
        idx = self.grid.element_boundary_index_for_physical_level(level)
        return float(self.boundary_intensity[idx])


def multilayer_source_function_integration_downward(
    operator_library: MultilayerFourierOperatorLibrary,
    m,
    mu,
    gs_result: MultilayerGaussSeidelIterationResult,
    *,
    W_user_rows_by_layer=None,
) -> MultilayerSourceIntegrationResult:
    """Downward (``mu > 0``) direct-2+ source-function integration,
    TOA -> BOA (this task's instruction 10): ``I_2plus(TOA) = 0``, then
    for each element ``e``::

        a = exp(-dtau_e / mu); b = 1 - a
        I_2plus[e+1] = a * I_2plus[e] + b * J_mid[e]

    **No local direct-solar term** (this task's instructions 3/26).

    Parameters
    ----------
    operator_library : MultilayerFourierOperatorLibrary
        T040F's already-built operator library. Never mutated.
    m : int
        Fourier order, ``>= 0``. Must match `gs_result.m` and be
        ``< operator_library.nm``.
    mu : float
        Requested viewing direction cosine, strictly ``> 0``.
    gs_result : MultilayerGaussSeidelIterationResult
        A completed T040H result for this SAME `m` (its FINAL field is
        used -- this task's instruction 8).
    W_user_rows_by_layer : list of numpy.ndarray, optional
        Test-only override (this task's instructions 18/24's negative
        controls) -- built internally via
        `multilayer_user_direction_scattering_rows_by_layer` when
        omitted.

    Returns
    -------
    MultilayerSourceIntegrationResult
    """
    operator_library = _validated_operator_library(operator_library)
    m = _validated_fourier_order(m)
    mu_val = _validated_user_mu(mu)
    if mu_val <= 0.0:
        raise ValueError(f"multilayer_source_function_integration_downward requires mu > 0, got {mu!r}")
    gs_result = _validated_gs_result(gs_result, operator_library, m)

    grid = operator_library.grid
    n_elements = grid.n_elements

    if W_user_rows_by_layer is None:
        W_user_rows_by_layer = multilayer_user_direction_scattering_rows_by_layer(operator_library, m, mu_val)

    I_mid_full = multilayer_gauss_field_layer_midpoints(operator_library, gs_result)

    J_mid = np.empty(n_elements, dtype=float)
    for e in range(n_elements):
        layer = int(grid.element_parent_layer[e])
        J_mid[e] = layer_midpoint_diffuse_source(I_mid_full[e : e + 1, :], W_user_rows_by_layer[layer])[0]

    tau_b = grid.tau_element_boundary
    I2 = np.zeros(n_elements + 1, dtype=float)
    for e in range(n_elements):
        dtau = float(tau_b[e + 1] - tau_b[e])
        attenuation = np.exp(-dtau / mu_val)
        I2[e + 1] = I2[e] * attenuation + (1.0 - attenuation) * J_mid[e]

    return MultilayerSourceIntegrationResult(
        grid=grid, m=m, mu=mu_val, direction="downward", boundary_intensity=I2, J_mid=J_mid
    )


def multilayer_source_function_integration_upward(
    operator_library: MultilayerFourierOperatorLibrary,
    m,
    mu,
    mu0,
    gs_result: MultilayerGaussSeidelIterationResult,
    *,
    W_user_rows_by_layer=None,
) -> MultilayerSourceIntegrationResult:
    """Upward (``mu < 0``) direct-2+ source-function integration,
    BOA -> TOA (this task's instructions 11-12), ``mup = abs(mu)``.

    BOA boundary (this task's instruction 11, preserving the EXISTING
    project convention -- module docstring): for `m=0`, `rho>0`::

        I_2plus(BOA) = 2*rho*sum_j(w_j*mu_j*I_down_final(BOA,j))
                       + 2*rho*mu0*exp(-tau_total/mu0)

    (the SAME formula T040G/T040H's own BOA boundary already computes,
    verified to agree). For `m>0` or `rho=0`, ``I_2plus(BOA) = 0``.

    Then, for each element ``e`` (BOA -> TOA)::

        a = exp(-dtau_e / mup); b = 1 - a
        I_2plus[e] = a * I_2plus[e+1] + b * J_mid[e]

    **No local direct-solar term** (this task's instructions 3/26).

    Parameters
    ----------
    operator_library, m, gs_result, W_user_rows_by_layer
        As `multilayer_source_function_integration_downward`.
    mu : float
        Requested viewing direction cosine, strictly ``< 0``.
    mu0 : float
        Direct-beam propagation-direction cosine (needed only for the
        BOA direct-surface term).

    Returns
    -------
    MultilayerSourceIntegrationResult
    """
    operator_library = _validated_operator_library(operator_library)
    m = _validated_fourier_order(m)
    mu_val = _validated_user_mu(mu)
    if mu_val >= 0.0:
        raise ValueError(f"multilayer_source_function_integration_upward requires mu < 0, got {mu!r}")
    mu0_val = _validated_mu0(mu0)
    gs_result = _validated_gs_result(gs_result, operator_library, m)

    grid = operator_library.grid
    quadrature = operator_library.quadrature
    n_elements = grid.n_elements
    mup_val = -mu_val
    rho = float(grid.profile.surface.albedo)
    tau0 = float(grid.profile.tau_total)

    if W_user_rows_by_layer is None:
        W_user_rows_by_layer = multilayer_user_direction_scattering_rows_by_layer(operator_library, m, mu_val)

    I_mid_full = multilayer_gauss_field_layer_midpoints(operator_library, gs_result)

    J_mid = np.empty(n_elements, dtype=float)
    for e in range(n_elements):
        layer = int(grid.element_parent_layer[e])
        J_mid[e] = layer_midpoint_diffuse_source(I_mid_full[e : e + 1, :], W_user_rows_by_layer[layer])[0]

    tau_b = grid.tau_element_boundary
    I2 = np.zeros(n_elements + 1, dtype=float)
    if m == 0 and rho > 0.0:
        diffuse_flux_term = 2.0 * rho * np.sum(
            quadrature.w_hemisphere * quadrature.mu_hemisphere * gs_result.I_down_final[n_elements, :]
        )
        direct_term = direct_beam_lambertian_reflection_boa(rho, mu0_val, tau0)
        I2[n_elements] = diffuse_flux_term + direct_term
    else:
        I2[n_elements] = 0.0

    for e in range(n_elements - 1, -1, -1):
        dtau = float(tau_b[e + 1] - tau_b[e])
        attenuation = np.exp(-dtau / mup_val)
        I2[e] = I2[e + 1] * attenuation + (1.0 - attenuation) * J_mid[e]

    return MultilayerSourceIntegrationResult(
        grid=grid, m=m, mu=mu_val, direction="upward", boundary_intensity=I2, J_mid=J_mid
    )


def multilayer_arbitrary_direction_source_function_integration(
    operator_library: MultilayerFourierOperatorLibrary,
    m,
    mu,
    mu0,
    gs_result: MultilayerGaussSeidelIterationResult,
    *,
    W_user_rows_by_layer=None,
) -> MultilayerSourceIntegrationResult:
    """Dispatch to `multilayer_source_function_integration_downward`
    (``mu>0``) or `..._upward` (``mu<0``) by the sign of `mu` --
    ``mu=0`` is rejected.

    Returns
    -------
    MultilayerSourceIntegrationResult
    """
    mu_val = _validated_user_mu(mu)
    if mu_val > 0.0:
        return multilayer_source_function_integration_downward(
            operator_library, m, mu_val, gs_result, W_user_rows_by_layer=W_user_rows_by_layer
        )
    return multilayer_source_function_integration_upward(
        operator_library, m, mu_val, mu0, gs_result, W_user_rows_by_layer=W_user_rows_by_layer
    )
