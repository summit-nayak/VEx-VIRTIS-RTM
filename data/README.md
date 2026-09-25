# data/

As of 2026-09-09 (DECISIONS.md D005), `raw/`, `processed/` and `benchmark/` below are
**symlinks** into external storage on the Windows D: drive (mounted into this WSL2
machine via DrvFs at `/mnt/d/`), not real directories inside this git repository.
Only the symlinks themselves are tracked by git — never the files they point to. See
`REPRODUCIBILITY.md` ("External storage") and `DECISIONS.md` D003–D005 for the full
rationale and safety-architecture details.

* `raw/` → `/mnt/d/venus-rt/raw-data` — **immutable, always** (CLAUDE.md §24), not only
  during autonomous work. Never overwrite, rename or delete files here.

  Enforcement is by Claude Code's safety architecture, not filesystem permissions:
  `.claude/settings.json` (`permissions.deny`) and `.claude/hooks/guardrails.sh` both
  deny Edit/Write/Bash mutation against **either** `data/raw/**` (the in-repo symlink
  path) **or** `/mnt/d/venus-rt/raw-data/**` (the real underlying path), unconditionally.
  A `chmod -R a-w` style protection is *not* relied on as the primary mechanism here:
  D: is a DrvFs/Windows-backed mount, and POSIX permission bits are not reliably
  enforced on it (observed: every directory under `/mnt/d/venus-rt/` reports
  `drwxrwxrwx` regardless of `chmod`).

  Populate manually/supervised, then regenerate `RAW_MANIFEST.sha256`. The trailing slash
  on `data/raw/` is REQUIRED. Without it, `find` does not follow the `data/raw` symlink and
  silently writes an EMPTY manifest (found and corrected 2026-09-24, DECISIONS.md D055):

  ```bash
  find data/raw/ -type f -print0 | sort -z | xargs -0 sha256sum > data/RAW_MANIFEST.sha256
  sha256sum -c data/RAW_MANIFEST.sha256   # verify, from the repo root
  ```

  Current contents (2026-09-24): the HITEMP2024 CO2 and TIPS2025 vendor archives under
  `spectroscopy/` (LOCAL_DATA_AVAILABLE / REDISTRIBUTION_NOT_CLEARED; see DATASET_REGISTRY.md).

* `processed/` → `/mnt/d/venus-rt/processed-data` — derived products only. Every file
  here should record its parent raw product(s) (DATASET_REGISTRY.md §5).

* `benchmark/` → `/mnt/d/venus-rt/benchmarks` — frozen, checksummed benchmark inputs
  (CLAUDE.md §30). Do not silently edit a frozen benchmark; if a definition is found
  incorrect, add a corrected version and document the change in DECISIONS.md.

`raw-data` holds the two spectroscopy archives above. `processed-data` holds the T150
processed spectroscopy extracts under `spectroscopy/` (canonical path `data/processed/…`,
DECISIONS.md D056). The retired duplicate tree `/mnt/d/venus-rt/data/processed/` is no
longer used. See DATASET_REGISTRY.md for the authoritative
role of every dataset once added.

## Machine-specific storage — not portable configuration

`/mnt/d/venus-rt/...` is a path specific to *this* WSL2 machine's D: drive mount. It is
storage wiring, not scientific configuration: cloning this repository onto another
machine reproduces the symlinks (they are ordinary tracked git objects), but following
them requires that machine to provide its own equivalent external storage at the same
path, or the symlinks to be recreated pointing elsewhere. Nothing under `/mnt/d/` is
ever committed — see `REPRODUCIBILITY.md` for what that means for reproducing a run.
