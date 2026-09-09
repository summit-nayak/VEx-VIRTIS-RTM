# tests/analytic/ — V1 analytic radiative-transfer solutions

Independently calculable RT limiting cases (T020). Tolerances must be pre-registered in VALIDATION_MATRIX.md before the result is examined (CLAUDE.md §29 rule against post-hoc tolerances).

Implemented (T020, DECISIONS.md D009):

* `test_absorbing_slab.py` — validates `venus_rt.rt.absorbing_slab_intensity`
  (the exact formal solution `I0 * exp(-tau/mu)` for a purely absorbing,
  non-scattering, non-emitting plane-parallel slab, upward beam only) against
  an independently hand-derived reference (Python stdlib `math.exp`, a
  separate code path from the numpy-based implementation), across a
  pre-registered case matrix (tau=0/thin/~1/thick, multiple positive mu,
  scalar/array/broadcasting), plus physical-limit tests and invalid-input
  rejection tests. See VALIDATION_MATRIX.md V1.

No scattering, thermal emission, surface source, or multilayer coupling is
implemented here — see CLAUDE.md §3 stages 5-12 for what remains.
