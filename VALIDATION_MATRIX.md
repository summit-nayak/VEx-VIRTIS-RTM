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
| V0.1 | Zero optical-depth limit   | Analytic                   | relative error        | TBD from numerical precision | NOT_STARTED |        |            |       |
| V0.2 | Non-negative radiance      | Physical invariant         | violations             | 0                             | NOT_STARTED |        |            |       |
| V0.3 | Vertical-grid convergence  | Internal convergence study | relative difference   | pre-register before run       | NOT_STARTED |        |            |       |
| V0.4 | Angular convergence        | Internal convergence study | relative difference   | pre-register before run       | NOT_STARTED |        |            |       |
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
