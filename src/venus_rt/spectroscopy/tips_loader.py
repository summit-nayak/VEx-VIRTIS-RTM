"""Restricted loader for the TIPS Python-package partition-sum pickles
(T150, SPECTROSCOPY_SPEC.md §17, DECISIONS.md D054).

The TIPS supplementary Python package (locally: `TIPS_2026_v1p0_py.zip`,
scientific reference Gamache et al. 2025, SPECTROSCOPY_SPEC.md §1) ships
its data as pickles:

* ``<mol_id>.QTpy``: ``{iso_key: {T: Q}}``, e.g. ``2.QTpy`` for CO2,
  with string isotopologue keys ``"1"``, ``"2"``, ... and NumPy float
  temperature keys and Q values;
* ``molecular_data.QTmol``: ``{molecule_name: {"mol_id": int,
  "list_iso": [...], iso_key: {"tag": "626", "g_si": ..., "Tmax": ...}}}``.

Vendor pickles are never loaded with unrestricted `pickle.load`. The
unpickler below resolves exactly two globals, the only ones present in
the inspected vendor files (both needed to rebuild NumPy float64
scalars): ``numpy._core.multiarray.scalar`` and ``numpy.dtype``. Any
other global raises `pickle.UnpicklingError` before it is resolved. The
loaded object is then structurally validated before any value is used.

The vendor `TIPS_2026_v1p0.py` script is never executed or copied; this
module is an independent reader of the data structure only.
"""

from __future__ import annotations

import io
import math
import pickle
from dataclasses import dataclass
from numbers import Real
from pathlib import Path
from types import MappingProxyType

import numpy as np

from venus_rt.spectroscopy.partition_function import PartitionFunctionTable

__all__ = [
    "TIPS_ALLOWED_PICKLE_GLOBALS",
    "TipsIsotopologueMeta",
    "TipsMoleculeMeta",
    "restricted_tips_unpickle",
    "load_tips_molecule_metadata",
    "load_tips_partition_table",
    "tips_partition_table_from_mapping",
]

TIPS_ALLOWED_PICKLE_GLOBALS = frozenset({("numpy._core.multiarray", "scalar"), ("numpy", "dtype")})


class _RestrictedTipsUnpickler(pickle.Unpickler):
    def find_class(self, module, name):
        if (module, name) not in TIPS_ALLOWED_PICKLE_GLOBALS:
            raise pickle.UnpicklingError(f"global {module}.{name} is not permitted in a TIPS data pickle")
        return super().find_class(module, name)


def restricted_tips_unpickle(data: bytes):
    """Unpickle `data` allowing only `TIPS_ALLOWED_PICKLE_GLOBALS`."""
    return _RestrictedTipsUnpickler(io.BytesIO(data)).load()


def _is_real_number(x) -> bool:
    return isinstance(x, (Real, np.floating, np.integer)) and not isinstance(x, (bool, np.bool_))


@dataclass(frozen=True)
class TipsIsotopologueMeta:
    key: str
    tag: str
    t_max_k: float


@dataclass(frozen=True)
class TipsMoleculeMeta:
    name: str
    mol_id: int
    isotopologues: MappingProxyType  # key -> TipsIsotopologueMeta

    def key_for_tag(self, tag: str) -> str:
        matches = [k for k, v in self.isotopologues.items() if v.tag == tag]
        if len(matches) != 1:
            raise KeyError(f"{self.name}: expected exactly one isotopologue with tag {tag!r}, found {matches}")
        return matches[0]


def load_tips_molecule_metadata(path, molecule: str) -> TipsMoleculeMeta:
    """Read `molecular_data.QTmol` restrictedly and return one molecule's
    ID and isotopologue key/tag/Tmax mapping (validated)."""
    root = restricted_tips_unpickle(Path(path).read_bytes())
    if not isinstance(root, dict):
        raise ValueError("TIPS molecular metadata root must be a dict")
    if molecule not in root or not isinstance(root[molecule], dict):
        raise KeyError(f"molecule {molecule!r} not in TIPS metadata")
    entry = root[molecule]
    mol_id = entry.get("mol_id")
    if not _is_real_number(mol_id) or int(mol_id) != mol_id or int(mol_id) <= 0:
        raise ValueError(f"{molecule}: invalid mol_id {mol_id!r}")
    list_iso = entry.get("list_iso")
    if not isinstance(list_iso, list) or not all(isinstance(k, str) for k in list_iso) or len(set(list_iso)) != len(list_iso):
        raise ValueError(f"{molecule}: list_iso must be a list of unique strings")
    isos = {}
    for k in list_iso:
        meta = entry.get(k)
        if not isinstance(meta, dict) or not isinstance(meta.get("tag"), str) or not _is_real_number(meta.get("Tmax")):
            raise ValueError(f"{molecule}: malformed metadata for isotopologue key {k!r}")
        t_max = float(meta["Tmax"])
        if not math.isfinite(t_max) or t_max <= 0.0:
            raise ValueError(f"{molecule}: invalid Tmax for isotopologue key {k!r}")
        isos[k] = TipsIsotopologueMeta(key=k, tag=meta["tag"], t_max_k=t_max)
    return TipsMoleculeMeta(name=molecule, mol_id=int(mol_id), isotopologues=MappingProxyType(isos))


def tips_partition_table_from_mapping(root, isotopologue_key: str) -> PartitionFunctionTable:
    """Validate an unpickled ``{iso_key: {T: Q}}`` object and build the
    T140 `PartitionFunctionTable` for one isotopologue.

    Requires: dict root; the key present; a non-empty dict of real-number
    T -> Q; finite T > 0 and Q > 0; no duplicate T after conversion to
    float. Temperatures are ordered ascending (a dict carries no
    trustworthy order); the table itself then enforces strict increase."""
    if not isinstance(root, dict):
        raise ValueError("TIPS partition data root must be a dict")
    if not isinstance(isotopologue_key, str):
        raise TypeError("isotopologue_key must be a string")
    if isotopologue_key not in root:
        raise KeyError(f"isotopologue key {isotopologue_key!r} not in TIPS partition data")
    table = root[isotopologue_key]
    if not isinstance(table, dict) or len(table) < 2:
        raise ValueError(f"isotopologue {isotopologue_key!r}: expected a dict with >= 2 T -> Q entries")
    pairs = []
    for t, q in table.items():
        if not _is_real_number(t) or not _is_real_number(q):
            raise ValueError(f"isotopologue {isotopologue_key!r}: non-numeric T or Q ({t!r}: {q!r})")
        pairs.append((float(t), float(q)))
    T = np.array([p[0] for p in pairs])
    Q = np.array([p[1] for p in pairs])
    if not (np.all(np.isfinite(T)) and np.all(np.isfinite(Q))):
        raise ValueError(f"isotopologue {isotopologue_key!r}: non-finite T or Q")
    if np.any(Q <= 0.0):
        raise ValueError(f"isotopologue {isotopologue_key!r}: Q must be > 0")
    if np.unique(T).size != T.size:
        raise ValueError(f"isotopologue {isotopologue_key!r}: duplicate temperatures")
    order = np.argsort(T, kind="stable")
    return PartitionFunctionTable(temperature_grid_k=T[order], q_values=Q[order])


def load_tips_partition_table(path, isotopologue_key: str) -> PartitionFunctionTable:
    """Restricted-load a `<mol_id>.QTpy` file and return one
    isotopologue's validated `PartitionFunctionTable`."""
    return tips_partition_table_from_mapping(restricted_tips_unpickle(Path(path).read_bytes()), isotopologue_key)
