"""Exact formal solution for a purely absorbing, non-scattering,
non-emitting plane-parallel slab (T020, CLAUDE.md §3 stage 2; see
DECISIONS.md D009 for the full derivation and sign-convention rationale).

Governing equation and coordinate convention
----------------------------------------------
A single upward-propagating ray (direction cosine ``mu = cos(theta) > 0``,
theta the zenith angle) enters a purely absorbing slab at its lower
boundary with specified intensity ``I0``. `tau` here is the *vertical*
optical depth measured **from that lower boundary**, increasing in the
direction of propagation (upward) — i.e. tau=0 at the boundary where I0 is
specified, tau = tau_total at the top/exit of the slab. This is a
boundary-anchored, single-direction coordinate specific to this single-beam
problem; it is *not* the general top-of-atmosphere-anchored tau convention
needed once T040+ couples multiple layers/directions (that convention must
be (re)established explicitly when this module is extended — see D009).

With no scattering and no emission the source function S is identically
zero, so the formal radiative-transfer equation

    mu * dI(tau, mu)/dtau = I(tau, mu) - S(tau, mu)

reduces, for this boundary-anchored tau and upward mu > 0, to

    mu * dI(tau, mu)/dtau = -I(tau, mu)

whose solution, subject to I(0, mu) = I0, is the Beer-Lambert law:

    I(tau, mu) = I0 * exp(-tau / mu)

This module implements exactly that closed-form expression — nothing is
discretised or numerically approximated, so there is no convergence
behaviour to test (CLAUDE.md §3 stages 5-12 — scattering, thermal
emission, a surface source, multilayer coupling — remain unimplemented).
"""

from __future__ import annotations

import numpy as np

from venus_rt.validation import beer_lambert_transmittance


def absorbing_slab_intensity(intensity_incident, optical_depth, mu):
    """Exact upward intensity through a purely absorbing, non-scattering,
    non-emitting plane-parallel slab: ``I0 * exp(-tau / mu)``.

    Parameters
    ----------
    intensity_incident : float or array-like
        I0, the intensity specified at the lower boundary (tau=0). Must be
        finite. Its sign is not restricted at the API level (garbage in,
        garbage out for non-physical input); physically meaningful input
        is non-negative, and only non-negative values are used in this
        module's own non-negative-output tests.
    optical_depth : float or array-like
        tau, the vertical optical depth measured from the lower boundary
        in the direction of propagation. Must be >= 0 and finite.
    mu : float or array-like
        cos(theta) for the upward-propagating ray. Must be > 0 and finite
        — mu <= 0 is rejected: mu == 0 is a physically degenerate grazing
        ray for which this vertical-tau formal solution is undefined, and
        mu < 0 would denote a downward ray, which this upward-only API
        does not represent (CLAUDE.md's instruction not to silently clip
        invalid physical inputs applies here — invalid mu is always
        rejected, never clamped to a valid range).

    Returns
    -------
    numpy.ndarray
        ``I(tau, mu) = intensity_incident * exp(-optical_depth / mu)``,
        broadcast over the (broadcastable) input shapes.

    Raises
    ------
    ValueError
        If any input is non-finite, if `optical_depth` contains a
        negative value, or if `mu` contains a non-positive value.
    """
    i0 = np.asarray(intensity_incident, dtype=float)
    tau = np.asarray(optical_depth, dtype=float)
    mu_arr = np.asarray(mu, dtype=float)

    for name, arr in (
        ("intensity_incident", i0),
        ("optical_depth", tau),
        ("mu", mu_arr),
    ):
        if not np.all(np.isfinite(arr)):
            raise ValueError(f"{name} must be finite")

    if np.any(tau < 0):
        raise ValueError("optical_depth must be >= 0")
    if np.any(mu_arr <= 0):
        raise ValueError(
            "mu must be > 0 for this upward-propagation-only API "
            "(mu <= 0 is rejected, never silently clipped)"
        )

    # Reuse the already-validated (T010, V0.1) Beer-Lambert kernel for the
    # effective (slant-path) optical depth tau/mu, rather than duplicating
    # exp(-x) logic here.
    effective_tau = tau / mu_arr
    return i0 * beer_lambert_transmittance(effective_tau)
