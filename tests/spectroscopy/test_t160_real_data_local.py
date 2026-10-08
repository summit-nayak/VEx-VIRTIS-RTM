"""T160 LOCAL real-data checks (DECISIONS.md D057).

Skipped unless the locally held, NOT-redistributable TIPS/HITEMP files are
present at their canonical repo-relative paths (`data/processed/...`). No
vendor content is committed: this file holds only paths and frozen TIPS
Q values recorded by the T160 run. The full validation is
`experiments/scripts/run_t160_multiisotope_co2.py`.
"""

from __future__ import annotations

from pathlib import Path

import numpy as np
import pytest

from venus_rt.spectroscopy.co2_isotopologues import CO2_ISOTOPOLOGUES
from venus_rt.spectroscopy.hitemp_ingest import cross_section_from_lines, stream_spectral_lines
from venus_rt.spectroscopy.multi_isotopologue import cross_section_from_mixed_lines, load_co2_partition_tables

D = Path(__file__).resolve().parents[2] / "data" / "processed" / "spectroscopy"
QTPY = D / "tips2025/2.QTpy"
QTMOL = D / "tips2025/molecular_data.QTmol"
MINISET = D / "hitemp2024_co2/02_HITEMP2024_9700.0-9900.0.par"

pytestmark = pytest.mark.skipif(not (QTPY.exists() and QTMOL.exists()), reason="local TIPS data absent (not redistributable)")

# code: (AFGL, TIPS key, Tmax, Q(296), Q(735)) -- frozen from the T160 run
FROZEN = {
    "1": ("626", "1", 5000.0, 286.093949, 1342.14426),
    "2": ("636", "2", 5000.0, 576.644065, 2764.46024),
    "3": ("628", "3", 3500.0, 607.807915, 2884.63659),
    "4": ("627", "4", 3500.0, 3542.61345, 16720.0157),
    "5": ("638", "5", 3500.0, 1225.47354, 5945.93853),
    "6": ("637", "6", 3500.0, 7141.30089, 34449.7435),
    "7": ("828", "7", 5000.0, 323.424051, 1553.69384),
    "8": ("827", "8", 3500.0, 3766.04374, 17988.7249),
    "9": ("727", "9", 5000.0, 10971.5769, 52103.2611),
    "0": ("838", "10", 5000.0, 652.241659, 3204.60216),
    "A": ("837", "11", 3500.0, 7595.0391, 37091.8263),
    "B": ("737", "12", 5000.0, 22120.475, 107395.61),
}


def test_local_tips_mapping_all_twelve_and_frozen_q():
    mapping, tables = load_co2_partition_tables(QTPY, QTMOL)
    assert mapping.unmatched_tips_tags == ("646",)
    for iso in CO2_ISOTOPOLOGUES:
        afgl, key, tmax, q296, q735 = FROZEN[iso.par_char]
        assert iso.afgl_code == afgl and mapping.by_local_id[iso.local_id] == key
        pf = tables[iso.local_id]
        assert pf.t_min_k == 1.0 and pf.t_max_k == tmax
        assert float(pf.q(296.0)) == q296 and float(pf.q(735.0)) == q735
        with pytest.raises(ValueError):
            pf.q(tmax + 1.0)


@pytest.mark.skipif(not MINISET.exists(), reason="local HITEMP miniset absent (not redistributable)")
def test_local_mixed_stream_equals_per_isotopologue_sum_narrow_window():
    _, tables = load_co2_partition_tables(QTPY, QTMOL)
    grid = (9803900 + 2 * np.arange(51)) / 1000.0
    W = 0.5
    kw = dict(temperature_k=735.0, p_total_pa=101325.0, p_co2_pa=101325.0, abundance_mode="database_native", wing_cutoff_cm_inv=W)
    lines = [ln for _, ln in stream_spectral_lines(MINISET, iso_chars=list(FROZEN), nu_min_cm_inv=grid[0] - W, nu_max_cm_inv=grid[-1] + W)]
    assert len({ln.isotopologue_id for ln in lines}) >= 4
    mixed, n = cross_section_from_mixed_lines(grid, lines, partition_functions=tables, **kw)
    total = np.zeros_like(grid)
    for iso in CO2_ISOTOPOLOGUES:
        s, _ = cross_section_from_lines(grid, [ln for ln in lines if ln.isotopologue_id == iso.local_id],
                                        partition_function=tables[iso.local_id], **kw)
        total += s
    assert n == len(lines)
    assert np.max(np.abs(mixed - total)) <= 2.0 * (n + 11) * 2.0 ** -53 * mixed.max()
