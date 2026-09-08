# data/

* `raw/` — **immutable during autonomous work** (CLAUDE.md §24). Never overwrite, rename or delete files here; enforced by `.claude/hooks/guardrails.sh`. Populate manually/supervised, then regenerate `RAW_MANIFEST.sha256`:

  ```bash
  find data/raw -type f -print0 | sort -z | xargs -0 sha256sum > data/RAW_MANIFEST.sha256
  chmod -R a-w data/raw
  ```

* `processed/` — derived products only. Every file here should record its parent raw product(s) (DATASET_REGISTRY.md §5).

* `benchmark/` — frozen, checksummed benchmark inputs (CLAUDE.md §30). Do not silently edit a frozen benchmark; if a definition is found incorrect, add a corrected version and document the change in DECISIONS.md.

Raw data is currently empty. See DATASET_REGISTRY.md for the authoritative role of every dataset once added.
