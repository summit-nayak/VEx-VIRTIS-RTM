"""Multi-isotopologue CO2 support for the real-data line-by-line path
(T160, DECISIONS.md D057, SPECTROSCOPY_SPEC.md §18).

Additive only: it composes the frozen T130/T140/T150 pieces and changes
none of them.

* `map_hitemp_co2_to_tips` maps every HITEMP/HITRAN CO2 isotopologue in
  the T130 table (`.par` codes 1-9, 0, A, B; D055) to exactly one TIPS
  key, by AFGL tag. An ambiguous or missing tag raises. There is no
  substitution of another isotopologue's Q(T). TIPS entries with no
  line-list isotopologue (CO2: 646) are reported, never used.
* `load_co2_partition_tables` loads one validated `PartitionFunctionTable`
  per mapped isotopologue, keyed by HITRAN local ID
  (`SpectralLine.isotopologue_id`).
* `cross_section_from_mixed_lines` is the T150 `cross_section_from_lines`
  generalized to a mixed-isotopologue line stream. Each line is evaluated
  with ITS OWN isotopologue's table (KeyError if absent), and lines are
  added in iteration order, so the result is bitwise independent of
  `chunk_size`.

Abundance semantics are unchanged (SPECTROSCOPY_SPEC.md §6). In
database-native mode every HITEMP S_ref is used as stored: it is already
weighted by the terrestrial abundance I_a. The total cross section is a
plain sum over isotopologues and pairs with the TOTAL CO2 number density.
No per-isotopologue abundance factor is ever applied again.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from itertools import islice
from pathlib import Path
from types import MappingProxyType

import numpy as np

from venus_rt.spectroscopy.absorption import (
    SpectralLine,
    accumulate_line_set_cross_section,
    line_state,
    validate_wavenumber_grid,
)
from venus_rt.spectroscopy.co2_isotopologues import CO2_ISOTOPOLOGUES, CO2Isotopologue
from venus_rt.spectroscopy.partition_function import PartitionFunctionTable
from venus_rt.spectroscopy.tips_loader import (
    TipsMoleculeMeta,
    load_tips_molecule_metadata,
    restricted_tips_unpickle,
    tips_partition_table_from_mapping,
)

__all__ = [
    "HitempTipsMapping",
    "map_hitemp_co2_to_tips",
    "load_co2_partition_tables",
    "cross_section_from_mixed_lines",
]

TIPS_CO2_MOLECULE_NAME = "CO2"


class HitempTipsMapping:
    """HITRAN local ID -> TIPS key for CO2, plus the TIPS entries that
    have no line-list isotopologue."""

    def __init__(self, by_local_id: Mapping[int, str], unmatched_tips_tags: tuple[str, ...], isotopologues):
        self.by_local_id = MappingProxyType(dict(by_local_id))
        self.unmatched_tips_tags = tuple(unmatched_tips_tags)
        self.isotopologues = tuple(isotopologues)


def map_hitemp_co2_to_tips(
    meta: TipsMoleculeMeta, isotopologues: Iterable[CO2Isotopologue] = CO2_ISOTOPOLOGUES
) -> HitempTipsMapping:
    """Map each isotopologue's AFGL code to exactly one TIPS key.

    Raises `KeyError` if a tag matches zero or several TIPS entries
    (`TipsMoleculeMeta.key_for_tag`) and `ValueError` if two
    isotopologues map to the same key. TIPS tags matched by no
    isotopologue are returned in `unmatched_tips_tags`."""
    isos = tuple(isotopologues)
    by_id: dict[int, str] = {}
    for iso in isos:
        by_id[iso.local_id] = meta.key_for_tag(iso.afgl_code)
    if len(set(by_id.values())) != len(by_id):
        raise ValueError("two isotopologues map to the same TIPS key")
    used = set(by_id.values())
    unmatched = tuple(v.tag for k, v in meta.isotopologues.items() if k not in used)
    return HitempTipsMapping(by_id, unmatched, isos)


def load_co2_partition_tables(qtpy_path, qtmol_path) -> tuple[HitempTipsMapping, dict[int, PartitionFunctionTable]]:
    """Restricted-load the TIPS CO2 files once and return the mapping and
    one validated table per HITRAN local ID (no extrapolation, no
    substitution)."""
    meta = load_tips_molecule_metadata(qtmol_path, TIPS_CO2_MOLECULE_NAME)
    mapping = map_hitemp_co2_to_tips(meta)
    root = restricted_tips_unpickle(Path(qtpy_path).read_bytes())
    tables = {lid: tips_partition_table_from_mapping(root, key) for lid, key in mapping.by_local_id.items()}
    return mapping, tables


def cross_section_from_mixed_lines(
    nu_grid_cm_inv,
    lines: Iterable[SpectralLine],
    *,
    temperature_k: float,
    p_total_pa: float,
    p_co2_pa: float,
    partition_functions: Mapping[int, PartitionFunctionTable],
    abundance_mode: str,
    planetary_abundances: Mapping[int, float] | None = None,
    wing_cutoff_cm_inv: float,
    chunk_size: int = 4096,
) -> tuple[np.ndarray, int]:
    """Independent-line cross section (cm^2 molecule^-1) of a mixed CO2
    isotopologue line stream via the T140 kernel. Returns ``(sigma, n_lines)``.

    `partition_functions[line.isotopologue_id]` must exist for every line
    (`KeyError` otherwise). In ``planetary_renormalized`` mode,
    `planetary_abundances[line.isotopologue_id]` is required per line; in
    ``database_native`` mode `planetary_abundances` must be None."""
    grid = validate_wavenumber_grid(nu_grid_cm_inv)
    if isinstance(chunk_size, bool) or not isinstance(chunk_size, int) or chunk_size < 1:
        raise ValueError("chunk_size must be a positive integer")
    if planetary_abundances is not None and abundance_mode == "database_native":
        raise ValueError("database_native mode takes no planetary_abundances")
    out = np.zeros(grid.shape, dtype=np.float64)
    n = 0
    it = iter(lines)
    while True:
        chunk = list(islice(it, chunk_size))
        if not chunk:
            break
        states = []
        for ln in chunk:
            try:
                pf = partition_functions[ln.isotopologue_id]
            except KeyError:
                raise KeyError(f"no partition function for isotopologue local ID {ln.isotopologue_id}") from None
            a_planet = None if planetary_abundances is None else planetary_abundances[ln.isotopologue_id]
            states.append(
                line_state(
                    ln, temperature_k=temperature_k, p_total_pa=p_total_pa, p_co2_pa=p_co2_pa,
                    partition_function=pf, abundance_mode=abundance_mode, planetary_abundance=a_planet,
                )
            )
        accumulate_line_set_cross_section(out, grid, states, wing_cutoff_cm_inv=wing_cutoff_cm_inv)
        n += len(chunk)
    return out, n
