"""Builder and interpolation routines for the Venus Nominal Atmosphere (T200, D061).

Provides functions to load and verify the frozen VIRA-1985 reference table,
perform piecewise linear temperature and log-linear pressure interpolation,
integrate layer column densities in strict hydrostatic equilibrium, and
truncate the column at an arbitrary surface topography anchor (z_boa).
"""

from __future__ import annotations

import csv
import hashlib
from pathlib import Path
from typing import Optional, Sequence
import numpy as np

from venus_rt.atmosphere.composition import TraceGasScenario
from venus_rt.atmosphere.data_models import (
    AtmosphericLayers,
    AtmosphericLevels,
    VenusAtmosphere,
)

# Authoritative frozen checksum of VIRA-1985 Table 1 CSV
FROZEN_VIRA_1985_SHA256: str = "b7115c706f9f7fa00893e58f6a22d8b5a9baee23a3fe230199bea4e07baecde5"

# Default path to the frozen reference table
DEFAULT_VIRA_TABLE_PATH: Path = (
    Path(__file__).parent.parent / "data" / "atmosphere" / "vira_1985_table1.csv"
)

# Standard Venus physical reference parameters
VENUS_RADIUS_REF_KM: float = 6052.0
VENUS_SURFACE_GRAVITY_M_PER_S2: float = 8.870
BAR_TO_PA: float = 1.0e5
M2_TO_CM2: float = 1.0e4


def load_vira_1985_table(
    table_path: Optional[Path | str] = None,
) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Load and cryptographically verify the frozen VIRA-1985 Table 1 reference profile.

    Parameters
    ----------
    table_path : Path | str, optional
        Custom path to the VIRA-1985 table CSV. If None, uses the package default.

    Returns
    -------
    tuple[np.ndarray, np.ndarray, np.ndarray]
        (z_km, t_k, p_bar) arrays of length 101 spanning 0 to 100 km at 1 km steps.

    Raises
    ------
    FileNotFoundError
        If the reference table file does not exist.
    ValueError
        If the SHA-256 hash does not match the frozen authoritative digest.
    """
    path = Path(table_path) if table_path is not None else DEFAULT_VIRA_TABLE_PATH
    if not path.is_file():
        raise FileNotFoundError(f"VIRA-1985 reference table not found at: {path}")

    raw_bytes = path.read_bytes()
    computed_hash = hashlib.sha256(raw_bytes).hexdigest()

    if computed_hash != FROZEN_VIRA_1985_SHA256:
        raise ValueError(
            f"VIRA-1985 table checksum mismatch for {path}.\n"
            f"Expected: {FROZEN_VIRA_1985_SHA256}\n"
            f"Actual:   {computed_hash}"
        )

    z_list: list[float] = []
    t_list: list[float] = []
    p_list: list[float] = []

    text_content = raw_bytes.decode("utf-8").splitlines()
    reader = csv.reader(text_content)
    header = next(reader)
    if header != ["altitude_km", "temperature_k", "pressure_bar"]:
        raise ValueError(f"Unexpected CSV header: {header}")

    for row in reader:
        if not row:
            continue
        z_list.append(float(row[0]))
        t_list.append(float(row[1]))
        p_list.append(float(row[2]))

    z_km = np.array(z_list, dtype=np.float64)
    t_k = np.array(t_list, dtype=np.float64)
    p_bar = np.array(p_list, dtype=np.float64)

    return z_km, t_k, p_bar


def interpolate_vira_profile(
    z_target_km: np.ndarray,
    z_raw: np.ndarray,
    t_raw: np.ndarray,
    p_raw_bar: np.ndarray,
) -> tuple[np.ndarray, np.ndarray]:
    """Interpolate temperature and pressure onto arbitrary target altitude levels.

    Temperature is interpolated piecewise linearly with altitude:
        T(z) = interp(z, z_raw, T_raw)
    Pressure is interpolated piecewise log-linearly with altitude:
        ln P(z) = interp(z, z_raw, ln P_raw) => P(z) = exp(ln P(z))

    Parameters
    ----------
    z_target_km : np.ndarray
        Target altitudes in km.
    z_raw : np.ndarray
        Tabulated altitudes in km.
    t_raw : np.ndarray
        Tabulated temperatures in Kelvin.
    p_raw_bar : np.ndarray
        Tabulated pressures in bar.

    Returns
    -------
    tuple[np.ndarray, np.ndarray]
        (t_interp_k, p_interp_bar) on the target altitude grid.
    """
    z_tgt = np.asarray(z_target_km, dtype=np.float64)
    if np.any(z_tgt < z_raw[0]) or np.any(z_tgt > z_raw[-1]):
        raise ValueError(
            f"Target altitudes out of VIRA bounds [{z_raw[0]}, {z_raw[-1]} km]: "
            f"min={z_tgt.min()}, max={z_tgt.max()}"
        )

    t_interp = np.interp(z_tgt, z_raw, t_raw)
    ln_p_raw = np.log(p_raw_bar)
    ln_p_interp = np.interp(z_tgt, z_raw, ln_p_raw)
    p_interp = np.exp(ln_p_interp)

    return t_interp, p_interp


def venus_gravity(
    z_km: np.ndarray | float,
    r_ref_km: float = VENUS_RADIUS_REF_KM,
    g0: float = VENUS_SURFACE_GRAVITY_M_PER_S2,
) -> np.ndarray:
    """Calculate gravitational acceleration as a function of altitude.

    g(z) = g_0 * (R_ref / (R_ref + z))^2

    Parameters
    ----------
    z_km : np.ndarray | float
        Altitude in kilometers above datum (0.0 km).
    r_ref_km : float
        Venus reference radius in kilometers (default 6052.0 km).
    g0 : float
        Venus surface gravity in m s^-2 (default 8.870 m s^-2).

    Returns
    -------
    np.ndarray
        Gravity in m s^-2.
    """
    z = np.asarray(z_km, dtype=np.float64)
    return g0 * (r_ref_km / (r_ref_km + z)) ** 2


def build_venus_atmosphere(
    z_levels_km: Optional[Sequence[float] | np.ndarray] = None,
    *,
    surface_altitude_km: float = 0.0,
    top_altitude_km: float = 100.0,
    trace_gas_scenario: Optional[TraceGasScenario] = None,
    table_path: Optional[Path | str] = None,
) -> VenusAtmosphere:
    """Build a complete, hydrostatically consistent VenusAtmosphere model.

    Supports arbitrary vertical discretization and surface topography anchoring (z_boa).
    Layers falling below surface_altitude_km are truncated, and the bottom-most level
    boundary is set to surface_altitude_km with properly interpolated T and P.

    Parameters
    ----------
    z_levels_km : Sequence[float] | np.ndarray, optional
        Custom level boundary altitudes in km. If None, defaults to native 1 km resolution
        spanning surface_altitude_km to top_altitude_km.
    surface_altitude_km : float
        Bottom of Atmosphere (surface) altitude anchor in km (default 0.0 km).
    top_altitude_km : float
        Top of Atmosphere boundary in km (default 100.0 km).
    trace_gas_scenario : TraceGasScenario, optional
        Chemical composition scenario. Defaults to standard nominal scenario.
    table_path : Path | str, optional
        Path to custom VIRA-1985 reference table. Defaults to package table.

    Returns
    -------
    VenusAtmosphere
        Validated physical atmosphere container.
    """
    if surface_altitude_km < 0.0:
        raise ValueError(
            f"surface_altitude_km ({surface_altitude_km}) must be >= 0.0 km (VIRA datum)"
        )
    if top_altitude_km > 100.0:
        raise ValueError(
            f"top_altitude_km ({top_altitude_km}) must be <= 100.0 km (VIRA mesosphere top)"
        )
    if surface_altitude_km >= top_altitude_km:
        raise ValueError(
            f"surface_altitude_km ({surface_altitude_km}) must be strictly less than "
            f"top_altitude_km ({top_altitude_km})"
        )

    z_raw, t_raw, p_raw = load_vira_1985_table(table_path)

    # Construct level altitudes
    if z_levels_km is None:
        # Generate uniform grid: anchor at surface_altitude_km, then 1 km steps to top
        grid: list[float] = [float(surface_altitude_km)]
        next_int = float(np.floor(surface_altitude_km) + 1.0)
        while next_int < top_altitude_km:
            if next_int > surface_altitude_km + 1.0e-6:
                grid.append(next_int)
            next_int += 1.0
        if grid[-1] < top_altitude_km - 1.0e-6:
            grid.append(float(top_altitude_km))
        z_levels = np.array(grid, dtype=np.float64)
    else:
        z_in = np.asarray(z_levels_km, dtype=np.float64)
        if z_in.ndim != 1 or len(z_in) < 2:
            raise ValueError("z_levels_km must be a 1D sequence with at least 2 levels")
        if np.any(np.diff(z_in) <= 0.0):
            raise ValueError("Provided z_levels_km must be strictly increasing")

        # Truncate layers below surface_altitude_km
        z_valid = z_in[z_in >= surface_altitude_km - 1.0e-9]
        if len(z_valid) == 0:
            raise ValueError(
                f"All provided z_levels_km are below surface_altitude_km ({surface_altitude_km})"
            )

        # Ensure surface level is exactly surface_altitude_km
        if abs(z_valid[0] - surface_altitude_km) > 1.0e-6:
            z_levels = np.concatenate(([float(surface_altitude_km)], z_valid))
        else:
            z_valid[0] = float(surface_altitude_km)
            z_levels = z_valid

        # Truncate above top_altitude_km if needed
        z_levels = z_levels[z_levels <= top_altitude_km + 1.0e-9]
        if len(z_levels) < 2:
            raise ValueError(
                f"Less than 2 levels remain between surface {surface_altitude_km} and top {top_altitude_km}"
            )
        z_levels[-1] = min(z_levels[-1], float(top_altitude_km))

    # Interpolate temperature and pressure onto level boundaries
    t_levels, p_levels = interpolate_vira_profile(z_levels, z_raw, t_raw, p_raw)

    levels = AtmosphericLevels(
        z_km=z_levels,
        p_bar=p_levels,
        t_k=t_levels,
    )

    n_layers = levels.n_levels - 1
    z_bot = z_levels[:-1]
    z_top = z_levels[1:]
    p_bot = p_levels[:-1]
    p_top = p_levels[1:]
    t_bot = t_levels[:-1]
    t_top = t_levels[1:]

    # Layer midpoint geometric/arithmetic properties
    z_mid = 0.5 * (z_bot + z_top)
    t_mid = 0.5 * (t_bot + t_top)
    p_mid = np.exp(0.5 * (np.log(p_bot) + np.log(p_top)))  # geometric mean pressure
    dz = z_top - z_bot

    # Layer mean gravity bar{g}_k
    g_levels = venus_gravity(z_levels)
    g_mid = 0.5 * (g_levels[:-1] + g_levels[1:])

    # Strict hydrostatic column mass integration:
    # delta_m_k = (P_bot - P_top) / bar{g}_k, with P in Pa
    delta_p_pa = (p_bot - p_top) * BAR_TO_PA
    delta_m_kg_m2 = delta_p_pa / g_mid

    # Composition and trace gas volume mixing ratios
    scenario = trace_gas_scenario if trace_gas_scenario is not None else TraceGasScenario()
    vmr_profiles = scenario.build_vmr_profiles(z_mid)
    mean_mol_mass = scenario.mean_molecular_mass(vmr_profiles)

    # Molecular column density: delta_N_k = delta_m_k / bar{m}_k [molecules m^-2] * 1e-4 [cm^-2]
    delta_n_mol_cm2 = (delta_m_kg_m2 / mean_mol_mass) / M2_TO_CM2

    layers = AtmosphericLayers(
        z_mid_km=z_mid,
        p_mid_bar=p_mid,
        t_mid_k=t_mid,
        delta_z_km=dz,
        delta_m_kg_m2=delta_m_kg_m2,
        delta_n_mol_cm2=delta_n_mol_cm2,
        g_mid=g_mid,
        vmr=vmr_profiles,
    )

    total_m = float(np.sum(delta_m_kg_m2))
    total_n = float(np.sum(delta_n_mol_cm2))
    delta_p_total_pa = (p_levels[0] - p_levels[-1]) * BAR_TO_PA
    effective_g = float(delta_p_total_pa / total_m)

    return VenusAtmosphere(
        levels=levels,
        layers=layers,
        surface_altitude_km=float(z_levels[0]),
        surface_pressure_bar=float(p_levels[0]),
        surface_temperature_k=float(t_levels[0]),
        total_column_mass_kg_m2=total_m,
        total_column_molecules_cm2=total_n,
        effective_gravity_ms2=effective_g,
    )
