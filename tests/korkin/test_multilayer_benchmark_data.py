"""T040A: read-only ingestion/provenance tests for the Korkin GSIT
multilayer benchmark data (`data/benchmark/korkin_gsit_multilayer/`,
TASK_QUEUE.md T040A, DECISIONS.md D038,
`tests/korkin/MULTILAYER_BENCHMARK_SPEC.md`).

**Ingestion/specification tests only.** No production multilayer RT
code exists yet (T040B onward, not started) -- this module only
parses and structurally validates the archived benchmark *data*,
mirroring `tests/korkin/test_benchmark_adapter.py::parse_reference_table`'s
own hard-check style for the single-layer case. Benchmark files are
never modified (CLAUDE.md §30 -- frozen benchmark inputs).
"""

from __future__ import annotations

import hashlib
from pathlib import Path

import numpy as np
import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]
DATA_ROOT = REPO_ROOT / "data" / "benchmark" / "korkin_gsit_multilayer"

# Frozen SHA-256 for every archived file (MULTILAYER_BENCHMARK_SPEC.md
# §1/§5, data/benchmark/korkin_gsit_multilayer/PROVENANCE.md). Any
# mismatch here means the archived data drifted from what T040A froze
# -- per CLAUDE.md §30, that requires a corrected version and a
# DECISIONS.md entry, never a silent edit.
EXPECTED_SHA256 = {
    "iprt_b1/taur.txt": "e40493fec07fc19bc3eaa36838515da6285bb1957bd4713acfbe14d12a98441b",
    "iprt_b1/RT_rad_scal_toa_ms.out": "26be090283ec9ba789389d5ee615442de6e8056504a0a6b9e05eda5991e52238",
    "iprt_b1/RT_rad_scal_loa_ms.out": "f7e3c3cc9a6d0cbb9a831ca1320d69f9f07e53836613e9efa4587bc9cb6aa1c6",
    "iprt_b1/RT_rad_scal_boa_ms.out": "939fce4910dcdedfa0184a3cd938ded2e279470aba6641907c48ba73d20689cb",
    "iprt_b2/taur_taug.txt": "b575a8b5e66e4391b7b13291cbde1b1e6ac5bb8c5e8f92c04ca813b3ce0b6812",
    "iprt_b2/RT_rad_scal_toa_ms.out": "60ae541bffb35c8caff5275d710b4d0f8ec0fae5a1e0e0791c8300cdd50a7fc6",
    "iprt_b2/RT_rad_scal_loa_ms.out": "60ddf15cce4e18ab7adebf0fcfe39c9833d5932df66472a16c664e9e4413ee67",
    "iprt_b2/RT_rad_scal_boa_ms.out": "653762b4f744a7513dc8ad80d6f272fc59b29128cc9c501f5bd3c661e8f1cf47",
    "iprt_b3/taur_taug_taua.txt": "dddc0905ebed664051ec455e3c49b7a4cdb937f68544e15ca0ea734f058fc188",
    "iprt_b3/xk1000_0838.txt": "62d37dc6d683fd5342a1232c004cfa3a480a77667e322f405ceef52ca3ceb8bd",
    "iprt_b3/xk1000_0838_iprt_original.txt": "865c2eab46b3dfd972614f48f438b5a6460a1ae234793a45dc5c8cf32548244a",
    "iprt_b3/RT_rad_scal_toa_ms.out": "cfb8b86d2e3c338283c3e6e4c2ccf70cfd3f2fd33f096f439c3b95fee6c51839",
    "iprt_b3/RT_rad_scal_loa_ms.out": "694f1dea140f94fdbf0c79b4c9d632426393105e8e5adaac6a7810681697f861",
    "iprt_b3/RT_rad_scal_boa_ms.out": "860324917728043d2de0d8ccd4a342c6ff8675fcd485777610884a9d560ee19b",
    "iprt_b3_lambert/taur_taug_taua.txt": "dddc0905ebed664051ec455e3c49b7a4cdb937f68544e15ca0ea734f058fc188",
    "iprt_b3_lambert/xk1000_0838.txt": "62d37dc6d683fd5342a1232c004cfa3a480a77667e322f405ceef52ca3ceb8bd",
    "iprt_b3_lambert/RT_rad_scal_toa_ms.out": "32814aa1c72291f806054d07345844377b1936c9ca96548e881107a178abe588",
    "iprt_b3_lambert/RT_rad_scal_loa_ms.out": "96a84907bc3c4a87c43f97fd7aab705e35d59e666a587d7f19f113b10bbf8f29",
    "iprt_b3_lambert/RT_rad_scal_boa_ms.out": "66e436ef354b4b09e7bf11352a1141eeff927acf76e96033d7ec048e8a4f3960",
}

CASE_PROFILE_FILES = {
    "iprt_b1": ("taur.txt", 3),  # hkm, tau_ray(layer), tau_ray(cumulative profile)
    "iprt_b2": ("taur_taug.txt", 5),  # hkm, tau_ray, profile, tau_gas, profile
    "iprt_b3": ("taur_taug_taua.txt", 4),  # km, tau_ray, tau_gas, tau_aer
    "iprt_b3_lambert": ("taur_taug_taua.txt", 4),
}

NAZ = 5
NUP = 18
NDN = 18
NVZ = NUP + NDN
N_LEVELS = 31  # hkm = 30..0 km, 1 km spacing (IPRT B1-B3 standard grid)
IX_HKM_1KM = 29  # 0-based row index where hkm == 1 (MULTILAYER_BENCHMARK_SPEC.md §9)


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


@pytest.mark.parametrize("relpath,expected", sorted(EXPECTED_SHA256.items()))
def test_archived_file_matches_frozen_sha256(relpath, expected):
    path = DATA_ROOT / relpath
    assert path.is_file(), f"missing archived benchmark file: {relpath}"
    assert _sha256(path) == expected, f"SHA-256 drift detected for {relpath} -- HUMAN REVIEW REQUIRED (CLAUDE.md §30)"


@pytest.mark.parametrize("case,file_ncols", sorted(CASE_PROFILE_FILES.items()))
def test_profile_file_structure(case, file_ncols):
    """Each case's own optical-depth profile file: 31 data rows (one
    per level, hkm=30..0), the expected column count, hkm monotonically
    decreasing from 30 to 0, and column 0 == integer km (this task's
    instruction 5/6 -- structural checks, not modification)."""
    fname, ncols = file_ncols
    path = DATA_ROOT / case / fname
    dat = np.loadtxt(path, skiprows=1)
    assert dat.shape == (N_LEVELS, ncols), f"{case}/{fname}: expected shape ({N_LEVELS}, {ncols}), got {dat.shape}"
    hkm = dat[:, 0]
    assert np.array_equal(hkm, np.arange(30, -1, -1)), f"{case}/{fname}: hkm column must be 30,29,...,0"
    assert np.all(np.isfinite(dat)), f"{case}/{fname}: non-finite value(s) present"
    # Column 1 (first optical-depth column) must be exactly 0 at TOA (hkm=30,
    # row 0) -- no layer exists above TOA (MULTILAYER_BENCHMARK_SPEC.md §6).
    assert dat[0, 1] == 0.0, f"{case}/{fname}: TOA row's optical-depth column must be exactly 0.0"
    # Per-layer optical depths (excluding the TOA placeholder row) must be
    # non-negative -- a physical requirement, not merely a format check.
    assert np.all(dat[1:, 1] >= 0.0), f"{case}/{fname}: negative per-layer optical depth found"


def test_loa_1km_is_an_original_physical_level():
    """MULTILAYER_BENCHMARK_SPEC.md §9: h=1km must be an EXACT input
    level (row index 29), not introduced by any later splitting --
    checked directly against the archived profile files, all four
    cases, not merely trusted from upstream's own hardcoded comment."""
    for case, (fname, _) in CASE_PROFILE_FILES.items():
        dat = np.loadtxt(DATA_ROOT / case / fname, skiprows=1)
        assert dat[IX_HKM_1KM, 0] == 1.0, f"{case}/{fname}: row {IX_HKM_1KM} must have hkm=1"


def test_case3_and_case4_share_the_identical_atmospheric_profile():
    """Case 4 (Lambertian surface) extends Case 3 with the SAME
    atmosphere (MULTILAYER_BENCHMARK_SPEC.md §3/§6) -- confirmed here
    byte-for-byte, not merely assumed from the README's own claim."""
    for fname in ("taur_taug_taua.txt", "xk1000_0838.txt"):
        b3 = (DATA_ROOT / "iprt_b3" / fname).read_bytes()
        b3l = (DATA_ROOT / "iprt_b3_lambert" / fname).read_bytes()
        assert b3 == b3l, f"{fname}: Case 3 and Case 4 profile/moment files must be byte-identical"


def test_aerosol_moment_file_structure():
    """`xk1000_0838.txt`: 1000 moments (`l=0..999`), `xk_l=(2l+1)*g_l`
    convention (finite, `xk_0==1.0` exactly, per the standard
    normalized-phase-function convention -- MULTILAYER_BENCHMARK_SPEC.md
    §5)."""
    for case in ("iprt_b3", "iprt_b3_lambert"):
        dat = np.loadtxt(DATA_ROOT / case / "xk1000_0838.txt", skiprows=1)
        assert dat.shape == (1000, 2)
        assert np.array_equal(dat[:, 0], np.arange(1000))
        assert np.all(np.isfinite(dat[:, 1]))
        assert dat[0, 1] == pytest.approx(1.0), "xk_0 must equal exactly 1.0 (normalized phase function)"


def test_aerosol_iprt_original_file_present_but_unused_reference_only():
    """`xk1000_0838_iprt_original.txt`: 1000 rows, 6 columns, no header
    -- the IPRT project's own vector/polarization phase-matrix
    coefficients, archived for provenance only (not read by any
    scalar-only case driver, MULTILAYER_BENCHMARK_SPEC.md §5)."""
    dat = np.loadtxt(DATA_ROOT / "iprt_b3" / "xk1000_0838_iprt_original.txt")
    assert dat.shape == (1000, 6)
    assert np.all(np.isfinite(dat))


@pytest.mark.parametrize("case", sorted(CASE_PROFILE_FILES))
def test_mystic_reference_files_structure(case):
    """TOA/BOA: 90 rows (18 VZA x 5 AZA); LOA: 180 rows (36 VZA x 5 AZA,
    both hemispheres -- MULTILAYER_BENCHMARK_SPEC.md §5/§18). Exactly 4
    columns (SZA, AZA, VZA, intensity); no uncertainty column present;
    all intensities finite and strictly positive."""
    for fname, expected_rows in (
        ("RT_rad_scal_toa_ms.out", NAZ * NUP),
        ("RT_rad_scal_boa_ms.out", NAZ * NDN),
        ("RT_rad_scal_loa_ms.out", NAZ * NVZ),
    ):
        dat = np.loadtxt(DATA_ROOT / case / fname)
        assert dat.shape == (expected_rows, 4), f"{case}/{fname}: expected shape ({expected_rows}, 4), got {dat.shape}"
        assert np.all(np.isfinite(dat)), f"{case}/{fname}: non-finite value(s) present"
        intensity = dat[:, 3]
        assert np.all(intensity > 0.0), f"{case}/{fname}: non-positive reference intensity found"


@pytest.mark.parametrize("case", sorted(CASE_PROFILE_FILES))
def test_mystic_reference_files_no_uncertainty_column(case):
    """This task's instruction 4: explicitly confirm the archived
    MYSTIC files carry NO Monte Carlo uncertainty/error-bar column --
    exactly 4 columns everywhere, checked structurally (not merely
    documented)."""
    for fname in ("RT_rad_scal_toa_ms.out", "RT_rad_scal_loa_ms.out", "RT_rad_scal_boa_ms.out"):
        with open(DATA_ROOT / case / fname) as f:
            first_line = f.readline()
        assert len(first_line.split()) == 4, f"{case}/{fname}: expected exactly 4 columns, found a different count"


@pytest.mark.parametrize("case", sorted(CASE_PROFILE_FILES))
def test_mystic_reference_sza_column_matches_case_geometry(case):
    """Every row's own SZA column must match the case's own frozen
    solar zenith angle (60 deg for Cases 1-2, 30 deg for Cases 3-4,
    MULTILAYER_BENCHMARK_SPEC.md §3/§6) -- an independent cross-check
    against the geometry this task froze, not merely trusted."""
    expected_sza = 60.0 if case in ("iprt_b1", "iprt_b2") else 30.0
    for fname in ("RT_rad_scal_toa_ms.out", "RT_rad_scal_loa_ms.out", "RT_rad_scal_boa_ms.out"):
        dat = np.loadtxt(DATA_ROOT / case / fname)
        assert np.all(dat[:, 0] == expected_sza), f"{case}/{fname}: SZA column must be uniformly {expected_sza}"


@pytest.mark.parametrize("case", sorted(CASE_PROFILE_FILES))
def test_mystic_reference_azimuth_grid(case):
    """AZA blocks must be the frozen {0,45,90,135,180} set, in
    AZA-outer/VZA-inner row order (MULTILAYER_BENCHMARK_SPEC.md §5) --
    checked directly against the TOA file's own AZA column."""
    dat = np.loadtxt(DATA_ROOT / case / "RT_rad_scal_toa_ms.out")
    aza = dat[:, 1].reshape(NAZ, NUP)
    for iaz, expected_az in enumerate((0.0, 45.0, 90.0, 135.0, 180.0)):
        assert np.all(aza[iaz, :] == expected_az), f"{case}: AZA block {iaz} must be uniformly {expected_az}"
