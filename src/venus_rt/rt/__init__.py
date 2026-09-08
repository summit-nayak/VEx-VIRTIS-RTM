"""Core radiative-transfer solver: reference-quality implementation first
(CLAUDE.md §4 — no approximations, emulators, lookup tables, correlated-k
acceleration or ML surrogates before a validated reference exists), later
distinguishable accelerated implementations benchmarked against it.

Surface-atmosphere coupling must not generally assume
L_surface = L_observed - L_atmosphere (CLAUDE.md §6); the coupled forward
model is authoritative.

Development stage: CLAUDE.md §3 stages 2-7, 12. No implementation yet.
"""
