"""Scattering-angle geometry for the Korkin single-layer benchmark (T030F,
TASK_QUEUE.md).

Coordinate convention (T030, DECISIONS.md D011/D012/D017 — the same
convention already restated by T030C/T030D/T030E):

    tau = 0       TOA (top of atmosphere)
    tau = tau0    BOA (bottom of atmosphere)
    tau increases downward
    mu < 0        ascending / upward-propagating / TOA-observed radiation
    mu > 0        descending / downward-propagating / BOA-observed radiation

This module does not import, extend, or otherwise depend on
``venus_rt.rt.absorbing_slab`` (T020, D009), whose ``mu`` sign convention
is the OPPOSITE of the one used here and must not be conflated with it
(this task's own instruction 2: "Do not reuse T020 semantics").

-------------------------------------------------------------------------
Vector-geometry derivation (TASK_QUEUE.md T030F instruction 2 — written
down explicitly before coding, per that instruction, not inferred from
upstream source structure)
-------------------------------------------------------------------------

Fix a right-handed coordinate frame whose z-axis points in the direction
of *increasing* ``tau`` — i.e. "downward" in the T030 convention (TOA at
``z``-negative-infinity-side, BOA at ``z``-positive-infinity-side of the
homogeneous layer; only the *direction* of the axis matters here, not an
origin). A ray whose propagation direction has cosine ``mu`` (relative to
this z-axis) and azimuth ``phi`` has propagation-direction unit vector

    s(mu, phi) = ( sqrt(1 - mu^2) * cos(phi),
                   sqrt(1 - mu^2) * sin(phi),
                   mu )

By construction, ``mu > 0`` means positive z-component, i.e. the ray
propagates toward increasing ``tau`` — downward — which is exactly this
project's "descending" convention; ``mu < 0`` propagates toward
decreasing ``tau`` — upward — "ascending". This is consistent *by
construction*, not merely asserted.

**Direct solar beam.** The solar zenith angle (SZA) is, by its standard
astronomical definition, the angle between the local zenith (the
*upward*-pointing direction, i.e. ``-z`` in this downward-positive frame)
and the direction *from the surface toward the sun*. Call that
"toward-sun" unit vector ``u``; by definition ``u . (-z_hat) =
cos(SZA)``, i.e. the z-component of ``u`` is ``u_z = -cos(SZA)``. The
*incident photon's propagation direction* — the direction light actually
travels, from the sun down into the atmosphere — is the opposite ray,
``s0 = -u``, so ``s0_z = -u_z = cos(SZA)``. Writing ``mu0 = cos(SZA)``:

    s0 = s(mu0, phi0) = ( sqrt(1 - mu0^2) * cos(phi0),
                           sqrt(1 - mu0^2) * sin(phi0),
                           mu0 )

with **no extra sign flip**: ``mu0 = cos(SZA)`` maps *directly* onto the
z-component of the incident beam's own propagation-direction cosine in
this project's downward-positive frame, exactly matching the frozen
benchmark's positive ``mu_0 = cos(45 deg)`` (BENCHMARK_SPEC.md Section
2/3) representing a downward-travelling direct beam for a sun above the
horizon (``SZA < 90 deg`` gives ``mu0 > 0``). This is the "careful"
mapping this task's instruction 2 asks for, spelled out from first
principles rather than copied from a textbook convention that (in the
more common "z-axis points up" framing) requires an *extra* minus sign
for exactly this term — that convention is NOT used here, precisely
because T030's own ``mu`` sign convention already differs from it (D011).

**Scattering angle.** For a photon travelling in direction ``s0`` before
being scattered into outgoing direction ``s``, the scattering angle
``Theta`` is the angle *between those two propagation directions* (this
is the standard physical definition: forward scattering, ``s = s0``,
gives ``Theta = 0``; backscattering, ``s = -s0``, gives ``Theta = pi``).
Hence:

    cos(Theta) = s0 . s
               = mu0*mu + sqrt(1-mu0^2)*sqrt(1-mu^2)*cos(phi - phi0)

which depends on ``phi`` and ``phi0`` only through the relative azimuth
``dphi = phi - phi0`` (azimuthal-origin invariance of the dot product, a
direct algebraic consequence of the expansion above, not an extra
assumption):

    cos(Theta) = mu*mu0 + sqrt(1-mu^2)*sqrt(1-mu0^2)*cos(dphi)

This is the **standard spherical-trigonometry "addition formula"** for
the angle between two directions given their polar cosines and relative
azimuth (a special case of the spherical law of cosines; not
Korkin-specific — TASK_QUEUE.md T030F "Mathematical source"). Its
specific **sign** here (a `+` between the two terms, not the `-` seen in
some RT textbook presentations) follows directly from this project's own
``mu``/``mu0`` sign convention (D011) via the vector derivation above,
not from copying either sign convention off the shelf.
"""

from __future__ import annotations

import numpy as np

__all__ = ["cos_scattering_angle", "mu0_from_solar_zenith_angle_deg"]

_DOMAIN_ATOL = 1e-12  # allows exact +/-1 endpoints plus rounding noise
_OUTPUT_HARD_LIMIT = 1e-6  # beyond this, treat as a real defect, not roundoff


def _validated_mu(mu, name: str) -> np.ndarray:
    mu_arr = np.asarray(mu, dtype=float)
    if not np.all(np.isfinite(mu_arr)):
        raise ValueError(f"{name} must be finite")
    if not np.all(np.abs(mu_arr) <= 1.0 + _DOMAIN_ATOL):
        raise ValueError(f"{name} must lie in [-1, 1], got {mu!r}")
    return mu_arr


def cos_scattering_angle(mu, mu0, relative_azimuth):
    """Cosine of the scattering angle between an incident direction
    (cosine ``mu0``) and an outgoing direction (cosine ``mu``), separated
    by ``relative_azimuth`` (radians) — see module docstring for the full
    vector-geometry derivation and this project's sign convention.

    Parameters
    ----------
    mu : array_like
        Outgoing/scattered propagation-direction cosine, in ``[-1, 1]``
        (T030 convention: ``mu > 0`` descending, ``mu < 0`` ascending).
    mu0 : array_like
        Incident (direct-beam) propagation-direction cosine, in
        ``[-1, 1]`` — for the frozen benchmark's direct solar beam,
        ``mu0 = cos(SZA) > 0`` (see ``mu0_from_solar_zenith_angle_deg``).
    relative_azimuth : array_like
        ``phi - phi0``, in radians. Any finite real value (the formula is
        periodic in this argument via ``cos``; no domain restriction).

    Returns
    -------
    numpy.ndarray or float
        ``cos(Theta)``, broadcast over the inputs, exactly in ``[-1, 1]``
        (values within ``_OUTPUT_HARD_LIMIT`` of that range are clipped
        as ordinary floating-point roundoff; a larger excursion raises,
        since that would indicate a real defect rather than roundoff —
        this task's instruction 3: "Do not hide materially invalid
        geometry by broad clipping").
    """
    mu_arr = _validated_mu(mu, "mu")
    mu0_arr = _validated_mu(mu0, "mu0")
    dphi = np.asarray(relative_azimuth, dtype=float)
    if not np.all(np.isfinite(dphi)):
        raise ValueError("relative_azimuth must be finite")

    cos_theta = mu_arr * mu0_arr + np.sqrt(1.0 - mu_arr**2) * np.sqrt(1.0 - mu0_arr**2) * np.cos(dphi)

    excess = np.abs(cos_theta) - 1.0
    max_excess = float(np.max(excess)) if np.ndim(excess) else float(excess)
    if max_excess > _OUTPUT_HARD_LIMIT:
        raise AssertionError(
            f"cos_scattering_angle produced a value outside [-1,1] by "
            f"{max_excess!r}, far beyond floating-point roundoff "
            f"({_OUTPUT_HARD_LIMIT!r}) — this indicates a real defect, "
            f"not clipped"
        )
    return np.clip(cos_theta, -1.0, 1.0)


def mu0_from_solar_zenith_angle_deg(sza_deg):
    """Map a solar zenith angle in degrees to the T030-convention direct
    -beam propagation-direction cosine ``mu0 = cos(SZA)`` — see module
    docstring, "Direct solar beam", for the full derivation of why this
    mapping carries **no extra sign flip** in this project's convention.

    Parameters
    ----------
    sza_deg : array_like
        Solar zenith angle in degrees.

    Returns
    -------
    numpy.ndarray or float
        ``mu0 = cos(radians(sza_deg))``. Positive for ``sza_deg < 90``
        (sun above the horizon, direct beam propagating downward, T030
        convention), negative for ``sza_deg > 90``, zero at the horizon.
    """
    sza_arr = np.asarray(sza_deg, dtype=float)
    if not np.all(np.isfinite(sza_arr)):
        raise ValueError("sza_deg must be finite")
    return np.cos(np.deg2rad(sza_arr))
