# Reproducibility Guide

This document explains how to reproduce any numerical result recorded under `results/runs/`, per CLAUDE.md §23.

## Environment

1. Python version and dependency versions are pinned in `pyproject.toml` / `requirements.lock` (see T000 in TASK_QUEUE.md — not yet frozen).
2. Do not install or upgrade packages outside a TASK_QUEUE-authorised task (CLAUDE.md §25).

## External storage (DECISIONS.md D003–D005)

As of 2026-09-09, this repository's *code* and its *large data products* live in two
different places:

* **WSL Linux filesystem** (`~/venus-rt`, this repository): source code, configs, git
  metadata/history, `automation/`, tests, and the Python/Miniforge environment (once
  T000 creates it).
* **Windows D: drive** (`/mnt/d/venus-rt/...`, mounted via WSL2 DrvFs): large
  observational data, processed data, benchmark payloads, run outputs, literature PDFs
  and generated figures — reached from the repository only through tracked symlinks
  (`data/raw`, `data/processed`, `data/benchmark`, `results/runs`, `results/benchmark`,
  `manuscript/figures`, `literature/files`). Git tracks the symlinks themselves (each a
  small `120000`-mode object recording the target path), never the files inside their
  targets.

Reproducing a run therefore requires, beyond the checked-out git commit and recreated
Python environment:

3. The same D: drive storage mounted at `/mnt/d/venus-rt/...` on this machine, **or**
   equivalent external storage recreated at the same relative symlink structure on a
   different machine — the D: path is machine-specific storage wiring, not portable
   scientific configuration (see `data/README.md`).
4. `data/RAW_MANIFEST.sha256` still verifies raw-data integrity regardless of where the
   physical bytes live, since it is computed by resolving `data/raw` (through the
   symlink) exactly as before.
5. Raw observational data under `data/raw` (→ `/mnt/d/venus-rt/raw-data`) remain
   immutable always, enforced by `.claude/settings.json`/`.claude/hooks/guardrails.sh`
   against both the in-repo symlink path and the real D: path.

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
