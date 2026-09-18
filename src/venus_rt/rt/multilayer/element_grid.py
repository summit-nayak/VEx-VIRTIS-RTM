"""Physical-layer -> element-layer optical-depth splitting (T040C,
TASK_QUEUE.md, `tests/korkin/MULTILAYER_BENCHMARK_SPEC.md` §8/§9).

**Geometric/data transformation only.** This module derives a finer
optical-depth ELEMENT grid from an already-validated `VerticalProfile`
(T040B), for later use by the multilayer RT solver (T040D onward). It
implements NO radiative-transfer physics whatsoever -- no direct-beam
attenuation, no single/multiple scattering, no Fourier operators, no
Gauss-Seidel sweeps, no surface radiance, no source-function
integration. It ends at a validated, purely geometric, discretized
atmospheric grid.

-------------------------------------------------------------------------
Splitting rule (`MULTILAYER_BENCHMARK_SPEC.md` §8, `splittau`'s own
independently-specified mathematics -- never translated/copied from
upstream source, CLAUDE.md §5)
-------------------------------------------------------------------------

For physical layer ``i`` with total extinction optical depth
``DeltaTau_i = profile.delta_tau_ext[i] >= 0`` and a caller-supplied
maximum element optical thickness ``dtau_max > 0``:

    n_i             = ceil(DeltaTau_i / dtau_max)      (positive DeltaTau_i)
    delta_tau_element = DeltaTau_i / n_i

so every element of layer ``i`` has the SAME optical thickness,
``delta_tau_element <= dtau_max`` (equality only when ``DeltaTau_i`` is
an exact multiple of ``dtau_max``).

**Zero-extinction physical layer (this task's own instruction 2):** the
reference specification (`MULTILAYER_BENCHMARK_SPEC.md` §8) gives no
stated convention for ``DeltaTau_i == 0`` -- the literal formula
``ceil(0 / dtau_max) = 0`` would silently DROP a zero-extinction
physical layer from the element grid entirely, which this project has
not verified against upstream's actual runtime behaviour (no upstream
code was executed for this task; T040A's own read-only-inspection
policy, DECISIONS.md D038, is unchanged) and which would also break the
physical-level <-> element-boundary bijection this module's own §5/§9
invariants depend on. Per this task's own explicit instruction ("define
and document a safe project convention rather than guessing upstream
behavior"), this module adopts the PREFERRED convention stated there:
a zero-extinction physical layer retains exactly ONE zero-thickness
element (``n_i = 1``, ``delta_tau_element = 0``), preserving both of its
physical boundaries and its physical-layer identity. Transport across a
zero-thickness element trivially reduces to the identity map
(``exp(-0) = 1``) -- consistent with, and a strict generalization of,
T040B's own vacuum-layer convention (``ssa = 0`` at zero extinction).

-------------------------------------------------------------------------
Numerically robust split count (this task's own instruction 3)
-------------------------------------------------------------------------

A layer whose optical depth is a MATHEMATICALLY exact multiple of
``dtau_max`` can, after ordinary floating-point division, compute a
ratio a few ULPs above the intended integer (e.g. ``0.3*3/0.01`` can
round to `89.99999999999999` instead of `90`, or a division can round
to `2.0000000000000004` instead of `2.0`) -- naive `ceil` would then
allocate one spurious extra element. This module SNAPS the ratio to the
nearest integer only when the deviation is at most
``_SPLIT_COUNT_SNAP_TOL_ULPS`` (`50`) floating-point ULPs of the ratio's
own magnitude (`50 * numpy.finfo(float).eps * max(1, |ratio|)`) --
tight enough to catch only literal floating-point representation noise
from a handful of arithmetic operations (a few ULPs, `~1e-16`-`1e-14`
relative), twelve-plus orders of magnitude below any physically
meaningful optical-depth uncertainty, and explicitly NOT a "loose
scientific tolerance" that could mask a genuinely thicker layer (this
task's own explicit warning). Values strictly outside this tiny band
are `ceil`-ed normally, with no snapping.

-------------------------------------------------------------------------
Physical-boundary preservation (this task's own instructions 6/7)
-------------------------------------------------------------------------

Each physical layer is split INDEPENDENTLY between its own EXACT
cumulative-optical-depth endpoints (`profile.tau_level[i]`,
`profile.tau_level[i+1]`) via `numpy.linspace(tau_top, tau_bottom,
n_i+1)` -- the SAME endpoint-exactness construction T030E's own
`element_layer_grid` already uses and DECISIONS.md D017 already
justifies (`linspace` is documented to set its first/last output
elements to EXACTLY the requested `start`/`stop`, not merely to within
rounding). This module NEVER builds one global uniform tau grid and
interpolates the atmosphere onto it -- every original physical boundary
therefore appears in the element-boundary array BY CONSTRUCTION, not
merely to within a numerical tolerance. No altitude value is invented
or interpolated anywhere in this module -- element boundaries are pure
optical-depth integration points, not new physical observations
(this task's own instruction 7); only the EXACT physical-level altitudes
already validated by `VerticalProfile` are ever meaningful.

-------------------------------------------------------------------------
Physical-level -> element-boundary mapping (`MULTILAYER_BENCHMARK_SPEC.md`
§9, this task's own instruction 5)
-------------------------------------------------------------------------

    physical_level_element_index[0] = 0
    physical_level_element_index[k] = sum_{i=0}^{k-1} n_i      (k > 0)

an EXACT integer cumulative sum (never an interpolation), because a
physical-layer boundary is, by the construction above, always also an
element-layer boundary. `tau_element_boundary[physical_level_element_
index[k]]` therefore equals `profile.tau_level[k]` EXACTLY (both are the
same `linspace` endpoint value, not merely close to within a tolerance).

-------------------------------------------------------------------------
Property inheritance / no duplicated arrays (this task's own
instructions 8/9/18)
-------------------------------------------------------------------------

`MultilayerElementGrid` stores ONLY new geometric arrays (split counts,
the element -> parent-physical-layer mask, cumulative element
boundaries, per-element extinction thickness). It does NOT copy or
duplicate any of `VerticalProfile`'s own per-layer optical-depth
components, single-scattering albedo, or phase-moment arrays -- every
element-level accessor (`single_scattering_albedo_for_element`,
`component_delta_tau_for_element`, `rayleigh_phase_moments_for_element`,
`aerosol_phase_moments_for_element`) looks the value up, on demand,
through `element_parent_layer` into the SAME immutable `profile` this
grid was built from. A large shared phase-moment array (e.g. the
frozen benchmark's own 1000-moment aerosol array) is therefore
referenced, never copied, regardless of how many elements a physical
layer is split into -- proven by an identity (`is`) check in this
module's own test suite, not merely observed to be numerically equal.

Single-scattering albedo is looked up DIRECTLY from
`profile.single_scattering_albedo[parent_layer]` (never recomputed from
split component arrays), giving EXACT equality with the parent value
(this task's own instruction 10) rather than a recompute that could
differ by floating-point noise.

-------------------------------------------------------------------------
Conservation (this task's own instructions 8/11/16)
-------------------------------------------------------------------------

For physical layer ``i`` split into ``n_i`` elements, EACH optical-depth
component is divided equally by ``n_i``
(`component_delta_tau_for_element`: `component_i / n_i`), exactly
mirroring the equal split of total extinction
(`delta_tau_element = DeltaTau_i / n_i`) -- so the ratio of any
component to total extinction is preserved algebraically for every
child element (`(component_i/n_i) / (DeltaTau_i/n_i) = component_i /
DeltaTau_i`), and summing any component back over layer i's own
``n_i`` elements reproduces `profile`'s own per-layer component value to
tight floating-point accuracy (`n_i` repeated equal-value floating-point
additions, not an accumulating discretization error). Column-total
extinction is conserved by construction (`tau_element_boundary[0] ==
0.0`, `tau_element_boundary[-1] == profile.tau_total`, both exact
`linspace` endpoints).

-------------------------------------------------------------------------
Phase moments
-------------------------------------------------------------------------

No phase moment is ever renormalized, truncated, or RT-scaled by this
module -- `rayleigh_phase_moments_for_element`/
`aerosol_phase_moments_for_element` return the SAME physical
(`(2l+1)`-scaled, T040B/T030G "level C") array `profile` already
validated, for whichever physical layer governs that element. No
``omega0/2`` (or any other RT-operator) scaling is applied anywhere in
this module.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import NamedTuple

import numpy as np

from venus_rt.rt.multilayer.vertical_profile import VerticalProfile

__all__ = [
    "MultilayerElementGrid",
    "multilayer_element_grid",
    "ElementOpticalDepthComponents",
]

#: Snap-to-nearest-integer tolerance for the split-count ratio
#: `DeltaTau_i / dtau_max`, in units of `numpy.finfo(float).eps` scaled
#: by the ratio's own magnitude -- see module docstring, "Numerically
#: robust split count", for the full derivation and the specific
#: floating-point examples this value was chosen to cover (a handful of
#: arithmetic operations' worth of ULP noise, not a physical tolerance).
_SPLIT_COUNT_SNAP_TOL_ULPS = 50.0


class ElementOpticalDepthComponents(NamedTuple):
    """The four optical-depth components of a single element layer,
    each the parent physical layer's own component divided equally by
    the physical layer's split count (module docstring, "Conservation").
    """

    rayleigh_scat: float
    aerosol_scat: float
    aerosol_abs: float
    gas_abs: float


def _validated_dtau_max(dtau_max) -> float:
    if isinstance(dtau_max, bool) or not isinstance(dtau_max, (int, float, np.integer, np.floating)):
        raise ValueError(f"dtau_max must be a plain (non-bool) real number, got {dtau_max!r}")
    dtau_max = float(dtau_max)
    if not np.isfinite(dtau_max):
        raise ValueError(f"dtau_max must be finite, got {dtau_max!r}")
    if dtau_max <= 0.0:
        raise ValueError(f"dtau_max must be > 0, got {dtau_max!r}")
    return dtau_max


def _split_count(delta_tau_ext_i: float, dtau_max: float) -> int:
    """`n_i` for one physical layer -- see module docstring for the
    zero-extinction convention and the floating-point snap rule."""
    if delta_tau_ext_i == 0.0:
        return 1  # preferred zero-extinction convention (module docstring)
    ratio = delta_tau_ext_i / dtau_max
    nearest_int = round(ratio)
    tol = _SPLIT_COUNT_SNAP_TOL_ULPS * np.finfo(float).eps * max(1.0, abs(ratio))
    if nearest_int >= 1 and abs(ratio - nearest_int) <= tol:
        ratio = float(nearest_int)
    return max(int(math.ceil(ratio)), 1)


@dataclass(frozen=True)
class MultilayerElementGrid:
    """A geometric, physical-property-preserving element-layer
    discretization of a validated `VerticalProfile`.

    Construct via `multilayer_element_grid(...)`, which performs all
    validation and construction (mirrors T040B's
    `vertical_profile(...)`/T030E's `element_layer_grid(...)` own
    factory-function convention) -- do not build this dataclass
    directly.

    Attributes
    ----------
    profile : VerticalProfile
        The validated parent atmospheric column this grid discretizes.
        Reused UNCHANGED -- this grid never copies or duplicates
        `profile`'s own arrays (module docstring).
    dtau_max : float
        The maximum requested element optical thickness, `> 0`.
    n_elements_by_physical_layer : numpy.ndarray, shape (n_layers,), int
        `n_i`, the split count of each physical layer (the `ndtau`
        semantics of `MULTILAYER_BENCHMARK_SPEC.md` §8).
    element_parent_layer : numpy.ndarray, shape (n_elements,), int
        For each element, the physical-layer index that governs its
        optical properties (the `mask` semantics of
        `MULTILAYER_BENCHMARK_SPEC.md` §8).
    physical_level_element_index : numpy.ndarray, shape (n_layers+1,), int
        For each physical LEVEL, the index into `tau_element_boundary`
        of that level's own exact element boundary (module docstring,
        "Physical-level -> element-boundary mapping").
    tau_element_boundary : numpy.ndarray, shape (n_elements+1,)
        Cumulative optical depth at every element boundary, TOA-anchored
        (`tau_element_boundary[0] == 0.0`,
        `tau_element_boundary[-1] == profile.tau_total`, both exact).
    element_delta_tau_ext : numpy.ndarray, shape (n_elements,)
        Per-element total extinction optical depth,
        `numpy.diff(tau_element_boundary)` -- the authoritative
        per-element thickness (mirrors T030E/D017's own
        `layer_thickness`-is-authoritative convention).
    """

    profile: VerticalProfile
    dtau_max: float
    n_elements_by_physical_layer: np.ndarray
    element_parent_layer: np.ndarray
    physical_level_element_index: np.ndarray
    tau_element_boundary: np.ndarray
    element_delta_tau_ext: np.ndarray

    # ---- counts ----

    @property
    def n_physical_layers(self) -> int:
        return self.profile.n_layers

    @property
    def n_physical_levels(self) -> int:
        return self.profile.n_levels

    @property
    def n_elements(self) -> int:
        return self.element_delta_tau_ext.shape[0]

    @property
    def n_element_boundaries(self) -> int:
        return self.tau_element_boundary.shape[0]

    # ---- compatibility aliases (secondary; MULTILAYER_BENCHMARK_SPEC.md
    # §8's own `mask`/`ndtau` naming, kept only for benchmark-comparison
    # readability -- the primary API is the scientifically descriptive
    # names above) ----

    @property
    def mask(self) -> np.ndarray:
        """Alias for `element_parent_layer` (upstream `mask` naming)."""
        return self.element_parent_layer

    @property
    def ndtau(self) -> np.ndarray:
        """Alias for `n_elements_by_physical_layer` (upstream `ndtau` naming)."""
        return self.n_elements_by_physical_layer

    # ---- mapping ----

    def parent_layer_for_element(self, element: int) -> int:
        """The physical-layer index governing element `element`."""
        if not (0 <= element < self.n_elements):
            raise ValueError(f"element index {element!r} out of range [0, {self.n_elements})")
        return int(self.element_parent_layer[element])

    def element_boundary_index_for_physical_level(self, level: int) -> int:
        """The EXACT index into `tau_element_boundary` of physical
        level `level`'s own boundary. Never interpolates."""
        if not (0 <= level < self.physical_level_element_index.shape[0]):
            raise ValueError(
                f"physical level index {level!r} out of range "
                f"[0, {self.physical_level_element_index.shape[0]})"
            )
        return int(self.physical_level_element_index[level])

    # ---- property inheritance (module docstring, "Property inheritance") ----

    def single_scattering_albedo_for_element(self, element: int) -> float:
        """`profile.single_scattering_albedo[parent_layer]`, looked up
        directly (never recomputed) -- exact equality with the parent
        value."""
        layer = self.parent_layer_for_element(element)
        return float(self.profile.single_scattering_albedo[layer])

    def component_delta_tau_for_element(self, element: int) -> ElementOpticalDepthComponents:
        """The four optical-depth components of `element`, each the
        parent physical layer's own component divided equally by that
        layer's split count."""
        layer = self.parent_layer_for_element(element)
        n = int(self.n_elements_by_physical_layer[layer])
        p = self.profile
        return ElementOpticalDepthComponents(
            rayleigh_scat=float(p.delta_tau_rayleigh_scat[layer]) / n,
            aerosol_scat=float(p.delta_tau_aerosol_scat[layer]) / n,
            aerosol_abs=float(p.delta_tau_aerosol_abs[layer]) / n,
            gas_abs=float(p.delta_tau_gas_abs[layer]) / n,
        )

    def rayleigh_phase_moments_for_element(self, element: int) -> np.ndarray:
        """The SAME (never copied) physical Rayleigh phase-moment array
        governing `element`'s parent physical layer."""
        layer = self.parent_layer_for_element(element)
        if self.profile.rayleigh_phase_moments is None:
            raise ValueError("profile has no Rayleigh phase-moment library (no Rayleigh scattering present)")
        return self.profile.rayleigh_phase_moments.moments_for_layer(layer)

    def aerosol_phase_moments_for_element(self, element: int) -> np.ndarray:
        """The SAME (never copied) physical aerosol phase-moment array
        governing `element`'s parent physical layer."""
        layer = self.parent_layer_for_element(element)
        if self.profile.aerosol_phase_moments is None:
            raise ValueError("profile has no aerosol phase-moment library (no aerosol scattering present)")
        return self.profile.aerosol_phase_moments.moments_for_layer(layer)


def multilayer_element_grid(profile: VerticalProfile, dtau_max: float) -> MultilayerElementGrid:
    """Split `profile`'s physical layers into optical-depth elements of
    thickness at most `dtau_max`, independently per physical layer,
    preserving every original physical boundary exactly.

    Parameters
    ----------
    profile : VerticalProfile
        An already-validated (T040B) atmospheric column. Never
        modified, never copied -- reused unchanged as this grid's own
        source of truth (this task's own instruction 21).
    dtau_max : float
        Maximum element optical thickness. Must be finite and `> 0`.

    Returns
    -------
    MultilayerElementGrid

    Raises
    ------
    ValueError
        If `dtau_max` is not a finite positive real number.
    """
    dtau_max = _validated_dtau_max(dtau_max)

    if not isinstance(profile, VerticalProfile):
        raise ValueError(f"profile must be a VerticalProfile, got {type(profile)!r}")

    n_layers = profile.n_layers
    ext = profile.delta_tau_ext
    tau_level = profile.tau_level

    n_i = np.empty(n_layers, dtype=np.int64)
    for i in range(n_layers):
        n_i[i] = _split_count(float(ext[i]), dtau_max)

    physical_level_element_index = np.empty(n_layers + 1, dtype=np.int64)
    physical_level_element_index[0] = 0
    physical_level_element_index[1:] = np.cumsum(n_i)

    boundary_chunks = []
    for i in range(n_layers):
        tau_top = float(tau_level[i])
        tau_bottom = float(tau_level[i + 1])
        n = int(n_i[i])
        chunk = np.linspace(tau_top, tau_bottom, n + 1)
        boundary_chunks.append(chunk if i == 0 else chunk[1:])
    tau_element_boundary = np.concatenate(boundary_chunks)

    element_delta_tau_ext = np.diff(tau_element_boundary)
    element_parent_layer = np.repeat(np.arange(n_layers, dtype=np.int64), n_i)

    tau_element_boundary.setflags(write=False)
    element_delta_tau_ext.setflags(write=False)
    element_parent_layer.setflags(write=False)
    n_i.setflags(write=False)
    physical_level_element_index.setflags(write=False)

    return MultilayerElementGrid(
        profile=profile,
        dtau_max=dtau_max,
        n_elements_by_physical_layer=n_i,
        element_parent_layer=element_parent_layer,
        physical_level_element_index=physical_level_element_index,
        tau_element_boundary=tau_element_boundary,
        element_delta_tau_ext=element_delta_tau_ext,
    )
