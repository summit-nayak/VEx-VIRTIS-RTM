"""T040C: LOA=1km hard invariant and frozen benchmark splitting
configuration for all four official T040 multilayer benchmark cases
(TASK_QUEUE.md T040C instructions 13/14,
`tests/korkin/MULTILAYER_BENCHMARK_SPEC.md` §9).

**Geometric/data transformation only** -- no RT solution is computed.
Uses the frozen benchmark `dtau_max = 0.01`
(`MULTILAYER_BENCHMARK_SPEC.md` §8), unless a case's own archived
source proves otherwise (none of the four cases does -- `dtau_max` is a
single module-level constant, identical for every case, §8).
"""

from __future__ import annotations

import numpy as np
import pytest

from venus_rt.rt.multilayer.korkin_multilayer_benchmark_adapter import (
    CASE_NAMES,
    load_case_vertical_profile,
)
from venus_rt.rt.multilayer.element_grid import multilayer_element_grid

DTAU_MAX = 0.01
IX_HKM_1KM = 29


def _grid(case):
    p = load_case_vertical_profile(case)
    return p, multilayer_element_grid(p, DTAU_MAX)


# -------------------------------------------------------------------
# LOA = 1 km hard invariant (instruction 13)
# -------------------------------------------------------------------


@pytest.mark.parametrize("case", CASE_NAMES)
def test_loa_1km_resolves_to_physical_level_29(case):
    p, g = _grid(case)
    level = p.level_index_for_altitude(1.0)
    assert level == IX_HKM_1KM


@pytest.mark.parametrize("case", CASE_NAMES)
def test_loa_1km_element_boundary_matches_physical_cumulative_tau(case):
    p, g = _grid(case)
    level = p.level_index_for_altitude(1.0)
    elem_idx = g.element_boundary_index_for_physical_level(level)
    assert g.tau_element_boundary[elem_idx] == p.tau_level[level]


def test_cases_3_and_4_have_identical_split_mappings():
    p3, g3 = _grid("iprt_b3")
    p4, g4 = _grid("iprt_b3_lambert")
    assert np.array_equal(g3.n_elements_by_physical_layer, g4.n_elements_by_physical_layer)
    assert np.array_equal(g3.element_parent_layer, g4.element_parent_layer)
    assert np.array_equal(g3.tau_element_boundary, g4.tau_element_boundary)
    assert np.array_equal(g3.physical_level_element_index, g4.physical_level_element_index)
    level3 = p3.level_index_for_altitude(1.0)
    level4 = p4.level_index_for_altitude(1.0)
    assert level3 == level4
    assert g3.element_boundary_index_for_physical_level(level3) == g4.element_boundary_index_for_physical_level(level4)


# -------------------------------------------------------------------
# Structural / conservation checks, all four cases
# -------------------------------------------------------------------


@pytest.mark.parametrize("case", CASE_NAMES)
def test_case_total_optical_depth_conserved(case):
    p, g = _grid(case)
    assert g.tau_element_boundary[0] == 0.0
    assert g.tau_element_boundary[-1] == p.tau_total
    assert float(np.sum(g.element_delta_tau_ext)) == pytest.approx(p.tau_total, abs=1e-12)


@pytest.mark.parametrize("case", CASE_NAMES)
def test_case_every_element_thickness_at_most_dtau_max(case):
    _, g = _grid(case)
    tol = 1e-12
    assert np.all(g.element_delta_tau_ext <= DTAU_MAX + tol)


@pytest.mark.parametrize("case", CASE_NAMES)
def test_case_every_physical_boundary_preserved(case):
    p, g = _grid(case)
    for level in range(p.n_levels):
        idx = g.element_boundary_index_for_physical_level(level)
        assert g.tau_element_boundary[idx] == p.tau_level[level]


@pytest.mark.parametrize("case", CASE_NAMES)
def test_case_ssa_inherited_exactly(case):
    p, g = _grid(case)
    for j in range(g.n_elements):
        layer = g.parent_layer_for_element(j)
        assert g.single_scattering_albedo_for_element(j) == p.single_scattering_albedo[layer]


@pytest.mark.parametrize("case", CASE_NAMES)
def test_case_component_conservation(case):
    p, g = _grid(case)
    for i in range(p.n_layers):
        elems = np.nonzero(g.element_parent_layer == i)[0]
        comps = [g.component_delta_tau_for_element(j) for j in elems]
        assert sum(c.rayleigh_scat for c in comps) == pytest.approx(p.delta_tau_rayleigh_scat[i], abs=1e-12)
        assert sum(c.aerosol_scat for c in comps) == pytest.approx(p.delta_tau_aerosol_scat[i], abs=1e-12)
        assert sum(c.aerosol_abs for c in comps) == pytest.approx(p.delta_tau_aerosol_abs[i], abs=1e-12)
        assert sum(c.gas_abs for c in comps) == pytest.approx(p.delta_tau_gas_abs[i], abs=1e-12)


@pytest.mark.parametrize("case", CASE_NAMES)
def test_case_rayleigh_moments_identity_no_duplication(case):
    p, g = _grid(case)
    ref = p.rayleigh_phase_moments.table[0]
    assert all(g.rayleigh_phase_moments_for_element(j) is ref for j in range(g.n_elements))


@pytest.mark.parametrize("case", ("iprt_b3", "iprt_b3_lambert"))
def test_case_aerosol_moments_identity_no_duplication(case):
    p, g = _grid(case)
    ref = p.aerosol_phase_moments.table[0]
    assert all(g.aerosol_phase_moments_for_element(j) is ref for j in range(g.n_elements))


# -------------------------------------------------------------------
# Frozen benchmark splitting configuration (instruction 14) -- computed
# from the archived inputs this task, then frozen as regression values
# (CLAUDE.md: "do not hard-code expected sums before reading data").
# -------------------------------------------------------------------

_FROZEN_SPLIT_CONFIG = {
    "iprt_b1": {
        "n_elements": 42,
        "min_positive_delta_tau": 0.00042620475,
        "max_delta_tau": 0.009405344000000003,
        "n_i_min": 1,
        "n_i_max": 3,
        "loa_1km_element_boundary_index": 39,
        "tau_total_before": 0.21880749390000004,
    },
    "iprt_b2": {
        "n_elements": 111,
        "min_positive_delta_tau": 0.005096713150000001,
        "max_delta_tau": 0.009936513355555565,
        "n_i_min": 1,
        "n_i_max": 10,
        "loa_1km_element_boundary_index": 101,
        "tau_total_before": 0.9671716446699999,
    },
    "iprt_b3": {
        "n_elements": 98,
        "min_positive_delta_tau": 0.0013857036,
        "max_delta_tau": 0.009865355980000004,
        "n_i_min": 1,
        "n_i_max": 15,
        "loa_1km_element_boundary_index": 83,
        "tau_total_before": 0.8251516776100001,
    },
    "iprt_b3_lambert": {
        "n_elements": 98,
        "min_positive_delta_tau": 0.0013857036,
        "max_delta_tau": 0.009865355980000004,
        "n_i_min": 1,
        "n_i_max": 15,
        "loa_1km_element_boundary_index": 83,
        "tau_total_before": 0.8251516776100001,
    },
}


@pytest.mark.parametrize("case", CASE_NAMES)
def test_case_frozen_split_configuration_regression(case):
    p, g = _grid(case)
    expected = _FROZEN_SPLIT_CONFIG[case]

    assert g.n_elements == expected["n_elements"]
    positive = g.element_delta_tau_ext[g.element_delta_tau_ext > 0.0]
    assert float(positive.min()) == pytest.approx(expected["min_positive_delta_tau"], rel=1e-12)
    assert float(g.element_delta_tau_ext.max()) == pytest.approx(expected["max_delta_tau"], rel=1e-12)
    assert int(g.n_elements_by_physical_layer.min()) == expected["n_i_min"]
    assert int(g.n_elements_by_physical_layer.max()) == expected["n_i_max"]

    level = p.level_index_for_altitude(1.0)
    elem_idx = g.element_boundary_index_for_physical_level(level)
    assert elem_idx == expected["loa_1km_element_boundary_index"]

    assert p.tau_total == pytest.approx(expected["tau_total_before"], rel=1e-12)
    assert g.tau_element_boundary[-1] == pytest.approx(expected["tau_total_before"], rel=1e-12)
