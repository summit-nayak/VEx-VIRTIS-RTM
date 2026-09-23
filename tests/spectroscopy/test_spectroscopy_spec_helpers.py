"""T130: tests for the executable helpers introduced by the CO2
spectroscopy specification (SPECTROSCOPY_SPEC.md, DECISIONS.md D052):
c2 derivation, unit/coordinate conversions, number density, molecular
mass, isotopologue table, abundance-renormalization algebra, and the
160-character `.par` parser (against a SYNTHETIC fixture only).

No line intensity temperature scaling, line profile or absorption
coefficient exists yet (T140); nothing here tests one.
"""

from __future__ import annotations

import ast
import hashlib
import inspect
import math
from decimal import Decimal, localcontext
from pathlib import Path

import numpy as np
import pytest

from venus_rt.physics import constants as phys
from venus_rt.spectroscopy import co2_isotopologues as isomod
from venus_rt.spectroscopy import hitran_par, units
from venus_rt.spectroscopy.co2_isotopologues import (
    CO2_ISOTOPOLOGUES,
    PRIMARY_VALIDATION_ISOTOPOLOGUE_AFGL,
    isotopologue_by_afgl,
    isotopologue_by_par_char,
    renormalized_line_intensity,
)
from venus_rt.spectroscopy.hitran_par import HITRAN_160_FIELDS, parse_par_lines, parse_par_record

FIXTURE = Path(__file__).parent / "fixtures" / "synthetic_co2_hitran160.par"
FIXTURE_SHA256 = "7a5290e43cf547b3c5c8ac163e798b0c4a79d9ac9be90c282ae40e69a1d83c9c"


# ---------------------------------------------------------------------------
# Constants: c2 derivation, Avogadro, pressure units
# ---------------------------------------------------------------------------


def test_avogadro_is_the_exact_si_value():
    assert phys.AVOGADRO_CONSTANT_PER_MOL == 6.02214076e23
    assert repr(phys.AVOGADRO_CONSTANT_PER_MOL) == "6.02214076e+23"


def test_c2_derived_from_exact_constants_matches_50_digit_value():
    with localcontext() as ctx:
        ctx.prec = 50
        c2_m = Decimal("6.62607015e-34") * Decimal(299792458) / Decimal("1.380649e-23")
    assert units.SECOND_RADIATION_CONSTANT_M_K == pytest.approx(float(c2_m), rel=2e-16)
    assert units.SECOND_RADIATION_CONSTANT_CM_K == pytest.approx(float(c2_m * 100), rel=2e-16)
    assert units.SECOND_RADIATION_CONSTANT_CM_K == pytest.approx(1.4387768775039337, rel=1e-15)


def test_c2_matches_planck_module_exponent_constant():
    from venus_rt.rt.thermal import planck

    assert units.SECOND_RADIATION_CONSTANT_M_K == planck._HC_OVER_K


def test_hitran_documented_c2_is_rounded_and_not_used():
    rel = units.HITRAN_DOCUMENTED_C2_CM_K / units.SECOND_RADIATION_CONSTANT_CM_K - 1.0
    assert 1e-8 < abs(rel) < 3e-8  # recorded difference (~1.6e-8), SPECTROSCOPY_SPEC.md §5
    # the rounded value is never used by the helpers
    tree = ast.parse(inspect.getsource(units))
    uses = [n for n in ast.walk(tree) if isinstance(n, ast.Name) and n.id == "HITRAN_DOCUMENTED_C2_CM_K"]
    assert len(uses) == 1  # its own assignment only


def test_atm_is_not_bar():
    assert units.PASCAL_PER_ATMOSPHERE == 101325.0
    assert units.PASCAL_PER_BAR == 100000.0
    assert units.pressure_pa_to_atm(101325.0) == 1.0
    assert units.pressure_atm_to_pa(1.0) == 101325.0
    assert units.pressure_pa_to_atm(1.0e5) == pytest.approx(0.986923266716, rel=1e-11)
    p = np.array([0.0, 1.0, 9.2e6])
    np.testing.assert_allclose(units.pressure_atm_to_pa(units.pressure_pa_to_atm(p)), p, rtol=1e-15)


def test_reference_conditions():
    assert units.HITRAN_REFERENCE_TEMPERATURE_K == 296.0
    assert units.HITRAN_REFERENCE_PRESSURE_ATM == 1.0


# ---------------------------------------------------------------------------
# Spectral coordinate and density-unit conversions
# ---------------------------------------------------------------------------


def test_wavenumber_wavelength_conversions():
    assert units.wavelength_um_to_wavenumber_cm_inv(1.0) == 10000.0
    assert units.wavelength_um_to_wavenumber_cm_inv(1.02) == pytest.approx(9803.921568627451, rel=1e-15)
    assert units.wavelength_um_to_wavenumber_cm_inv(1.2) == pytest.approx(8333.333333333334, rel=1e-15)
    nu = np.array([8000.0, 9803.92, 10500.0])
    np.testing.assert_allclose(
        units.wavelength_um_to_wavenumber_cm_inv(units.wavenumber_cm_inv_to_wavelength_um(nu)), nu, rtol=1e-15
    )
    # the frozen initial window 8000-10500 cm^-1 is 0.952-1.25 um
    assert units.wavenumber_cm_inv_to_wavelength_um(10500.0) == pytest.approx(0.9523809523809523)
    assert units.wavenumber_cm_inv_to_wavelength_um(8000.0) == 1.25


def test_coordinate_and_density_conversions():
    assert units.wavenumber_cm_inv_to_m_inv(1.0) == 100.0
    assert units.absorption_coefficient_cm_inv_to_m_inv(2.5e-3) == pytest.approx(0.25)
    assert units.cross_section_cm2_to_m2(1.0e-20) == pytest.approx(1.0e-24)


def test_optical_depth_is_independent_of_length_unit_choice():
    """delta_tau = alpha*L must be the same in cm and in m."""
    alpha_cm = 3.7e-4  # cm^-1
    path_m = 1234.5
    tau_cgs = alpha_cm * (path_m * 100.0)
    tau_si = float(units.absorption_coefficient_cm_inv_to_m_inv(alpha_cm)) * path_m
    assert tau_si == pytest.approx(tau_cgs, rel=1e-15)


def test_cross_section_times_number_density_units():
    """sigma[cm^2] * n[cm^-3] = alpha[cm^-1]; same result via SI m^2 * m^-3 = m^-1."""
    sigma_cm2, n_cm3 = 2.0e-23, 3.0e19
    alpha_cm = sigma_cm2 * n_cm3
    alpha_m_via_si = float(units.cross_section_cm2_to_m2(sigma_cm2)) * (n_cm3 * 1e6)
    assert alpha_m_via_si == pytest.approx(float(units.absorption_coefficient_cm_inv_to_m_inv(alpha_cm)), rel=1e-15)


@pytest.mark.parametrize(
    "fn", [units.wavenumber_cm_inv_to_wavelength_um, units.wavelength_um_to_wavenumber_cm_inv, units.wavenumber_cm_inv_to_m_inv]
)
@pytest.mark.parametrize("bad", [0.0, -1.0, np.nan, np.inf])
def test_coordinate_conversions_reject_invalid(fn, bad):
    with pytest.raises(ValueError):
        fn(bad)


@pytest.mark.parametrize("fn", [units.pressure_pa_to_atm, units.pressure_atm_to_pa, units.absorption_coefficient_cm_inv_to_m_inv])
@pytest.mark.parametrize("bad", [-1.0, np.nan, np.inf])
def test_non_negative_conversions_reject_invalid(fn, bad):
    with pytest.raises(ValueError):
        fn(bad)


# ---------------------------------------------------------------------------
# Number density and molecular mass
# ---------------------------------------------------------------------------


def test_ideal_gas_number_density():
    # Loschmidt-like check derived here from exact k_B: 1 atm, 273.15 K
    n = float(units.ideal_gas_number_density_per_cm3(101325.0, 273.15))
    assert n == pytest.approx(101325.0 / (1.380649e-23 * 273.15) * 1e-6, rel=1e-15)
    assert n == pytest.approx(2.686780111798444e19, rel=1e-12)
    assert float(units.ideal_gas_number_density_per_cm3(0.0, 300.0)) == 0.0
    with pytest.raises(ValueError):
        units.ideal_gas_number_density_per_cm3(1.0, 0.0)
    with pytest.raises(ValueError):
        units.ideal_gas_number_density_per_cm3(-1.0, 300.0)


def test_molecular_mass_uses_exact_avogadro():
    m = float(units.molecular_mass_kg(43.989830))
    assert m == pytest.approx(43.989830e-3 / 6.02214076e23, rel=1e-15)
    # the superseded CODATA-2010 N_A quoted by HITRAN's docs would differ by ~8.8e-8
    m_old = 43.989830e-3 / 6.02214129e23
    assert abs(m / m_old - 1.0) == pytest.approx(8.8e-8, rel=0.01)


# ---------------------------------------------------------------------------
# CO2 isotopologue table and abundance semantics
# ---------------------------------------------------------------------------


def test_twelve_isotopologues_with_unique_ids():
    assert len(CO2_ISOTOPOLOGUES) == 12
    assert [i.local_id for i in CO2_ISOTOPOLOGUES] == list(range(1, 13))
    assert len({i.global_id for i in CO2_ISOTOPOLOGUES}) == 12
    assert len({i.afgl_code for i in CO2_ISOTOPOLOGUES}) == 12
    assert [i.par_char for i in CO2_ISOTOPOLOGUES] == list("123456789") + ["0", "A", "B"]


def test_isotopologue_table_matches_hitran_metadata_spot_values():
    main = isotopologue_by_afgl("626")
    assert (main.global_id, main.local_id, main.formula) == (7, 1, "12C16O2")
    assert main.terrestrial_abundance == 9.84204e-1
    assert main.molar_mass_g_per_mol == 43.989830
    assert main.q_296k == 2.8609e2
    assert isotopologue_by_par_char("0").afgl_code == "838"
    assert isotopologue_by_par_char("A").afgl_code == "837"
    assert isotopologue_by_par_char("B").afgl_code == "737"


def test_isotopologue_abundances_are_plausible_fractions():
    total = sum(i.terrestrial_abundance for i in CO2_ISOTOPOLOGUES)
    assert all(0.0 < i.terrestrial_abundance < 1.0 for i in CO2_ISOTOPOLOGUES)
    # The published values (6 significant figures) sum to 1.00000068: the
    # leading 9.84204e-1 alone carries +-5e-7 rounding. Not renormalized.
    assert abs(total - 1.0) < 1e-6
    # ordered by decreasing abundance, as HITRAN numbers them
    ab = [i.terrestrial_abundance for i in CO2_ISOTOPOLOGUES]
    assert ab == sorted(ab, reverse=True)


def test_primary_validation_isotopologue_is_626():
    assert PRIMARY_VALIDATION_ISOTOPOLOGUE_AFGL == "626"
    assert isotopologue_by_afgl(PRIMARY_VALIDATION_ISOTOPOLOGUE_AFGL).local_id == 1


def test_unknown_isotopologue_lookups_raise():
    with pytest.raises(KeyError):
        isotopologue_by_par_char("C")
    with pytest.raises(KeyError):
        isotopologue_by_afgl("999")


def test_abundance_renormalization_algebra():
    S_db = np.array([1.0e-25, 3.0e-27])
    a_ref = 0.984204
    # same abundance -> unchanged
    np.testing.assert_allclose(renormalized_line_intensity(S_db, a_ref, a_ref), S_db, rtol=1e-15)
    # linear in the planetary abundance
    np.testing.assert_allclose(renormalized_line_intensity(S_db, a_ref, 0.5 * a_ref), 0.5 * S_db, rtol=1e-15)
    # back to the unweighted (per-isotopologue-molecule) intensity with planetary abundance 1
    np.testing.assert_allclose(renormalized_line_intensity(S_db, a_ref, 1.0), S_db / a_ref, rtol=1e-15)
    # composition: ref -> x -> y equals ref -> y
    x, y = 0.9, 0.95
    np.testing.assert_allclose(
        renormalized_line_intensity(renormalized_line_intensity(S_db, a_ref, x), x, y),
        renormalized_line_intensity(S_db, a_ref, y),
        rtol=1e-15,
    )


def test_abundance_renormalization_has_no_default_and_validates():
    params = inspect.signature(renormalized_line_intensity).parameters
    assert all(p.default is inspect.Parameter.empty for p in params.values())
    for bad in (0.0, -0.1, 1.1, np.nan):
        with pytest.raises(ValueError):
            renormalized_line_intensity(1.0, 0.98, bad)
        with pytest.raises(ValueError):
            renormalized_line_intensity(1.0, bad, 0.98)
    with pytest.raises(ValueError):
        renormalized_line_intensity(-1.0, 0.98, 0.98)


def test_no_venus_isotope_ratio_anywhere_in_spectroscopy_helpers():
    for mod in (units, isomod, hitran_par):
        src = inspect.getsource(mod).lower()
        tree = ast.parse(inspect.getsource(mod))
        names = {n.id.lower() for n in ast.walk(tree) if isinstance(n, ast.Name)}
        assert not any("venus" in n for n in names)
        assert "d/h" not in src


# ---------------------------------------------------------------------------
# 160-character .par parser (synthetic fixture only)
# ---------------------------------------------------------------------------


def test_field_table_tiles_columns_1_to_160_exactly():
    covered = []
    for start, width in sorted(HITRAN_160_FIELDS.values()):
        covered.extend(range(start, start + width))
    assert covered == list(range(1, 161))


def test_fixture_is_frozen():
    assert hashlib.sha256(FIXTURE.read_bytes()).hexdigest() == FIXTURE_SHA256


def _fixture_records():
    return parse_par_lines(FIXTURE.read_text().splitlines())


def test_parse_fixture_field_values():
    recs = _fixture_records()
    assert len(recs) == 5
    r = recs[0]
    assert (r.molecule_id, r.iso_char, r.local_iso_id) == (2, "1", 1)
    assert r.nu == 9803.921569
    assert r.S_ref == 1.234e-25
    assert r.A == 5.678e-3
    assert r.gamma_air == 0.0712
    assert r.gamma_self == 0.093
    assert r.E_lower == 1234.5678
    assert r.n_air == 0.72
    assert r.delta_air == -0.005432
    assert r.global_upper.strip() == "SYN 00011"
    assert r.local_lower.strip() == "SYNTH P 13e"
    assert r.ierr == "445432"
    assert r.iref == " 1 2 3 4 5 6"
    assert r.line_mixing_flag == " "
    assert (r.g_upper, r.g_lower) == (27.0, 25.0)


def test_parse_fixture_isotopologue_codes_and_edge_values():
    recs = _fixture_records()
    assert [r.local_iso_id for r in recs] == [1, 2, 10, 11, 12]
    assert recs[2].nu == 10500.0  # full-width 12-character wavenumber
    assert recs[2].line_mixing_flag == "W"
    assert recs[2].iref == "10 9 8 7 6 5"
    assert recs[3].nu == 8000.000001
    assert recs[1].E_lower == 0.0
    for r in recs:
        assert isotopologue_by_par_char(r.iso_char).local_id == r.local_iso_id


def test_parser_matches_independent_slicing():
    """Cross-check every numeric field against a hand-written slice using
    the HITRAN2004 Fortran format widths (I2,A1,F12.6,E10.3,E10.3,F5.4,
    F5.3,F10.4,F4.2,F8.6, 4xA15, 6I1, 6I2, A1, 2xF7.1)."""
    widths = [2, 1, 12, 10, 10, 5, 5, 10, 4, 8, 15, 15, 15, 15, 6, 12, 1, 7, 7]
    assert sum(widths) == 160
    for line in FIXTURE.read_text().splitlines():
        pos, chunks = 0, []
        for w in widths:
            chunks.append(line[pos : pos + w])
            pos += w
        r = parse_par_record(line)
        assert r.molecule_id == int(chunks[0])
        assert [r.nu, r.S_ref, r.A, r.gamma_air, r.gamma_self, r.E_lower, r.n_air, r.delta_air] == [
            float(c) for c in chunks[2:10]
        ]
        assert [r.g_upper, r.g_lower] == [float(chunks[17]), float(chunks[18])]


def test_parser_accepts_crlf_and_rejects_bad_records():
    line = FIXTURE.read_text().splitlines()[0]
    assert parse_par_record(line + "\r\n") == parse_par_record(line)
    with pytest.raises(ValueError):
        parse_par_record(line[:-1])  # 159 characters
    with pytest.raises(ValueError):
        parse_par_record(line + " ")  # 161 characters
    with pytest.raises(ValueError):
        parse_par_record("")
    with pytest.raises(ValueError):
        parse_par_record(line[:2] + "C" + line[3:])  # unknown isotopologue code
    with pytest.raises(ValueError):
        parse_par_record(line[:3] + "   abc      " + line[15:])  # bad wavenumber


def test_parser_does_not_rescale_native_units():
    r = _fixture_records()[0]
    # values come back exactly as written in the record, no unit conversion
    assert f"{r.nu:12.6f}" == FIXTURE.read_text().splitlines()[0][3:15]
    assert math.isclose(r.S_ref, 1.234e-25, rel_tol=0.0)
