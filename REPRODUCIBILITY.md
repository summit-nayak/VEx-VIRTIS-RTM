# Reproducibility Guide

This document explains how to reproduce any numerical result recorded under `results/runs/`, per CLAUDE.md §23.

## Environment

Frozen by T000 (TASK_QUEUE.md); see DECISIONS.md D001–D007 for the full history and
rationale.

1. **Miniforge location convention**: Miniforge3 lives at `$HOME/miniforge3` on the WSL
   Linux filesystem — never on the D: drive (DECISIONS.md D002/D005: D: is for large
   data, not code/environment). `conda`/`mamba` are at `$HOME/miniforge3/bin/`.
2. **Environment creation** (the intentional, human-readable package list — python=3.11,
   numpy, scipy, pytest, pip, from conda-forge):
   ```bash
   $HOME/miniforge3/bin/mamba env create -f environment.yml
   ```
3. **Exact-lock recreation** (the frozen, linux-64-exact reproduction — see D007 for why
   this is a separate file from `environment.yml`, and why it isn't named
   `requirements.lock`):
   ```bash
   $HOME/miniforge3/bin/conda create --name venus-rt --file conda-linux-64.lock
   ```
   Regenerate `conda-linux-64.lock` after any authorised environment change with
   `conda list -n venus-rt --explicit --md5 > conda-linux-64.lock` (then restore its
   header comment, which `conda list` does not write).
4. **Editable local package install** (kept as a separate, explicit step — not part of
   `environment.yml`/`conda-linux-64.lock`, since it is not a conda-managed package):
   ```bash
   $HOME/miniforge3/envs/venus-rt/bin/python -m pip install --no-deps -e .
   ```
5. **Test command**:
   ```bash
   $HOME/miniforge3/envs/venus-rt/bin/python -m pytest tests/ -q
   ```
6. **PyARTS is intentionally deferred** — not in `environment.yml`, `conda-linux-64.lock`,
   or `pyproject.toml`. It is needed only at validation stage V5 (CLAUDE.md §3/§18), after
   a validated reference solver exists (CLAUDE.md §4); installing it earlier would violate
   the development hierarchy. See DECISIONS.md D001 and REFERENCES/VALIDATION_MATRIX for
   when it becomes appropriate.
7. Do not install or upgrade packages outside a TASK_QUEUE-authorised task (CLAUDE.md §25).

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
2. Recreate the pinned environment from `conda-linux-64.lock`, then install the local
   package (`python -m pip install --no-deps -e .`) — see "Environment" above.
3. Verify `data/RAW_MANIFEST.sha256` against the raw products referenced in `manifest.json`.
4. Re-run using `config.yaml` as input.
5. Compare `metrics.json` against the newly generated output.

## Rules

* Never overwrite a successful historical run directory; create a new `run_id` and cross-reference the original (CLAUDE.md §23).
* Benchmark configurations under `data/benchmark/` or `experiments/configs/` are frozen once checksummed (CLAUDE.md §30) — do not edit them silently.
* Raw data under `data/raw/` is immutable; if its checksum changes unexpectedly, stop and mark HUMAN REVIEW REQUIRED — RAW DATA INTEGRITY (CLAUDE.md §24).

No runs have been recorded yet.
