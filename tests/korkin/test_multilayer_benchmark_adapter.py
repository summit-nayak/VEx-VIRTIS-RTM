"""T040B: exact T040 benchmark ingestion check (TASK_QUEUE.md T040B
instruction 17) -- all four frozen `korkins/gsit_multilayer` cases
instantiated as `VerticalProfile` via
`venus_rt.rt.multilayer.korkin_multilayer_benchmark_adapter`, and
cross-checked against an INDEPENDENT direct read of the archived raw
files (never routed back through the adapter itself, to avoid a
circular check).

**No radiative-transfer solution is computed anywhere in this module**
(T040C onward). This module only proves the generic `VerticalProfile`
model can losslessly represent all four official cases (this task's
instruction 16's own acceptance criterion) and reports the resulting
component/total optical-depth sums.
"""

from __future__ import annotations

from pathlib import Path

import numpy as np
import pytest

from venus_rt.rt.multilayer.korkin_multilayer_benchmark_adapter import (
    CASE_NAMES,
    DEFAULT_DATA_ROOT,
    load_case_vertical_profile,
    rayleigh_phase_moments,
)

N_LEVELS = 31
N_LAYERS = 30
IX_HKM_1KM = 29

_EXPECTED_SURFACE_ALBEDO = {
    "iprt_b1": 0.0,
    "iprt_b2": 0.0,
    "iprt_b3": 0.0,
    "iprt_b3_lambert": 0.3,
}


def _independent_raw_sums(case: str):
    """Read the archived raw file(s) directly (bypassing the adapter
    entirely) and return per-component sums as an independent oracle."""
    if case == "iprt_b1":
        dat = np.loadtxt(DEFAULT_DATA_ROOT / case / "taur.txt", skiprows=1)
        return {
            "rayleigh_scat": float(np.sum(dat[1:, 1])),
            "aerosol_scat": 0.0,
            "aerosol_abs": 0.0,
            "gas_abs": 0.0,
        }
    if case == "iprt_b2":
        dat = np.loadtxt(DEFAULT_DATA_ROOT / case / "taur_taug.txt", skiprows=1)
        return {
            "rayleigh_scat": float(np.sum(dat[1:, 1])),
            "aerosol_scat": 0.0,
            "aerosol_abs": 0.0,
            "gas_abs": float(np.sum(dat[1:, 3])),
        }
    dat = np.loadtxt(DEFAULT_DATA_ROOT / case / "taur_taug_taua.txt", skiprows=1)
    tau_aer = dat[1:, 3]
    ssa_aer = 0.787581  # MULTILAYER_BENCHMARK_SPEC.md §6, independently re-cited here
    tau_sca_aer = ssa_aer * tau_aer
    tau_abs_aer = np.maximum(tau_aer - tau_sca_aer, 0.0)
    return {
        "rayleigh_scat": float(np.sum(dat[1:, 1])),
        "aerosol_scat": float(np.sum(tau_sca_aer)),
        "aerosol_abs": float(np.sum(tau_abs_aer)),
        "gas_abs": float(np.sum(dat[1:, 2])),
    }


# -------------------------------------------------------------------
# Structural ingestion checks, all four cases
# -------------------------------------------------------------------


@pytest.mark.parametrize("case", CASE_NAMES)
def test_case_has_31_levels_and_30_layers(case):
    p = load_case_vertical_profile(case)
    assert p.n_levels == N_LEVELS
    assert p.n_layers == N_LAYERS


@pytest.mark.parametrize("case", CASE_NAMES)
def test_case_altitude_grid_30_to_0_km(case):
    p = load_case_vertical_profile(case)
    assert p.altitude_km[0] == 30.0
    assert p.altitude_km[-1] == 0.0
    assert np.array_equal(p.altitude_km, np.arange(30.0, -1.0, -1.0))


@pytest.mark.parametrize("case", CASE_NAMES)
def test_case_1km_level_exists_exactly(case):
    p = load_case_vertical_profile(case)
    assert p.level_index_for_altitude(1.0) == IX_HKM_1KM
    assert p.altitude_km[IX_HKM_1KM] == 1.0


@pytest.mark.parametrize("case", CASE_NAMES)
def test_case_total_optical_depth_equals_sum_of_layer_extinctions(case):
    p = load_case_vertical_profile(case)
    assert p.tau_total == pytest.approx(float(np.sum(p.delta_tau_ext)), rel=1e-12)
    assert p.tau_level[-1] == pytest.approx(p.tau_total, rel=1e-12)


@pytest.mark.parametrize("case", CASE_NAMES)
def test_case_no_nans(case):
    p = load_case_vertical_profile(case)
    assert np.all(np.isfinite(p.altitude_km))
    assert np.all(np.isfinite(p.delta_tau_rayleigh_scat))
    assert np.all(np.isfinite(p.delta_tau_aerosol_scat))
    assert np.all(np.isfinite(p.delta_tau_aerosol_abs))
    assert np.all(np.isfinite(p.delta_tau_gas_abs))
    assert np.all(np.isfinite(p.single_scattering_albedo))


@pytest.mark.parametrize("case", CASE_NAMES)
def test_case_ssa_is_physical(case):
    p = load_case_vertical_profile(case)
    ssa = p.single_scattering_albedo
    assert np.all(ssa >= 0.0)
    assert np.all(ssa <= 1.0)


@pytest.mark.parametrize("case", CASE_NAMES)
def test_case_surface_albedo_matches_spec(case):
    p = load_case_vertical_profile(case)
    assert p.surface.albedo == _EXPECTED_SURFACE_ALBEDO[case]


@pytest.mark.parametrize("case", CASE_NAMES)
def test_case_component_sums_reproduce_archived_inputs(case):
    """Independent oracle: reads the raw file(s) directly, never
    through the adapter, and compares against the profile's own
    per-component sums."""
    p = load_case_vertical_profile(case)
    expected = _independent_raw_sums(case)
    assert float(np.sum(p.delta_tau_rayleigh_scat)) == pytest.approx(expected["rayleigh_scat"], rel=1e-12)
    assert float(np.sum(p.delta_tau_aerosol_scat)) == pytest.approx(expected["aerosol_scat"], rel=1e-12)
    assert float(np.sum(p.delta_tau_aerosol_abs)) == pytest.approx(expected["aerosol_abs"], rel=1e-12)
    assert float(np.sum(p.delta_tau_gas_abs)) == pytest.approx(expected["gas_abs"], rel=1e-12)


def test_case3_and_case4_share_identical_atmosphere_different_surface():
    p3 = load_case_vertical_profile("iprt_b3")
    p4 = load_case_vertical_profile("iprt_b3_lambert")
    assert np.array_equal(p3.altitude_km, p4.altitude_km)
    assert np.array_equal(p3.delta_tau_rayleigh_scat, p4.delta_tau_rayleigh_scat)
    assert np.array_equal(p3.delta_tau_aerosol_scat, p4.delta_tau_aerosol_scat)
    assert np.array_equal(p3.delta_tau_aerosol_abs, p4.delta_tau_aerosol_abs)
    assert np.array_equal(p3.delta_tau_gas_abs, p4.delta_tau_gas_abs)
    assert p3.surface.albedo == 0.0
    assert p4.surface.albedo == 0.3


def test_cases_1_and_2_have_no_aerosol():
    for case in ("iprt_b1", "iprt_b2"):
        p = load_case_vertical_profile(case)
        assert p.aerosol_phase_moments is None
        assert np.all(p.delta_tau_aerosol_scat == 0.0)
        assert np.all(p.delta_tau_aerosol_abs == 0.0)


def test_case1_is_pure_rayleigh_conservative_scattering():
    p = load_case_vertical_profile("iprt_b1")
    assert np.all(p.single_scattering_albedo == 1.0)
    assert np.all(p.delta_tau_gas_abs == 0.0)


def test_rayleigh_moments_shared_across_every_layer_every_case():
    for case in CASE_NAMES:
        p = load_case_vertical_profile(case)
        lib = p.rayleigh_phase_moments
        assert len(lib.table) == 1
        assert np.array_equal(lib.table[0], rayleigh_phase_moments())


def test_aerosol_moments_shared_across_every_layer_cases_3_4():
    for case in ("iprt_b3", "iprt_b3_lambert"):
        p = load_case_vertical_profile(case)
        lib = p.aerosol_phase_moments
        assert len(lib.table) == 1
        assert lib.table[0].shape == (1000,)
        assert lib.table[0][0] == pytest.approx(1.0)


# -------------------------------------------------------------------
# Frozen regression sums (computed once from the archived data this
# task, per CLAUDE.md "freeze expected sums after calculation, not
# before" -- not invented, cross-checked above by an independent oracle)
# -------------------------------------------------------------------

_FROZEN_COMPONENT_SUMS = {
    "iprt_b1": {"rayleigh_scat": 0.21880749389999998, "aerosol_scat": 0.0, "aerosol_abs": 0.0, "gas_abs": 0.0},
    "iprt_b2": {"rayleigh_scat": 0.8540404319999999, "aerosol_scat": 0.0, "aerosol_abs": 0.0, "gas_abs": 0.11313121266999998},
    "iprt_b3": {
        "rayleigh_scat": 0.623000813,
        "aerosol_scat": 0.157516234653564,
        "aerosol_abs": 0.042483809346436,
        "gas_abs": 0.00215082061,
    },
    "iprt_b3_lambert": {
        "rayleigh_scat": 0.623000813,
        "aerosol_scat": 0.157516234653564,
        "aerosol_abs": 0.042483809346436,
        "gas_abs": 0.00215082061,
    },
}

_FROZEN_TAU_TOTAL = {
    "iprt_b1": 0.21880749390000004,
    "iprt_b2": 0.9671716446699999,
    "iprt_b3": 0.8251516776100001,
    "iprt_b3_lambert": 0.8251516776100001,
}


@pytest.mark.parametrize("case", CASE_NAMES)
def test_case_frozen_component_sums_regression(case):
    p = load_case_vertical_profile(case)
    expected = _FROZEN_COMPONENT_SUMS[case]
    assert float(np.sum(p.delta_tau_rayleigh_scat)) == pytest.approx(expected["rayleigh_scat"], rel=1e-12)
    assert float(np.sum(p.delta_tau_aerosol_scat)) == pytest.approx(expected["aerosol_scat"], rel=1e-12)
    assert float(np.sum(p.delta_tau_aerosol_abs)) == pytest.approx(expected["aerosol_abs"], rel=1e-12)
    assert float(np.sum(p.delta_tau_gas_abs)) == pytest.approx(expected["gas_abs"], rel=1e-12)
    assert p.tau_total == pytest.approx(_FROZEN_TAU_TOTAL[case], rel=1e-12)


def test_data_root_points_at_archived_benchmark_directory():
    assert DEFAULT_DATA_ROOT.is_dir()
    assert DEFAULT_DATA_ROOT.name == "korkin_gsit_multilayer"
