"""Atmospheric Opacity Coupling Module (T220, DECISIONS.md D063).

Couples the Venus nominal atmosphere (T200), the line-by-line block cache (T170),
Voigt cross-section broadening (T140/T150/T160), and continuum absorption (T210)
to produce monochromatic layer optical depth profiles for the T100 thermal RTE solver.

Implements an O(1) streaming chunked accumulation architecture to bound memory
strictly across millions of spectral lines, dozens of atmospheric layers, and
arbitrarily dense wavenumber grids.
"""

from __future__ import annotations

from dataclasses import dataclass
from itertools import islice
import math
from pathlib import Path
from typing import Literal, Mapping, Sequence
import numpy as np
from scipy.special import wofz

from venus_rt.atmosphere.data_models import VenusAtmosphere
from venus_rt.spectroscopy.absorption import SpectralLine, validate_wavenumber_grid
from venus_rt.spectroscopy.block_cache import stream_lines_from_block_cache
from venus_rt.spectroscopy.broadening import doppler_sigma_cm_inv
from venus_rt.spectroscopy.continuum import ContinuumModel, compute_continuum_optical_depth
from venus_rt.spectroscopy.line_intensity import (
    ABUNDANCE_MODE_DATABASE_NATIVE,
    ABUNDANCE_MODE_PLANETARY_RENORMALIZED,
    abundance_scale,
)
from venus_rt.spectroscopy.multi_isotopologue import load_co2_partition_tables
from venus_rt.spectroscopy.partition_function import PartitionFunctionTable
from venus_rt.spectroscopy.units import (
    HITRAN_REFERENCE_TEMPERATURE_K,
    SECOND_RADIATION_CONSTANT_CM_K,
    pressure_pa_to_atm,
)

__all__ = [
    "CoupledAtmosphericOpticalDepth",
    "compute_total_atmospheric_optical_depth",
]

_LN2 = math.log(2.0)
_SQRT2 = math.sqrt(2.0)
_SQRT2PI = math.sqrt(2.0 * math.pi)
BAR_TO_PA = 1.0e5


def _log_one_minus_exp_neg(x: np.ndarray) -> np.ndarray:
    """ln(1 - exp(-x)) for x > 0, accurate for small and large x."""
    a = np.atleast_1d(x)
    out = np.empty_like(a)
    small = a <= _LN2
    out[small] = np.log(-np.expm1(-a[small]))
    out[~small] = np.log1p(-np.exp(-a[~small]))
    return out


@dataclass(frozen=True)
class CoupledAtmosphericOpticalDepth:
    """Coupled monochromatic layer optical depths across the atmospheric column.

    Attributes
    ----------
    wavenumber_grid_cm_inv : np.ndarray
        Monochromatic wavenumber grid in cm^-1, shape (n_wavenumbers,).
    delta_tau_total : np.ndarray
        Total monochromatic optical depth per layer, shape (n_layers, n_wavenumbers).
    delta_tau_lines : np.ndarray
        Line-by-line absorption optical depth component, shape (n_layers, n_wavenumbers).
    delta_tau_continuum : np.ndarray
        Continuum / CIA optical depth component, shape (n_layers, n_wavenumbers).
    layer_order : Literal["toa_to_boa", "boa_to_toa"]
        Vertical orientation of the layer index in delta_tau arrays.
        'toa_to_boa' matches T100 RTE solver (index 0 = TOA).
        'boa_to_toa' matches AtmosphericLayers (index 0 = surface BOA).
    n_lines_processed : int
        Total number of lines encountered from the stream.
    n_lines_accumulated : int
        Total number of lines whose wings intersected the requested spectral grid.
    """

    wavenumber_grid_cm_inv: np.ndarray
    delta_tau_total: np.ndarray
    delta_tau_lines: np.ndarray
    delta_tau_continuum: np.ndarray
    layer_order: Literal["toa_to_boa", "boa_to_toa"]
    n_lines_processed: int
    n_lines_accumulated: int

    def __post_init__(self) -> None:
        grid = np.asarray(self.wavenumber_grid_cm_inv, dtype=np.float64)
        total = np.asarray(self.delta_tau_total, dtype=np.float64)
        lines = np.asarray(self.delta_tau_lines, dtype=np.float64)
        cont = np.asarray(self.delta_tau_continuum, dtype=np.float64)

        if total.ndim != 2:
            raise ValueError(f"delta_tau_total must be 2D, got shape {total.shape}")
        if lines.shape != total.shape or cont.shape != total.shape:
            raise ValueError(
                f"Array shape mismatch: total {total.shape}, lines {lines.shape}, cont {cont.shape}"
            )
        if total.shape[1] != len(grid):
            raise ValueError(
                f"Spectral dimension mismatch: total has {total.shape[1]} points, grid has {len(grid)}"
            )
        if np.any(total < 0.0) or not np.all(np.isfinite(total)):
            raise ValueError("delta_tau_total must be finite and >= 0")

        grid.setflags(write=False)
        total.setflags(write=False)
        lines.setflags(write=False)
        cont.setflags(write=False)

        object.__setattr__(self, "wavenumber_grid_cm_inv", grid)
        object.__setattr__(self, "delta_tau_total", total)
        object.__setattr__(self, "delta_tau_lines", lines)
        object.__setattr__(self, "delta_tau_continuum", cont)

    @property
    def n_layers(self) -> int:
        """Number of vertical layers."""
        return self.delta_tau_total.shape[0]

    @property
    def n_wavenumbers(self) -> int:
        """Number of monochromatic spectral points."""
        return len(self.wavenumber_grid_cm_inv)

    @property
    def delta_tau_t100(self) -> np.ndarray:
        """Optical depth array formatted for T100 thermal solver (TOA -> BOA)."""
        if self.layer_order == "toa_to_boa":
            return self.delta_tau_total
        return self.delta_tau_total[::-1, :]

    @property
    def delta_tau_atmosphere(self) -> np.ndarray:
        """Optical depth array matching AtmosphericLayers index (BOA -> TOA)."""
        if self.layer_order == "boa_to_toa":
            return self.delta_tau_total
        return self.delta_tau_total[::-1, :]

    def planck_source_t100(self, atmosphere: VenusAtmosphere) -> np.ndarray:
        """Planck blackbody source radiance aligned with T100 RTE solver (TOA -> BOA).

        Parameters
        ----------
        atmosphere : VenusAtmosphere
            The atmosphere model containing layer midpoint temperatures.

        Returns
        -------
        np.ndarray
            Spectral radiance array of shape (n_layers, n_wavenumbers) ordered TOA -> BOA.
        """
        source_boa_to_toa = atmosphere.planck_source_cm_inv(self.wavenumber_grid_cm_inv)
        return source_boa_to_toa[::-1, :]

    def planck_source_atmosphere(self, atmosphere: VenusAtmosphere) -> np.ndarray:
        """Planck blackbody source radiance aligned with AtmosphericLayers (BOA -> TOA)."""
        return atmosphere.planck_source_cm_inv(self.wavenumber_grid_cm_inv)


def compute_total_atmospheric_optical_depth(
    atmosphere: VenusAtmosphere,
    wavenumber_grid_cm_inv: np.ndarray | Sequence[float],
    block_cache_root: str | Path,
    *,
    wing_cutoff_cm_inv: float = 25.0,
    continuum_model: ContinuumModel | None = None,
    partition_tables: Mapping[int, PartitionFunctionTable] | None = None,
    abundance_mode: str = ABUNDANCE_MODE_DATABASE_NATIVE,
    planetary_abundances: Mapping[int, float] | None = None,
    chunk_size: int = 4096,
    min_line_intensity_cm: float = 0.0,
    layer_order: Literal["toa_to_boa", "boa_to_toa"] = "toa_to_boa",
    expected_source_sha256: str | None = None,
    generation_id: str | None = None,
    expected_manifest_sha256: str | None = None,
) -> CoupledAtmosphericOpticalDepth:
    """Compute coupled total monochromatic atmospheric optical depth across all layers.

    Streams line transitions in chunks from the T170 block cache, evaluates
    Voigt line cross-sections across all vertical layers using vectorized
    Faddeeva evaluations, accumulates optical depths in-place into an O(1)
    memory buffer, and combines them with T210 continuum opacities.

    Parameters
    ----------
    atmosphere : VenusAtmosphere
        The discretized Venus atmospheric profile (from T200).
    wavenumber_grid_cm_inv : np.ndarray | Sequence[float]
        Monochromatic wavenumber grid in cm^-1, strictly increasing.
    block_cache_root : str | Path
        Path to the root directory of the T170 spectroscopy block cache.
    wing_cutoff_cm_inv : float, default=25.0
        Line wing cutoff radius W in cm^-1. Lines outside nu0 +/- W contribute zero.
    continuum_model : ContinuumModel, optional
        Venus continuum absorption model (T210). If None, continuum opacity is zero.
    partition_tables : Mapping[int, PartitionFunctionTable], optional
        CO2 partition function tables keyed by HITRAN local isotopologue ID.
        If None, attempts to load authoritative TIPS tables from the default path.
    abundance_mode : str, default="database_native"
        Isotopic abundance convention ("database_native" or "planetary_renormalized").
    planetary_abundances : Mapping[int, float], optional
        Isotopic abundances for "planetary_renormalized" mode.
    chunk_size : int, default=4096
        Number of spectral line transitions streamed and processed per memory block.
    min_line_intensity_cm : float, default=0.0
        Intensity cutoff threshold S_ref in cm molecule^-1. Lines with S_ref below
        this threshold are skipped. Default 0.0 retains all transitions.
    layer_order : Literal["toa_to_boa", "boa_to_toa"], default="toa_to_boa"
        Vertical layer indexing convention of the returned optical depth array.
        "toa_to_boa" (default) is directly compatible with the T100 thermal solver.
        "boa_to_toa" matches the T200 AtmosphericLayers indexing.
    expected_source_sha256 : str, optional
        Expected SHA-256 digest of the source line archive for cache verification.
    generation_id : str, optional
        Specific generation ID in the block cache to read.
    expected_manifest_sha256 : str, optional
        Expected SHA-256 digest of the generation manifest.

    Returns
    -------
    CoupledAtmosphericOpticalDepth
        Container with total, line, and continuum optical depths, grid, and solver accessors.
    """
    grid = validate_wavenumber_grid(wavenumber_grid_cm_inv)
    W = float(wing_cutoff_cm_inv)
    if not math.isfinite(W) or W <= 0.0:
        raise ValueError(f"wing_cutoff_cm_inv must be finite and > 0, got {wing_cutoff_cm_inv!r}")

    if layer_order not in ("toa_to_boa", "boa_to_toa"):
        raise ValueError(
            f"layer_order must be 'toa_to_boa' or 'boa_to_toa', got {layer_order!r}"
        )

    if min_line_intensity_cm < 0.0:
        raise ValueError(f"min_line_intensity_cm must be >= 0, got {min_line_intensity_cm!r}")

    if chunk_size < 1:
        raise ValueError(f"chunk_size must be >= 1, got {chunk_size!r}")

    if abundance_mode not in (
        ABUNDANCE_MODE_DATABASE_NATIVE,
        ABUNDANCE_MODE_PLANETARY_RENORMALIZED,
    ):
        raise ValueError(f"Unsupported abundance_mode: {abundance_mode!r}")

    if abundance_mode == ABUNDANCE_MODE_DATABASE_NATIVE and planetary_abundances is not None:
        raise ValueError("database_native mode takes no planetary_abundances")

    # Load default partition tables if not provided
    if partition_tables is None:
        default_qtpy = (
            Path(__file__).parents[3]
            / "data"
            / "processed"
            / "spectroscopy"
            / "tips2025"
            / "2.QTpy"
        )
        default_qtmol = (
            Path(__file__).parents[3]
            / "data"
            / "processed"
            / "spectroscopy"
            / "tips2025"
            / "molecular_data.QTmol"
        )
        if default_qtpy.is_file() and default_qtmol.is_file():
            _, partition_tables = load_co2_partition_tables(default_qtpy, default_qtmol)
        else:
            raise ValueError(
                "No partition_tables provided and default TIPS files not found at "
                f"{default_qtpy.parent}. Caller must supply partition_tables."
            )

    # Precompute atmospheric column thermodynamic state (BOA to TOA ordered)
    layers = atmosphere.layers
    n_layers = layers.n_layers
    n_wavenumbers = len(grid)

    t_k = np.asarray(layers.t_mid_k, dtype=np.float64)
    p_tot_pa = np.asarray(layers.p_mid_bar, dtype=np.float64) * BAR_TO_PA

    if "CO2" not in layers.vmr:
        raise KeyError("AtmosphericLayers does not contain 'CO2' volume mixing ratio")

    x_co2 = np.asarray(layers.vmr["CO2"], dtype=np.float64)
    p_co2_pa = p_tot_pa * x_co2
    p_bg_pa = p_tot_pa - p_co2_pa

    p_bg_atm = np.array([float(pressure_pa_to_atm(p)) for p in p_bg_pa], dtype=np.float64)
    p_co2_atm = np.array([float(pressure_pa_to_atm(p)) for p in p_co2_pa], dtype=np.float64)

    delta_n_co2 = np.asarray(layers.delta_n_species_cm2("CO2"), dtype=np.float64)

    c2 = SECOND_RADIATION_CONSTANT_CM_K
    t_ref = HITRAN_REFERENCE_TEMPERATURE_K

    inv_t_diff = (1.0 / t_k - 1.0 / t_ref)
    c2_over_t = c2 / t_k
    temp_ratio_base = t_ref / t_k

    # Precompute Q(T_k) and Q(T_ref) for all supplied isotopologues
    q_t_cache: dict[int, np.ndarray] = {}
    q_ref_cache: dict[int, float] = {}
    log_q_ratio_cache: dict[int, np.ndarray] = {}

    for iso_id, ptab in partition_tables.items():
        q_ref_val = float(ptab.q(t_ref))
        q_t_vals = np.array([float(ptab.q(t)) for t in t_k], dtype=np.float64)
        q_ref_cache[iso_id] = q_ref_val
        q_t_cache[iso_id] = q_t_vals
        log_q_ratio_cache[iso_id] = np.log(q_ref_val / q_t_vals)

    # Pre-allocate O(1) in-place accumulation buffer for line optical depth
    # Initially stored in BOA-to-TOA order matching AtmosphericLayers
    delta_tau_lines = np.zeros((n_layers, n_wavenumbers), dtype=np.float64)

    # Stream lines from the block cache
    nu_min = float(grid[0])
    nu_max = float(grid[-1])

    line_stream = stream_lines_from_block_cache(
        block_cache_root,
        nu_min,
        nu_max,
        W,
        expected_source_sha256=expected_source_sha256,
        generation_id=generation_id,
        expected_manifest_sha256=expected_manifest_sha256,
    )

    n_lines_processed = 0
    n_lines_accumulated = 0

    while True:
        chunk = list(islice(line_stream, chunk_size))
        if not chunk:
            break

        for line in chunk:
            n_lines_processed += 1

            # Filter weak lines if requested
            if line.s_ref < min_line_intensity_cm:
                continue

            nu0 = line.nu0_cm_inv

            # Find sparse overlap interval [lo, hi] on the spectral grid
            lo = int(np.searchsorted(grid, nu0 - W, side="left"))
            hi = int(np.searchsorted(grid, nu0 + W, side="right"))

            # Skip lines falling entirely outside grid bounds without evaluating Faddeeva
            if hi <= lo:
                continue

            n_lines_accumulated += 1
            grid_slice = grid[lo:hi]
            iso_id = line.isotopologue_id

            if iso_id not in log_q_ratio_cache:
                raise KeyError(
                    f"No partition function provided for isotopologue local ID {iso_id}"
                )

            # Abundance scale
            a_planet = None if planetary_abundances is None else planetary_abundances.get(iso_id)
            scale = abundance_scale(abundance_mode, line.reference_abundance, a_planet)

            # Vectorized line intensity across layers
            log_q_ratio = log_q_ratio_cache[iso_id]
            x_ref = c2 * nu0 / t_ref
            x_ref_log = float(_log_one_minus_exp_neg(x_ref)[0])
            x_t = nu0 * c2_over_t
            ln_r = log_q_ratio - (c2 * line.e_lower_cm_inv) * inv_t_diff + _log_one_minus_exp_neg(x_t) - x_ref_log
            with np.errstate(under="ignore"):
                r = np.exp(ln_r)
            s_t = line.s_ref * r
            s_eff = s_t * scale

            # Doppler and Lorentz broadening across layers
            sigma_g = doppler_sigma_cm_inv(nu0, t_k, line.molar_mass_g_per_mol)
            gamma_l = (temp_ratio_base ** line.n_air) * (
                line.gamma_air * p_bg_atm + line.gamma_self * p_co2_atm
            )

            # Vectorized Voigt profile evaluation across all layers for this grid slice
            d_nu = (grid_slice - nu0)[np.newaxis, :]  # shape: (1, M)
            gl_2d = gamma_l[:, np.newaxis]           # shape: (n_layers, 1)
            sg_2d = sigma_g[:, np.newaxis]           # shape: (n_layers, 1)

            z = (d_nu + 1j * gl_2d) / (sg_2d * _SQRT2)
            phi = np.real(wofz(z)) / (sg_2d * _SQRT2PI)

            # Column density scaling: delta_tau = s_eff * delta_N * phi
            weight = (s_eff * delta_n_co2)[:, np.newaxis]
            delta_tau_lines[:, lo:hi] += weight * phi

        # Explicitly drop chunk reference before pulling the next block
        del chunk

    # Compute continuum optical depth if continuum model supplied
    if continuum_model is not None:
        delta_tau_cont = compute_continuum_optical_depth(
            layers=layers,
            wavenumber_cm_inv=grid,
            model=continuum_model,
        )
    else:
        delta_tau_cont = np.zeros_like(delta_tau_lines)

    delta_tau_total = delta_tau_lines + delta_tau_cont

    # Reverse vertical orientation if caller requested TOA -> BOA
    if layer_order == "toa_to_boa":
        delta_tau_total_out = delta_tau_total[::-1, :].copy()
        delta_tau_lines_out = delta_tau_lines[::-1, :].copy()
        delta_tau_cont_out = delta_tau_cont[::-1, :].copy()
    else:
        delta_tau_total_out = delta_tau_total.copy()
        delta_tau_lines_out = delta_tau_lines.copy()
        delta_tau_cont_out = delta_tau_cont.copy()

    return CoupledAtmosphericOpticalDepth(
        wavenumber_grid_cm_inv=grid,
        delta_tau_total=delta_tau_total_out,
        delta_tau_lines=delta_tau_lines_out,
        delta_tau_continuum=delta_tau_cont_out,
        layer_order=layer_order,
        n_lines_processed=n_lines_processed,
        n_lines_accumulated=n_lines_accumulated,
    )
