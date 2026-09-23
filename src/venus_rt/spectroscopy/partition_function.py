"""Tabulated partition function Q(T) with linear interpolation and no
extrapolation (T140, SPECTROSCOPY_SPEC.md §6.2, DECISIONS.md D053).

A generic, immutable table: it knows nothing about TIPS files, HITEMP or
any particular isotopologue. The caller supplies the temperature nodes
and Q values (in production, one TIPS2025 file per isotopologue; in
tests, synthetic analytic fixtures).

Interpolation is LINEAR in T between adjacent nodes (the T130 baseline).
It is exact at the nodes and for Q linear in T. For a nonlinear Q(T) it
carries an interpolation error of order ``h^2 |Q''| / 8`` for node
spacing ``h``. T140 quantifies this error separately from any
spectroscopy-equation error. A temperature outside
``[T_min, T_max]`` raises `ValueError`; nothing is ever extrapolated.
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np

__all__ = ["PartitionFunctionTable"]


@dataclass(frozen=True)
class PartitionFunctionTable:
    """Q(T) on a strictly increasing temperature grid.

    Attributes
    ----------
    temperature_grid_k : numpy.ndarray, shape ``(n,)``, read-only
        Strictly increasing, finite, ``> 0`` K, ``n >= 2``.
    q_values : numpy.ndarray, shape ``(n,)``, read-only
        Finite, ``> 0`` (dimensionless).
    """

    temperature_grid_k: np.ndarray
    q_values: np.ndarray

    def __post_init__(self):
        T = np.array(self.temperature_grid_k, dtype=float, copy=True)
        Q = np.array(self.q_values, dtype=float, copy=True)
        if T.ndim != 1 or Q.ndim != 1:
            raise ValueError("temperature_grid_k and q_values must be 1-D")
        if T.shape != Q.shape:
            raise ValueError(f"temperature_grid_k and q_values must have the same length, got {T.shape} vs {Q.shape}")
        if T.shape[0] < 2:
            raise ValueError("a partition-function table needs at least two nodes")
        if not (np.all(np.isfinite(T)) and np.all(np.isfinite(Q))):
            raise ValueError("temperature_grid_k and q_values must be finite")
        if np.any(T <= 0.0):
            raise ValueError("temperature_grid_k must be > 0 K")
        if np.any(np.diff(T) <= 0.0):
            raise ValueError("temperature_grid_k must be strictly increasing (no implicit sorting)")
        if np.any(Q <= 0.0):
            raise ValueError("q_values must be > 0")
        T.setflags(write=False)
        Q.setflags(write=False)
        object.__setattr__(self, "temperature_grid_k", T)
        object.__setattr__(self, "q_values", Q)

    @property
    def t_min_k(self) -> float:
        return float(self.temperature_grid_k[0])

    @property
    def t_max_k(self) -> float:
        return float(self.temperature_grid_k[-1])

    def q(self, temperature_k) -> np.ndarray:
        """Linearly interpolated Q at `temperature_k` (scalar or 1-D).

        Raises `ValueError` for non-finite temperatures or any temperature
        outside ``[t_min_k, t_max_k]``. Returns a read-only array of the
        input's shape (0-d for scalar input)."""
        T = np.array(temperature_k, dtype=float, copy=True)
        if T.ndim > 1:
            raise ValueError("temperature_k must be a scalar or 1-D")
        if not np.all(np.isfinite(T)):
            raise ValueError("temperature_k must be finite")
        if np.any(T < self.t_min_k) or np.any(T > self.t_max_k):
            raise ValueError(
                f"temperature outside the tabulated range [{self.t_min_k}, {self.t_max_k}] K -- "
                "partition functions are never extrapolated"
            )
        out = np.array(np.interp(T, self.temperature_grid_k, self.q_values), dtype=float)
        out.setflags(write=False)
        return out
