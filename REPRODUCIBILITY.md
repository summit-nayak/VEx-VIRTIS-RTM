# Reproducibility Guide

This document explains how to reproduce any numerical result recorded under `results/runs/`, per CLAUDE.md §23.

## Environment

1. Python version and dependency versions are pinned in `pyproject.toml` / `requirements.lock` (see T000 in TASK_QUEUE.md — not yet frozen).
2. Do not install or upgrade packages outside a TASK_QUEUE-authorised task (CLAUDE.md §25).

## Reproducing a run

Every run directory `results/runs/<run_id>/` contains:

* `manifest.json` — run ID, git commit, code version, Python version, environment/dependency-lock hash, dataset product IDs, raw-data checksums, configuration hash, atmospheric profile, spectroscopy version, cloud model, wavelength grid, vertical layers, angular streams, convergence tolerance, random seed, machine/platform info, solver mode, output files.
* `config.yaml` — full configuration used.
* `metrics.json` — quantitative results.
* `stdout.log` — execution log.
* `figures/` — generated figures, where applicable.

To reproduce:

1. Check out the git commit recorded in `manifest.json`.
2. Recreate the pinned environment from `requirements.lock`.
3. Verify `data/RAW_MANIFEST.sha256` against the raw products referenced in `manifest.json`.
4. Re-run using `config.yaml` as input.
5. Compare `metrics.json` against the newly generated output.

## Rules

* Never overwrite a successful historical run directory; create a new `run_id` and cross-reference the original (CLAUDE.md §23).
* Benchmark configurations under `data/benchmark/` or `experiments/configs/` are frozen once checksummed (CLAUDE.md §30) — do not edit them silently.
* Raw data under `data/raw/` is immutable; if its checksum changes unexpectedly, stop and mark HUMAN REVIEW REQUIRED — RAW DATA INTEGRITY (CLAUDE.md §24).

No runs have been recorded yet.
