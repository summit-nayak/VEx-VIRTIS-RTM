"""Phase-function-moment coefficient hierarchy, single-scattering-albedo
scaling, and TOA incident-flux normalization for the Korkin single-layer
benchmark (T030G, TASK_QUEUE.md, DECISIONS.md D019/D020).

**This module is a normalization/convention gate, not a radiative-transfer
module.** It implements NO source-function integration, NO radiance, and
NO Fourier-series summation (T030K) -- only the algebraic relationships
between the several distinct coefficient concepts the Korkin single-
scattering formulation uses (including, as of D020, the TOA incident-flux
normalization constant itself), so that later subtasks (T030H onward)
consume an unambiguous, explicitly-named quantity instead of one
overloaded ``xk`` array meaning different things in different places
(this task's instruction 2).

-------------------------------------------------------------------------
Coefficient hierarchy (TASK_QUEUE.md T030G instruction 2 -- five distinct,
separately-named concepts, with explicit transformation formulas)
-------------------------------------------------------------------------

**A. Physical normalized phase function** ``p(c)``, ``c = cos(Theta)``.
Normalized to unit angular mean (standard atmospheric-RT convention, not
Korkin-specific -- e.g. Liou, *An Introduction to Atmospheric Radiation*):

    0.5 * integral(-1, 1) p(c) dc = 1

**B. Physical ("reduced") Legendre expansion coefficients** ``chi_l``,
defined by expanding ``p`` as

    p(c) = sum_l (2*l + 1) * chi_l * P_l(c)

The normalization above forces ``chi_0 = 1`` for *any* valid phase
function: since ``integral(-1,1) P_l(c) dc`` is ``2`` for ``l=0`` and
``0`` for every ``l >= 1`` (standard Legendre-polynomial identity),
``integral(-1,1) p(c) dc = (2*0+1)*chi_0*2 = 2*chi_0``, and the
normalization above requires this to equal ``2``, so ``chi_0 = 1``
always. ``chi_1`` is, by the standard definition of
the scattering asymmetry parameter ``g = 0.5*integral(-1,1) c*p(c) dc``,
exactly ``chi_1 = g`` -- a textbook identity, not Korkin-specific,
independently checked against the aerosol case's paper-stated asymmetry
value below.

**C. `(2l+1)`-scaled moments** ``xk_l = (2*l+1) * chi_l``. **This is the
level the frozen benchmark's ``xk`` arrays are stored at**
(``experiments/configs/t030_korkin_single_layer_benchmark.yaml``,
BENCHMARK_SPEC.md Section 2/3: "already scaled by `(2k+1)`, per paper
Section 3.5") -- i.e. `xk_l` IS `b_l` in this module's own earlier
docstring language (T030F, DECISIONS.md D018), consumed directly, with
*no further* `(2l+1)` scaling, by
``venus_rt.rt.korkin_single_layer.phase_function.legendre_phase_function``
(unchanged by this task, per instruction 3: "If T030F naming/
documentation is ambiguous but numerically correct, minimally clarify it
rather than changing correct mathematics unnecessarily" -- T030F's own
implementation IS this level C already, and needed no code change).

**D. Single-scattering-albedo-scaled moments** ``xk_l^RT = (omega0/2) *
xk_l``. **Now derived two independent ways, both confirmed (D020):**

1. *Direct from the paper's own Eq. 24/25/26/27* (human-operator
   primary-source transcription, this session): Eq. 24's direct-beam
   single-scattering source contains the factor ``omega0/(4*pi) * I0``,
   where ``I0`` is the paper's own TOA incident-flux normalization
   constant. Eq. 25 explicitly sets ``I0 = 2*pi`` (see
   ``TOA_INCIDENT_FLUX_I0`` below) -- the paper states this overall RTE
   scaling is arbitrary, and ``2*pi`` is simply the value chosen for
   ``gsit``. Substituting: ``omega0/(4*pi) * 2*pi = omega0/2`` exactly
   (Eq. 26) -- verified algebraically in this session, not merely
   transcribed. Eq. 27 then absorbs this factor into the phase-function
   expansion moments, giving exactly ``xk_l^RT = (omega0/2) * xk_l``, in
   particular ``x0_RT = omega0/2`` (since ``xk_0 = chi_0 = 1`` always,
   level B above).
2. *Independently, from standard (non-Korkin) plane-parallel scattering-
   integral theory*: the ``m=0`` azimuthal Fourier component of the
   *diffuse multiple-scattering* source integral picks up exactly
   ``(omega0/4pi) * integral(0,2pi) dphi' = omega0/2`` after the trivial
   azimuthal integral (Chandrasekhar 1960; Liou 2002, Ch. 6) -- a
   *different* RTE term from (1)'s direct-beam source, and one whose
   ``omega0/2`` factor holds for *any* choice of ``I0`` (it comes from
   ``2*pi/(4*pi)``, not from ``I0`` at all).

Both routes land on the identical numeric factor ``1/2``, which is
presumably why a single ``xk_l^RT`` array can serve both the direct-beam
and diffuse source terms in the paper's own scheme without inconsistency
-- a plausible, though not explicitly paper-confirmed, reason for the
paper's own choice of ``I0 = 2*pi`` (this project's own observation,
D020, not claimed as the paper's stated rationale). Matches
BENCHMARK_SPEC.md's pre-existing note (T030A/D011) that `xk` is "not yet
scaled by `omega_0/2` -- that scaling is applied by the solver, not
stored in `xk` itself." See D019/D020 for the full derivation.

**E. Fourier-order (``m``) source-function moments.** For ``m > 0``, the
same level-D scaling (``omega0/2``, per-degree-``l``, unchanged from
level D) is used together with the Schmidt-normalized
``Q_l^m(mu)*Q_l^m(mu0)`` product (via the addition theorem, T030D
D015/D016) in place of ``P_l(c)`` in the source-function sum. A
*separate*, multiplicative Fourier-reconstruction weight -- ``1.0`` for
``m=0``, ``2.0`` for ``m>0`` (BENCHMARK_SPEC.md's already-documented
``deltm0``, T030B/D012) -- is applied when the individual Fourier orders
are summed back into an azimuth-dependent intensity, NOT baked into
either the per-order ``omega0/2`` scaling or the ``Q_l^m`` normalization
itself. This module exposes that weight as a frozen constant
(``fourier_azimuthal_weight``) for T030K to consume later -- **this
module does not implement the Fourier summation itself** (this task's
instruction 6/7).

Transformation formulas (all pure, non-mutating -- return new arrays):

    chi_l          = xk_l / (2*l + 1)                    [C -> B]
    xk_l           = (2*l + 1) * chi_l                    [B -> C]
    xk_l^RT        = (omega0 / 2) * xk_l                  [C -> D]
    xk_l           = xk_l^RT * (2 / omega0)               [D -> C, omega0 != 0]

-------------------------------------------------------------------------
TOA incident-flux normalization: RESOLVED (D020, closes Blocker B006)
-------------------------------------------------------------------------

A human-operator primary-source transcription of the paper's Section 3.5
(this session) supplied the literal content of Eq. 25: the paper chooses
the TOA incident-flux normalization ``I0 = 2*pi`` (exposed here as
``TOA_INCIDENT_FLUX_I0``), explicitly stating that the overall RTE
scaling is arbitrary -- ``2*pi`` is simply the value ``gsit`` uses, not a
physically-derived constant. Consequences, verified algebraically in this
session (not merely transcribed):

* Eq. 24's direct-beam source factor ``omega0/(4*pi) * I0`` becomes
  ``omega0/(4*pi) * 2*pi = omega0/2`` (Eq. 26) -- see level D above.
* Eq. 27 absorbs this into the phase-function moments:
  ``xk_l^RT = (omega0/2) * xk_l``, matching this module's own
  ``apply_single_scattering_albedo_scaling`` exactly (no code change was
  needed -- D019's implementation already matched this, now confirmed by
  a second, independent, paper-specific derivation route).
* Eq. 28's BOA direct-beam Lambertian reflection term,
  ``2*rho*mu0*exp(-tau0/mu0)`` (``rho`` = surface albedo), is exactly
  reproduced by the standard Lambertian-BRDF formula
  ``L_reflected = (rho/pi) * [mu0 * I0 * exp(-tau0/mu0)]`` (flux hitting
  a horizontal surface, reflected isotropically) with ``I0 = 2*pi``
  substituted: ``(rho/pi) * mu0 * 2*pi * exp(...) = 2*rho*mu0*exp(...)``
  -- independently re-derived and verified algebraically in this session,
  not merely accepted from the transcription. This is a **different**
  appearance of the factor ``2`` from level D's ``omega0/2`` (it comes
  from ``I0/pi = 2`` in the reflection formula, not from
  ``omega0/(4pi)*I0``) -- this module records the distinction but does
  **not** implement the reflection term itself (T030J's scope).
* Eq. 29/30's BOA *diffuse* Lambertian reflection term separately carries
  a factor of ``2`` from azimuthal averaging converting the diffuse
  contribution to *twice the m=0 Fourier component* -- i.e. structurally
  the same kind of factor as this module's own
  ``fourier_azimuthal_weight(m>0) = 2.0`` (the ``deltm0`` weight, level
  E above), not the direct-beam reflection term's ``I0/pi``-derived
  ``2`` (previous bullet). Two factors of ``2``, in the *same* pair of
  boundary-condition terms (Eq. 30), for two **distinct** mathematical
  reasons -- confirming, not contradicting, this module's existing
  structural separation between level D/E's ``omega0/2`` scaling and the
  separate ``fourier_azimuthal_weight``.

**Physical-units distinction (this task's instruction 4 -- no SI units
introduced):**

* ``I0 = 2*pi`` is a **normalized, arbitrary bookkeeping constant** in
  Korkin's own calculation, not a physical solar irradiance in W/m^2 or
  any other SI unit -- the paper itself states the overall scaling is
  arbitrary.
* The archived benchmark reference table's "intensity" values
  (`data/benchmark/korkin_gsit/test_gsit_Rayleigh_Aerosol_srf.txt`) are
  therefore **normalized RT intensities under this chosen incident-flux
  convention** -- comparable to each other, and to this project's own
  future T030 solver output computed under the *same* convention, but
  **not** physical SI radiances, and not directly comparable to an
  absolute-radiometric VIRTIS measurement without a separately-supplied
  physical flux-scaling factor (a future, explicitly-flagged step, not
  part of T030 at all).
* This module still implements NO absolute-flux/SI conversion -- only
  the normalized-convention bookkeeping above.

See DECISIONS.md D020 and BENCHMARK_SPEC.md Section 8 for the complete
record, including the algebraic verification and Blocker B006's closure.
T030J (BOA Lambertian surface reflection, not yet implemented) should
independently re-derive Eq. 28/29/30's reflection terms from standard
Lambertian-BRDF theory using ``TOA_INCIDENT_FLUX_I0`` and
``fourier_azimuthal_weight``, cross-checked against the algebra recorded
here -- not implemented by this module (out of T030G's own scope,
instruction 8's "Do not implement... Lambertian reflection").
"""

from __future__ import annotations

import math

import numpy as np

__all__ = [
    "physical_moments_from_scaled_moments",
    "scaled_moments_from_physical_moments",
    "validate_single_scattering_albedo",
    "apply_single_scattering_albedo_scaling",
    "remove_single_scattering_albedo_scaling",
    "fourier_azimuthal_weight",
    "AZIMUTHAL_M0_ALBEDO_FACTOR",
    "TOA_INCIDENT_FLUX_I0",
]

#: The paper's own chosen TOA incident-flux normalization constant
#: (Korkin et al. 2022, Eq. 25 -- human-operator primary-source
#: transcription, DECISIONS.md D020, closing Blocker B006). The paper
#: states this overall RTE scaling is arbitrary: `I0` is NOT a physical
#: solar irradiance in any SI unit, only `gsit`'s own bookkeeping choice
#: -- see module docstring, "TOA incident-flux normalization: RESOLVED".
TOA_INCIDENT_FLUX_I0 = 2.0 * math.pi

#: The `1/2` in `xk_l^RT = (omega0/2)*xk_l`. Confirmed two independent
#: ways (module docstring, level D / "RESOLVED" section, D020): (1)
#: directly from the paper's own Eq. 24-27, `omega0/(4*pi) * I0` with
#: `I0 = TOA_INCIDENT_FLUX_I0 = 2*pi` gives exactly `omega0/2`; (2)
#: independently, the standard non-Korkin `m=0` azimuthal-integral factor
#: for the diffuse scattering source (Chandrasekhar/Liou). Exposed as a
#: named constant so its origin is documented in exactly one place, not
#: re-derived ad hoc by callers.
AZIMUTHAL_M0_ALBEDO_FACTOR = 0.5

# Self-consistency, verified at import time (not merely by a test): the
# paper-specific derivation (I0/(4*pi)) and the constant actually used
# above must agree exactly -- if they ever diverge (e.g. a future edit
# changes one without the other), this fails loudly rather than silently
# scaling xk_rt by a value inconsistent with the frozen I0=2*pi.
assert TOA_INCIDENT_FLUX_I0 / (4.0 * math.pi) == AZIMUTHAL_M0_ALBEDO_FACTOR, (
    "TOA_INCIDENT_FLUX_I0/(4*pi) must equal AZIMUTHAL_M0_ALBEDO_FACTOR exactly "
    "(D020: omega0/(4*pi)*I0 = omega0/2 requires I0/(4*pi) = 1/2)"
)


def _validated_1d_finite(xk, name: str) -> np.ndarray:
    xk_arr = np.array(xk, dtype=float, copy=True)  # explicit copy: never mutate caller's array
    if xk_arr.ndim != 1:
        raise ValueError(f"{name} must be 1-D, got shape {xk_arr.shape!r}")
    if xk_arr.size < 1:
        raise ValueError(f"{name} must have at least one coefficient")
    if not np.all(np.isfinite(xk_arr)):
        raise ValueError(f"{name} must be finite")
    return xk_arr


def _degrees(n: int) -> np.ndarray:
    return np.arange(n, dtype=float)


def physical_moments_from_scaled_moments(xk):
    """Level C -> B: ``chi_l = xk_l / (2*l + 1)``.

    Parameters
    ----------
    xk : array_like, 1-D
        `(2l+1)`-scaled moments (level C -- the frozen benchmark's own
        ``xk`` arrays are already at this level).

    Returns
    -------
    numpy.ndarray
        ``chi_l``, a new array (input is never mutated).
    """
    xk_arr = _validated_1d_finite(xk, "xk")
    return xk_arr / (2.0 * _degrees(xk_arr.size) + 1.0)


def scaled_moments_from_physical_moments(chi):
    """Level B -> C: ``xk_l = (2*l + 1) * chi_l``.

    Parameters
    ----------
    chi : array_like, 1-D
        Physical ("reduced") Legendre expansion coefficients (level B).

    Returns
    -------
    numpy.ndarray
        ``xk_l``, a new array (input is never mutated).
    """
    chi_arr = _validated_1d_finite(chi, "chi")
    return (2.0 * _degrees(chi_arr.size) + 1.0) * chi_arr


def validate_single_scattering_albedo(omega0) -> float:
    """Reject ``omega0`` outside the physically allowed interval
    ``[0, 1]`` (this task's instruction 4) -- no special benchmark
    exception is needed, since the frozen benchmark's own
    ``omega0 = 0.99999999`` already lies within this interval.

    Returns
    -------
    float
        The validated ``omega0``.
    """
    if isinstance(omega0, bool) or not isinstance(omega0, (int, float, np.integer, np.floating)):
        raise ValueError(f"omega0 must be a plain (non-bool) real number, got {omega0!r}")
    omega0 = float(omega0)
    if not np.isfinite(omega0):
        raise ValueError(f"omega0 must be finite, got {omega0!r}")
    if not (0.0 <= omega0 <= 1.0):
        raise ValueError(f"omega0 must lie in [0, 1], got {omega0!r}")
    return omega0


def apply_single_scattering_albedo_scaling(xk, omega0):
    """Level C -> D: ``xk_l^RT = (omega0 / 2) * xk_l`` (see module
    docstring, level D, for the primary-source and standard-theory
    justification of the `1/2` factor).

    Parameters
    ----------
    xk : array_like, 1-D
        `(2l+1)`-scaled moments (level C).
    omega0 : float
        Single-scattering albedo, validated to lie in ``[0, 1]``.

    Returns
    -------
    numpy.ndarray
        ``xk_l^RT``, a new array (input is never mutated). ``omega0=0``
        gives an all-zero array (scattering source vanishes, pure-
        absorption limit); ``omega0=1`` gives exactly ``xk/2``
        (conservative-scattering limit -- the `1/2` survives even at
        full albedo, since it is the azimuthal-integral factor, not part
        of the albedo itself).
    """
    xk_arr = _validated_1d_finite(xk, "xk")
    omega0 = validate_single_scattering_albedo(omega0)
    return (omega0 * AZIMUTHAL_M0_ALBEDO_FACTOR) * xk_arr


def remove_single_scattering_albedo_scaling(xk_rt, omega0):
    """Level D -> C (inverse of ``apply_single_scattering_albedo_
    scaling``): ``xk_l = xk_l^RT * (2 / omega0)``.

    Parameters
    ----------
    xk_rt : array_like, 1-D
        Single-scattering-albedo-scaled moments (level D).
    omega0 : float
        Single-scattering albedo used to produce ``xk_rt``, validated to
        lie in ``[0, 1]``.

    Returns
    -------
    numpy.ndarray
        ``xk_l``, a new array (input is never mutated).

    Raises
    ------
    ValueError
        If ``omega0 == 0`` (the forward scaling is not invertible at
        ``omega0=0`` -- every level-C array maps to the same all-zero
        level-D array, so no unique inverse exists).
    """
    xk_rt_arr = _validated_1d_finite(xk_rt, "xk_rt")
    omega0 = validate_single_scattering_albedo(omega0)
    if omega0 == 0.0:
        raise ValueError("cannot invert single-scattering-albedo scaling at omega0=0 (not invertible)")
    return xk_rt_arr * (2.0 / omega0)


def fourier_azimuthal_weight(m: int) -> float:
    """The frozen Fourier-reconstruction weight ("deltm0",
    BENCHMARK_SPEC.md/T030B/D012): ``1.0`` for ``m=0``, ``2.0`` for
    ``m>0``. **This function only exposes the frozen constant -- it does
    NOT implement, apply, or sum any Fourier series** (that is T030K's
    scope, per this task's instruction 6: "Do NOT implement the full
    Fourier representation... The purpose here is only to freeze the
    algebraic normalization so T030K cannot later choose it ad hoc").

    Parameters
    ----------
    m : int
        Fourier order, ``>= 0``.

    Returns
    -------
    float
        ``1.0`` if ``m == 0``, else ``2.0``.
    """
    if isinstance(m, bool) or not isinstance(m, (int, np.integer)):
        raise ValueError(f"m must be a plain (non-bool) integer, got {m!r}")
    if m < 0:
        raise ValueError(f"m must be >= 0, got {m!r}")
    return 1.0 if m == 0 else 2.0
