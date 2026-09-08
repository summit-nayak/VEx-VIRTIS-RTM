# tests/

Test subdirectories mirror the validation ladder in VALIDATION_MATRIX.md and the development hierarchy in CLAUDE.md §3:

| Directory | Validation stage(s) |
| --------- | -------------------- |
| `unit/` | Ordinary unit tests for any module |
| `invariants/` | V0 — physical-invariant tests (non-negative radiance, optical-depth limits, convergence, conservation) |
| `analytic/` | V1 — analytic radiative-transfer solutions |
| `korkin/` | V2 — original Korkin GSIT benchmark cases |
| `multilayer/` | V3 — Korkin multilayer/MYSTIC benchmark cases |
| `arts/` | V5 — independent ARTS equivalent-physics comparison |
| `venus/` | Venus-specific physics (atmosphere, spectroscopy, clouds), V6-V7 |
| `retrieval/` | Multi-spectrum retrieval, synthetic-retrieval tests |
| `regression/` | Regression fixtures for TRUSTED modules (CLAUDE.md §29) |

No tests exist yet beyond a placeholder. Never weaken a benchmark tolerance merely to make a test pass (CLAUDE.md §29) — any tolerance change needs a DECISIONS.md entry.
