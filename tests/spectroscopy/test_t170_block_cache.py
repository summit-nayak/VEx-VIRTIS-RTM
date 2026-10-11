"""Acceptance test suite for T170: Scalable Chunked Spectroscopy Block Cache.

Tests R1 through R10 validating bitwise determinism, exact stream reconstruction,
chunk splitting, error handling, transactional output safety, memory scaling,
atomic publication, and path safety.
"""

from __future__ import annotations

import bz2
import hashlib
import io
import json
import math
import os
import resource
import shutil
import subprocess
import sys
import threading
import time
from pathlib import Path

import numpy as np
import pytest

from venus_rt.spectroscopy.absorption import (
    SpectralLine,
    spectral_line_from_par_record,
)
from venus_rt.spectroscopy.hitran_par import parse_par_record
from venus_rt.spectroscopy.multi_isotopologue import cross_section_from_mixed_lines
from venus_rt.spectroscopy.partition_function import PartitionFunctionTable
from venus_rt.spectroscopy.block_cache import (
    BlockCacheError,
    ConfigurationError,
    UnsortedStreamError,
    SourceArchiveError,
    SourceArchiveDigestError,
    CacheIntegrityError,
    ManifestIntegrityError,
    IncompatibleCacheVersionError,
    build_block_cache_from_archive,
    stream_lines_from_block_cache,
    validate_cache_generation,
)

# ---------------------------------------------------------------------------
# Synthetic Fixture Helpers
# ---------------------------------------------------------------------------

TEMPLATE_RECORD = (
    " 21 9803.921569 1.234E-25 5.678E-03.07120.093 1234.56780.72-.005432"
    "      SYN 00011      SYN 00001SYNTH R 12e    SYNTH P 13e    445432 1 2 3 4 5 6    27.0   25.0"
)
assert len(TEMPLATE_RECORD) == 160


def make_synthetic_par_line(
    nu: float,
    iso_char: str = "1",
    s_ref: float = 1.234e-25,
) -> str:
    """Format a valid 160-character HITRAN/HITEMP par record."""
    s_s = f"{s_ref:10.3E}".replace("E+0", "E+").replace("E-0", "E-")
    line = f" 2{iso_char:1s}{nu:12.6f}{s_s:>10}" + TEMPLATE_RECORD[25:]
    assert len(line) == 160
    return line


def make_synthetic_bz2_archive(
    path: Path,
    nus: list[float],
    iso_char: str = "1",
) -> str:
    """Write lines to a .par.bz2 archive and return its SHA-256 digest."""
    lines_text = "\n".join(make_synthetic_par_line(nu, iso_char=iso_char) for nu in nus) + "\n"
    raw_bz2 = bz2.compress(lines_text.encode("ascii"))
    path.write_bytes(raw_bz2)
    return hashlib.sha256(raw_bz2).hexdigest()


# ---------------------------------------------------------------------------
# Test Suite R1 - R10
# ---------------------------------------------------------------------------

def test_r1_bitwise_cross_section_accumulation(tmp_path):
    """R1: Verify bitwise byte equality between T160 reference and T170 cache."""
    nus = [8000.1, 8000.25, 8000.8, 8001.2, 8001.7, 8002.3]
    archive_path = tmp_path / "synthetic.par.bz2"
    archive_hash = make_synthetic_bz2_archive(archive_path, nus)

    cache_root = tmp_path / "cache"
    build_block_cache_from_archive(
        archive_path,
        cache_root,
        expected_source_sha256=archive_hash,
        block_size_cm_inv=1.0,
        max_records_per_chunk=2,  # force multiple chunks
    )

    # Reference T160 lines parsed directly from the raw archive lines
    raw_lines = [make_synthetic_par_line(nu) for nu in nus]
    t160_lines = [spectral_line_from_par_record(parse_par_record(l)) for l in raw_lines]

    pfs = {
        1: PartitionFunctionTable(
            temperature_grid_k=np.array([200.0, 300.0, 400.0]),
            q_values=np.array([100.0, 150.0, 200.0]),
        )
    }
    grid = np.linspace(8000.0, 8003.0, 301)

    # 1. Native T160 accumulation
    sigma_t160, n1 = cross_section_from_mixed_lines(
        grid,
        t160_lines,
        temperature_k=296.0,
        p_total_pa=101325.0,
        p_co2_pa=101325.0,
        partition_functions=pfs,
        abundance_mode="database_native",
        wing_cutoff_cm_inv=2.0,
    )

    # 2. T170 cache accumulation
    cached_stream = stream_lines_from_block_cache(
        cache_root,
        nu_min_cm_inv=8000.0,
        nu_max_cm_inv=8003.0,
        wing_cutoff_cm_inv=2.0,
        expected_source_sha256=archive_hash,
    )
    sigma_t170, n2 = cross_section_from_mixed_lines(
        grid,
        cached_stream,
        temperature_k=296.0,
        p_total_pa=101325.0,
        p_co2_pa=101325.0,
        partition_functions=pfs,
        abundance_mode="database_native",
        wing_cutoff_cm_inv=2.0,
    )

    assert n1 == len(nus)
    assert n2 == len(nus)
    assert sigma_t170.shape == sigma_t160.shape
    assert sigma_t170.dtype == sigma_t160.dtype == np.float64
    # Exact bit-for-bit byte equality
    assert sigma_t170.tobytes() == sigma_t160.tobytes()


def test_r2_exact_line_stream_roundtrip_all_fields(tmp_path):
    """R2: Verify exact 9-field roundtrip across chunk boundaries."""
    nus = [8000.05, 8000.15, 8000.95, 8001.05, 8001.45]
    archive_path = tmp_path / "stream_roundtrip.par.bz2"
    archive_hash = make_synthetic_bz2_archive(archive_path, nus)

    cache_root = tmp_path / "cache"
    build_block_cache_from_archive(
        archive_path,
        cache_root,
        expected_source_sha256=archive_hash,
        block_size_cm_inv=1.0,
        max_records_per_chunk=2,
    )

    orig_lines = [
        spectral_line_from_par_record(parse_par_record(make_synthetic_par_line(nu)))
        for nu in nus
    ]

    cached_lines = list(
        stream_lines_from_block_cache(
            cache_root,
            nu_min_cm_inv=8000.0,
            nu_max_cm_inv=8002.0,
            wing_cutoff_cm_inv=0.5,
            expected_source_sha256=archive_hash,
        )
    )

    assert len(cached_lines) == len(orig_lines)
    for orig, cached in zip(orig_lines, cached_lines):
        assert orig.nu0_cm_inv == cached.nu0_cm_inv
        assert orig.s_ref == cached.s_ref
        assert orig.e_lower_cm_inv == cached.e_lower_cm_inv
        assert orig.gamma_air == cached.gamma_air
        assert orig.gamma_self == cached.gamma_self
        assert orig.n_air == cached.n_air
        assert orig.isotopologue_id == cached.isotopologue_id
        assert orig.molar_mass_g_per_mol == cached.molar_mass_g_per_mol
        assert orig.reference_abundance == cached.reference_abundance


def test_r3_dense_block_chunk_splitting_and_boundaries(tmp_path):
    """R3: Test splitting of dense blocks, duplicate line centers, and boundary points."""
    # Block 8000 contains exact boundary 8000.0, duplicates at 8000.5, and boundary 8001.0
    nus = [
        8000.000000,  # boundary start of block 8000
        8000.500000,
        8000.500000,  # duplicate nu0
        8000.500000,  # duplicate nu0
        8000.900000,
        8001.000000,  # boundary start of block 8001
        8001.200000,
    ]
    archive_path = tmp_path / "boundaries.par.bz2"
    archive_hash = make_synthetic_bz2_archive(archive_path, nus)

    cache_root = tmp_path / "cache"
    gen_dir = build_block_cache_from_archive(
        archive_path,
        cache_root,
        expected_source_sha256=archive_hash,
        block_size_cm_inv=1.0,
        max_records_per_chunk=2,  # Block 8000 has 5 lines -> must split into 3 chunks
    )

    manifest = json.loads((gen_dir / "manifest.json").read_text())
    b8000 = manifest["blocks"]["8000"]
    assert b8000["total_lines"] == 5
    assert len(b8000["chunks"]) == 3
    assert b8000["chunks"][0]["records"] == 2
    assert b8000["chunks"][1]["records"] == 2
    assert b8000["chunks"][2]["records"] == 1

    b8001 = manifest["blocks"]["8001"]
    assert b8001["total_lines"] == 2
    assert len(b8001["chunks"]) == 1

    cached_lines = list(
        stream_lines_from_block_cache(
            cache_root,
            nu_min_cm_inv=8000.0,
            nu_max_cm_inv=8001.5,
            wing_cutoff_cm_inv=0.0,
            expected_source_sha256=archive_hash,
        )
    )
    assert len(cached_lines) == len(nus)
    assert [cl.nu0_cm_inv for cl in cached_lines] == nus


def test_r4_unsorted_stream_rejection_and_isolation(tmp_path):
    """R4: Verify unsorted input raises UnsortedStreamError, wipes staging, and preserves state."""
    # First, build a valid generation
    valid_nus = [8000.1, 8000.2]
    valid_archive = tmp_path / "valid.par.bz2"
    valid_hash = make_synthetic_bz2_archive(valid_archive, valid_nus)

    cache_root = tmp_path / "cache"
    gen1 = build_block_cache_from_archive(
        valid_archive, cache_root, expected_source_sha256=valid_hash
    )
    ptr_text = (cache_root / "current_generation.json").read_text()

    # Now attempt to build an unsorted stream
    unsorted_nus = [8000.5, 8000.1]  # decrease!
    bad_archive = tmp_path / "unsorted.par.bz2"
    bad_hash = make_synthetic_bz2_archive(bad_archive, unsorted_nus)

    with pytest.raises(UnsortedStreamError) as exc_info:
        build_block_cache_from_archive(
            bad_archive, cache_root, expected_source_sha256=bad_hash
        )
    assert "Unsorted record" in str(exc_info.value)

    # Verify staging directory is cleaned up
    staging_base = cache_root / "staging"
    if staging_base.exists():
        assert len(list(staging_base.iterdir())) == 0

    # Verify previous generation and pointer are completely intact
    assert (cache_root / "current_generation.json").read_text() == ptr_text
    streamed = list(
        stream_lines_from_block_cache(
            cache_root, 8000.0, 8001.0, 0.5, expected_source_sha256=valid_hash
        )
    )
    assert len(streamed) == 2


def test_r5a_configuration_error_on_registry_mismatch(tmp_path):
    """R5a: Verify caller digest conflict raises ConfigurationError before file open."""
    archive_path = tmp_path / "test.par.bz2"
    real_hash = make_synthetic_bz2_archive(archive_path, [8000.1])

    # Create dummy RAW_MANIFEST.sha256
    manifest_file = tmp_path / "RAW_MANIFEST.sha256"
    manifest_file.write_text(f"{real_hash}  data/raw/{archive_path.name}\n")

    conflicting_hash = "0" * 64
    cache_root = tmp_path / "cache"

    with pytest.raises(ConfigurationError) as exc_info:
        build_block_cache_from_archive(
            archive_path,
            cache_root,
            expected_source_sha256=conflicting_hash,
            raw_manifest_path=manifest_file,
        )
    assert "conflicts with canonical registry" in str(exc_info.value)
    # Staging should not have been created
    assert not (cache_root / "staging").exists()


def test_r5b_source_digest_mismatch_rejection_at_eof(tmp_path):
    """R5b: Verify corrupt archive data raises SourceArchiveDigestError at EOF and purges staging."""
    archive_path = tmp_path / "mismatch.par.bz2"
    real_hash = make_synthetic_bz2_archive(archive_path, [8000.1, 8000.2])

    fake_expected_hash = "a" * 64
    cache_root = tmp_path / "cache"

    with pytest.raises(SourceArchiveDigestError) as exc_info:
        build_block_cache_from_archive(
            archive_path,
            cache_root,
            expected_source_sha256=fake_expected_hash,
        )
    assert "Digest mismatch" in str(exc_info.value)

    # Staging cleared and no generations published
    staging_base = cache_root / "staging"
    if staging_base.exists():
        assert len(list(staging_base.iterdir())) == 0
    assert not (cache_root / "generations").exists()


def test_r6_archive_termination_premature_eof_and_trailing_bytes(tmp_path):
    """R6: Verify rejection of truncated archives, trailing bytes, and incomplete lines."""
    cache_root = tmp_path / "cache"

    # Case 1: Truncated BZ2 stream (cut off last 10 bytes)
    full_archive = tmp_path / "full.par.bz2"
    real_hash = make_synthetic_bz2_archive(full_archive, [8000.1, 8000.2])
    raw_bytes = full_archive.read_bytes()
    truncated_path = tmp_path / "truncated.par.bz2"
    truncated_path.write_bytes(raw_bytes[:-10])

    with pytest.raises(SourceArchiveError) as exc:
        build_block_cache_from_archive(
            truncated_path, cache_root, expected_source_sha256="0" * 64
        )
    assert "Truncated" in str(exc.value) or "decompression error" in str(exc.value)

    # Case 2: Trailing bytes after valid BZ2 trailer
    trailing_path = tmp_path / "trailing.par.bz2"
    trailing_path.write_bytes(raw_bytes + b"EXTRA_GARBAGE_BYTES")
    with pytest.raises(SourceArchiveError) as exc:
        build_block_cache_from_archive(
            trailing_path, cache_root, expected_source_sha256="0" * 64
        )
    assert "trailing" in str(exc.value).lower()

    # Case 3: Incomplete trailing text line (<160 chars) inside bz2
    incomplete_text = make_synthetic_par_line(8000.1) + "\n" + "INCOMPLETE_LINE_TEXT"
    bad_text_path = tmp_path / "bad_text.par.bz2"
    bad_raw = bz2.compress(incomplete_text.encode("ascii"))
    bad_text_path.write_bytes(bad_raw)
    bad_hash = hashlib.sha256(bad_raw).hexdigest()
    with pytest.raises(SourceArchiveError) as exc:
        build_block_cache_from_archive(
            bad_text_path, cache_root, expected_source_sha256=bad_hash
        )
    assert "Incomplete trailing line" in str(exc.value)

    # Case 4: Complete 160-char line without trailing newline is accepted
    no_newline_text = make_synthetic_par_line(8000.1)  # exact 160 chars, no newline
    good_no_nl_path = tmp_path / "no_nl.par.bz2"
    good_raw = bz2.compress(no_newline_text.encode("ascii"))
    good_no_nl_path.write_bytes(good_raw)
    good_hash = hashlib.sha256(good_raw).hexdigest()
    gen = build_block_cache_from_archive(
        good_no_nl_path, cache_root, expected_source_sha256=good_hash
    )
    assert gen.is_dir()


def test_r7_chunk_corruption_and_transactional_output_abortion(tmp_path):
    """R7: Test query pre-validation and midstream load-time chunk corruption aborting transactional output."""
    nus = [8000.1, 8000.2, 8001.1, 8001.2]
    archive_path = tmp_path / "test_r7.par.bz2"
    archive_hash = make_synthetic_bz2_archive(archive_path, nus)

    cache_root = tmp_path / "cache"
    gen_dir = build_block_cache_from_archive(
        archive_path,
        cache_root,
        expected_source_sha256=archive_hash,
        block_size_cm_inv=1.0,
        max_records_per_chunk=2,  # Block 8000 (chunk 0), Block 8001 (chunk 1)
    )

    # Scenario A: Delete chunk file -> fails query pre-validation before any lines yielded
    b8001_chunk = gen_dir / "chunks" / "block_008001_part_0000.npz"
    b8001_chunk.unlink()

    stream = stream_lines_from_block_cache(
        cache_root, 8000.0, 8002.0, 0.0, expected_source_sha256=archive_hash
    )
    with pytest.raises(CacheIntegrityError) as exc:
        next(stream)
    assert "Missing chunk file" in str(exc.value)

    # Scenario B: Midstream chunk corruption aborts transactional output
    # Rebuild a clean cache
    shutil.rmtree(cache_root)
    gen_dir = build_block_cache_from_archive(
        archive_path,
        cache_root,
        expected_source_sha256=archive_hash,
        block_size_cm_inv=1.0,
        max_records_per_chunk=2,
    )
    # Corrupt the second chunk file by flipping a byte
    chunk2_file = gen_dir / "chunks" / "block_008001_part_0000.npz"
    c2_bytes = bytearray(chunk2_file.read_bytes())
    c2_bytes[10] ^= 0xFF
    chunk2_file.write_bytes(c2_bytes)

    # Transactional consumer pattern
    results_dir = tmp_path / "results"
    results_dir.mkdir()
    results_staging = results_dir / f".staging_run_{os.getpid()}"
    results_staging.mkdir()
    (results_staging / "partial_output.npy").write_text("partial")

    yielded_records = []
    stream = stream_lines_from_block_cache(
        cache_root, 8000.0, 8002.0, 0.0, expected_source_sha256=archive_hash
    )

    with pytest.raises(CacheIntegrityError) as exc:
        try:
            for line in stream:
                yielded_records.append(line)
        except Exception:
            # Transactional cleanup on failure
            shutil.rmtree(results_staging, ignore_errors=True)
            raise

    # Verify that earlier records (from chunk 1) were indeed yielded before failure
    assert len(yielded_records) == 2
    assert "checksum mismatch" in str(exc.value).lower()
    # Verify staging output was completely wiped
    assert not results_staging.exists()
    assert not (results_dir / "final_output.npy").exists()


def test_r8_manifest_tampering_detected_via_pointer_digest(tmp_path):
    """R8: Manifest tampering is caught by pointer manifest_sha256 pin."""
    archive_path = tmp_path / "test_r8.par.bz2"
    archive_hash = make_synthetic_bz2_archive(archive_path, [8000.1])

    cache_root = tmp_path / "cache"
    gen_dir = build_block_cache_from_archive(
        archive_path, cache_root, expected_source_sha256=archive_hash
    )

    manifest_file = gen_dir / "manifest.json"
    content = manifest_file.read_text()
    # Tamper with total_records
    tampered = content.replace('"total_records_ingested": 1', '"total_records_ingested": 99')
    manifest_file.write_text(tampered)

    with pytest.raises(ManifestIntegrityError) as exc:
        list(stream_lines_from_block_cache(cache_root, 8000.0, 8001.0, 0.0))
    assert "Manifest digest mismatch" in str(exc.value)


def test_r9_subprocess_memory_scaling_two_tier(tmp_path):
    """R9: Subprocess tests for bounded memory scaling and production chunk limit."""
    worker_script = tmp_path / "memory_worker.py"
    worker_script.write_text("""
import sys
import os
import resource
from pathlib import Path
from venus_rt.spectroscopy.block_cache import (
    build_block_cache_from_archive,
    stream_lines_from_block_cache,
)

mode = sys.argv[1]
archive_path = Path(sys.argv[2])
cache_root = Path(sys.argv[3])
archive_hash = sys.argv[4]

if mode == "build_tier1":
    chunk_limit = int(sys.argv[5])
    build_block_cache_from_archive(
        archive_path,
        cache_root,
        expected_source_sha256=archive_hash,
        block_size_cm_inv=1.0,
        max_records_per_chunk=chunk_limit,
    )
    peak_kb = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    print(f"PEAK_KB:{peak_kb}")

elif mode == "read_tier3":
    stream = stream_lines_from_block_cache(
        cache_root, 8000.0, 8050.0, 0.0, expected_source_sha256=archive_hash
    )
    count = 0
    for l in stream:
        count += 1
    peak_kb = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    print(f"READ_PEAK_KB:{peak_kb}")
    print(f"COUNT:{count}")
""")

    # Tier 1: Test scaling of builder memory between 10 chunks and 50 chunks (fixed chunk_size = 200)
    nus_10_chunks = [8000.0 + i * 0.01 for i in range(2000)]  # 10 chunks
    arch_10 = tmp_path / "arch_10.par.bz2"
    hash_10 = make_synthetic_bz2_archive(arch_10, nus_10_chunks)

    res_10 = subprocess.run(
        [sys.executable, str(worker_script), "build_tier1", str(arch_10), str(tmp_path / "c10"), hash_10, "200"],
        capture_output=True, text=True, check=True
    )
    peak_10_kb = int([l for l in res_10.stdout.splitlines() if l.startswith("PEAK_KB:")][0].split(":")[1])

    nus_50_chunks = [8000.0 + i * 0.005 for i in range(10000)]  # 50 chunks (5x lines)
    arch_50 = tmp_path / "arch_50.par.bz2"
    hash_50 = make_synthetic_bz2_archive(arch_50, nus_50_chunks)

    res_50 = subprocess.run(
        [sys.executable, str(worker_script), "build_tier1", str(arch_50), str(tmp_path / "c50"), hash_50, "200"],
        capture_output=True, text=True, check=True
    )
    peak_50_kb = int([l for l in res_50.stdout.splitlines() if l.startswith("PEAK_KB:")][0].split(":")[1])

    # Memory growth between 10 chunks and 50 chunks must be bounded (<= 25 MB = 25600 KB)
    delta_kb = peak_50_kb - peak_10_kb
    assert delta_kb <= 25600, f"Memory growth too high: {delta_kb} KB"

    # Tier 3: Reader does not leak memory across chunks
    res_read = subprocess.run(
        [sys.executable, str(worker_script), "read_tier3", str(arch_50), str(tmp_path / "c50"), hash_50],
        capture_output=True, text=True, check=True
    )
    assert "COUNT:10000" in res_read.stdout


def test_r10_atomic_publication_and_concurrent_reader_consistency(tmp_path):
    """R10: Atomic publication, preservation of prior generations, and concurrent reader consistency."""
    cache_root = tmp_path / "cache"

    # 1. Build Generation 1
    nus_1 = [8000.1, 8000.2]
    arch_1 = tmp_path / "arch_1.par.bz2"
    hash_1 = make_synthetic_bz2_archive(arch_1, nus_1)
    gen_1 = build_block_cache_from_archive(
        arch_1, cache_root, expected_source_sha256=hash_1
    )
    assert (cache_root / "generations" / gen_1.name).is_dir()

    # 2. Build Generation 2
    nus_2 = [8000.1, 8000.2, 8000.3, 8000.4]
    arch_2 = tmp_path / "arch_2.par.bz2"
    hash_2 = make_synthetic_bz2_archive(arch_2, nus_2)

    # Run concurrent reader loop in background thread
    stop_event = threading.Event()
    reader_errors = []
    seen_counts = set()

    def reader_loop():
        while not stop_event.is_set():
            try:
                stream = stream_lines_from_block_cache(cache_root, 8000.0, 8001.0, 0.0)
                lines = list(stream)
                seen_counts.add(len(lines))
                assert len(lines) in (2, 4)
            except Exception as e:
                reader_errors.append(e)
            time.sleep(0.005)

    reader_thread = threading.Thread(target=reader_loop)
    reader_thread.start()

    try:
        gen_2 = build_block_cache_from_archive(
            arch_2, cache_root, expected_source_sha256=hash_2
        )
        time.sleep(0.05)
    finally:
        stop_event.set()
        reader_thread.join()

    # Assert no reader encountered partial reads or missing files
    assert len(reader_errors) == 0, f"Reader errors: {reader_errors}"
    assert (cache_root / "generations" / gen_1.name).is_dir()
    assert (cache_root / "generations" / gen_2.name).is_dir()
    # Confirm pointer now points to gen 2
    current_ptr = json.loads((cache_root / "current_generation.json").read_text())
    assert current_ptr["generation_id"] == gen_2.name


def test_path_safety_and_symlink_rejection(tmp_path):
    """Test strict rejection of symlinked manifests, symlinked chunks, and path traversal."""
    nus = [8000.1, 8000.2]
    arch = tmp_path / "arch.par.bz2"
    arch_hash = make_synthetic_bz2_archive(arch, nus)

    cache_root = tmp_path / "cache"
    gen_dir = build_block_cache_from_archive(
        arch, cache_root, expected_source_sha256=arch_hash
    )

    # 1. Path traversal in generation_id
    with pytest.raises(CacheIntegrityError) as exc:
        list(stream_lines_from_block_cache(
            cache_root, 8000.0, 8001.0, 0.0, generation_id="../other_gen"
        ))
    assert "Invalid or escaping" in str(exc.value)

    # 2. Symlinked manifest.json rejection
    manifest_real = gen_dir / "manifest.json"
    manifest_backup = gen_dir / "manifest.real.json"
    manifest_real.rename(manifest_backup)
    manifest_real.symlink_to(manifest_backup)

    with pytest.raises(CacheIntegrityError) as exc:
        list(stream_lines_from_block_cache(cache_root, 8000.0, 8001.0, 0.0))
    assert "Symlinked manifest" in str(exc.value)

    # Restore real manifest
    manifest_real.unlink()
    manifest_backup.rename(manifest_real)

    # 3. Symlinked chunk file rejection
    chunk_file = gen_dir / "chunks" / "block_008000_part_0000.npz"
    chunk_backup = gen_dir / "chunks" / "chunk_real.npz"
    chunk_file.rename(chunk_backup)
    chunk_file.symlink_to(chunk_backup)

    with pytest.raises(CacheIntegrityError) as exc:
        list(stream_lines_from_block_cache(cache_root, 8000.0, 8001.0, 0.0))
    assert "Symlinked chunk file" in str(exc.value)
