"""Mie scattering integration engine for multimodal Venus aerosols (T260, DECISIONS.md D068).

Implements:
  - Single-particle electromagnetic scattering via the Bohren-Huffman (BHMIE) algorithm;
  - Polydisperse integration over arbitrary ModalSizeDistribution models;
  - Generation of modal cross-sections, single-scattering albedos, and Level-C Legendre phase moments.
"""

from __future__ import annotations

from dataclasses import dataclass
import math
from typing import Callable, Sequence
import numpy as np
from scipy.integrate import trapezoid

from venus_rt.aerosol.data_models import ModalSizeDistribution


# Conversion factor from um^2 to cm^2
UM2_TO_CM2: float = 1.0e-8


@dataclass(frozen=True)
class ModalOpticalProperties:
    """Integrated optical properties for a polydisperse droplet size distribution.

    Parameters
    ----------
    wavelength_um : float
        Wavelength in micrometers (:math:`\\mu\\text{m}`).
    c_ext_cm2 : float
        Modal extinction cross section per particle [:math:`\\text{cm}^2`].
    c_sca_cm2 : float
        Modal scattering cross section per particle [:math:`\\text{cm}^2`].
    c_abs_cm2 : float
        Modal absorption cross section per particle [:math:`\\text{cm}^2`].
    omega0 : float
        Modal single-scattering albedo :math:`\\omega_0 = C_{\\text{sca}} / C_{\\text{ext}} \\in [0, 1]`.
    asymmetry_g : float
        Scattering-weighted asymmetry factor :math:`g = \\langle \\cos\\theta \\rangle \\in [-1, 1]`.
    phase_moments : np.ndarray
        Legendre expansion moments :math:`\\chi_l` in Level C convention (:math:`\\chi_0 = 1.0`, :math:`\\chi_1 = 3g`),
        shape (n_moments,).
    """

    wavelength_um: float
    c_ext_cm2: float
    c_sca_cm2: float
    c_abs_cm2: float
    omega0: float
    asymmetry_g: float
    phase_moments: np.ndarray

    def __post_init__(self) -> None:
        pm = np.asarray(self.phase_moments, dtype=np.float64)
        if pm.ndim != 1 or len(pm) < 1:
            raise ValueError("phase_moments must be a 1D array with at least 1 moment.")
        if not math.isclose(pm[0], 1.0, abs_tol=1e-5):
            raise ValueError(f"phase_moments[0] must be normalized to 1.0; got {pm[0]}")
        object.__setattr__(self, "phase_moments", np.ascontiguousarray(pm))


def bhmie_single_particle(
    x: float,
    m: complex | float,
) -> tuple[float, float, float]:
    """Compute single-particle Mie efficiencies and asymmetry parameter via Bohren-Huffman.

    Based on the standard BHMIE algorithm (Bohren & Huffman 1983, Chapter 4 and Appendix A).

    Parameters
    ----------
    x : float
        Size parameter :math:`x = 2\\pi r / \\lambda`, strictly positive.
    m : complex | float
        Relative complex refractive index :math:`m = n + i k` (:math:`n > 1.0, k \\ge 0`).

    Returns
    -------
    tuple[float, float, float]
        (q_ext, q_sca, g):
        - q_ext: Extinction efficiency factor :math:`Q_{\\text{ext}}`;
        - q_sca: Scattering efficiency factor :math:`Q_{\\text{sca}}`;
        - g: Asymmetry parameter :math:`g = \\langle \\cos\\theta \\rangle`.
    """
    dx = float(x)
    if dx <= 0.0 or not math.isfinite(dx):
        raise ValueError(f"Size parameter x must be a positive finite float; got {dx}")

    refrel = complex(m.real, abs(m.imag))
    if refrel.real <= 0.0:
        raise ValueError(f"Real part of refractive index must be strictly positive; got {refrel.real}")

    # Extreme small particle Rayleigh limit (x < 1e-4)
    if dx < 1.0e-4:
        m2 = refrel * refrel
        factor = (m2 - 1.0) / (m2 + 2.0)
        qsca = (8.0 / 3.0) * (dx**4) * abs(factor) ** 2
        qabs = 4.0 * dx * factor.imag
        qext = qsca + qabs
        return float(qext), float(qsca), 0.0

    # Truncation limit following Wiscombe (1980) criterion
    xstop = dx + 4.0 * (dx ** (1.0 / 3.0)) + 2.0
    nstop = int(xstop)

    y = dx * refrel
    ymx = max(abs(y), dx)
    nmx = int(max(xstop, ymx)) + 15

    # Downward recurrence for logarithmic derivative D_n(y)
    d = np.zeros(nmx, dtype=complex)
    for n in range(nmx - 1, 0, -1):
        rn = float(n)
        d[n - 1] = (rn / y) - 1.0 / (d[n] + rn / y)

    # Riccati-Bessel upward recurrences
    psi0 = math.cos(dx)
    psi1 = math.sin(dx)
    chi0 = -math.sin(dx)
    chi1 = math.cos(dx)
    apsi0 = psi0
    apsi1 = psi1
    xi1 = apsi1 - 1j * chi1

    qsca = 0.0
    qext = 0.0

    an_list: list[complex] = [0.0] * (nstop + 2)
    bn_list: list[complex] = [0.0] * (nstop + 2)

    for n in range(1, nstop + 1):
        dn = float(n)
        rn = dn
        psi = (2.0 * dn - 1.0) * psi1 / dx - psi0
        chi = (2.0 * dn - 1.0) * chi1 / dx - chi0
        apsi = psi
        xi = apsi - 1j * chi

        # Mie coefficients a_n and b_n
        d_val = d[n - 1]
        term1 = d_val / refrel + rn / dx
        an = (term1 * apsi - apsi1) / (term1 * xi - xi1)

        term2 = refrel * d_val + rn / dx
        bn = (term2 * apsi - apsi1) / (term2 * xi - xi1)

        an_list[n] = an
        bn_list[n] = bn

        weight = 2.0 * rn + 1.0
        qsca += weight * (abs(an) ** 2 + abs(bn) ** 2)
        qext += weight * (an.real + bn.real)

        psi0 = psi1
        psi1 = psi
        apsi1 = psi1
        chi0 = chi1
        chi1 = chi
        xi1 = apsi1 - 1j * chi1

    scale = 2.0 / (dx * dx)
    qsca *= scale
    qext *= scale

    # Numerical guarantee: Qsca cannot exceed Qext for passive medium
    if qsca > qext:
        qsca = qext

    # Asymmetry factor g
    g_sum = 0.0
    for n in range(1, nstop):
        rn = float(n)
        g_sum += (rn * (rn + 2.0) / (rn + 1.0)) * (
            an_list[n] * np.conj(an_list[n + 1]) + bn_list[n] * np.conj(bn_list[n + 1])
        ).real
        g_sum += ((2.0 * rn + 1.0) / (rn * (rn + 1.0))) * (an_list[n] * np.conj(bn_list[n])).real

    g_sum += (
        (2.0 * float(nstop) + 1.0) / (float(nstop) * (float(nstop) + 1.0))
    ) * (an_list[nstop] * np.conj(bn_list[nstop])).real

    g = (4.0 / (dx * dx * qsca)) * g_sum if qsca > 0.0 else 0.0
    g = float(np.clip(g, -1.0, 1.0))

    return float(qext), float(qsca), g


def compute_modal_optical_properties(
    wavelength_um: float,
    m: complex | float,
    mode: ModalSizeDistribution,
    n_radii: int = 200,
    n_moments: int = 16,
    single_particle_mie_fn: Callable[[float, complex], tuple[float, float, float]] | None = None,
) -> ModalOpticalProperties:
    """Compute integrated optical cross sections and phase moments for a droplet size distribution.

    Integrates single-particle Mie efficiencies over the log-normal droplet size distribution.

    Parameters
    ----------
    wavelength_um : float
        Wavelength in micrometers (:math:`\\mu\\text{m}`).
    m : complex | float
        Complex refractive index :math:`n + i k` at `wavelength_um`.
    mode : ModalSizeDistribution
        Modal particle size distribution.
    n_radii : int, optional
        Number of quadrature radius nodes (default 200).
    n_moments : int, optional
        Number of Legendre phase expansion moments (default 16).
    single_particle_mie_fn : Callable, optional
        Optional callable (x, m) -> (qext, qsca, g) to override single-particle Mie calculation
        (defaults to `bhmie_single_particle`).

    Returns
    -------
    ModalOpticalProperties
        Integrated modal optical properties (cross-sections in cm^2, omega0, asymmetry g, and moments).
    """
    wl = float(wavelength_um)
    if wl <= 0.0 or not math.isfinite(wl):
        raise ValueError(f"Wavelength must be positive finite float; got {wl}")
    if n_radii < 10:
        raise ValueError(f"n_radii must be >= 10; got {n_radii}")
    if n_moments < 1:
        raise ValueError(f"n_moments must be >= 1; got {n_moments}")

    mie_calc = single_particle_mie_fn if single_particle_mie_fn is not None else bhmie_single_particle

    # Construct robust logarithmic integration grid over size distribution
    s = mode.ln_sigma_g
    r_min = max(1.0e-4, mode.r_g * math.exp(-5.0 * s))
    r_max = mode.r_g * math.exp(3.0 * (s**2) + 5.0 * s)
    r_grid = np.geomspace(r_min, r_max, n_radii)

    # Size parameters x = 2*pi*r / lambda
    x_grid = (2.0 * math.pi * r_grid) / wl

    # Single-particle efficiencies and asymmetry factors
    q_ext = np.zeros(n_radii, dtype=np.float64)
    q_sca = np.zeros(n_radii, dtype=np.float64)
    g_arr = np.zeros(n_radii, dtype=np.float64)

    for j, xj in enumerate(x_grid):
        q_ext[j], q_sca[j], g_arr[j] = mie_calc(xj, m)

    # Single-particle geometric cross section [cm^2]
    sigma_geom_cm2 = np.pi * (r_grid**2) * UM2_TO_CM2

    # Single-particle cross sections [cm^2]
    c_ext_r = q_ext * sigma_geom_cm2
    c_sca_r = q_sca * sigma_geom_cm2

    # Size distribution weights dn/dr
    dn_dr = mode.evaluate_dn_dr(r_grid)

    # Integrate over size distribution using trapezoidal quadrature
    norm = trapezoid(dn_dr, r_grid)
    if norm <= 0.0 or not math.isfinite(norm):
        raise RuntimeError("Size distribution integral normalization failed (zero or non-finite).")

    c_ext = trapezoid(c_ext_r * dn_dr, r_grid) / norm
    c_sca = trapezoid(c_sca_r * dn_dr, r_grid) / norm

    # Absorption cross section
    c_abs = max(0.0, c_ext - c_sca)

    # Single-scattering albedo
    omega0 = float(np.clip(c_sca / c_ext, 0.0, 1.0)) if c_ext > 0.0 else 0.0

    # Scattering-weighted asymmetry factor
    denom_sca = trapezoid(c_sca_r * dn_dr, r_grid)
    if denom_sca > 0.0:
        g_eff = float(trapezoid(c_sca_r * g_arr * dn_dr, r_grid) / denom_sca)
        g_eff = float(np.clip(g_eff, -1.0, 1.0))
    else:
        g_eff = 0.0

    # Generate Level C Legendre phase expansion moments (chi_0 = 1.0, chi_1 = 3*g)
    pm = np.zeros(n_moments, dtype=np.float64)
    pm[0] = 1.0
    for l in range(1, n_moments):
        pm[l] = (2.0 * l + 1.0) * (g_eff**l)

    return ModalOpticalProperties(
        wavelength_um=wl,
        c_ext_cm2=float(c_ext),
        c_sca_cm2=float(c_sca),
        c_abs_cm2=float(c_abs),
        omega0=omega0,
        asymmetry_g=g_eff,
        phase_moments=pm,
    )
