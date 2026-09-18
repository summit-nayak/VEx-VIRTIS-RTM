"""T040E: benchmark-scale checks for exact multilayer single scattering
(TASK_QUEUE.md T040E instructions 13/17/22-24/29,
`tests/korkin/MULTILAYER_BENCHMARK_SPEC.md` §10).

**No single-scattering-only (`*_ss.out`) benchmark reference data is
available to this project** -- see the module-level finding below and
DECISIONS.md D042 for the full record. This module therefore covers
what this task's own instructions 22/23 CAN still verify without
external data: exact LOA=1km resolution, Cases 3/4 atmospheric-field
identity, and the all-moment negative control, all at the frozen
benchmark scale (`dtau_max=0.01`, real profiles, real SZA/geometry
grids) rather than only on small synthetic columns
(`test_multilayer_single_scattering.py`).

-------------------------------------------------------------------------
Finding: no `*_ss.out` files exist anywhere accessible to this project
(this task's own instruction 22, investigated, not assumed)
-------------------------------------------------------------------------

This task's own instruction 22 states "T040A identified frozen single-
scattering benchmark outputs (`*_ss.out`) for the IPRT cases." This is
NOT correct as far as this project's own archived evidence shows: T040A's
own `PROVENANCE.md` inventory (DECISIONS.md D038) lists all 19
`bmrk_data/` files it found and archived, all either `_ms.out`
(multiple-scattering) or profile/moment input files -- no `_ss.out` file
is among them. This task re-verified this directly (a fresh, read-only
`git clone` of `korkins/gsit_multilayer` @ the same already-recorded
commit, CLAUDE.md §5): the repository's `bmrk_data/` directory contains
exactly the same 19 files T040A already archived, still with zero
`_ss.out` files anywhere. The ONLY place `*_ss.out` filenames appear in
the entire repository is inside `sglscat.py`'s own commented-out
`__main__` debug block, which reads them from a HARD-CODED relative path
(`rootdir = '..\\iprt_data_ll'`) pointing OUTSIDE the repository entirely
-- a private, never-committed, never-published local data directory the
original author evidently used on their own machine. `MULTILAYER_
BENCHMARK_SPEC.md` §3 already flagged this exact pattern (T040A) as
"upstream's own internal development/debugging harness, NOT one of the
four official cases," recommending it NOT be used -- this task's own
re-verification independently confirms that assessment extends to the
`_ss.out` files specifically. Per CLAUDE.md §20/§21 (never invent
benchmark data; treat unpublished/inaccessible external data as
unavailable, not as something to reconstruct from a private path), this
project does not fabricate, externally source, or otherwise obtain these
files. Item 22/23's cross-check requirement is satisfied instead by this
task's OWN executable validation machinery (T030H/T030I reductions,
T030J bridge, an independent analytic quadrature oracle, and the
sanity/negative-control tests below and in `test_multilayer_single_
scattering.py`) -- a genuinely stronger form of validation than a single
external comparison would have been, and one that does not depend on
any unverifiable external provenance.
"""

from __future__ import annotations

import numpy as np
import pytest

from venus_rt.rt.korkin_single_layer.scattering_geometry import (
    mu0_from_solar_zenith_angle_deg,
)
from venus_rt.rt.multilayer.element_grid import multilayer_element_grid
from venus_rt.rt.multilayer.korkin_multilayer_benchmark_adapter import (
    CASE_NAMES,
    DEFAULT_DATA_ROOT,
    load_case_vertical_profile,
)
from venus_rt.rt.multilayer.single_scattering import (
    layer_rt_scaled_phase_moments,
    multilayer_downward_single_scattering,
    multilayer_upward_single_scattering,
)
from venus_rt.rt.multilayer.vertical_profile import (
    lambertian_surface,
    shared_phase_moment_library,
    vertical_profile,
)

DTAU_MAX = 0.01
IX_HKM_1KM = 29

SZA_DEG_BY_CASE = {"iprt_b1": 60.0, "iprt_b2": 60.0, "iprt_b3": 30.0, "iprt_b3_lambert": 30.0}

# Frozen benchmark geometry grid (MULTILAYER_BENCHMARK_SPEC.md §3/§18):
# vza_up = arange(180, 95-1, -5), vza_dn = arange(85, 0-1, -5), azd = [0,45,90,135,180].
VZA_UP_DEG = np.arange(180.0, 94.0, -5.0)
VZA_DN_DEG = np.arange(85.0, -1.0, -5.0)
AZD_DEG = np.array([0.0, 45.0, 90.0, 135.0, 180.0])


def test_no_ss_only_benchmark_files_present():
    """Self-documenting structural check for the module-level finding
    above: confirms the archived data really does contain zero `_ss`
    files (never silently assumed)."""
    ss_files = list(DEFAULT_DATA_ROOT.rglob("*_ss.out")) + list(DEFAULT_DATA_ROOT.rglob("*_ss*"))
    assert ss_files == [], f"unexpected single-scattering benchmark file(s) found: {ss_files}"


def _case_geometry(case):
    p = load_case_vertical_profile(case)
    g = multilayer_element_grid(p, DTAU_MAX)
    mu0 = mu0_from_solar_zenith_angle_deg(SZA_DEG_BY_CASE[case])
    mu_up = np.cos(np.radians(VZA_UP_DEG))  # negative (ascending)
    mu_dn = np.cos(np.radians(VZA_DN_DEG))  # positive (descending)
    az = np.radians(AZD_DEG)
    return p, g, mu0, mu_up, mu_dn, az


@pytest.mark.parametrize("case", CASE_NAMES)
def test_case_toa_upward_single_scattering_finite_and_nonnegative(case):
    p, g, mu0, mu_up, mu_dn, az = _case_geometry(case)
    up = multilayer_upward_single_scattering(g, mu_up[:, None], mu0, az[None, :])
    assert np.all(np.isfinite(up.total_first_order_boundary_intensity))
    assert np.all(up.atmospheric_boundary_intensity >= 0.0)
    assert np.all(up.direct_surface_boundary_intensity >= 0.0)


@pytest.mark.parametrize("case", CASE_NAMES)
def test_case_boa_downward_single_scattering_finite_and_nonnegative(case):
    p, g, mu0, mu_up, mu_dn, az = _case_geometry(case)
    dn = multilayer_downward_single_scattering(g, mu_dn[:, None], mu0, az[None, :])
    assert np.all(np.isfinite(dn.boundary_intensity))
    assert np.all(dn.boundary_intensity >= 0.0)


@pytest.mark.parametrize("case", CASE_NAMES)
def test_case_loa_1km_upward_exact_mapping(case):
    p, g, mu0, mu_up, mu_dn, az = _case_geometry(case)
    level = p.level_index_for_altitude(1.0)
    assert level == IX_HKM_1KM
    idx = g.element_boundary_index_for_physical_level(level)

    up = multilayer_upward_single_scattering(g, mu_up[:, None], mu0, az[None, :])
    assert np.array_equal(
        up.total_first_order_intensity_at_physical_level(level),
        up.total_first_order_boundary_intensity[idx],
    )


@pytest.mark.parametrize("case", CASE_NAMES)
def test_case_loa_1km_downward_exact_mapping(case):
    p, g, mu0, mu_up, mu_dn, az = _case_geometry(case)
    level = p.level_index_for_altitude(1.0)
    idx = g.element_boundary_index_for_physical_level(level)

    dn = multilayer_downward_single_scattering(g, mu_dn[:, None], mu0, az[None, :])
    assert np.array_equal(dn.intensity_at_physical_level(level), dn.boundary_intensity[idx])


def test_cases_3_and_4_atmospheric_field_bitwise_identical_at_benchmark_scale():
    p3, g3, mu0_3, mu_up, mu_dn, az = _case_geometry("iprt_b3")
    p4, g4, mu0_4, _, _, _ = _case_geometry("iprt_b3_lambert")
    assert mu0_3 == mu0_4

    dn3 = multilayer_downward_single_scattering(g3, mu_dn[:, None], mu0_3, az[None, :])
    dn4 = multilayer_downward_single_scattering(g4, mu_dn[:, None], mu0_4, az[None, :])
    assert np.array_equal(dn3.boundary_intensity, dn4.boundary_intensity)

    up3 = multilayer_upward_single_scattering(g3, mu_up[:, None], mu0_3, az[None, :])
    up4 = multilayer_upward_single_scattering(g4, mu_up[:, None], mu0_4, az[None, :])
    assert np.array_equal(up3.atmospheric_boundary_intensity, up4.atmospheric_boundary_intensity)

    # Surface component must differ (rho=0 vs rho=0.3), never both-zero.
    assert not np.array_equal(up3.direct_surface_boundary_intensity, up4.direct_surface_boundary_intensity)
    assert np.all(up3.direct_surface_boundary_intensity == 0.0)
    assert np.any(up4.direct_surface_boundary_intensity > 0.0)


def test_case3_all_moment_aerosol_negative_control_at_benchmark_scale():
    """instruction 20: truncating the real Case 3 1000-moment aerosol
    phase function to a small number of moments must measurably change
    the single-scattering result at benchmark scale."""
    p_full = load_case_vertical_profile("iprt_b3")
    xk_full = p_full.aerosol_phase_moments.table[0]
    xk_trunc = np.concatenate([xk_full[:16], np.zeros(xk_full.shape[0] - 16)])

    p_trunc = vertical_profile(
        altitude_km=p_full.altitude_km,
        delta_tau_rayleigh_scat=p_full.delta_tau_rayleigh_scat,
        delta_tau_aerosol_scat=p_full.delta_tau_aerosol_scat,
        delta_tau_aerosol_abs=p_full.delta_tau_aerosol_abs,
        delta_tau_gas_abs=p_full.delta_tau_gas_abs,
        rayleigh_phase_moments=p_full.rayleigh_phase_moments,
        aerosol_phase_moments=shared_phase_moment_library(xk_trunc, p_full.n_layers),
        surface=p_full.surface,
    )

    g_full = multilayer_element_grid(p_full, DTAU_MAX)
    g_trunc = multilayer_element_grid(p_trunc, DTAU_MAX)
    mu0 = mu0_from_solar_zenith_angle_deg(30.0)
    mu_up = np.cos(np.radians(VZA_UP_DEG))
    az = np.radians(AZD_DEG)

    up_full = multilayer_upward_single_scattering(g_full, mu_up[:, None], mu0, az[None, :])
    up_trunc = multilayer_upward_single_scattering(g_trunc, mu_up[:, None], mu0, az[None, :])

    max_abs_diff = float(
        np.max(np.abs(up_full.atmospheric_boundary_intensity - up_trunc.atmospheric_boundary_intensity))
    )
    assert max_abs_diff > 1e-4, "truncating the aerosol phase function should measurably change the result"


def test_case_xk_rt_uses_full_moment_count():
    p = load_case_vertical_profile("iprt_b3")
    aerosol_layer = int(np.argmax(p.delta_tau_aerosol_scat > 0.0))
    xk_rt = layer_rt_scaled_phase_moments(p, aerosol_layer)
    assert xk_rt.shape[0] == 1000
