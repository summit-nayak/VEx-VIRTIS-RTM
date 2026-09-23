"""Parser for HITRAN/HITEMP 160-character `.par` transition records
(T130, SPECTROSCOPY_SPEC.md §4, DECISIONS.md D052).

Field positions (1-based, inclusive) and widths are those of the
HITRAN2004+ 160-character format, as encoded in HITRAN's own HAPI
library (`HITRAN_FORMAT_160` in hapi.py v1.3.0.0, MIT licence, read as a
reference only -- no code copied; positions cross-checked to tile
columns 1-160 exactly). Units are the HITRAN "Definitions and units"
conventions (https://hitran.org/docs/definitions-and-units/, accessed
2026-09-23). No value is rescaled or reinterpreted by this parser:
every numeric field is returned in its native HITRAN unit.

=====  ====  ==============  =====================================================
cols   len   field           native unit / meaning
=====  ====  ==============  =====================================================
1-2    2     molecule_id     HITRAN molecule number (CO2 = 2)
3      1     iso_char        isotopologue: '1'..'9', '0'=10, 'A'=11, 'B'=12
4-15   12    nu              line position, cm^-1 (vacuum wavenumber)
16-25  10    S_ref           intensity at 296 K, cm^-1/(molecule cm^-2), abundance-weighted
26-35  10    A               Einstein A coefficient, s^-1
36-40  5     gamma_air       air-broadened Lorentz HWHM at 296 K, 1 atm, cm^-1 atm^-1
41-45  5     gamma_self      self-broadened Lorentz HWHM at 296 K, 1 atm, cm^-1 atm^-1
46-55  10    E_lower         lower-state energy E'', cm^-1
56-59  4     n_air           temperature exponent of gamma_air, dimensionless
60-67  8     delta_air       air pressure shift at 296 K, cm^-1 atm^-1
68-82  15    global_upper    upper-state global quanta (text)
83-97  15    global_lower    lower-state global quanta (text)
98-112 15    local_upper     upper-state local quanta (text)
113-127 15   local_lower     lower-state local quanta (text)
128-133 6    ierr            uncertainty indices (text)
134-145 12   iref            reference indices (text)
146    1     line_mixing_flag  (text)
147-153 7    g_upper         upper-state statistical weight g'
154-160 7    g_lower         lower-state statistical weight g''
=====  ====  ==============  =====================================================
"""

from __future__ import annotations

from dataclasses import dataclass
from types import MappingProxyType

__all__ = [
    "HITRAN_160_FIELDS",
    "HITRAN_160_RECORD_LENGTH",
    "PAR_ISO_CHAR_TO_LOCAL_ID",
    "HitranParRecord",
    "parse_par_record",
    "parse_par_lines",
]

HITRAN_160_RECORD_LENGTH = 160

# name -> (1-based start column, width)
HITRAN_160_FIELDS = MappingProxyType(
    {
        "molecule_id": (1, 2),
        "iso_char": (3, 1),
        "nu": (4, 12),
        "S_ref": (16, 10),
        "A": (26, 10),
        "gamma_air": (36, 5),
        "gamma_self": (41, 5),
        "E_lower": (46, 10),
        "n_air": (56, 4),
        "delta_air": (60, 8),
        "global_upper": (68, 15),
        "global_lower": (83, 15),
        "local_upper": (98, 15),
        "local_lower": (113, 15),
        "ierr": (128, 6),
        "iref": (134, 12),
        "line_mixing_flag": (146, 1),
        "g_upper": (147, 7),
        "g_lower": (154, 7),
    }
)

# One-character isotopologue code -> HITRAN local isotopologue number.
# '0','A','B' for 10, 11, 12 (not hexadecimal); other characters are rejected.
PAR_ISO_CHAR_TO_LOCAL_ID = MappingProxyType(
    {**{str(d): d for d in range(1, 10)}, "0": 10, "A": 11, "B": 12}
)

_FLOAT_FIELDS = ("nu", "S_ref", "A", "gamma_air", "gamma_self", "E_lower", "n_air", "delta_air", "g_upper", "g_lower")
_TEXT_FIELDS = ("global_upper", "global_lower", "local_upper", "local_lower", "ierr", "iref", "line_mixing_flag")


@dataclass(frozen=True)
class HitranParRecord:
    """One transition, every numeric field in its native HITRAN unit
    (see module table)."""

    molecule_id: int
    iso_char: str
    local_iso_id: int
    nu: float
    S_ref: float
    A: float
    gamma_air: float
    gamma_self: float
    E_lower: float
    n_air: float
    delta_air: float
    global_upper: str
    global_lower: str
    local_upper: str
    local_lower: str
    ierr: str
    iref: str
    line_mixing_flag: str
    g_upper: float
    g_lower: float


def _field(record: str, name: str) -> str:
    start, width = HITRAN_160_FIELDS[name]
    return record[start - 1 : start - 1 + width]


def parse_par_record(line: str) -> HitranParRecord:
    """Parse one 160-character record. A single trailing ``\\n``/``\\r\\n``
    is allowed; any other length raises `ValueError`. Unparseable numeric
    fields raise `ValueError` naming the field."""
    record = line.rstrip("\r\n")
    if len(record) != HITRAN_160_RECORD_LENGTH:
        raise ValueError(f"HITRAN 160-character record expected, got length {len(record)}")

    try:
        molecule_id = int(_field(record, "molecule_id"))
    except ValueError:
        raise ValueError(f"unparseable molecule_id {_field(record, 'molecule_id')!r}") from None
    iso_char = _field(record, "iso_char")
    if iso_char not in PAR_ISO_CHAR_TO_LOCAL_ID:
        raise ValueError(f"unknown isotopologue character {iso_char!r}")

    values: dict = {}
    for name in _FLOAT_FIELDS:
        raw = _field(record, name)
        try:
            values[name] = float(raw)
        except ValueError:
            raise ValueError(f"unparseable numeric field {name} = {raw!r}") from None
    for name in _TEXT_FIELDS:
        values[name] = _field(record, name)

    return HitranParRecord(
        molecule_id=molecule_id,
        iso_char=iso_char,
        local_iso_id=PAR_ISO_CHAR_TO_LOCAL_ID[iso_char],
        **values,
    )


def parse_par_lines(lines) -> tuple[HitranParRecord, ...]:
    """Parse an iterable of records; blank lines are rejected, not skipped."""
    return tuple(parse_par_record(line) for line in lines)
