"""CO2 isotopologue metadata and isotopic-abundance semantics (T130,
SPECTROSCOPY_SPEC.md §3 and §6, DECISIONS.md D052).

The table reproduces HITRANonline's "Isotopologue metadata" page for
molecule 2 (https://hitran.org/docs/iso-meta/, accessed 2026-09-23). It
lists the 12 CO2 isotopologues, which HITEMP2024 CO2 also contains
(https://hitran.org/hitemp/, "12 isotopologues").

`terrestrial_abundance` is the HITRAN reference abundance I_a by which
every HITRAN/HITEMP line intensity is already weighted. It is NOT a
Venus abundance. See `renormalized_line_intensity`.

The `.par` record has one character for the isotopologue: '1'..'9' for
local IDs 1-9, then '0' for 10, 'A' for 11, 'B' for 12 (not hexadecimal),
i.e. '0' -> 838, 'A' -> 837, 'B' -> 737. VERIFIED 2026-09-24 (DECISIONS.md
D055, SPECTROSCOPY_SPEC.md §3) from HITRAN-team sources: the iso-meta page
lists local ID "0" for 838 (global ID 15) and 11/12 for 837/737; the official
HITRAN API (HAPI v1.3.0.0) `.par` reader maps '0' -> 10 and 'A'/'B' -> 11/12.
The RFM notes (https://eodg.atm.ox.ac.uk/RFM/rfm_iso.html) agree and are
now corroboration only. All twelve codes occur in the real HITEMP2024
extract (T150, D054).
"""

from __future__ import annotations

from dataclasses import dataclass
from types import MappingProxyType

import numpy as np

__all__ = [
    "CO2Isotopologue",
    "CO2_ISOTOPOLOGUES",
    "PRIMARY_VALIDATION_ISOTOPOLOGUE_AFGL",
    "PAR_ISOTOPOLOGUE_CHAR_TO_LOCAL_ID",
    "isotopologue_by_par_char",
    "isotopologue_by_afgl",
    "renormalized_line_intensity",
]

HITRAN_CO2_MOLECULE_ID = 2


@dataclass(frozen=True)
class CO2Isotopologue:
    """One CO2 isotopologue as listed by HITRANonline.

    Attributes
    ----------
    global_id : int
        HITRAN global isotopologue ID.
    local_id : int
        HITRAN local isotopologue number, 1-12.
    par_char : str
        The single character used in column 3 of a 160-character record.
    afgl_code : str
        e.g. ``"626"``.
    formula : str
        e.g. ``"12C16O2"``.
    terrestrial_abundance : float
        HITRAN reference abundance I_a (dimensionless fraction).
    molar_mass_g_per_mol : float
    q_296k : float
        Q(296 K) as listed on the metadata page (4-5 significant digits;
        the TIPS file is authoritative for Q(T)).
    tips_file : str
        HITRANonline partition-function file name.
    """

    global_id: int
    local_id: int
    par_char: str
    afgl_code: str
    formula: str
    terrestrial_abundance: float
    molar_mass_g_per_mol: float
    q_296k: float
    tips_file: str


_ROWS = (
    (7, 1, "1", "626", "12C16O2", 9.84204e-1, 43.989830, 2.8609e2, "q7.txt"),
    (8, 2, "2", "636", "13C16O2", 1.10574e-2, 44.993185, 5.7664e2, "q8.txt"),
    (9, 3, "3", "628", "16O12C18O", 3.94707e-3, 45.994076, 6.0781e2, "q9.txt"),
    (10, 4, "4", "627", "16O12C17O", 7.33989e-4, 44.994045, 3.5426e3, "q10.txt"),
    (11, 5, "5", "638", "16O13C18O", 4.43446e-5, 46.997431, 1.2255e3, "q11.txt"),
    (12, 6, "6", "637", "16O13C17O", 8.24623e-6, 45.997400, 7.1413e3, "q12.txt"),
    (13, 7, "7", "828", "12C18O2", 3.95734e-6, 47.998320, 3.2342e2, "q13.txt"),
    (14, 8, "8", "827", "17O12C18O", 1.47180e-6, 46.998291, 3.7666e3, "q14.txt"),
    (121, 9, "9", "727", "12C17O2", 1.36847e-7, 45.998262, 1.0972e4, "q121.txt"),
    (15, 10, "0", "838", "13C18O2", 4.44600e-8, 49.001675, 6.5224e2, "q15.txt"),
    (120, 11, "A", "837", "18O13C17O", 1.65354e-8, 48.001646, 7.5950e3, "q120.txt"),
    (122, 12, "B", "737", "13C17O2", 1.53745e-9, 47.001618, 2.2120e4, "q122.txt"),
)

CO2_ISOTOPOLOGUES: tuple[CO2Isotopologue, ...] = tuple(CO2Isotopologue(*row) for row in _ROWS)

PRIMARY_VALIDATION_ISOTOPOLOGUE_AFGL = "626"

PAR_ISOTOPOLOGUE_CHAR_TO_LOCAL_ID = MappingProxyType({iso.par_char: iso.local_id for iso in CO2_ISOTOPOLOGUES})

_BY_CHAR = {iso.par_char: iso for iso in CO2_ISOTOPOLOGUES}
_BY_AFGL = {iso.afgl_code: iso for iso in CO2_ISOTOPOLOGUES}


def isotopologue_by_par_char(par_char: str) -> CO2Isotopologue:
    """Look up a CO2 isotopologue by its `.par` column-3 character.
    Unknown characters raise `KeyError` (never guessed)."""
    try:
        return _BY_CHAR[par_char]
    except KeyError:
        raise KeyError(f"unknown CO2 isotopologue character {par_char!r}") from None


def isotopologue_by_afgl(afgl_code: str) -> CO2Isotopologue:
    try:
        return _BY_AFGL[afgl_code]
    except KeyError:
        raise KeyError(f"unknown CO2 AFGL code {afgl_code!r}") from None


def renormalized_line_intensity(S_database, reference_abundance, planetary_abundance):
    """Planetary-renormalized mode (SPECTROSCOPY_SPEC.md §6, mode B):

        S_planetary = S_database * planetary_abundance / reference_abundance

    `S_database` is the HITRAN/HITEMP intensity, already weighted by the
    terrestrial abundance `reference_abundance` (I_a). `planetary_abundance`
    is the isotopologue's fraction of all CO2 molecules in the target
    atmosphere and must be supplied explicitly by the caller -- there is
    no default and no Venus value is assumed anywhere in this project yet.

    Database-native mode (mode A) is simply using `S_database` unchanged;
    it is NOT this function called with equal abundances by default.

    All arguments must be finite; abundances in (0, 1]; S >= 0.
    """
    S = np.asarray(S_database, dtype=float)
    a_ref = float(reference_abundance)
    a_planet = float(planetary_abundance)
    if not np.all(np.isfinite(S)) or np.any(S < 0.0):
        raise ValueError("S_database must be finite and >= 0")
    for name, a in (("reference_abundance", a_ref), ("planetary_abundance", a_planet)):
        if not np.isfinite(a) or not (0.0 < a <= 1.0):
            raise ValueError(f"{name} must satisfy 0 < {name} <= 1, got {a!r}")
    return S * (a_planet / a_ref)
