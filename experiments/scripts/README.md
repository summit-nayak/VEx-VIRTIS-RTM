# experiments/scripts/

Version-controlled scripts that run experiments and write to results/runs/<run_id>/ with full provenance (CLAUDE.md §23). Analyses that started as notebook exploration move here once they become part of the scientific pipeline (CLAUDE.md §41).

* `run_t020_absorbing_slab_validation.py` — T020 (DECISIONS.md D009): validates `venus_rt.rt.absorbing_slab_intensity` against an independent analytic reference over the case matrix in `experiments/configs/t020_absorbing_slab.yaml`, writing a full `results/runs/<run_id>/` provenance record. See VALIDATION_MATRIX.md V1.
