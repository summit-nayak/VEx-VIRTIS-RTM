"""Small adapter: frozen T040 multilayer benchmark inputs -> the generic
`VerticalProfile` data model (T040B, TASK_QUEUE.md instruction 16,
`tests/korkin/MULTILAYER_BENCHMARK_SPEC.md`).

**Benchmark-filename/column knowledge is confined to this module.** The
core data model (`vertical_profile.py`) knows nothing about
`taur.txt`/`taur_taug.txt`/`taur_taug_taua.txt`/`xk1000_0838.txt` or any
`bmrk_data`-style directory layout -- only this adapter does, exactly as
this task's own instruction 16 requires ("Do not place Korkin-specific
benchmark parsing logic inside the scientific model"). This module
computes NO radiative-transfer solution -- it only losslessly represents
the four frozen cases' atmospheric inputs as `VerticalProfile` instances,
proving the generic model is expressive enough to hold them (instruction
16's own acceptance criterion).

Per-case source files and the shared vertical grid/parameter conventions
are frozen in `MULTILAYER_BENCHMARK_SPEC.md` §3/§6:

* Case 1 (`iprt_b1`): `taur.txt` -- Rayleigh only.
* Case 2 (`iprt_b2`): `taur_taug.txt` -- Rayleigh + gas absorption.
* Case 3 (`iprt_b3`): `taur_taug_taua.txt` + `xk1000_0838.txt` --
  Rayleigh + gas + aerosol, black surface.
* Case 4 (`iprt_b3_lambert`): same atmosphere as Case 3, Lambertian
  surface (``rho = 0.3``).

All four files share the same 31-row (`hkm = 30..0`, 1 km spacing),
TOA-to-BOA level convention (`MULTILAYER_BENCHMARK_SPEC.md` §6); row 0
(`hkm=30`, TOA) is an explicit optical-depth placeholder of exactly
``0.0`` (no layer exists above TOA) and rows 1-30 are the 30 physical
layers' own per-layer optical depths (`MULTILAYER_BENCHMARK_SPEC.md` §6,
`tests/korkin/test_multilayer_benchmark_data.py`'s own already-passing
structural checks).

The Rayleigh depolarization factor, aerosol single-scattering albedo,
and per-case surface albedo below are FROZEN benchmark parameters,
already established and cited from primary read-only inspection of
`korkins/gsit_multilayer` in `MULTILAYER_BENCHMARK_SPEC.md` §3/§6
(T040A, DECISIONS.md D038) -- not invented or re-derived by this module.
"""

from __future__ import annotations

from pathlib import Path
from typing import Mapping

import numpy as np

from venus_rt.rt.multilayer.vertical_profile import (
    LambertianSurface,
    VerticalProfile,
    lambertian_surface,
    shared_phase_moment_library,
    vertical_profile,
)

__all__ = [
    "CASE_NAMES",
    "DEFAULT_DATA_ROOT",
    "rayleigh_phase_moments",
    "load_case_vertical_profile",
]

#: The four official, frozen benchmark cases (`MULTILAYER_BENCHMARK_SPEC.md`
#: §3), by their `bmrk_data/` subdirectory name.
CASE_NAMES = ("iprt_b1", "iprt_b2", "iprt_b3", "iprt_b3_lambert")

#: `data/benchmark/korkin_gsit_multilayer/` -- this file lives at
#: `src/venus_rt/rt/multilayer/korkin_multilayer_benchmark_adapter.py`,
#: four directories below the repository root.
DEFAULT_DATA_ROOT = Path(__file__).resolve().parents[4] / "data" / "benchmark" / "korkin_gsit_multilayer"

#: Rayleigh depolarization factor `depf` (`MULTILAYER_BENCHMARK_SPEC.md`
#: §3), identical for all four cases.
_RAYLEIGH_DEPOLARIZATION_FACTOR = 0.03

#: Aerosol single-scattering albedo (`MULTILAYER_BENCHMARK_SPEC.md` §6),
#: a single scalar uniform across every aerosol-bearing layer, Cases 3-4
#: only.
_AEROSOL_SINGLE_SCATTERING_ALBEDO = 0.787581

#: Per-case Lambertian surface albedo (`MULTILAYER_BENCHMARK_SPEC.md`
#: §3/§6): 0.0 for Cases 1-3, 0.3 for Case 4.
_SURFACE_ALBEDO_BY_CASE: Mapping[str, float] = {
    "iprt_b1": 0.0,
    "iprt_b2": 0.0,
    "iprt_b3": 0.0,
    "iprt_b3_lambert": 0.3,
}

_N_LEVELS = 31  # hkm = 30..0, MULTILAYER_BENCHMARK_SPEC.md §6
_N_LAYERS = _N_LEVELS - 1


def rayleigh_phase_moments() -> np.ndarray:
    """The frozen, standard depolarized-Rayleigh phase-moment array
    (`MULTILAYER_BENCHMARK_SPEC.md` §3): ``xk_ray = [1.0, 0.0, 0.5*d]``,
    ``d = (1 - depf) / (1 + 0.5*depf)``, shared by every case and every
    Rayleigh-scattering layer.
    """
    depf = _RAYLEIGH_DEPOLARIZATION_FACTOR
    d = (1.0 - depf) / (1.0 + 0.5 * depf)
    return np.array([1.0, 0.0, 0.5 * d])


def _load_raw_columns(case: str, data_root: Path):
    """Return ``(altitude_km, tau_ray, tau_gas, tau_aer)``, each shape
    ``(_N_LAYERS,)`` (rows 1..30, the 30 physical layers -- row 0's
    TOA optical-depth placeholder is dropped here, per
    `MULTILAYER_BENCHMARK_SPEC.md` §6), and ``altitude_km`` shape
    ``(_N_LEVELS,)`` (all 31 rows, the physical LEVELS).
    """
    if case == "iprt_b1":
        dat = np.loadtxt(data_root / case / "taur.txt", skiprows=1)
        altitude_km = dat[:, 0]
        tau_ray = dat[1:, 1]
        tau_gas = np.zeros(_N_LAYERS)
        tau_aer = np.zeros(_N_LAYERS)
    elif case == "iprt_b2":
        dat = np.loadtxt(data_root / case / "taur_taug.txt", skiprows=1)
        altitude_km = dat[:, 0]
        tau_ray = dat[1:, 1]
        tau_gas = dat[1:, 3]
        tau_aer = np.zeros(_N_LAYERS)
    elif case in ("iprt_b3", "iprt_b3_lambert"):
        dat = np.loadtxt(data_root / case / "taur_taug_taua.txt", skiprows=1)
        altitude_km = dat[:, 0]
        tau_ray = dat[1:, 1]
        tau_gas = dat[1:, 2]
        tau_aer = dat[1:, 3]
    else:
        raise ValueError(f"unknown benchmark case {case!r}, expected one of {CASE_NAMES}")

    if altitude_km.shape[0] != _N_LEVELS:
        raise ValueError(f"{case}: expected {_N_LEVELS} physical levels, got {altitude_km.shape[0]}")
    return altitude_km, tau_ray, tau_gas, tau_aer


def load_case_vertical_profile(case: str, data_root: Path = DEFAULT_DATA_ROOT) -> VerticalProfile:
    """Losslessly represent official benchmark `case` as a `VerticalProfile`.

    Implements exactly the frozen per-layer mixing formula
    (`MULTILAYER_BENCHMARK_SPEC.md` §6):

        tau_sca_aer[i] = ssa_aer * tau_aer[i]
        tau_abs_aer[i] = max(tau_aer[i] - tau_sca_aer[i], 0)

    Rayleigh and aerosol phase moments are kept as SEPARATE, SHARED
    libraries (every layer of a given case shares the SAME Rayleigh
    array and, for Cases 3-4, the SAME 1000-moment aerosol array) --
    the per-layer scattering-optical-depth-weighted MIXING of the two
    (`MULTILAYER_BENCHMARK_SPEC.md` §6's own ``xk[i,k]`` combination) is
    deliberately NOT performed here (module docstring's own "Phase-
    moment representation" section; `effective_scattering_phase_moments`
    is available for a later stage that needs the combined array).

    No radiative-transfer solution is computed.

    Parameters
    ----------
    case : str
        One of `CASE_NAMES`.
    data_root : pathlib.Path, optional
        Root of the archived benchmark data
        (`data/benchmark/korkin_gsit_multilayer/` by default).

    Returns
    -------
    VerticalProfile
    """
    if case not in CASE_NAMES:
        raise ValueError(f"unknown benchmark case {case!r}, expected one of {CASE_NAMES}")

    altitude_km, tau_ray, tau_gas, tau_aer = _load_raw_columns(case, data_root)

    has_aerosol = case in ("iprt_b3", "iprt_b3_lambert")
    if has_aerosol:
        tau_sca_aer = _AEROSOL_SINGLE_SCATTERING_ALBEDO * tau_aer
        tau_abs_aer = np.maximum(tau_aer - tau_sca_aer, 0.0)
    else:
        tau_sca_aer = np.zeros(_N_LAYERS)
        tau_abs_aer = np.zeros(_N_LAYERS)

    rayleigh_library = shared_phase_moment_library(rayleigh_phase_moments(), _N_LAYERS)

    aerosol_library = None
    if has_aerosol:
        xk_aer = np.loadtxt(data_root / case / "xk1000_0838.txt", skiprows=1)[:, 1]
        aerosol_library = shared_phase_moment_library(xk_aer, _N_LAYERS)

    surface = lambertian_surface(_SURFACE_ALBEDO_BY_CASE[case])

    return vertical_profile(
        altitude_km=altitude_km,
        delta_tau_rayleigh_scat=tau_ray,
        delta_tau_aerosol_scat=tau_sca_aer,
        delta_tau_aerosol_abs=tau_abs_aer,
        delta_tau_gas_abs=tau_gas,
        rayleigh_phase_moments=rayleigh_library,
        aerosol_phase_moments=aerosol_library,
        surface=surface,
        metadata={"case": case, "source": "korkins/gsit_multilayer bmrk_data (T040A, D038)"},
    )
