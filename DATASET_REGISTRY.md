# Dataset Registry

Dataset roles:

DEVELOPMENT
BENCHMARK
VALIDATION
HELD_OUT
PRIMARY_SCIENCE

| Dataset ID | Instrument | Product IDs | Region | Role | Used for tuning? | Raw checksum recorded? | Notes |
| ---------- | ---------- | ----------- | ------ | ---- | ----------------- | ----------------------- | ----- |

Rules:

1. Raw product identifiers are immutable.
2. HELD_OUT products cannot be used for parameter tuning.
3. Changing a HELD_OUT designation requires DECISIONS.md documentation.
4. Every published figure must ultimately trace to registered data products.
5. Derived files must record their parent raw products.

| KORKIN_GSIT_BENCHMARK_2022 | N/A — synthetic RT benchmark, not an instrument dataset | `test_gsit_Rayleigh_Aerosol_srf.txt` (upstream: `test_gsit_R&A_srf.txt`) @ `korkins/gsit` commit `f375e83fdb982b4ff0b23053e76ace2887cc0c14` | N/A | BENCHMARK | No — reserved for independent validation only (CLAUDE.md §2); never for parameter tuning | Yes — SHA-256 recorded in `data/benchmark/korkin_gsit/PROVENANCE.md` | Third-party reference data, no explicit upstream license (THIRD_PARTY_NOTICES.md); T030 single-layer benchmark — DONE, VALIDATION_MATRIX.md V2 PASS (DECISIONS.md D037). |
| KORKIN_GSIT_MULTILAYER_BENCHMARK_2026 | N/A — synthetic RT benchmark (IPRT B1-B3 + Lambertian-surface extension), not an instrument dataset | Four cases' `bmrk_data/{iprt_b1,iprt_b2,iprt_b3,iprt_b3_lambert}/` @ `korkins/gsit_multilayer` commit `6f24ca35e1c139c394108e91f69d5b9a42951d66` | N/A | BENCHMARK | No — reserved for independent validation only (CLAUDE.md §2); never for parameter tuning | Yes — SHA-256 recorded in `data/benchmark/korkin_gsit_multilayer/PROVENANCE.md` | Third-party reference data (profiles + MYSTIC Monte Carlo reference intensities), no explicit upstream license (THIRD_PARTY_NOTICES.md); T040 (multilayer) prerequisite, T040A provenance/spec freeze DONE (DECISIONS.md D038), T040B onward not yet started. |

No VIRTIS/Magellan/Venus-GRAM observational datasets have been registered yet. `data/raw/` is currently empty; populate this table before any such product is used in a BENCHMARK, VALIDATION, HELD_OUT or PRIMARY_SCIENCE role.
