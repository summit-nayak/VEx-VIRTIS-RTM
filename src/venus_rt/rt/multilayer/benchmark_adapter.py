"""T040J: final multilayer radiance assembly and benchmark adapter --
case assembly, azimuth-dependent final-intensity reconstruction, and
DIAGNOSTIC row-level comparison against the frozen archived MYSTIC
reference tables (TASK_QUEUE.md T040J, DECISIONS.md D047).

**THIS IS AN ASSEMBLY/DIAGNOSTIC MODULE, NOT A TUNING MODULE, AND NOT A
VALIDATION-PROMOTION MODULE.** It assembles the already-validated
T040B-I primitives into the four frozen benchmark cases and computes
row-level comparisons against the archived reference tables. Diagnostic
errors computed here NEVER promote VALIDATION_MATRIX.md V3 -- that is
T040K's own, separate, formal external-validation gate (this task's
own instructions 25/30). This module never alters `dtau_max`/`ng1`/
`nm`/`nit`/phase moments/benchmark geometry/reference data/the error
formula/tolerances, and contains no case-specific special-casing of
individual benchmark rows.

-------------------------------------------------------------------------
Geometry evidence gate -- FROZEN FROM PRIMARY EVIDENCE, not assumed
(this task's instruction 2, a mandatory gate; DECISIONS.md D047)
-------------------------------------------------------------------------

The archived reference `.out` files (`RT_rad_scal_{toa,loa,boa}_ms.out`)
were read directly (not merely `main_gsit.py`'s own separately-defined
`vza_up`/`vza_dn`/`azd` arrays, which discard the file's own geometry
columns entirely after reshaping -- an approach too fragile for this
module to reuse verbatim). Each row has exactly 4 columns: `SZA AZA VZA
intensity`. Direct inspection (`numpy.loadtxt`, all four cases) shows:

* TOA file: 90 rows/case, `VZA` in `{0,5,...,85}` (18 distinct values).
* BOA file: 90 rows/case, `VZA` in `{95,100,...,180}` (18 distinct values).
* LOA file: 180 rows/case, `VZA` the UNION of both (36 distinct values).
* `AZA` in `{0,45,90,135,180}` (5 distinct values) in every file.
* `SZA` constant per case, matching `MULTILAYER_BENCHMARK_SPEC.md` §3's
  own frozen per-case value (60/60/30/30) exactly.

Physical necessity fixes the hemisphere unambiguously without needing
to guess a sign convention: TOA can ONLY contain radiance exiting
upward to space (`mu<0`, project convention); BOA can ONLY contain
downwelling radiance reaching the ground (`mu>0`). Since TOA's own file
VZA range is `[0,85]` and BOA's is `[95,180]`, this fixes:

    project_mu = -cos(radians(VZA))

(`VZA=0 -> mu=-1`, straight-up exit at TOA; `VZA=180 -> mu=+1`,
straight-down arrival at BOA) -- independently cross-confirmed
algebraically against `main_gsit.py`'s own separate `vza_up=arange(180,
95-1,-5)`/`muup=cos(vza_up*rad)` construction: `main_gsit_VZA = 180 -
file_VZA` exactly reproduces `muup`'s own numeric range from the file's
own VZA column, a second, independent confirmation of the same formula
(`cos(pi - x) = -cos(x)`). No STOP was required -- the evidence is
internally consistent across three independent checks (file-column
direct read, physical-necessity-by-elimination, and algebraic
cross-check against `main_gsit.py`'s own separately-defined arrays).

**Relative azimuth**: `gsit.py`'s own `kron_cmaz = deltm0*cos(m*azr)`
uses `azr = azd*rad` (the raw AZA in radians) DIRECTLY, with no `phi0`
subtraction -- confirming `phi = radians(AZA)` under a frozen `phi0=0`
(the sun's own azimuth reference), matching this project's own
already-established `relative_azimuth` convention (T030F/T040E)
exactly.

**LOA row structure**: `main_gsit.py`'s own `I1updn =
vstack([Iup[nlvo-2,:,:], Idn[nlvo-2,:,:]])` (up rows first, then down)
compared against the FULL 180-row `I_bmrk_loa` in ONE combined array
(`rerr = 100*abs(I1updn/I_bmrk_loa - 1); emax=amax(rerr); eavr=
average(rerr)`) -- confirming (this task's instruction 16) that
upstream's own official LOA statistic is computed over BOTH hemispheres
COMBINED (180 rows), never separately, matching T040A's own original
inference. This module reproduces that combined convention as the
PRIMARY "LOA" aggregate, while additionally exposing `LOA_UP`/`LOA_DOWN`
diagnostic-only sub-aggregates (this task's instruction 15's own
explicit permission), never replacing the combined convention.

-------------------------------------------------------------------------
Exact observation levels (this task's instructions 4/6)
-------------------------------------------------------------------------

    TOA -> physical level 0
    LOA -> physical level 29 (altitude 1 km, T040C's own already-frozen mapping)
    BOA -> physical level n_layers (30)

resolved via T040C's `MultilayerElementGrid.element_boundary_index_for_
physical_level` -- never interpolated.

-------------------------------------------------------------------------
Normalization gate -- RE-DERIVED (this task's instruction 11;
DECISIONS.md D047)
-------------------------------------------------------------------------

The archived reference's own `sglscat.py` (T040E's counterpart)
documents `Fo=1` (already unit-flux) for exact single scattering, while
`gsitm.py`'s own internal Gauss-node/SFI field uses `Fo=4*pi` -- hence
`gsit.py`'s own asymmetric final assembly, `Iup=I1up+I2up/(4*pi)`
(`I1` needs no further scaling; `I2` alone does). This project made a
DIFFERENT, but already-validated, architectural choice from the very
start (T030G/D019/D020): ONE uniform internal convention, `I0=2*pi`,
applied identically to EVERY module (T030H exact single scattering,
T030L single-layer GS/SFI, and -- carried forward unchanged by T040A/
D038's own pre-registered decision -- T040E/F/G/H/I's multilayer
counterparts too). Because T040E's exact single scattering and T040H/
T040I's Gauss-node/SFI field are ALREADY in the SAME `I0=2*pi` units
(never independently re-derived per module the way upstream's `Fo=1`
vs `Fo=4*pi` split requires), this module needs only ONE uniform
division, applied once, to the fully-assembled sum -- never upstream's
own asymmetric per-term split. This is confirmed by TRANSITIVITY through
the validated bridge chain already built up over T040D-I: every
multilayer module has been independently bridged (bitwise or
near-machine) to its already-validated T030 single-layer counterpart,
which T030N/D032/D037 already empirically confirmed reproduces the
published CPC Table 3 statistics EXACTLY under the single uniform
`I_unit_flux = I_internal / (2*pi)` conversion. This module therefore
reuses T030N's own `internal_intensity_to_unit_toa_flux`/
`BENCHMARK_UNIT_FLUX_CONVERSION_FACTOR` COMPLETELY UNCHANGED (imported,
never redefined) -- applied exactly once, here, to
`I_internal = I_single_atmospheric_exact_full + I_2plus_fourier`.

-------------------------------------------------------------------------
Final assembly equation (this task's instructions 7-10)
-------------------------------------------------------------------------

    I_single_atmospheric(mu, mu0, phi, level, grid)   -- T040E, ATMOSPHERE ONLY, full moments
    I_2plus(mu, phi, level) = I_2plus^0(mu, level)
                              + 2 * sum_{m=1}^{nm-1} I_2plus^m(mu, level) * cos(m*phi)  -- T040I
    I_internal(mu, phi, level) = I_single_atmospheric(mu, phi, level) + I_2plus(mu, phi, level)
    I_unit_flux = internal_intensity_to_unit_toa_flux(I_internal)

**Only `I_single_atmospheric_exact_full` (never `total_first_order_
boundary_intensity`) is used from T040E** -- T040E's own upward result
carries a STRUCTURALLY SEPARATE `direct_surface_boundary_intensity`
field precisely so this module can select the atmosphere-only
component here (this task's instruction 10's own explicit prohibition:
"Do NOT separately add T030J/T040E's direct surface term again"). The
`m=0` 2+ residual (T040I/T040H's own already-established convention,
D045/D046) already contains the complete direct-plus-diffuse surface
term -- adding T040E's own separate direct-surface field on top would
double-count it (this task's own instruction 21's negative control
verifies this explicitly). The factor `2` for `m>=1` appears exactly
once, inside this module's own `reconstruct_2plus_value`, never inside
T040I (T040I/D046's own "no azimuthal reconstruction" contract) and
never doubled here.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Dict, List, Optional

import numpy as np

from venus_rt.rt.korkin_single_layer.benchmark_adapter import (
    BENCHMARK_UNIT_FLUX_CONVERSION_FACTOR,
    internal_intensity_to_unit_toa_flux,
    official_two_decimal_format,
    relative_error_percent,
    relative_error_percent_official_form,
    reproduces_reported_two_decimal_statistic,
)
from venus_rt.rt.korkin_single_layer.quadrature import double_gauss_hemisphere_quadrature
from venus_rt.rt.korkin_single_layer.scattering_geometry import mu0_from_solar_zenith_angle_deg
from venus_rt.rt.multilayer.element_grid import MultilayerElementGrid, multilayer_element_grid
from venus_rt.rt.multilayer.fourier_scattering import (
    MultilayerFourierOperatorLibrary,
    multilayer_fourier_operator_library,
)
from venus_rt.rt.multilayer.gauss_seidel_iteration import (
    MultilayerGaussSeidelIterationResult,
    multilayer_gauss_seidel_fourier_order,
)
from venus_rt.rt.multilayer.korkin_multilayer_benchmark_adapter import (
    CASE_NAMES,
    DEFAULT_DATA_ROOT,
    load_case_vertical_profile,
)
from venus_rt.rt.multilayer.single_scattering import (
    multilayer_downward_single_scattering,
    multilayer_upward_single_scattering,
)
from venus_rt.rt.multilayer.source_function_integration import (
    MultilayerSourceIntegrationResult,
    multilayer_arbitrary_direction_source_function_integration,
)

__all__ = [
    "CASE_CONFIG",
    "DTAU_MAX",
    "LEVEL_NAMES",
    "project_mu_from_vza_deg",
    "MultilayerReferenceRow",
    "parse_level_reference_rows",
    "parse_case_reference_rows",
    "MultilayerBenchmarkCase",
    "build_benchmark_case",
    "solve_fourier_orders",
    "i2plus_results_by_mu",
    "reconstruct_2plus_value",
    "exact_single_scattering_atmospheric_batch",
    "MultilayerRowResult",
    "run_benchmark_case",
    "MultilayerLevelAggregate",
    "aggregate_level_errors",
    "BENCHMARK_UNIT_FLUX_CONVERSION_FACTOR",
    "internal_intensity_to_unit_toa_flux",
    "relative_error_percent",
    "relative_error_percent_official_form",
    "official_two_decimal_format",
    "reproduces_reported_two_decimal_statistic",
]

DTAU_MAX = 0.01
LOA_ALTITUDE_KM = 1.0
TOA_LEVEL = 0
LEVEL_NAMES = ("TOA", "LOA", "BOA")

CASE_CONFIG: Dict[str, Dict[str, object]] = {
    "iprt_b1": {"ng1": 8, "nm": 3, "sza": 60.0},
    "iprt_b2": {"ng1": 8, "nm": 3, "sza": 60.0},
    "iprt_b3": {"ng1": 32, "nm": 16, "sza": 30.0},
    "iprt_b3_lambert": {"ng1": 32, "nm": 16, "sza": 30.0},
}

_ALLOWED_AZA_DEG = {0.0, 45.0, 90.0, 135.0, 180.0}
#: (filename, expected row count) per level -- this task's instruction 17.
_LEVEL_FILES = {
    "TOA": ("RT_rad_scal_toa_ms.out", 90),
    "LOA": ("RT_rad_scal_loa_ms.out", 180),
    "BOA": ("RT_rad_scal_boa_ms.out", 90),
}


def project_mu_from_vza_deg(vza_deg) -> np.ndarray:
    """`project_mu = -cos(radians(vza_deg))` (module docstring, the
    geometry evidence gate)."""
    return -np.cos(np.radians(vza_deg))


@dataclass(frozen=True)
class MultilayerReferenceRow:
    """One row of an archived reference `.out` file, in its original,
    unreordered file position (this task's instruction 12's own
    "preserve original benchmark row ordering")."""

    index: int
    case: str
    level: str
    sza_deg: float
    aza_deg: float
    vza_deg: float
    mu: float
    reference_intensity: float

    @property
    def direction(self) -> str:
        if self.mu < 0.0:
            return "upward"
        if self.mu > 0.0:
            return "downward"
        raise ValueError(f"row {self.index} ({self.case}/{self.level}) has mu=0, no direction")


def parse_level_reference_rows(
    case: str, level: str, data_root: Optional[Path] = None
) -> List[MultilayerReferenceRow]:
    """Parse one level's archived reference file for `case` (this
    task's instructions 2/13/17). Hard-tests row count, `SZA`
    matching the frozen per-case value, `AZA` in the frozen set, and
    every reference intensity finite and nonzero (instruction 13 --
    `relative_error_percent` divides by it) -- raises `ValueError`
    rather than silently accepting a corrupted/altered file.
    """
    if case not in CASE_CONFIG:
        raise ValueError(f"unknown case {case!r}, expected one of {sorted(CASE_CONFIG)}")
    if level not in _LEVEL_FILES:
        raise ValueError(f"unknown level {level!r}, expected one of {sorted(_LEVEL_FILES)}")
    fname, expected_n = _LEVEL_FILES[level]
    root = Path(data_root) if data_root is not None else DEFAULT_DATA_ROOT
    path = root / case / fname
    data = np.loadtxt(path)
    if data.shape != (expected_n, 4):
        raise ValueError(f"{path}: expected shape ({expected_n}, 4), got {data.shape!r}")

    expected_sza = float(CASE_CONFIG[case]["sza"])
    sza_col, aza_col, vza_col, ref_col = data[:, 0], data[:, 1], data[:, 2], data[:, 3]
    mu_col = project_mu_from_vza_deg(vza_col)

    rows: List[MultilayerReferenceRow] = []
    for i in range(expected_n):
        sza, aza, vza, ref, mu = (
            float(sza_col[i]),
            float(aza_col[i]),
            float(vza_col[i]),
            float(ref_col[i]),
            float(mu_col[i]),
        )
        if sza != expected_sza:
            raise ValueError(f"{path} row {i}: expected SZA={expected_sza}, got {sza}")
        if aza not in _ALLOWED_AZA_DEG:
            raise ValueError(f"{path} row {i}: AZA={aza} not in the frozen set {sorted(_ALLOWED_AZA_DEG)}")
        if not np.isfinite(ref):
            raise ValueError(f"{path} row {i}: non-finite reference intensity")
        if ref == 0.0:
            raise ValueError(
                f"{path} row {i}: reference intensity is exactly zero -- relative_error_percent "
                "would divide by zero; this task's instruction 13 requires STOPPING here rather "
                "than inventing a floor"
            )
        if mu == 0.0:
            raise ValueError(f"{path} row {i}: VZA=90 gives mu=0, no TOA/BOA/LOA direction")
        rows.append(
            MultilayerReferenceRow(
                index=i, case=case, level=level, sza_deg=sza, aza_deg=aza, vza_deg=vza, mu=mu, reference_intensity=ref
            )
        )
    return rows


def parse_case_reference_rows(
    case: str, data_root: Optional[Path] = None
) -> Dict[str, List[MultilayerReferenceRow]]:
    """`{"TOA": [...], "LOA": [...], "BOA": [...]}` for `case`."""
    return {level: parse_level_reference_rows(case, level, data_root) for level in LEVEL_NAMES}


@dataclass(frozen=True)
class MultilayerBenchmarkCase:
    """One fully-assembled benchmark case: profile, grid, quadrature,
    operator library, geometry, and parsed reference rows (this task's
    instruction 5). Benchmark filenames/raw-column semantics are
    confined to this module -- never leaked into `element_grid.py`/
    `fourier_scattering.py`/`gauss_seidel_iteration.py`/
    `source_function_integration.py`/`single_scattering.py`.
    """

    name: str
    profile: object
    grid: MultilayerElementGrid
    quadrature: object
    operator_library: MultilayerFourierOperatorLibrary
    mu0: float
    nm: int
    nit: int
    toa_boundary_index: int
    loa_boundary_index: int
    boa_boundary_index: int
    rows_by_level: Dict[str, List[MultilayerReferenceRow]]


def build_benchmark_case(
    case_name: str, dtau_max: float = DTAU_MAX, nit: int = 10, data_root: Optional[Path] = None
) -> MultilayerBenchmarkCase:
    """Build the complete, immutable case object for `case_name` (this
    task's instruction 5). Reuses T040B-D's own already-validated
    profile/grid/operator-library construction UNCHANGED.
    """
    if case_name not in CASE_CONFIG:
        raise ValueError(f"unknown case {case_name!r}, expected one of {sorted(CASE_CONFIG)}")
    cfg = CASE_CONFIG[case_name]

    if data_root is not None:
        profile = load_case_vertical_profile(case_name, data_root=data_root)
    else:
        profile = load_case_vertical_profile(case_name)
    grid = multilayer_element_grid(profile, dtau_max)
    quadrature = double_gauss_hemisphere_quadrature(int(cfg["ng1"]))
    operator_library = multilayer_fourier_operator_library(grid, quadrature, nm=int(cfg["nm"]))
    mu0 = mu0_from_solar_zenith_angle_deg(float(cfg["sza"]))

    loa_level = grid.profile.level_index_for_altitude(LOA_ALTITUDE_KM)
    if loa_level != 29:
        raise ValueError(f"{case_name}: expected LOA (1km) at physical level 29, got {loa_level}")
    boa_level = profile.n_layers
    toa_idx = grid.element_boundary_index_for_physical_level(TOA_LEVEL)
    loa_idx = grid.element_boundary_index_for_physical_level(loa_level)
    boa_idx = grid.element_boundary_index_for_physical_level(boa_level)
    if boa_idx != grid.n_elements:
        raise ValueError(f"{case_name}: BOA boundary index {boa_idx} != grid.n_elements {grid.n_elements}")

    rows_by_level = parse_case_reference_rows(case_name, data_root)

    return MultilayerBenchmarkCase(
        name=case_name,
        profile=profile,
        grid=grid,
        quadrature=quadrature,
        operator_library=operator_library,
        mu0=mu0,
        nm=int(cfg["nm"]),
        nit=nit,
        toa_boundary_index=toa_idx,
        loa_boundary_index=loa_idx,
        boa_boundary_index=boa_idx,
        rows_by_level=rows_by_level,
    )


def solve_fourier_orders(
    operator_library: MultilayerFourierOperatorLibrary, mu0: float, nm: int, nit: int
) -> Dict[int, MultilayerGaussSeidelIterationResult]:
    """Run T040H independently for every retained Fourier order
    `m=0..nm-1` (this task's instruction 6). Each call is fresh --
    no state carried between Fourier orders, and this is called
    EXACTLY ONCE per case (never once per viewing row).
    """
    if not isinstance(nm, (int, np.integer)) or nm < 1:
        raise ValueError(f"nm must be a positive int, got {nm!r}")
    return {m: multilayer_gauss_seidel_fourier_order(operator_library, m, mu0, nit) for m in range(nm)}


def i2plus_results_by_mu(
    operator_library: MultilayerFourierOperatorLibrary,
    mu0: float,
    gs_results: Dict[int, MultilayerGaussSeidelIterationResult],
    mu_values,
) -> Dict[float, List[MultilayerSourceIntegrationResult]]:
    """For every requested (signed) `mu` and every retained Fourier
    order, the full-profile T040I result (this task's instruction 8) --
    computed once per `(mu, m)` pair, reused across every azimuth AND
    every observation level for that `mu` (this task's instruction 28's
    own performance/reuse requirement).

    Returns
    -------
    dict[float, list[MultilayerSourceIntegrationResult]]
        `mu -> [result for m=0, result for m=1, ...]`.
    """
    nm = len(gs_results)
    out: Dict[float, List[MultilayerSourceIntegrationResult]] = {}
    for mu in mu_values:
        mu_val = float(mu)
        out[mu_val] = [
            multilayer_arbitrary_direction_source_function_integration(operator_library, m, mu_val, mu0, gs_results[m])
            for m in range(nm)
        ]
    return out


def reconstruct_2plus_value(i2plus_m, phi: float) -> float:
    """`I_2plus(phi) = I_2plus^0 + 2*sum_{m=1}^{nm-1} I_2plus^m*cos(m*phi)`
    (this task's instruction 9). The factor `2` appears exactly once,
    here, for `m>=1` only."""
    arr = np.asarray(i2plus_m, dtype=float)
    if arr.ndim != 1 or arr.shape[0] < 1:
        raise ValueError(f"i2plus_m must be a non-empty 1-D array, got shape {arr.shape!r}")
    total = float(arr[0])
    for m in range(1, arr.shape[0]):
        total += 2.0 * float(arr[m]) * np.cos(m * phi)
    return total


def exact_single_scattering_atmospheric_batch(
    grid: MultilayerElementGrid, mu_array, mu0: float, relative_azimuth_array, direction: str, boundary_index: int
) -> np.ndarray:
    """Exact, FULL-MOMENT, ATMOSPHERE-ONLY single scattering (T040E,
    this task's instruction 7), batched over several rows at once for
    efficiency (this task's instruction 28), extracted at one fixed
    element-boundary index.

    Parameters
    ----------
    direction : str
        `"upward"` (uses `multilayer_upward_single_scattering`'s own
        `atmospheric_boundary_intensity` -- NEVER `total_first_order_
        boundary_intensity`, this task's instruction 10) or
        `"downward"` (uses `multilayer_downward_single_scattering`'s
        own `boundary_intensity`, which has no surface term by
        construction).

    Returns
    -------
    numpy.ndarray, shape matching `mu_array`/`relative_azimuth_array`
    """
    mu_arr = np.asarray(mu_array, dtype=float)
    az_arr = np.asarray(relative_azimuth_array, dtype=float)
    if direction == "upward":
        result = multilayer_upward_single_scattering(grid, mu_arr, mu0, az_arr)
        return np.array(result.atmospheric_boundary_intensity[boundary_index, ...], copy=True)
    if direction == "downward":
        result = multilayer_downward_single_scattering(grid, mu_arr, mu0, az_arr)
        return np.array(result.boundary_intensity[boundary_index, ...], copy=True)
    raise ValueError(f"direction must be 'upward' or 'downward', got {direction!r}")


@dataclass(frozen=True)
class MultilayerRowResult:
    """One row of the row-level audit table (this task's instruction 12).

    `i_single`/`i_2plus`/`i_internal` remain in INTERNAL (`I0=2*pi`)
    units; `i_unit_flux = internal_intensity_to_unit_toa_flux(i_internal)`
    is the benchmark-output-normalized quantity actually compared
    against `reference_intensity`.
    """

    index: int
    case: str
    level: str
    sza_deg: float
    aza_deg: float
    vza_deg: float
    mu: float
    mu0: float
    relative_azimuth: float
    reference_intensity: float
    i_single: float
    i_2plus: float
    i_internal: float
    i_unit_flux: float
    abs_diff: float
    relative_error_percent: float

    @property
    def direction(self) -> str:
        return "upward" if self.mu < 0.0 else "downward"


def run_benchmark_case(bc: MultilayerBenchmarkCase) -> List[MultilayerRowResult]:
    """Assemble and compare one full benchmark case against every row
    of every level (this task's instructions 6-12). Solves all `nm`
    Fourier orders ONCE (instruction 6), computes `I_2plus^m(mu)` once
    per distinct signed `mu` actually present across ALL THREE levels
    (reused across azimuths and levels for that `mu`), computes exact
    atmospheric single scattering in batched per-(level,direction)
    calls, then reconstructs and compares every row -- returned in the
    ORIGINAL per-level file row order, never reordered (instruction 12).
    """
    gs_results = solve_fourier_orders(bc.operator_library, bc.mu0, bc.nm, bc.nit)

    all_rows = [r for level in LEVEL_NAMES for r in bc.rows_by_level[level]]
    mu_values = sorted({r.mu for r in all_rows})
    i2plus_cache = i2plus_results_by_mu(bc.operator_library, bc.mu0, gs_results, mu_values)

    boundary_index_by_level = {
        "TOA": bc.toa_boundary_index,
        "LOA": bc.loa_boundary_index,
        "BOA": bc.boa_boundary_index,
    }

    results_by_key: Dict[tuple, MultilayerRowResult] = {}
    for level in LEVEL_NAMES:
        rows = bc.rows_by_level[level]
        boundary_idx = boundary_index_by_level[level]
        for direction in ("upward", "downward"):
            subset = [r for r in rows if r.direction == direction]
            if not subset:
                continue
            mu_arr = np.array([r.mu for r in subset], dtype=float)
            az_arr = np.radians(np.array([r.aza_deg for r in subset], dtype=float))
            single_vals = exact_single_scattering_atmospheric_batch(
                bc.grid, mu_arr, bc.mu0, az_arr, direction, boundary_idx
            )
            for r, single in zip(subset, single_vals):
                i2plus_m = np.array(
                    [res.boundary_intensity[boundary_idx] for res in i2plus_cache[r.mu]], dtype=float
                )
                phi = float(np.radians(r.aza_deg))
                i_2plus = reconstruct_2plus_value(i2plus_m, phi)
                i_internal = float(single) + i_2plus
                i_unit_flux = internal_intensity_to_unit_toa_flux(i_internal)
                results_by_key[(level, r.index)] = MultilayerRowResult(
                    index=r.index,
                    case=r.case,
                    level=level,
                    sza_deg=r.sza_deg,
                    aza_deg=r.aza_deg,
                    vza_deg=r.vza_deg,
                    mu=r.mu,
                    mu0=bc.mu0,
                    relative_azimuth=phi,
                    reference_intensity=r.reference_intensity,
                    i_single=float(single),
                    i_2plus=i_2plus,
                    i_internal=i_internal,
                    i_unit_flux=i_unit_flux,
                    abs_diff=abs(i_unit_flux - r.reference_intensity),
                    relative_error_percent=relative_error_percent(i_unit_flux, r.reference_intensity),
                )

    ordered: List[MultilayerRowResult] = []
    for level in LEVEL_NAMES:
        for r in bc.rows_by_level[level]:
            ordered.append(results_by_key[(level, r.index)])
    return ordered


@dataclass(frozen=True)
class MultilayerLevelAggregate:
    """Per-case, per-level aggregate statistics (this task's
    instructions 15/16). `level` is one of `"TOA"`/`"LOA"`/`"BOA"`
    (the PRIMARY, source-matching aggregation) or the diagnostic-only
    `"LOA_UP"`/`"LOA_DOWN"` sub-aggregates (instruction 15's own
    explicit, non-replacing permission)."""

    case: str
    level: str
    count: int
    max_relative_error_percent: float
    mean_relative_error_percent: float
    worst_row_index: int
    worst_aza_deg: float
    worst_vza_deg: float


def aggregate_level_errors(row_results: List[MultilayerRowResult], case: str, level: str) -> MultilayerLevelAggregate:
    if level == "LOA_UP":
        subset = [r for r in row_results if r.case == case and r.level == "LOA" and r.mu < 0.0]
    elif level == "LOA_DOWN":
        subset = [r for r in row_results if r.case == case and r.level == "LOA" and r.mu > 0.0]
    else:
        subset = [r for r in row_results if r.case == case and r.level == level]
    if not subset:
        raise ValueError(f"no rows found for case={case!r}, level={level!r}")
    errors = np.array([r.relative_error_percent for r in subset], dtype=float)
    worst = subset[int(np.argmax(errors))]
    return MultilayerLevelAggregate(
        case=case,
        level=level,
        count=len(subset),
        max_relative_error_percent=float(np.max(errors)),
        mean_relative_error_percent=float(np.mean(errors)),
        worst_row_index=worst.index,
        worst_aza_deg=worst.aza_deg,
        worst_vza_deg=worst.vza_deg,
    )
