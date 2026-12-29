"""Venus Continuum Absorption (CIA) and Far-Wing Opacity Interface (T210, D062).

Provides empirical and parameterized collision-induced absorption (CIA) and
far-wing continuum opacity models for the dense lower atmosphere of Venus
(0–40 km), supporting the near-infrared surface transparency windows (1.02,
1.10, 1.18, and 1.74 µm).

The continuum optical depth is computed using the strict hydrostatic column
density formulation:
    \\Delta\\tau_{cont, k}(\\nu) = k_{cont}(\\nu, T_k) * d_{CO2, k} * (\\Delta N_{CO2, k} / n_0)
where d_{CO2, k} is the CO2 density in amagats, \\Delta N_{CO2, k} is the molecular
column density [molecules cm^-2], and n_0 is the Loschmidt number (density at STP).
"""

from __future__ import annotations

import abc
from dataclasses import dataclass
from typing import Mapping, Optional, Sequence, Union
import numpy as np
import numpy.typing as npt

from venus_rt.atmosphere.data_models import AtmosphericLayers
from venus_rt.physics.constants import (
    BOLTZMANN_CONSTANT_J_PER_K,
)

# Reference conditions defining 1 amagat:
# Standard temperature: T0 = 273.15 K
# Standard pressure: P0 = 101325.0 Pa = 1.01325 bar
STANDARD_TEMPERATURE_K: float = 273.15
STANDARD_PRESSURE_BAR: float = 1.01325
STANDARD_PRESSURE_PA: float = 101325.0

# Loschmidt constant / 1 amagat number density derived from exact SI defining constants:
# n0 = P0 / (k_B * T0)
# P0 = 101325.0 Pa, k_B = 1.380649e-23 J/K, T0 = 273.15 K
AMAGAT_DENSITY_MOLECULES_PER_M3: float = STANDARD_PRESSURE_PA / (
    BOLTZMANN_CONSTANT_J_PER_K * STANDARD_TEMPERATURE_K
)  # ~2.686780111798444e25 molecules / m^3

AMAGAT_DENSITY_MOLECULES_PER_CM3: float = AMAGAT_DENSITY_MOLECULES_PER_M3 * 1.0e-6
# ~2.6867801117984436e19 molecules / cm^3


@dataclass(frozen=True)
class WindowContinuumSpec:
    """Specification of empirical continuum absorption in a spectral window.

    Parameters
    ----------
    name : str
        Human-readable window identifier (e.g. '1.18um').
    wavenumber_min_cm_inv : float
        Lower wavenumber bound [cm^-1], inclusive.
    wavenumber_max_cm_inv : float
        Upper wavenumber bound [cm^-1], inclusive.
    k_cont_cm_inv_amagat_sq : float
        Reference continuum absorption coefficient [cm^-1 amagat^-2].
    temp_exponent : float
        Temperature scaling exponent eta in (T_ref / T)^eta. Default is 0.0
        (temperature-independent).
    t_ref_k : float
        Reference temperature [K] for temperature scaling. Default is 296.0 K.
    """

    name: str
    wavenumber_min_cm_inv: float
    wavenumber_max_cm_inv: float
    k_cont_cm_inv_amagat_sq: float
    temp_exponent: float = 0.0
    t_ref_k: float = 296.0

    def __post_init__(self) -> None:
        if self.wavenumber_min_cm_inv >= self.wavenumber_max_cm_inv:
            raise ValueError(
                f"Window '{self.name}': wavenumber_min_cm_inv ({self.wavenumber_min_cm_inv}) "
                f"must be strictly less than wavenumber_max_cm_inv ({self.wavenumber_max_cm_inv})"
            )
        if self.k_cont_cm_inv_amagat_sq < 0.0:
            raise ValueError(
                f"Window '{self.name}': k_cont_cm_inv_amagat_sq must be non-negative; "
                f"got {self.k_cont_cm_inv_amagat_sq}"
            )
        if self.t_ref_k <= 0.0:
            raise ValueError(
                f"Window '{self.name}': t_ref_k must be strictly positive; got {self.t_ref_k}"
            )


class ContinuumModel(abc.ABC):
    """Abstract base class for Venus continuum absorption models."""

    @abc.abstractmethod
    def evaluate_k_cont(
        self,
        wavenumber_cm_inv: npt.NDArray[np.float64],
        temperature_k: npt.NDArray[np.float64],
    ) -> npt.NDArray[np.float64]:
        """Evaluate continuum absorption coefficient k_cont [cm^-1 amagat^-2].

        Parameters
        ----------
        wavenumber_cm_inv : npt.NDArray[np.float64]
            Spectral coordinates in cm^-1, shape (n_wavenumbers,).
        temperature_k : npt.NDArray[np.float64]
            Atmospheric layer temperatures in Kelvin, shape (n_layers,).

        Returns
        -------
        k_cont : npt.NDArray[np.float64]
            Continuum absorption coefficients [cm^-1 amagat^-2], shape (n_layers, n_wavenumbers).
        """
        ...


class WindowedEmpiricalContinuumModel(ContinuumModel):
    """Continuum model applying empirical coefficients within discrete windows.

    Applies strict window masking: evaluates k_cont inside each defined window
    [wavenumber_min_cm_inv, wavenumber_max_cm_inv], and returns 0.0 outside all
    windows.
    """

    def __init__(
        self,
        windows: Sequence[WindowContinuumSpec],
        default_k_cont: float = 0.0,
    ) -> None:
        """Initialize windowed empirical continuum model.

        Parameters
        ----------
        windows : Sequence[WindowContinuumSpec]
            List of spectral window specifications.
        default_k_cont : float
            Continuum coefficient outside defined windows [cm^-1 amagat^-2].
            Default is 0.0 (strict window masking).
        """
        if default_k_cont < 0.0:
            raise ValueError(f"default_k_cont must be non-negative; got {default_k_cont}")
        self._windows = tuple(windows)
        self._default_k_cont = float(default_k_cont)

    @property
    def windows(self) -> tuple[WindowContinuumSpec, ...]:
        """Defined spectral windows."""
        return self._windows

    def evaluate_k_cont(
        self,
        wavenumber_cm_inv: npt.NDArray[np.float64],
        temperature_k: npt.NDArray[np.float64],
    ) -> npt.NDArray[np.float64]:
        """Evaluate continuum absorption coefficients [cm^-1 amagat^-2]."""
        wn = np.asarray(wavenumber_cm_inv, dtype=np.float64)
        t = np.asarray(temperature_k, dtype=np.float64)

        if wn.ndim != 1:
            raise ValueError(f"wavenumber_cm_inv must be 1D; got shape {wn.shape}")
        if t.ndim != 1:
            raise ValueError(f"temperature_k must be 1D; got shape {t.shape}")
        if np.any(t <= 0.0):
            raise ValueError("All layer temperatures must be strictly positive")

        n_layers = len(t)
        n_wn = len(wn)

        # Initialize to default_k_cont (0.0 for strict window masking)
        k_cont = np.full((n_layers, n_wn), self._default_k_cont, dtype=np.float64)

        for win in self._windows:
            mask = (wn >= win.wavenumber_min_cm_inv) & (wn <= win.wavenumber_max_cm_inv)
            if not np.any(mask):
                continue

            # Temperature scaling: (T_ref / T)^eta
            if win.temp_exponent == 0.0:
                scale_t = np.ones(n_layers, dtype=np.float64)
            else:
                scale_t = (win.t_ref_k / t) ** win.temp_exponent

            k_val = win.k_cont_cm_inv_amagat_sq * scale_t
            k_cont[:, mask] = k_val[:, np.newaxis]

        return k_cont


class Bezard2011ContinuumModel(WindowedEmpiricalContinuumModel):
    """Bézard et al. (2011, Icarus 216, 173–183) Venus continuum baseline.

    Spectral windows and empirical coefficients:
      - 1.02 µm [9700.0, 9900.0 cm^-1]: 0.50e-9 cm^-1 amagat^-2 (Bézard 2011 / DLR)
      - 1.10 µm [8950.0, 9200.0 cm^-1]: 0.70e-9 cm^-1 amagat^-2 (SPICAV-IR best fit)
      - 1.18 µm [8400.0, 8600.0 cm^-1]: 0.70e-9 cm^-1 amagat^-2 (SPICAV-IR best fit)
      - 1.74 µm [5650.0, 5850.0 cm^-1]: 5.50e-9 cm^-1 amagat^-2 (Marcq 2008 / Bézard 2009)

    Strict window masking: returns 0.0 outside these windows.
    """

    def __init__(self, temp_exponent: float = 0.0, t_ref_k: float = 296.0) -> None:
        windows = (
            WindowContinuumSpec(
                name="1.74um",
                wavenumber_min_cm_inv=5650.0,
                wavenumber_max_cm_inv=5850.0,
                k_cont_cm_inv_amagat_sq=5.50e-9,
                temp_exponent=temp_exponent,
                t_ref_k=t_ref_k,
            ),
            WindowContinuumSpec(
                name="1.18um",
                wavenumber_min_cm_inv=8400.0,
                wavenumber_max_cm_inv=8600.0,
                k_cont_cm_inv_amagat_sq=0.70e-9,
                temp_exponent=temp_exponent,
                t_ref_k=t_ref_k,
            ),
            WindowContinuumSpec(
                name="1.10um",
                wavenumber_min_cm_inv=8950.0,
                wavenumber_max_cm_inv=9200.0,
                k_cont_cm_inv_amagat_sq=0.70e-9,
                temp_exponent=temp_exponent,
                t_ref_k=t_ref_k,
            ),
            WindowContinuumSpec(
                name="1.02um",
                wavenumber_min_cm_inv=9700.0,
                wavenumber_max_cm_inv=9900.0,
                k_cont_cm_inv_amagat_sq=0.50e-9,
                temp_exponent=temp_exponent,
                t_ref_k=t_ref_k,
            ),
        )
        super().__init__(windows=windows, default_k_cont=0.0)


class Fedorova2015ContinuumModel(WindowedEmpiricalContinuumModel):
    """Fedorova et al. (2015, PSS 113-114, 66–77) Maxwell Montes continuum.

    Spectral windows and empirical coefficients:
      - 1.02 µm [9700.0, 9900.0 cm^-1]: 0.50e-9 cm^-1 amagat^-2 (nominal)
      - 1.10 µm [8950.0, 9200.0 cm^-1]: 0.45e-9 cm^-1 amagat^-2 (SPICAV-IR nominal)
      - 1.18 µm [8400.0, 8600.0 cm^-1]: 0.40e-9 cm^-1 amagat^-2 (SPICAV-IR nominal)
      - 1.74 µm [5650.0, 5850.0 cm^-1]: 5.50e-9 cm^-1 amagat^-2 (Marcq 2008 / Bézard 2009)

    Strict window masking: returns 0.0 outside these windows.
    """

    def __init__(self, temp_exponent: float = 0.0, t_ref_k: float = 296.0) -> None:
        windows = (
            WindowContinuumSpec(
                name="1.74um",
                wavenumber_min_cm_inv=5650.0,
                wavenumber_max_cm_inv=5850.0,
                k_cont_cm_inv_amagat_sq=5.50e-9,
                temp_exponent=temp_exponent,
                t_ref_k=t_ref_k,
            ),
            WindowContinuumSpec(
                name="1.18um",
                wavenumber_min_cm_inv=8400.0,
                wavenumber_max_cm_inv=8600.0,
                k_cont_cm_inv_amagat_sq=0.40e-9,
                temp_exponent=temp_exponent,
                t_ref_k=t_ref_k,
            ),
            WindowContinuumSpec(
                name="1.10um",
                wavenumber_min_cm_inv=8950.0,
                wavenumber_max_cm_inv=9200.0,
                k_cont_cm_inv_amagat_sq=0.45e-9,
                temp_exponent=temp_exponent,
                t_ref_k=t_ref_k,
            ),
            WindowContinuumSpec(
                name="1.02um",
                wavenumber_min_cm_inv=9700.0,
                wavenumber_max_cm_inv=9900.0,
                k_cont_cm_inv_amagat_sq=0.50e-9,
                temp_exponent=temp_exponent,
                t_ref_k=t_ref_k,
            ),
        )
        super().__init__(windows=windows, default_k_cont=0.0)


class ConstantScalingContinuumModel(ContinuumModel):
    """Uniform scalar continuum coefficient for retrieval state vector exploration.

    Applies a constant k_cont across all queried wavenumbers, or optionally
    restricted to a specific spectral window with strict window masking.
    """

    def __init__(
        self,
        k_cont_cm_inv_amagat_sq: float,
        temp_exponent: float = 0.0,
        t_ref_k: float = 296.0,
        wavenumber_min_cm_inv: Optional[float] = None,
        wavenumber_max_cm_inv: Optional[float] = None,
    ) -> None:
        if k_cont_cm_inv_amagat_sq < 0.0:
            raise ValueError(
                f"k_cont_cm_inv_amagat_sq must be non-negative; got {k_cont_cm_inv_amagat_sq}"
            )
        if t_ref_k <= 0.0:
            raise ValueError(f"t_ref_k must be strictly positive; got {t_ref_k}")

        if (wavenumber_min_cm_inv is not None and wavenumber_max_cm_inv is None) or (
            wavenumber_min_cm_inv is None and wavenumber_max_cm_inv is not None
        ):
            raise ValueError(
                "wavenumber_min_cm_inv and wavenumber_max_cm_inv must either both be specified or both None"
            )
        if (
            wavenumber_min_cm_inv is not None
            and wavenumber_max_cm_inv is not None
            and wavenumber_min_cm_inv >= wavenumber_max_cm_inv
        ):
            raise ValueError(
                f"wavenumber_min_cm_inv ({wavenumber_min_cm_inv}) must be less than "
                f"wavenumber_max_cm_inv ({wavenumber_max_cm_inv})"
            )

        self.k_cont_cm_inv_amagat_sq = float(k_cont_cm_inv_amagat_sq)
        self.temp_exponent = float(temp_exponent)
        self.t_ref_k = float(t_ref_k)
        self.wavenumber_min_cm_inv = wavenumber_min_cm_inv
        self.wavenumber_max_cm_inv = wavenumber_max_cm_inv

    def evaluate_k_cont(
        self,
        wavenumber_cm_inv: npt.NDArray[np.float64],
        temperature_k: npt.NDArray[np.float64],
    ) -> npt.NDArray[np.float64]:
        """Evaluate uniform continuum absorption coefficient [cm^-1 amagat^-2]."""
        wn = np.asarray(wavenumber_cm_inv, dtype=np.float64)
        t = np.asarray(temperature_k, dtype=np.float64)

        if wn.ndim != 1:
            raise ValueError(f"wavenumber_cm_inv must be 1D; got shape {wn.shape}")
        if t.ndim != 1:
            raise ValueError(f"temperature_k must be 1D; got shape {t.shape}")
        if np.any(t <= 0.0):
            raise ValueError("All layer temperatures must be strictly positive")

        n_layers = len(t)
        n_wn = len(wn)

        if self.temp_exponent == 0.0:
            scale_t = np.ones(n_layers, dtype=np.float64)
        else:
            scale_t = (self.t_ref_k / t) ** self.temp_exponent

        k_val = self.k_cont_cm_inv_amagat_sq * scale_t

        if self.wavenumber_min_cm_inv is None or self.wavenumber_max_cm_inv is None:
            # Applies across all wavenumbers
            return np.repeat(k_val[:, np.newaxis], n_wn, axis=1)

        # Window restricted
        k_cont = np.zeros((n_layers, n_wn), dtype=np.float64)
        mask = (wn >= self.wavenumber_min_cm_inv) & (wn <= self.wavenumber_max_cm_inv)
        k_cont[:, mask] = k_val[:, np.newaxis]
        return k_cont


class CalibratedWindowContinuumModel(ContinuumModel):
    """Calibrated Venus lower atmosphere continuum and gaseous wing opacity model.

    Provides core window transparency and wing opacity scaling matching Venus Express
    VIRTIS-M observations for:
    - 1.02 µm window (Band 0, ~9766 cm^-1, k_core ~ 0.50e-9)
    - 1.10 µm window (Band 8, ~9080 cm^-1, k_core ~ 0.48e-9)
    - 1.18 µm window (Bands 14-19, ~8450 cm^-1, k_core ~ 0.38e-9)
    """

    def __init__(
        self,
        k_core: Optional[float] = None,
        wn_center: Optional[float] = None,
        window: Optional[str] = None,
    ) -> None:
        self.window = window
        if window is not None:
            w_str = window.lower().replace(" ", "").replace("µ", "u")
            if "1.02" in w_str:
                self.k_core = 0.50e-9 if k_core is None else float(k_core)
                self.wn_center = 9766.0 if wn_center is None else float(wn_center)
                self._window_type = "1.02um"
            elif "1.10" in w_str:
                self.k_core = 0.48e-9 if k_core is None else float(k_core)
                self.wn_center = 9080.0 if wn_center is None else float(wn_center)
                self._window_type = "1.10um"
            elif "1.18" in w_str:
                self.k_core = 0.38e-9 if k_core is None else float(k_core)
                self.wn_center = 8450.0 if wn_center is None else float(wn_center)
                self._window_type = "1.18um"
            else:
                raise ValueError(f"Unsupported window identifier: '{window}' (expected 1.02um, 1.10um, or 1.18um)")
        else:
            self.k_core = 0.38e-9 if k_core is None else float(k_core)
            self.wn_center = 8450.0 if wn_center is None else float(wn_center)
            # Infer window type if wn_center is custom
            if self.wn_center > 9400.0:
                self._window_type = "1.02um"
            elif self.wn_center > 8800.0:
                self._window_type = "1.10um"
            else:
                self._window_type = "1.18um"

    @classmethod
    def for_window(cls, window_name: str) -> CalibratedWindowContinuumModel:
        """Create a calibrated model instance configured for a specific window ('1.02um', '1.10um', '1.18um')."""
        return cls(window=window_name)

    def evaluate_k_cont(
        self,
        wavenumber_cm_inv: npt.NDArray[np.float64],
        temperature_k: npt.NDArray[np.float64],
    ) -> npt.NDArray[np.float64]:
        wn = np.asarray(wavenumber_cm_inv, dtype=np.float64)
        t = np.asarray(temperature_k, dtype=np.float64)
        delta = wn - self.wn_center

        if self._window_type == "1.02um":
            # 1.02 µm window: wings rise symmetrically into 0.97 µm and 1.05 µm bands
            wing = 0.55e-9 * (np.abs(delta) / 160.0) ** 1.6
        elif self._window_type == "1.10um":
            # 1.10 µm window: wings rise into 1.05 µm and 1.13 µm CO2 absorption bands
            wing = 0.60e-9 * (np.abs(delta) / 150.0) ** 1.6
        else:
            # 1.18 µm window: asymmetric wing opacity (steeper on 1.20 µm low-frequency side)
            wing = np.where(
                delta > 0,
                0.47e-9 * (np.maximum(delta, 0.0) / 176.0) ** 1.5,
                0.95e-9 * (np.abs(delta) / 169.0) ** 1.8,
            )

        k_profile = np.clip(self.k_core + wing, 0.20e-9, 2.5e-9)
        return np.tile(k_profile, (len(t), 1))


def compute_layer_amagat_density(
    pressure_bar: Union[float, npt.NDArray[np.float64]],
    temperature_k: Union[float, npt.NDArray[np.float64]],
    x_co2: Union[float, npt.NDArray[np.float64]] = 1.0,
) -> Union[float, npt.NDArray[np.float64]]:
    """Compute gas density in amagat units under the ideal gas equation of state.

    The amagat density of a constituent is defined as:
        d = X * (P / P0) * (T0 / T)
    where P0 = 1.01325 bar and T0 = 273.15 K.

    Parameters
    ----------
    pressure_bar : float or array-like
        Layer pressure in bar.
    temperature_k : float or array-like
        Layer temperature in Kelvin.
    x_co2 : float or array-like
        Volume mixing ratio of the absorbing gas (default is 1.0 for pure gas).

    Returns
    -------
    d_amagat : float or np.ndarray
        Density in amagat units (1 amagat = 2.68678e19 molecules cm^-3).
    """
    p = np.asarray(pressure_bar, dtype=np.float64)
    t = np.asarray(temperature_k, dtype=np.float64)
    x = np.asarray(x_co2, dtype=np.float64)

    if np.any(p < 0.0):
        raise ValueError("Pressure must be non-negative")
    if np.any(t <= 0.0):
        raise ValueError("Temperature must be strictly positive")
    if np.any(x < 0.0) or np.any(x > 1.0):
        raise ValueError("Volume mixing ratio x_co2 must be between 0.0 and 1.0")

    # Analytic ratio: (P / P0) * (T0 / T) * x_co2
    density_amagat = (p / STANDARD_PRESSURE_BAR) * (STANDARD_TEMPERATURE_K / t) * x

    if np.ndim(pressure_bar) == 0 and np.ndim(temperature_k) == 0 and np.ndim(x_co2) == 0:
        return float(density_amagat)
    return density_amagat


def compute_continuum_optical_depth(
    layers: AtmosphericLayers,
    wavenumber_cm_inv: npt.NDArray[np.float64],
    model: Optional[ContinuumModel] = None,
) -> npt.NDArray[np.float64]:
    """Compute continuum absorption optical depth for each atmospheric layer.

    Evaluates layer optical depths using the strict hydrostatic column density
    formulation:
        \\Delta\\tau_{cont, k}(\\nu) = k_{cont}(\\nu, T_k) * d_{CO2, k} * (\\Delta N_{CO2, k} / n_0)

    where:
      - k_{cont}(\\nu, T_k) is the binary absorption coefficient [cm^-1 amagat^-2],
      - d_{CO2, k} is the layer CO2 density in amagats [amagat],
      - \\Delta N_{CO2, k} is the layer CO2 molecular column density [molecules cm^-2],
      - n_0 is the Loschmidt number (density at STP, ~2.68678e19 molecules cm^-3).

    Parameters
    ----------
    layers : AtmosphericLayers
        Discretized atmospheric layers object (from T200).
    wavenumber_cm_inv : npt.NDArray[np.float64]
        1D array of spectral coordinates [cm^-1], shape (n_wavenumbers,).
    model : Optional[ContinuumModel]
        Continuum model to evaluate. If None, defaults to Bezard2011ContinuumModel.

    Returns
    -------
    delta_tau_cont : npt.NDArray[np.float64]
        Array of continuum absorption optical depths of shape (n_layers, n_wavenumbers).
    """
    if model is None:
        model = Bezard2011ContinuumModel()

    wn = np.asarray(wavenumber_cm_inv, dtype=np.float64)
    if wn.ndim != 1:
        raise ValueError(f"wavenumber_cm_inv must be 1-dimensional; got shape {wn.shape}")

    n_layers = layers.n_layers
    n_wn = len(wn)

    # 1. Determine CO2 mixing ratio and molecular column density
    if "CO2" in layers.vmr:
        x_co2 = layers.vmr["CO2"]
        delta_n_co2_cm2 = layers.delta_n_species_cm2("CO2")
    else:
        # Default nominal Venus CO2 abundance if not mapped
        x_co2 = 0.965
        delta_n_co2_cm2 = layers.delta_n_mol_cm2 * x_co2

    # 2. Compute layer amagat density: d_CO2,k [amagat]
    d_co2_amagat = compute_layer_amagat_density(
        pressure_bar=layers.p_mid_bar,
        temperature_k=layers.t_mid_k,
        x_co2=x_co2,
    )

    # 3. Evaluate k_cont(nu, T_k) [cm^-1 amagat^-2], shape (n_layers, n_wavenumbers)
    k_cont = model.evaluate_k_cont(wn, layers.t_mid_k)

    # 4. Strict hydrostatic layer column depth:
    # factor = d_CO2,k * (delta_N_CO2,k / n0) [cm * amagat]
    # delta_tau = k_cont [cm^-1 amagat^-2] * factor [cm amagat] = dimensionless
    column_factor = d_co2_amagat * (delta_n_co2_cm2 / AMAGAT_DENSITY_MOLECULES_PER_CM3)

    delta_tau_cont = k_cont * column_factor[:, np.newaxis]
    return delta_tau_cont
