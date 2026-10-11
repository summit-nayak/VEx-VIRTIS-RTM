"""Scalable Chunked Spectroscopy Block Cache (T170).

Provides bounded-memory columnar .npz caching for massive line lists (such as HITEMP2024),
guaranteeing strict monotonicity, exact sequence preservation, cryptographic integrity,
and atomic generational publication.
"""

from __future__ import annotations

import bz2
from datetime import datetime, timezone
import hashlib
import io
import json
import math
import os
from pathlib import Path
import re
import shutil
from typing import Iterator
import uuid

import numpy as np

from venus_rt.spectroscopy.absorption import (
    SpectralLine,
    spectral_line_from_par_record,
)
from venus_rt.spectroscopy.hitran_par import parse_par_record

__all__ = [
    "BlockCacheError",
    "ConfigurationError",
    "UnsortedStreamError",
    "SourceArchiveError",
    "SourceArchiveDigestError",
    "CacheIntegrityError",
    "ManifestIntegrityError",
    "IncompatibleCacheVersionError",
    "build_block_cache_from_archive",
    "stream_lines_from_block_cache",
    "validate_cache_generation",
    "resolve_canonical_source_sha256",
]

# ---------------------------------------------------------------------------
# Exceptions
# ---------------------------------------------------------------------------

class BlockCacheError(Exception):
    """Base exception for all block cache operations."""


class ConfigurationError(BlockCacheError):
    """Raised on configuration mismatch or invalid caller parameters."""


class UnsortedStreamError(BlockCacheError):
    """Raised when line records decrease in line-center wavenumber (nu0)."""


class SourceArchiveError(BlockCacheError):
    """Raised on source archive corruption, truncation, trailing bytes, or format errors."""


class SourceArchiveDigestError(SourceArchiveError):
    """Raised when the computed SHA-256 of the raw archive does not match expected."""


class CacheIntegrityError(BlockCacheError):
    """Raised when manifest, checksum, version, path safety, or chunk verification fails."""


class ManifestIntegrityError(CacheIntegrityError):
    """Raised when manifest digest does not match the authoritative pointer."""


class IncompatibleCacheVersionError(CacheIntegrityError):
    """Raised when cache format or parser versions are incompatible."""


# ---------------------------------------------------------------------------
# Constants & Formats
# ---------------------------------------------------------------------------

FORMAT_VERSION: int = 2
PARSER_VERSION: str = "1.0.0"

ATTR_COLUMNS: tuple[str, ...] = (
    "nu0_cm_inv",
    "s_ref",
    "e_lower_cm_inv",
    "gamma_air",
    "gamma_self",
    "n_air",
    "isotopologue_id",
    "molar_mass_g_per_mol",
    "reference_abundance",
)

CHUNK_FILENAME_REGEX = re.compile(r"^block_(\d{6})_part_(\d{4})\.npz$")
GENERATION_ID_REGEX = re.compile(r"^[a-zA-Z0-9_.-]+$")
RAW_MANIFEST_PATH: Path = Path("data/RAW_MANIFEST.sha256")


def _block_index(nu0: float, block_size: float) -> int:
    """Return the integer block index for a given wavenumber."""
    return int(math.floor(nu0 / block_size))


def resolve_canonical_source_sha256(
    source_archive_path: str | Path,
    manifest_path: Path | None = None,
) -> str | None:
    """Resolve the canonical expected SHA-256 for a raw archive from RAW_MANIFEST.sha256."""
    path = Path(source_archive_path)
    if manifest_path is None:
        manifest_path = RAW_MANIFEST_PATH
    if not manifest_path.is_file():
        return None
    try:
        with open(manifest_path, "r", encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if not line or line.startswith("#"):
                    continue
                parts = line.split(maxsplit=1)
                if len(parts) == 2:
                    digest, rel_path = parts
                    if Path(rel_path).name == path.name:
                        return digest
    except OSError:
        return None
    return None


# ---------------------------------------------------------------------------
# Archive Reading & Coupled Hashing
# ---------------------------------------------------------------------------

def _iter_lines_from_archive(
    source_archive_path: Path,
    hasher: hashlib._Hash,
    chunk_bytes_size: int = 65536,
) -> Iterator[str]:
    """Stream 160-character ASCII par records from archive while updating hasher."""
    is_bz2 = source_archive_path.name.endswith(".bz2")
    if is_bz2:
        decompressor = bz2.BZ2Decompressor()
        text_buffer = ""
        with open(source_archive_path, "rb") as fh:
            while True:
                raw_chunk = fh.read(chunk_bytes_size)
                if not raw_chunk:
                    # Raw file reached EOF
                    if not decompressor.eof:
                        raise SourceArchiveError(
                            "Truncated archive: raw file ended before bz2 stream termination"
                        )
                    break

                hasher.update(raw_chunk)

                if decompressor.eof:
                    raise SourceArchiveError(
                        "Unexpected trailing bytes in archive after bz2 EOF trailer"
                    )

                try:
                    decompressed = decompressor.decompress(raw_chunk)
                except (OSError, ValueError) as exc:
                    raise SourceArchiveError(f"BZ2 decompression error: {exc}") from exc

                if decompressed:
                    text_chunk = decompressed.decode("ascii", errors="strict")
                    text_buffer += text_chunk
                    lines = text_buffer.split("\n")
                    for line in lines[:-1]:
                        yield line
                    text_buffer = lines[-1]

        if not decompressor.eof:
            raise SourceArchiveError(
                "Truncated archive: raw file ended before bz2 stream termination"
            )
        if decompressor.unused_data:
            raise SourceArchiveError(
                "Unexpected trailing unused bytes in bz2 decompressor"
            )

        if text_buffer:
            clean_line = text_buffer.rstrip("\r\n")
            if len(clean_line) == 160:
                yield clean_line
            elif len(clean_line) > 0:
                raise SourceArchiveError(
                    f"Incomplete trailing line at archive EOF: {len(clean_line)} chars"
                )
    else:
        text_buffer = ""
        with open(source_archive_path, "rb") as fh:
            while True:
                raw_chunk = fh.read(chunk_bytes_size)
                if not raw_chunk:
                    break
                hasher.update(raw_chunk)
                text_chunk = raw_chunk.decode("ascii", errors="strict")
                text_buffer += text_chunk
                lines = text_buffer.split("\n")
                for line in lines[:-1]:
                    yield line
                text_buffer = lines[-1]

        if text_buffer:
            clean_line = text_buffer.rstrip("\r\n")
            if len(clean_line) == 160:
                yield clean_line
            elif len(clean_line) > 0:
                raise SourceArchiveError(
                    f"Incomplete trailing line at archive EOF: {len(clean_line)} chars"
                )


# ---------------------------------------------------------------------------
# Builder
# ---------------------------------------------------------------------------

def build_block_cache_from_archive(
    source_archive_path: str | Path,
    cache_root: str | Path,
    *,
    expected_source_sha256: str | None = None,
    block_size_cm_inv: float = 1.0,
    max_records_per_chunk: int = 100_000,
    parser_version: str = PARSER_VERSION,
    raw_manifest_path: Path | None = None,
) -> Path:
    """Build an immutable, verified chunked block cache generation from a raw archive."""
    source_path = Path(source_archive_path).resolve()
    if not source_path.is_file():
        raise SourceArchiveError(f"Source archive does not exist: {source_path}")

    cache_root_path = Path(cache_root).resolve()
    if block_size_cm_inv <= 0:
        raise ConfigurationError("block_size_cm_inv must be positive")
    if max_records_per_chunk < 1:
        raise ConfigurationError("max_records_per_chunk must be >= 1")

    # Fast configuration check against canonical registry
    canonical_sha = resolve_canonical_source_sha256(source_path, raw_manifest_path)
    if canonical_sha is not None:
        if expected_source_sha256 is not None and expected_source_sha256 != canonical_sha:
            raise ConfigurationError(
                f"Caller-supplied expected_source_sha256 {expected_source_sha256} "
                f"conflicts with canonical registry {canonical_sha}"
            )
        expected_source_sha256 = canonical_sha
    elif expected_source_sha256 is None:
        raise ConfigurationError(
            "No expected SHA-256 provided and archive not found in registry"
        )

    # Isolated staging directory owned by this invocation
    staging_base = cache_root_path / "staging"
    staging_base.mkdir(parents=True, exist_ok=True)
    staging_dir = staging_base / f"stage_{os.getpid()}_{uuid.uuid4().hex}"
    staging_dir.mkdir(parents=True, exist_ok=False)
    chunks_dir = staging_dir / "chunks"
    chunks_dir.mkdir(exist_ok=False)

    try:
        hasher = hashlib.sha256()
        line_stream = _iter_lines_from_archive(source_path, hasher)

        current_block_idx: int | None = None
        current_part_idx: int = 0
        prev_nu0: float = -1.0
        total_records: int = 0

        # Buffer for active chunk
        buffer: dict[str, list] = {col: [] for col in ATTR_COLUMNS}
        buffer_count: int = 0

        blocks_meta: dict[str, dict] = {}

        def flush_active_chunk(b_idx: int, p_idx: int):
            nonlocal buffer_count
            if buffer_count == 0:
                return

            chunk_filename = f"block_{b_idx:06d}_part_{p_idx:04d}.npz"
            chunk_filepath = chunks_dir / chunk_filename

            arrays = {
                col: np.array(
                    buffer[col],
                    dtype=np.int32 if col == "isotopologue_id" else np.float64,
                )
                for col in ATTR_COLUMNS
            }
            np.savez_compressed(chunk_filepath, **arrays)

            # Compute chunk checksum and size
            chunk_bytes = chunk_filepath.read_bytes()
            chunk_sha = hashlib.sha256(chunk_bytes).hexdigest()
            chunk_size = len(chunk_bytes)

            b_key = str(b_idx)
            if b_key not in blocks_meta:
                blocks_meta[b_key] = {
                    "index": b_idx,
                    "nu_start": float(b_idx * block_size_cm_inv),
                    "nu_end": float((b_idx + 1) * block_size_cm_inv),
                    "total_lines": 0,
                    "chunks": [],
                }

            blocks_meta[b_key]["chunks"].append({
                "part_index": p_idx,
                "filename": chunk_filename,
                "records": buffer_count,
                "byte_size": chunk_size,
                "sha256": chunk_sha,
            })
            blocks_meta[b_key]["total_lines"] += buffer_count

            # Reset buffer
            for col in ATTR_COLUMNS:
                buffer[col].clear()
            buffer_count = 0

        # Consume lines
        for raw_line in line_stream:
            clean_rec = raw_line.rstrip("\r\n")
            if len(clean_rec) != 160:
                raise SourceArchiveError(f"Invalid record length: {len(clean_rec)} != 160")

            try:
                rec = parse_par_record(clean_rec)
                line = spectral_line_from_par_record(rec)
            except Exception as exc:
                raise SourceArchiveError(f"Record parsing error at record {total_records}: {exc}") from exc

            # Strict monotonicity check
            if line.nu0_cm_inv < prev_nu0:
                raise UnsortedStreamError(
                    f"Unsorted record at record {total_records}: {line.nu0_cm_inv} < {prev_nu0}"
                )
            prev_nu0 = line.nu0_cm_inv

            b_idx = _block_index(line.nu0_cm_inv, block_size_cm_inv)

            if current_block_idx is not None and b_idx != current_block_idx:
                flush_active_chunk(current_block_idx, current_part_idx)
                current_part_idx = 0
                current_block_idx = b_idx
            elif current_block_idx is None:
                current_block_idx = b_idx

            # Append to buffer
            buffer["nu0_cm_inv"].append(line.nu0_cm_inv)
            buffer["s_ref"].append(line.s_ref)
            buffer["e_lower_cm_inv"].append(line.e_lower_cm_inv)
            buffer["gamma_air"].append(line.gamma_air)
            buffer["gamma_self"].append(line.gamma_self)
            buffer["n_air"].append(line.n_air)
            buffer["isotopologue_id"].append(line.isotopologue_id)
            buffer["molar_mass_g_per_mol"].append(line.molar_mass_g_per_mol)
            buffer["reference_abundance"].append(line.reference_abundance)
            buffer_count += 1
            total_records += 1

            if buffer_count >= max_records_per_chunk:
                flush_active_chunk(current_block_idx, current_part_idx)
                current_part_idx += 1

        # Final flush on EOF
        if current_block_idx is not None and buffer_count > 0:
            flush_active_chunk(current_block_idx, current_part_idx)

        # Source digest verification gate
        actual_sha256 = hasher.hexdigest()
        if actual_sha256 != expected_source_sha256:
            raise SourceArchiveDigestError(
                f"Digest mismatch for {source_path.name}: "
                f"expected {expected_source_sha256}, got {actual_sha256}"
            )

        # Write manifest
        manifest_data = {
            "format_version": FORMAT_VERSION,
            "parser_version": parser_version,
            "created_at_utc": datetime.now(timezone.utc).isoformat(),
            "source": {
                "archive_name": source_path.name,
                "sha256": actual_sha256,
                "total_records_ingested": total_records,
            },
            "parameters": {
                "block_size_cm_inv": block_size_cm_inv,
                "max_records_per_chunk": max_records_per_chunk,
                "columns": list(ATTR_COLUMNS),
                "column_dtypes": {
                    "isotopologue_id": "int32",
                    "default": "float64",
                },
            },
            "blocks": blocks_meta,
        }

        manifest_file = staging_dir / "manifest.json"
        manifest_bytes = json.dumps(manifest_data, indent=2).encode("utf-8")
        manifest_file.write_bytes(manifest_bytes)
        manifest_sha256 = hashlib.sha256(manifest_bytes).hexdigest()

        # Promotion to generation
        timestamp_str = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
        gen_id = f"gen_{timestamp_str}_{actual_sha256[:8]}_{uuid.uuid4().hex[:8]}"
        generations_dir = cache_root_path / "generations"
        generations_dir.mkdir(parents=True, exist_ok=True)
        gen_dir = generations_dir / gen_id

        # Atomic directory promotion
        os.replace(staging_dir, gen_dir)

        # Atomic pointer file write
        ptr_data = {
            "generation_id": gen_id,
            "manifest_sha256": manifest_sha256,
            "source_sha256": actual_sha256,
            "published_at_utc": datetime.now(timezone.utc).isoformat(),
        }
        ptr_tmp = cache_root_path / f"current_generation.json.tmp_{os.getpid()}_{uuid.uuid4().hex}"
        with open(ptr_tmp, "w", encoding="utf-8") as pf:
            json.dump(ptr_data, pf, indent=2)
            pf.flush()
            os.fsync(pf.fileno())

        os.replace(ptr_tmp, cache_root_path / "current_generation.json")

        # Best-effort convenience symlink (non-fatal on systems without symlink support)
        try:
            symlink_target = Path("generations") / gen_id
            symlink_tmp = cache_root_path / f"current.tmp_{os.getpid()}_{uuid.uuid4().hex}"
            if symlink_tmp.is_symlink() or symlink_tmp.exists():
                symlink_tmp.unlink()
            os.symlink(symlink_target, symlink_tmp)
            os.replace(symlink_tmp, cache_root_path / "current")
        except OSError:
            pass

        return gen_dir

    except Exception:
        # Strict scoped cleanup of only our owned staging directory
        if staging_dir.exists():
            shutil.rmtree(staging_dir, ignore_errors=True)
        raise


# ---------------------------------------------------------------------------
# Reader
# ---------------------------------------------------------------------------

def stream_lines_from_block_cache(
    cache_root: str | Path,
    nu_min_cm_inv: float,
    nu_max_cm_inv: float,
    wing_cutoff_cm_inv: float,
    *,
    expected_source_sha256: str | None = None,
    generation_id: str | None = None,
    expected_manifest_sha256: str | None = None,
) -> Iterator[SpectralLine]:
    """Stream SpectralLines intersecting [nu_min - wing, nu_max + wing]."""
    cache_root_path = Path(cache_root).resolve()
    generations_base = (cache_root_path / "generations").resolve()

    ptr_file = cache_root_path / "current_generation.json"
    pinned_manifest_sha: str | None = None

    if ptr_file.is_file():
        try:
            ptr = json.loads(ptr_file.read_text(encoding="utf-8"))
            if isinstance(ptr, dict) and "manifest_sha256" in ptr:
                pinned_manifest_sha = ptr["manifest_sha256"]
                pinned_gen_id = ptr.get("generation_id")
        except (OSError, json.JSONDecodeError):
            pinned_manifest_sha = None

    if generation_id is None:
        if not ptr_file.is_file():
            raise CacheIntegrityError("No active generation found: missing current_generation.json")
        try:
            ptr = json.loads(ptr_file.read_text(encoding="utf-8"))
            generation_id = ptr["generation_id"]
            pinned_manifest_sha = ptr["manifest_sha256"]
        except Exception as exc:
            raise CacheIntegrityError(f"Corrupt pointer file current_generation.json: {exc}") from exc

        if expected_manifest_sha256 is not None and expected_manifest_sha256 != pinned_manifest_sha:
            raise ManifestIntegrityError("Caller expected manifest digest does not match pointer pin")
        expected_manifest_sha256 = pinned_manifest_sha

    else:
        # Explicit generation requested
        if not GENERATION_ID_REGEX.match(generation_id):
            raise CacheIntegrityError(f"Invalid or escaping generation_id: {generation_id!r}")

        if expected_manifest_sha256 is None:
            if pinned_manifest_sha is not None and generation_id == pinned_gen_id:
                expected_manifest_sha256 = pinned_manifest_sha
            else:
                raise ConfigurationError(
                    "Reading unpinned explicit generation requires expected_manifest_sha256"
                )

    # Path containment check
    gen_dir = (generations_base / generation_id).resolve()
    if not gen_dir.is_relative_to(generations_base) or gen_dir == generations_base:
        raise CacheIntegrityError(f"Generation path escapes generations directory: {generation_id}")
    if not gen_dir.is_dir():
        raise CacheIntegrityError(f"Generation directory does not exist: {gen_dir}")

    # Manifest verification
    manifest_file = gen_dir / "manifest.json"
    if not manifest_file.is_file():
        raise CacheIntegrityError(f"Missing manifest.json in generation {generation_id}")
    if manifest_file.is_symlink():
        raise CacheIntegrityError(f"Symlinked manifest.json rejected: {manifest_file}")
    if manifest_file.resolve().parent != gen_dir:
        raise CacheIntegrityError(f"Manifest path escape detected: {manifest_file}")

    manifest_bytes = manifest_file.read_bytes()
    computed_manifest_sha = hashlib.sha256(manifest_bytes).hexdigest()
    if computed_manifest_sha != expected_manifest_sha256:
        raise ManifestIntegrityError(
            f"Manifest digest mismatch: expected {expected_manifest_sha256}, got {computed_manifest_sha}"
        )

    try:
        manifest = json.loads(manifest_bytes.decode("utf-8"))
    except Exception as exc:
        raise CacheIntegrityError(f"Malformed manifest JSON: {exc}") from exc

    if manifest.get("format_version") != FORMAT_VERSION:
        raise IncompatibleCacheVersionError(
            f"Incompatible format version: {manifest.get('format_version')} != {FORMAT_VERSION}"
        )
    if manifest.get("parser_version") != PARSER_VERSION:
        raise IncompatibleCacheVersionError(
            f"Incompatible parser version: {manifest.get('parser_version')} != {PARSER_VERSION}"
        )

    if expected_source_sha256 is not None:
        source_sha = manifest.get("source", {}).get("sha256")
        if source_sha != expected_source_sha256:
            raise CacheIntegrityError(
                f"Source archive digest mismatch: expected {expected_source_sha256}, got {source_sha}"
            )

    block_size = float(manifest["parameters"]["block_size_cm_inv"])
    min_nu_needed = nu_min_cm_inv - wing_cutoff_cm_inv
    max_nu_needed = nu_max_cm_inv + wing_cutoff_cm_inv

    min_idx = _block_index(min_nu_needed, block_size)
    max_idx = _block_index(max_nu_needed, block_size)

    chunks_dir = gen_dir / "chunks"
    if not chunks_dir.is_dir():
        raise CacheIntegrityError(f"Missing chunks directory in generation: {gen_dir}")

    # Query gate pre-validation of all chunks needed for this query
    matching_chunks_to_load = []
    blocks_dict = manifest.get("blocks", {})

    for idx in range(min_idx, max_idx + 1):
        idx_key = str(idx)
        if idx_key in blocks_dict:
            b_meta = blocks_dict[idx_key]
            for c_meta in b_meta.get("chunks", []):
                fname = c_meta["filename"]
                if not CHUNK_FILENAME_REGEX.match(fname):
                    raise CacheIntegrityError(f"Unsafe chunk filename: {fname!r}")

                chunk_file = chunks_dir / fname
                if chunk_file.is_symlink():
                    raise CacheIntegrityError(f"Symlinked chunk file rejected: {chunk_file}")
                if chunk_file.resolve().parent != chunks_dir.resolve():
                    raise CacheIntegrityError(f"Chunk file escape detected: {chunk_file}")
                if not chunk_file.is_file():
                    raise CacheIntegrityError(f"Missing chunk file: {chunk_file}")

                actual_size = chunk_file.stat().st_size
                if actual_size != c_meta["byte_size"]:
                    raise CacheIntegrityError(
                        f"Chunk file size mismatch for {fname}: expected {c_meta['byte_size']}, got {actual_size}"
                    )
                matching_chunks_to_load.append((chunk_file, c_meta))

    # Yield records with load-time cryptographic verification
    for chunk_file, c_meta in matching_chunks_to_load:
        chunk_bytes = chunk_file.read_bytes()
        chunk_sha = hashlib.sha256(chunk_bytes).hexdigest()
        if chunk_sha != c_meta["sha256"]:
            raise CacheIntegrityError(
                f"Chunk checksum mismatch on load: expected {c_meta['sha256']}, got {chunk_sha}"
            )

        with np.load(io.BytesIO(chunk_bytes)) as data:
            nu0_arr = data["nu0_cm_inv"]
            s_ref_arr = data["s_ref"]
            e_lower_arr = data["e_lower_cm_inv"]
            gamma_air_arr = data["gamma_air"]
            gamma_self_arr = data["gamma_self"]
            n_air_arr = data["n_air"]
            iso_arr = data["isotopologue_id"]
            mass_arr = data["molar_mass_g_per_mol"]
            abund_arr = data["reference_abundance"]

            n_lines = len(nu0_arr)
            if n_lines != c_meta["records"]:
                raise CacheIntegrityError(
                    f"Record count mismatch in {chunk_file.name}: expected {c_meta['records']}, got {n_lines}"
                )

            for i in range(n_lines):
                yield SpectralLine(
                    nu0_cm_inv=float(nu0_arr[i]),
                    s_ref=float(s_ref_arr[i]),
                    e_lower_cm_inv=float(e_lower_arr[i]),
                    gamma_air=float(gamma_air_arr[i]),
                    gamma_self=float(gamma_self_arr[i]),
                    n_air=float(n_air_arr[i]),
                    isotopologue_id=int(iso_arr[i]),
                    molar_mass_g_per_mol=float(mass_arr[i]),
                    reference_abundance=float(abund_arr[i]),
                )


# ---------------------------------------------------------------------------
# Validation
# ---------------------------------------------------------------------------

def validate_cache_generation(
    generation_dir: str | Path,
    expected_source_sha256: str,
    *,
    expected_manifest_sha256: str | None = None,
) -> dict:
    """Validate generation manifest, schemas, versions, files, and chunk checksums."""
    gen_dir = Path(generation_dir).resolve()
    manifest_file = gen_dir / "manifest.json"
    if not manifest_file.is_file():
        raise CacheIntegrityError(f"Missing manifest.json: {manifest_file}")
    if manifest_file.is_symlink():
        raise CacheIntegrityError("Symlinked manifest.json rejected")

    manifest_bytes = manifest_file.read_bytes()
    computed_manifest_sha = hashlib.sha256(manifest_bytes).hexdigest()
    if expected_manifest_sha256 is not None and computed_manifest_sha != expected_manifest_sha256:
        raise ManifestIntegrityError(
            f"Manifest digest mismatch: expected {expected_manifest_sha256}, got {computed_manifest_sha}"
        )

    try:
        manifest = json.loads(manifest_bytes.decode("utf-8"))
    except Exception as exc:
        raise CacheIntegrityError(f"Invalid JSON manifest: {exc}") from exc

    if manifest.get("format_version") != FORMAT_VERSION:
        raise IncompatibleCacheVersionError("Incompatible format version")
    if manifest.get("parser_version") != PARSER_VERSION:
        raise IncompatibleCacheVersionError("Incompatible parser version")

    source_sha = manifest.get("source", {}).get("sha256")
    if source_sha != expected_source_sha256:
        raise CacheIntegrityError(f"Source SHA mismatch: expected {expected_source_sha256}, got {source_sha}")

    chunks_dir = gen_dir / "chunks"
    if not chunks_dir.is_dir():
        raise CacheIntegrityError("Missing chunks directory")

    total_ingested = manifest["source"]["total_records_ingested"]
    sum_block_records = 0

    for b_key, b_meta in manifest.get("blocks", {}).items():
        block_lines = b_meta["total_lines"]
        sum_chunk_records = 0
        for c_meta in b_meta.get("chunks", []):
            fname = c_meta["filename"]
            chunk_file = chunks_dir / fname
            if not chunk_file.is_file() or chunk_file.is_symlink():
                raise CacheIntegrityError(f"Invalid or missing chunk file: {fname}")
            if chunk_file.resolve().parent != chunks_dir:
                raise CacheIntegrityError(f"Chunk file escape: {fname}")

            chunk_bytes = chunk_file.read_bytes()
            if len(chunk_bytes) != c_meta["byte_size"]:
                raise CacheIntegrityError(f"Chunk byte size mismatch: {fname}")
            if hashlib.sha256(chunk_bytes).hexdigest() != c_meta["sha256"]:
                raise CacheIntegrityError(f"Chunk SHA-256 mismatch: {fname}")

            sum_chunk_records += c_meta["records"]

        if sum_chunk_records != block_lines:
            raise CacheIntegrityError(f"Block {b_key} record sum mismatch")
        sum_block_records += block_lines

    if sum_block_records != total_ingested:
        raise CacheIntegrityError(
            f"Global record count mismatch: sum {sum_block_records} != total {total_ingested}"
        )

    return manifest
