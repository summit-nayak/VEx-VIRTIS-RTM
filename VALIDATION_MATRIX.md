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
| V0.1 | Zero optical-depth limit   | Analytic (exp(-tau) exact) | exact equality at tau=0; monotonicity/boundedness elsewhere | 0.0 (exact); no tolerance needed | PASS | T020_absorbing_slab_analytic_20260909T143153Z | | T010/D008 kernel (`beer_lambert_transmittance`) now exercised against a real (if minimal) RT calculation: `tests/analytic/test_absorbing_slab.py::test_zero_optical_depth_limit_gives_exact_incident_intensity` (T020/D009). Promoted IMPLEMENTED→PASS on this evidence. |
| V0.2 | Non-negative radiance      | Physical invariant         | violations             | 0 (atol=0 by default; caller may pass a machine-epsilon-derived atol for their own rounding noise) | PASS | T020_absorbing_slab_analytic_20260909T143153Z | | T010/D008 checker (`assert_non_negative`) now exercised against a real (if minimal) RT calculation: `tests/analytic/test_absorbing_slab.py::test_output_is_non_negative_for_physical_inputs` (T020/D009). Promoted IMPLEMENTED→PASS on this evidence. |
| V0.3 | Vertical-grid convergence  | Internal convergence study | relative difference   | pre-register before run       | PARTIAL     | | | T010/D008: generic convergence machinery (`richardson_observed_order`, `assert_convergent_sequence`, `src/venus_rt/validation/convergence.py`) implemented and tested against textbook mathematical sequences (`tests/invariants/test_convergence_utilities.py`). The vertical-layer-refinement application itself is deferred (skip-stub in `tests/invariants/test_solver_dependent_invariants_deferred.py`) until a solver exists to refine. |
| V0.4 | Angular convergence        | Internal convergence study | relative difference   | pre-register before run       | PARTIAL     | | | T010/D008: same generic convergence machinery as V0.3 (method-agnostic). The angular-quadrature-refinement application itself is deferred (skip-stub) until a solver exists. |
| V1   | Analytic scalar RT         | Analytic (Beer-Lambert, `I0*exp(-tau/mu)`, hand-derived reference using Python's stdlib `math.exp`, independent of the implementation's `numpy`-based code path) | relative error | rtol = 1e-12 (pre-registered before running the comparison; IEEE-754 double-precision floating-point error analysis: exp/division/multiplication accumulate to ~1e-15-level relative error, 1e-12 gives ~3 orders of magnitude headroom while remaining far tighter than any physically meaningful discrepancy — see DECISIONS.md D009) | PASS | T020_absorbing_slab_analytic_20260909T143153Z | | T020/D009: `absorbing_slab_intensity` (purely absorbing, non-scattering, non-emitting plane-parallel slab; upward beam, mu>0) validated against the independent reference across a 10-case matrix (tau=0, thin, ~1, thick, multiple mu) — max relative error 0.0, well within rtol. `tests/analytic/test_absorbing_slab.py` (26 tests). This is the first genuine RT-solver validation in the project; scope is limited to pure absorption — no scattering/emission/surface/multilayer. |
| V2   | Korkin GSIT                | Korkin et al. (Korkin2022CPC, relative error vs. external code IPOL) | relative_error_percent(sim,ref) = abs(sim-ref)/abs(ref)*100, max & mean, separately for TOA/BOA | AUTHOR-REPORTED: Rayleigh TOA/BOA max/mean 0.02/0.02/0.02/0.02%; Aerosol TOA max/mean 0.10/0.07%, BOA max/mean 0.12/0.06% (pre-registered before any comparison; DECISIONS.md D011) | NOT_STARTED | | | T030A/D011: benchmark specification frozen and pre-registered (`experiments/configs/t030_korkin_single_layer_benchmark.yaml`, `tests/korkin/BENCHMARK_SPEC.md`) — no solver implementation exists, so Status correctly remains NOT_STARTED (project schema has no "READY"/"PRE-REGISTERED" value; not invented here). Publication-vs-repository-state question PARTIALLY RESOLVED (provable no-op for Rayleigh's phase-function-moment count, genuinely ambiguous for Aerosol's). |
| V3   | Korkin multilayer          | Korkin/MYSTIC               | benchmark metric      | literature-supported          | NOT_STARTED |        |            |       |
| V4   | Thermal slab               | Analytic                   | relative error        | pre-register                  | NOT_STARTED |        |            |       |
| V5   | Independent ARTS case      | ARTS                       | spectral residual     | pre-register                  | NOT_STARTED |        |            |       |
| V6   | Published Venus spectrum   | Primary literature          | residual/chi-square    | pre-register                  | NOT_STARTED |        |            |       |
| V7   | Spectroscopy validation    | Independent dataset         | spectral residual     | pre-register                  | NOT_STARTED |        |            |       |
| V8   | Published VIRTIS retrieval | Primary literature          | emissivity/statistics  | pre-register                  | NOT_STARTED |        |            |       |
| V9   | Independent region         | VIRTIS                      | predictive residual    | pre-register                  | NOT_STARTED |        |            |       |
| V10  | Held-out VIRTIS            | VIRTIS                      | predictive residual    | pre-register                  | NOT_STARTED |        |            |       |

Never define acceptance thresholds after looking at the result unless the threshold is explicitly exploratory and subsequently tested on another independent case.
