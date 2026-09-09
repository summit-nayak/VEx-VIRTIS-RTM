"""Core radiative-transfer solver: reference-quality implementation first
(CLAUDE.md §4 — no approximations, emulators, lookup tables, correlated-k
acceleration or ML surrogates before a validated reference exists), later
distinguishable accelerated implementations benchmarked against it.

Surface-atmosphere coupling must not generally assume
L_surface = L_observed - L_atmosphere (CLAUDE.md §6); the coupled forward
model is authoritative.

Development stage: CLAUDE.md §3 stages 2-7, 12.

T020 (DECISIONS.md D009) implements `absorbing_slab_intensity`: the exact
formal solution for a purely absorbing, non-scattering, non-emitting
plane-parallel slab (stage 2 — analytic RT solutions). Scattering, thermal
emission, a surface source and multilayer coupling (stages 5-12) remain
unimplemented.
"""

from .absorbing_slab import absorbing_slab_intensity

__all__ = ["absorbing_slab_intensity"]
