"""Element-layer optical-depth grid for the Korkin single-layer benchmark
(T030E, TASK_QUEUE.md).

Coordinate convention (T030, DECISIONS.md D011/D017 -- the same convention
already restated by T030C/T030D, made concrete here since this module
introduces the actual `tau` axis those modules only anticipated):

    tau = 0       TOA (top of atmosphere)
    tau = tau0    BOA (bottom of atmosphere)
    tau increases monotonically from TOA to BOA (downward)

This is the standard atmosphere-anchored convention (BENCHMARK_SPEC.md
Section 1, "Coordinate/sign convention"; paper Section 3.5-3.6) and is
DELIBERATELY THE OPPOSITE of T020's `absorbing_slab_intensity`
boundary-anchored convention (DECISIONS.md D009). This module does not
import, extend, or otherwise depend on `venus_rt.rt.absorbing_slab`, and
does not import `venus_rt.rt.korkin_single_layer.quadrature` or
`legendre` either -- it is a pure vertical-grid module, consumed by later
T030 subtasks (T030I, T030L onward), not the other way around.

-------------------------------------------------------------------------
Grid construction (TASK_QUEUE.md T030E instruction 2/4 -- derived from
the published mathematical convention and the frozen benchmark
specification, not from the upstream `korkins/gsit` repository's array
layout, which was not consulted for this module's design)
-------------------------------------------------------------------------

The homogeneous atmosphere (total optical depth `tau0`) is split into
`nlr` element layers of *equal* thickness `dtau = tau0 / nlr`
(BENCHMARK_SPEC.md Section 1, "Angular discretization requirements":
"Vertical (optical-depth) integration by splitting the homogeneous
atmosphere into `nlr` element layers of equal thickness `dtau`", citing
paper Section 2.3.3/3.6.1). This gives `nlr + 1` layer *boundaries*
(interfaces):

    tau_boundaries[0]   = 0        (TOA)
    tau_boundaries[i]   = i * dtau
    tau_boundaries[nlr] = tau0     (BOA)

and `nlr` layer *thicknesses*, `layer_thickness[i] = tau_boundaries[i+1]
- tau_boundaries[i]`, layer `i` running from `tau_boundaries[i]` (its
TOA-side interface) to `tau_boundaries[i+1]` (its BOA-side interface) for
`i = 0 .. nlr-1` -- i.e. layer `0` is the TOA-most element layer, layer
`nlr-1` the BOA-most one. This indexing was chosen because it matches the
natural TOA-to-BOA reading order of `tau_boundaries` itself, not because
any upstream source uses it.

Boundaries are constructed via `numpy.linspace(0.0, tau0, nlr + 1)`
rather than by repeated addition of `dtau` (i.e. NOT `i * dtau` computed
via a cumulative-sum loop): NumPy's `linspace` is documented to set its
first and last output elements to exactly the requested `start`/`stop`
values (not merely to within floating-point rounding of them), which
gives the TOA/BOA boundary-exactness identities below *by construction*
rather than as an approximate, tolerance-guarded property -- a choice
documented in DECISIONS.md D017 together with the alternative it avoids
(repeated addition, which offers no such guarantee for the last element
and would need its own closure-tolerance test instead of an exact one).

**Layer centers are deliberately NOT implemented in this module.**
Neither BENCHMARK_SPEC.md nor the mathematical source cited above (paper
Section 2.3.3/3.6.1) requires a per-layer representative/"center" optical
depth for anything this subtask's downstream consumers (T030I's
element-layer single-scattering accumulation, T030L's Gauss-Seidel
iteration) are currently known to need -- both operate on layer
boundaries and thicknesses. Per this task's own instruction 3 ("Do not
create quantities that are not yet needed by downstream equations"), no
`tau_centers` field/function is provided; if a later subtask's governing
equation turns out to need one, it will be added then, with its own
documented convention (arithmetic midpoint vs. some other representative
point is a real, non-trivial choice for the RTE's *radiance* integrand,
even though trivial for `tau` itself) rather than pre-emptively guessed
here. See DECISIONS.md D017.
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np

__all__ = ["ElementLayerGrid", "element_layer_grid"]


@dataclass(frozen=True)
class ElementLayerGrid:
    """Element-layer optical-depth grid, TOA-anchored (T030 convention).

    Attributes
    ----------
    nlr : int
        Number of element layers.
    tau0 : float
        Total column optical depth (BOA optical depth).
    dtau : float
        Nominal (equal) layer thickness, ``tau0 / nlr``. Provided as a
        convenience scalar; ``layer_thickness`` is the array actually
        derived from ``tau_boundaries`` and is the quantity every
        identity below is checked against (the two agree to machine
        precision for this construction, but ``layer_thickness`` is the
        authoritative per-layer value).
    tau_boundaries : numpy.ndarray, shape (nlr+1,)
        Layer interfaces, strictly increasing, ``tau_boundaries[0] ==
        0.0`` (TOA) and ``tau_boundaries[nlr] == tau0`` (BOA) exactly.
    layer_thickness : numpy.ndarray, shape (nlr,)
        ``layer_thickness[i] = tau_boundaries[i+1] - tau_boundaries[i]``,
        strictly positive.
    """

    nlr: int
    tau0: float
    dtau: float
    tau_boundaries: np.ndarray
    layer_thickness: np.ndarray


def _validated_tau0(tau0) -> float:
    if isinstance(tau0, bool) or not isinstance(tau0, (int, float, np.integer, np.floating)):
        raise ValueError(f"tau0 must be a plain (non-bool) real number, got {tau0!r}")
    tau0 = float(tau0)
    if not np.isfinite(tau0):
        raise ValueError(f"tau0 must be finite, got {tau0!r}")
    if tau0 <= 0.0:
        raise ValueError(f"tau0 must be > 0, got {tau0!r}")
    return tau0


def _validated_nlr(nlr) -> int:
    if isinstance(nlr, bool) or not isinstance(nlr, (int, np.integer)):
        raise ValueError(f"nlr must be a plain (non-bool) integer, got {nlr!r}")
    if nlr < 1:
        raise ValueError(f"nlr must be >= 1, got {nlr!r}")
    return int(nlr)


def element_layer_grid(tau0: float, nlr: int) -> ElementLayerGrid:
    """Construct the TOA-to-BOA element-layer optical-depth grid.

    Parameters
    ----------
    tau0 : float
        Total column optical depth. Must be finite and > 0.
    nlr : int
        Number of equal-thickness element layers. Must be a positive
        integer.

    Returns
    -------
    ElementLayerGrid
    """
    tau0 = _validated_tau0(tau0)
    nlr = _validated_nlr(nlr)

    tau_boundaries = np.linspace(0.0, tau0, nlr + 1)
    layer_thickness = np.diff(tau_boundaries)
    dtau = tau0 / nlr

    return ElementLayerGrid(
        nlr=nlr,
        tau0=tau0,
        dtau=dtau,
        tau_boundaries=tau_boundaries,
        layer_thickness=layer_thickness,
    )
