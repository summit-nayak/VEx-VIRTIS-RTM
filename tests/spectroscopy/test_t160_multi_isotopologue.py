"""T160: multi-isotopologue CO2 mapping and mixed-stream accumulation
(SPECTROSCOPY_SPEC.md §18, DECISIONS.md D057).

SYNTHETIC fixtures only (in-test TIPS pickles and synthetic lines). The
real-data checks live in `test_t150_real_data_local.py` (skipped when the
local vendor files are absent) and in
`experiments/scripts/run_t160_multiisotope_co2.py`.
"""

from __future__ import annotations

import pickle
from decimal import Decimal

import numpy as np
import pytest

from venus_rt.spectroscopy.absorption import SpectralLine, line_set_cross_section, line_state
from venus_rt.spectroscopy.co2_isotopologues import CO2_ISOTOPOLOGUES, isotopologue_by_afgl
from venus_rt.spectroscopy.hitemp_ingest import cross_section_from_lines
from venus_rt.spectroscopy.multi_isotopologue import (
    cross_section_from_mixed_lines,
    load_co2_partition_tables,
    map_hitemp_co2_to_tips,
)
from venus_rt.spectroscopy.partition_function import PartitionFunctionTable
from venus_rt.spectroscopy.tips_loader import load_tips_molecule_metadata
from venus_rt.validation.spectroscopy_oracle import NIST_ATOMIC_MASS_U, oracle_co2_molar_mass_g_per_mol

ATM = 101325.0
TAGS13 = [i.afgl_code for i in CO2_ISOTOPOLOGUES] + ["646"]


def _meta_dict(tags=TAGS13):
    keys = [str(k + 1) for k in range(len(tags))]
    d = {"mol_id": 2, "list_iso": keys}
    for k, t in zip(keys, tags):
        d[k] = {"tag": t, "g_si": "1.", "Tmax": np.float64(1000.0)}
    return {"CO2": d}


def _write_meta(tmp_path, tags=TAGS13):
    p = tmp_path / "molecular_data.QTmol"
    p.write_bytes(pickle.dumps(_meta_dict(tags), protocol=4))
    return p


def _q(T, k):
    return (1.0 + 0.9 * T + 2e-4 * T * T) * (k + 1)


def _write_qtpy(tmp_path, n_keys=13):
    root = {str(k + 1): {np.float64(t): np.float64(_q(t, k)) for t in range(1, 1001)} for k in range(n_keys)}
    p = tmp_path / "2.QTpy"
    p.write_bytes(pickle.dumps(root, protocol=4))
    return p


# ---------------------------------------------------------------- mapping


def test_mapping_all_twelve_by_tag_and_646_unmatched(tmp_path):
    meta = load_tips_molecule_metadata(_write_meta(tmp_path), "CO2")
    mp = map_hitemp_co2_to_tips(meta)
    assert len(mp.by_local_id) == 12
    for iso in CO2_ISOTOPOLOGUES:
        assert meta.isotopologues[mp.by_local_id[iso.local_id]].tag == iso.afgl_code
    assert mp.unmatched_tips_tags == ("646",)


def test_mapping_follows_tags_not_key_order(tmp_path):
    tags = list(reversed(TAGS13))
    meta = load_tips_molecule_metadata(_write_meta(tmp_path, tags), "CO2")
    mp = map_hitemp_co2_to_tips(meta)
    assert mp.by_local_id[1] == str(tags.index("626") + 1)


def test_mapping_rejects_missing_and_ambiguous_tags(tmp_path):
    missing = [t for t in TAGS13 if t != "737"]
    with pytest.raises(KeyError):
        map_hitemp_co2_to_tips(load_tips_molecule_metadata(_write_meta(tmp_path, missing), "CO2"))
    dup = TAGS13 + ["838"]
    with pytest.raises(KeyError):
        map_hitemp_co2_to_tips(load_tips_molecule_metadata(_write_meta(tmp_path, dup), "CO2"))


def test_load_co2_partition_tables_uses_each_isotopologues_own_table(tmp_path):
    mp, tables = load_co2_partition_tables(_write_qtpy(tmp_path), _write_meta(tmp_path))
    assert sorted(tables) == list(range(1, 13))
    for lid, key in mp.by_local_id.items():
        assert float(tables[lid].q(296.0)) == _q(296.0, int(key) - 1)


# ---------------------------------------------------------------- mixed-stream accumulation


def _tables():
    T = np.arange(1.0, 1001.0)
    return {iso.local_id: PartitionFunctionTable(T, _q(T, iso.local_id)) for iso in CO2_ISOTOPOLOGUES}


def _mixed_lines(n=60):
    out = []
    for k in range(n):
        iso = CO2_ISOTOPOLOGUES[(k * 5) % 12]
        out.append(SpectralLine(
            nu0_cm_inv=9803.0 + 0.029 * k, s_ref=1e-26 * (1.0 + (k * 7919 % 13)), e_lower_cm_inv=10.0 * (k % 11),
            gamma_air=0.07, gamma_self=0.08 + 0.001 * (k % 5), n_air=0.7, isotopologue_id=iso.local_id,
            molar_mass_g_per_mol=iso.molar_mass_g_per_mol, reference_abundance=iso.terrestrial_abundance))
    return out


GRID = (9803500 + 2 * np.arange(501)) / 1000.0
COND = dict(temperature_k=735.0, p_total_pa=ATM, p_co2_pa=ATM)
KW = dict(**COND, abundance_mode="database_native", wing_cutoff_cm_inv=0.5)


@pytest.mark.parametrize("chunk", [1, 7, 59, 60, 4096])
def test_mixed_chunk_invariance_is_bitwise(chunk):
    ref, n_ref = cross_section_from_mixed_lines(GRID, _mixed_lines(), partition_functions=_tables(), chunk_size=4096, **KW)
    got, n = cross_section_from_mixed_lines(GRID, iter(_mixed_lines()), partition_functions=_tables(), chunk_size=chunk, **KW)
    assert n == n_ref == 60
    np.testing.assert_array_equal(got, ref)


def test_mixed_stream_uses_each_lines_own_table_and_equals_t140_line_set():
    tables = _tables()
    lines = _mixed_lines()
    got, _ = cross_section_from_mixed_lines(GRID, lines, partition_functions=tables, **KW)
    states = [line_state(ln, **COND, partition_function=tables[ln.isotopologue_id], abundance_mode="database_native") for ln in lines]
    np.testing.assert_array_equal(got, line_set_cross_section(GRID, states, wing_cutoff_cm_inv=0.5))
    # wrong-table control: using the 626 table for every line changes the result
    wrong = [line_state(ln, **COND, partition_function=tables[1], abundance_mode="database_native") for ln in lines]
    assert not np.array_equal(got, line_set_cross_section(GRID, wrong, wing_cutoff_cm_inv=0.5))


def test_mixed_equals_sum_of_single_isotopologue_t150_spectra():
    tables = _tables()
    lines = _mixed_lines()
    mixed, _ = cross_section_from_mixed_lines(GRID, lines, partition_functions=tables, **KW)
    total = np.zeros_like(GRID)
    for iso in CO2_ISOTOPOLOGUES:
        sub = [ln for ln in lines if ln.isotopologue_id == iso.local_id]
        s, _ = cross_section_from_lines(GRID, sub, partition_function=tables[iso.local_id], **KW)
        total += s
    assert np.max(np.abs(mixed - total)) <= 1e-14 * mixed.max()


def test_missing_partition_table_raises_never_substitutes():
    tables = _tables()
    del tables[12]
    with pytest.raises(KeyError, match="local ID 12"):
        cross_section_from_mixed_lines(GRID, _mixed_lines(), partition_functions=tables, **KW)


def test_database_native_rejects_planetary_abundances_and_applies_no_factor():
    tables = _tables()
    with pytest.raises(ValueError, match="database_native"):
        cross_section_from_mixed_lines(GRID, _mixed_lines(), partition_functions=tables,
                                       planetary_abundances={i.local_id: 0.5 for i in CO2_ISOTOPOLOGUES}, **KW)
    for ln in _mixed_lines(12):
        st = line_state(ln, **COND, partition_function=tables[ln.isotopologue_id], abundance_mode="database_native")
        assert st.abundance_scale == 1.0 and st.s_effective == st.s_t


def test_multi_isotopologue_abundance_double_count_negative_control():
    """Re-applying terrestrial fractions to database-native per-isotopologue
    spectra scales each by exactly I_a (<< 1 for the minor ones): detectably wrong."""
    tables = _tables()
    lines = _mixed_lines()
    total = np.zeros_like(GRID)
    wrong = np.zeros_like(GRID)
    for iso in CO2_ISOTOPOLOGUES:
        sub = [ln for ln in lines if ln.isotopologue_id == iso.local_id]
        s, _ = cross_section_from_mixed_lines(GRID, sub, partition_functions=tables, **KW)
        total += s
        wrong += iso.terrestrial_abundance * s
        nz = s > 0
        np.testing.assert_allclose(iso.terrestrial_abundance * s[nz] / s[nz], iso.terrestrial_abundance, rtol=1e-15)
    assert np.max(wrong / total) < 0.99


def test_planetary_renormalized_mode_requires_per_isotopologue_abundances():
    tables = _tables()
    a = {i.local_id: i.terrestrial_abundance for i in CO2_ISOTOPOLOGUES}
    got, _ = cross_section_from_mixed_lines(GRID, _mixed_lines(), partition_functions=tables, planetary_abundances=a,
                                            **{**KW, "abundance_mode": "planetary_renormalized"})
    ref, _ = cross_section_from_mixed_lines(GRID, _mixed_lines(), partition_functions=tables, **KW)
    np.testing.assert_allclose(got, ref, rtol=1e-15, atol=0.0)


# ---------------------------------------------------------------- NIST mass oracle


def test_nist_mass_oracle_composition():
    assert oracle_co2_molar_mass_g_per_mol("626") == Decimal("12") + 2 * Decimal(NIST_ATOMIC_MASS_U["16O"])
    assert oracle_co2_molar_mass_g_per_mol("837") == (Decimal(NIST_ATOMIC_MASS_U["18O"]) + Decimal(NIST_ATOMIC_MASS_U["13C"])
                                                      + Decimal(NIST_ATOMIC_MASS_U["17O"]))
    for bad in ("646", "62", "926", "6266"):
        with pytest.raises(ValueError):
            oracle_co2_molar_mass_g_per_mol(bad)


@pytest.mark.parametrize("iso", CO2_ISOTOPOLOGUES, ids=lambda i: i.afgl_code)
def test_table_masses_agree_with_nist_oracle(iso):
    mo = oracle_co2_molar_mass_g_per_mol(iso.afgl_code)
    assert abs(float((Decimal(iso.molar_mass_g_per_mol) - mo) / mo)) <= 1e-7


def test_code_mapping_is_the_verified_d055_mapping():
    assert {i.par_char: i.afgl_code for i in CO2_ISOTOPOLOGUES} == {
        "1": "626", "2": "636", "3": "628", "4": "627", "5": "638", "6": "637",
        "7": "828", "8": "827", "9": "727", "0": "838", "A": "837", "B": "737"}
    assert isotopologue_by_afgl("737").local_id == 12
