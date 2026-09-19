"""T040F: benchmark-scale checks for layer-varying Fourier diffuse-
scattering operators (TASK_QUEUE.md T040F instructions 15/23/28/29,
`tests/korkin/MULTILAYER_BENCHMARK_SPEC.md` §11/§13/§16).

**Operator construction only** -- no intensity sweeps are performed.

**Runtime note**: `build_phase_fourier_matrix_rt`/`build_diffuse_
scattering_operator_rt` (T030L1, reused UNCHANGED per this task's own
instruction) evaluate `scipy.special.lpmv` once per degree in a Python
loop (`legendre.assoc_legendre_condon_shortley`) over the FULL `(2*ng1,
2*ng1)` broadcasted node grid; for Case 3/4 (`ng1=32`, `nk<=64`) and the
frozen `nm=16`, building one full operator LIBRARY costs roughly 100
CPU-seconds. Since this cost is entirely inside an already-validated
T030 module this task must not modify, the tests below (a) build each
case's expensive `(ng1, nm)` library at most ONCE via a module-scoped
fixture, shared across every test function in this file, and (b) use a
deliberately reduced `nm` for structural/identity checks whose result
does not depend on `nm`'s specific value (nk/memory-scaling/element-
lookup/Case-3-4-identity all hold for any `nm >= 1`), reserving the true
frozen `nm=16` for exactly one dedicated regression test and for
`experiments/scripts/run_t040f_fourier_operator_validation.py`'s own
official per-case report (this task's own instruction 28).
"""

from __future__ import annotations

import numpy as np
import pytest

from venus_rt.rt.korkin_single_layer.quadrature import double_gauss_hemisphere_quadrature
from venus_rt.rt.multilayer.element_grid import multilayer_element_grid
from venus_rt.rt.multilayer.fourier_scattering import multilayer_fourier_operator_library
from venus_rt.rt.multilayer.korkin_multilayer_benchmark_adapter import (
    CASE_NAMES,
    load_case_vertical_profile,
)
from venus_rt.rt.multilayer.single_scattering import layer_rt_scaled_phase_moments

DTAU_MAX = 0.01

CASE_CONFIG = {
    "iprt_b1": {"ng1": 8, "nm": 3},
    "iprt_b2": {"ng1": 8, "nm": 3},
    "iprt_b3": {"ng1": 32, "nm": 16},
    "iprt_b3_lambert": {"ng1": 32, "nm": 16},
}

# Reduced nm for economy on the large (ng1=32) cases -- see module
# docstring. nk/memory/element-lookup/identity properties are
# independent of nm's specific value.
_REDUCED_NM = 2


@pytest.fixture(scope="module")
def case_library():
    cache = {}

    def _build(case, nm=None):
        cfg = CASE_CONFIG[case]
        key = (case, nm if nm is not None else cfg["nm"])
        if key not in cache:
            p = load_case_vertical_profile(case)
            g = multilayer_element_grid(p, DTAU_MAX)
            q = double_gauss_hemisphere_quadrature(cfg["ng1"])
            cache[key] = multilayer_fourier_operator_library(g, q, nm=key[1])
        return cache[key]

    return _build


# -------------------------------------------------------------------
# Per-case construction report (instruction 28) -- reduced nm
# -------------------------------------------------------------------


@pytest.mark.parametrize("case", CASE_NAMES)
def test_case_operator_library_constructs_without_error(case, case_library):
    lib = case_library(case, nm=_REDUCED_NM)
    cfg = CASE_CONFIG[case]
    assert lib.quadrature.ng1 == cfg["ng1"]
    assert lib.nm == _REDUCED_NM
    assert len(lib.operators) == lib.grid.n_physical_layers == 30


@pytest.mark.parametrize("case", CASE_NAMES)
def test_case_nk_never_exceeds_two_ng1(case, case_library):
    lib = case_library(case, nm=_REDUCED_NM)
    cfg = CASE_CONFIG[case]
    for i in range(lib.grid.n_physical_layers):
        op = lib.operator_for_layer(i, 0)
        assert op.nk <= 2 * cfg["ng1"]


@pytest.mark.parametrize("case", ("iprt_b3", "iprt_b3_lambert"))
def test_case3_4_aerosol_layers_full_moments_exceed_nk_cap(case, case_library):
    """instruction 15's own explicit hard test: for aerosol cases,
    nk<=64 for the diffuse operator even though the exact phase
    function (T040E) has ~1000 moments."""
    lib = case_library(case, nm=_REDUCED_NM)
    p = lib.grid.profile
    found_aerosol_layer = False
    for i in range(lib.grid.n_physical_layers):
        if p.delta_tau_aerosol_scat[i] > 0.0:
            found_aerosol_layer = True
            op = lib.operator_for_layer(i, 0)
            assert op.n_moments_full == 1000
            assert op.nk == 64
            assert op.nk < op.n_moments_full

            xk_rt_full_t040e = layer_rt_scaled_phase_moments(p, i)
            assert xk_rt_full_t040e.shape[0] == 1000  # T040E still uses all moments
    assert found_aerosol_layer


@pytest.mark.parametrize("case", CASE_NAMES)
def test_case_zero_scattering_layer_count(case, case_library):
    lib = case_library(case, nm=_REDUCED_NM)
    p = lib.grid.profile
    n_zero = sum(1 for i in range(lib.grid.n_physical_layers) if p.single_scattering_albedo[i] <= 0.0)
    n_nonzero = lib.grid.n_physical_layers - n_zero
    for i in range(lib.grid.n_physical_layers):
        op = lib.operator_for_layer(i, 0)
        if p.single_scattering_albedo[i] <= 0.0:
            assert op.is_zero
            assert np.all(op.W == 0.0)
    assert n_zero + n_nonzero == lib.grid.n_physical_layers


# -------------------------------------------------------------------
# Large-aerosol memory test (instruction 23)
# -------------------------------------------------------------------


@pytest.mark.parametrize("case", ("iprt_b3", "iprt_b3_lambert"))
def test_case3_4_operator_memory_scales_with_angular_streams_not_moments(case, case_library):
    lib = case_library(case, nm=_REDUCED_NM)
    cfg = CASE_CONFIG[case]
    n_full_dirs = 2 * cfg["ng1"]
    for i in range(lib.grid.n_physical_layers):
        for m in range(lib.nm):
            op = lib.operator_for_layer(i, m)
            assert op.P.shape == (n_full_dirs, n_full_dirs)
            assert op.W.shape == (n_full_dirs, n_full_dirs)
            # never a moment-count-sized matrix
            assert op.P.shape[0] != op.n_moments_full


def test_case3_element_count_does_not_duplicate_matrices(case_library):
    lib = case_library("iprt_b3", nm=_REDUCED_NM)
    assert lib.grid.n_elements > lib.grid.n_physical_layers  # confirm real subdivision occurred
    seen_ids = set()
    for j in range(lib.grid.n_elements):
        op = lib.operator_for_element(j, 0)
        seen_ids.add(id(op.W))
    # at most one distinct W object per physical layer, never one per element
    assert len(seen_ids) <= lib.grid.n_physical_layers


# -------------------------------------------------------------------
# Case 3/4 identity (instruction 29)
# -------------------------------------------------------------------


def test_case3_4_operator_libraries_numerically_identical(case_library):
    lib3 = case_library("iprt_b3", nm=_REDUCED_NM)
    lib4 = case_library("iprt_b3_lambert", nm=_REDUCED_NM)
    assert lib3.grid.n_physical_layers == lib4.grid.n_physical_layers
    for i in range(lib3.grid.n_physical_layers):
        for m in range(_REDUCED_NM):
            op3 = lib3.operator_for_layer(i, m)
            op4 = lib4.operator_for_layer(i, m)
            assert np.array_equal(op3.W, op4.W)
            assert np.array_equal(op3.P, op4.P)
            assert op3.omega == op4.omega
            assert op3.nk == op4.nk


def test_case3_4_surface_albedo_has_no_effect_on_operators(case_library):
    """Hard architectural check: Case 3 (rho=0) and Case 4 (rho=0.3)
    produce bitwise-identical operators despite differing surface
    albedo -- confirms this module never reads surface albedo at all."""
    lib3 = case_library("iprt_b3", nm=_REDUCED_NM)
    lib4 = case_library("iprt_b3_lambert", nm=_REDUCED_NM)
    assert lib3.grid.profile.surface.albedo == 0.0
    assert lib4.grid.profile.surface.albedo == 0.3
    for i in range(lib3.grid.n_physical_layers):
        assert np.array_equal(lib3.operator_for_layer(i, 0).W, lib4.operator_for_layer(i, 0).W)


# -------------------------------------------------------------------
# One dedicated test at the TRUE frozen (ng1, nm) for Case 1 (cheap:
# ng1=8) and a structural-only check at the true frozen config for
# Case 3 (expensive: ng1=32, nm=16 -- built once, per instruction 28)
# -------------------------------------------------------------------


def test_case1_full_frozen_configuration():
    p = load_case_vertical_profile("iprt_b1")
    g = multilayer_element_grid(p, DTAU_MAX)
    q = double_gauss_hemisphere_quadrature(8)
    lib = multilayer_fourier_operator_library(g, q, nm=3)
    assert lib.nm == 3
    assert lib.quadrature.ng1 == 8
    for i in range(g.n_physical_layers):
        for m in range(3):
            op = lib.operator_for_layer(i, m)
            assert op.nk == 3  # pure Rayleigh, ng1=8 -> 2*ng1=16 >= 3
            assert op.P.shape == (16, 16)


def test_case3_full_frozen_configuration_structural():
    p = load_case_vertical_profile("iprt_b3")
    g = multilayer_element_grid(p, DTAU_MAX)
    q = double_gauss_hemisphere_quadrature(32)
    lib = multilayer_fourier_operator_library(g, q, nm=16)
    assert lib.nm == 16
    assert lib.quadrature.ng1 == 32
    aerosol_layers = [i for i in range(g.n_physical_layers) if p.delta_tau_aerosol_scat[i] > 0.0]
    assert aerosol_layers
    for i in aerosol_layers:
        op = lib.operator_for_layer(i, 0)
        assert op.n_moments_full == 1000
        assert op.nk == 64
        assert op.P.shape == (64, 64)
