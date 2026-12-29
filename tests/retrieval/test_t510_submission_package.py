"""Acceptance tests for Task T510 (Reproducibility Package Generation)."""

from __future__ import annotations

import csv
from pathlib import Path
import struct
import subprocess
import sys
import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]
PKG_DIR = REPO_ROOT / "results" / "submission_package"
DATA_DIR = PKG_DIR / "data"
GIS_DIR = PKG_DIR / "gis"
SCRIPTS_DIR = PKG_DIR / "scripts"

OBS_CSV = DATA_DIR / "virtis_89_footprints.csv"
VAL_CSV = DATA_DIR / "validation_ensemble_results.csv"
SHP_FILE = GIS_DIR / "Venus_Global_Geology_IvanovHead_2011.shp"
SHX_FILE = GIS_DIR / "Venus_Global_Geology_IvanovHead_2011.shx"
DBF_FILE = GIS_DIR / "Venus_Global_Geology_IvanovHead_2011.dbf"
PRJ_FILE = GIS_DIR / "Venus_Global_Geology_IvanovHead_2011.prj"
INFERENCE_SCRIPT = SCRIPTS_DIR / "calibration_inference.py"
README_FILE = PKG_DIR / "README.md"


def test_t510_directory_structure_exists() -> None:
    """Verify that the package root and all three subdirectories exist."""
    assert PKG_DIR.is_dir(), f"Missing directory: {PKG_DIR}"
    assert DATA_DIR.is_dir(), f"Missing directory: {DATA_DIR}"
    assert GIS_DIR.is_dir(), f"Missing directory: {GIS_DIR}"
    assert SCRIPTS_DIR.is_dir(), f"Missing directory: {SCRIPTS_DIR}"
    assert README_FILE.is_file(), f"Missing README: {README_FILE}"


def test_t510_observational_data_csv() -> None:
    """Verify observational 89 footprints CSV format, columns, and data counts."""
    assert OBS_CSV.is_file(), f"Missing CSV: {OBS_CSV}"
    assert OBS_CSV.stat().st_size > 0

    with open(OBS_CSV, "r", encoding="utf-8") as f:
        reader = csv.DictReader(f)
        expected_cols = [
            "Footprint_ID",
            "Latitude",
            "Longitude",
            "Magellan_Elevation_km",
            "Raw_Retrieved_Emissivity_1_02um",
            "Geological_Class_Gi",
        ]
        assert reader.fieldnames == expected_cols, f"Column mismatch: {reader.fieldnames}"

        rows = list(reader)

    assert len(rows) == 89, f"Expected exactly 89 footprints, got {len(rows)}"

    plains_count = sum(1 for r in rows if r["Geological_Class_Gi"] == "1")
    tessera_count = sum(1 for r in rows if r["Geological_Class_Gi"] == "0")
    assert plains_count == 67, f"Expected 67 Plains footprints, got {plains_count}"
    assert tessera_count == 22, f"Expected 22 Tesserae footprints, got {tessera_count}"

    alts = [float(r["Magellan_Elevation_km"]) for r in rows]
    assert min(alts) >= 0.50, f"Elevation {min(alts)} km below lower common support threshold"
    assert max(alts) <= 1.85, f"Elevation {max(alts)} km above upper common support threshold"


def test_t510_validation_ensemble_csv() -> None:
    """Verify validation ensemble CSV format, columns, realization count, and empirical coverage."""
    assert VAL_CSV.is_file(), f"Missing CSV: {VAL_CSV}"
    assert VAL_CSV.stat().st_size > 0

    with open(VAL_CSV, "r", encoding="utf-8") as f:
        reader = csv.DictReader(f)
        expected_cols = [
            "Realization_ID",
            "Injected_Contrast_Delta",
            "Baseline_Emissivity",
            "Recovered_Contrast_B",
            "Calibrated_Contrast_Delta_corr",
            "Lower_95_CI",
            "Upper_95_CI",
            "Covered_Truth_Bool",
        ]
        assert reader.fieldnames == expected_cols, f"Column mismatch: {reader.fieldnames}"

        rows = list(reader)

    assert len(rows) == 800, f"Expected 800 validation realizations, got {len(rows)}"

    # Check coverage
    covered_count = sum(1 for r in rows if r["Covered_Truth_Bool"] == "TRUE")
    coverage_pct = (covered_count / len(rows)) * 100.0
    assert 92.0 <= coverage_pct <= 98.0, (
        f"Empirical coverage {coverage_pct:.2f}% deviates significantly from nominal 95.0%"
    )


def test_t510_gis_shapefile_bundle() -> None:
    """Verify that all components of the ESRI Shapefile bundle exist and are valid binaries."""
    for fpath in [SHP_FILE, SHX_FILE, DBF_FILE, PRJ_FILE]:
        assert fpath.is_file(), f"Missing GIS file: {fpath}"
        assert fpath.stat().st_size > 0, f"Empty GIS file: {fpath}"

    # Verify SHP header (100 bytes, File code 9994, ShapeType 5 = Polygon)
    with open(SHP_FILE, "rb") as f:
        shp_hdr = f.read(100)
    assert len(shp_hdr) == 100
    file_code, _, _, _, _, _, length_words = struct.unpack(">7i", shp_hdr[:28])
    version, shape_type = struct.unpack("<2i", shp_hdr[28:36])
    assert file_code == 9994, f"Invalid SHP file code: {file_code}"
    assert shape_type == 5, f"Expected Polygon shape type (5), got {shape_type}"
    assert length_words * 2 == SHP_FILE.stat().st_size

    # Verify PRJ content contains Venus 2000 datum
    with open(PRJ_FILE, "r", encoding="ascii") as f:
        prj_text = f.read()
    assert "Venus_2000" in prj_text


def test_t510_standalone_inference_reproduction() -> None:
    """Verify that calibration_inference.py executes independently and reproduces expected results."""
    assert INFERENCE_SCRIPT.is_file(), f"Missing script: {INFERENCE_SCRIPT}"

    res = subprocess.run(
        [sys.executable, str(INFERENCE_SCRIPT)],
        cwd=str(REPO_ROOT),
        capture_output=True,
        text=True,
        check=False,
    )
    assert res.returncode == 0, f"Inference script failed with error:\n{res.stderr}"

    stdout = res.stdout
    assert "+0.0454" in stdout, f"Missing expected point estimate +0.0454 in output:\n{stdout}"
    assert "[-0.0814, +0.1722]" in stdout, f"Missing expected 95% CI in output:\n{stdout}"
    assert "SUCCESS: Standalone inference verified!" in stdout
