#!/usr/bin/env python
"""T160 full-window LINE CENSUS (DECISIONS.md D057, SPECTROSCOPY_SPEC.md §18).

Counts only. No spectrum, cross section or line record is produced or stored.
This supplies MEASURED inputs (line counts, decompression/scan throughput)
for the T160 full-window (8000-10500 cm^-1) architecture study. It streams
the protected raw archive read-only (`data/raw/...` through Python's `bz2`
module), counts records per isotopologue code in 10 cm^-1 bins over
[CENSUS_MIN, CENSUS_MAX] (the window padded by the largest studied cutoff,
20 cm^-1), and stops at the first record with nu > CENSUS_MAX. Whether the
file is sorted is itself checked: counting stops only while nu has been
nondecreasing, and any decrease is recorded.

LOCAL-ONLY DATA (REDISTRIBUTION_NOT_CLEARED): output is aggregate counts only.

Usage::

    $HOME/miniforge3/envs/venus-rt/bin/python experiments/scripts/run_t160_full_window_census.py
"""

from __future__ import annotations

import bz2
import hashlib
import json
import platform
import resource
import subprocess
import sys
import time
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
HITEMP_BZ2 = REPO_ROOT / "data/raw/spectroscopy/hitemp2024_co2/02_HITEMP2024.par.bz2"
HITEMP_BZ2_SHA256 = "10dc7564782d9fdd59ec44e442bd009b314751bb5915923edcb12a5712ed6473"
FULL_MIN, FULL_MAX = 8000.0, 10500.0
PAD = 20.0
CENSUS_MIN, CENSUS_MAX = FULL_MIN - PAD, FULL_MAX + PAD
BIN = 10.0


def main() -> int:
    run_id = "T160_full_window_census_" + datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    run_dir = REPO_ROOT / "results" / "runs" / run_id
    run_dir.mkdir(parents=True, exist_ok=False)
    out: list[str] = []

    def log(msg=""):
        print(msg, flush=True)
        out.append(str(msg))

    log(f"T160 full-window census {run_id} (counts only)")
    t0 = time.perf_counter()
    h = hashlib.sha256()
    with open(HITEMP_BZ2, "rb") as fh:
        for block in iter(lambda: fh.read(1 << 24), b""):
            h.update(block)
    sha = h.hexdigest()
    t_hash = time.perf_counter() - t0
    log(f"sha256 {sha} match={sha == HITEMP_BZ2_SHA256} ({t_hash:.1f} s)")
    if sha != HITEMP_BZ2_SHA256:
        log("BLOCKED: raw archive hash mismatch")
        return 2

    n_before = 0
    n_in = 0
    per_iso = Counter()
    bins: dict[int, Counter] = {}
    first_decrease = None
    prev = -1.0
    n_read = 0
    bytes_text = 0
    stopped_at = None
    t0 = time.perf_counter()
    with bz2.open(HITEMP_BZ2, "rt", encoding="ascii", newline="") as fh:
        for line in fh:
            n_read += 1
            bytes_text += len(line)
            nu = float(line[3:15])
            if nu < prev and first_decrease is None:
                first_decrease = n_read - 1
            prev = nu
            if nu < CENSUS_MIN:
                n_before += 1
                continue
            if nu > CENSUS_MAX:
                if first_decrease is None:
                    stopped_at = n_read - 1
                    break
                continue
            iso = line[2]
            n_in += 1
            per_iso[iso] += 1
            bins.setdefault(int((nu - CENSUS_MIN) // BIN), Counter())[iso] += 1
    t_scan = time.perf_counter() - t0
    log(f"records read {n_read:,} ({bytes_text / 1e9:.3f} GB text) in {t_scan:.1f} s; "
        f"{n_read / t_scan:,.0f} rec/s; before window {n_before:,}; in [{CENSUS_MIN}, {CENSUS_MAX}] {n_in:,}")
    log(f"per-iso {dict(sorted(per_iso.items()))}; nondecreasing={first_decrease is None}; stopped at record {stopped_at}")

    def count_between(a, b):
        tot = 0
        for k, c in bins.items():
            lo = CENSUS_MIN + k * BIN
            if lo >= a and lo + BIN <= b:
                tot += sum(c.values())
        return tot

    m = {
        "label": "LINE CENSUS ONLY — no spectra computed (T160 architecture evidence)",
        "raw_sha256": sha, "raw_sha256_match": True, "hash_seconds": t_hash,
        "census_interval_cm_inv": [CENSUS_MIN, CENSUS_MAX], "bin_cm_inv": BIN,
        "records_read": n_read, "text_bytes_read": bytes_text, "scan_seconds": t_scan,
        "records_per_second": n_read / t_scan, "text_MB_per_second": bytes_text / 1e6 / t_scan,
        "records_before_interval": n_before, "records_in_interval": n_in,
        "per_isotopologue_in_interval": dict(sorted(per_iso.items())),
        "lines_8000_10500": count_between(FULL_MIN, FULL_MAX),
        "lines_7990_10510_W10": count_between(FULL_MIN - 10, FULL_MAX + 10),
        "lines_7980_10520_W20": count_between(CENSUS_MIN, CENSUS_MAX),
        "nu_nondecreasing_through_stop": first_decrease is None, "first_decrease_record_index": first_decrease,
        "stopped_at_record_index": stopped_at,
        "bins": {f"{CENSUS_MIN + k * BIN:.0f}": dict(sorted(c.items())) for k, c in sorted(bins.items())},
        "peak_rss_MiB": resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024.0,
    }
    (run_dir / "metrics.json").write_text(json.dumps(m, indent=2) + "\n")
    config = {"task": "T160 full-window line census", "decision": "D057", "input": str(HITEMP_BZ2.relative_to(REPO_ROOT)),
              "census_interval_cm_inv": [CENSUS_MIN, CENSUS_MAX], "bin_cm_inv": BIN, "spectra": None}
    (run_dir / "config.yaml").write_text(json.dumps(config, indent=2) + "\n")
    git = lambda *a: subprocess.run(["git", *a], cwd=REPO_ROOT, capture_output=True, text=True).stdout.strip()  # noqa: E731
    manifest = {
        "run_id": run_id, "date_utc": datetime.now(timezone.utc).isoformat(), "git_commit": git("rev-parse", "HEAD"),
        "git_dirty": bool(git("status", "--porcelain")), "python_version": sys.version, "machine_platform": platform.platform(),
        "dataset_product_ids": ["HITEMP2024 CO2 02_HITEMP2024.par.bz2 (raw, read-only)"], "raw_data_checksums": {str(HITEMP_BZ2): sha},
        "data_redistribution_status": "LOCAL_DATA_AVAILABLE / REDISTRIBUTION_NOT_CLEARED", "solver_mode": "none (census)",
        "output_files": ["config.yaml", "metrics.json", "manifest.json", "stdout.log"],
    }
    (run_dir / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n")
    (run_dir / "stdout.log").write_text("\n".join(out) + "\n")
    print(f"\nRun directory: {run_dir}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
