"""Direct-solar-beam Lambertian surface-reflection term at BOA, for the
homogeneous Korkin single-layer benchmark (T030J, TASK_QUEUE.md,
DECISIONS.md D023).

**Direct beam only.** This module implements ONLY the reflection of the
attenuated, unscattered direct solar beam by a Lambertian surface (Eq.
28's first term). It does NOT implement the diffuse-atmospheric-field
reflection term (Eq. 28's second term / Eq. 29-30's `m=0` Fourier
contribution), any atmosphere-surface multiple bouncing, or any
combination with T030I's atmosphere-only fields — see this task's
instruction 11 and "Relation to T030I" below.

Coordinate convention (T030, DECISIONS.md D011/D012/D017/D018/D020/D021/
D022 — the same convention restated by every prior T030 module):

    tau = 0       TOA, tau = tau0    BOA, tau increasing downward
    mu < 0        ascending / upward-propagating / TOA-observed
    mu0 = cos(SZA) > 0   downward direct-beam propagation cosine
    I0 = 2*pi            TOA incident-flux normalization (T030G, D020)

-------------------------------------------------------------------------
Derivation (TASK_QUEUE.md T030J instruction 1 -- derived here from
standard Lambertian-BRDF theory, not from the paper's erratum-flagged
printed Eq. 17 and not from upstream `gsit` code)
-------------------------------------------------------------------------

**Direct-beam intensity and surface flux.** The unscattered direct beam's
own intensity at optical depth ``t`` (measured from TOA) is
``I0 * exp(-t/mu0)`` (T030H/D021's source-function derivation uses
exactly this attenuated-beam factor). At BOA (``t = tau0``), the flux
this collimated beam delivers per unit *horizontal* surface area is the
beam intensity projected onto the horizontal by the standard
cosine-projection factor ``mu0`` (the same projection T030H's own
formal-solution derivation implicitly relies on for the direct-beam
source term):

    E_direct_surface = mu0 * I0 * exp(-tau0/mu0)

**Standard Lambertian reflection.** A Lambertian (perfectly diffuse)
surface reflects an incident flux `E` into an outgoing radiance
*independent of outgoing direction*, with the standard relation
``I_reflected = (rho/pi) * E`` (``rho`` = Lambertian albedo; the ``1/pi``
is the standard normalization making a Lambertian surface's *total*
reflected flux, `pi * I_reflected` by the flux-radiance identity below,
equal `rho * E` -- see "Isotropy and flux conservation"). Substituting:

    I_direct_surface_BOA = (rho/pi) * mu0 * I0 * exp(-tau0/mu0)

**Substituting `I0 = 2*pi` (T030G, D020) -- worked explicitly:**

    (rho/pi) * mu0 * (2*pi) * exp(-tau0/mu0)
        = rho * mu0 * (2*pi/pi) * exp(-tau0/mu0)
        = 2 * rho * mu0 * exp(-tau0/mu0)

matching Korkin Eq. 28's direct-beam term exactly (already independently
verified algebraically at T030G/D020, re-derived here from first
principles in this module's own right rather than merely cited). **The
factor of `2` here originates entirely from the specific numeric choice
`I0 = 2*pi`** (it would be a different number for any other TOA-flux
normalization choice) -- it is NOT the same factor of `2` that appears in
the `m=0` diffuse-field Fourier reconstruction weight
(`phase_moment_scaling.fourier_azimuthal_weight`, T030G/D019, the
`deltm0` weight), which has a completely different mathematical origin
(azimuthal-integral bookkeeping, independent of `I0`'s numeric value).
Conflating these two would be a scientifically meaningful error; D020
already flagged this distinction for Eq. 28 vs. Eq. 29/30 and this
module's own docstring/tests restate it explicitly (this task's
instruction 1).

**Isotropy and flux conservation.** Because Lambertian reflection is, by
definition, independent of outgoing direction, `I_direct_surface_BOA` is
a single scalar (given `rho`, `mu0`, `tau0`) -- **not** a function of the
outgoing propagation cosine or azimuth (this task's instruction 2/5: "do
not accidentally multiply the boundary intensity by outgoing `|mu|`").
The hemispheric flux this isotropic intensity carries upward is obtained
*only* by angular integration, using the standard flux-radiance identity
for an isotropic radiance field over a hemisphere,
`integral(hemisphere) mu domega = pi` (a public-domain solid-angle
identity, not Korkin-specific):

    F_up = integral(hemisphere) I_direct_surface_BOA * mu domega
         = I_direct_surface_BOA * pi
         = rho * mu0 * I0 * exp(-tau0/mu0)
         = rho * E_direct_surface

confirming energy conservation (reflected flux = `rho` times incident
flux) as an exact algebraic consequence of the derivation above, not an
independent physical assumption -- verified both analytically here and
numerically, via an independent Gauss-Legendre hemispheric quadrature
(reusing T030C), in
`tests/korkin/test_direct_beam_surface_reflection.py`.

-------------------------------------------------------------------------
Relation to T030I (this task's instruction 10)
-------------------------------------------------------------------------

T030I's `element_layer_upward_boundary_intensities` is **NOT modified by
this module** and remains exactly `I_up(BOA) = 0` for its own
atmosphere-only validation problem (D022) -- this module creates a
*separate* surface boundary seed that a later composition step (T030L or
beyond) may combine with T030I's atmospheric field. No such combination
is performed here.
"""

from __future__ import annotations

import numpy as np

from venus_rt.rt.korkin_single_layer.phase_moment_scaling import TOA_INCIDENT_FLUX_I0
from venus_rt.rt.korkin_single_layer.single_scattering import (
    _validated_mu0,
    _validated_tau0,
    _validated_upward_mu,
)

__all__ = [
    "direct_beam_surface_flux_down",
    "direct_beam_lambertian_reflection_boa",
    "direct_beam_reflected_intensity_at_toa",
]


def _validated_rho(rho) -> float:
    if isinstance(rho, bool) or not isinstance(rho, (int, float, np.integer, np.floating)):
        raise ValueError(f"rho must be a plain (non-bool) real number, got {rho!r}")
    rho = float(rho)
    if not np.isfinite(rho):
        raise ValueError(f"rho must be finite, got {rho!r}")
    if not (0.0 <= rho <= 1.0):
        raise ValueError(f"rho must lie in [0, 1] (Lambertian albedo), got {rho!r}")
    return rho


def direct_beam_surface_flux_down(mu0, tau0) -> float:
    """The direct solar beam's flux incident on the horizontal BOA
    surface, ``E_direct_surface = mu0 * I0 * exp(-tau0/mu0)`` (module
    docstring). Exposed as a named building block so it can be reused
    directly for the flux-conservation check (this task's instruction 6)
    rather than recomputed ad hoc.

    Parameters
    ----------
    mu0 : float
        Direct-beam propagation-direction cosine, ``0 < mu0 <= 1``.
    tau0 : float
        Total column optical depth, ``>= 0``.

    Returns
    -------
    float
    """
    mu0_val = _validated_mu0(mu0)
    tau0_val = _validated_tau0(tau0)
    return mu0_val * TOA_INCIDENT_FLUX_I0 * np.exp(-tau0_val / mu0_val)


def direct_beam_lambertian_reflection_boa(rho, mu0, tau0) -> float:
    """The direct-beam Lambertian-reflected BOA intensity,
    ``I_direct_surface_BOA = (rho/pi) * E_direct_surface = 2*rho*mu0*
    exp(-tau0/mu0)`` (module docstring -- the ``2`` from ``I0=2*pi``,
    not from the diffuse `deltm0` weight).

    **Isotropic**: this value does not depend on, and this function does
    not accept, an outgoing direction cosine or azimuth -- a Lambertian
    surface's reflected radiance is independent of outgoing direction by
    definition (this task's instruction 2/5).

    Parameters
    ----------
    rho : float
        Lambertian surface albedo, ``0 <= rho <= 1``.
    mu0 : float
        Direct-beam propagation-direction cosine, ``0 < mu0 <= 1``.
    tau0 : float
        Total column optical depth, ``>= 0``.

    Returns
    -------
    float
    """
    rho_val = _validated_rho(rho)
    mu0_val = _validated_mu0(mu0)
    tau0_val = _validated_tau0(tau0)
    return 2.0 * rho_val * mu0_val * np.exp(-tau0_val / mu0_val)


def direct_beam_reflected_intensity_at_toa(rho, mu0, tau0, mu):
    """Optional pure-absorption propagation helper (this task's
    instruction 3): the direct-beam-reflected BOA intensity, attenuated
    by ordinary extinction along an upward ray back to TOA, with **no
    additional source term** added along the path (this is deliberately
    *not* a full atmospheric radiative-transfer calculation -- it is the
    unscattered propagation of this one boundary seed, conceptually
    distinct from atmospheric scattering, which T030I/T030L own):

        I_direct_surface_TOA(mu<0) = I_direct_surface_BOA * exp(-tau0/|mu|)

    Parameters
    ----------
    rho : float
        Lambertian surface albedo, ``0 <= rho <= 1``.
    mu0 : float
        Direct-beam propagation-direction cosine, ``0 < mu0 <= 1``.
    tau0 : float
        Total column optical depth, ``>= 0``.
    mu : array_like
        Outgoing (ascending) propagation-direction cosine(s), strictly
        ``< 0``.

    Returns
    -------
    numpy.ndarray or float
    """
    boa_intensity = direct_beam_lambertian_reflection_boa(rho, mu0, tau0)
    mu_arr = _validated_upward_mu(mu)
    tau0_val = _validated_tau0(tau0)
    mup_arr = -mu_arr
    return boa_intensity * np.exp(-tau0_val / mup_arr)
