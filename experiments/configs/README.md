# experiments/configs/

Experiment configuration files (solver/atmosphere/spectroscopy/cloud/retrieval settings) referenced by results/runs/<run_id>/config.yaml. Frozen benchmark configurations are checksummed here or under data/benchmark/ (CLAUDE.md §30).

* `t020_absorbing_slab.yaml` — T020 (DECISIONS.md D009): the frozen validation case matrix (I0, tau, mu triples) and pre-registered rtol for `experiments/scripts/run_t020_absorbing_slab_validation.py`. Written as JSON text (a valid YAML 1.2 subset) since no YAML library is installed yet — see the script's module docstring.
