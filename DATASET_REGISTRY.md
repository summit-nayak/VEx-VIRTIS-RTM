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
| HITEMP2024_CO2_MINISET_9700_9900 | N/A — spectroscopic line database (HITEMP2024 CO2, Hargreaves et al. 2025), not an instrument dataset | Parent `02_HITEMP2024.par.bz2` (SHA-256 `10dc7564782d9fdd59ec44e442bd009b314751bb5915923edcb12a5712ed6473`); extract `02_HITEMP2024_9700.0-9900.0.par` (SHA-256 `905666f68e630039270aa65875a180594c729f8c333242ab622fd07d8cf510c6`, 1,961,360 records × 160 chars, ν 9700.0–9900.0 cm^-1) made by the human operator with HITRANonline's `hitemp_bz2_extract.py` (SHA-256 `c783f13288648ffe99d03feffeef584106dc805b9e38e2f01de80c0fd3879660`): `python3 hitemp_bz2_extract.py 02_HITEMP2024.par.bz2 9700 9900` | N/A | DEVELOPMENT (spectroscopy input; T150 ingestion validation) | No observation tuning; database parameters used unchanged | Yes — hashes here, in SPECTROSCOPY_SPEC.md §17 and in each run manifest. Stored OUTSIDE the repository at `/mnt/d/venus-rt/data/{raw,processed}/spectroscopy/hitemp2024_co2/` (not under the repo's `data/raw` symlink target `/mnt/d/venus-rt/raw-data`; `data/RAW_MANIFEST.sha256` therefore unchanged) | **LOCAL_DATA_AVAILABLE / REDISTRIBUTION_NOT_CLEARED** — never committed. T150 (D054) audit: 12 isotopologue codes, zero anomalies. |
| TIPS_2026_V1P0_PY_CO2 | N/A — partition-function package (TIPS, Gamache et al. 2025), not an instrument dataset | Archive `TIPS_2026_v1p0_py.zip` (SHA-256 `44e8d955e4cdb3006783fb0718fb14cba70cee2c19114e8fa4543c27e54b4962`, current Version-v3 supplementary Python package); extracted `2.QTpy` (SHA-256 `5c40c1cafad8117a66e597d3e4aac2feec6916ae7b816157e9465210d179b19f`) and `molecular_data.QTmol` (SHA-256 `27a7248563263ae4d6660cea80d1b59995de486966780cb4634dbd43b52fc41c`) | N/A | DEVELOPMENT (spectroscopy input) | No | Yes — as above; stored at `/mnt/d/venus-rt/data/{raw,processed}/spectroscopy/tips2025/` | **LOCAL_DATA_AVAILABLE / REDISTRIBUTION_NOT_CLEARED**. CO2 mol_id 2; 626 = key "1", Tmax 5000 K, 5000 nodes 1–5000 K at 1 K; 13 CO2 entries (incl. 646). Read only through the restricted loader `venus_rt.spectroscopy.tips_loader`; the vendor `.py` script is never executed. |

No VIRTIS/Magellan/Venus-GRAM observational datasets have been registered yet. `data/raw/` is currently empty; populate this table before any such product is used in a BENCHMARK, VALIDATION, HELD_OUT or PRIMARY_SCIENCE role.
