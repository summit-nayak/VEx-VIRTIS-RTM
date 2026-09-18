"""T040B: unit, invariant, and reduction/construction tests for the
generic multilayer vertical-profile data model
(`venus_rt.rt.multilayer.vertical_profile`, TASK_QUEUE.md T040B,
`tests/korkin/MULTILAYER_BENCHMARK_SPEC.md`).

**Representation and invariants only** -- no RT solution is computed or
exercised anywhere in this module (T040C onward). Synthetic profiles
here are deliberately independent of the frozen T040 benchmark data
(covered separately by `test_multilayer_benchmark_adapter.py`).
"""

from __future__ import annotations

import numpy as np
import pytest

from venus_rt.rt.multilayer.vertical_profile import (
    LambertianSurface,
    PhaseMomentLibrary,
    VerticalProfile,
    effective_scattering_phase_moments,
    lambertian_surface,
    phase_moment_library,
    shared_phase_moment_library,
    vertical_profile,
)


def _simple_profile(n_layers=2, **overrides):
    """A minimal, valid two-layer synthetic profile, with fields
    overridable by keyword for targeted invalid-input tests."""
    altitude_km = overrides.pop("altitude_km", list(np.arange(n_layers, -1, -1, dtype=float)))
    kwargs = dict(
        altitude_km=altitude_km,
        delta_tau_rayleigh_scat=[0.1] * n_layers,
        delta_tau_aerosol_scat=[0.0] * n_layers,
        delta_tau_aerosol_abs=[0.0] * n_layers,
        delta_tau_gas_abs=[0.05] * n_layers,
        rayleigh_phase_moments=shared_phase_moment_library([1.0, 0.0, 0.5], n_layers),
        aerosol_phase_moments=None,
        surface=lambertian_surface(0.0),
    )
    kwargs.update(overrides)
    return vertical_profile(**kwargs)


# -------------------------------------------------------------------
# LambertianSurface
# -------------------------------------------------------------------


@pytest.mark.parametrize("albedo", [0.0, 0.3, 1.0, 0.5])
def test_lambertian_surface_accepts_valid_albedo(albedo):
    s = lambertian_surface(albedo)
    assert s.albedo == albedo


@pytest.mark.parametrize("albedo", [-0.1, 1.1, float("nan"), float("inf"), -float("inf")])
def test_lambertian_surface_rejects_invalid_albedo(albedo):
    with pytest.raises(ValueError):
        lambertian_surface(albedo)


def test_lambertian_surface_rejects_non_numeric():
    with pytest.raises(ValueError):
        lambertian_surface("0.3")
    with pytest.raises(ValueError):
        lambertian_surface(True)


# -------------------------------------------------------------------
# PhaseMomentLibrary
# -------------------------------------------------------------------


def test_shared_phase_moment_library_reuses_one_table_entry():
    lib = shared_phase_moment_library([1.0, 0.0, 0.5], n_layers=5)
    assert len(lib.table) == 1
    assert lib.n_layers == 5
    for layer in range(5):
        assert lib.moments_for_layer(layer) is lib.table[0]


def test_phase_moment_library_supports_distinct_per_layer_moments():
    lib = phase_moment_library([[1.0, 0.1], [1.0, 0.9], [1.0, 0.5]], layer_index=[0, 1, 2])
    assert len(lib.table) == 3
    assert lib.moments_for_layer(0)[1] == pytest.approx(0.1)
    assert lib.moments_for_layer(1)[1] == pytest.approx(0.9)
    assert lib.moments_for_layer(2)[1] == pytest.approx(0.5)


def test_phase_moment_library_rejects_empty_table():
    with pytest.raises(ValueError):
        phase_moment_library([], layer_index=[0])


def test_phase_moment_library_rejects_out_of_range_index():
    with pytest.raises(ValueError):
        phase_moment_library([[1.0, 0.0]], layer_index=[0, 1])  # index 1 out of range


def test_phase_moment_library_rejects_non_integer_index():
    with pytest.raises(ValueError):
        phase_moment_library([[1.0, 0.0]], layer_index=[0.5])


def test_phase_moment_library_rejects_bad_normalization():
    with pytest.raises(ValueError):
        phase_moment_library([[0.5, 0.1]], layer_index=[0])  # l=0 must be 1.0


def test_phase_moment_library_rejects_non_finite_entries():
    with pytest.raises(ValueError):
        phase_moment_library([[1.0, float("nan")]], layer_index=[0])
    with pytest.raises(ValueError):
        phase_moment_library([[1.0, float("inf")]], layer_index=[0])


def test_phase_moment_library_rejects_empty_entry():
    with pytest.raises(ValueError):
        phase_moment_library([[]], layer_index=[0])


def test_phase_moment_library_table_entries_are_read_only():
    lib = shared_phase_moment_library([1.0, 0.0, 0.5], n_layers=1)
    with pytest.raises(ValueError):
        lib.table[0][0] = 2.0


def test_phase_moment_library_does_not_alias_caller_array():
    src = np.array([1.0, 0.0, 0.5])
    lib = shared_phase_moment_library(src, n_layers=1)
    src[1] = 999.0
    assert lib.table[0][1] == 0.0


# -------------------------------------------------------------------
# Construction / shape / domain validation (instruction 15)
# -------------------------------------------------------------------


def test_valid_profile_constructs():
    p = _simple_profile()
    assert isinstance(p, VerticalProfile)
    assert p.n_layers == 2
    assert p.n_levels == 3


def test_rejects_fewer_than_two_levels():
    with pytest.raises(ValueError):
        vertical_profile(
            altitude_km=[10.0],
            delta_tau_rayleigh_scat=[],
            delta_tau_aerosol_scat=[],
            delta_tau_aerosol_abs=[],
            delta_tau_gas_abs=[],
            rayleigh_phase_moments=None,
            aerosol_phase_moments=None,
            surface=lambertian_surface(0.0),
        )


@pytest.mark.parametrize(
    "field",
    [
        "delta_tau_rayleigh_scat",
        "delta_tau_aerosol_scat",
        "delta_tau_aerosol_abs",
        "delta_tau_gas_abs",
    ],
)
def test_rejects_layer_array_length_mismatch(field):
    with pytest.raises(ValueError):
        _simple_profile(**{field: [0.1, 0.1, 0.1]})  # length 3 != n_layers=2


def test_rejects_non_finite_altitude():
    with pytest.raises(ValueError):
        _simple_profile(altitude_km=[10.0, float("nan"), 0.0])


@pytest.mark.parametrize(
    "field",
    [
        "delta_tau_rayleigh_scat",
        "delta_tau_aerosol_scat",
        "delta_tau_aerosol_abs",
        "delta_tau_gas_abs",
    ],
)
def test_rejects_non_finite_optical_depth(field):
    with pytest.raises(ValueError):
        _simple_profile(**{field: [0.1, float("nan")]})


@pytest.mark.parametrize(
    "field",
    [
        "delta_tau_rayleigh_scat",
        "delta_tau_aerosol_scat",
        "delta_tau_aerosol_abs",
        "delta_tau_gas_abs",
    ],
)
def test_rejects_negative_optical_depth(field):
    with pytest.raises(ValueError):
        _simple_profile(**{field: [0.1, -0.01]})


def test_rejects_non_monotonic_altitude():
    with pytest.raises(ValueError):
        _simple_profile(altitude_km=[10.0, 10.0, 0.0])  # equal, not strictly decreasing


def test_rejects_increasing_altitude_never_silently_sorted():
    with pytest.raises(ValueError):
        _simple_profile(altitude_km=[0.0, 5.0, 10.0])


def test_rejects_invalid_surface_type():
    with pytest.raises(ValueError):
        _simple_profile(surface=0.3)  # not a LambertianSurface


def test_rejects_missing_rayleigh_library_when_rayleigh_scattering_present():
    with pytest.raises(ValueError):
        _simple_profile(rayleigh_phase_moments=None)  # delta_tau_rayleigh_scat > 0


def test_rejects_missing_aerosol_library_when_aerosol_scattering_present():
    with pytest.raises(ValueError):
        _simple_profile(delta_tau_aerosol_scat=[0.1, 0.1], aerosol_phase_moments=None)


def test_rejects_phase_library_layer_count_mismatch():
    wrong_len_lib = shared_phase_moment_library([1.0, 0.0, 0.5], n_layers=3)  # profile has 2 layers
    with pytest.raises(ValueError):
        _simple_profile(rayleigh_phase_moments=wrong_len_lib)


def test_allows_no_scattering_species_present_at_all():
    """Both libraries may be None if neither species scatters anywhere
    (pure-absorption / vacuum profiles, item 11)."""
    p = _simple_profile(
        delta_tau_rayleigh_scat=[0.0, 0.0],
        rayleigh_phase_moments=None,
    )
    assert np.all(p.delta_tau_scat == 0.0)


# -------------------------------------------------------------------
# Optical-depth semantics
# -------------------------------------------------------------------


def test_tau_level_cumulative_identity():
    p = _simple_profile()
    ext = p.delta_tau_ext
    expected = np.concatenate(([0.0], np.cumsum(ext)))
    assert np.array_equal(p.tau_level, expected)
    assert p.tau_level[0] == 0.0
    assert p.tau_total == pytest.approx(p.tau_level[-1])
    assert p.tau_total == pytest.approx(float(np.sum(ext)))


def test_delta_tau_ext_equals_scat_plus_abs():
    p = _simple_profile(
        delta_tau_rayleigh_scat=[0.2, 0.1],
        delta_tau_aerosol_scat=[0.05, 0.0],
        delta_tau_aerosol_abs=[0.01, 0.0],
        delta_tau_gas_abs=[0.03, 0.02],
        aerosol_phase_moments=shared_phase_moment_library([1.0, 0.3], 2),
    )
    assert np.array_equal(p.delta_tau_scat, np.array([0.25, 0.1]))
    assert np.array_equal(p.delta_tau_abs, np.array([0.04, 0.02]))
    assert np.array_equal(p.delta_tau_ext, p.delta_tau_scat + p.delta_tau_abs)


# -------------------------------------------------------------------
# Vacuum / zero-scattering layer cases (instruction 11, reduction cases C/D/E)
# -------------------------------------------------------------------


def test_case_c_vacuum_column():
    p = vertical_profile(
        altitude_km=[10.0, 5.0, 0.0],
        delta_tau_rayleigh_scat=[0.0, 0.0],
        delta_tau_aerosol_scat=[0.0, 0.0],
        delta_tau_aerosol_abs=[0.0, 0.0],
        delta_tau_gas_abs=[0.0, 0.0],
        rayleigh_phase_moments=None,
        aerosol_phase_moments=None,
        surface=lambertian_surface(0.0),
    )
    assert np.all(p.delta_tau_ext == 0.0)
    assert np.all(p.single_scattering_albedo == 0.0)
    assert not np.any(np.isnan(p.single_scattering_albedo))
    assert p.tau_total == 0.0


def test_case_d_pure_absorption():
    p = vertical_profile(
        altitude_km=[10.0, 5.0, 0.0],
        delta_tau_rayleigh_scat=[0.0, 0.0],
        delta_tau_aerosol_scat=[0.0, 0.0],
        delta_tau_aerosol_abs=[0.0, 0.0],
        delta_tau_gas_abs=[0.2, 0.3],
        rayleigh_phase_moments=None,
        aerosol_phase_moments=None,
        surface=lambertian_surface(0.0),
    )
    assert np.array_equal(p.single_scattering_albedo, np.array([0.0, 0.0]))
    assert np.array_equal(p.delta_tau_ext, np.array([0.2, 0.3]))


def test_case_e_pure_rayleigh_scattering():
    p = vertical_profile(
        altitude_km=[10.0, 5.0, 0.0],
        delta_tau_rayleigh_scat=[0.2, 0.3],
        delta_tau_aerosol_scat=[0.0, 0.0],
        delta_tau_aerosol_abs=[0.0, 0.0],
        delta_tau_gas_abs=[0.0, 0.0],
        rayleigh_phase_moments=shared_phase_moment_library([1.0, 0.0, 0.5], 2),
        aerosol_phase_moments=None,
        surface=lambertian_surface(0.0),
    )
    assert np.array_equal(p.single_scattering_albedo, np.array([1.0, 1.0]))


def test_pure_scattering_layer_no_absorption():
    p = vertical_profile(
        altitude_km=[10.0, 0.0],
        delta_tau_rayleigh_scat=[0.4],
        delta_tau_aerosol_scat=[0.0],
        delta_tau_aerosol_abs=[0.0],
        delta_tau_gas_abs=[0.0],
        rayleigh_phase_moments=shared_phase_moment_library([1.0, 0.0, 0.5], 1),
        aerosol_phase_moments=None,
        surface=lambertian_surface(0.0),
    )
    assert p.single_scattering_albedo[0] == 1.0


def test_mixed_layer_scattering_and_absorption():
    p = vertical_profile(
        altitude_km=[10.0, 0.0],
        delta_tau_rayleigh_scat=[0.3],
        delta_tau_aerosol_scat=[0.0],
        delta_tau_aerosol_abs=[0.0],
        delta_tau_gas_abs=[0.1],
        rayleigh_phase_moments=shared_phase_moment_library([1.0, 0.0, 0.5], 1),
        aerosol_phase_moments=None,
        surface=lambertian_surface(0.0),
    )
    assert p.single_scattering_albedo[0] == pytest.approx(0.75)


def test_no_nan_or_warning_at_zero_extinction():
    """Explicit check that a vacuum layer never raises a NumPy
    divide-by-zero warning (instruction 6)."""
    with np.errstate(all="raise"):
        p = vertical_profile(
            altitude_km=[10.0, 0.0],
            delta_tau_rayleigh_scat=[0.0],
            delta_tau_aerosol_scat=[0.0],
            delta_tau_aerosol_abs=[0.0],
            delta_tau_gas_abs=[0.0],
            rayleigh_phase_moments=None,
            aerosol_phase_moments=None,
            surface=lambertian_surface(0.0),
        )
        ssa = p.single_scattering_albedo
    assert ssa[0] == 0.0


# -------------------------------------------------------------------
# Reduction / construction tests, instruction 18 (A-J)
# -------------------------------------------------------------------


def test_a_one_layer_atmosphere():
    p = _simple_profile(n_layers=1)
    assert p.n_layers == 1
    assert p.n_levels == 2


def test_b_two_identical_layers():
    p = vertical_profile(
        altitude_km=[10.0, 5.0, 0.0],
        delta_tau_rayleigh_scat=[0.2, 0.2],
        delta_tau_aerosol_scat=[0.05, 0.05],
        delta_tau_aerosol_abs=[0.01, 0.01],
        delta_tau_gas_abs=[0.03, 0.03],
        rayleigh_phase_moments=shared_phase_moment_library([1.0, 0.0, 0.5], 2),
        aerosol_phase_moments=shared_phase_moment_library([1.0, 0.2], 2),
        surface=lambertian_surface(0.1),
    )
    assert p.delta_tau_ext[0] == pytest.approx(p.delta_tau_ext[1])
    assert p.single_scattering_albedo[0] == pytest.approx(p.single_scattering_albedo[1])
    # Exact partition invariance (T030I/D022-style): a homogeneous
    # two-layer column's total optical depth equals twice one layer's.
    assert p.tau_total == pytest.approx(2 * p.delta_tau_ext[0])


def test_c_vacuum_column_reduction():
    test_case_c_vacuum_column()


def test_d_pure_absorption_reduction():
    test_case_d_pure_absorption()


def test_e_pure_rayleigh_scattering_reduction():
    test_case_e_pure_rayleigh_scattering()


def test_f_rayleigh_aerosol_mixture_effective_moments():
    rl = shared_phase_moment_library([1.0, 0.0, 0.5], 1)
    al = shared_phase_moment_library([1.0, 0.8, 0.6, 0.4], 1)
    p = vertical_profile(
        altitude_km=[10.0, 0.0],
        delta_tau_rayleigh_scat=[0.3],
        delta_tau_aerosol_scat=[0.1],
        delta_tau_aerosol_abs=[0.02],
        delta_tau_gas_abs=[0.01],
        rayleigh_phase_moments=rl,
        aerosol_phase_moments=al,
        surface=lambertian_surface(0.0),
    )
    eff = effective_scattering_phase_moments(p, 0)
    tau_r, tau_a = 0.3, 0.1
    tau_scat = tau_r + tau_a
    expected = np.array(
        [
            (tau_r * 1.0 + tau_a * 1.0) / tau_scat,
            (tau_r * 0.0 + tau_a * 0.8) / tau_scat,
            (tau_r * 0.5 + tau_a * 0.6) / tau_scat,
            (tau_r * 0.0 + tau_a * 0.4) / tau_scat,
        ]
    )
    assert eff == pytest.approx(expected)
    assert eff[0] == pytest.approx(1.0)  # a mixed effective phase function remains normalized


def test_g_shared_aerosol_moment_profile():
    al = shared_phase_moment_library([1.0, 0.3], 3)
    assert al.moments_for_layer(0) is al.moments_for_layer(1) is al.moments_for_layer(2)


def test_h_distinct_per_layer_moment_profiles():
    al = phase_moment_library([[1.0, 0.1], [1.0, 0.5], [1.0, 0.9]], layer_index=[0, 1, 2])
    assert al.moments_for_layer(0)[1] != al.moments_for_layer(1)[1]
    assert al.moments_for_layer(1)[1] != al.moments_for_layer(2)[1]
    p = vertical_profile(
        altitude_km=[10.0, 6.0, 3.0, 0.0],
        delta_tau_rayleigh_scat=[0.0, 0.0, 0.0],
        delta_tau_aerosol_scat=[0.1, 0.1, 0.1],
        delta_tau_aerosol_abs=[0.0, 0.0, 0.0],
        delta_tau_gas_abs=[0.0, 0.0, 0.0],
        rayleigh_phase_moments=None,
        aerosol_phase_moments=al,
        surface=lambertian_surface(0.0),
    )
    assert p.aerosol_phase_moments.moments_for_layer(0)[1] == pytest.approx(0.1)
    assert p.aerosol_phase_moments.moments_for_layer(2)[1] == pytest.approx(0.9)


def test_i_exact_1km_level_lookup():
    altitude_km = np.arange(30.0, -1.0, -1.0)  # 30..0, 31 levels
    p = vertical_profile(
        altitude_km=altitude_km,
        delta_tau_rayleigh_scat=[0.01] * 30,
        delta_tau_aerosol_scat=[0.0] * 30,
        delta_tau_aerosol_abs=[0.0] * 30,
        delta_tau_gas_abs=[0.0] * 30,
        rayleigh_phase_moments=shared_phase_moment_library([1.0, 0.0, 0.5], 30),
        aerosol_phase_moments=None,
        surface=lambertian_surface(0.0),
    )
    assert p.level_index_for_altitude(1.0) == 29
    assert p.level_index_for_altitude(30.0) == 0
    assert p.level_index_for_altitude(0.0) == 30


def test_j_invalid_level_ordering():
    with pytest.raises(ValueError):
        vertical_profile(
            altitude_km=[0.0, 5.0, 10.0],  # BOA-to-TOA, wrong direction
            delta_tau_rayleigh_scat=[0.1, 0.1],
            delta_tau_aerosol_scat=[0.0, 0.0],
            delta_tau_aerosol_abs=[0.0, 0.0],
            delta_tau_gas_abs=[0.0, 0.0],
            rayleigh_phase_moments=shared_phase_moment_library([1.0, 0.0, 0.5], 2),
            aerosol_phase_moments=None,
            surface=lambertian_surface(0.0),
        )


# -------------------------------------------------------------------
# Physical level lookup -- additional cases
# -------------------------------------------------------------------


def test_level_lookup_no_match_raises():
    p = _simple_profile()
    with pytest.raises(ValueError):
        p.level_index_for_altitude(1.5)


def test_level_lookup_never_interpolates():
    p = _simple_profile(altitude_km=[10.0, 5.0, 0.0])
    with pytest.raises(ValueError):
        p.level_index_for_altitude(7.5)


def test_level_lookup_rejects_non_finite():
    p = _simple_profile()
    with pytest.raises(ValueError):
        p.level_index_for_altitude(float("nan"))


# -------------------------------------------------------------------
# Effective-moment helper -- error cases
# -------------------------------------------------------------------


def test_effective_moments_rejects_zero_scattering_layer():
    p = vertical_profile(
        altitude_km=[10.0, 0.0],
        delta_tau_rayleigh_scat=[0.0],
        delta_tau_aerosol_scat=[0.0],
        delta_tau_aerosol_abs=[0.0],
        delta_tau_gas_abs=[0.1],
        rayleigh_phase_moments=None,
        aerosol_phase_moments=None,
        surface=lambertian_surface(0.0),
    )
    with pytest.raises(ValueError):
        effective_scattering_phase_moments(p, 0)


def test_effective_moments_rejects_out_of_range_layer():
    p = _simple_profile()
    with pytest.raises(ValueError):
        effective_scattering_phase_moments(p, 5)


def test_effective_moments_rayleigh_only_layer_reduces_to_rayleigh():
    rl = shared_phase_moment_library([1.0, 0.0, 0.5], 1)
    p = vertical_profile(
        altitude_km=[10.0, 0.0],
        delta_tau_rayleigh_scat=[0.3],
        delta_tau_aerosol_scat=[0.0],
        delta_tau_aerosol_abs=[0.0],
        delta_tau_gas_abs=[0.0],
        rayleigh_phase_moments=rl,
        aerosol_phase_moments=None,
        surface=lambertian_surface(0.0),
    )
    eff = effective_scattering_phase_moments(p, 0)
    assert eff == pytest.approx(np.array([1.0, 0.0, 0.5]))


# -------------------------------------------------------------------
# Immutability (instruction 14)
# -------------------------------------------------------------------


def test_external_altitude_array_mutation_does_not_affect_profile():
    alt = np.array([10.0, 5.0, 0.0])
    p = vertical_profile(
        altitude_km=alt,
        delta_tau_rayleigh_scat=[0.1, 0.1],
        delta_tau_aerosol_scat=[0.0, 0.0],
        delta_tau_aerosol_abs=[0.0, 0.0],
        delta_tau_gas_abs=[0.0, 0.0],
        rayleigh_phase_moments=shared_phase_moment_library([1.0, 0.0, 0.5], 2),
        aerosol_phase_moments=None,
        surface=lambertian_surface(0.0),
    )
    alt[0] = -999.0
    assert p.altitude_km[0] == 10.0


def test_external_optical_depth_array_mutation_does_not_affect_profile():
    tau_ray = np.array([0.1, 0.1])
    p = vertical_profile(
        altitude_km=[10.0, 5.0, 0.0],
        delta_tau_rayleigh_scat=tau_ray,
        delta_tau_aerosol_scat=[0.0, 0.0],
        delta_tau_aerosol_abs=[0.0, 0.0],
        delta_tau_gas_abs=[0.0, 0.0],
        rayleigh_phase_moments=shared_phase_moment_library([1.0, 0.0, 0.5], 2),
        aerosol_phase_moments=None,
        surface=lambertian_surface(0.0),
    )
    tau_ray[0] = 999.0
    assert p.delta_tau_rayleigh_scat[0] == 0.1


@pytest.mark.parametrize(
    "field",
    [
        "altitude_km",
        "delta_tau_rayleigh_scat",
        "delta_tau_aerosol_scat",
        "delta_tau_aerosol_abs",
        "delta_tau_gas_abs",
    ],
)
def test_profile_arrays_are_read_only(field):
    p = _simple_profile()
    arr = getattr(p, field)
    with pytest.raises(ValueError):
        arr[0] = -1.0


def test_metadata_is_read_only_mapping():
    p = vertical_profile(
        altitude_km=[10.0, 0.0],
        delta_tau_rayleigh_scat=[0.1],
        delta_tau_aerosol_scat=[0.0],
        delta_tau_aerosol_abs=[0.0],
        delta_tau_gas_abs=[0.0],
        rayleigh_phase_moments=shared_phase_moment_library([1.0, 0.0, 0.5], 1),
        aerosol_phase_moments=None,
        surface=lambertian_surface(0.0),
        metadata={"case": "synthetic"},
    )
    assert p.metadata["case"] == "synthetic"
    with pytest.raises(TypeError):
        p.metadata["case"] = "mutated"


def test_dataclass_fields_are_frozen():
    p = _simple_profile()
    with pytest.raises(Exception):
        p.altitude_km = np.array([1.0, 2.0, 3.0])


# -------------------------------------------------------------------
# Determinism (CLAUDE.md §8)
# -------------------------------------------------------------------


def test_construction_is_deterministic():
    p1 = _simple_profile()
    p2 = _simple_profile()
    assert np.array_equal(p1.altitude_km, p2.altitude_km)
    assert np.array_equal(p1.single_scattering_albedo, p2.single_scattering_albedo)
    assert np.array_equal(p1.tau_level, p2.tau_level)
