"""Aerosol and cloud microphysical data models (T260, DECISIONS.md D068).

Provides immutable, strictly validated data structures representing:
  - Modal particle size distributions (Log-Normal) with exact analytic moments;
  - Layer-discretized aerosol optical properties (extinction, single-scattering albedo,
    and Legendre phase moments);
  - Aerosol optical lookup tables for runtime interpolation.
"""

from __future__ import annotations

from dataclasses import dataclass, field
import math
from pathlib import Path
from typing import Any, Mapping
import numpy as np


@dataclass(frozen=True)
class ModalSizeDistribution:
    """Log-normal aerosol particle size distribution for a distinct cloud mode.

    The continuous number distribution is parameterized as:
    .. math::
        n(r) = \\frac{N}{\\sqrt{2\\pi} \\ln\\sigma_g\\, r} \\exp\\left(-\\frac{(\\ln r - \\ln r_g)^2}{2\\ln^2\\sigma_g}\\right)

    Effective radius :math:`r_{\\text{eff}}` and effective variance :math:`v_{\\text{eff}}`
    are derived analytically following Hansen & Travis (1974):
    .. math::
        r_{\\text{eff}} = \\frac{\\langle r^3 \\rangle}{\\langle r^2 \\rangle} = r_g \\exp\\left(\\frac{5}{2} \\ln^2\\sigma_g\\right)
        v_{\\text{eff}} = \\frac{\\langle r^4 \\rangle \\langle r^2 \\rangle}{\\langle r^3 \\rangle^2} - 1 = \\exp(\\ln^2\\sigma_g) - 1

    Parameters
    ----------
    name : str
        Descriptive identifier (e.g. 'mode_1', 'mode_2', 'mode_3').
    r_g : float
        Geometric mean radius in micrometers (:math:`\\mu\\text{m}`), strictly positive.
    sigma_g : float
        Geometric standard deviation (dimensionless), strictly greater than 1.0.
    """

    name: str
    r_g: float
    sigma_g: float

    def __post_init__(self) -> None:
        if not isinstance(self.name, str) or not self.name.strip():
            raise ValueError("Modal size distribution name must be a non-empty string.")

        try:
            r_g_val = float(self.r_g)
            sigma_g_val = float(self.sigma_g)
        except (TypeError, ValueError) as exc:
            raise ValueError(f"r_g and sigma_g must be finite numbers: {exc}") from exc

        if not math.isfinite(r_g_val) or r_g_val <= 0.0:
            raise ValueError(f"Geometric mean radius r_g must be strictly positive; got {r_g_val}")
        if not math.isfinite(sigma_g_val) or sigma_g_val <= 1.0:
            raise ValueError(
                f"Geometric standard deviation sigma_g must be strictly greater than 1.0; got {sigma_g_val}"
            )

        object.__setattr__(self, "r_g", r_g_val)
        object.__setattr__(self, "sigma_g", sigma_g_val)

    @property
    def ln_sigma_g(self) -> float:
        """Natural logarithm of the geometric standard deviation :math:`s = \\ln\\sigma_g`."""
        return math.log(self.sigma_g)

    @property
    def r_eff(self) -> float:
        """Effective radius :math:`r_{\\text{eff}}` in micrometers (:math:`\\mu\\text{m}`).

        Defined as :math:`\\langle r^3 \\rangle / \\langle r^2 \\rangle = r_g \\exp(2.5 \\ln^2\\sigma_g)`.
        """
        return self.r_g * math.exp(2.5 * (self.ln_sigma_g**2))

    @property
    def v_eff(self) -> float:
        """Effective variance :math:`v_{\\text{eff}}` (dimensionless).

        Defined as :math:`\\exp(\\ln^2\\sigma_g) - 1`.
        """
        return math.exp(self.ln_sigma_g**2) - 1.0

    @property
    def r_mean(self) -> float:
        """Number-mean radius :math:`\\langle r \\rangle` in micrometers (:math:`\\mu\\text{m}`)."""
        return self.r_g * math.exp(0.5 * (self.ln_sigma_g**2))

    @property
    def r_area(self) -> float:
        """Area-weighted mean radius :math:`\\sqrt{\\langle r^2 \\rangle}` in micrometers (:math:`\\mu\\text{m}`)."""
        return self.r_g * math.exp(self.ln_sigma_g**2)

    @property
    def r_volume(self) -> float:
        """Volume-weighted mean radius :math:`\\langle r^3 \\rangle^{1/3}` in micrometers (:math:`\\mu\\text{m}`)."""
        return self.r_g * math.exp(1.5 * (self.ln_sigma_g**2))

    def moment(self, k: int | float, n_tot: float = 1.0) -> float:
        """Compute the exact analytic k-th moment of the size distribution.

        .. math::
            \\langle r^k \\rangle = n_{\\text{tot}} \\cdot r_g^k \\exp\\left(\\frac{k^2 \\ln^2\\sigma_g}{2}\\right)

        Parameters
        ----------
        k : int | float
            Order of the moment (:math:`k \\ge 0`).
        n_tot : float, optional
            Total number density scaling factor (default 1.0).

        Returns
        -------
        float
            Analytic k-th moment.
        """
        if k < 0:
            raise ValueError(f"Moment order k must be non-negative; got {k}")
        if n_tot < 0.0:
            raise ValueError(f"Total number density n_tot must be non-negative; got {n_tot}")

        return float(n_tot * (self.r_g**k) * math.exp(0.5 * (k**2) * (self.ln_sigma_g**2)))

    def evaluate_dn_dr(self, r_um: np.ndarray | float, n_tot: float = 1.0) -> np.ndarray | float:
        """Evaluate the differential particle size distribution :math:`dn/dr` [particles :math:`\\mu\\text{m}^{-1}`].

        Parameters
        ----------
        r_um : np.ndarray | float
            Radius values in micrometers (:math:`\\mu\\text{m}`).
        n_tot : float, optional
            Total particle concentration [particles :math:`\\text{cm}^{-3}`] (default 1.0).

        Returns
        -------
        np.ndarray | float
            Differential number density at the requested radii.
        """
        is_scalar = np.isscalar(r_um)
        r = np.asarray(r_um, dtype=np.float64)

        if np.any(r < 0.0):
            raise ValueError("Particle radii r_um must be non-negative.")

        s = self.ln_sigma_g
        norm = n_tot / (math.sqrt(2.0 * math.pi) * s)

        # Handle r <= 0 gracefully by setting density to 0.0
        with np.errstate(divide="ignore", invalid="ignore"):
            valid = r > 0.0
            log_ratio = np.where(valid, np.log(r / self.r_g), 0.0)
            res = np.where(
                valid,
                (norm / r) * np.exp(-0.5 * (log_ratio / s) ** 2),
                0.0,
            )

        return float(res) if is_scalar else res

    @classmethod
    def mode_1(cls) -> ModalSizeDistribution:
        """Nominal Mode 1 (fine haze) size distribution (Esposito et al. 1983; Pollack et al. 1980)."""
        return cls(name="mode_1", r_g=0.15, sigma_g=1.45)

    @classmethod
    def mode_2(cls) -> ModalSizeDistribution:
        """Nominal Mode 2 (main cloud droplets) size distribution (Esposito et al. 1983; Pollack et al. 1980)."""
        return cls(name="mode_2", r_g=1.05, sigma_g=1.21)

    @classmethod
    def mode_2_prime(cls) -> ModalSizeDistribution:
        """Nominal Mode 2' (intermediate mode) size distribution (Esposito et al. 1983)."""
        return cls(name="mode_2_prime", r_g=1.40, sigma_g=1.23)

    @classmethod
    def mode_3(cls) -> ModalSizeDistribution:
        """Nominal Mode 3 (large particles) size distribution (Esposito et al. 1983; Pollack et al. 1980)."""
        return cls(name="mode_3", r_g=3.65, sigma_g=1.28)


@dataclass(frozen=True)
class AerosolLayerProperties:
    """Discretized aerosol optical properties for atmospheric layers.

    Designed to couple directly with radiative transfer multiple-scattering solvers
    (e.g. Korkin multilayer GSIT, T250).

    Parameters
    ----------
    delta_tau_ext : np.ndarray
        Layer aerosol extinction optical depth :math:`\\Delta\\tau_{\\text{aer}, k} \\ge 0`.
        Shape (n_layers,) or (n_layers, n_channels).
    omega0 : np.ndarray
        Layer aerosol single-scattering albedo :math:`\\omega_{0, k} \\in [0, 1]`.
        Shape must match `delta_tau_ext`.
    phase_moments : np.ndarray
        Legendre expansion moments :math:`\\chi_l` in Level C convention (:math:`\\chi_0 = 1.0`).
        Shape (n_layers, n_moments) or (n_layers, n_channels, n_moments).
    """

    delta_tau_ext: np.ndarray
    omega0: np.ndarray
    phase_moments: np.ndarray

    def __post_init__(self) -> None:
        tau = np.asarray(self.delta_tau_ext, dtype=np.float64)
        w0 = np.asarray(self.omega0, dtype=np.float64)
        pm = np.asarray(self.phase_moments, dtype=np.float64)

        if tau.ndim not in (1, 2):
            raise ValueError(f"delta_tau_ext must be 1D or 2D; got shape {tau.shape}")
        if w0.shape != tau.shape:
            raise ValueError(
                f"omega0 shape {w0.shape} does not match delta_tau_ext shape {tau.shape}"
            )
        if pm.ndim != tau.ndim + 1:
            raise ValueError(
                f"phase_moments must have ndim = delta_tau_ext.ndim + 1; "
                f"got {pm.ndim} vs {tau.ndim + 1}"
            )
        if pm.shape[:-1] != tau.shape:
            raise ValueError(
                f"phase_moments leading dimensions {pm.shape[:-1]} do not match {tau.shape}"
            )
        if pm.shape[-1] < 1:
            raise ValueError("phase_moments must have at least 1 moment (l=0).")

        if np.any(np.isnan(tau)) or np.any(np.isinf(tau)):
            raise ValueError("delta_tau_ext contains NaN or infinite values.")
        if np.any(tau < 0.0):
            raise ValueError("delta_tau_ext must be non-negative everywhere.")

        if np.any(np.isnan(w0)) or np.any(np.isinf(w0)):
            raise ValueError("omega0 contains NaN or infinite values.")
        if np.any(w0 < 0.0) or np.any(w0 > 1.0):
            raise ValueError(
                f"omega0 must be bounded in [0.0, 1.0]; got min={w0.min()}, max={w0.max()}"
            )

        if np.any(np.isnan(pm)) or np.any(np.isinf(pm)):
            raise ValueError("phase_moments contains NaN or infinite values.")

        # Check normalization chi_0 == 1.0
        chi_0 = pm[..., 0]
        if not np.allclose(chi_0, 1.0, atol=1e-5):
            raise ValueError(
                f"phase_moments[..., 0] must be normalized to 1.0 (Level C); "
                f"max deviation={np.max(np.abs(chi_0 - 1.0))}"
            )

        object.__setattr__(self, "delta_tau_ext", np.ascontiguousarray(tau))
        object.__setattr__(self, "omega0", np.ascontiguousarray(w0))
        object.__setattr__(self, "phase_moments", np.ascontiguousarray(pm))

    @property
    def n_layers(self) -> int:
        """Number of atmospheric layers."""
        return self.delta_tau_ext.shape[0]

    @property
    def n_moments(self) -> int:
        """Number of Legendre expansion moments."""
        return self.phase_moments.shape[-1]

    @property
    def delta_tau_sca(self) -> np.ndarray:
        """Layer aerosol scattering optical depth :math:`\\Delta\\tau_{\\text{sca}} = \\Delta\\tau_{\\text{ext}} \\cdot \\omega_0`."""
        return self.delta_tau_ext * self.omega0

    @property
    def delta_tau_abs(self) -> np.ndarray:
        """Layer aerosol absorption optical depth :math:`\\Delta\\tau_{\\text{abs}} = \\Delta\\tau_{\\text{ext}} \\cdot (1 - \\omega_0)`."""
        return self.delta_tau_ext * (1.0 - self.omega0)

    @property
    def asymmetry_g(self) -> np.ndarray:
        """Layer asymmetry parameter :math:`g = \\chi_1 / 3`."""
        if self.n_moments < 2:
            raise ValueError("At least 2 moments required to compute asymmetry parameter g.")
        return self.phase_moments[..., 1] / 3.0


@dataclass(frozen=True)
class AerosolLookupTable:
    """Precomputed aerosol optical properties lookup table over a spectral grid.

    Holds precomputed modal extinction cross-sections, scattering cross-sections,
    and Legendre expansion moments for each cloud particle mode.

    Parameters
    ----------
    wavenumbers_cm_inv : np.ndarray
        Spectral wavenumber grid in :math:`\\text{cm}^{-1}`, shape (n_spec,), strictly increasing.
    wavelengths_um : np.ndarray
        Corresponding wavelength grid in :math:`\\mu\\text{m}`, shape (n_spec,).
    modal_cross_sections_ext_cm2 : Mapping[str, np.ndarray]
        Extinction cross section :math:`C_{\\text{ext}, i}(\\nu)` in :math:`\\text{cm}^2`, shape (n_spec,).
    modal_cross_sections_sca_cm2 : Mapping[str, np.ndarray]
        Scattering cross section :math:`C_{\\text{sca}, i}(\\nu)` in :math:`\\text{cm}^2`, shape (n_spec,).
    modal_phase_moments : Mapping[str, np.ndarray]
        Legendre expansion moments :math:`\\chi_{l, i}(\\nu)`, shape (n_spec, n_moments).
    """

    wavenumbers_cm_inv: np.ndarray
    wavelengths_um: np.ndarray
    modal_cross_sections_ext_cm2: Mapping[str, np.ndarray]
    modal_cross_sections_sca_cm2: Mapping[str, np.ndarray]
    modal_phase_moments: Mapping[str, np.ndarray]

    def __post_init__(self) -> None:
        wn = np.asarray(self.wavenumbers_cm_inv, dtype=np.float64)
        wl = np.asarray(self.wavelengths_um, dtype=np.float64)

        if wn.ndim != 1 or len(wn) == 0:
            raise ValueError("wavenumbers_cm_inv must be a non-empty 1D array.")
        if wl.shape != wn.shape:
            raise ValueError(
                f"wavelengths_um shape {wl.shape} does not match wavenumbers {wn.shape}"
            )
        if np.any(np.diff(wn) <= 0.0):
            raise ValueError("wavenumbers_cm_inv must be strictly increasing.")

        n_spec = len(wn)
        modes = set(self.modal_cross_sections_ext_cm2.keys())
        if not modes:
            raise ValueError("Lookup table must contain at least one aerosol mode.")

        ext_clean: dict[str, np.ndarray] = {}
        sca_clean: dict[str, np.ndarray] = {}
        pm_clean: dict[str, np.ndarray] = {}

        for m in modes:
            if m not in self.modal_cross_sections_sca_cm2:
                raise KeyError(f"Mode '{m}' missing from modal_cross_sections_sca_cm2.")
            if m not in self.modal_phase_moments:
                raise KeyError(f"Mode '{m}' missing from modal_phase_moments.")

            cext = np.asarray(self.modal_cross_sections_ext_cm2[m], dtype=np.float64)
            csca = np.asarray(self.modal_cross_sections_sca_cm2[m], dtype=np.float64)
            cpm = np.asarray(self.modal_phase_moments[m], dtype=np.float64)

            if cext.shape != (n_spec,):
                raise ValueError(
                    f"Mode '{m}' C_ext shape {cext.shape} does not match (n_spec={n_spec},)"
                )
            if csca.shape != (n_spec,):
                raise ValueError(
                    f"Mode '{m}' C_sca shape {csca.shape} does not match (n_spec={n_spec},)"
                )
            if cpm.ndim != 2 or cpm.shape[0] != n_spec:
                raise ValueError(
                    f"Mode '{m}' phase moments shape {cpm.shape} must be (n_spec={n_spec}, n_moments)"
                )
            if np.any(cext < 0.0) or np.any(csca < 0.0):
                raise ValueError(f"Mode '{m}' cross sections must be non-negative.")
            if np.any(csca > cext + 1e-12):
                raise ValueError(f"Mode '{m}' C_sca exceeds C_ext (unphysical).")

            ext_clean[m] = np.ascontiguousarray(cext)
            sca_clean[m] = np.ascontiguousarray(csca)
            pm_clean[m] = np.ascontiguousarray(cpm)

        object.__setattr__(self, "wavenumbers_cm_inv", np.ascontiguousarray(wn))
        object.__setattr__(self, "wavelengths_um", np.ascontiguousarray(wl))
        object.__setattr__(self, "modal_cross_sections_ext_cm2", ext_clean)
        object.__setattr__(self, "modal_cross_sections_sca_cm2", sca_clean)
        object.__setattr__(self, "modal_phase_moments", pm_clean)

    @classmethod
    def from_npz(cls, path_or_data: Path | str | Mapping[str, Any]) -> AerosolLookupTable:
        """Load lookup table from an .npz file or dictionary stub.

        Parameters
        ----------
        path_or_data : Path | str | Mapping[str, Any]
            Path to .npz file, or dictionary containing table arrays.

        Returns
        -------
        AerosolLookupTable
            Initialized immutable lookup table instance.
        """
        if isinstance(path_or_data, (str, Path)):
            p = Path(path_or_data)
            if not p.is_file():
                raise FileNotFoundError(f"Aerosol lookup table file not found: {p}")
            data = np.load(p)
        else:
            data = path_or_data

        wn = np.asarray(data["wavenumbers_cm_inv"], dtype=np.float64)
        if "wavelengths_um" in data:
            wl = np.asarray(data["wavelengths_um"], dtype=np.float64)
        else:
            wl = 10000.0 / wn

        # Extract modes from keys
        modes = set()
        for k in data.keys():
            if k.startswith("c_ext_"):
                modes.add(k[len("c_ext_") :])

        if not modes:
            # Fallback if stored as nested dicts
            if "modal_cross_sections_ext_cm2" in data:
                return cls(
                    wavenumbers_cm_inv=wn,
                    wavelengths_um=wl,
                    modal_cross_sections_ext_cm2=data["modal_cross_sections_ext_cm2"],
                    modal_cross_sections_sca_cm2=data["modal_cross_sections_sca_cm2"],
                    modal_phase_moments=data["modal_phase_moments"],
                )
            raise KeyError("No modal cross sections found in data archive.")

        ext_dict = {m: np.asarray(data[f"c_ext_{m}"], dtype=np.float64) for m in modes}
        sca_dict = {m: np.asarray(data[f"c_sca_{m}"], dtype=np.float64) for m in modes}
        pm_dict = {m: np.asarray(data[f"pm_{m}"], dtype=np.float64) for m in modes}

        return cls(
            wavenumbers_cm_inv=wn,
            wavelengths_um=wl,
            modal_cross_sections_ext_cm2=ext_dict,
            modal_cross_sections_sca_cm2=sca_dict,
            modal_phase_moments=pm_dict,
        )

    def interpolate(
        self,
        wavenumber_cm_inv: float | np.ndarray | None = None,
        wavelength_um: float | np.ndarray | None = None,
    ) -> dict[str, dict[str, np.ndarray]]:
        """Linearly interpolate modal optical properties at requested spectral coordinate(s).

        Parameters
        ----------
        wavenumber_cm_inv : float | np.ndarray, optional
            Wavenumber(s) in cm^-1.
        wavelength_um : float | np.ndarray, optional
            Wavelength(s) in micrometers.

        Returns
        -------
        dict[str, dict[str, np.ndarray]]
            Dictionary mapping mode name -> dict with keys:
            'c_ext_cm2', 'c_sca_cm2', 'omega0', 'phase_moments'.
        """
        if wavenumber_cm_inv is not None:
            q = np.atleast_1d(np.asarray(wavenumber_cm_inv, dtype=np.float64))
            ref_grid = self.wavenumbers_cm_inv
        elif wavelength_um is not None:
            wl_q = np.atleast_1d(np.asarray(wavelength_um, dtype=np.float64))
            q = 10000.0 / wl_q
            ref_grid = self.wavenumbers_cm_inv
        else:
            raise ValueError("Either wavenumber_cm_inv or wavelength_um must be provided.")

        result: dict[str, dict[str, np.ndarray]] = {}

        for m, cext in self.modal_cross_sections_ext_cm2.items():
            csca = self.modal_cross_sections_sca_cm2[m]
            cpm = self.modal_phase_moments[m]

            cext_interp = np.interp(q, ref_grid, cext)
            csca_interp = np.interp(q, ref_grid, csca)

            # Avoid division by zero for single scattering albedo
            with np.errstate(divide="ignore", invalid="ignore"):
                w0_interp = np.where(cext_interp > 0.0, csca_interp / cext_interp, 0.0)
            w0_interp = np.clip(w0_interp, 0.0, 1.0)

            n_mom = cpm.shape[1]
            pm_interp = np.zeros((len(q), n_mom), dtype=np.float64)
            for l_idx in range(n_mom):
                pm_interp[:, l_idx] = np.interp(q, ref_grid, cpm[:, l_idx])

            # Ensure chi_0 = 1.0
            pm_interp[:, 0] = 1.0

            result[m] = {
                "c_ext_cm2": cext_interp,
                "c_sca_cm2": csca_interp,
                "omega0": w0_interp,
                "phase_moments": pm_interp,
            }

        return result
