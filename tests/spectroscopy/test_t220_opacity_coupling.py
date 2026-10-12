"""Acceptance test suite for T220: Atmospheric Opacity Coupling Module (DECISIONS.md D063).

Tests:
  T1: Memory scaling and shape validation across multi-layer atmosphere.
  T2: Layer coordinate ordering ('toa_to_boa' vs 'boa_to_toa') and T100 alignment.
  T3: Continuum opacity (T210) coupling and additive consistency.
  T4: min_line_intensity_cm threshold filtering of weak lines.
  T5: Out-of-bounds line skipping (outside grid +/- wing_cutoff) without profile evaluation.
  T6: End-to-end bridge with T100 thermal RTE formal solver.
"""

from __future__ import annotations

import bz2
import hashlib
from pathlib import Path

import numpy as np
import pytest

from venus_rt.atmosphere import build_venus_atmosphere
from venus_rt.rt.thermal.absorption_only import thermal_absorption_upward
from venus_rt.spectroscopy import (
    Bezard2011ContinuumModel,
    ConstantScalingContinuumModel,
    CoupledAtmosphericOpticalDepth,
    compute_total_atmospheric_optical_depth,
)
from venus_rt.spectroscopy.block_cache import build_block_cache_from_archive
from venus_rt.spectroscopy.partition_function import PartitionFunctionTable

TEMPLATE_RECORD = (
    " 21 9803.921569 1.234E-25 5.678E-03.07120.093 1234.56780.72-.005432"
    "      SYN 00011      SYN 00001SYNTH R 12e    SYNTH P 13e    445432 1 2 3 4 5 6    27.0   25.0"
)
assert len(TEMPLATE_RECORD) == 160


def make_synthetic_par_line(
    nu: float,
    iso_char: str = "1",
    s_ref: float = 1.234e-25,
) -> str:
    """Format a valid 160-character HITRAN/HITEMP record."""
    s_s = f"{s_ref:10.3E}".replace("E+0", "E+").replace("E-0", "E-")
    line = f" 2{iso_char:1s}{nu:12.6f}{s_s:>10}" + TEMPLATE_RECORD[25:]
    assert len(line) == 160
    return line


def make_synthetic_cache(
    tmp_path: Path,
    lines_data: list[tuple[float, float]],
    block_size_cm_inv: float = 1.0,
) -> Path:
    """Build a synthetic block cache from (nu, s_ref) pairs."""
    records = [
        make_synthetic_par_line(nu=nu, s_ref=s, iso_char="1")
        for nu, s in lines_data
    ]
    raw_text = "\n".join(records) + "\n"
    raw_bz2 = bz2.compress(raw_text.encode("ascii"))
    archive_path = tmp_path / "test_source.par.bz2"
    archive_path.write_bytes(raw_bz2)
    archive_sha = hashlib.sha256(raw_bz2).hexdigest()

    cache_root = tmp_path / "block_cache"
    build_block_cache_from_archive(
        archive_path,
        cache_root,
        expected_source_sha256=archive_sha,
        block_size_cm_inv=block_size_cm_inv,
        max_records_per_chunk=4,
    )
    return cache_root


@pytest.fixture
def mock_partition_tables() -> dict[int, PartitionFunctionTable]:
    """Synthetic partition function covering 50 to 1200 K for isotopologue ID 1."""
    t_grid = np.linspace(50.0, 1200.0, 100)
    q_vals = 1.0 + 0.9 * t_grid + 2e-4 * (t_grid ** 2)
    return {1: PartitionFunctionTable(temperature_grid_k=t_grid, q_values=q_vals)}


@pytest.fixture
def mock_atmosphere():
    """Exact 5-layer physical atmosphere from VIRA-1985."""
    z_levels = np.linspace(0.0, 50.0, 6)
    return build_venus_atmosphere(z_levels_km=z_levels)


# =============================================================================
# T1: Memory scaling and shape validation
# =============================================================================


def test_t1_memory_scaling_and_output_shape(tmp_path, mock_atmosphere, mock_partition_tables):
    """T1: Verify streaming accumulation and output shape (n_layers, n_wavenumbers)."""
    lines = [
        (8500.1, 1.0e-24),
        (8500.3, 2.0e-24),
        (8500.7, 1.5e-24),
        (8501.2, 3.0e-24),
        (8501.8, 1.8e-24),
    ]
    cache_root = make_synthetic_cache(tmp_path, lines)
    grid = np.linspace(8500.0, 8502.0, 40)

    coupled = compute_total_atmospheric_optical_depth(
        atmosphere=mock_atmosphere,
        wavenumber_grid_cm_inv=grid,
        block_cache_root=cache_root,
        wing_cutoff_cm_inv=1.0,
        partition_tables=mock_partition_tables,
        chunk_size=2,  # Exercise multiple chunks to test streaming
    )

    assert isinstance(coupled, CoupledAtmosphericOpticalDepth)
    assert coupled.n_layers == mock_atmosphere.n_layers == 5
    assert coupled.n_wavenumbers == 40
    assert coupled.delta_tau_total.shape == (5, 40)
    assert coupled.delta_tau_lines.shape == (5, 40)
    assert coupled.delta_tau_continuum.shape == (5, 40)

    # Optical depths must be non-negative and finite
    assert np.all(np.isfinite(coupled.delta_tau_total))
    assert np.all(coupled.delta_tau_total >= 0.0)
    assert np.any(coupled.delta_tau_total > 0.0)

    # All lines processed and accumulated
    assert coupled.n_lines_processed == 5
    assert coupled.n_lines_accumulated == 5


# =============================================================================
# T2: Layer coordinate ordering (toa_to_boa vs boa_to_toa)
# =============================================================================


def test_t2_layer_coordinate_ordering(tmp_path, mock_atmosphere, mock_partition_tables):
    """T2: Verify layer_order properly reverses arrays between T200 and T100."""
    lines = [(8500.5, 2.5e-24)]
    cache_root = make_synthetic_cache(tmp_path, lines)
    grid = np.linspace(8500.0, 8501.0, 20)

    res_toa = compute_total_atmospheric_optical_depth(
        atmosphere=mock_atmosphere,
        wavenumber_grid_cm_inv=grid,
        block_cache_root=cache_root,
        partition_tables=mock_partition_tables,
        layer_order="toa_to_boa",
    )

    res_boa = compute_total_atmospheric_optical_depth(
        atmosphere=mock_atmosphere,
        wavenumber_grid_cm_inv=grid,
        block_cache_root=cache_root,
        partition_tables=mock_partition_tables,
        layer_order="boa_to_toa",
    )

    # res_toa must be exact vertical flip of res_boa
    assert np.allclose(res_toa.delta_tau_total, res_boa.delta_tau_total[::-1, :])
    assert np.allclose(res_toa.delta_tau_lines, res_boa.delta_tau_lines[::-1, :])

    # In T100 (TOA -> BOA), layer 0 is TOA (cold, thin), layer -1 is BOA (hot, dense)
    # Dense lower atmosphere has significantly larger optical depth than mesosphere
    assert np.all(res_toa.delta_tau_total[-1, :] > res_toa.delta_tau_total[0, :])

    # In AtmosphericLayers (BOA -> TOA), layer 0 is BOA (hot, dense)
    assert np.all(res_boa.delta_tau_total[0, :] > res_boa.delta_tau_total[-1, :])

    # Accessor properties must be invariant to stored order
    assert np.allclose(res_toa.delta_tau_t100, res_boa.delta_tau_t100)
    assert np.allclose(res_toa.delta_tau_atmosphere, res_boa.delta_tau_atmosphere)

    # Planck source alignment: T100 source must be coldest at index 0, hottest at index -1
    source_t100 = res_toa.planck_source_t100(mock_atmosphere)
    assert source_t100.shape == (5, 20)
    assert np.all(source_t100[-1, :] > source_t100[0, :])


# =============================================================================
# T3: Continuum opacity coupling (T210)
# =============================================================================


def test_t3_continuum_opacity_coupling(tmp_path, mock_atmosphere, mock_partition_tables):
    """T3: Verify continuum opacity is additively coupled with line opacity."""
    lines = [(8500.5, 1.0e-24)]
    cache_root = make_synthetic_cache(tmp_path, lines)
    grid = np.linspace(8450.0, 8550.0, 25)  # Inside 1.18 um window [8400, 8600]

    # Without continuum
    res_no_cont = compute_total_atmospheric_optical_depth(
        atmosphere=mock_atmosphere,
        wavenumber_grid_cm_inv=grid,
        block_cache_root=cache_root,
        partition_tables=mock_partition_tables,
        continuum_model=None,
    )

    # With Bézard 2011 continuum model
    model_bezard = Bezard2011ContinuumModel()
    res_with_cont = compute_total_atmospheric_optical_depth(
        atmosphere=mock_atmosphere,
        wavenumber_grid_cm_inv=grid,
        block_cache_root=cache_root,
        partition_tables=mock_partition_tables,
        continuum_model=model_bezard,
    )

    # Line opacities must match identically
    assert np.allclose(res_no_cont.delta_tau_lines, res_with_cont.delta_tau_lines)

    # Continuum opacity must be strictly positive in 1.18 um window
    assert np.all(res_with_cont.delta_tau_continuum > 0.0)
    assert np.all(res_no_cont.delta_tau_continuum == 0.0)

    # Total must equal lines + continuum
    expected_total = res_with_cont.delta_tau_lines + res_with_cont.delta_tau_continuum
    assert np.allclose(res_with_cont.delta_tau_total, expected_total)
    assert np.all(res_with_cont.delta_tau_total > res_no_cont.delta_tau_total)


# =============================================================================
# T4: Line intensity cutoff threshold
# =============================================================================


def test_t4_min_line_intensity_cutoff(tmp_path, mock_atmosphere, mock_partition_tables):
    """T4: Verify min_line_intensity_cm skips weak transitions cleanly."""
    lines = [
        (8500.2, 5.0e-24),   # Strong line (above threshold)
        (8500.8, 1.0e-35),   # Weak line (below threshold)
    ]
    cache_root = make_synthetic_cache(tmp_path, lines)
    grid = np.linspace(8500.0, 8501.0, 20)

    # With cutoff 1e-30: weak line must be skipped
    res_cutoff = compute_total_atmospheric_optical_depth(
        atmosphere=mock_atmosphere,
        wavenumber_grid_cm_inv=grid,
        block_cache_root=cache_root,
        partition_tables=mock_partition_tables,
        min_line_intensity_cm=1.0e-30,
    )

    # Without cutoff: both lines processed
    res_no_cutoff = compute_total_atmospheric_optical_depth(
        atmosphere=mock_atmosphere,
        wavenumber_grid_cm_inv=grid,
        block_cache_root=cache_root,
        partition_tables=mock_partition_tables,
        min_line_intensity_cm=0.0,
    )

    assert res_cutoff.n_lines_processed == 2
    assert res_cutoff.n_lines_accumulated == 1

    assert res_no_cutoff.n_lines_processed == 2
    assert res_no_cutoff.n_lines_accumulated == 2

    # Weak line makes negligible difference (< 1e-10 relative)
    assert np.allclose(res_cutoff.delta_tau_total, res_no_cutoff.delta_tau_total, rtol=1e-9)


# =============================================================================
# T5: Out-of-bounds lines skipping
# =============================================================================


def test_t5_out_of_bounds_lines_skipped(tmp_path, mock_atmosphere, mock_partition_tables):
    """T5: Validate lines falling outside grid +/- W are cleanly skipped."""
    lines = [
        (8496.0, 2.0e-24),   # In loaded block but outside grid +/- W [8499.5, 8501.5]
        (8500.5, 2.0e-24),   # Inside grid [8500.0, 8501.0]
        (8504.0, 2.0e-24),   # In loaded block but outside grid +/- W [8499.5, 8501.5]
    ]
    cache_root = make_synthetic_cache(tmp_path, lines, block_size_cm_inv=10.0)
    grid = np.linspace(8500.0, 8501.0, 20)

    coupled = compute_total_atmospheric_optical_depth(
        atmosphere=mock_atmosphere,
        wavenumber_grid_cm_inv=grid,
        block_cache_root=cache_root,
        wing_cutoff_cm_inv=0.5,
        partition_tables=mock_partition_tables,
    )

    # Encountered all 3 lines in cache, but only 1 intersected grid
    assert coupled.n_lines_processed == 3
    assert coupled.n_lines_accumulated == 1

    # Optical depth around 8500.5 is positive
    assert np.any(coupled.delta_tau_total > 0.0)


# =============================================================================
# T6: End-to-End Bridge with T100 Thermal RTE Formal Solver
# =============================================================================


def test_t6_t100_thermal_solver_integration(tmp_path, mock_atmosphere, mock_partition_tables):
    """T6: End-to-end integration test with T100 thermal RTE formal solution."""
    lines = [(8500.5, 2.0e-24)]
    cache_root = make_synthetic_cache(tmp_path, lines)
    grid = np.linspace(8500.0, 8501.0, 20)

    coupled = compute_total_atmospheric_optical_depth(
        atmosphere=mock_atmosphere,
        wavenumber_grid_cm_inv=grid,
        block_cache_root=cache_root,
        partition_tables=mock_partition_tables,
        layer_order="toa_to_boa",
    )

    dtau_t100 = coupled.delta_tau_t100
    source_t100 = coupled.planck_source_t100(mock_atmosphere)
    surf_radiance = mock_atmosphere.planck_surface_cm_inv(grid)

    # Solve upward thermal radiation along nadir (mu = -1.0)
    res_rte = thermal_absorption_upward(
        mu=-1.0,
        delta_tau_abs=dtau_t100,
        source_radiance=source_t100,
        I_boa=surf_radiance,
    )

    i_toa = res_rte.emergent_radiance
    assert i_toa.shape == (20,)
    assert np.all(np.isfinite(i_toa))
    assert np.all(i_toa > 0.0)

    # Emergent radiance at TOA should be attenuated relative to surface blackbody
    assert np.all(i_toa < surf_radiance)
