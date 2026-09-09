# tests/invariants/ — V0 physical-invariant tests

T010 (DECISIONS.md D008) implemented the generic, solver-agnostic V0
invariant/convergence utilities (`src/venus_rt/validation/`) and tested
them here against purely mathematical/synthetic data — no RT solver exists
yet, so no RT physics claim is made by any passing test in this directory.

Implemented and passing:

* `test_non_negative.py` — non-negative-radiance check (V0.2).
* `test_finite.py` — finiteness (NaN/Inf) check.
* `test_zero_optical_depth_limit.py` — zero-optical-depth / optically-thick
  limits (V0.1), via the elementary Beer-Lambert kernel `exp(-tau)`.
* `test_convergence_utilities.py` — generic convergence-order (Richardson)
  and convergent-sequence utilities, tested against textbook mathematical
  sequences (trapezoidal quadrature, a geometric series) — supports the
  *machinery* behind V0.3/V0.4, not yet applied to a real solver.
* `test_deterministic_repeatability.py` — deterministic-repeatability check.

Intentionally deferred (visible as `skip`, never silently passing or
omitted — see `test_solver_dependent_invariants_deferred.py`):

* black-surface limiting behaviour;
* conservative-scattering energy conservation;
* vertical-layer / angular-quadrature / spectral-grid convergence *as
  applied to an actual solver's refinement* (the generic detection
  machinery above is ready; a solver to apply it to is not).

Never weaken a benchmark tolerance merely to make a test pass (CLAUDE.md
§29) — any tolerance change needs a DECISIONS.md entry. Every tolerance
used above is either exact (0.0), machine-precision-derived
(`numpy.finfo`), or explicitly marked provisional in its test's docstring —
none is a literature-derived RT value.
