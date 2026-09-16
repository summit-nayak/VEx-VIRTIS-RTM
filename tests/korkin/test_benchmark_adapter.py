"""T030N adapter tests: reference-table parsing, the final-reconstruction
bookkeeping formula, structural double-counting guards, and small/
moderate-scale internal-consistency checks. The OFFICIAL full 80-row,
two-case benchmark comparison against the frozen tolerances lives in
`experiments/scripts/run_t030n_final_benchmark_comparison.py` (this
task's own instruction 18's dedicated run artifact) -- this file
validates the ADAPTER's own correctness, not the final pass/fail claim.
"""

from __future__ import annotations

import json
from pathlib import Path

import numpy as np
import pytest

from venus_rt.rt.korkin_single_layer.benchmark_adapter import (
    ReferenceRow,
    aggregate_hemisphere_errors,
    exact_single_scattering_full,
    i2plus_components_by_mu,
    parse_reference_table,
    reconstruct_2plus,
    reconstruct_intensity,
    relative_error_percent,
    run_benchmark_case,
    solve_fourier_orders,
)
from venus_rt.rt.korkin_single_layer.fourier_single_scattering import (
    atmosphere_single_scattering_fourier_downward,
    atmosphere_single_scattering_fourier_upward,
)
from venus_rt.rt.korkin_single_layer.gauss_seidel_iteration import gauss_seidel_fourier_order
from venus_rt.rt.korkin_single_layer.optical_depth_grid import element_layer_grid
from venus_rt.rt.korkin_single_layer.phase_moment_scaling import apply_single_scattering_albedo_scaling
from venus_rt.rt.korkin_single_layer.quadrature import double_gauss_hemisphere_quadrature
from venus_rt.rt.korkin_single_layer.source_function_integration import (
    arbitrary_direction_source_function_integration,
)
from venus_rt.validation import assert_deterministic, assert_finite

REPO_ROOT = Path(__file__).resolve().parents[2]
BENCHMARK_CONFIG_PATH = REPO_ROOT / "experiments" / "configs" / "t030_korkin_single_layer_benchmark.yaml"
REFERENCE_TABLE_PATH = REPO_ROOT / "data" / "benchmark" / "korkin_gsit" / "test_gsit_Rayleigh_Aerosol_srf.txt"
_BENCHMARK_CONFIG = json.loads(BENCHMARK_CONFIG_PATH.read_text())

EXPECTED_SHA256 = "e3fe4f75178369fe0e9634047411de6750f7138cd9e38590178d5d0aff6ff47d"

XK_RAYLEIGH = _BENCHMARK_CONFIG["case_A_rayleigh"]["phase_function_moments_xk"]
XK_AEROSOL = _BENCHMARK_CONFIG["case_B_aerosol_lambertian_surface"]["phase_function_moments_xk"]
OMEGA0 = _BENCHMARK_CONFIG["common_parameters"]["single_scattering_albedo"]
NG1 = _BENCHMARK_CONFIG["common_parameters"]["gauss_nodes_per_hemisphere"]
NLR = _BENCHMARK_CONFIG["common_parameters"]["n_element_layers"]
TAU0 = _BENCHMARK_CONFIG["common_parameters"]["total_optical_depth_tau0"]
SZA = _BENCHMARK_CONFIG["common_parameters"]["solar_zenith_angle_deg"]
MU0 = float(np.cos(np.radians(SZA)))
RHO_RAYLEIGH = _BENCHMARK_CONFIG["case_A_rayleigh"]["surface_albedo"]
RHO_AEROSOL = _BENCHMARK_CONFIG["case_B_aerosol_lambertian_surface"]["surface_albedo"]
NIT = _BENCHMARK_CONFIG["common_parameters"]["gauss_seidel_iterations"]
NM_RAYLEIGH = _BENCHMARK_CONFIG["case_A_rayleigh"]["n_fourier_moments"]
NM_AEROSOL = _BENCHMARK_CONFIG["case_B_aerosol_lambertian_surface"]["n_fourier_moments"]


# ---------------------------------------------------------------------------
# Reference-table integrity and parsing (this task's instructions 1/2)
# ---------------------------------------------------------------------------


def test_reference_table_sha256_unchanged():
    import hashlib

    digest = hashlib.sha256(REFERENCE_TABLE_PATH.read_bytes()).hexdigest()
    assert digest == EXPECTED_SHA256, "frozen reference table has changed -- STOP, do not proceed"


def test_parse_reference_table_structure():
    rows = parse_reference_table(REFERENCE_TABLE_PATH)
    assert len(rows) == 80
    assert all(np.isfinite(r.rayleigh_ref) and np.isfinite(r.aerosol_ref) for r in rows)
    assert all(r.rayleigh_ref > 0.0 and r.aerosol_ref > 0.0 for r in rows)
    assert all(r.sza_deg == 45.0 for r in rows)
    assert {r.aza_deg for r in rows} == {0.0, 45.0, 90.0, 135.0, 180.0}

    toa_rows = [r for r in rows if r.hemisphere == "TOA"]
    boa_rows = [r for r in rows if r.hemisphere == "BOA"]
    assert len(toa_rows) == 40
    assert len(boa_rows) == 40
    assert all(r.mu < 0.0 for r in toa_rows)
    assert all(r.mu > 0.0 for r in boa_rows)

    expected_magnitudes = {0.2, 0.3, 0.4, 0.5, 0.6, 0.7, 0.8, 0.9}
    assert {round(abs(r.mu), 12) for r in toa_rows} == expected_magnitudes
    assert {round(abs(r.mu), 12) for r in boa_rows} == expected_magnitudes


def test_parse_reference_table_row_order_preserved():
    rows = parse_reference_table(REFERENCE_TABLE_PATH)
    assert [r.index for r in rows] == list(range(80))
    # First row of the file: SZA=45 AZA=0 mu=-0.2.
    assert rows[0].aza_deg == 0.0
    assert rows[0].mu == pytest.approx(-0.2)
    # Last row of the file: SZA=45 AZA=180 mu=0.9.
    assert rows[-1].aza_deg == 180.0
    assert rows[-1].mu == pytest.approx(0.9)


def test_parse_reference_table_rejects_wrong_row_count(tmp_path):
    bad = tmp_path / "bad.txt"
    bad.write_text("# SZA AZA mu Rayleigh Aerosol+Surface\n45 0 -0.2 0.1 0.2\n")
    with pytest.raises(ValueError):
        parse_reference_table(bad)


def test_parse_reference_table_rejects_non_positive_reference(tmp_path):
    lines = ["# SZA AZA mu Rayleigh Aerosol+Surface"]
    azas = [0, 45, 90, 135, 180]
    mags = [0.2, 0.3, 0.4, 0.5, 0.6, 0.7, 0.8, 0.9]
    for aza in azas:
        for mag in mags:
            lines.append(f"45 {aza} {-mag} 0.1 0.2")
    for aza in azas:
        for mag in mags:
            lines.append(f"45 {aza} {mag} 0.1 0.2")
    lines[1] = "45 0 -0.2 0.0 0.2"  # zero reference intensity, should be rejected
    bad = tmp_path / "bad_zero.txt"
    bad.write_text("\n".join(lines) + "\n")
    with pytest.raises(ValueError):
        parse_reference_table(bad)


# ---------------------------------------------------------------------------
# Final-reconstruction bookkeeping (this task's instructions 6/7/12)
# ---------------------------------------------------------------------------


def test_reconstruct_2plus_m0_only():
    """A single-component array degenerates to the bare m=0 value,
    with no factor of 2 applied (m=0 is never inside the m>=1 loop)."""
    assert reconstruct_2plus(np.array([0.37]), phi=1.234) == pytest.approx(0.37)


def test_reconstruct_2plus_factor_2_applied_exactly_once():
    i2plus_m = np.array([0.1, 0.05, 0.02])
    phi = 0.7
    expected = 0.1 + 2.0 * 0.05 * np.cos(1 * phi) + 2.0 * 0.02 * np.cos(2 * phi)
    assert reconstruct_2plus(i2plus_m, phi) == pytest.approx(expected, abs=1e-15)


def test_reconstruct_2plus_negative_control_missing_factor_2():
    i2plus_m = np.array([0.1, 0.05, 0.02])
    phi = 0.7
    correct = reconstruct_2plus(i2plus_m, phi)
    missing_factor = i2plus_m[0] + i2plus_m[1] * np.cos(phi) + i2plus_m[2] * np.cos(2 * phi)
    assert abs(correct - missing_factor) > 1e-8


def test_reconstruct_2plus_negative_control_double_factor_2():
    i2plus_m = np.array([0.1, 0.05, 0.02])
    phi = 0.7
    correct = reconstruct_2plus(i2plus_m, phi)
    doubled = i2plus_m[0] + 4.0 * i2plus_m[1] * np.cos(phi) + 4.0 * i2plus_m[2] * np.cos(2 * phi)
    assert abs(correct - doubled) > 1e-8


def test_reconstruct_intensity_bookkeeping_identity():
    """I_sim - I_2plus == I_single exactly, by construction (this
    task's instruction 12's "exact single scattering added exactly
    once" / "Fourier 2+ m=0 added once" checks)."""
    xk_rt = apply_single_scattering_albedo_scaling(XK_RAYLEIGH, OMEGA0)
    i2plus_m = np.array([0.02, 0.01, 0.005])
    i_single, i_2plus, i_sim = reconstruct_intensity(0.4, 0.5, MU0, TAU0, xk_rt, i2plus_m)
    assert i_sim - i_2plus == pytest.approx(i_single, abs=0.0) or (i_sim - i_2plus) == i_single


def test_adapter_module_does_not_import_surface_or_scaling_functions():
    """Structural guard against two of this task's instruction-12 bug
    classes: 'no surface term added twice' (the adapter must not call
    T030J's direct-beam Lambertian reflection itself -- it is already
    inside T030M's own BOA boundary) and 'no omega0 double scaling'
    (the adapter must not call T030G's albedo-scaling function itself
    -- xk_rt is built exactly once, upstream, by the caller).

    Uses an AST walk over `Import`/`ImportFrom`/`Call` nodes only --
    NOT a raw substring search over the whole file -- because the
    module's own docstring legitimately *names* both functions in
    prose (explaining why they are NOT called here); a naive substring
    search over the full source (docstrings included) would
    false-positive on documentation, exactly the same class of defect
    already found and fixed once in T030M/D030."""
    import ast

    import venus_rt.rt.korkin_single_layer.benchmark_adapter as mod

    src = Path(mod.__file__).read_text()
    tree = ast.parse(src)

    forbidden = {"direct_beam_lambertian_reflection_boa", "apply_single_scattering_albedo_scaling"}
    imported_names = set()
    called_names = set()
    for node in ast.walk(tree):
        if isinstance(node, (ast.ImportFrom, ast.Import)):
            for alias in node.names:
                imported_names.add(alias.asname or alias.name)
        elif isinstance(node, ast.Call):
            func = node.func
            if isinstance(func, ast.Name):
                called_names.add(func.id)
            elif isinstance(func, ast.Attribute):
                called_names.add(func.attr)

    assert not (forbidden & imported_names), f"found forbidden import(s): {forbidden & imported_names!r}"
    assert not (forbidden & called_names), f"found forbidden call(s): {forbidden & called_names!r}"


def test_exact_single_scattering_full_uses_full_phase_function_not_fourier():
    """`exact_single_scattering_full` must dispatch to T030H's exact
    closed forms (full phase function), never to a Fourier-moment
    function (this task's instruction 5's "do NOT reconstruct
    first-order scattering from truncated Fourier components")."""
    import venus_rt.rt.korkin_single_layer.benchmark_adapter as mod

    src = Path(mod.__file__).read_text()
    assert "phase_fourier_moment" not in src
    assert "atmosphere_single_scattering_fourier" not in src


def test_exact_single_scattering_full_rejects_mu_zero():
    xk_rt = apply_single_scattering_albedo_scaling(XK_RAYLEIGH, OMEGA0)
    with pytest.raises(ValueError):
        exact_single_scattering_full(0.0, MU0, 0.5, TAU0, xk_rt)


def test_relative_error_percent_formula():
    assert relative_error_percent(1.05, 1.0) == pytest.approx(5.0)
    assert relative_error_percent(1.0, 1.0) == 0.0


# ---------------------------------------------------------------------------
# Fresh-state-per-Fourier-order (this task's instruction 4)
# ---------------------------------------------------------------------------


def test_solve_fourier_orders_matches_direct_calls():
    q = double_gauss_hemisphere_quadrature(3)
    grid = element_layer_grid(0.6, 10)
    xk_rt = apply_single_scattering_albedo_scaling([1.0, 0.3, 0.1, 0.05], 0.99999999)
    rho = 0.3
    nm = 4

    results = solve_fourier_orders(q, grid, MU0, xk_rt, rho, nm, 8)
    assert set(results.keys()) == set(range(nm))
    for m in range(nm):
        direct = gauss_seidel_fourier_order(q, grid, m, MU0, xk_rt, rho, 8)
        assert np.array_equal(results[m].I_down_final, direct.I_down_final)
        assert np.array_equal(results[m].I_up_final, direct.I_up_final)


def test_i2plus_components_by_mu_matches_direct_t030m_calls():
    q = double_gauss_hemisphere_quadrature(3)
    grid = element_layer_grid(0.6, 10)
    xk_rt = apply_single_scattering_albedo_scaling([1.0, 0.3, 0.1, 0.05], 0.99999999)
    rho = 0.3
    nm = 3
    gs_results = solve_fourier_orders(q, grid, MU0, xk_rt, rho, nm, 8)

    mu_values = [-0.42, 0.42, -0.73, 0.15]
    out = i2plus_components_by_mu(q, grid, MU0, xk_rt, rho, gs_results, mu_values)
    assert set(out.keys()) == set(mu_values)
    for mu in mu_values:
        for m in range(nm):
            direct = arbitrary_direction_source_function_integration(q, grid, m, mu, MU0, xk_rt, rho, gs_results[m])
            assert out[mu][m] == pytest.approx(direct.I_2plus_boundary, abs=0.0) or out[mu][m] == direct.I_2plus_boundary


# ---------------------------------------------------------------------------
# Moderate-scale end-to-end run (adapter correctness, NOT the official
# benchmark-scale gate evaluation -- that lives in the dedicated script)
# ---------------------------------------------------------------------------


def test_run_benchmark_case_small_scale_finite_deterministic():
    rows = parse_reference_table(REFERENCE_TABLE_PATH)[:8]  # a small, representative slice
    q = double_gauss_hemisphere_quadrature(4)
    grid = element_layer_grid(TAU0, 20)  # smaller nlr than the frozen 100, adapter-correctness only
    xk_rt = apply_single_scattering_albedo_scaling(XK_RAYLEIGH, OMEGA0)

    def run():
        results = run_benchmark_case("rayleigh", rows, "rayleigh_ref", q, grid, MU0, xk_rt, RHO_RAYLEIGH, NM_RAYLEIGH, 6)
        return np.array([r.i_sim for r in results])

    out1 = run()
    assert_finite(out1)
    assert_deterministic(run)


def test_run_benchmark_case_preserves_row_order_and_indices():
    rows = parse_reference_table(REFERENCE_TABLE_PATH)[:5]
    q = double_gauss_hemisphere_quadrature(2)
    grid = element_layer_grid(TAU0, 10)
    xk_rt = apply_single_scattering_albedo_scaling(XK_RAYLEIGH, OMEGA0)
    results = run_benchmark_case("rayleigh", rows, "rayleigh_ref", q, grid, MU0, xk_rt, RHO_RAYLEIGH, NM_RAYLEIGH, 5)
    assert [r.index for r in results] == [row.index for row in rows]
    assert [r.aza_deg for r in results] == [row.aza_deg for row in rows]
    assert [r.mu for r in results] == [row.mu for row in rows]


def test_aggregate_hemisphere_errors_worst_row_tracking():
    rows = parse_reference_table(REFERENCE_TABLE_PATH)
    toa_rows = [r for r in rows if r.hemisphere == "TOA"][:4]
    boa_rows = [r for r in rows if r.hemisphere == "BOA"][:4]
    q = double_gauss_hemisphere_quadrature(2)
    grid = element_layer_grid(TAU0, 10)
    xk_rt = apply_single_scattering_albedo_scaling(XK_RAYLEIGH, OMEGA0)
    results = run_benchmark_case(
        "rayleigh", toa_rows + boa_rows, "rayleigh_ref", q, grid, MU0, xk_rt, RHO_RAYLEIGH, NM_RAYLEIGH, 5
    )
    agg_toa = aggregate_hemisphere_errors(results, "rayleigh", "TOA")
    agg_boa = aggregate_hemisphere_errors(results, "rayleigh", "BOA")
    assert agg_toa.count == 4
    assert agg_boa.count == 4
    manual_toa_errors = [r.relative_error_percent for r in results if r.hemisphere == "TOA"]
    assert agg_toa.max_relative_error_percent == pytest.approx(max(manual_toa_errors))
    assert agg_toa.mean_relative_error_percent == pytest.approx(sum(manual_toa_errors) / len(manual_toa_errors))


# ---------------------------------------------------------------------------
# Internal consistency cross-check for Rayleigh (this task's instruction 13,
# diagnostic only -- NOT used in final assembly, which always uses the
# exact full single-scattering closed form).
# ---------------------------------------------------------------------------


def test_rayleigh_complete_fourier_reconstruction_matches_exact_full():
    """Rayleigh's phase function is degree-2 exact with nm=3 (m=0..2),
    so a COMPLETE per-order Fourier reconstruction of first-order
    scattering must match T030H's exact full closed form to
    floating-point precision -- diagnostic only (this task's
    instruction 13); final assembly always uses the exact full form
    regardless of this outcome."""
    xk_rt = apply_single_scattering_albedo_scaling(XK_RAYLEIGH, OMEGA0)
    nm = NM_RAYLEIGH  # 3 = K+1, complete for Rayleigh (T030K/D024)

    for mu, phi in [(-0.5, 0.0), (-0.3, np.pi / 2), (0.7, np.pi), (0.4, np.pi / 4)]:
        if mu < 0:
            exact = exact_single_scattering_full(mu, MU0, phi, TAU0, xk_rt)
            components = np.array(
                [atmosphere_single_scattering_fourier_upward(mu, MU0, m, 0.0, TAU0, xk_rt) for m in range(nm)]
            )
        else:
            exact = exact_single_scattering_full(mu, MU0, phi, TAU0, xk_rt)
            components = np.array(
                [atmosphere_single_scattering_fourier_downward(mu, MU0, m, TAU0, xk_rt) for m in range(nm)]
            )
        reconstructed = reconstruct_2plus(components, phi)
        assert reconstructed == pytest.approx(exact, abs=1e-11), (
            f"complete Fourier first-order reconstruction mismatch at mu={mu}, phi={phi}: "
            f"reconstructed={reconstructed}, exact={exact}"
        )
