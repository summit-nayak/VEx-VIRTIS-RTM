"""Streaming ingestion of HITRAN/HITEMP 160-character `.par` files (T150,
SPECTROSCOPY_SPEC.md §17, DECISIONS.md D054).

A thin layer around the frozen T130 parser (`hitran_par`): records are
read one at a time and never all materialized. Pre-filtering by molecule,
isotopologue character and line centre slices the raw record at the
column positions of `hitran_par.HITRAN_160_FIELDS`; every record that
passes the pre-filter is then parsed by `parse_par_record` itself, so
field semantics are exactly the T130 ones.

Nothing here drops a record silently:

* `audit_par_file` counts every anomaly (record length, parse failure,
  non-finite numeric field, out-of-domain value) instead of skipping;
* `stream_par_records` raises on the first malformed record it would
  have to parse;
* `stream_spectral_lines` raises (naming the record index) if a selected
  record violates the T140 `SpectralLine` domain (S_ref > 0,
  E'' >= 0, gamma >= 0, finite n_air). No record is excluded for
  weakness: there is no intensity threshold.

`cross_section_from_lines` evaluates the T140 independent-line Voigt
kernel for an arbitrary iterable of lines, materializing at most
`chunk_size` `LineState`s at a time. Lines are added to the output in
iteration order regardless of `chunk_size`, so the result is bitwise
independent of the chunking. Truncated profiles are NOT renormalized
(T140 rule, unchanged).
"""

from __future__ import annotations

import math
from collections import Counter
from collections.abc import Iterable, Iterator
from itertools import islice
from pathlib import Path

import numpy as np

from venus_rt.spectroscopy.absorption import (
    SpectralLine,
    accumulate_line_set_cross_section,
    line_state,
    spectral_line_from_par_record,
    validate_wavenumber_grid,
)
from venus_rt.spectroscopy.hitran_par import (
    HITRAN_160_FIELDS,
    HITRAN_160_RECORD_LENGTH,
    HitranParRecord,
    parse_par_record,
)
from venus_rt.spectroscopy.partition_function import PartitionFunctionTable

__all__ = [
    "iter_raw_records",
    "stream_par_records",
    "stream_spectral_lines",
    "audit_par_file",
    "cross_section_from_lines",
]

_NUMERIC_FIELDS = ("nu", "S_ref", "A", "gamma_air", "gamma_self", "E_lower", "n_air", "delta_air", "g_upper", "g_lower")


def _slice(name: str) -> slice:
    start, width = HITRAN_160_FIELDS[name]
    return slice(start - 1, start - 1 + width)


_MOL = _slice("molecule_id")
_ISO = _slice("iso_char")
_NU = _slice("nu")


def iter_raw_records(path) -> Iterator[tuple[int, str]]:
    """Yield ``(record_index, record_without_line_terminator)`` for every
    line of `path` (0-based index), read as ASCII text."""
    with open(Path(path), encoding="ascii", newline="") as fh:
        for i, line in enumerate(fh):
            yield i, line.rstrip("\r\n")


def stream_par_records(
    path,
    *,
    molecule_id: int | None = None,
    iso_chars: Iterable[str] | None = None,
    nu_min_cm_inv: float | None = None,
    nu_max_cm_inv: float | None = None,
) -> Iterator[tuple[int, HitranParRecord]]:
    """Yield ``(record_index, HitranParRecord)`` for records matching all
    given filters (closed interval ``nu_min <= nu <= nu_max``). A record
    of the wrong length raises `ValueError`; so does a record that passes
    the pre-filter but fails `parse_par_record`."""
    isos = None if iso_chars is None else frozenset(iso_chars)
    for i, rec in iter_raw_records(path):
        if len(rec) != HITRAN_160_RECORD_LENGTH:
            raise ValueError(f"record {i}: length {len(rec)} != {HITRAN_160_RECORD_LENGTH}")
        if molecule_id is not None and int(rec[_MOL]) != molecule_id:
            continue
        if isos is not None and rec[_ISO] not in isos:
            continue
        if nu_min_cm_inv is not None or nu_max_cm_inv is not None:
            nu = float(rec[_NU])
            if (nu_min_cm_inv is not None and nu < nu_min_cm_inv) or (nu_max_cm_inv is not None and nu > nu_max_cm_inv):
                continue
        try:
            yield i, parse_par_record(rec)
        except ValueError as exc:
            raise ValueError(f"record {i}: {exc}") from None


def stream_spectral_lines(
    path,
    *,
    iso_chars: Iterable[str],
    nu_min_cm_inv: float,
    nu_max_cm_inv: float,
) -> Iterator[tuple[int, SpectralLine]]:
    """CO2 (molecule 2) records in ``[nu_min, nu_max]`` for the given
    isotopologue characters, as T140 `SpectralLine`s. A record outside the
    `SpectralLine` domain raises `ValueError` with its index (never
    silently dropped)."""
    for i, rec in stream_par_records(
        path, molecule_id=2, iso_chars=iso_chars, nu_min_cm_inv=nu_min_cm_inv, nu_max_cm_inv=nu_max_cm_inv
    ):
        try:
            yield i, spectral_line_from_par_record(rec)
        except (ValueError, KeyError) as exc:
            raise ValueError(f"record {i} outside the SpectralLine domain: {exc}") from None


class _IsoStats:
    def __init__(self):
        self.count = 0
        self.mins = {}
        self.maxs = {}
        self.s_ref_positive_min = math.inf
        self.zero_gamma_air = 0
        self.zero_gamma_self = 0
        self.invalid_domain = 0

    def add(self, r: HitranParRecord, invalid: bool):
        self.count += 1
        for f in ("nu", "S_ref", "E_lower", "gamma_air", "gamma_self", "n_air", "delta_air"):
            v = getattr(r, f)
            if v < self.mins.get(f, math.inf):
                self.mins[f] = v
            if v > self.maxs.get(f, -math.inf):
                self.maxs[f] = v
        if 0.0 < r.S_ref < self.s_ref_positive_min:
            self.s_ref_positive_min = r.S_ref
        self.zero_gamma_air += r.gamma_air == 0.0
        self.zero_gamma_self += r.gamma_self == 0.0
        self.invalid_domain += invalid

    def as_dict(self):
        return {
            "count": self.count,
            "min": dict(self.mins),
            "max": dict(self.maxs),
            "min_positive_S_ref": None if math.isinf(self.s_ref_positive_min) else self.s_ref_positive_min,
            "zero_gamma_air": self.zero_gamma_air,
            "zero_gamma_self": self.zero_gamma_self,
            "invalid_spectral_line_domain": self.invalid_domain,
        }


def audit_par_file(path, *, max_examples: int = 10) -> dict:
    """One full pass over `path`, parsing EVERY record with the T130
    parser, and counting (never skipping) anomalies:

    total records; record-length anomalies; parser failures; molecule
    IDs; isotopologue characters and counts; min/max line centre;
    whether centres are nondecreasing; non-finite numeric fields;
    S_ref <= 0; E'' < 0; gamma_air < 0; gamma_self < 0; non-finite
    n_air; plus per-isotopologue parameter ranges and T140-domain
    violations. Up to `max_examples` record indices are kept per anomaly
    class (indices only, no record content)."""
    counts = Counter()
    examples: dict[str, list[int]] = {}
    molecules = Counter()
    isos = Counter()
    per_iso: dict[str, _IsoStats] = {}
    nu_min, nu_max = math.inf, -math.inf
    prev_nu = -math.inf
    nondecreasing = True
    first_decrease = None
    total = 0

    def note(kind: str, i: int):
        counts[kind] += 1
        ex = examples.setdefault(kind, [])
        if len(ex) < max_examples:
            ex.append(i)

    for i, rec in iter_raw_records(path):
        total += 1
        if len(rec) != HITRAN_160_RECORD_LENGTH:
            note("record_length_anomaly", i)
            continue
        try:
            r = parse_par_record(rec)
        except ValueError:
            note("parser_failure", i)
            continue
        molecules[r.molecule_id] += 1
        isos[r.iso_char] += 1
        nonfinite = [f for f in _NUMERIC_FIELDS if not math.isfinite(getattr(r, f))]
        if nonfinite:
            note("non_finite_numeric_field", i)
        if not math.isfinite(r.n_air):
            note("n_air_non_finite", i)
        if not r.S_ref > 0.0:
            note("S_ref_le_0", i)
        if r.E_lower < 0.0:
            note("E_lower_lt_0", i)
        if r.gamma_air < 0.0:
            note("gamma_air_lt_0", i)
        if r.gamma_self < 0.0:
            note("gamma_self_lt_0", i)
        if math.isfinite(r.nu):
            nu_min = min(nu_min, r.nu)
            nu_max = max(nu_max, r.nu)
            if r.nu < prev_nu and nondecreasing:
                nondecreasing = False
                first_decrease = i
            prev_nu = r.nu
        invalid = False
        if r.molecule_id == 2:
            try:
                spectral_line_from_par_record(r)
            except (ValueError, KeyError):
                invalid = True
                note("invalid_spectral_line_domain", i)
        per_iso.setdefault(r.iso_char, _IsoStats()).add(r, invalid)

    anomaly_kinds = (
        "record_length_anomaly", "parser_failure", "non_finite_numeric_field", "S_ref_le_0", "E_lower_lt_0",
        "gamma_air_lt_0", "gamma_self_lt_0", "n_air_non_finite", "invalid_spectral_line_domain",
    )
    return {
        "total_records": total,
        "molecule_ids": {str(k): v for k, v in sorted(molecules.items())},
        "isotopologue_chars": dict(sorted(isos.items())),
        "nu_min_cm_inv": nu_min,
        "nu_max_cm_inv": nu_max,
        "nu_nondecreasing": nondecreasing,
        "first_decreasing_record_index": first_decrease,
        "anomaly_counts": {k: counts.get(k, 0) for k in anomaly_kinds},
        "anomaly_example_indices": examples,
        "per_isotopologue": {k: per_iso[k].as_dict() for k in sorted(per_iso)},
    }


def cross_section_from_lines(
    nu_grid_cm_inv,
    lines: Iterable[SpectralLine],
    *,
    temperature_k: float,
    p_total_pa: float,
    p_co2_pa: float,
    partition_function: PartitionFunctionTable,
    abundance_mode: str,
    planetary_abundance: float | None = None,
    wing_cutoff_cm_inv: float,
    chunk_size: int = 4096,
) -> tuple[np.ndarray, int]:
    """Independent-line cross section (cm^2 molecule^-1) of `lines` on a
    validated grid, via the T140 kernel. Returns ``(sigma, n_lines)``.

    Every line uses the single `partition_function`, so all lines must
    belong to that table's isotopologue (the caller's filter). Lines are
    materialized as `LineState`s `chunk_size` at a time and added in
    iteration order: the result does not depend on `chunk_size`."""
    grid = validate_wavenumber_grid(nu_grid_cm_inv)
    if isinstance(chunk_size, bool) or not isinstance(chunk_size, int) or chunk_size < 1:
        raise ValueError("chunk_size must be a positive integer")
    out = np.zeros(grid.shape, dtype=np.float64)
    n = 0
    it = iter(lines)
    while True:
        chunk = list(islice(it, chunk_size))
        if not chunk:
            break
        states = [
            line_state(
                ln, temperature_k=temperature_k, p_total_pa=p_total_pa, p_co2_pa=p_co2_pa,
                partition_function=partition_function, abundance_mode=abundance_mode,
                planetary_abundance=planetary_abundance,
            )
            for ln in chunk
        ]
        accumulate_line_set_cross_section(out, grid, states, wing_cutoff_cm_inv=wing_cutoff_cm_inv)
        n += len(chunk)
    return out, n
