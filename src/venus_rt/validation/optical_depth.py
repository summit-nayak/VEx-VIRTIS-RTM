"""Elementary Beer-Lambert attenuation kernel (V0.1, CLAUDE.md §8).

This is the single piece of this module that touches radiative-transfer
vocabulary at all, so it is kept in its own file for easy audit.
`beer_lambert_transmittance` is the pure mathematical form
``exp(-optical_depth)`` underlying the zero-optical-depth limit
(tau -> 0 => transmittance -> 1) and optically-thick limit
(tau -> inf => transmittance -> 0) invariants. It is an elementary
mathematical fact (CLAUDE.md §3 stage 1), not a radiative-transfer solver:
it carries no notion of atmospheric layers, scattering, emission or
boundary conditions, and must not be mistaken for one (CLAUDE.md §4
development hierarchy — do not build on this file to skip ahead to
scattering/thermal/multilayer RT before those stages are reached).
"""

from __future__ import annotations

import numpy as np


def beer_lambert_transmittance(optical_depth):
    """Return ``exp(-optical_depth)``, element-wise.

    `optical_depth` must be >= 0 (a negative optical depth has no physical
    meaning here); raises `ValueError` otherwise.
    """
    tau = np.asarray(optical_depth, dtype=float)
    if np.any(tau < 0):
        raise ValueError("optical_depth must be >= 0")
    return np.exp(-tau)
