"""T150: restricted TIPS loader, streaming HITEMP ingestion and the
chunked real-data accumulation path (SPECTROSCOPY_SPEC.md §17,
DECISIONS.md D054).

SYNTHETIC fixtures only: pickles built in-test, `.par` records derived
from the T130 synthetic fixture. No HITEMP/TIPS content is committed or
required; the real-data checks live in `test_t150_real_data_local.py`
(skipped when the local files are absent) and in
`experiments/scripts/run_t150_real_hitemp_tips_validation.py`.
"""

from __future__ import annotations

import ast
import inspect
import os
import pickle
from pathlib import Path

import numpy as np
import pytest

from venus_rt.spectroscopy import hitemp_ingest, tips_loader
from venus_rt.spectroscopy.absorption import (
    SpectralLine,
    accumulate_line_set_cross_section,
    line_cross_section,
    line_set_cross_section,
    line_state,
)
from venus_rt.spectroscopy.co2_isotopologues import isotopologue_by_afgl
from venus_rt.spectroscopy.hitemp_ingest import (
    audit_par_file,
    cross_section_from_lines,
    stream_par_records,
    stream_spectral_lines,
)
from venus_rt.spectroscopy.hitran_par import parse_par_record
from venus_rt.spectroscopy.partition_function import PartitionFunctionTable
from venus_rt.spectroscopy.tips_loader import (
    TIPS_ALLOWED_PICKLE_GLOBALS,
    load_tips_molecule_metadata,
    load_tips_partition_table,
    restricted_tips_unpickle,
    tips_partition_table_from_mapping,
)

FIXTURE = Path(__file__).parent / "fixtures" / "synthetic_co2_hitran160.par"
ATM = 101325.0


# --------------------------------------------------------------------------
# synthetic TIPS pickles
# --------------------------------------------------------------------------


def _synthetic_q(T):
    return 1.0 + 0.9 * T + 2e-4 * T * T


def _synthetic_qtpy(keys=("1", "2"), t_max=400):
    return {k: {np.float64(t): np.float64(_synthetic_q(t) * (i + 1)) for t in range(1, t_max + 1)} for i, k in enumerate(keys)}


def test_numpy_float_pickle_uses_only_the_allowed_globals():
    data = pickle.dumps(_synthetic_qtpy(), protocol=4)
    root = restricted_tips_unpickle(data)
    assert set(root) == {"1", "2"}
    assert len(TIPS_ALLOWED_PICKLE_GLOBALS) == 2


class _Evil:
    def __reduce__(self):
        return (os.getcwd, ())


class _Other:
    pass


@pytest.mark.parametrize("payload", [{"1": _Evil()}, {"1": _Other()}, {"1": {np.float64(1.0): Path("x")}}])
def test_unexpected_global_is_rejected(payload):
    with pytest.raises(pickle.UnpicklingError, match="not permitted"):
        restricted_tips_unpickle(pickle.dumps(payload, protocol=4))


@pytest.mark.parametrize(
    "root, key, exc",
    [
        ([1, 2], "1", ValueError),  # root not a dict
        ({"1": [1.0, 2.0]}, "1", ValueError),  # table not a dict
        ({"1": {np.float64(1.0): np.float64(2.0)}}, "1", ValueError),  # < 2 nodes
        ({"1": {"1": 2.0, "2": 3.0}}, "1", ValueError),  # string T keys
        ({"1": {1.0: True, 2.0: 3.0}}, "1", ValueError),  # bool Q
        ({"1": {1.0: float("nan"), 2.0: 3.0}}, "1", ValueError),
        ({"1": {1.0: 1.0, 2.0: 0.0}}, "1", ValueError),  # Q <= 0
        ({"1": {1.0: 1.0, 2.0: -3.0}}, "1", ValueError),
        ({"1": {-1.0: 1.0, 2.0: 3.0}}, "1", ValueError),  # T <= 0
    ],
)
def test_malformed_structures_rejected(root, key, exc):
    with pytest.raises(exc):
        tips_partition_table_from_mapping(root, key)


def test_missing_isotopologue_rejected():
    with pytest.raises(KeyError):
        tips_partition_table_from_mapping(_synthetic_qtpy(), "13")


class _DupKey(float):
    """A float subclass whose instances do not compare equal to each other,
    so a dict can hold two keys with the same numeric value."""

    def __hash__(self):
        return id(self)

    def __eq__(self, other):
        return self is other


def test_duplicate_temperatures_rejected():
    table = {_DupKey(1.0): 2.0, _DupKey(1.0): 2.5, 2.0: 3.0}
    assert len(table) == 3
    with pytest.raises(ValueError, match="duplicate"):
        tips_partition_table_from_mapping({"1": table}, "1")


def test_unsorted_temperatures_are_ordered_and_values_follow_their_keys():
    table = {3.0: 30.0, 1.0: 10.0, 2.0: 20.0}
    tab = tips_partition_table_from_mapping({"1": table}, "1")
    np.testing.assert_array_equal(tab.temperature_grid_k, [1.0, 2.0, 3.0])
    np.testing.assert_array_equal(tab.q_values, [10.0, 20.0, 30.0])


def test_valid_synthetic_table_maps_to_partition_function_table(tmp_path):
    p = tmp_path / "2.QTpy"
    p.write_bytes(pickle.dumps(_synthetic_qtpy(), protocol=4))
    tab = load_tips_partition_table(p, "1")
    assert isinstance(tab, PartitionFunctionTable)
    assert tab.t_min_k == 1.0 and tab.t_max_k == 400.0
    assert float(tab.q(296.0)) == _synthetic_q(296.0)
    assert float(tab.q(295.5)) == pytest.approx(0.5 * (_synthetic_q(295.0) + _synthetic_q(296.0)), rel=1e-15)
    with pytest.raises(ValueError, match="never extrapolated"):
        tab.q(400.5)
    assert float(load_tips_partition_table(p, "2").q(10.0)) == 2 * _synthetic_q(10.0)


def test_molecule_metadata_loader(tmp_path):
    meta = {
        "CO2": {
            "mol_id": 2,
            "list_iso": ["1", "2"],
            "1": {"tag": "626", "g_si": "1.", "Tmax": np.float64(5000.0)},
            "2": {"tag": "636", "g_si": "2.", "Tmax": np.float64(5000.0)},
        }
    }
    p = tmp_path / "molecular_data.QTmol"
    p.write_bytes(pickle.dumps(meta, protocol=4))
    m = load_tips_molecule_metadata(p, "CO2")
    assert m.mol_id == 2 and m.key_for_tag("626") == "1" and m.isotopologues["2"].t_max_k == 5000.0
    with pytest.raises(KeyError):
        m.key_for_tag("646")
    with pytest.raises(KeyError):
        load_tips_molecule_metadata(p, "H2O")
    meta["CO2"]["list_iso"].append("3")
    p.write_bytes(pickle.dumps(meta, protocol=4))
    with pytest.raises(ValueError, match="malformed"):
        load_tips_molecule_metadata(p, "CO2")


def test_tips_loader_never_calls_unrestricted_pickle_load():
    src = inspect.getsource(tips_loader)
    tree = ast.parse(src)
    for node in ast.walk(tree):
        if isinstance(node, ast.Attribute) and isinstance(node.value, ast.Name) and node.value.id == "pickle":
            assert node.attr in {"Unpickler", "UnpicklingError"}, node.attr


# --------------------------------------------------------------------------
# synthetic .par records
# --------------------------------------------------------------------------

TEMPLATE = FIXTURE.read_text().splitlines()[0]  # 626 record at 9803.921569 cm^-1


def rec(nu, *, iso="1", mol=" 2", s_ref=None, e_lower=None):
    r = mol + iso + f"{nu:12.6f}" + TEMPLATE[15:]
    if s_ref is not None:
        r = r[:15] + f"{s_ref:10.3E}" + r[25:]
    if e_lower is not None:
        r = r[:45] + f"{e_lower:10.4f}" + r[55:]
    assert len(r) == 160
    return r


def write_par(tmp_path, records, name="syn.par"):
    p = tmp_path / name
    p.write_text("".join(r + "\n" for r in records))
    return p


def test_record_builder_round_trips_through_frozen_parser():
    r = parse_par_record(rec(9804.123456, s_ref=3.21e-26))
    assert r.nu == 9804.123456 and r.S_ref == 3.21e-26 and r.iso_char == "1" and r.molecule_id == 2


def test_stream_filters(tmp_path):
    recs = [rec(9800.0), rec(9801.0, iso="2"), rec(9802.0), rec(9803.0, mol=" 1"), rec(9804.0, iso="A"), rec(9805.0)]
    p = write_par(tmp_path, recs)
    assert [i for i, _ in stream_par_records(p)] == [0, 1, 2, 3, 4, 5]
    assert [i for i, _ in stream_par_records(p, molecule_id=2)] == [0, 1, 2, 4, 5]
    assert [i for i, _ in stream_par_records(p, molecule_id=2, iso_chars=["1"])] == [0, 2, 5]
    got = [i for i, _ in stream_par_records(p, molecule_id=2, iso_chars=["1"], nu_min_cm_inv=9800.0, nu_max_cm_inv=9802.0)]
    assert got == [0, 2]  # closed interval
    got = [i for i, _ in stream_par_records(p, iso_chars=["A"])]
    assert got == [4]


def test_stream_raises_on_bad_length_and_on_domain_violation(tmp_path):
    p = write_par(tmp_path, [rec(9800.0), rec(9801.0)[:150]])
    with pytest.raises(ValueError, match="record 1: length 150"):
        list(stream_par_records(p))
    p = write_par(tmp_path, [rec(9800.0), rec(9801.0, e_lower=-1.0)], name="neg.par")
    with pytest.raises(ValueError, match="record 1 outside the SpectralLine domain"):
        list(stream_spectral_lines(p, iso_chars=["1"], nu_min_cm_inv=9790.0, nu_max_cm_inv=9810.0))


def test_audit_counts_and_does_not_skip_anomalies(tmp_path):
    bad_num = rec(9802.0)[:15] + "  garbage " + rec(9802.0)[25:]
    recs = [
        rec(9800.0), rec(9801.0, iso="2"), rec(9800.5),  # decrease at index 2
        rec(9803.0)[:159], bad_num, rec(9804.0, e_lower=-1.0), rec(9805.0, s_ref=0.0), rec(9806.0, iso="A"),
    ]
    a = audit_par_file(write_par(tmp_path, recs))
    assert a["total_records"] == 8
    assert a["anomaly_counts"]["record_length_anomaly"] == 1
    assert a["anomaly_counts"]["parser_failure"] == 1
    assert a["anomaly_counts"]["E_lower_lt_0"] == 1
    assert a["anomaly_counts"]["S_ref_le_0"] == 1
    assert a["anomaly_counts"]["invalid_spectral_line_domain"] == 2
    assert a["anomaly_example_indices"]["record_length_anomaly"] == [3]
    assert a["isotopologue_chars"] == {"1": 4, "2": 1, "A": 1}
    assert a["molecule_ids"] == {"2": 6}
    assert a["nu_nondecreasing"] is False and a["first_decreasing_record_index"] == 2
    assert a["nu_min_cm_inv"] == 9800.0 and a["nu_max_cm_inv"] == 9806.0
    assert a["per_isotopologue"]["1"]["invalid_spectral_line_domain"] == 2
    assert sum(v["count"] for v in a["per_isotopologue"].values()) == 6


# --------------------------------------------------------------------------
# chunked accumulation
# --------------------------------------------------------------------------


def _pf():
    T = np.arange(1.0, 1001.0)
    return PartitionFunctionTable(T, _synthetic_q(T))


def _lines(n=37, seed_offset=0.0):
    iso = isotopologue_by_afgl("626")
    out = []
    for k in range(n):
        out.append(
            SpectralLine(
                nu0_cm_inv=9803.0 + 0.061 * k + seed_offset,
                s_ref=1e-26 * (1.0 + (k * 7919 % 13)),
                e_lower_cm_inv=10.0 * (k % 11),
                gamma_air=0.07,
                gamma_self=0.08 + 0.001 * (k % 5),
                n_air=0.7,
                isotopologue_id=1,
                molar_mass_g_per_mol=iso.molar_mass_g_per_mol,
                reference_abundance=iso.terrestrial_abundance,
            )
        )
    return out


GRID = (9803500 + 2 * np.arange(501)) / 1000.0
KW = dict(temperature_k=735.0, p_total_pa=ATM, p_co2_pa=ATM, abundance_mode="database_native", wing_cutoff_cm_inv=0.5)


@pytest.mark.parametrize("chunk", [1, 3, 10, 36, 37, 1000])
def test_chunk_size_invariance_is_bitwise(chunk):
    ref, n_ref = cross_section_from_lines(GRID, _lines(), partition_function=_pf(), chunk_size=4096, **KW)
    got, n = cross_section_from_lines(GRID, iter(_lines()), partition_function=_pf(), chunk_size=chunk, **KW)
    assert n == n_ref == 37
    np.testing.assert_array_equal(got, ref)


def test_equals_t140_line_set_and_per_line_sum():
    pf = _pf()
    lines = _lines()
    got, _ = cross_section_from_lines(GRID, lines, partition_function=pf, chunk_size=5, **KW)
    states = [line_state(ln, temperature_k=735.0, p_total_pa=ATM, p_co2_pa=ATM, partition_function=pf,
                         abundance_mode="database_native") for ln in lines]
    np.testing.assert_array_equal(got, line_set_cross_section(GRID, states, wing_cutoff_cm_inv=0.5))
    per_line = sum(line_cross_section(GRID, s, wing_cutoff_cm_inv=0.5) for s in states)
    np.testing.assert_allclose(got, per_line, rtol=1e-14, atol=0.0)


def test_real_data_path_does_not_renormalize_truncated_profiles():
    pf = _pf()
    ln = _lines(1)[0]
    st = line_state(ln, temperature_k=735.0, p_total_pa=ATM, p_co2_pa=ATM, partition_function=pf,
                    abundance_mode="database_native")
    W = 0.2
    got, _ = cross_section_from_lines(GRID, [ln], partition_function=pf, **{**KW, "wing_cutoff_cm_inv": W})
    inside = np.abs(GRID - st.nu_center_cm_inv) <= W
    np.testing.assert_array_equal(got[inside], st.cross_section_untruncated(GRID[inside]))
    assert np.all(got[~inside] == 0.0)
    # a renormalized profile would integrate to S; the truncated one integrates to less
    fine = 9803.0 + np.arange(-200001, 200002) * 1e-5 * 1.0
    fine = fine[fine > 0]
    s_fine, _ = cross_section_from_lines(fine, [ln], partition_function=pf, **{**KW, "wing_cutoff_cm_inv": W})
    area = np.trapezoid(s_fine, fine)
    assert area < 0.95 * st.s_effective


def test_ingest_module_has_no_renormalization_or_threshold_code():
    src = inspect.getsource(hitemp_ingest)
    code = "\n".join(line.split("#")[0] for line in src.splitlines() if not line.strip().startswith(('"', "'")))
    tree = ast.parse(src)
    names = {n.id for n in ast.walk(tree) if isinstance(n, ast.Name)} | {n.attr for n in ast.walk(tree) if isinstance(n, ast.Attribute)}
    assert not any("renorm" in n.lower() for n in names)
    assert not any("threshold" in n.lower() or "s_min" in n.lower() for n in names)
    assert "trapezoid" not in code and "/ area" not in code


def test_accumulate_rejects_bad_output_array():
    with pytest.raises(ValueError):
        accumulate_line_set_cross_section(np.zeros(3), GRID, [], wing_cutoff_cm_inv=1.0)
    ro = np.zeros_like(GRID)
    ro.setflags(write=False)
    with pytest.raises(ValueError):
        accumulate_line_set_cross_section(ro, GRID, [], wing_cutoff_cm_inv=1.0)


@pytest.mark.parametrize("bad", [0, -1, 2.5, True])
def test_chunk_size_validated(bad):
    with pytest.raises(ValueError):
        cross_section_from_lines(GRID, _lines(2), partition_function=_pf(), chunk_size=bad, **KW)


def test_wing_cutoff_mandatory():
    with pytest.raises(TypeError):
        cross_section_from_lines(GRID, _lines(2), partition_function=_pf(), temperature_k=735.0, p_total_pa=ATM,
                                 p_co2_pa=ATM, abundance_mode="database_native")


def test_deterministic_rerun():
    a, _ = cross_section_from_lines(GRID, _lines(), partition_function=_pf(), **KW)
    b, _ = cross_section_from_lines(GRID, _lines(), partition_function=_pf(), **KW)
    np.testing.assert_array_equal(a, b)


def test_streamed_file_lines_match_in_memory_lines(tmp_path):
    recs = [rec(9803.0 + 0.05 * k, s_ref=1e-26 * (k + 1)) for k in range(20)] + [rec(9803.7, iso="2")]
    p = write_par(tmp_path, recs)
    pf = _pf()
    streamed = (ln for _, ln in stream_spectral_lines(p, iso_chars=["1"], nu_min_cm_inv=9000.0, nu_max_cm_inv=10000.0))
    a, n = cross_section_from_lines(GRID, streamed, partition_function=pf, chunk_size=3, **KW)
    from venus_rt.spectroscopy.absorption import spectral_line_from_par_record

    mem = [spectral_line_from_par_record(parse_par_record(r)) for r in recs[:20]]
    b, _ = cross_section_from_lines(GRID, mem, partition_function=pf, **KW)
    assert n == 20
    np.testing.assert_array_equal(a, b)


def test_database_native_abundance_double_count_negative_control():
    """Mode A: S_ref unchanged, TOTAL n_CO2. Multiplying n by the
    terrestrial abundance again is the double-count error; it must differ
    by exactly I_a."""
    from venus_rt.spectroscopy.absorption import absorption_coefficient_cm_inv
    from venus_rt.spectroscopy.units import ideal_gas_number_density_per_cm3

    sigma, _ = cross_section_from_lines(GRID, _lines(), partition_function=_pf(), **KW)
    n = float(ideal_gas_number_density_per_cm3(ATM, 735.0))
    ia = isotopologue_by_afgl("626").terrestrial_abundance
    correct = absorption_coefficient_cm_inv(n, sigma)
    wrong = absorption_coefficient_cm_inv(n * ia, sigma)
    nz = correct > 0
    np.testing.assert_allclose(wrong[nz] / correct[nz], ia, rtol=1e-14)
