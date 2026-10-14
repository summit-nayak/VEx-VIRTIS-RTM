"""Aqueous sulfuric acid (H2SO4) complex refractive index interpolation (T260, DECISIONS.md D068).

Implements the SulfuricAcidRefractiveIndex interpolator based on authoritative
laboratory measurements (Palmer & Williams 1975) for 75 wt% aqueous H2SO4 at 300 K.
"""

from __future__ import annotations

import csv
from dataclasses import dataclass
import math
from pathlib import Path
from typing import Sequence
import numpy as np


DEFAULT_REFRACTIVE_INDEX_CSV = (
    Path(__file__).resolve().parent.parent
    / "data"
    / "aerosol"
    / "refractive_index"
    / "palmer_williams_1975_75wt.csv"
)


@dataclass(frozen=True)
class SulfuricAcidRefractiveIndex:
    """Complex refractive index model for aqueous sulfuric acid droplets.

    Provides interpolation of :math:`\\tilde{m}(\\lambda) = n(\\lambda) + i k(\\lambda)`
    as a function of wavelength (:math:`\\mu\\text{m}`) or wavenumber (:math:`\\text{cm}^{-1}`).

    Parameters
    ----------
    wavelengths_um : np.ndarray
        Tabulated wavelength grid in micrometers, shape (n_points,), strictly increasing.
    n : np.ndarray
        Real refractive index :math:`n(\\lambda) > 1.0`, shape (n_points,).
    k : np.ndarray
        Imaginary refractive index (absorption / extinction index) :math:`k(\\lambda) \\ge 0`,
        shape (n_points,).
    """

    wavelengths_um: np.ndarray
    n: np.ndarray
    k: np.ndarray

    def __post_init__(self) -> None:
        wl = np.asarray(self.wavelengths_um, dtype=np.float64)
        n_arr = np.asarray(self.n, dtype=np.float64)
        k_arr = np.asarray(self.k, dtype=np.float64)

        if wl.ndim != 1 or len(wl) < 2:
            raise ValueError(
                f"wavelengths_um must be a 1D array with at least 2 points; got shape {wl.shape}"
            )
        if n_arr.shape != wl.shape:
            raise ValueError(f"n shape {n_arr.shape} does not match wavelengths {wl.shape}")
        if k_arr.shape != wl.shape:
            raise ValueError(f"k shape {k_arr.shape} does not match wavelengths {wl.shape}")

        if np.any(np.diff(wl) <= 0.0):
            raise ValueError("wavelengths_um must be strictly increasing.")
        if np.any(np.isnan(wl)) or np.any(np.isinf(wl)):
            raise ValueError("wavelengths_um contains NaN or infinite values.")

        if np.any(np.isnan(n_arr)) or np.any(np.isinf(n_arr)):
            raise ValueError("Real refractive index n contains NaN or infinite values.")
        if np.any(n_arr <= 1.0):
            raise ValueError(f"Real refractive index n must be > 1.0; got min={n_arr.min()}")

        if np.any(np.isnan(k_arr)) or np.any(np.isinf(k_arr)):
            raise ValueError("Imaginary refractive index k contains NaN or infinite values.")
        if np.any(k_arr < 0.0):
            raise ValueError(f"Imaginary refractive index k must be non-negative; got min={k_arr.min()}")

        object.__setattr__(self, "wavelengths_um", np.ascontiguousarray(wl))
        object.__setattr__(self, "n", np.ascontiguousarray(n_arr))
        object.__setattr__(self, "k", np.ascontiguousarray(k_arr))

    @property
    def wavenumbers_cm_inv(self) -> np.ndarray:
        """Corresponding wavenumber grid in :math:`\\text{cm}^{-1}`."""
        return 1.0e4 / self.wavelengths_um

    @property
    def min_wavelength_um(self) -> float:
        """Minimum tabulated wavelength in :math:`\\mu\\text{m}`."""
        return float(self.wavelengths_um[0])

    @property
    def max_wavelength_um(self) -> float:
        """Maximum tabulated wavelength in :math:`\\mu\\text{m}`."""
        return float(self.wavelengths_um[-1])

    @property
    def min_wavenumber_cm_inv(self) -> float:
        """Minimum tabulated wavenumber in :math:`\\text{cm}^{-1}`."""
        return float(self.wavenumbers_cm_inv[-1])

    @property
    def max_wavenumber_cm_inv(self) -> float:
        """Maximum tabulated wavenumber in :math:`\\text{cm}^{-1}`."""
        return float(self.wavenumbers_cm_inv[0])

    @classmethod
    def from_arrays(
        cls,
        wavelengths_um: Sequence[float] | np.ndarray,
        n: Sequence[float] | np.ndarray,
        k: Sequence[float] | np.ndarray,
    ) -> SulfuricAcidRefractiveIndex:
        """Construct interpolator from parallel arrays."""
        return cls(
            wavelengths_um=np.asarray(wavelengths_um, dtype=np.float64),
            n=np.asarray(n, dtype=np.float64),
            k=np.asarray(k, dtype=np.float64),
        )

    @classmethod
    def from_csv(cls, path: Path | str) -> SulfuricAcidRefractiveIndex:
        """Load refractive index table from a CSV file.

        Expected CSV columns: wavelength_um, wavenumber_cm_inv, n, k (or wavelength_um, n, k).
        """
        p = Path(path)
        if not p.is_file():
            raise FileNotFoundError(f"Refractive index CSV file not found: {p}")

        wl_list: list[float] = []
        n_list: list[float] = []
        k_list: list[float] = []

        with open(p, "r", encoding="utf-8") as f:
            reader = csv.reader(f)
            header: list[str] | None = None
            for line in reader:
                if not line or not line[0].strip() or line[0].strip().startswith("#"):
                    continue
                if header is None:
                    header = [h.strip().lower() for h in line]
                    continue

                row_dict = {col: val.strip() for col, val in zip(header, line)}
                if "wavelength_um" in row_dict:
                    wl_val = float(row_dict["wavelength_um"])
                elif "wavenumber_cm_inv" in row_dict:
                    wl_val = 1.0e4 / float(row_dict["wavenumber_cm_inv"])
                else:
                    raise ValueError(f"CSV missing 'wavelength_um' or 'wavenumber_cm_inv': {header}")

                wl_list.append(wl_val)
                n_list.append(float(row_dict["n"]))
                k_list.append(float(row_dict["k"]))

        if len(wl_list) < 2:
            raise ValueError(f"CSV at {p} must contain at least 2 data rows; got {len(wl_list)}")

        wl = np.asarray(wl_list, dtype=np.float64)
        n_arr = np.asarray(n_list, dtype=np.float64)
        k_arr = np.asarray(k_list, dtype=np.float64)

        sort_idx = np.argsort(wl)
        return cls(wavelengths_um=wl[sort_idx], n=n_arr[sort_idx], k=k_arr[sort_idx])

    @classmethod
    def from_palmer_williams_1975(
        cls, path: Path | str | None = None
    ) -> SulfuricAcidRefractiveIndex:
        """Load nominal 75 wt% aqueous H2SO4 data from Palmer & Williams (1975)."""
        csv_path = Path(path) if path is not None else DEFAULT_REFRACTIVE_INDEX_CSV
        return cls.from_csv(csv_path)

    def interpolate(
        self,
        wavelength_um: float | Sequence[float] | np.ndarray | None = None,
        wavenumber_cm_inv: float | Sequence[float] | np.ndarray | None = None,
        allow_extrapolation: bool = False,
    ) -> complex | np.ndarray:
        """Interpolate the complex refractive index :math:`\\tilde{m} = n + i k`.

        Parameters
        ----------
        wavelength_um : float | Sequence[float] | np.ndarray, optional
            Wavelength(s) in micrometers (:math:`\\mu\\text{m}`).
        wavenumber_cm_inv : float | Sequence[float] | np.ndarray, optional
            Wavenumber(s) in :math:`\\text{cm}^{-1}`.
        allow_extrapolation : bool, optional
            If False (default), raises ValueError for out-of-bounds queries.
            If True, clamps extrapolation to endpoint values.

        Returns
        -------
        complex | np.ndarray
            Interpolated complex refractive index :math:`n + i k` (complex scalar or
            complex128 array). Strictly guarantees :math:`k \\ge 0`.
        """
        n_interp, k_interp, is_scalar = self.evaluate(
            wavelength_um=wavelength_um,
            wavenumber_cm_inv=wavenumber_cm_inv,
            allow_extrapolation=allow_extrapolation,
        )

        if is_scalar:
            return complex(float(n_interp[0]), float(k_interp[0]))

        return n_interp + 1j * k_interp

    def evaluate(
        self,
        wavelength_um: float | Sequence[float] | np.ndarray | None = None,
        wavenumber_cm_inv: float | Sequence[float] | np.ndarray | None = None,
        allow_extrapolation: bool = False,
    ) -> tuple[np.ndarray, np.ndarray, bool]:
        """Interpolate real and imaginary parts of the refractive index.

        Returns
        -------
        tuple[np.ndarray, np.ndarray, bool]
            (n_interp, k_interp, is_scalar)
        """
        if wavelength_um is not None and wavenumber_cm_inv is not None:
            raise ValueError("Provide either wavelength_um or wavenumber_cm_inv, not both.")
        if wavelength_um is None and wavenumber_cm_inv is None:
            raise ValueError("Must provide either wavelength_um or wavenumber_cm_inv.")

        if wavelength_um is not None:
            is_scalar = np.isscalar(wavelength_um)
            wl_q = np.atleast_1d(np.asarray(wavelength_um, dtype=np.float64))
        else:
            is_scalar = np.isscalar(wavenumber_cm_inv)
            wn_q = np.atleast_1d(np.asarray(wavenumber_cm_inv, dtype=np.float64))
            if np.any(wn_q <= 0.0):
                raise ValueError("wavenumber_cm_inv must be strictly positive.")
            wl_q = 1.0e4 / wn_q

        if np.any(np.isnan(wl_q)) or np.any(np.isinf(wl_q)):
            raise ValueError("Query wavelengths contain NaN or infinite values.")

        min_wl = self.min_wavelength_um
        max_wl = self.max_wavelength_um

        out_of_bounds = (wl_q < min_wl) | (wl_q > max_wl)
        if np.any(out_of_bounds):
            if not allow_extrapolation:
                bad_wl = wl_q[out_of_bounds]
                raise ValueError(
                    f"Wavelength query out of bounds [{min_wl:.4f}, {max_wl:.4f}] um: "
                    f"min requested={bad_wl.min():.4f} um, max requested={bad_wl.max():.4f} um."
                )
            # Safe clamping
            wl_eval = np.clip(wl_q, min_wl, max_wl)
        else:
            wl_eval = wl_q

        n_interp = np.interp(wl_eval, self.wavelengths_um, self.n)

        # For imaginary part k, interpolate log10(k) when strictly positive,
        # fallback to linear interpolation if zeros present.
        if np.all(self.k > 0.0):
            log_k = np.log10(self.k)
            log_k_interp = np.interp(wl_eval, self.wavelengths_um, log_k)
            k_interp = 10.0**log_k_interp
        else:
            k_interp = np.interp(wl_eval, self.wavelengths_um, self.k)

        # Strict non-negativity preservation
        k_interp = np.maximum(0.0, k_interp)

        return n_interp, k_interp, is_scalar
