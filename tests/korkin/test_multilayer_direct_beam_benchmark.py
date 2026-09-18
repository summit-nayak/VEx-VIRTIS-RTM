"""T040D: direct-beam transmission at TOA/LOA=1km/BOA for all four
official T040 multilayer benchmark cases (TASK_QUEUE.md T040D
instruction 17).

**Beer-Lambert transmission only** -- no scattering or benchmark
radiances are computed. Uses the frozen `dtau_max=0.01` (T040C) and
each case's own frozen SZA (`MULTILAYER_BENCHMARK_SPEC.md` §3/§6:
60 degrees for Cases 1-2, 30 degrees for Cases 3-4).
"""

from __future__ import annotations

import numpy as np
import pytest

from venus_rt.rt.korkin_single_layer.scattering_geometry import (
    mu0_from_solar_zenith_angle_deg,
)
from venus_rt.rt.multilayer.direct_beam import multilayer_direct_beam
from venus_rt.rt.multilayer.element_grid import multilayer_element_grid
from venus_rt.rt.multilayer.korkin_multilayer_benchmark_adapter import (
    CASE_NAMES,
    load_case_vertical_profile,
)

DTAU_MAX = 0.01
IX_HKM_1KM = 29

_SZA_DEG_BY_CASE = {
    "iprt_b1": 60.0,
    "iprt_b2": 60.0,
    "iprt_b3": 30.0,
    "iprt_b3_lambert": 30.0,
}


def _direct_beam(case):
    p = load_case_vertical_profile(case)
    g = multilayer_element_grid(p, DTAU_MAX)
    mu0 = mu0_from_solar_zenith_angle_deg(_SZA_DEG_BY_CASE[case])
    db = multilayer_direct_beam(g, mu0)
    return p, g, mu0, db


@pytest.mark.parametrize("case", CASE_NAMES)
def test_case_toa_transmission_is_exactly_one(case):
    _, _, _, db = _direct_beam(case)
    assert db.boundary_transmission[0] == 1.0


@pytest.mark.parametrize("case", CASE_NAMES)
def test_case_loa_1km_transmission_from_exact_mapping(case):
    p, g, mu0, db = _direct_beam(case)
    level = p.level_index_for_altitude(1.0)
    assert level == IX_HKM_1KM
    t_loa = db.transmission_at_physical_level(level)
    assert t_loa == pytest.approx(np.exp(-p.tau_level[level] / mu0), rel=0, abs=1e-14)


@pytest.mark.parametrize("case", CASE_NAMES)
def test_case_boa_transmission(case):
    p, g, mu0, db = _direct_beam(case)
    assert db.boundary_transmission[-1] == pytest.approx(np.exp(-p.tau_total / mu0), rel=0, abs=1e-14)


@pytest.mark.parametrize("case", CASE_NAMES)
def test_case_transmission_non_increasing(case):
    _, _, _, db = _direct_beam(case)
    assert np.all(np.diff(db.boundary_transmission) <= 0.0)


def test_cases_3_and_4_bitwise_identical_transmission():
    _, _, _, db3 = _direct_beam("iprt_b3")
    _, _, _, db4 = _direct_beam("iprt_b3_lambert")
    assert db3.mu0 == db4.mu0
    assert np.array_equal(db3.boundary_transmission, db4.boundary_transmission)
    assert np.array_equal(db3.element_transmission, db4.element_transmission)
    assert np.array_equal(db3.physical_level_transmission, db4.physical_level_transmission)


# -------------------------------------------------------------------
# Independent oracle: cross-check against a from-scratch cumulative sum
# -------------------------------------------------------------------


def _oracle_transmission_at_physical_levels(profile, mu0):
    tau_level = [0.0]
    for ext in profile.delta_tau_ext:
        tau_level.append(tau_level[-1] + float(ext))
    return np.array([np.exp(-t / mu0) for t in tau_level])


@pytest.mark.parametrize("case", CASE_NAMES)
def test_case_independent_oracle_cross_check(case):
    p, g, mu0, db = _direct_beam(case)
    oracle = _oracle_transmission_at_physical_levels(p, mu0)
    max_err = float(np.max(np.abs(db.physical_level_transmission - oracle)))
    assert max_err < 1e-12


# -------------------------------------------------------------------
# Frozen per-case direct-beam report (instruction 17: computed, not
# hard-coded beforehand -- cross-checked above by the independent
# oracle; frozen here as a regression record)
# -------------------------------------------------------------------

_FROZEN_DIRECT_BEAM = {
    "iprt_b1": {
        "sza_deg": 60.0,
        "mu0": 0.5000000000000001,
        "tau_loa": 0.19385145890000002,
        "tau_total": 0.21880749390000004,
        "t_toa": 1.0,
        "t_loa": 0.6786139174361149,
        "t_boa": 0.6455742889925463,
    },
    "iprt_b2": {
        "sza_deg": 60.0,
        "mu0": 0.5000000000000001,
        "tau_loa": 0.8686134420699999,
        "tau_total": 0.9671716446699999,
        "t_toa": 1.0,
        "t_loa": 0.17600781453898223,
        "t_boa": 0.1445191449301067,
    },
    "iprt_b3": {
        "sza_deg": 30.0,
        "mu0": 0.8660254037844387,
        "tau_loa": 0.68403354111,
        "tau_total": 0.8251516776100001,
        "t_toa": 1.0,
        "t_loa": 0.4539111076728387,
        "t_boa": 0.3856584729089273,
    },
    "iprt_b3_lambert": {
        "sza_deg": 30.0,
        "mu0": 0.8660254037844387,
        "tau_loa": 0.68403354111,
        "tau_total": 0.8251516776100001,
        "t_toa": 1.0,
        "t_loa": 0.4539111076728387,
        "t_boa": 0.3856584729089273,
    },
}


@pytest.mark.parametrize("case", CASE_NAMES)
def test_case_frozen_direct_beam_regression(case):
    p, g, mu0, db = _direct_beam(case)
    expected = _FROZEN_DIRECT_BEAM[case]
    level = p.level_index_for_altitude(1.0)

    assert mu0 == pytest.approx(expected["mu0"], rel=1e-15)
    assert p.tau_level[level] == pytest.approx(expected["tau_loa"], rel=1e-12)
    assert p.tau_total == pytest.approx(expected["tau_total"], rel=1e-12)
    assert db.boundary_transmission[0] == pytest.approx(expected["t_toa"])
    assert db.transmission_at_physical_level(level) == pytest.approx(expected["t_loa"], rel=1e-12)
    assert db.boundary_transmission[-1] == pytest.approx(expected["t_boa"], rel=1e-12)
