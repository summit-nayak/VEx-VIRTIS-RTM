"""Independent-line CO2 absorption: line state, truncated line cross
section, small line-set superposition, absorption coefficient and
homogeneous-path optical depth (T140, SPECTROSCOPY_SPEC.md §6-§10,
DECISIONS.md D053).

Chain, all in cm^-1 for spectral quantities:

    line parameters (native HITRAN units)
      -> Q(T), Q(T_ref)                   (PartitionFunctionTable, per isotopologue)
      -> S(T) · abundance scale           (line_intensity; cm molecule^-1)
      -> sigma_G, gamma_L                 (broadening; cm^-1)
      -> phi(nu), nu_center = nu0         (voigt; cm)
      -> sigma_line = S · phi             (cm^2 molecule^-1)
      -> alpha = n_absorber · sigma       (cm^-1)
      -> delta_tau = alpha · path         (dimensionless)

**Independent-line superposition only: NO line mixing.** Lines never
interact; ``sigma_total = Σ_i sigma_i``. Passing T140 does NOT make the
independent-line Voigt model adequate for Venus. It validates neither
line mixing, high-pressure non-Voigt behaviour, CO2 far-wing physics,
continuum, CIA, nor dense-gas corrections (SPECTROSCOPY_SPEC.md §13).

**Wing cutoff** (SPECTROSCOPY_SPEC.md §10.3-B): every finite-grid
evaluation requires an explicit `wing_cutoff_cm_inv` W (keyword-only, no
default). A line contributes only where ``|nu − nu_center| <= W``. The
truncated profile is NOT renormalized: the missing wing area is real
truncation error, and it is quantified separately. W is a computational
window, never a physical far-wing model.

**Number density / abundance bookkeeping** (§6.3): in both abundance
modes the cross section is paired with the TOTAL CO2 number density. In
planetary-renormalized mode the abundance enters once, through
``S_ref · a_planet / I_a``; multiplying the density by ``a_planet`` as
well would count it twice.

Memory: line-set evaluation accumulates each line into the output only
over the grid slice inside its cutoff; no ``(n_lines, n_grid)`` array
is allocated.
"""

from __future__ import annotations

import math
from collections.abc import Iterable, Sequence
from dataclasses import dataclass

import numpy as np

from venus_rt.spectroscopy.broadening import doppler_sigma_cm_inv, lorentz_hwhm_cm_inv
from venus_rt.spectroscopy.co2_isotopologues import HITRAN_CO2_MOLECULE_ID, isotopologue_by_par_char
from venus_rt.spectroscopy.line_intensity import abundance_scale, line_intensity_at_temperature
from venus_rt.spectroscopy.partition_function import PartitionFunctionTable
from venus_rt.spectroscopy.units import HITRAN_REFERENCE_TEMPERATURE_K
from venus_rt.spectroscopy.voigt import voigt_profile

__all__ = [
    "PRESSURE_SHIFT_POLICY",
    "SpectralLine",
    "LineState",
    "spectral_line_from_par_record",
    "validate_wavenumber_grid",
    "line_state",
    "line_cross_section",
    "line_set_cross_section",
    "accumulate_line_set_cross_section",
    "absorption_coefficient_cm_inv",
    "optical_depth_from_alpha_cm_inv",
    "optical_depth_from_alpha_m_inv",
]

PRESSURE_SHIFT_POLICY = "none: nu_center = nu0 (SPECTROSCOPY_SPEC.md §9 baseline)"


@dataclass(frozen=True)
class SpectralLine:
    """One transition in native HITRAN units.

    Attributes
    ----------
    nu0_cm_inv : float            line position, cm^-1
    s_ref : float                 intensity at 296 K, cm molecule^-1 (terrestrial-abundance-weighted)
    e_lower_cm_inv : float        E'', cm^-1 (>= 0)
    gamma_air : float             cm^-1 atm^-1 at 296 K
    gamma_self : float            cm^-1 atm^-1 at 296 K
    n_air : float                 dimensionless
    isotopologue_id : int         HITRAN local isotopologue number (key into partition tables)
    molar_mass_g_per_mol : float  this isotopologue's molar mass
    reference_abundance : float   this isotopologue's terrestrial I_a
    """

    nu0_cm_inv: float
    s_ref: float
    e_lower_cm_inv: float
    gamma_air: float
    gamma_self: float
    n_air: float
    isotopologue_id: int
    molar_mass_g_per_mol: float
    reference_abundance: float

    def __post_init__(self):
        for name in ("nu0_cm_inv", "s_ref", "molar_mass_g_per_mol", "reference_abundance"):
            v = float(getattr(self, name))
            if not math.isfinite(v) or v <= 0.0:
                raise ValueError(f"{name} must be finite and > 0")
        for name in ("e_lower_cm_inv", "gamma_air", "gamma_self"):
            v = float(getattr(self, name))
            if not math.isfinite(v) or v < 0.0:
                raise ValueError(f"{name} must be finite and >= 0")
        if not math.isfinite(float(self.n_air)):
            raise ValueError("n_air must be finite")
        if float(self.reference_abundance) > 1.0:
            raise ValueError("reference_abundance must be <= 1")


def spectral_line_from_par_record(record) -> SpectralLine:
    """Build a `SpectralLine` from a parsed CO2 `HitranParRecord`, taking
    the isotopologue's own mass and I_a from the T130 table.
    `delta_air` is deliberately dropped (no pressure shift)."""
    if record.molecule_id != HITRAN_CO2_MOLECULE_ID:
        raise ValueError(f"not a CO2 record (molecule_id={record.molecule_id})")
    iso = isotopologue_by_par_char(record.iso_char)
    return SpectralLine(
        nu0_cm_inv=record.nu,
        s_ref=record.S_ref,
        e_lower_cm_inv=record.E_lower,
        gamma_air=record.gamma_air,
        gamma_self=record.gamma_self,
        n_air=record.n_air,
        isotopologue_id=iso.local_id,
        molar_mass_g_per_mol=iso.molar_mass_g_per_mol,
        reference_abundance=iso.terrestrial_abundance,
    )


@dataclass(frozen=True)
class LineState:
    """A line evaluated at (T, p_total, p_co2): everything needed for its
    profile. `nu_center_cm_inv` equals `nu0_cm_inv` (no pressure shift)."""

    nu0_cm_inv: float
    nu_center_cm_inv: float
    s_t: float
    abundance_scale: float
    s_effective: float
    sigma_g_cm_inv: float
    gamma_l_cm_inv: float
    q_t: float
    q_ref: float
    pressure_shift_applied: bool = False

    def cross_section_untruncated(self, nu_cm_inv) -> np.ndarray:
        """Mathematical (untruncated) ``s_effective · phi(nu)``, cm^2 molecule^-1."""
        return self.s_effective * voigt_profile(nu_cm_inv, self.nu_center_cm_inv, self.sigma_g_cm_inv, self.gamma_l_cm_inv)


def validate_wavenumber_grid(nu_grid_cm_inv) -> np.ndarray:
    """1-D, non-empty, finite, > 0, STRICTLY increasing (never sorted
    implicitly). Returns a read-only copy."""
    g = np.array(nu_grid_cm_inv, dtype=float, copy=True)
    if g.ndim != 1 or g.shape[0] < 1:
        raise ValueError("wavenumber grid must be a non-empty 1-D array")
    if not np.all(np.isfinite(g)) or np.any(g <= 0.0):
        raise ValueError("wavenumber grid must be finite and > 0 cm^-1")
    if g.shape[0] > 1 and np.any(np.diff(g) <= 0.0):
        raise ValueError("wavenumber grid must be strictly increasing (descending/unsorted grids are rejected)")
    g.setflags(write=False)
    return g


def _validated_cutoff(wing_cutoff_cm_inv) -> float:
    W = float(wing_cutoff_cm_inv)
    if not math.isfinite(W) or W <= 0.0:
        raise ValueError("wing_cutoff_cm_inv must be finite and > 0 (mandatory, no default)")
    return W


def line_state(
    line: SpectralLine,
    *,
    temperature_k: float,
    p_total_pa: float,
    p_co2_pa: float,
    partition_function: PartitionFunctionTable,
    abundance_mode: str,
    planetary_abundance: float | None = None,
) -> LineState:
    """Evaluate one line's intensity and widths at the given state.
    `partition_function` must be this line's isotopologue table and must
    cover both T and T_ref = 296 K (no extrapolation)."""
    q_t = float(partition_function.q(temperature_k))
    q_ref = float(partition_function.q(HITRAN_REFERENCE_TEMPERATURE_K))
    s_t = float(
        line_intensity_at_temperature(line.s_ref, line.nu0_cm_inv, line.e_lower_cm_inv, temperature_k, q_ref, q_t)
    )
    scale = abundance_scale(abundance_mode, line.reference_abundance, planetary_abundance)
    sigma_g = float(doppler_sigma_cm_inv(line.nu0_cm_inv, temperature_k, line.molar_mass_g_per_mol))
    gamma_l = float(
        lorentz_hwhm_cm_inv(line.gamma_air, line.gamma_self, line.n_air, temperature_k, p_total_pa, p_co2_pa)
    )
    return LineState(
        nu0_cm_inv=float(line.nu0_cm_inv),
        nu_center_cm_inv=float(line.nu0_cm_inv),
        s_t=s_t,
        abundance_scale=scale,
        s_effective=s_t * scale,
        sigma_g_cm_inv=sigma_g,
        gamma_l_cm_inv=gamma_l,
        q_t=q_t,
        q_ref=q_ref,
    )


def _accumulate_line(out: np.ndarray, grid: np.ndarray, state: LineState, W: float) -> None:
    lo = int(np.searchsorted(grid, state.nu_center_cm_inv - W, side="left"))
    hi = int(np.searchsorted(grid, state.nu_center_cm_inv + W, side="right"))
    if hi > lo:
        out[lo:hi] += state.cross_section_untruncated(grid[lo:hi])


def line_cross_section(nu_grid_cm_inv, state: LineState, *, wing_cutoff_cm_inv: float) -> np.ndarray:
    """Truncated single-line cross section on a validated grid,
    cm^2 molecule^-1: ``S_eff · phi`` where ``|nu − nu_center| <= W``, else 0.
    Not renormalized."""
    grid = validate_wavenumber_grid(nu_grid_cm_inv)
    W = _validated_cutoff(wing_cutoff_cm_inv)
    out = np.zeros_like(grid)
    _accumulate_line(out, grid, state, W)
    return out


def line_set_cross_section(nu_grid_cm_inv, states: Sequence[LineState], *, wing_cutoff_cm_inv: float) -> np.ndarray:
    """Independent-line superposition ``Σ_i sigma_i(nu)`` (no line mixing),
    each line truncated at the same W. cm^2 molecule^-1."""
    grid = validate_wavenumber_grid(nu_grid_cm_inv)
    W = _validated_cutoff(wing_cutoff_cm_inv)
    out = np.zeros_like(grid)
    for state in states:
        _accumulate_line(out, grid, state, W)
    return out


def accumulate_line_set_cross_section(
    out: np.ndarray, nu_grid_cm_inv, states: Iterable[LineState], *, wing_cutoff_cm_inv: float
) -> None:
    """In-place ``out += Σ_i sigma_i(nu)`` (T150 streaming path), with the
    same per-line truncation as `line_set_cross_section` (no
    renormalization) and lines added in iteration order. `out` must be a
    writable float array of the grid's shape."""
    grid = validate_wavenumber_grid(nu_grid_cm_inv)
    W = _validated_cutoff(wing_cutoff_cm_inv)
    if not isinstance(out, np.ndarray) or out.shape != grid.shape or out.dtype != np.float64 or not out.flags.writeable:
        raise ValueError("out must be a writable float64 array with the grid's shape")
    for state in states:
        _accumulate_line(out, grid, state, W)


def absorption_coefficient_cm_inv(number_density_per_cm3, cross_section_cm2) -> np.ndarray:
    """``alpha = n · sigma`` (molecule cm^-3 × cm^2 molecule^-1 = cm^-1).
    `number_density_per_cm3` is the TOTAL absorber (CO2) density in either
    abundance mode (module docstring). No other factor is applied."""
    n = float(number_density_per_cm3)
    if not math.isfinite(n) or n < 0.0:
        raise ValueError("number_density_per_cm3 must be finite and >= 0")
    sigma = np.asarray(cross_section_cm2, dtype=float)
    if not np.all(np.isfinite(sigma)) or np.any(sigma < 0.0):
        raise ValueError("cross_section_cm2 must be finite and >= 0")
    return n * sigma


def _validated_path(name: str, path) -> float:
    L = float(path)
    if not math.isfinite(L) or L < 0.0:
        raise ValueError(f"{name} must be finite and >= 0")
    return L


def optical_depth_from_alpha_cm_inv(alpha_cm_inv, path_length_cm: float) -> np.ndarray:
    """Homogeneous path: ``delta_tau = alpha[cm^-1] · L[cm]`` (dimensionless)."""
    L = _validated_path("path_length_cm", path_length_cm)
    a = np.asarray(alpha_cm_inv, dtype=float)
    if not np.all(np.isfinite(a)) or np.any(a < 0.0):
        raise ValueError("alpha_cm_inv must be finite and >= 0")
    return a * L


def optical_depth_from_alpha_m_inv(alpha_m_inv, path_length_m: float) -> np.ndarray:
    """Homogeneous path, SI route: ``delta_tau = alpha[m^-1] · L[m]``."""
    L = _validated_path("path_length_m", path_length_m)
    a = np.asarray(alpha_m_inv, dtype=float)
    if not np.all(np.isfinite(a)) or np.any(a < 0.0):
        raise ValueError("alpha_m_inv must be finite and >= 0")
    return a * L
