"""Acceptance and unit tests for regional retrieval mapping, destriping, and HDF5 storage (T320)."""

import sys
from pathlib import Path
import tempfile
import h5py
import numpy as np
import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from experiments.scripts.run_t320_global_map import (
    apply_dbscan_destriping,
    save_retrieval_map_hdf5,
)


def test_dbscan_destriping_outlier_mitigation():
    """Verify DBSCAN and spatial median destriping isolates and corrects pushbroom stripe artifacts."""
    np.random.seed(42)

    # Create a 2D smooth planetary emissivity field (e.g. 0.65 to 0.85)
    lats = np.linspace(-75.0, -25.0, 10)
    lons = np.linspace(280.0, 330.0, 6)
    lat_grid, lon_grid = np.meshgrid(lats, lons)
    lat_flat = lat_grid.flatten()
    lon_flat = lon_grid.flatten()

    # Ground truth smooth emissivity with slight gradient
    true_emissivity = 0.70 + 0.15 * ((lat_flat + 75.0) / 50.0)

    # Ingest pushbroom striping artifacts (e.g. 3 detector readout spikes)
    noisy_emissivity = true_emissivity.copy()
    stripe_indices = [5, 23, 47]
    noisy_emissivity[stripe_indices] += 0.35  # extreme instrumental spikes

    # Apply destriping
    destriped, outliers = apply_dbscan_destriping(
        lat_flat,
        lon_flat,
        noisy_emissivity,
        eps=0.8,
        min_samples=3,
        k_neighbors=4,
    )

    # Verification:
    # 1. Outlier detector flags all injected pushbroom spikes
    for idx in stripe_indices:
        assert outliers[idx], f"Expected index {idx} to be flagged as an outlier stripe."

    # 2. Destriped values at outlier indices are brought back close to ground truth
    for idx in stripe_indices:
        err_raw = abs(noisy_emissivity[idx] - true_emissivity[idx])
        err_clean = abs(destriped[idx] - true_emissivity[idx])
        assert err_clean < err_raw
        assert err_clean < 0.10

    # 3. Non-outlier points are preserved
    clean_indices = [i for i in range(len(lat_flat)) if i not in stripe_indices]
    for idx in clean_indices:
        assert not outliers[idx]
        assert np.isclose(destriped[idx], noisy_emissivity[idx])


def test_hdf5_storage_schema_roundtrip():
    """Verify retrieval map dataset and metadata roundtrip via HDF5 self-describing store."""
    with tempfile.NamedTemporaryFile(suffix=".h5") as tmp_file:
        h5_path = Path(tmp_file.name)

        n_pts = 20
        test_data = {
            "latitude": np.linspace(-70.0, -30.0, n_pts, dtype=np.float64),
            "longitude": np.linspace(290.0, 330.0, n_pts, dtype=np.float64),
            "elevation": np.zeros(n_pts, dtype=np.float64),
            "emissivity_raw": np.full(n_pts, 0.75, dtype=np.float64),
            "emissivity_destriped": np.full(n_pts, 0.75, dtype=np.float64),
            "cloud_scale": np.full(n_pts, 1.1, dtype=np.float64),
            "cost_chi2": np.full(n_pts, 1500.0, dtype=np.float64),
            "dofs": np.full(n_pts, 1.2, dtype=np.float64),
            "converged": np.ones(n_pts, dtype=bool),
            "outlier_flag": np.zeros(n_pts, dtype=bool),
        }
        test_attrs = {
            "orbit": "112",
            "target": "Venus / Themis Regio",
            "instrument": "VIRTIS-M-IR",
            "retrieval_method": "Optimal Estimation",
            "n_pixels": n_pts,
        }

        # Save to HDF5
        save_retrieval_map_hdf5(h5_path, test_data, test_attrs)

        # Read back and verify
        with h5py.File(h5_path, "r") as h5f:
            assert h5f.attrs["orbit"] == "112"
            assert h5f.attrs["target"] == "Venus / Themis Regio"
            assert h5f.attrs["n_pixels"] == n_pts

            for k in test_data:
                assert k in h5f, f"Missing dataset {k} in HDF5 file."
                loaded = h5f[k][:]
                assert np.array_equal(loaded, test_data[k]), f"Mismatch in dataset {k}."
