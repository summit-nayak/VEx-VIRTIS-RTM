"""T040D: unit, invariant, and semigroup tests for multilayer direct-
beam Beer-Lambert propagation (`venus_rt.rt.multilayer.direct_beam`,
TASK_QUEUE.md T040D, `tests/korkin/MULTILAYER_BENCHMARK_SPEC.md` §10).

**Beer-Lambert transmission only** -- no single/multiple scattering,
Fourier operators, source integration, or benchmark radiances are
exercised anywhere in this module (T040E onward). Four-case benchmark
checks live in `test_multilayer_direct_beam_benchmark.py`.
"""

from __future__ import annotations

import numpy as np
import pytest

from venus_rt.rt.korkin_single_layer.direct_beam_surface_reflection import (
    direct_beam_lambertian_reflection_boa,
)
from venus_rt.rt.korkin_single_layer.optical_depth_grid import element_layer_grid
from venus_rt.rt.multilayer.direct_beam import (
    MultilayerDirectBeam,
    direct_beam_transmission,
    multilayer_direct_beam,
)
from venus_rt.rt.multilayer.element_grid import multilayer_element_grid
from venus_rt.rt.multilayer.vertical_profile import (
    lambertian_surface,
    shared_phase_moment_library,
    vertical_profile,
)


def _profile(delta_tau_rayleigh_scat, delta_tau_aerosol_scat=None, delta_tau_aerosol_abs=None, delta_tau_gas_abs=None):
    n = len(delta_tau_rayleigh_scat)
    if delta_tau_aerosol_scat is None:
        delta_tau_aerosol_scat = [0.0] * n
    if delta_tau_aerosol_abs is None:
        delta_tau_aerosol_abs = [0.0] * n
    if delta_tau_gas_abs is None:
        delta_tau_gas_abs = [0.0] * n
    rayleigh_lib = (
        shared_phase_moment_library([1.0, 0.0, 0.5], n) if any(t > 0 for t in delta_tau_rayleigh_scat) else None
    )
    aerosol_lib = (
        shared_phase_moment_library([1.0, 0.3], n) if any(t > 0 for t in delta_tau_aerosol_scat) else None
    )
    altitude_km = list(np.linspace(10.0, 0.0, n + 1))
    return vertical_profile(
        altitude_km=altitude_km,
        delta_tau_rayleigh_scat=delta_tau_rayleigh_scat,
        delta_tau_aerosol_scat=delta_tau_aerosol_scat,
        delta_tau_aerosol_abs=delta_tau_aerosol_abs,
        delta_tau_gas_abs=delta_tau_gas_abs,
        rayleigh_phase_moments=rayleigh_lib,
        aerosol_phase_moments=aerosol_lib,
        surface=lambertian_surface(0.0),
    )


# -------------------------------------------------------------------
# Governing equation -- exact math
# -------------------------------------------------------------------


def test_a_tau_zero_gives_transmission_one():
    assert direct_beam_transmission(0.0, 0.5) == 1.0


def test_governing_equation_exact():
    tau, mu0 = 0.7, 0.6
    assert float(direct_beam_transmission(tau, mu0)) == np.exp(-tau / mu0)


def test_transmission_non_increasing_downward():
    taus = np.linspace(0.0, 5.0, 50)
    t = direct_beam_transmission(taus, 0.5)
    assert np.all(np.diff(t) <= 0.0)


def test_transmission_scalar_and_array_consistency():
    taus = np.array([0.0, 0.5, 1.0])
    arr_result = direct_beam_transmission(taus, 0.7)
    scalar_results = [float(direct_beam_transmission(float(t), 0.7)) for t in taus]
    assert np.allclose(arr_result, scalar_results)


def test_underflow_to_exact_zero_for_large_finite_tau():
    t = direct_beam_transmission(1e5, 0.1)
    assert t == 0.0
    assert np.isfinite(t)


# -------------------------------------------------------------------
# Domain validation (instruction 10, 19.I-M)
# -------------------------------------------------------------------


def test_i_rejects_negative_tau():
    with pytest.raises(ValueError):
        direct_beam_transmission(-0.1, 0.5)


def test_j_rejects_mu0_zero():
    with pytest.raises(ValueError):
        direct_beam_transmission(0.5, 0.0)


def test_k_rejects_mu0_negative():
    with pytest.raises(ValueError):
        direct_beam_transmission(0.5, -0.3)


def test_l_rejects_mu0_greater_than_one():
    with pytest.raises(ValueError):
        direct_beam_transmission(0.5, 1.0001)


def test_l_rejects_mu0_greater_than_one_no_silent_clipping():
    """Unlike T030's own lenient `_validated_mu0` (which clips values up
    to `1+1e-12`), this module must reject even tiny excesses -- this
    task's own explicit "do not silently clip" instruction."""
    with pytest.raises(ValueError):
        direct_beam_transmission(0.5, 1.0 + 1e-9)


def test_mu0_exactly_one_is_accepted():
    assert direct_beam_transmission(1.0, 1.0) == pytest.approx(np.exp(-1.0))


@pytest.mark.parametrize("bad_tau", [float("nan"), float("inf")])
def test_m_rejects_non_finite_tau(bad_tau):
    with pytest.raises(ValueError):
        direct_beam_transmission(bad_tau, 0.5)


@pytest.mark.parametrize("bad_mu0", [float("nan"), float("inf"), -float("inf")])
def test_m_rejects_non_finite_mu0(bad_mu0):
    with pytest.raises(ValueError):
        direct_beam_transmission(0.5, bad_mu0)


def test_rejects_non_numeric_mu0():
    with pytest.raises(ValueError):
        direct_beam_transmission(0.5, "0.5")
    with pytest.raises(ValueError):
        direct_beam_transmission(0.5, True)


def test_rejects_array_with_any_negative_tau():
    with pytest.raises(ValueError):
        direct_beam_transmission([0.1, -0.01, 0.2], 0.5)


def test_rejects_array_with_any_non_finite_tau():
    with pytest.raises(ValueError):
        direct_beam_transmission([0.1, float("nan"), 0.2], 0.5)


def test_multilayer_direct_beam_rejects_non_grid():
    with pytest.raises(ValueError):
        multilayer_direct_beam("not a grid", 0.5)


# -------------------------------------------------------------------
# Grid-aware element/boundary/physical-level semantics (instructions
# 4/5/6, 19.B/C)
# -------------------------------------------------------------------


def test_b_one_layer():
    p = _profile([0.3])
    g = multilayer_element_grid(p, 0.01)
    db = multilayer_direct_beam(g, 0.5)
    assert db.boundary_transmission[0] == 1.0
    assert db.boundary_transmission[-1] == pytest.approx(np.exp(-0.3 / 0.5))


def test_c_multiple_layers():
    p = _profile([0.1, 0.2, 0.05])
    g = multilayer_element_grid(p, 0.01)
    db = multilayer_direct_beam(g, 0.6)
    assert db.boundary_transmission[0] == 1.0
    assert db.boundary_transmission[-1] == pytest.approx(np.exp(-0.35 / 0.6))


def test_boundary_transmission_toa_is_exactly_one():
    p = _profile([0.05, 0.1])
    g = multilayer_element_grid(p, 0.01)
    for mu0 in (0.1, 0.5, 1.0):
        db = multilayer_direct_beam(g, mu0)
        assert db.boundary_transmission[0] == 1.0


def test_boundary_transmission_is_non_increasing():
    p = _profile([0.05, 0.1, 0.2, 0.001])
    g = multilayer_element_grid(p, 0.01)
    db = multilayer_direct_beam(g, 0.4)
    assert np.all(np.diff(db.boundary_transmission) <= 0.0)


def test_element_local_transmission_semigroup():
    """instruction 5: T_boundary[j+1] == T_boundary[j] * T_element_j."""
    p = _profile([0.05, 0.1, 0.2, 0.001])
    g = multilayer_element_grid(p, 0.01)
    db = multilayer_direct_beam(g, 0.4)
    product = db.boundary_transmission[:-1] * db.element_transmission
    assert np.allclose(product, db.boundary_transmission[1:], rtol=0, atol=1e-14)


def test_physical_level_transmission_matches_exact_mapping():
    """instruction 6: T_physical_level[k] obtained from the exact
    element-boundary mapping, never independently re-accumulated."""
    p = _profile([0.05, 0.1, 0.2, 0.001])
    g = multilayer_element_grid(p, 0.01)
    db = multilayer_direct_beam(g, 0.4)
    for level in range(p.n_levels):
        idx = g.element_boundary_index_for_physical_level(level)
        assert db.physical_level_transmission[level] == db.boundary_transmission[idx]
        assert db.transmission_at_physical_level(level) == db.boundary_transmission[idx]


def test_transmission_at_physical_level_rejects_out_of_range():
    p = _profile([0.1])
    g = multilayer_element_grid(p, 0.01)
    db = multilayer_direct_beam(g, 0.5)
    with pytest.raises(ValueError):
        db.transmission_at_physical_level(-1)
    with pytest.raises(ValueError):
        db.transmission_at_physical_level(g.n_physical_levels + 1)


# -------------------------------------------------------------------
# Vacuum, pure absorption, pure scattering, mixed (instruction 8/9, 19.D-H)
# -------------------------------------------------------------------


def test_d_vacuum_layer_transmission_unchanged():
    p = _profile([0.0])
    g = multilayer_element_grid(p, 0.01)
    with np.errstate(all="raise"):
        db = multilayer_direct_beam(g, 0.5)
    assert db.boundary_transmission[0] == 1.0
    assert db.boundary_transmission[-1] == 1.0
    assert db.element_transmission[0] == 1.0


def test_e_pure_absorption():
    p = _profile([0.0], delta_tau_gas_abs=[0.3])
    g = multilayer_element_grid(p, 0.01)
    db = multilayer_direct_beam(g, 0.5)
    assert db.boundary_transmission[-1] == pytest.approx(np.exp(-0.3 / 0.5))


def test_f_pure_scattering():
    p = _profile([0.3])
    g = multilayer_element_grid(p, 0.01)
    db = multilayer_direct_beam(g, 0.5)
    assert db.boundary_transmission[-1] == pytest.approx(np.exp(-0.3 / 0.5))


def test_g_mixed_extinction():
    p = _profile([0.1], delta_tau_aerosol_scat=[0.05], delta_tau_aerosol_abs=[0.02], delta_tau_gas_abs=[0.03])
    g = multilayer_element_grid(p, 0.01)
    db = multilayer_direct_beam(g, 0.5)
    total = 0.1 + 0.05 + 0.02 + 0.03
    assert db.boundary_transmission[-1] == pytest.approx(np.exp(-total / 0.5))


def test_h_same_total_tau_different_composition_same_transmission():
    """instruction 9: this module must not inspect SSA/phase moments --
    only the total extinction magnitude matters."""
    p_absorb = _profile([0.0], delta_tau_gas_abs=[0.3])
    p_scatter = _profile([0.3])
    p_mixed = _profile([0.1], delta_tau_aerosol_scat=[0.1], delta_tau_aerosol_abs=[0.05], delta_tau_gas_abs=[0.05])
    mu0 = 0.6
    results = []
    for p in (p_absorb, p_scatter, p_mixed):
        g = multilayer_element_grid(p, 0.01)
        db = multilayer_direct_beam(g, mu0)
        results.append(db.boundary_transmission[-1])
    assert results[0] == pytest.approx(results[1])
    assert results[1] == pytest.approx(results[2])


def test_negative_control_scattering_only_gives_wrong_result():
    """instruction 7: proves this module is driven by TOTAL extinction
    (as built into the grid by T040B/T040C), not scattering alone --
    using scattering-only tau produces a DIFFERENT, wrong transmission."""
    p = _profile([0.1], delta_tau_gas_abs=[0.2])  # ext = 0.3, scat = 0.1
    g = multilayer_element_grid(p, 0.01)
    mu0 = 0.5
    correct = multilayer_direct_beam(g, mu0).boundary_transmission[-1]
    wrong_using_scat_only = direct_beam_transmission(0.1, mu0)  # scattering component alone
    assert correct == pytest.approx(np.exp(-0.3 / mu0))
    assert wrong_using_scat_only == pytest.approx(np.exp(-0.1 / mu0))
    assert correct != pytest.approx(wrong_using_scat_only)


# -------------------------------------------------------------------
# Semigroup / partition invariance (instruction 15, 19.N)
# -------------------------------------------------------------------


def test_n_semigroup_one_element():
    p = _profile([0.3])
    g = multilayer_element_grid(p, 10.0)  # dtau_max huge -> 1 element
    assert g.n_elements == 1
    db = multilayer_direct_beam(g, 0.5)
    assert db.boundary_transmission[-1] == pytest.approx(np.exp(-0.3 / 0.5))


def test_n_semigroup_many_elements():
    p = _profile([0.3])
    g = multilayer_element_grid(p, 0.001)  # heavy subdivision
    assert g.n_elements >= 100
    db = multilayer_direct_beam(g, 0.5)
    product = np.prod(db.element_transmission)
    assert product == pytest.approx(np.exp(-0.3 / 0.5), rel=1e-10)
    assert db.boundary_transmission[-1] == pytest.approx(np.exp(-0.3 / 0.5), rel=1e-12)


def test_n_semigroup_heavily_subdivided_column():
    p = _profile([0.05, 0.1, 0.2, 0.15])
    g = multilayer_element_grid(p, 0.0005)
    assert g.n_elements > 500
    db = multilayer_direct_beam(g, 0.4)
    cumulative_product = np.cumprod(db.element_transmission)
    assert np.allclose(cumulative_product, db.boundary_transmission[1:], rtol=1e-9)


# -------------------------------------------------------------------
# Physical-layer splitting invariance across dtau_max (instruction 16,
# 19.O)
# -------------------------------------------------------------------


@pytest.mark.parametrize("dtau_max", [0.1, 0.05, 0.02, 0.01, 0.005, 0.001])
def test_o_physical_level_transmission_invariant_across_dtau_max(dtau_max):
    p = _profile([0.05, 0.1, 0.2, 0.15])
    mu0 = 0.5
    reference_grid = multilayer_element_grid(p, 0.1)
    reference = multilayer_direct_beam(reference_grid, mu0).physical_level_transmission

    g = multilayer_element_grid(p, dtau_max)
    db = multilayer_direct_beam(g, mu0)
    assert np.allclose(db.physical_level_transmission, reference, rtol=0, atol=1e-13)


# -------------------------------------------------------------------
# T030 reduction (instruction 13, 19.P)
# -------------------------------------------------------------------


@pytest.mark.parametrize("mu0", [0.1, 0.3, 0.5, 0.7, 1.0])
def test_p_t030_reduction_boa_transmission(mu0):
    p = vertical_profile(
        altitude_km=[30.0, 0.0],
        delta_tau_rayleigh_scat=[1.0],
        delta_tau_aerosol_scat=[0.0],
        delta_tau_aerosol_abs=[0.0],
        delta_tau_gas_abs=[0.0],
        rayleigh_phase_moments=shared_phase_moment_library([1.0, 0.0, 0.5], 1),
        aerosol_phase_moments=None,
        surface=lambertian_surface(0.0),
    )
    g = multilayer_element_grid(p, 0.01)
    db = multilayer_direct_beam(g, mu0)
    assert db.boundary_transmission[-1] == pytest.approx(np.exp(-1.0 / mu0), rel=0, abs=1e-15)


def test_p_t030_reduction_all_boundaries_match_t030e_grid():
    p = vertical_profile(
        altitude_km=[30.0, 0.0],
        delta_tau_rayleigh_scat=[1.0],
        delta_tau_aerosol_scat=[0.0],
        delta_tau_aerosol_abs=[0.0],
        delta_tau_gas_abs=[0.0],
        rayleigh_phase_moments=shared_phase_moment_library([1.0, 0.0, 0.5], 1),
        aerosol_phase_moments=None,
        surface=lambertian_surface(0.0),
    )
    g = multilayer_element_grid(p, 0.01)
    t030 = element_layer_grid(1.0, 100)
    mu0 = 0.6
    db = multilayer_direct_beam(g, mu0)
    expected = np.exp(-t030.tau_boundaries / mu0)
    assert np.array_equal(db.boundary_transmission, expected)


# -------------------------------------------------------------------
# Direct surface-beam bridge (instruction 14)
# -------------------------------------------------------------------


@pytest.mark.parametrize("mu0", [0.2, 0.5, 0.9238795325112867])
def test_direct_surface_beam_bridge(mu0):
    """The bare exp(-tau_total/mu0) factor this module computes must be
    IDENTICAL to the attenuation factor T030J's own validated Lambertian
    surface-reflection formula uses internally (D023) -- extracted here
    via rho=1 (`I = 2*rho*mu0*exp(-tau0/mu0)` => `exp(...) = I/(2*mu0)`
    for rho=1), without duplicating or reimplementing the surface
    formula itself."""
    p = _profile([0.1, 0.2, 0.05])
    g = multilayer_element_grid(p, 0.01)
    db = multilayer_direct_beam(g, mu0)

    boa_reflected = direct_beam_lambertian_reflection_boa(1.0, mu0, p.tau_total)
    bare_attenuation_from_t030j = boa_reflected / (2.0 * mu0)

    assert db.boundary_transmission[-1] == pytest.approx(bare_attenuation_from_t030j, rel=0, abs=1e-14)


# -------------------------------------------------------------------
# Independent oracle (instruction 18)
# -------------------------------------------------------------------


def _independent_oracle_physical_level_transmission(profile, mu0):
    """A from-scratch cumulative-sum + numpy.exp computation, never
    calling `direct_beam_transmission`/`multilayer_direct_beam`."""
    tau_level = [0.0]
    for ext in profile.delta_tau_ext:
        tau_level.append(tau_level[-1] + float(ext))
    return np.array([np.exp(-t / mu0) for t in tau_level])


@pytest.mark.parametrize("mu0", [0.3, 0.6, 1.0])
def test_independent_oracle_matches_production_at_physical_levels(mu0):
    p = _profile([0.05, 0.1, 0.2, 0.001, 0.03])
    g = multilayer_element_grid(p, 0.01)
    db = multilayer_direct_beam(g, mu0)
    oracle = _independent_oracle_physical_level_transmission(p, mu0)
    assert np.allclose(db.physical_level_transmission, oracle, rtol=0, atol=1e-13)


def test_independent_oracle_product_of_elements_vs_direct_exponential():
    p = _profile([0.15, 0.2])
    g = multilayer_element_grid(p, 0.001)
    mu0 = 0.45
    db = multilayer_direct_beam(g, mu0)
    direct = np.exp(-g.tau_element_boundary[-1] / mu0)
    via_product = float(np.prod(db.element_transmission))
    assert via_product == pytest.approx(direct, rel=1e-9)


# -------------------------------------------------------------------
# Immutability
# -------------------------------------------------------------------


@pytest.mark.parametrize(
    "field", ["boundary_transmission", "element_transmission", "physical_level_transmission"]
)
def test_arrays_are_read_only(field):
    p = _profile([0.1, 0.2])
    g = multilayer_element_grid(p, 0.01)
    db = multilayer_direct_beam(g, 0.5)
    arr = getattr(db, field)
    with pytest.raises(ValueError):
        arr[0] = -1.0


def test_dataclass_fields_are_frozen():
    p = _profile([0.1])
    g = multilayer_element_grid(p, 0.01)
    db = multilayer_direct_beam(g, 0.5)
    with pytest.raises(Exception):
        db.mu0 = 0.9


def test_no_mutation_of_grid_or_profile():
    p = _profile([0.1, 0.2])
    g = multilayer_element_grid(p, 0.01)
    before_boundary = np.array(g.tau_element_boundary, copy=True)
    multilayer_direct_beam(g, 0.5)
    assert np.array_equal(g.tau_element_boundary, before_boundary)


def test_isinstance_result():
    p = _profile([0.1])
    g = multilayer_element_grid(p, 0.01)
    db = multilayer_direct_beam(g, 0.5)
    assert isinstance(db, MultilayerDirectBeam)


# -------------------------------------------------------------------
# Determinism
# -------------------------------------------------------------------


def test_construction_is_deterministic():
    p = _profile([0.1, 0.2, 0.05])
    g = multilayer_element_grid(p, 0.01)
    db1 = multilayer_direct_beam(g, 0.5)
    db2 = multilayer_direct_beam(g, 0.5)
    assert np.array_equal(db1.boundary_transmission, db2.boundary_transmission)
    assert np.array_equal(db1.element_transmission, db2.element_transmission)
