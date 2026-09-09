# venus-rt

A scientifically defensible, independently validated radiative-transfer and retrieval framework for Venus Express VIRTIS nightside observations, targeting near-infrared surface emissivity retrieval (1.02 / 1.10 / 1.18 µm surface windows), initially over Themis Regio.

This repository is governed by [CLAUDE.md](CLAUDE.md), which is authoritative for scientific method, development order, and autonomy rules. Read it first.

## Project state

* [AGENT_STATE.md](AGENT_STATE.md) — current operational state (read this before doing anything).
* [TASK_QUEUE.md](TASK_QUEUE.md) — the single active task and backlog (WIP limit = 1).
* [VALIDATION_MATRIX.md](VALIDATION_MATRIX.md) — authoritative validation ladder status (V0–V10).
* [DATASET_REGISTRY.md](DATASET_REGISTRY.md) — authoritative dataset roles (DEVELOPMENT/BENCHMARK/VALIDATION/HELD_OUT/PRIMARY_SCIENCE).
* [DECISIONS.md](DECISIONS.md) — scientific and technical decision log.
* [REFERENCES.md](REFERENCES.md) — verified reference registry.
* [CLAIMS_LEDGER.md](CLAIMS_LEDGER.md) — publishable-claim tracking.
* [KNOWN_LIMITATIONS.md](KNOWN_LIMITATIONS.md) — open assumptions requiring evidence or sensitivity tests.
* [REPRODUCIBILITY.md](REPRODUCIBILITY.md) — how to reproduce any run in `results/runs/`.
* [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md) — third-party code/license notices.

## Repository layout

See CLAUDE.md and the directory tree itself; briefly:

* `src/venus_rt/` — the solver and retrieval package (physics, spectroscopy, clouds, rt, venus, instrument, retrieval, uncertainty, validation, provenance).
* `tests/` — unit, physical-invariant, analytic, Korkin (GSIT + multilayer), ARTS-comparison, Venus, retrieval and regression tests, mirroring the validation ladder.
* `data/` — `raw/` (immutable, never modified in autonomous mode), `processed/`, `benchmark/` (frozen, checksummed benchmark inputs).
* `config/` — solver, Venus, instrument and retrieval configuration.
* `experiments/` — experiment configs/scripts.
* `results/runs/<run_id>/` — provenance-tracked numerical experiment outputs (manifest, config, metrics, logs, figures).
* `notebooks/exploratory/` — exploration only; never the sole source of a final result.
* `literature/`, `references.bib` — local literature and bibliography backing REFERENCES.md.
* `manuscript/` — figures/tables/methods/supplement for eventual publication.
* `automation/` — nightly autonomous-run scripts, pause/resume switch, guardrail-adjacent tooling.
* `.claude/` — Claude Code hooks, rules and settings enforcing the safety/process rules in CLAUDE.md.

## Storage layout

Code, git history, configs, tests, automation and the Python environment live on this
machine's WSL2 Linux filesystem. Large observational data, processed data, benchmark
payloads, run outputs, literature PDFs and generated figures live on the Windows D:
drive, reached only through tracked symlinks (`data/raw`, `data/processed`,
`data/benchmark`, `results/runs`, `results/benchmark`, `manuscript/figures`,
`literature/files`). The D: path is machine-specific storage, not portable
configuration — see [data/README.md](data/README.md) and the "External storage"
section of [REPRODUCIBILITY.md](REPRODUCIBILITY.md) for details, and DECISIONS.md
D003–D005 for the safety-architecture rationale. Raw data remains immutable always,
regardless of which physical path holds it.

## Getting started

1. Read [CLAUDE.md](CLAUDE.md) in full.
2. Read [AGENT_STATE.md](AGENT_STATE.md) for current status and blockers.
3. Complete T000 (freeze project environment) in [TASK_QUEUE.md](TASK_QUEUE.md).
4. Do not enable `automation/autonomous_run.sh` until the environment, `.claude/settings.json` hook wiring, and raw-data manifest have been reviewed by a human operator (see automation/NIGHTLY_AGENT_PROMPT.md and the operator notes at the end of this repository's setup).

## Autonomy controls

* `automation/pause.sh` creates `PAUSE_AUTOMATION` in the repo root, which halts autonomous scientific work at the next safe boundary.
* `automation/resume.sh` removes it.
* Autonomous sessions cannot modify CLAUDE.md, `.claude/`, or `automation/` themselves (enforced by `.claude/hooks/guardrails.sh`).

## Status

Scaffold only. No physics implemented yet. See VALIDATION_MATRIX.md (all NOT_STARTED) and AGENT_STATE.md.
