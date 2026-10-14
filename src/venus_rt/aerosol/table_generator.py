"""Aerosol optical lookup table generation engine (T260, DECISIONS.md D068).

Generates precomputed modal optical lookup tables containing extinction cross-sections,
scattering cross-sections, single-scattering albedos, and Legendre expansion moments
across arbitrary wavenumber/wavelength grids for multimodal Venus cloud models.
"""

from __future__ import annotations

from pathlib import Path
from typing import Sequence
import numpy as np

from venus_rt.aerosol.data_models import AerosolLookupTable, ModalSizeDistribution
from venus_rt.aerosol.mie import compute_modal_optical_properties
from venus_rt.aerosol.refractive_index import SulfuricAcidRefractiveIndex


def generate_aerosol_lookup_table(
    wavenumbers_cm_inv: Sequence[float] | np.ndarray,
    refractive_index: SulfuricAcidRefractiveIndex,
    modes: Sequence[ModalSizeDistribution],
    output_path: Path | str | None = None,
    n_radii: int = 200,
    n_moments: int = 16,
) -> AerosolLookupTable:
    """Generate a precomputed aerosol optical lookup table across a spectral grid.

    Parameters
    ----------
    wavenumbers_cm_inv : Sequence[float] | np.ndarray
        Spectral wavenumber grid in :math:`\\text{cm}^{-1}`, shape (n_spec,), strictly increasing.
    refractive_index : SulfuricAcidRefractiveIndex
        Complex refractive index model providing :math:`\\tilde{m}(\\nu) = n + i k`.
    modes : Sequence[ModalSizeDistribution]
        List of droplet modal size distributions to integrate.
    output_path : Path | str, optional
        Optional filesystem path to save the generated `.npz` archive.
    n_radii : int, optional
        Number of quadrature radius nodes for size distribution integration (default 200).
    n_moments : int, optional
        Number of Legendre phase expansion moments (default 16).

    Returns
    -------
    AerosolLookupTable
        Precomputed lookup table instance matching the AerosolLookupTable schema.
    """
    wn = np.asarray(wavenumbers_cm_inv, dtype=np.float64)
    if wn.ndim != 1 or len(wn) == 0:
        raise ValueError("wavenumbers_cm_inv must be a non-empty 1D array.")
    if np.any(np.diff(wn) <= 0.0):
        raise ValueError("wavenumbers_cm_inv must be strictly increasing.")
    if not modes:
        raise ValueError("At least one ModalSizeDistribution must be provided.")

    n_spec = len(wn)
    wl = 1.0e4 / wn  # Wavelengths in micrometers

    # Pre-allocate dictionary conforming to AerosolLookupTable schema
    table_data: dict[str, np.ndarray] = {
        "wavenumbers_cm_inv": wn,
        "wavelengths_um": wl,
    }

    modal_ext: dict[str, np.ndarray] = {}
    modal_sca: dict[str, np.ndarray] = {}
    modal_pm: dict[str, np.ndarray] = {}

    for mode in modes:
        cext_arr = np.zeros(n_spec, dtype=np.float64)
        csca_arr = np.zeros(n_spec, dtype=np.float64)
        pm_arr = np.zeros((n_spec, n_moments), dtype=np.float64)

        for i, (wn_val, wl_val) in enumerate(zip(wn, wl)):
            m_val = refractive_index.interpolate(wavelength_um=wl_val)
            props = compute_modal_optical_properties(
                wavelength_um=wl_val,
                m=m_val,
                mode=mode,
                n_radii=n_radii,
                n_moments=n_moments,
            )
            cext_arr[i] = props.c_ext_cm2
            csca_arr[i] = props.c_sca_cm2
            pm_arr[i, :] = props.phase_moments

        m_name = mode.name
        table_data[f"c_ext_{m_name}"] = cext_arr
        table_data[f"c_sca_{m_name}"] = csca_arr
        table_data[f"pm_{m_name}"] = pm_arr

        modal_ext[m_name] = cext_arr
        modal_sca[m_name] = csca_arr
        modal_pm[m_name] = pm_arr

    # If requested, save to compressed .npz archive
    if output_path is not None:
        p = Path(output_path)
        p.parent.mkdir(parents=True, exist_ok=True)
        np.savez_compressed(p, **table_data)

    return AerosolLookupTable(
        wavenumbers_cm_inv=wn,
        wavelengths_um=wl,
        modal_cross_sections_ext_cm2=modal_ext,
        modal_cross_sections_sca_cm2=modal_sca,
        modal_phase_moments=modal_pm,
    )
