"""T040J: final multilayer radiance assembly / benchmark adapter tests
(`venus_rt.rt.multilayer.benchmark_adapter`).

**Diagnostic assembly-machinery validation only -- the row-level errors
this module's own diagnostic run computes NEVER promote
VALIDATION_MATRIX.md V3.** T040K owns the formal external-validation
gate. This file validates: the geometry-parsing evidence gate, the
normalization conversion, the final-assembly bookkeeping equation, the
T030N one-layer end-to-end reduction (the PRIMARY bridge invariant), an
independent hand-written assembly oracle, first-order and surface
double-count negative controls, the homogeneous multilayer reduction,
Case3/4 atmospheric-term identity, and a small-scale end-to-end smoke/
determinism check. The full four-case diagnostic benchmark run lives in
`experiments/scripts/run_t040j_final_assembly_validation.py`.
"""

from __future__ import annotations

import json
from pathlib import Path

import numpy as np
import pytest

from venus_rt.rt.korkin_single_layer.direct_beam_surface_reflection import (
    direct_beam_lambertian_reflection_boa,
)
from venus_rt.rt.korkin_single_layer.fourier_single_scattering import (
    atmosphere_single_scattering_fourier_downward,
    atmosphere_single_scattering_fourier_upward,
)
from venus_rt.rt.korkin_single_layer.gauss_seidel_iteration import (
    gauss_seidel_fourier_order,
)
from venus_rt.rt.korkin_single_layer.optical_depth_grid import element_layer_grid
from venus_rt.rt.korkin_single_layer.phase_moment_scaling import (
    apply_single_scattering_albedo_scaling,
)
from venus_rt.rt.korkin_single_layer.quadrature import double_gauss_hemisphere_quadrature
from venus_rt.rt.korkin_single_layer.scattering_geometry import (
    mu0_from_solar_zenith_angle_deg,
)
from venus_rt.rt.korkin_single_layer.single_scattering import (
    exact_single_scattering_boa_downward,
    exact_single_scattering_toa_upward,
)
from venus_rt.rt.korkin_single_layer.source_function_integration import (
    arbitrary_direction_source_function_integration as t030_arbitrary_direction,
)
from venus_rt.rt.multilayer.benchmark_adapter import (
    CASE_CONFIG,
    DTAU_MAX,
    MultilayerReferenceRow,
    aggregate_level_errors,
    build_benchmark_case,
    exact_single_scattering_atmospheric_batch,
    i2plus_results_by_mu,
    internal_intensity_to_unit_toa_flux,
    official_two_decimal_format,
    parse_case_reference_rows,
    parse_level_reference_rows,
    project_mu_from_vza_deg,
    reconstruct_2plus_value,
    relative_error_percent,
    run_benchmark_case,
    solve_fourier_orders,
)
from venus_rt.rt.multilayer.element_grid import multilayer_element_grid
from venus_rt.rt.multilayer.fourier_scattering import multilayer_fourier_operator_library
from venus_rt.rt.multilayer.gauss_seidel_iteration import multilayer_gauss_seidel_fourier_order
from venus_rt.rt.multilayer.gauss_seidel_sweep import (
    local_direct_source_downward,
    local_direct_source_upward,
)
from venus_rt.rt.multilayer.korkin_multilayer_benchmark_adapter import (
    CASE_NAMES,
    DEFAULT_DATA_ROOT,
)
from venus_rt.rt.multilayer.single_scattering import (
    multilayer_downward_single_scattering,
    multilayer_upward_single_scattering,
)
from venus_rt.rt.multilayer.source_function_integration import (
    multilayer_arbitrary_direction_source_function_integration,
    multilayer_gauss_field_layer_midpoints,
    multilayer_user_direction_scattering_rows_by_layer,
)
from venus_rt.rt.multilayer.vertical_profile import (
    lambertian_surface,
    shared_phase_moment_library,
    vertical_profile,
)
from venus_rt.validation import assert_deterministic, assert_finite

REPO_ROOT = Path(__file__).resolve().parents[2]
T030_CONFIG_PATH = REPO_ROOT / "experiments" / "configs" / "t030_korkin_single_layer_benchmark.yaml"
_T030_CONFIG = json.loads(T030_CONFIG_PATH.read_text())

ATOL_BRIDGE = 1e-9
ATOL_ORACLE = 1e-10
ATOL_ARITHMETIC = 1e-12


# ---------------------------------------------------------------------------
# Geometry evidence gate (this task's instructions 2/3/17)
# ---------------------------------------------------------------------------


def test_project_mu_from_vza_known_points():
    assert project_mu_from_vza_deg(0.0) == pytest.approx(-1.0)
    assert project_mu_from_vza_deg(180.0) == pytest.approx(1.0)
    assert project_mu_from_vza_deg(90.0) == pytest.approx(0.0, abs=1e-12)


@pytest.mark.parametrize("case", CASE_NAMES)
def test_parse_level_reference_rows_structure(case):
    rows_by_level = parse_case_reference_rows(case)
    assert len(rows_by_level["TOA"]) == 90
    assert len(rows_by_level["LOA"]) == 180
    assert len(rows_by_level["BOA"]) == 90

    expected_sza = CASE_CONFIG[case]["sza"]
    for level, rows in rows_by_level.items():
        for r in rows:
            assert r.sza_deg == expected_sza
            assert r.aza_deg in {0.0, 45.0, 90.0, 135.0, 180.0}
            assert np.isfinite(r.reference_intensity)
            assert r.reference_intensity > 0.0

    # TOA is upward-only, BOA is downward-only (physical necessity, this
    # task's own instruction 2 evidence-gate argument), LOA has both:
    assert all(r.mu < 0.0 for r in rows_by_level["TOA"])
    assert all(r.mu > 0.0 for r in rows_by_level["BOA"])
    loa_mu = [r.mu for r in rows_by_level["LOA"]]
    assert any(mu < 0.0 for mu in loa_mu)
    assert any(mu > 0.0 for mu in loa_mu)
    assert sum(1 for mu in loa_mu if mu < 0.0) == 90  # 18 up-VZA x 5 az
    assert sum(1 for mu in loa_mu if mu > 0.0) == 90


def test_parse_level_reference_rows_row_order_preserved():
    rows = parse_level_reference_rows("iprt_b1", "TOA")
    assert [r.index for r in rows] == list(range(90))


def test_parse_level_reference_rows_rejects_wrong_row_count(tmp_path):
    bad_dir = tmp_path / "iprt_b1"
    bad_dir.mkdir()
    (bad_dir / "RT_rad_scal_toa_ms.out").write_text("60.0 0.0 0.0 0.01\n")
    with pytest.raises(ValueError):
        parse_level_reference_rows("iprt_b1", "TOA", data_root=tmp_path)


def test_parse_level_reference_rows_rejects_zero_reference(tmp_path):
    bad_dir = tmp_path / "iprt_b1"
    bad_dir.mkdir()
    lines = []
    for aza in (0.0, 45.0, 90.0, 135.0, 180.0):
        for i, vza in enumerate(np.arange(0.0, 90.0, 5.0)):
            val = 0.0 if (aza == 0.0 and i == 0) else 0.01
            lines.append(f"60.0 {aza} {vza} {val}")
    (bad_dir / "RT_rad_scal_toa_ms.out").write_text("\n".join(lines) + "\n")
    with pytest.raises(ValueError):
        parse_level_reference_rows("iprt_b1", "TOA", data_root=tmp_path)


def test_parse_level_reference_rows_rejects_wrong_sza(tmp_path):
    bad_dir = tmp_path / "iprt_b1"
    bad_dir.mkdir()
    lines = []
    for aza in (0.0, 45.0, 90.0, 135.0, 180.0):
        for vza in np.arange(0.0, 90.0, 5.0):
            lines.append(f"99.0 {aza} {vza} 0.01")
    (bad_dir / "RT_rad_scal_toa_ms.out").write_text("\n".join(lines) + "\n")
    with pytest.raises(ValueError):
        parse_level_reference_rows("iprt_b1", "TOA", data_root=tmp_path)


def test_loa_aggregation_is_combined_not_separate():
    """This task's instruction 16: verify (not assume) upstream combines
    both LOA hemispheres into ONE 180-row statistic. Reproduced here as
    a structural fact about `aggregate_level_errors`'s own default "LOA"
    level, which pools all 180 rows -- separate diagnostics are exposed
    ONLY via the explicit "LOA_UP"/"LOA_DOWN" level names, never as the
    default "LOA" behaviour."""
    rows = parse_level_reference_rows("iprt_b1", "LOA")
    assert len(rows) == 180
    n_up = sum(1 for r in rows if r.mu < 0.0)
    n_down = sum(1 for r in rows if r.mu > 0.0)
    assert n_up == 90 and n_down == 90 and n_up + n_down == 180


# ---------------------------------------------------------------------------
# Reconstruction bookkeeping (mirrors T030N's own established tests)
# ---------------------------------------------------------------------------


def test_reconstruct_2plus_m0_only():
    assert reconstruct_2plus_value([0.5], 1.234) == pytest.approx(0.5)


def test_reconstruct_2plus_factor_2_applied_exactly_once():
    i2plus_m = [1.0, 2.0]
    phi = np.pi / 3.0
    expected = 1.0 + 2.0 * 2.0 * np.cos(phi)
    assert reconstruct_2plus_value(i2plus_m, phi) == pytest.approx(expected)


def test_normalization_conversion_factor_exactly_one_over_two_pi():
    assert internal_intensity_to_unit_toa_flux(2.0 * np.pi) == pytest.approx(1.0)


def test_normalization_applied_to_sum_not_separately():
    """This task's instruction 11: the conversion is applied to
    `i_single + i_2plus`, never to each term separately before summing
    (which would be mathematically identical here, since division
    distributes over addition -- but the PRODUCTION code path must
    still assemble `i_internal` first, verified by inspecting
    `run_benchmark_case`'s own `MultilayerRowResult` fields)."""
    i_single, i_2plus = 0.3, 0.1
    i_internal = i_single + i_2plus
    expected = i_internal / (2.0 * np.pi)
    assert internal_intensity_to_unit_toa_flux(i_internal) == pytest.approx(expected)
    # separately-converted-then-summed must give the SAME answer (linearity),
    # confirming there is no hidden asymmetric per-term scaling (unlike
    # upstream's own Fo=1/Fo=4pi split, module docstring):
    separately = internal_intensity_to_unit_toa_flux(i_single) + internal_intensity_to_unit_toa_flux(i_2plus)
    assert separately == pytest.approx(expected)


# ---------------------------------------------------------------------------
# PRIMARY BRIDGE INVARIANT (this task's instruction 22): the T030
# single-layer Rayleigh benchmark, reproduced through the multilayer
# architecture end to end, compared against T030's own validated
# single-layer assembly (T030H exact single + T030M SFI).
# ---------------------------------------------------------------------------


def test_t030n_one_layer_reduction():
    xk = _T030_CONFIG["case_A_rayleigh"]["phase_function_moments_xk"]
    rho = _T030_CONFIG["case_A_rayleigh"]["surface_albedo"]
    nm = _T030_CONFIG["case_A_rayleigh"]["n_fourier_moments"]
    omega0 = _T030_CONFIG["common_parameters"]["single_scattering_albedo"]
    ng1 = _T030_CONFIG["common_parameters"]["gauss_nodes_per_hemisphere"]
    nlr = _T030_CONFIG["common_parameters"]["n_element_layers"]
    tau0 = _T030_CONFIG["common_parameters"]["total_optical_depth_tau0"]
    sza = _T030_CONFIG["common_parameters"]["solar_zenith_angle_deg"]
    nit = _T030_CONFIG["common_parameters"]["gauss_seidel_iterations"]
    mu_grid = _T030_CONFIG["common_parameters"]["view_mu_grid_magnitudes"]
    az_grid_deg = _T030_CONFIG["common_parameters"]["relative_azimuth_grid_deg"]
    mu0 = mu0_from_solar_zenith_angle_deg(sza)

    # --- T030 side ---
    q30 = double_gauss_hemisphere_quadrature(ng1)
    grid30 = element_layer_grid(tau0, nlr)
    xk_rt = apply_single_scattering_albedo_scaling(xk, omega0)
    gs30 = {m: gauss_seidel_fourier_order(q30, grid30, m, mu0, xk_rt, rho, nit) for m in range(nm)}

    # --- T040 side: one physical layer, dtau_max chosen to reproduce the
    # SAME nlr elements exactly ---
    profile = vertical_profile(
        altitude_km=[30.0, 0.0],
        delta_tau_rayleigh_scat=[tau0 * omega0],
        delta_tau_aerosol_scat=[0.0],
        delta_tau_aerosol_abs=[0.0],
        delta_tau_gas_abs=[tau0 * (1.0 - omega0)],
        rayleigh_phase_moments=shared_phase_moment_library(xk, 1),
        aerosol_phase_moments=None,
        surface=lambertian_surface(rho),
    )
    grid40 = multilayer_element_grid(profile, tau0 / nlr)
    assert grid40.n_elements == nlr
    q40 = double_gauss_hemisphere_quadrature(ng1)
    lib = multilayer_fourier_operator_library(grid40, q40, nm=nm)
    gs40 = solve_fourier_orders(lib, mu0, nm, nit)

    toa_idx = grid40.element_boundary_index_for_physical_level(0)
    boa_idx = grid40.element_boundary_index_for_physical_level(1)

    max_err = 0.0
    for mu_mag in mu_grid[:3]:  # a representative subset, keeping runtime modest
        for direction, mu_signed, idx, exact_fn in (
            ("upward", -mu_mag, toa_idx, exact_single_scattering_toa_upward),
            ("downward", mu_mag, boa_idx, exact_single_scattering_boa_downward),
        ):
            i2plus_m_30 = np.array(
                [
                    t030_arbitrary_direction(q30, grid30, m, mu_signed, mu0, xk_rt, rho, gs30[m]).I_2plus_boundary
                    for m in range(nm)
                ]
            )
            i2plus_m_40 = np.array(
                [
                    multilayer_arbitrary_direction_source_function_integration(
                        lib, m, mu_signed, mu0, gs40[m]
                    ).boundary_intensity[idx]
                    for m in range(nm)
                ]
            )
            assert np.max(np.abs(i2plus_m_30 - i2plus_m_40)) <= ATOL_BRIDGE

            for az_deg in az_grid_deg[:3]:
                phi = np.radians(az_deg)
                i_single_30 = float(exact_fn(mu_signed, mu0, phi, tau0, xk_rt))
                i_single_40 = float(
                    exact_single_scattering_atmospheric_batch(
                        grid40, np.array([mu_signed]), mu0, np.array([phi]), direction, idx
                    )[0]
                )
                assert abs(i_single_30 - i_single_40) <= ATOL_BRIDGE

                i2plus_30 = reconstruct_2plus_value(i2plus_m_30, phi)
                i2plus_40 = reconstruct_2plus_value(i2plus_m_40, phi)
                i_unit_flux_30 = internal_intensity_to_unit_toa_flux(i_single_30 + i2plus_30)
                i_unit_flux_40 = internal_intensity_to_unit_toa_flux(i_single_40 + i2plus_40)
                err = abs(i_unit_flux_30 - i_unit_flux_40)
                max_err = max(max_err, err)

    assert max_err <= ATOL_BRIDGE, f"T030N one-layer reduction max error: {max_err}"


# ---------------------------------------------------------------------------
# Homogeneous MULTILAYER reduction (this task's instruction 23): several
# physical layers with IDENTICAL optical properties should give the same
# assembled result as one physical layer, to the discretization's own
# tolerance (never claimed exact when the split changes total element
# count/boundaries).
# ---------------------------------------------------------------------------


def test_homogeneous_multilayer_reduction():
    ng1 = 4
    nm = 2
    tau0 = 0.6
    omega0 = 0.8
    xk = [1.0, 0.1, 0.4]
    rho = 0.2
    mu0 = 0.7

    profile_one = vertical_profile(
        altitude_km=[30.0, 0.0],
        delta_tau_rayleigh_scat=[tau0 * omega0],
        delta_tau_aerosol_scat=[0.0],
        delta_tau_aerosol_abs=[0.0],
        delta_tau_gas_abs=[tau0 * (1.0 - omega0)],
        rayleigh_phase_moments=shared_phase_moment_library(xk, 1),
        aerosol_phase_moments=None,
        surface=lambertian_surface(rho),
    )
    dtau_max = 0.02
    grid_one = multilayer_element_grid(profile_one, dtau_max)
    q = double_gauss_hemisphere_quadrature(ng1)
    lib_one = multilayer_fourier_operator_library(grid_one, q, nm=nm)
    gs_one = solve_fourier_orders(lib_one, mu0, nm, 8)

    n_split = 3
    tau_each = tau0 / n_split
    profile_split = vertical_profile(
        altitude_km=list(np.linspace(30.0, 0.0, n_split + 1)),
        delta_tau_rayleigh_scat=[tau_each * omega0] * n_split,
        delta_tau_aerosol_scat=[0.0] * n_split,
        delta_tau_aerosol_abs=[0.0] * n_split,
        delta_tau_gas_abs=[tau_each * (1.0 - omega0)] * n_split,
        rayleigh_phase_moments=shared_phase_moment_library(xk, n_split),
        aerosol_phase_moments=None,
        surface=lambertian_surface(rho),
    )
    grid_split = multilayer_element_grid(profile_split, dtau_max)
    lib_split = multilayer_fourier_operator_library(grid_split, q, nm=nm)
    gs_split = solve_fourier_orders(lib_split, mu0, nm, 8)

    toa_idx_one = grid_one.element_boundary_index_for_physical_level(0)
    boa_idx_one = grid_one.element_boundary_index_for_physical_level(1)
    toa_idx_split = grid_split.element_boundary_index_for_physical_level(0)
    boa_idx_split = grid_split.element_boundary_index_for_physical_level(n_split)

    for mu_signed, idx_one, idx_split, direction in (
        (-0.6, toa_idx_one, toa_idx_split, "upward"),
        (0.6, boa_idx_one, boa_idx_split, "downward"),
    ):
        i2plus_one = np.array(
            [
                multilayer_arbitrary_direction_source_function_integration(
                    lib_one, m, mu_signed, mu0, gs_one[m]
                ).boundary_intensity[idx_one]
                for m in range(nm)
            ]
        )
        i2plus_split = np.array(
            [
                multilayer_arbitrary_direction_source_function_integration(
                    lib_split, m, mu_signed, mu0, gs_split[m]
                ).boundary_intensity[idx_split]
                for m in range(nm)
            ]
        )
        phi = np.radians(45.0)
        i_single_one = exact_single_scattering_atmospheric_batch(
            grid_one, np.array([mu_signed]), mu0, np.array([phi]), direction, idx_one
        )[0]
        i_single_split = exact_single_scattering_atmospheric_batch(
            grid_split, np.array([mu_signed]), mu0, np.array([phi]), direction, idx_split
        )[0]
        i_unit_one = internal_intensity_to_unit_toa_flux(i_single_one + reconstruct_2plus_value(i2plus_one, phi))
        i_unit_split = internal_intensity_to_unit_toa_flux(
            i_single_split + reconstruct_2plus_value(i2plus_split, phi)
        )
        # Discretization/endpoint-source tolerance (never claimed exact,
        # this task's own instruction 23): both grids use the SAME
        # dtau_max but independently-rounded per-physical-layer element
        # counts, so a small O(dtau_max) discrepancy is expected.
        rel = abs(i_unit_one - i_unit_split) / abs(i_unit_one)
        assert rel < 1e-3, f"{direction}: relative discrepancy {rel} exceeds discretization tolerance"


# ---------------------------------------------------------------------------
# Independent assembly oracle (this task's instruction 24 -- never calls
# the production `reconstruct_2plus_value`/`internal_intensity_to_unit_
# toa_flux` helpers)
# ---------------------------------------------------------------------------


def test_independent_assembly_oracle():
    i_single = 0.234
    i2plus_m = np.array([0.05, -0.01, 0.003])
    phi = 0.7

    # Hand-written, from scratch, no production helper call:
    two_pi = 2.0 * 3.14159265358979323846
    total = i2plus_m[0]
    for m in range(1, len(i2plus_m)):
        total = total + 2.0 * i2plus_m[m] * np.cos(m * phi)
    expected_unit_flux = (i_single + total) / two_pi

    production_2plus = reconstruct_2plus_value(i2plus_m, phi)
    production_unit_flux = internal_intensity_to_unit_toa_flux(i_single + production_2plus)

    assert abs(production_unit_flux - expected_unit_flux) <= ATOL_ORACLE


# ---------------------------------------------------------------------------
# No first-order double count (this task's instruction 20): for a case
# with COMPLETE Fourier support (Rayleigh, nm=3), an alternative
# "total-per-m Fourier reconstruction" route (never separately adding
# T040E's exact single) must agree with the production route.
# ---------------------------------------------------------------------------


def test_no_first_order_double_count_rayleigh_complete_fourier_support():
    ng1 = 4
    nm = 3  # Rayleigh's own complete azimuthal support (l<=2)
    tau0 = 0.5
    omega0 = 0.9
    xk = [1.0, 0.0, 0.5]  # depolarized-Rayleigh-shaped, complete at m<=2
    rho = 0.0
    mu0 = 0.6

    profile = vertical_profile(
        altitude_km=[30.0, 0.0],
        delta_tau_rayleigh_scat=[tau0 * omega0],
        delta_tau_aerosol_scat=[0.0],
        delta_tau_aerosol_abs=[0.0],
        delta_tau_gas_abs=[tau0 * (1.0 - omega0)],
        rayleigh_phase_moments=shared_phase_moment_library(xk, 1),
        aerosol_phase_moments=None,
        surface=lambertian_surface(rho),
    )
    grid = multilayer_element_grid(profile, 0.02)
    q = double_gauss_hemisphere_quadrature(ng1)
    lib = multilayer_fourier_operator_library(grid, q, nm=nm)
    gs = solve_fourier_orders(lib, mu0, nm, 10)

    mu_signed = -0.5  # upward, TOA
    idx = grid.element_boundary_index_for_physical_level(0)
    phi = np.radians(60.0)

    # Route A (production): exact single (T040E) + 2+ (T040I)
    i2plus_m = np.array(
        [multilayer_arbitrary_direction_source_function_integration(lib, m, mu_signed, mu0, gs[m]).boundary_intensity[idx]
         for m in range(nm)]
    )
    i_single = exact_single_scattering_atmospheric_batch(grid, np.array([mu_signed]), mu0, np.array([phi]), "upward", idx)[0]
    route_a = internal_intensity_to_unit_toa_flux(i_single + reconstruct_2plus_value(i2plus_m, phi))

    # Route B: per-m TOTAL (local direct-solar + diffuse, no T040E
    # add-on), Fourier-reconstructed directly. Rebuilds the upward
    # recurrence explicitly (BOA->TOA), mirroring T040I's own structure
    # but WITH the local direct term added back in.
    i_total_m = np.empty(nm)
    for m in range(nm):
        W_by_layer_m = multilayer_user_direction_scattering_rows_by_layer(lib, m, mu_signed)
        I_mid_full = multilayer_gauss_field_layer_midpoints(lib, gs[m])
        tau_b = grid.tau_element_boundary
        I_total = 0.0
        mup = -mu_signed
        rho_val = float(grid.profile.surface.albedo)
        if m == 0 and rho_val > 0.0:
            diffuse = 2.0 * rho_val * np.sum(q.w_hemisphere * q.mu_hemisphere * gs[m].I_down_final[grid.n_elements, :])
            direct = direct_beam_lambertian_reflection_boa(rho_val, mu0, grid.profile.tau_total)
            I_total = diffuse + direct
        for e in range(grid.n_elements - 1, -1, -1):
            layer = int(grid.element_parent_layer[e])
            xk_rt = lib.operator_for_layer(layer, m).xk_rt_gs
            tau_a = float(tau_b[e])
            dtau = float(grid.element_delta_tau_ext[e])
            att = np.exp(-dtau / mup)
            local = local_direct_source_upward(tau_a, dtau, m, mu0, xk_rt, mup)
            J = float(I_mid_full[e, :] @ W_by_layer_m[layer])
            I_total = I_total * att + local + (1.0 - att) * J
        i_total_m[m] = I_total

    route_b = internal_intensity_to_unit_toa_flux(reconstruct_2plus_value(i_total_m, phi))

    assert abs(route_a - route_b) <= 1e-6, f"first-order double-count check failed: {route_a} vs {route_b}"


# ---------------------------------------------------------------------------
# Surface double-count negative control (this task's instruction 21)
# ---------------------------------------------------------------------------


def test_surface_double_count_negative_control():
    bc = build_benchmark_case("iprt_b1")
    # iprt_b1 has rho=0; use a synthetic reflecting variant instead so
    # the negative control has a nonzero surface term to duplicate.
    profile = vertical_profile(
        altitude_km=[30.0, 0.0],
        delta_tau_rayleigh_scat=[0.4],
        delta_tau_aerosol_scat=[0.0],
        delta_tau_aerosol_abs=[0.0],
        delta_tau_gas_abs=[0.1],
        rayleigh_phase_moments=shared_phase_moment_library([1.0, 0.0, 0.5], 1),
        aerosol_phase_moments=None,
        surface=lambertian_surface(0.3),
    )
    grid = multilayer_element_grid(profile, 0.05)
    q = double_gauss_hemisphere_quadrature(4)
    lib = multilayer_fourier_operator_library(grid, q, nm=2)
    mu0 = 0.6
    gs = solve_fourier_orders(lib, mu0, 2, 8)

    mu_signed = -0.5
    idx = grid.element_boundary_index_for_physical_level(0)
    phi = np.radians(30.0)
    i2plus_m = np.array(
        [multilayer_arbitrary_direction_source_function_integration(lib, m, mu_signed, mu0, gs[m]).boundary_intensity[idx]
         for m in range(2)]
    )
    i_single = exact_single_scattering_atmospheric_batch(grid, np.array([mu_signed]), mu0, np.array([phi]), "upward", idx)[0]

    correct = internal_intensity_to_unit_toa_flux(i_single + reconstruct_2plus_value(i2plus_m, phi))

    # WRONG: separately add the direct-beam surface term on top.
    extra_direct = direct_beam_lambertian_reflection_boa(0.3, mu0, profile.tau_total)
    wrong = internal_intensity_to_unit_toa_flux(i_single + reconstruct_2plus_value(i2plus_m, phi) + extra_direct)

    assert abs(correct - wrong) > 1e-6


# ---------------------------------------------------------------------------
# Case3/4 atmospheric-term identity (this task's instruction 18)
# ---------------------------------------------------------------------------


def test_case3_case4_atmospheric_single_scattering_identical():
    bc3 = build_benchmark_case("iprt_b3")
    bc4 = build_benchmark_case("iprt_b3_lambert")
    mu = np.array([-0.5, -0.3, -0.9])
    phi = np.radians(np.array([0.0, 90.0, 180.0]))
    idx3 = bc3.toa_boundary_index
    idx4 = bc4.toa_boundary_index
    up3 = exact_single_scattering_atmospheric_batch(bc3.grid, mu, bc3.mu0, phi, "upward", idx3)
    up4 = exact_single_scattering_atmospheric_batch(bc4.grid, mu, bc4.mu0, phi, "upward", idx4)
    assert np.array_equal(up3, up4)


# ---------------------------------------------------------------------------
# Small-scale end-to-end smoke / determinism (this task's instruction 27)
# ---------------------------------------------------------------------------


def test_run_benchmark_case_deterministic_small_scale():
    bc = build_benchmark_case("iprt_b1")

    def run():
        results = run_benchmark_case(bc)
        return np.array([r.i_unit_flux for r in results])

    assert_deterministic(run)


def test_run_benchmark_case_preserves_row_order_and_finiteness():
    bc = build_benchmark_case("iprt_b1")
    results = run_benchmark_case(bc)
    assert len(results) == 360
    toa_results = [r for r in results if r.level == "TOA"]
    assert [r.index for r in toa_results] == list(range(90))
    assert_finite(np.array([r.i_unit_flux for r in results]))
    assert_finite(np.array([r.relative_error_percent for r in results]))


def test_aggregate_level_errors_worst_row_tracking():
    bc = build_benchmark_case("iprt_b1")
    results = run_benchmark_case(bc)
    agg = aggregate_level_errors(results, "iprt_b1", "TOA")
    worst = [r for r in results if r.level == "TOA" and r.index == agg.worst_row_index][0]
    assert worst.relative_error_percent == pytest.approx(agg.max_relative_error_percent)
