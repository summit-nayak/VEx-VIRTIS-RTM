# Validation Matrix

Valid statuses:

NOT_STARTED
IMPLEMENTED
PASS
FAIL
PARTIAL
BLOCKED
SUPERSEDED

| ID   | Validation target          | Reference                  | Metric                | Required tolerance           | Status      | Run ID | Git commit | Notes |
| ---- | --------------------------- | --------------------------- | ---------------------- | ----------------------------- | ----------- | ------ | ---------- | ----- |
| V0.1 | Zero optical-depth limit   | Analytic (exp(-tau) exact) | exact equality at tau=0; monotonicity/boundedness elsewhere | 0.0 (exact); no tolerance needed | IMPLEMENTED | | | T010/D008: `beer_lambert_transmittance` (`src/venus_rt/validation/optical_depth.py`) + `tests/invariants/test_zero_optical_depth_limit.py`. Elementary math kernel only, not a solver — not yet exercised against any RT calculation. |
| V0.2 | Non-negative radiance      | Physical invariant         | violations             | 0 (atol=0 by default; caller may pass a machine-epsilon-derived atol for their own rounding noise) | IMPLEMENTED | | | T010/D008: `assert_non_negative` (`src/venus_rt/validation/invariants.py`) + `tests/invariants/test_non_negative.py`. Checker is complete and tested against synthetic data; not yet exercised against any RT solver's output (none exists). |
| V0.3 | Vertical-grid convergence  | Internal convergence study | relative difference   | pre-register before run       | PARTIAL     | | | T010/D008: generic convergence machinery (`richardson_observed_order`, `assert_convergent_sequence`, `src/venus_rt/validation/convergence.py`) implemented and tested against textbook mathematical sequences (`tests/invariants/test_convergence_utilities.py`). The vertical-layer-refinement application itself is deferred (skip-stub in `tests/invariants/test_solver_dependent_invariants_deferred.py`) until a solver exists to refine. |
| V0.4 | Angular convergence        | Internal convergence study | relative difference   | pre-register before run       | PARTIAL     | | | T010/D008: same generic convergence machinery as V0.3 (method-agnostic). The angular-quadrature-refinement application itself is deferred (skip-stub) until a solver exists. |
| V1   | Analytic scalar RT         | Analytic                   | relative error        | pre-register                  | NOT_STARTED |        |            |       |
| V2   | Korkin GSIT                | Korkin et al.              | benchmark metric      | literature-supported          | NOT_STARTED |        |            |       |
| V3   | Korkin multilayer          | Korkin/MYSTIC               | benchmark metric      | literature-supported          | NOT_STARTED |        |            |       |
| V4   | Thermal slab               | Analytic                   | relative error        | pre-register                  | NOT_STARTED |        |            |       |
| V5   | Independent ARTS case      | ARTS                       | spectral residual     | pre-register                  | NOT_STARTED |        |            |       |
| V6   | Published Venus spectrum   | Primary literature          | residual/chi-square    | pre-register                  | NOT_STARTED |        |            |       |
| V7   | Spectroscopy validation    | Independent dataset         | spectral residual     | pre-register                  | NOT_STARTED |        |            |       |
| V8   | Published VIRTIS retrieval | Primary literature          | emissivity/statistics  | pre-register                  | NOT_STARTED |        |            |       |
| V9   | Independent region         | VIRTIS                      | predictive residual    | pre-register                  | NOT_STARTED |        |            |       |
| V10  | Held-out VIRTIS            | VIRTIS                      | predictive residual    | pre-register                  | NOT_STARTED |        |            |       |

Never define acceptance thresholds after looking at the result unless the threshold is explicitly exploratory and subsequently tested on another independent case.
