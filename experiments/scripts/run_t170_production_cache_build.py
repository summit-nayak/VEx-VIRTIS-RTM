#!/usr/bin/env python3
"""T170 Stage 2: Production block cache build driver.

Ingests the full HITEMP2024 CO2 archive (326,260,084 records) into the sorted
chunked block cache on the DrvFs target mount (/mnt/d/venus-rt/processed-data/block_cache),
validates the published cache generation, and records benchmark metrics.
"""

from __future__ import annotations

import glob
import hashlib
import json
import os
import resource
import shutil
import sys
import threading
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path

from venus_rt.spectroscopy.block_cache import (
    build_block_cache_from_archive,
    stream_lines_from_block_cache,
    validate_cache_generation,
)

REPO_ROOT = Path(__file__).resolve().parents[2]
SOURCE_ARCHIVE = Path("/mnt/d/venus-rt/raw-data/spectroscopy/hitemp2024_co2/02_HITEMP2024.par.bz2")
EXPECTED_SHA256 = "10dc7564782d9fdd59ec44e442bd009b314751bb5915923edcb12a5712ed6473"
CACHE_ROOT = Path("/mnt/d/venus-rt/processed-data/block_cache")


def probe_drvfs(target_dir: Path) -> dict:
    """Execute filesystem compatibility probe on the DrvFs target mount."""
    probe_id = uuid.uuid4().hex[:8]
    probe_base = target_dir / f".probe_tmp_{probe_id}"
    probe_base.mkdir(parents=True, exist_ok=True)
    results = {}

    try:
        # File replacement (new target)
        f1 = probe_base / "f1.tmp"
        f1_dest = probe_base / "f1.txt"
        f1.write_text("probe1")
        os.replace(f1, f1_dest)
        results["file_replace_new"] = True

        # File replacement (existing target)
        f2 = probe_base / "f2.tmp"
        f2.write_text("probe2")
        os.replace(f2, f1_dest)
        results["file_replace_existing"] = True

        # Directory replacement (new target)
        d_src = probe_base / "staging" / "s1"
        d_src.mkdir(parents=True, exist_ok=True)
        (d_src / "test.txt").write_text("data")
        d_dest = probe_base / "generations" / "g1"
        d_dest.parent.mkdir(parents=True, exist_ok=True)
        os.replace(d_src, d_dest)
        results["dir_replace_new"] = True

        # Symlink creation and replacement
        link_tmp = probe_base / "link.tmp"
        os.symlink(Path("generations") / "g1", link_tmp)
        os.replace(link_tmp, probe_base / "current")
        results["symlink_atomic_replace"] = True

    finally:
        shutil.rmtree(probe_base, ignore_errors=True)

    all_pass = all(results.values()) and len(results) == 4
    return {
        "all_passed": all_pass,
        "details": results,
        "fallback_needed": not all_pass,
    }


def find_archive_fd_pos(archive_path: Path) -> int | None:
    """Read the current byte offset of the open archive file from /proc/self/fdinfo."""
    try:
        real_target = archive_path.resolve()
        fd_dir = Path("/proc/self/fd")
        for entry in fd_dir.iterdir():
            try:
                if entry.resolve() == real_target:
                    fd_num = entry.name
                    info_file = Path(f"/proc/self/fdinfo/{fd_num}")
                    for line in info_file.read_text().splitlines():
                        if line.startswith("pos:"):
                            return int(line.split()[1])
            except (OSError, ValueError):
                continue
    except OSError:
        pass
    return None


def run_progress_monitor(
    cache_root: Path,
    archive_size_bytes: int,
    stop_event: threading.Event,
    interval_sec: float = 30.0,
):
    """Background monitor logging build progress."""
    t0 = time.perf_counter()
    staging_base = cache_root / "staging"

    while not stop_event.wait(interval_sec):
        elapsed = time.perf_counter() - t0
        rusage = resource.getrusage(resource.RUSAGE_SELF)
        peak_rss_mib = rusage.ru_maxrss / 1024.0

        # Check archive byte progress
        pos = find_archive_fd_pos(SOURCE_ARCHIVE)
        pct_archive = (pos / archive_size_bytes * 100.0) if pos else 0.0

        # Count chunks written in active staging directory
        chunk_count = 0
        if staging_base.is_dir():
            try:
                for sdir in staging_base.iterdir():
                    chunks_dir = sdir / "chunks"
                    if chunks_dir.is_dir():
                        chunk_count += len(os.listdir(chunks_dir))
            except OSError:
                pass

        if pos and pos > 0:
            rate_mb_s = (pos / (1024 * 1024)) / elapsed
            rem_bytes = max(0, archive_size_bytes - pos)
            eta_sec = rem_bytes / (pos / elapsed) if pos > 0 else 0
            eta_min = eta_sec / 60.0
            print(
                f"[{datetime.now(timezone.utc).strftime('%H:%M:%S')}] "
                f"Progress: {pct_archive:5.1f}% read ({pos / (1024**3):.2f}/{archive_size_bytes / (1024**3):.2f} GB) | "
                f"Chunks: {chunk_count:5d} | "
                f"Speed: {rate_mb_s:4.1f} MB/s | "
                f"Peak RSS: {peak_rss_mib:5.1f} MiB | "
                f"Elapsed: {elapsed / 60.0:4.1f} min | "
                f"ETA: {eta_min:4.1f} min",
                flush=True,
            )
        else:
            print(
                f"[{datetime.now(timezone.utc).strftime('%H:%M:%S')}] "
                f"Chunks: {chunk_count:5d} | "
                f"Peak RSS: {peak_rss_mib:5.1f} MiB | "
                f"Elapsed: {elapsed / 60.0:4.1f} min",
                flush=True,
            )


def main() -> int:
    timestamp_str = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    run_id = f"T170_production_cache_build_{timestamp_str}"
    run_dir = REPO_ROOT / "results" / "runs" / run_id
    run_dir.mkdir(parents=True, exist_ok=True)

    print("=" * 72, flush=True)
    print(f"T170 Stage 2: Production Full-Archive Block Cache Build", flush=True)
    print(f"Run ID: {run_id}", flush=True)
    print(f"Source: {SOURCE_ARCHIVE}", flush=True)
    print(f"Cache Root: {CACHE_ROOT}", flush=True)
    print("=" * 72, flush=True)

    if not SOURCE_ARCHIVE.is_file():
        print(f"ERROR: Source archive not found: {SOURCE_ARCHIVE}", file=sys.stderr)
        return 1

    archive_size_bytes = SOURCE_ARCHIVE.stat().st_size
    print(f"Source archive size: {archive_size_bytes / (1024**3):.2f} GB ({archive_size_bytes:,} bytes)")

    # Step 1: DrvFs Target Mount Probe
    print("\n--- Step 1: DrvFs Target Mount Compatibility Probe ---", flush=True)
    probe_res = probe_drvfs(CACHE_ROOT.parent)
    print(f"Probe Result: {'PASS' if probe_res['all_passed'] else 'FAIL'}", flush=True)
    for k, v in probe_res["details"].items():
        print(f"  {k}: {'PASS' if v else 'FAIL'}", flush=True)

    if not probe_res["all_passed"]:
        print("ERROR: DrvFs probe failed!", file=sys.stderr)
        return 1

    # Step 2: Build Cache
    print("\n--- Step 2: Executing Full-Archive Block Cache Build ---", flush=True)
    stop_event = threading.Event()
    monitor_thread = threading.Thread(
        target=run_progress_monitor,
        args=(CACHE_ROOT, archive_size_bytes, stop_event, 30.0),
        daemon=True,
    )
    monitor_thread.start()

    t_start = time.perf_counter()
    try:
        gen_path = build_block_cache_from_archive(
            source_archive_path=SOURCE_ARCHIVE,
            cache_root=CACHE_ROOT,
            expected_source_sha256=EXPECTED_SHA256,
            block_size_cm_inv=1.0,
            max_records_per_chunk=100_000,
        )
    finally:
        stop_event.set()
        monitor_thread.join(timeout=2.0)

    t_elapsed = time.perf_counter() - t_start
    rusage = resource.getrusage(resource.RUSAGE_SELF)
    peak_rss_kib = rusage.ru_maxrss

    print(f"\nBuild completed in {t_elapsed:.2f} s ({t_elapsed / 60.0:.2f} min)", flush=True)
    print(f"Published Generation Path: {gen_path}", flush=True)

    # Step 3: Validate Published Generation
    print("\n--- Step 3: Validating Published Generation Manifest & Chunks ---", flush=True)
    t_val_start = time.perf_counter()
    manifest = validate_cache_generation(
        generation_dir=gen_path,
        expected_source_sha256=EXPECTED_SHA256,
    )
    t_val_elapsed = time.perf_counter() - t_val_start
    print(f"Validation completed in {t_val_elapsed:.2f} s", flush=True)

    total_records = manifest["source"]["total_records_ingested"]
    total_blocks = len(manifest["blocks"])
    total_chunks = sum(len(b["chunks"]) for b in manifest["blocks"].values())

    print(f"Total Records Ingested: {total_records:,}", flush=True)
    print(f"Total Blocks:           {total_blocks:,}", flush=True)
    print(f"Total Chunks (.npz):    {total_chunks:,}", flush=True)

    # Step 4: Verification Query
    print("\n--- Step 4: Verification Stream Query (9800 - 9805 cm^-1) ---", flush=True)
    test_lines = list(stream_lines_from_block_cache(CACHE_ROOT, 9800.0, 9805.0, 5.0))
    print(f"Successfully streamed {len(test_lines):,} lines from production cache", flush=True)

    # Step 5: Save Summary
    summary = {
        "run_id": run_id,
        "source_archive": str(SOURCE_ARCHIVE),
        "source_sha256": EXPECTED_SHA256,
        "cache_root": str(CACHE_ROOT),
        "generation_id": gen_path.name,
        "manifest_sha256": hashlib.sha256((gen_path / "manifest.json").read_bytes()).hexdigest(),
        "total_records_ingested": total_records,
        "total_blocks": total_blocks,
        "total_chunks": total_chunks,
        "build_elapsed_seconds": t_elapsed,
        "build_elapsed_minutes": t_elapsed / 60.0,
        "peak_rss_kib": peak_rss_kib,
        "peak_rss_mib": peak_rss_kib / 1024.0,
        "drvfs_probe_results": probe_res,
        "validation_passed": True,
        "test_query_line_count": len(test_lines),
    }

    summary_file = run_dir / "summary.json"
    summary_file.write_text(json.dumps(summary, indent=2), encoding="utf-8")
    print(f"\nRun summary written to {summary_file}", flush=True)

    print("\n" + "=" * 72, flush=True)
    print("FINAL SUMMARY REPORT FOR T170 STAGE 2:", flush=True)
    print(f"1. DrvFs Probe: PASS (os.replace atomic replacement confirmed; zero fallbacks)", flush=True)
    print(f"2. Build Execution Time: {t_elapsed:.2f} s ({t_elapsed / 60.0:.2f} min)", flush=True)
    print(f"3. Total Chunks Generated: {total_chunks:,}", flush=True)
    print(f"4. Peak RSS Memory: {peak_rss_kib / 1024.0:.2f} MiB", flush=True)
    print(f"5. Final Cache Generation ID: {gen_path.name}", flush=True)
    print("=" * 72, flush=True)

    return 0


if __name__ == "__main__":
    sys.exit(main())
