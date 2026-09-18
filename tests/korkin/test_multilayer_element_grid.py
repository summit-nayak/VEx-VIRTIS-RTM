"""T040C: unit, invariant, and conservation tests for the physical-layer
-> element-layer optical-depth splitter
(`venus_rt.rt.multilayer.element_grid`, TASK_QUEUE.md T040C,
`tests/korkin/MULTILAYER_BENCHMARK_SPEC.md` §8/§9).

**Geometric/data transformation only** -- no RT solution is computed or
exercised anywhere in this module (T040D onward). Four-case benchmark
ingestion checks live in `test_multilayer_element_grid_benchmark.py`.
"""

from __future__ import annotations

import numpy as np
import pytest

from venus_rt.rt.korkin_single_layer.optical_depth_grid import element_layer_grid
from venus_rt.rt.multilayer.element_grid import (
    ElementOpticalDepthComponents,
    MultilayerElementGrid,
    _split_count,
    multilayer_element_grid,
)
from venus_rt.rt.multilayer.vertical_profile import (
    lambertian_surface,
    phase_moment_library,
    shared_phase_moment_library,
    vertical_profile,
)


def _profile(
    delta_tau_rayleigh_scat,
    delta_tau_aerosol_scat=None,
    delta_tau_aerosol_abs=None,
    delta_tau_gas_abs=None,
    rayleigh_phase_moments="default",
    aerosol_phase_moments=None,
    surface_albedo=0.0,
):
    n = len(delta_tau_rayleigh_scat)
    if delta_tau_aerosol_scat is None:
        delta_tau_aerosol_scat = [0.0] * n
    if delta_tau_aerosol_abs is None:
        delta_tau_aerosol_abs = [0.0] * n
    if delta_tau_gas_abs is None:
        delta_tau_gas_abs = [0.0] * n
    if rayleigh_phase_moments == "default":
        rayleigh_phase_moments = (
            shared_phase_moment_library([1.0, 0.0, 0.5], n) if any(t > 0 for t in delta_tau_rayleigh_scat) else None
        )
    altitude_km = list(np.linspace(10.0, 0.0, n + 1))
    return vertical_profile(
        altitude_km=altitude_km,
        delta_tau_rayleigh_scat=delta_tau_rayleigh_scat,
        delta_tau_aerosol_scat=delta_tau_aerosol_scat,
        delta_tau_aerosol_abs=delta_tau_aerosol_abs,
        delta_tau_gas_abs=delta_tau_gas_abs,
        rayleigh_phase_moments=rayleigh_phase_moments,
        aerosol_phase_moments=aerosol_phase_moments,
        surface=lambertian_surface(surface_albedo),
    )


# -------------------------------------------------------------------
# dtau_max validation (instruction 19.N/O/P)
# -------------------------------------------------------------------


def test_rejects_zero_dtau_max():
    p = _profile([0.5])
    with pytest.raises(ValueError):
        multilayer_element_grid(p, 0.0)


def test_rejects_negative_dtau_max():
    p = _profile([0.5])
    with pytest.raises(ValueError):
        multilayer_element_grid(p, -0.01)


@pytest.mark.parametrize("bad", [float("nan"), float("inf"), -float("inf")])
def test_rejects_non_finite_dtau_max(bad):
    p = _profile([0.5])
    with pytest.raises(ValueError):
        multilayer_element_grid(p, bad)


def test_rejects_non_numeric_dtau_max():
    p = _profile([0.5])
    with pytest.raises(ValueError):
        multilayer_element_grid(p, "0.01")
    with pytest.raises(ValueError):
        multilayer_element_grid(p, True)


def test_rejects_non_vertical_profile():
    with pytest.raises(ValueError):
        multilayer_element_grid("not a profile", 0.01)


# -------------------------------------------------------------------
# Split-count rule -- exact math (instruction 19.A-D)
# -------------------------------------------------------------------


def test_a_tau_below_dtau_max_gives_one_element():
    p = _profile([0.005])
    g = multilayer_element_grid(p, 0.01)
    assert g.n_elements_by_physical_layer[0] == 1
    assert g.n_elements == 1


def test_b_tau_equal_dtau_max_gives_one_element():
    p = _profile([0.01])
    g = multilayer_element_grid(p, 0.01)
    assert g.n_elements_by_physical_layer[0] == 1


def test_c_tau_equal_two_dtau_max_gives_exactly_two_elements():
    p = _profile([0.02])
    g = multilayer_element_grid(p, 0.01)
    assert g.n_elements_by_physical_layer[0] == 2


def test_c_tau_equal_two_dtau_max_via_multiplication_gives_two():
    p = _profile([2 * 0.01])
    g = multilayer_element_grid(p, 0.01)
    assert g.n_elements_by_physical_layer[0] == 2


def test_d_tau_just_above_two_dtau_max_gives_three_elements():
    p = _profile([2 * 0.01 + 1e-9])
    g = multilayer_element_grid(p, 0.01)
    assert g.n_elements_by_physical_layer[0] == 3


@pytest.mark.parametrize(
    "tau_i,dtau_max,expected_n",
    [
        (0.005, 0.01, 1),
        (0.01, 0.01, 1),
        (0.01 - 1e-9, 0.01, 1),
        (0.01 + 1e-9, 0.01, 2),
        (0.02, 0.01, 2),
        (0.02 - 1e-9, 0.01, 2),
        (0.02 + 1e-9, 0.01, 3),
        (0.3 * 3, 0.01, 90),  # 0.3*3 rounds to 0.8999999999999999 in float64; true value is 0.9
        (0.0, 0.01, 1),
        (1e-300, 0.01, 1),
    ],
)
def test_split_count_integer_boundary_robustness(tau_i, dtau_max, expected_n):
    assert _split_count(tau_i, dtau_max) == expected_n


def test_split_count_snap_does_not_hide_a_genuinely_thicker_layer():
    """A layer meaningfully (not just ULP-noise) above an integer
    multiple of dtau_max must still get the extra element."""
    assert _split_count(0.01 * 5 + 1e-6, 0.01) == 6


# -------------------------------------------------------------------
# Zero-extinction layer convention (instruction 2, 19.F)
# -------------------------------------------------------------------


def test_f_vacuum_layer_retains_one_zero_thickness_element():
    p = _profile([0.0], rayleigh_phase_moments=None)
    g = multilayer_element_grid(p, 0.01)
    assert g.n_elements_by_physical_layer[0] == 1
    assert g.n_elements == 1
    assert g.element_delta_tau_ext[0] == 0.0
    assert g.tau_element_boundary[0] == g.tau_element_boundary[1] == 0.0


def test_vacuum_layer_preserves_both_physical_boundaries():
    p = _profile([1.0, 0.0], rayleigh_phase_moments=shared_phase_moment_library([1.0, 0.0, 0.5], 2))
    # layer 1 is a vacuum layer between two nonzero-tau boundaries in tau-space:
    # tau_level = [0, 1, 1] -- both boundaries of layer 1 sit at tau=1.
    g = multilayer_element_grid(p, 0.01)
    layer1_elems = np.nonzero(g.element_parent_layer == 1)[0]
    assert layer1_elems.size == 1
    j = layer1_elems[0]
    assert g.tau_element_boundary[j] == pytest.approx(1.0)
    assert g.tau_element_boundary[j + 1] == pytest.approx(1.0)


def test_vacuum_element_ssa_zero_no_warning():
    p = _profile([0.0], rayleigh_phase_moments=None)
    with np.errstate(all="raise"):
        g = multilayer_element_grid(p, 0.01)
        ssa = g.single_scattering_albedo_for_element(0)
    assert ssa == 0.0


# -------------------------------------------------------------------
# Multiple physical layers with different split counts (instruction 19.E)
# -------------------------------------------------------------------


def test_e_multiple_layers_different_split_counts():
    p = _profile([0.005, 0.02, 0.035])
    g = multilayer_element_grid(p, 0.01)
    assert list(g.n_elements_by_physical_layer) == [1, 2, 4]
    assert g.n_elements == 7
    assert list(g.element_parent_layer) == [0, 1, 1, 2, 2, 2, 2]


# -------------------------------------------------------------------
# Pure absorption / pure scattering / mixed layers (instruction 19.G/H/I)
# -------------------------------------------------------------------


def test_g_pure_absorption_layer():
    p = _profile([0.0], delta_tau_gas_abs=[0.3], rayleigh_phase_moments=None)
    g = multilayer_element_grid(p, 0.01)
    assert g.n_elements_by_physical_layer[0] == 30
    for j in range(g.n_elements):
        assert g.single_scattering_albedo_for_element(j) == 0.0


def test_h_pure_scattering_layer():
    p = _profile([0.05])
    g = multilayer_element_grid(p, 0.01)
    assert g.n_elements_by_physical_layer[0] == 5
    for j in range(g.n_elements):
        assert g.single_scattering_albedo_for_element(j) == 1.0


def test_i_mixed_rayleigh_aerosol_absorption_layer():
    al = shared_phase_moment_library([1.0, 0.8], 1)
    p = _profile(
        [0.03],
        delta_tau_aerosol_scat=[0.01],
        delta_tau_aerosol_abs=[0.005],
        delta_tau_gas_abs=[0.002],
        aerosol_phase_moments=al,
    )
    g = multilayer_element_grid(p, 0.01)
    parent_ssa = p.single_scattering_albedo[0]
    for j in range(g.n_elements):
        assert g.single_scattering_albedo_for_element(j) == pytest.approx(parent_ssa)


# -------------------------------------------------------------------
# Physical boundary preservation (instruction 19.J, 6, 7)
# -------------------------------------------------------------------


def test_j_physical_boundaries_preserved_exactly():
    p = _profile([0.005, 0.02, 0.035, 0.001])
    g = multilayer_element_grid(p, 0.01)
    tau_level = p.tau_level
    for level in range(p.n_levels):
        idx = g.element_boundary_index_for_physical_level(level)
        assert g.tau_element_boundary[idx] == tau_level[level]


def test_physical_level_element_index_matches_cumulative_split_counts():
    p = _profile([0.005, 0.02, 0.035])
    g = multilayer_element_grid(p, 0.01)
    expected = np.concatenate(([0], np.cumsum(g.n_elements_by_physical_layer)))
    assert np.array_equal(g.physical_level_element_index, expected)


def test_no_altitude_interpolation_grid_has_no_altitude_field():
    """The element grid is a pure optical-depth discretization -- it
    carries no interior altitude array at all (instruction 7)."""
    p = _profile([0.03])
    g = multilayer_element_grid(p, 0.01)
    assert not hasattr(g, "altitude_km")


# -------------------------------------------------------------------
# Component optical-depth conservation (instruction 19.K, 8, 16)
# -------------------------------------------------------------------


def test_k_component_conservation_per_layer():
    al = shared_phase_moment_library([1.0, 0.8], 3)
    p = _profile(
        [0.005, 0.02, 0.035],
        delta_tau_aerosol_scat=[0.0, 0.01, 0.02],
        delta_tau_aerosol_abs=[0.0, 0.002, 0.004],
        delta_tau_gas_abs=[0.001, 0.0, 0.003],
        aerosol_phase_moments=al,
    )
    g = multilayer_element_grid(p, 0.01)
    for i in range(p.n_layers):
        elems = np.nonzero(g.element_parent_layer == i)[0]
        comps = [g.component_delta_tau_for_element(j) for j in elems]
        assert sum(c.rayleigh_scat for c in comps) == pytest.approx(p.delta_tau_rayleigh_scat[i], abs=1e-13)
        assert sum(c.aerosol_scat for c in comps) == pytest.approx(p.delta_tau_aerosol_scat[i], abs=1e-13)
        assert sum(c.aerosol_abs for c in comps) == pytest.approx(p.delta_tau_aerosol_abs[i], abs=1e-13)
        assert sum(c.gas_abs for c in comps) == pytest.approx(p.delta_tau_gas_abs[i], abs=1e-13)


def test_column_total_extinction_conservation():
    p = _profile([0.005, 0.02, 0.035])
    g = multilayer_element_grid(p, 0.01)
    assert float(np.sum(g.element_delta_tau_ext)) == pytest.approx(p.tau_total, abs=1e-13)
    assert g.tau_element_boundary[0] == 0.0
    assert g.tau_element_boundary[-1] == p.tau_total


def test_component_fraction_invariance():
    """instruction 11: component/extinction ratios preserved for every
    child element of a positive-extinction layer."""
    al = shared_phase_moment_library([1.0, 0.8], 1)
    p = _profile([0.02], delta_tau_aerosol_scat=[0.01], delta_tau_aerosol_abs=[0.003], delta_tau_gas_abs=[0.002], aerosol_phase_moments=al)
    g = multilayer_element_grid(p, 0.01)
    ext_parent = float(p.delta_tau_ext[0])
    for j in range(g.n_elements):
        comps = g.component_delta_tau_for_element(j)
        ext_elem = g.element_delta_tau_ext[j]
        assert comps.rayleigh_scat / ext_elem == pytest.approx(p.delta_tau_rayleigh_scat[0] / ext_parent, rel=1e-9)
        assert comps.aerosol_scat / ext_elem == pytest.approx(p.delta_tau_aerosol_scat[0] / ext_parent, rel=1e-9)
        assert comps.gas_abs / ext_elem == pytest.approx(p.delta_tau_gas_abs[0] / ext_parent, rel=1e-9)
        assert comps.aerosol_abs / ext_elem == pytest.approx(p.delta_tau_aerosol_abs[0] / ext_parent, rel=1e-9)


# -------------------------------------------------------------------
# Phase-index inheritance / phase-moment invariance (instruction 19.L, 9, 12, 18)
# -------------------------------------------------------------------


def test_l_phase_index_inheritance_shared_library():
    p = _profile([0.005, 0.02, 0.035])
    g = multilayer_element_grid(p, 0.01)
    ref = p.rayleigh_phase_moments.table[0]
    for j in range(g.n_elements):
        assert g.rayleigh_phase_moments_for_element(j) is ref


def test_phase_index_inheritance_distinct_per_layer_moments():
    al = phase_moment_library([[1.0, 0.1], [1.0, 0.5], [1.0, 0.9]], layer_index=[0, 1, 2])
    p = _profile(
        [0.0, 0.0, 0.0],
        delta_tau_aerosol_scat=[0.03, 0.03, 0.03],
        rayleigh_phase_moments=None,
        aerosol_phase_moments=al,
    )
    g = multilayer_element_grid(p, 0.01)
    for i in range(3):
        elems = np.nonzero(g.element_parent_layer == i)[0]
        expected = p.aerosol_phase_moments.moments_for_layer(i)
        for j in elems:
            assert g.aerosol_phase_moments_for_element(j) is expected


def test_phase_moments_not_renormalized_or_truncated():
    xk_aer = np.array([1.0] + [0.5] * 999)
    al = shared_phase_moment_library(xk_aer, 1)
    p = _profile([0.0], delta_tau_aerosol_scat=[0.05], rayleigh_phase_moments=None, aerosol_phase_moments=al)
    g = multilayer_element_grid(p, 0.01)
    for j in range(g.n_elements):
        m = g.aerosol_phase_moments_for_element(j)
        assert m.shape == (1000,)
        assert np.array_equal(m, xk_aer)


def test_no_rt_scaling_moments_are_physical_level_c():
    """No omega0/2-style RT scaling is ever applied by this module --
    the returned moments' l=0 coefficient must remain exactly 1.0."""
    p = _profile([0.02])
    g = multilayer_element_grid(p, 0.01)
    for j in range(g.n_elements):
        m = g.rayleigh_phase_moments_for_element(j)
        assert m[0] == 1.0


def test_r18_large_aerosol_array_not_duplicated_per_element():
    """instruction 18: identity check that a large shared phase-moment
    array is referenced, not copied, once per element."""
    xk_aer = np.ones(1000)
    al = shared_phase_moment_library(xk_aer, 3)
    p = _profile([0.09, 0.09, 0.09], delta_tau_aerosol_scat=[0.05, 0.05, 0.05], aerosol_phase_moments=al)
    g = multilayer_element_grid(p, 0.001)  # force heavy subdivision
    assert g.n_elements > 100  # confirm we actually stress-tested subdivision
    ref = al.table[0]
    assert all(g.aerosol_phase_moments_for_element(j) is ref for j in range(g.n_elements))


# -------------------------------------------------------------------
# Immutability (instruction 19.M, 20)
# -------------------------------------------------------------------


@pytest.mark.parametrize(
    "field",
    [
        "tau_element_boundary",
        "element_delta_tau_ext",
        "element_parent_layer",
        "n_elements_by_physical_layer",
        "physical_level_element_index",
    ],
)
def test_m_arrays_are_read_only(field):
    p = _profile([0.005, 0.02, 0.035])
    g = multilayer_element_grid(p, 0.01)
    arr = getattr(g, field)
    with pytest.raises(ValueError):
        arr[0] = -1


def test_dataclass_fields_are_frozen():
    p = _profile([0.02])
    g = multilayer_element_grid(p, 0.01)
    with pytest.raises(Exception):
        g.dtau_max = 0.5


def test_grid_does_not_mutate_parent_profile():
    p = _profile([0.005, 0.02, 0.035])
    before = np.array(p.delta_tau_rayleigh_scat, copy=True)
    multilayer_element_grid(p, 0.01)
    assert np.array_equal(p.delta_tau_rayleigh_scat, before)


# -------------------------------------------------------------------
# Subdivision monotonicity (instruction 17)
# -------------------------------------------------------------------


@pytest.mark.parametrize("case_dtau_max", [0.1, 0.05, 0.02, 0.01, 0.005, 0.002])
def test_subdivision_monotonicity_element_count_and_boundaries(case_dtau_max):
    p = _profile([0.005, 0.02, 0.035, 0.1])
    g_coarse = multilayer_element_grid(p, 0.1)
    g = multilayer_element_grid(p, case_dtau_max)
    assert g.n_elements >= g_coarse.n_elements
    # physical boundary positions never change
    for level in range(p.n_levels):
        idx = g.element_boundary_index_for_physical_level(level)
        assert g.tau_element_boundary[idx] == p.tau_level[level]
    # total optical depth never changes
    assert g.tau_element_boundary[-1] == p.tau_total
    # parent-property assignment consistent: every element's ssa matches its parent
    for j in range(g.n_elements):
        layer = g.parent_layer_for_element(j)
        assert g.single_scattering_albedo_for_element(j) == p.single_scattering_albedo[layer]


def test_element_count_non_decreasing_as_dtau_max_shrinks():
    p = _profile([0.005, 0.02, 0.035, 0.1])
    dtau_maxes = [0.1, 0.05, 0.02, 0.01, 0.005, 0.001]
    counts = [multilayer_element_grid(p, d).n_elements for d in dtau_maxes]
    assert all(later >= earlier for earlier, later in zip(counts, counts[1:]))


# -------------------------------------------------------------------
# T030 reduction check (instruction 23)
# -------------------------------------------------------------------


def test_reduction_against_t030e_single_layer_grid():
    p = _profile([1.0])
    g = multilayer_element_grid(p, 0.01)
    t030 = element_layer_grid(1.0, 100)
    assert g.n_elements == 100
    assert np.array_equal(g.tau_element_boundary, t030.tau_boundaries)
    assert np.array_equal(g.element_delta_tau_ext, t030.layer_thickness)


# -------------------------------------------------------------------
# Independent split oracle (instruction 15)
# -------------------------------------------------------------------


def _independent_split_oracle(delta_tau_ext, dtau_max):
    """A from-scratch, independently-written split computation (never
    calling `multilayer_element_grid` or `_split_count`), used to
    cross-check the production splitter."""
    n_i = []
    boundaries = [0.0]
    tau_level = [0.0]
    for tau in delta_tau_ext:
        tau_level.append(tau_level[-1] + tau)
    for i, tau in enumerate(delta_tau_ext):
        if tau == 0.0:
            n = 1
        else:
            n = int(np.ceil(round(tau / dtau_max, 9)))
            n = max(n, 1)
        n_i.append(n)
        top = tau_level[i]
        bottom = tau_level[i + 1]
        for k in range(1, n + 1):
            boundaries.append(top + (bottom - top) * k / n)
    return np.array(n_i), np.array(boundaries)


@pytest.mark.parametrize(
    "delta_tau_ext",
    [
        [0.005, 0.02, 0.035],
        [0.1, 0.0, 0.02, 0.003],
        [1.0],
        [0.01, 0.01, 0.01],
    ],
)
def test_independent_split_oracle_matches_production(delta_tau_ext):
    p = _profile(delta_tau_ext)
    g = multilayer_element_grid(p, 0.01)
    oracle_n, oracle_boundaries = _independent_split_oracle(delta_tau_ext, 0.01)
    assert np.array_equal(g.n_elements_by_physical_layer, oracle_n)
    assert np.allclose(g.tau_element_boundary, oracle_boundaries, atol=1e-12, rtol=0)
    # parent mapping cross-check
    expected_mask = np.repeat(np.arange(len(delta_tau_ext)), oracle_n)
    assert np.array_equal(g.element_parent_layer, expected_mask)
    # per-layer component conservation, independently summed
    for i, tau in enumerate(delta_tau_ext):
        elems = np.nonzero(g.element_parent_layer == i)[0]
        total = sum(g.element_delta_tau_ext[j] for j in elems)
        assert total == pytest.approx(tau, abs=1e-12)


# -------------------------------------------------------------------
# ElementOpticalDepthComponents structure
# -------------------------------------------------------------------


def test_element_optical_depth_components_is_a_plain_namedtuple():
    p = _profile([0.02])
    g = multilayer_element_grid(p, 0.01)
    comp = g.component_delta_tau_for_element(0)
    assert isinstance(comp, ElementOpticalDepthComponents)
    assert comp.rayleigh_scat + comp.aerosol_scat + comp.aerosol_abs + comp.gas_abs == pytest.approx(
        g.element_delta_tau_ext[0]
    )


# -------------------------------------------------------------------
# Out-of-range accessor errors
# -------------------------------------------------------------------


def test_parent_layer_for_element_rejects_out_of_range():
    p = _profile([0.02])
    g = multilayer_element_grid(p, 0.01)
    with pytest.raises(ValueError):
        g.parent_layer_for_element(-1)
    with pytest.raises(ValueError):
        g.parent_layer_for_element(g.n_elements)


def test_element_boundary_index_for_physical_level_rejects_out_of_range():
    p = _profile([0.02])
    g = multilayer_element_grid(p, 0.01)
    with pytest.raises(ValueError):
        g.element_boundary_index_for_physical_level(-1)
    with pytest.raises(ValueError):
        g.element_boundary_index_for_physical_level(p.n_levels + 1)


def test_phase_moment_accessor_raises_if_species_absent():
    p = _profile([0.02], rayleigh_phase_moments=shared_phase_moment_library([1.0, 0.0, 0.5], 1))
    g = multilayer_element_grid(p, 0.01)
    with pytest.raises(ValueError):
        g.aerosol_phase_moments_for_element(0)


# -------------------------------------------------------------------
# Counts / determinism
# -------------------------------------------------------------------


def test_counts_consistent():
    p = _profile([0.005, 0.02, 0.035])
    g = multilayer_element_grid(p, 0.01)
    assert g.n_physical_layers == 3
    assert g.n_physical_levels == 4
    assert g.n_element_boundaries == g.n_elements + 1


def test_construction_is_deterministic():
    p = _profile([0.005, 0.02, 0.035])
    g1 = multilayer_element_grid(p, 0.01)
    g2 = multilayer_element_grid(p, 0.01)
    assert np.array_equal(g1.tau_element_boundary, g2.tau_element_boundary)
    assert np.array_equal(g1.element_parent_layer, g2.element_parent_layer)
    assert np.array_equal(g1.n_elements_by_physical_layer, g2.n_elements_by_physical_layer)


def test_compatibility_aliases_mask_ndtau():
    p = _profile([0.005, 0.02])
    g = multilayer_element_grid(p, 0.01)
    assert np.array_equal(g.mask, g.element_parent_layer)
    assert np.array_equal(g.ndtau, g.n_elements_by_physical_layer)
