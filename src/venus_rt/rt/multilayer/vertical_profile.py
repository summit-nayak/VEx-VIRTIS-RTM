"""Vertically inhomogeneous atmospheric column data model (T040B,
TASK_QUEUE.md, `tests/korkin/MULTILAYER_BENCHMARK_SPEC.md`).

**Representation and invariants only.** This module defines the
production data structure that represents a vertically inhomogeneous
("multilayer") plane-parallel atmosphere for later T040 subtasks
(T040C onward). It contains NO element-layer splitting (T040C), NO
direct-beam propagation (T040D), NO single- or multiple-scattering
solution (T040E-I), and NO benchmark-comparison logic (T040J/K) --
only the physical quantities a vertically inhomogeneous column needs to
be represented unambiguously, plus the shape/domain/normalization
invariants those quantities must satisfy.

-------------------------------------------------------------------------
Physical levels vs. physical layers
-------------------------------------------------------------------------

A column of ``n_layers`` physical layers is bounded by ``n_layers + 1``
physical LEVELS (interfaces). Levels are indexed TOA-to-BOA:

    index 0            TOA (top of atmosphere)
    index n_layers      BOA (bottom of atmosphere / ground)

and altitude is strictly decreasing with level index,

    altitude_km[0] > altitude_km[1] > ... > altitude_km[n_layers]

(`MULTILAYER_BENCHMARK_SPEC.md` §6/§7 -- the same TOA-anchored,
downward-increasing-optical-depth convention already frozen for the
single-layer solver, T030E/D017, generalized here to multiple physical
layers). This module NEVER sorts or reorders a caller's altitude array
to make it satisfy this convention -- an invalid ordering is a
construction-time error (§15 below), not silently corrected.

Layer ``i`` (``0 <= i < n_layers``) spans from level ``i`` (its TOA-side
interface) to level ``i + 1`` (its BOA-side interface), and carries its
own, layer-constant optical properties (`MULTILAYER_BENCHMARK_SPEC.md`
§6/§8: physical layers are optically distinct; PROPERTIES ARE NEVER
INTERPOLATED WITHIN A LAYER, only inherited unchanged by any future
element-layer subdivision, T040C).

-------------------------------------------------------------------------
Optical-depth semantics
-------------------------------------------------------------------------

Per-layer extinction optical depth ``delta_tau_ext[i] >= 0``, with tau
increasing downward (TOA to BOA). Cumulative LEVEL optical depth:

    tau_level[0]     = 0
    tau_level[k + 1] = tau_level[k] + delta_tau_ext[k]

so ``tau_level[-1] == tau_total`` (the total column optical depth,
`MULTILAYER_BENCHMARK_SPEC.md` §7, `taue`/`Tsun` convention). Per-layer
and cumulative quantities are exposed through separate, unambiguously
named properties (`delta_tau_ext` vs. `tau_level`) -- never conflated
under one name.

-------------------------------------------------------------------------
Scattering / absorption accounting
-------------------------------------------------------------------------

For each physical layer (`MULTILAYER_BENCHMARK_SPEC.md` §6):

    delta_tau_scat = delta_tau_rayleigh_scat + delta_tau_aerosol_scat
    delta_tau_abs  = delta_tau_gas_abs + delta_tau_aerosol_abs
    delta_tau_ext  = delta_tau_scat + delta_tau_abs

``delta_tau_aerosol_abs`` is the "any additional absorption optical
depth" bucket this task's own instruction 4 anticipates -- named
explicitly (rather than left generic) because the frozen benchmark
mixing formula (§6) genuinely splits a single aerosol optical depth
into a scattering part (``ssa_aer * tau_aer``) and an absorption part
(``tau_aer - tau_sca_aer``), and a future Venus continuum/CIA term would
plausibly reuse the same "additional absorption" pattern rather than
invent a third field.

Single-scattering albedo, where extinction is positive:

    ssa[i] = delta_tau_scat[i] / delta_tau_ext[i]

For a layer with EXACTLY ZERO extinction (a vacuum layer), ``ssa[i] =
0.0`` by explicit, documented convention (never a division-by-zero
NaN/warning) -- this is the preferred behaviour this task's own
instruction 6 specifies for a physically meaningless ratio (no
extinction means no scattering to have an albedo *of*).

-------------------------------------------------------------------------
Phase-moment representation
-------------------------------------------------------------------------

Phase-function moments are stored at the SAME "physical, `(2l+1)`-scaled"
level the frozen single-layer benchmark already uses (T030G's own level
C, DECISIONS.md D019/D020: ``xk_l = (2*l+1)*chi_l``, consumed directly,
with no further `(2l+1)` scaling, by
``venus_rt.rt.korkin_single_layer.phase_function.legendre_phase_function``)
-- i.e. a normalized phase function's ``l=0`` moment is exactly ``1.0``.
This module deliberately does NOT store single-scattering-albedo-scaled
("RT-scaled", T030G level D, ``xk_rt = (omega0/2)*xk``) moments -- that
scaling is a radiative-transfer-OPERATOR concern (T030G/T030L1), not a
property of the physical atmospheric column itself, and baking it in
here would make the same physical moments array look different
depending on which layer's ``omega0`` happened to be applied, breaking
the "shared moments reused across layers" representation below.

Moments are stored via `PhaseMomentLibrary`: an immutable table of
distinct physical moment arrays plus a per-layer index into that table.
This supports BOTH:

* shared moments reused across every layer (`shared_phase_moment_library`
  -- e.g. the frozen benchmark's own single Rayleigh array and single
  1000-moment aerosol array, `MULTILAYER_BENCHMARK_SPEC.md` §6/§13, each
  reused unchanged by every layer that needs it, never duplicated in
  memory);
* genuinely distinct per-layer moments (`phase_moment_library` with a
  non-constant ``layer_index``), for a future Venus profile whose cloud/
  aerosol properties vary with altitude.

`VerticalProfile` keeps Rayleigh and aerosol moments as TWO SEPARATE
libraries (`rayleigh_phase_moments`, `aerosol_phase_moments`) rather than
one pre-mixed per-layer array, per this task's own explicit instruction
8 ("do NOT prematurely combine everything into one moment array unless
the combination rule is explicit"). `effective_scattering_phase_moments`
below is the explicit, scattering-optical-depth-weighted combination
rule a later stage (T040F) will need -- implemented and unit-tested
here as a pure function, since it is naturally part of this data model,
but not baked into the stored profile itself.

-------------------------------------------------------------------------
Surface
-------------------------------------------------------------------------

Kept structurally separate from atmospheric layers (`LambertianSurface`,
a single ``rho in [0, 1]`` field) -- never embedded into the bottom
atmospheric layer's own optical properties. Extensible in principle to a
future non-Lambertian surface type, but no such type is implemented
here (this task's own explicit scope limit).
"""

from __future__ import annotations

from dataclasses import dataclass, field
from types import MappingProxyType
from typing import Mapping, Optional, Sequence, Tuple

import numpy as np

__all__ = [
    "LambertianSurface",
    "lambertian_surface",
    "PhaseMomentLibrary",
    "phase_moment_library",
    "shared_phase_moment_library",
    "VerticalProfile",
    "vertical_profile",
    "effective_scattering_phase_moments",
]

#: Normalization tolerance for a physical phase-moment array's ``l=0``
#: coefficient (must equal 1.0, the normalized-phase-function convention,
#: T030G level C). Derived from floating-point text-parsing/round-off,
#: not fitted to any one benchmark file.
_MOMENT_NORMALIZATION_ATOL = 1.0e-9

#: Default absolute tolerance floor for exact physical-level altitude
#: lookup (`level_index_for_altitude`), used only when the caller does
#: not supply one. Altitudes populated from a text file (e.g. an integer
#: "1" km) parse to an EXACT IEEE-754 double (integers up to 2**53 are
#: exact), so this is deliberately tight -- a genuine mismatch should
#: never be masked by a loose default.
_DEFAULT_ALTITUDE_LOOKUP_ATOL = 1.0e-9


# -------------------------------------------------------------------
# Surface
# -------------------------------------------------------------------


@dataclass(frozen=True)
class LambertianSurface:
    """A Lambertian lower boundary, kept separate from atmospheric layers.

    Attributes
    ----------
    albedo : float
        Surface (hemispherical) albedo, ``0 <= albedo <= 1``.
    """

    albedo: float


def lambertian_surface(albedo: float) -> LambertianSurface:
    """Construct a validated `LambertianSurface`.

    Raises
    ------
    ValueError
        If `albedo` is not a plain finite real number in ``[0, 1]``.
    """
    if isinstance(albedo, bool) or not isinstance(albedo, (int, float, np.integer, np.floating)):
        raise ValueError(f"surface albedo must be a plain (non-bool) real number, got {albedo!r}")
    albedo = float(albedo)
    if not np.isfinite(albedo):
        raise ValueError(f"surface albedo must be finite, got {albedo!r}")
    if not (0.0 <= albedo <= 1.0):
        raise ValueError(f"surface albedo must lie in [0, 1] (Lambertian reflectance), got {albedo!r}")
    return LambertianSurface(albedo=albedo)


# -------------------------------------------------------------------
# Phase-moment library (shared-vs-per-layer representation)
# -------------------------------------------------------------------


@dataclass(frozen=True)
class PhaseMomentLibrary:
    """An immutable table of distinct physical phase-moment arrays, plus
    a per-layer index into that table.

    Every entry in `table` is a 1-D, finite, physical ("(2l+1)-scaled",
    T030G level C) Legendre phase-moment array with ``entry[0] == 1.0``
    (normalized-phase-function convention). Layers sharing the same
    physical phase function point to the SAME table entry (no
    duplicated array in memory); layers with genuinely distinct phase
    functions point to distinct entries.

    Attributes
    ----------
    table : tuple of numpy.ndarray
        Distinct physical moment arrays, each read-only.
    layer_index : numpy.ndarray, shape (n_layers,), dtype int
        ``layer_index[i]`` is the index into `table` layer ``i`` uses.
    """

    table: Tuple[np.ndarray, ...]
    layer_index: np.ndarray

    @property
    def n_layers(self) -> int:
        return self.layer_index.shape[0]

    def moments_for_layer(self, layer: int) -> np.ndarray:
        """Return the physical phase-moment array layer `layer` uses.

        The returned array is the SAME (read-only) object shared by
        every other layer pointing to the same table entry -- callers
        must not attempt to mutate it.
        """
        if not (0 <= layer < self.n_layers):
            raise ValueError(f"layer index {layer!r} out of range [0, {self.n_layers})")
        return self.table[int(self.layer_index[layer])]


def _validated_moment_array(entry, index: int) -> np.ndarray:
    arr = np.array(entry, dtype=float, copy=True)
    if arr.ndim != 1:
        raise ValueError(f"phase-moment table entry {index}: must be 1-D, got shape {arr.shape!r}")
    if arr.size < 1:
        raise ValueError(f"phase-moment table entry {index}: must have at least one coefficient")
    if not np.all(np.isfinite(arr)):
        raise ValueError(f"phase-moment table entry {index}: must be finite (no NaN/inf)")
    if abs(arr[0] - 1.0) > _MOMENT_NORMALIZATION_ATOL:
        raise ValueError(
            f"phase-moment table entry {index}: l=0 coefficient must equal 1.0 "
            f"(normalized-phase-function convention), got {arr[0]!r}"
        )
    arr.setflags(write=False)
    return arr


def phase_moment_library(entries: Sequence, layer_index: Sequence) -> PhaseMomentLibrary:
    """Construct a validated `PhaseMomentLibrary`.

    Parameters
    ----------
    entries : sequence of array_like
        Distinct physical (`(2l+1)`-scaled, level-C) phase-moment
        arrays, at least one required.
    layer_index : array_like of int, shape (n_layers,)
        Per-layer index into `entries`.

    Raises
    ------
    ValueError
        If `entries` is empty; if any entry fails moment-normalization
        validation (§10 -- rejected, never silently renormalized); if
        `layer_index` is empty, non-integer, or contains an out-of-range
        index (an inconsistent phase-index mapping, §15).
    """
    if len(entries) < 1:
        raise ValueError("phase-moment library must have at least one table entry")
    table = tuple(_validated_moment_array(e, i) for i, e in enumerate(entries))

    idx = np.array(layer_index, copy=True)
    if idx.ndim != 1 or idx.size < 1:
        raise ValueError(f"layer_index must be a non-empty 1-D array, got shape {idx.shape!r}")
    if not np.issubdtype(idx.dtype, np.integer):
        rounded = np.round(idx)
        if not np.allclose(idx, rounded):
            raise ValueError("layer_index must contain integer values")
        idx = rounded.astype(np.int64)
    if np.any(idx < 0) or np.any(idx >= len(table)):
        raise ValueError(
            f"layer_index contains an out-of-range table reference "
            f"(valid range [0, {len(table)}))"
        )
    idx = idx.astype(np.int64)
    idx.setflags(write=False)

    return PhaseMomentLibrary(table=table, layer_index=idx)


def shared_phase_moment_library(moments, n_layers: int) -> PhaseMomentLibrary:
    """A `PhaseMomentLibrary` with ONE table entry, reused by every one
    of `n_layers` layers -- the common case (`MULTILAYER_BENCHMARK_SPEC.md`
    §6/§13: a single shared Rayleigh array, a single shared 1000-moment
    aerosol array).
    """
    if isinstance(n_layers, bool) or not isinstance(n_layers, (int, np.integer)) or n_layers < 1:
        raise ValueError(f"n_layers must be a positive integer, got {n_layers!r}")
    return phase_moment_library([moments], np.zeros(int(n_layers), dtype=np.int64))


# -------------------------------------------------------------------
# Vertical profile
# -------------------------------------------------------------------


@dataclass(frozen=True)
class VerticalProfile:
    """A vertically inhomogeneous plane-parallel atmospheric column.

    Construct via `vertical_profile(...)`, which performs all
    validation and defensive copying -- do not build this dataclass
    directly (mirrors `venus_rt.rt.korkin_single_layer.optical_depth_grid
    .ElementLayerGrid`'s own factory-function convention).

    Attributes
    ----------
    altitude_km : numpy.ndarray, shape (n_layers + 1,)
        Physical-level altitudes, strictly decreasing (TOA at index 0).
    delta_tau_rayleigh_scat, delta_tau_aerosol_scat,
    delta_tau_aerosol_abs, delta_tau_gas_abs : numpy.ndarray,
        shape (n_layers,)
        Per-layer optical-depth components (see module docstring,
        "Scattering / absorption accounting").
    rayleigh_phase_moments, aerosol_phase_moments : PhaseMomentLibrary
        or None
        Physical phase-moment libraries. `None` is only valid if the
        corresponding scattering optical depth is exactly zero in
        every layer (no phase function is needed for a species that is
        never present).
    surface : LambertianSurface
        The lower boundary, kept separate from atmospheric layers.
    metadata : Mapping
        Optional, read-only descriptive/provenance metadata (e.g. a
        case label), never consulted by any invariant or RT
        computation -- purely for bookkeeping (this task's instruction
        4: "without coupling scientific code to benchmark filenames").
    """

    altitude_km: np.ndarray
    delta_tau_rayleigh_scat: np.ndarray
    delta_tau_aerosol_scat: np.ndarray
    delta_tau_aerosol_abs: np.ndarray
    delta_tau_gas_abs: np.ndarray
    rayleigh_phase_moments: Optional[PhaseMomentLibrary]
    aerosol_phase_moments: Optional[PhaseMomentLibrary]
    surface: LambertianSurface
    metadata: Mapping = field(default_factory=lambda: MappingProxyType({}))

    # ---- shape/count ----

    @property
    def n_layers(self) -> int:
        return self.delta_tau_rayleigh_scat.shape[0]

    @property
    def n_levels(self) -> int:
        return self.altitude_km.shape[0]

    # ---- scattering / absorption accounting ----

    @property
    def delta_tau_scat(self) -> np.ndarray:
        """Per-layer total scattering optical depth."""
        return self.delta_tau_rayleigh_scat + self.delta_tau_aerosol_scat

    @property
    def delta_tau_abs(self) -> np.ndarray:
        """Per-layer total absorption optical depth."""
        return self.delta_tau_gas_abs + self.delta_tau_aerosol_abs

    @property
    def delta_tau_ext(self) -> np.ndarray:
        """Per-layer total extinction optical depth."""
        return self.delta_tau_scat + self.delta_tau_abs

    @property
    def single_scattering_albedo(self) -> np.ndarray:
        """Per-layer single-scattering albedo, ``delta_tau_scat /
        delta_tau_ext``. Exactly ``0.0`` for a vacuum layer
        (``delta_tau_ext == 0``), never NaN (module docstring,
        "Scattering / absorption accounting")."""
        ext = self.delta_tau_ext
        scat = self.delta_tau_scat
        ssa = np.zeros_like(ext)
        positive = ext > 0.0
        ssa[positive] = scat[positive] / ext[positive]
        return ssa

    # ---- optical-depth semantics ----

    @property
    def tau_level(self) -> np.ndarray:
        """Cumulative LEVEL optical depth, shape (n_layers + 1,),
        ``tau_level[0] == 0`` (TOA) and ``tau_level[k+1] = tau_level[k]
        + delta_tau_ext[k]``."""
        return np.concatenate(([0.0], np.cumsum(self.delta_tau_ext)))

    @property
    def tau_total(self) -> float:
        """Total column (BOA) optical depth, ``tau_level[-1]``."""
        return float(self.tau_level[-1])

    # ---- level lookup ----

    def level_index_for_altitude(self, altitude_km: float, *, tol: Optional[float] = None) -> int:
        """Return the EXACT physical-level index at `altitude_km`.

        Never interpolates: raises if no level lies within `tol` of the
        requested altitude, or if more than one does (an ambiguous
        lookup). `tol` defaults to a floating-point-derived tolerance
        (`_DEFAULT_ALTITUDE_LOOKUP_ATOL`), not a loosely chosen round
        number.
        """
        if isinstance(altitude_km, bool) or not isinstance(
            altitude_km, (int, float, np.integer, np.floating)
        ):
            raise ValueError(f"altitude_km must be a plain (non-bool) real number, got {altitude_km!r}")
        altitude_km = float(altitude_km)
        if not np.isfinite(altitude_km):
            raise ValueError(f"altitude_km must be finite, got {altitude_km!r}")
        if tol is None:
            tol = _DEFAULT_ALTITUDE_LOOKUP_ATOL
        diffs = np.abs(self.altitude_km - altitude_km)
        matches = np.nonzero(diffs <= tol)[0]
        if matches.size == 0:
            raise ValueError(
                f"no physical level found at altitude {altitude_km!r} km within "
                f"tol={tol!r} (available levels: {self.altitude_km.tolist()!r})"
            )
        if matches.size > 1:
            raise ValueError(
                f"ambiguous altitude lookup: {matches.size} physical levels lie within "
                f"tol={tol!r} of {altitude_km!r} km"
            )
        return int(matches[0])


def _copy_nonneg_finite_1d(values, name: str, expected_len: int) -> np.ndarray:
    arr = np.array(values, dtype=float, copy=True)
    if arr.ndim != 1:
        raise ValueError(f"{name} must be 1-D, got shape {arr.shape!r}")
    if arr.shape[0] != expected_len:
        raise ValueError(f"{name} must have length {expected_len} (n_layers), got {arr.shape[0]}")
    if not np.all(np.isfinite(arr)):
        raise ValueError(f"{name} must be finite (no NaN/inf)")
    if np.any(arr < 0.0):
        raise ValueError(f"{name} must be non-negative everywhere (optical depth cannot be negative)")
    arr.setflags(write=False)
    return arr


def _validate_phase_library_for_species(
    library: Optional[PhaseMomentLibrary], delta_tau_scat: np.ndarray, species_name: str
) -> Optional[PhaseMomentLibrary]:
    if library is None:
        if np.any(delta_tau_scat > 0.0):
            raise ValueError(
                f"{species_name}_phase_moments is None but delta_tau_{species_name}_scat is "
                f"positive in at least one layer -- a scattering species present in the "
                f"column must have a phase-moment library"
            )
        return None
    if library.n_layers != delta_tau_scat.shape[0]:
        raise ValueError(
            f"{species_name}_phase_moments.layer_index has length {library.n_layers}, "
            f"expected n_layers={delta_tau_scat.shape[0]} (inconsistent phase-index mapping)"
        )
    return library


def vertical_profile(
    *,
    altitude_km,
    delta_tau_rayleigh_scat,
    delta_tau_aerosol_scat,
    delta_tau_aerosol_abs,
    delta_tau_gas_abs,
    rayleigh_phase_moments: Optional[PhaseMomentLibrary],
    aerosol_phase_moments: Optional[PhaseMomentLibrary],
    surface: LambertianSurface,
    metadata: Optional[Mapping] = None,
) -> VerticalProfile:
    """Construct a validated, immutable `VerticalProfile`.

    Performs every check listed in the module docstring and this task's
    own instruction 15 ("SHAPE / DOMAIN VALIDATION"): level/layer count
    consistency, altitude finiteness and strict TOA-to-BOA monotonicity
    (never silently sorted), non-negative finite optical depths, a
    consistent phase-moment mapping, and a valid surface. Input arrays
    are always copied (never aliased) and made read-only, so external
    mutation of a caller's array cannot silently mutate the returned
    profile (this task's instruction 14).

    Raises
    ------
    ValueError
        With a message stating the specific violated invariant.
    """
    altitude_arr = np.array(altitude_km, dtype=float, copy=True)
    if altitude_arr.ndim != 1:
        raise ValueError(f"altitude_km must be 1-D, got shape {altitude_arr.shape!r}")
    if altitude_arr.shape[0] < 2:
        raise ValueError(
            f"altitude_km must have at least 2 physical levels (>=1 physical layer), "
            f"got {altitude_arr.shape[0]}"
        )
    if not np.all(np.isfinite(altitude_arr)):
        raise ValueError("altitude_km must be finite (no NaN/inf)")
    if not np.all(np.diff(altitude_arr) < 0.0):
        raise ValueError(
            "altitude_km must be strictly decreasing (TOA-to-BOA convention, "
            "altitude_km[0] > altitude_km[1] > ... > altitude_km[-1]); "
            "this function never sorts a caller's altitude array"
        )
    altitude_arr.setflags(write=False)

    n_layers = altitude_arr.shape[0] - 1

    rayleigh_scat = _copy_nonneg_finite_1d(delta_tau_rayleigh_scat, "delta_tau_rayleigh_scat", n_layers)
    aerosol_scat = _copy_nonneg_finite_1d(delta_tau_aerosol_scat, "delta_tau_aerosol_scat", n_layers)
    aerosol_abs = _copy_nonneg_finite_1d(delta_tau_aerosol_abs, "delta_tau_aerosol_abs", n_layers)
    gas_abs = _copy_nonneg_finite_1d(delta_tau_gas_abs, "delta_tau_gas_abs", n_layers)

    rayleigh_phase_moments = _validate_phase_library_for_species(
        rayleigh_phase_moments, rayleigh_scat, "rayleigh"
    )
    aerosol_phase_moments = _validate_phase_library_for_species(
        aerosol_phase_moments, aerosol_scat, "aerosol"
    )

    if not isinstance(surface, LambertianSurface):
        raise ValueError(f"surface must be a LambertianSurface, got {type(surface)!r}")

    metadata_map = MappingProxyType(dict(metadata) if metadata is not None else {})

    return VerticalProfile(
        altitude_km=altitude_arr,
        delta_tau_rayleigh_scat=rayleigh_scat,
        delta_tau_aerosol_scat=aerosol_scat,
        delta_tau_aerosol_abs=aerosol_abs,
        delta_tau_gas_abs=gas_abs,
        rayleigh_phase_moments=rayleigh_phase_moments,
        aerosol_phase_moments=aerosol_phase_moments,
        surface=surface,
        metadata=metadata_map,
    )


# -------------------------------------------------------------------
# Rayleigh + aerosol effective phase-moment mixing (pure helper, for T040F)
# -------------------------------------------------------------------


def effective_scattering_phase_moments(profile: VerticalProfile, layer: int) -> np.ndarray:
    """The scattering-optical-depth-weighted effective phase-moment
    array of `layer` (`MULTILAYER_BENCHMARK_SPEC.md` §6/this task's
    instruction 8):

        chi_eff = (tau_R * chi_R + tau_A * chi_A) / tau_scat

    weighted by each species' own SCATTERING optical depth (never total
    extinction), with the shorter array zero-padded to the longer
    array's length before combining. This function does NOT store its
    result anywhere -- it is a pure, stateless combination rule a later
    stage (T040F) calls per Fourier-order/per-layer as needed; it does
    NOT implement Fourier scattering matrices itself.

    Raises
    ------
    ValueError
        If `layer`'s total scattering optical depth is exactly zero
        (no effective scattering phase function is defined for a
        non-scattering layer -- callers must guard for vacuum/pure-
        absorption layers before calling this).
    """
    if not (0 <= layer < profile.n_layers):
        raise ValueError(f"layer index {layer!r} out of range [0, {profile.n_layers})")

    tau_r = float(profile.delta_tau_rayleigh_scat[layer])
    tau_a = float(profile.delta_tau_aerosol_scat[layer])
    tau_scat = tau_r + tau_a
    if tau_scat <= 0.0:
        raise ValueError(
            f"layer {layer}: total scattering optical depth is zero -- no effective "
            f"scattering phase function is defined for a non-scattering layer"
        )

    moments_r = profile.rayleigh_phase_moments.moments_for_layer(layer) if tau_r > 0.0 else np.zeros(1)
    moments_a = profile.aerosol_phase_moments.moments_for_layer(layer) if tau_a > 0.0 else np.zeros(1)

    n = max(moments_r.size, moments_a.size)
    padded_r = np.zeros(n)
    padded_r[: moments_r.size] = moments_r
    padded_a = np.zeros(n)
    padded_a[: moments_a.size] = moments_a

    return (tau_r * padded_r + tau_a * padded_a) / tau_scat
