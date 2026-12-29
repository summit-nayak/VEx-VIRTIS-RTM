"""Gas absorption spectroscopy: line-by-line databases, partition functions,
pressure/temperature broadening, line-wing treatment, continuum/CIA.

Every significant use must identify database, release/version, isotopologues,
partition-function source, and broadening/continuum assumptions (CLAUDE.md
§10). Never silently replace one spectroscopy model with another.

Development stage: CLAUDE.md §3 stages 8-9. T130 (DECISIONS.md D052) froze the
CO2 line-by-line conventions in SPECTROSCOPY_SPEC.md and added only helpers:
`units` (unit/coordinate conversions, c2), `co2_isotopologues` (isotopologue
table, abundance renormalization) and `hitran_par` (160-character record
parser). T140 (DECISIONS.md D053) added the validated independent-line Voigt
kernel: `partition_function`, `line_intensity`, `broadening`, `voigt`,
`absorption` (synthetic-line validation only; no line mixing, continuum or CIA;
no Venus spectroscopic fidelity claimed). T150 (DECISIONS.md D054) added
real-data ingestion: `tips_loader` (restricted TIPS pickle reader) and
`hitemp_ingest` (streaming HITEMP audit/selection, chunked accumulation);
vendor data stays local (redistribution not cleared).
"""

from venus_rt.spectroscopy.continuum import (
    AMAGAT_DENSITY_MOLECULES_PER_CM3,
    AMAGAT_DENSITY_MOLECULES_PER_M3,
    STANDARD_PRESSURE_BAR,
    STANDARD_PRESSURE_PA,
    STANDARD_TEMPERATURE_K,
    Bezard2011ContinuumModel,
    CalibratedWindowContinuumModel,
    ConstantScalingContinuumModel,
    ContinuumModel,
    Fedorova2015ContinuumModel,
    WindowContinuumSpec,
    WindowedEmpiricalContinuumModel,
    compute_continuum_optical_depth,
    compute_layer_amagat_density,
)
from venus_rt.spectroscopy.opacity_coupling import (
    CoupledAtmosphericOpticalDepth,
    compute_total_atmospheric_optical_depth,
)

__all__ = [
    "AMAGAT_DENSITY_MOLECULES_PER_CM3",
    "AMAGAT_DENSITY_MOLECULES_PER_M3",
    "STANDARD_TEMPERATURE_K",
    "STANDARD_PRESSURE_BAR",
    "STANDARD_PRESSURE_PA",
    "WindowContinuumSpec",
    "ContinuumModel",
    "WindowedEmpiricalContinuumModel",
    "Bezard2011ContinuumModel",
    "CalibratedWindowContinuumModel",
    "Fedorova2015ContinuumModel",
    "ConstantScalingContinuumModel",
    "compute_layer_amagat_density",
    "compute_continuum_optical_depth",
    "CoupledAtmosphericOpticalDepth",
    "compute_total_atmospheric_optical_depth",
]

