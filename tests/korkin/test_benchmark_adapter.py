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
import math
from pathlib import Path

import numpy as np
import pytest

from venus_rt.rt.korkin_single_layer.benchmark_adapter import (
    BENCHMARK_UNIT_FLUX_CONVERSION_FACTOR,
    ReferenceRow,
    aggregate_hemisphere_errors,
    exact_single_scattering_full,
    i2plus_components_by_mu,
    internal_intensity_to_unit_toa_flux,
    official_two_decimal_format,
    parse_reference_table,
    reconstruct_2plus,
    reconstruct_intensity,
    relative_error_percent,
    relative_error_percent_official_form,
    reproduces_reported_two_decimal_statistic,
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
    """I_internal - I_2plus == I_single exactly, by construction (this
    task's instruction 12's "exact single scattering added exactly
    once" / "Fourier 2+ m=0 added once" checks); I_unit_flux ==
    I_internal * BENCHMARK_UNIT_FLUX_CONVERSION_FACTOR exactly (D032/B007's
    resolution -- the benchmark-output conversion applied exactly once,
    after assembly)."""
    xk_rt = apply_single_scattering_albedo_scaling(XK_RAYLEIGH, OMEGA0)
    i2plus_m = np.array([0.02, 0.01, 0.005])
    i_single, i_2plus, i_internal, i_unit_flux = reconstruct_intensity(0.4, 0.5, MU0, TAU0, xk_rt, i2plus_m)
    assert (i_internal - i_2plus) == i_single
    assert i_unit_flux == i_internal * BENCHMARK_UNIT_FLUX_CONVERSION_FACTOR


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
        return np.array([r.i_unit_flux for r in results])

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


# ---------------------------------------------------------------------------
# Benchmark-output normalization (D032, resolving Blocker B007) -- this
# task's own instruction 6's required hard regression tests.
# ---------------------------------------------------------------------------


def test_conversion_factor_is_exactly_one_over_two_pi():
    """This task's instruction 6a: the conversion factor is exactly
    `1/(2*pi)`, derived FROM `TOA_INCIDENT_FLUX_I0` (not a bare
    literal) -- both must agree bit-for-bit."""
    assert BENCHMARK_UNIT_FLUX_CONVERSION_FACTOR == 1.0 / (2.0 * math.pi)
    assert internal_intensity_to_unit_toa_flux(1.0) == pytest.approx(0.5 / math.pi, abs=0.0) or (
        internal_intensity_to_unit_toa_flux(1.0) == 1.0 / (2.0 * math.pi)
    )


def test_internal_solver_values_unchanged_by_normalization_correction():
    """This task's instruction 6b: `i_single`/`i_2plus`/`i_internal`
    (T030H/T030M's own internal-units outputs) must be bit-identical to
    directly-called T030H/T030M primitives -- D032 introduces a NEW,
    separate output quantity (`i_unit_flux`); it does not alter any
    existing internal computation."""
    xk_rt = apply_single_scattering_albedo_scaling([1.0, 0.3, 0.1, 0.05], 0.99999999)
    mu, phi = -0.5, 0.6
    i2plus_m = np.array([0.03, 0.015, 0.007])

    i_single, i_2plus, i_internal, i_unit_flux = reconstruct_intensity(mu, phi, MU0, TAU0, xk_rt, i2plus_m)

    direct_single = exact_single_scattering_full(mu, MU0, phi, TAU0, xk_rt)
    direct_2plus = reconstruct_2plus(i2plus_m, phi)
    assert i_single == direct_single
    assert i_2plus == direct_2plus
    assert i_internal == direct_single + direct_2plus
    # The new quantity is genuinely different from the internal one for
    # any nonzero intensity (never accidentally aliased).
    assert i_unit_flux != i_internal


def test_benchmark_adapter_applies_conversion_exactly_once():
    """This task's instruction 6c: the conversion is applied exactly
    once inside `reconstruct_intensity`/`run_benchmark_case` -- verified
    both numerically (single multiplication by the factor) and
    structurally (the conversion function is called exactly once per
    row inside `reconstruct_intensity`)."""
    import ast

    import venus_rt.rt.korkin_single_layer.benchmark_adapter as mod

    xk_rt = apply_single_scattering_albedo_scaling(XK_RAYLEIGH, OMEGA0)
    i2plus_m = np.array([0.02, 0.01, 0.005])
    _, _, i_internal, i_unit_flux = reconstruct_intensity(0.4, 0.5, MU0, TAU0, xk_rt, i2plus_m)
    assert i_unit_flux == i_internal * BENCHMARK_UNIT_FLUX_CONVERSION_FACTOR

    tree = ast.parse(Path(mod.__file__).read_text())
    reconstruct_fn = next(
        node for node in ast.walk(tree) if isinstance(node, ast.FunctionDef) and node.name == "reconstruct_intensity"
    )
    call_count = sum(
        1
        for node in ast.walk(reconstruct_fn)
        if isinstance(node, ast.Call)
        and (
            (isinstance(node.func, ast.Name) and node.func.id == "internal_intensity_to_unit_toa_flux")
            or (isinstance(node.func, ast.Attribute) and node.func.attr == "internal_intensity_to_unit_toa_flux")
        )
    )
    assert call_count == 1, f"expected exactly one conversion call inside reconstruct_intensity, found {call_count}"


def test_omitting_conversion_recreates_2pi_mismatch():
    """This task's instruction 6d: skipping the benchmark-output
    conversion (comparing `i_internal` directly against the reference,
    as the original, now-superseded T030N/D031 adapter did) reproduces
    the documented `~2*pi` relative-error signature; applying the
    correct conversion removes it, for a representative small-scale
    case."""
    ng1, nlr, m_count, rho, tau0 = 2, 5, 1, 0.0, 0.6
    q = double_gauss_hemisphere_quadrature(ng1)
    grid = element_layer_grid(tau0, nlr)
    xk_rt = apply_single_scattering_albedo_scaling(XK_RAYLEIGH, OMEGA0)
    mu, phi = 0.5, 0.3

    gs_results = solve_fourier_orders(q, grid, MU0, xk_rt, rho, NM_RAYLEIGH, 8)
    i2plus_m = i2plus_components_by_mu(q, grid, MU0, xk_rt, rho, gs_results, [mu])[mu]
    i_single, i_2plus, i_internal, i_unit_flux = reconstruct_intensity(mu, phi, MU0, tau0, xk_rt, i2plus_m)

    # A plausible reference value of the same order of magnitude as the
    # real Rayleigh benchmark column (not the frozen table itself --
    # this is a small, non-benchmark-scale grid, used only to
    # demonstrate the qualitative signature).
    plausible_ref = i_unit_flux * (1.0 + 1e-4)  # i.e. i_unit_flux is an excellent match to this synthetic "ref"

    err_with_conversion = relative_error_percent(i_unit_flux, plausible_ref)
    err_without_conversion = relative_error_percent(i_internal, plausible_ref)  # the D031-era bug, reproduced

    assert err_with_conversion < 0.02  # matches the correct, converted quantity closely
    assert err_without_conversion > 500.0  # reproduces the ~528%-class mismatch when the conversion is omitted
    ratio = i_internal / i_unit_flux
    assert ratio == pytest.approx(2.0 * math.pi, rel=1e-12)


def test_applying_conversion_twice_is_detected():
    """This task's instruction 6e: a double application of the
    conversion factor must be detectably different from the correct,
    single application."""
    i_internal = 3.7
    correct = internal_intensity_to_unit_toa_flux(i_internal)
    doubled = internal_intensity_to_unit_toa_flux(internal_intensity_to_unit_toa_flux(i_internal))
    assert not np.isclose(correct, doubled, atol=1e-12)
    assert doubled == pytest.approx(correct * BENCHMARK_UNIT_FLUX_CONVERSION_FACTOR)


def test_rayleigh_and_aerosol_use_the_same_final_conversion():
    """This task's instruction 6f: both cases must use the identical
    shared conversion constant/function -- no case-specific factor."""
    i_internal = 5.0
    # No case parameter exists on internal_intensity_to_unit_toa_flux at
    # all -- the same call, with the same constant, applies to both
    # cases' rows inside run_benchmark_case (verified structurally: the
    # function signature takes only the intensity itself).
    import inspect

    sig = inspect.signature(internal_intensity_to_unit_toa_flux)
    assert list(sig.parameters.keys()) == ["i_internal"]
    assert internal_intensity_to_unit_toa_flux(i_internal) == i_internal * BENCHMARK_UNIT_FLUX_CONVERSION_FACTOR


def test_surface_and_atmospheric_terms_converted_together_after_assembly():
    """This task's instruction 6g: the conversion must be applied to
    the ALREADY-SUMMED `i_internal` (which already contains any surface
    contribution via T030M's own `I_2plus^0` bookkeeping, T030M/D030),
    never to `i_single`/`i_2plus` separately before their sum -- checked
    both numerically (converting the pieces separately then summing
    gives the same numeric answer here, by linearity, but the CODE must
    still perform sum-then-convert) and structurally (the AST body of
    `reconstruct_intensity` calls the conversion function only once, on
    a name bound to the sum, confirmed by the single-call-count test
    above; here we additionally confirm the call's own argument is the
    sum expression by source inspection)."""
    import ast

    import venus_rt.rt.korkin_single_layer.benchmark_adapter as mod

    src = Path(mod.__file__).read_text()
    tree = ast.parse(src)
    reconstruct_fn = next(
        node for node in ast.walk(tree) if isinstance(node, ast.FunctionDef) and node.name == "reconstruct_intensity"
    )
    call_node = next(
        node
        for node in ast.walk(reconstruct_fn)
        if isinstance(node, ast.Call)
        and (
            (isinstance(node.func, ast.Name) and node.func.id == "internal_intensity_to_unit_toa_flux")
            or (isinstance(node.func, ast.Attribute) and node.func.attr == "internal_intensity_to_unit_toa_flux")
        )
    )
    assert len(call_node.args) == 1
    arg_name = call_node.args[0].id if isinstance(call_node.args[0], ast.Name) else None
    assert arg_name == "i_internal", (
        f"conversion must be called on the already-assembled sum 'i_internal', found argument {arg_name!r}"
    )

    # Numeric cross-check: rho>0, m=0 case where i_2plus legitimately
    # carries the surface term (T030M/D030) -- sum-then-convert equals
    # convert-then-sum here (linearity), confirming no sign/scale error
    # was introduced by choosing the sum-then-convert order.
    i_single = 0.4
    i_2plus_with_surface = 0.15  # stand-in for a T030M I_2plus^0 that includes a surface contribution
    i_internal = i_single + i_2plus_with_surface
    sum_then_convert = internal_intensity_to_unit_toa_flux(i_internal)
    convert_then_sum = internal_intensity_to_unit_toa_flux(i_single) + internal_intensity_to_unit_toa_flux(i_2plus_with_surface)
    assert sum_then_convert == pytest.approx(convert_then_sum, abs=1e-15)


# ---------------------------------------------------------------------------
# D034 (resolving/refining B008): reporting-precision semantics of the
# source's own "0.02"/"0.10"/"0.07"/"0.12"/"0.06"-type numbers -- these
# are the official korkins/gsit.py driver's own "%.2f"-formatted
# reported emax/eavr statistics, not exact upper-bound thresholds.
# ---------------------------------------------------------------------------


def test_official_two_decimal_format_matches_python_percent_formatting():
    """This task's instruction 2/12: `official_two_decimal_format` must
    be EXACTLY Python's `"%.2f" % value`, including at rounding
    boundaries, not a hand-rolled/mental rounding."""
    cases = [
        0.02066063600254261, 0.01817170181994249, 0.021496528732263105, 0.019149773532616113,
        0.09754805991647998, 0.06160321462070323, 0.120620156350648, 0.05773188353131409,
        0.0, 0.004999, 0.005, 0.015, 0.025, 1.0, 0.999999,
    ]
    for v in cases:
        assert official_two_decimal_format(v) == "%.2f" % v


def test_reproduces_reported_two_decimal_statistic():
    """Direct equality of the formatted string against the source's
    own reported value -- not a numeric `<=` gate."""
    assert reproduces_reported_two_decimal_statistic(0.02066063600254261, "0.02")
    assert reproduces_reported_two_decimal_statistic(0.019149773532616113, "0.02")
    assert not reproduces_reported_two_decimal_statistic(0.06160321462070323, "0.07")
    assert reproduces_reported_two_decimal_statistic(0.120620156350648, "0.12")


def test_official_error_formula_equivalent_to_project_metric_for_positive_reference():
    """This task's instruction 4: `relative_error_percent(sim,ref) ==
    relative_error_percent_official_form(sim,ref)` whenever `ref>0`
    (algebraically: `abs(sim-ref)/ref*100 == abs(100*(sim/ref-1))`) --
    checked both algebraically-derived synthetic cases and using the
    real, frozen benchmark's own row values (all references confirmed
    positive, T030B/D012)."""
    synthetic_cases = [
        (1.0, 1.0), (0.5, 1.0), (1.5, 1.0), (0.0733228, 0.0730), (0.0549971, 0.0549308),
        (1e-3, 5e-2), (100.0, 0.046025),
    ]
    for sim, ref in synthetic_cases:
        assert ref > 0.0
        a = relative_error_percent(sim, ref)
        b = relative_error_percent_official_form(sim, ref)
        assert a == pytest.approx(b, rel=1e-12, abs=1e-15)

    # Real frozen benchmark data: use the archived reference table's
    # own (always-positive, T030B/D012) values as the "ref" side,
    # against arbitrary "sim" perturbations, confirming equivalence
    # holds at benchmark scale, not merely for hand-picked numbers.
    repo_root = Path(__file__).resolve().parents[2]
    rows = parse_reference_table(
        repo_root / "data" / "benchmark" / "korkin_gsit" / "test_gsit_Rayleigh_Aerosol_srf.txt"
    )
    for row in rows[:10]:
        for ref in (row.rayleigh_ref, row.aerosol_ref):
            assert ref > 0.0
            for sim in (ref * 0.999, ref * 1.0005, ref * 1.5, 0.0):
                a = relative_error_percent(sim, ref)
                b = relative_error_percent_official_form(sim, ref)
                assert a == pytest.approx(b, rel=1e-10, abs=1e-12)


def test_d032_corrected_t030n_result_reproduces_seven_of_eight_reported_statistics():
    """Regression/documentation test for D034's own finding (this
    task's instruction 3): applying `official_two_decimal_format` to
    the D032-corrected T030N aggregate metrics reproduces 7 of the 8
    source-reported two-decimal statistics exactly; Aerosol TOA mean
    does NOT (`0.06` vs the source's reported `0.07`) -- a genuine,
    small, non-boundary-rounding-artifact mismatch (`0.0616...` is not
    close to the `0.065` rounding boundary). This test hard-codes the
    already-computed, already-published (DECISIONS.md D032) aggregate
    values -- it does not re-run the benchmark -- so a future change to
    the solver that alters this specific finding will be caught here."""
    observed = {
        ("rayleigh", "toa_max"): 0.02066063600254261,
        ("rayleigh", "toa_mean"): 0.01817170181994249,
        ("rayleigh", "boa_max"): 0.021496528732263105,
        ("rayleigh", "boa_mean"): 0.019149773532616113,
        ("aerosol", "toa_max"): 0.09754805991647998,
        ("aerosol", "toa_mean"): 0.06160321462070323,
        ("aerosol", "boa_max"): 0.120620156350648,
        ("aerosol", "boa_mean"): 0.05773188353131409,
    }
    reported = {
        ("rayleigh", "toa_max"): "0.02",
        ("rayleigh", "toa_mean"): "0.02",
        ("rayleigh", "boa_max"): "0.02",
        ("rayleigh", "boa_mean"): "0.02",
        ("aerosol", "toa_max"): "0.10",
        ("aerosol", "toa_mean"): "0.07",
        ("aerosol", "boa_max"): "0.12",
        ("aerosol", "boa_mean"): "0.06",
    }
    matches = {k: reproduces_reported_two_decimal_statistic(v, reported[k]) for k, v in observed.items()}
    n_match = sum(matches.values())
    assert n_match == 7, f"expected exactly 7 of 8 metrics to match under the corrected criterion, got {n_match}: {matches}"
    assert matches[("aerosol", "toa_mean")] is False
    for k, m in matches.items():
        if k != ("aerosol", "toa_mean"):
            assert m is True, f"unexpected mismatch at {k}"
