"""T150 LOCAL real-data integration checks (DECISIONS.md D054).

Skipped unless the locally held, NOT-redistributable TIPS/HITEMP files are
present at their external paths. No vendor content is committed: this
file holds only paths, hashes and the frozen key values stated in the
T150 task. The full audit/spectra run is
`experiments/scripts/run_t150_real_hitemp_tips_validation.py`.
"""

from __future__ import annotations

import hashlib
from pathlib import Path

import pytest

from venus_rt.spectroscopy.hitemp_ingest import stream_par_records
from venus_rt.spectroscopy.tips_loader import load_tips_molecule_metadata, load_tips_partition_table

# Canonical repo-relative processed store (data/processed -> /mnt/d/venus-rt/processed-data;
# DECISIONS.md D056). The retired /mnt/d/venus-rt/data/processed tree is not used.
D = Path(__file__).resolve().parents[2] / "data" / "processed"
QTPY = D / "spectroscopy/tips2025/2.QTpy"
QTMOL = D / "spectroscopy/tips2025/molecular_data.QTmol"
MINISET = D / "spectroscopy/hitemp2024_co2/02_HITEMP2024_9700.0-9900.0.par"

pytestmark = pytest.mark.skipif(not (QTPY.exists() and QTMOL.exists()), reason="local TIPS data absent (not redistributable)")


def _sha(p):
    return hashlib.sha256(p.read_bytes()).hexdigest()


def test_local_tips_hashes():
    assert _sha(QTPY) == "5c40c1cafad8117a66e597d3e4aac2feec6916ae7b816157e9465210d179b19f"
    assert _sha(QTMOL) == "27a7248563263ae4d6660cea80d1b59995de486966780cb4634dbd43b52fc41c"


def test_local_tips_626_table():
    meta = load_tips_molecule_metadata(QTMOL, "CO2")
    assert meta.mol_id == 2 and meta.key_for_tag("626") == "1" and meta.isotopologues["1"].t_max_k == 5000.0
    assert len(meta.isotopologues) == 13 and meta.key_for_tag("646") == "13"
    pf = load_tips_partition_table(QTPY, "1")
    assert pf.temperature_grid_k.size == 5000 and pf.t_min_k == 1.0 and pf.t_max_k == 5000.0
    assert float(pf.q(296.0)) == 286.093949 and float(pf.q(735.0)) == 1342.14426
    assert float(pf.q(1.0)) == 1.17230257 and float(pf.q(5000.0)) == 887490.742
    assert float(pf.q(735.5)) == pytest.approx(0.5 * (float(pf.q(735.0)) + float(pf.q(736.0))), rel=1e-15)


@pytest.mark.skipif(not MINISET.exists(), reason="local HITEMP miniset absent (not redistributable)")
def test_local_miniset_size_and_first_records():
    assert MINISET.stat().st_size == 1_961_360 * 161
    it = stream_par_records(MINISET)
    first = [r for _, r in (next(it) for _ in range(5))]
    assert first[0].nu == 9700.0 and all(r.molecule_id == 2 for r in first)
