#!/usr/bin/env python
"""T160 full-window (8000-10500 cm^-1) architecture study (DECISIONS.md D057,
SPECTROSCOPY_SPEC.md §18.5). DESIGN ONLY: no spectrum is computed.

Inputs are two recorded T160 artifacts: the validation run (measured kernel
timings) and the full-window line census (measured line counts and raw
decompression throughput). Every number in the output is labelled MEASURED
(copied from those artifacts) or EXTRAPOLATED (computed here from stated
assumptions).

Usage::

    python experiments/scripts/run_t160_architecture_study.py <T160 run id> <census run id>
"""

from __future__ import annotations

import hashlib
import json
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
RUNS = REPO_ROOT / "results" / "runs"
FULL_MIN, FULL_MAX = 8000.0, 10500.0
DNU = 0.002
RECORD_BYTES_TEXT = 161  # 160 chars + newline (measured: miniset size / records)
# Parsed binary line record (option B/C): nu0, S_ref, E'', gamma_air, gamma_self, n_air as float64 + iso code int8
# (+ record index int64 for provenance/ordering): 6*8 + 1 + 8 = 57 bytes.
RECORD_BYTES_BINARY = 57
ILLUSTRATIVE_CONDITIONS = (1, 10, 100)  # (T, p) states; illustrative multipliers only, NOT a Venus layer count


def main(t160_id: str, census_id: str) -> int:
    t = json.loads((RUNS / t160_id / "metrics.json").read_text())
    c = json.loads((RUNS / census_id / "metrics.json").read_text())
    pm = t["performance_model"]
    tim = t["timing"]
    measured = {
        "kernel_a_seconds_per_line": pm["a_seconds_per_line"], "kernel_b_seconds_per_eval": pm["b_seconds_per_eval"],
        "kernel_fit_max_rel_residual": pm["fit_max_rel_residual"],
        "line_state_seconds_per_line": [u * 1e-6 for u in pm["line_state_us_per_line"]],
        "miniset_records": 1_961_360, "miniset_bytes": 1_961_360 * RECORD_BYTES_TEXT,
        "miniset_raw_read_s": tim["miniset_raw_read_s"], "miniset_full_parse_s": tim["miniset_full_parse_audit_s"],
        "miniset_select_stream_s": tim["select_W20_superset_stream_s"],
        "raw_bz2_scan_records_per_s": c["records_per_second"], "raw_bz2_records_read_to_stop": c["records_read"],
        "raw_bz2_scan_s": c["scan_seconds"], "raw_hash_s": c["hash_seconds"],
        "full_window_lines": {"W0_8000_10500": c["lines_8000_10500"], "W10_7990_10510": c["lines_7990_10510_W10"],
                              "W20_7980_10520": c["lines_7980_10520_W20"]},
        "per_isotopologue_7980_10520": c["per_isotopologue_in_interval"],
        "t160_window_lines": t["selection"]["total_selected"], "t160_peak_rss_MiB": tim["peak_rss_MiB"],
        "t160_total_runtime_s": tim["total_runtime_s"],
    }
    parse_s_per_rec = measured["miniset_full_parse_s"] / measured["miniset_records"]
    read_B_per_s = measured["miniset_bytes"] / measured["miniset_raw_read_s"]
    c_state = max(measured["line_state_seconds_per_line"])
    a, b = measured["kernel_a_seconds_per_line"], measured["kernel_b_seconds_per_eval"]
    G = int(round((FULL_MAX - FULL_MIN) / DNU)) + 1
    est = {}
    for W, key in ((10.0, "W10_7990_10510"), (20.0, "W20_7980_10520")):
        N = measured["full_window_lines"][key]
        evals_per_line = 2.0 * W / DNU + 1.0  # interior line; edge lines touch fewer points (upper bound)
        per_cond = N * (c_state + a + evals_per_line * b)
        est[f"W{W:g}"] = {
            "N_lines": N, "grid_points": G, "evals_per_line_upper": evals_per_line, "N_evals_upper": N * evals_per_line,
            "compute_seconds_per_condition": per_cond, "compute_hours_per_condition": per_cond / 3600,
            "of_which_line_state_s": N * c_state, "of_which_per_line_overhead_s": N * a, "of_which_voigt_evals_s": N * evals_per_line * b,
            "output_spectrum_MiB": G * 8 / 2**20,
            "illustrative_hours_for_conditions": {str(k): k * per_cond / 3600 for k in ILLUSTRATIVE_CONDITIONS},
        }
    N20 = measured["full_window_lines"]["W20_7980_10520"]
    parse_full = N20 * parse_s_per_rec
    text_bytes = N20 * RECORD_BYTES_TEXT
    bin_bytes = N20 * RECORD_BYTES_BINARY
    options = {
        "A_repeated_text_streaming": {
            "description": "extract a 7980-10520 text .par once (official extractor), re-parse it with the frozen T130 parser for every condition",
            "disk_bytes": text_bytes, "memory_bytes": "O(lines in current window) if streamed; all selected SpectralLine objects if held (T160: ~0.6 kB/line)",
            "per_condition_io_parse_s": parse_full + text_bytes / read_B_per_s,
            "reproducibility": "high (frozen parser, hashed extract)", "complexity": "lowest (exists: T150/T160 path)",
            "licensing": "local derived vendor text; never committed", "venus_layers": "poor: parse cost repeated per (T,p) layer"},
        "B_one_time_parsed_binary": {
            "description": "parse once into a columnar binary (e.g. .npy per field + record index), hash it, load per run",
            "disk_bytes": bin_bytes, "memory_bytes": bin_bytes,
            "per_condition_io_parse_s": bin_bytes / read_B_per_s, "one_time_build_s": parse_full,
            "reproducibility": "high if built by the frozen parser and validated bitwise against text streaming",
            "complexity": "low", "licensing": "derived vendor product; local-only in data/processed, never committed",
            "venus_layers": "good for I/O; whole window in RAM"},
        "C_sorted_block_cache": {
            "description": "B, but line-centre sorted and split into fixed nu blocks (e.g. 1 cm^-1) with a hashed index; load only blocks within [tile - W, tile + W]",
            "disk_bytes": bin_bytes, "memory_bytes": "O(lines in tile + 2W): e.g. a 10 cm^-1 tile at W=20 holds ~50 cm^-1 of lines",
            "per_condition_io_parse_s": bin_bytes / read_B_per_s, "one_time_build_s": parse_full,
            "reproducibility": "high: deterministic block order = file order within block; index/blocks checksummed",
            "complexity": "moderate", "licensing": "as B (local-only derived product)",
            "venus_layers": "best: blocks reused across all (T,p) layers; bounded memory; natural unit for later vectorized per-block line-state evaluation"},
        "D_window_streaming_deterministic": {
            "description": "process output tiles sequentially, streaming the source for [tile - W, tile + W] each time; accumulate lines in file order",
            "disk_bytes": "as the underlying source (A text or B/C binary)", "memory_bytes": "O(lines in tile + 2W)",
            "per_condition_io_parse_s": "(1 + 2W/tile) x source read; with a text source also x parse",
            "reproducibility": "high (tile boundaries frozen; per-point sums identical to one pass because each grid point belongs to one tile)",
            "complexity": "low-moderate", "licensing": "as source",
            "venus_layers": "good memory bound; re-reads per tile unless backed by C"},
    }
    compute_share = {W: est[W]["compute_seconds_per_condition"] for W in est}
    io_share = {k: v["per_condition_io_parse_s"] for k, v in options.items() if isinstance(v["per_condition_io_parse_s"], float)}
    recommendation = {
        "recommended": "C_sorted_block_cache",
        "reasons": [
            "MEASURED: per-condition cost is dominated by line-state evaluation and Voigt evaluation, not storage "
            f"(extrapolated compute {est['W10']['compute_hours_per_condition']:.1f} h at W=10 vs text re-parse "
            f"{options['A_repeated_text_streaming']['per_condition_io_parse_s'] / 3600:.2f} h per condition). "
            "Storage should therefore be chosen for bounded memory, reuse across (T,p) layers and determinism, which C gives.",
            "MEASURED: 3 GB machine RAM and ~0.6 kB per in-memory SpectralLine/LineState pair in T160; holding all full-window "
            "lines as Python objects (option A held / B) is not viable, while C bounds memory to one tile.",
            "C keeps the frozen parser as the only parser (one-time build) and admits a bitwise cross-check against the validated "
            "text-streaming path (T150/T160), preserving the reference solver.",
            "Its per-block columnar arrays are the natural unit for any LATER vectorized evaluation, which must itself be "
            "benchmarked against the frozen reference (CLAUDE.md §4); nothing is accelerated in T160.",
        ],
        "not_recommended_now": "GPU/Numba/multiprocessing (explicitly out of scope); lookup tables / correlated-k (CLAUDE.md §4)",
    }
    run_id = "T160_architecture_study_" + datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    d = RUNS / run_id
    d.mkdir(parents=True, exist_ok=False)
    out = {"label": "DESIGN ONLY — no full-window spectrum computed", "parents": [t160_id, census_id],
           "MEASURED": measured,
           "EXTRAPOLATED": {"assumptions": [
               "compute per condition = N_lines x (line_state + a) + N_evals x b, with a, b from the least-squares fit of the T160 accumulations "
               "(fit residual reported) and line_state = max of the two measured conditions",
               "N_evals upper bound = N_lines x (2W/dnu + 1): interior lines only; edge lines touch fewer points",
               "dnu = 0.002 cm^-1 kept for the full window (1,250,001 points); Voigt cost per eval assumed independent of pressure/temperature "
               "(NOT verified for 90-bar widths: wofz cost depends on |z|)",
               "single-threaded, same machine, same kernel; disk throughput = measured miniset text read rate on this DrvFs mount",
               "illustrative condition counts (1/10/100) are multipliers only; no Venus layer count is implied",
               "linear scaling in N_lines and N_evals is ASSUMED from the T160 fit; line density outside 9780-9840 is MEASURED by the census"],
               "per_cutoff": est, "compute_seconds_per_condition": compute_share, "io_parse_seconds_per_condition": io_share},
           "options": options, "recommendation_for_T170": recommendation}
    (d / "architecture_analysis.json").write_text(json.dumps(out, indent=2) + "\n")
    git = lambda *x: subprocess.run(["git", *x], cwd=REPO_ROOT, capture_output=True, text=True).stdout.strip()  # noqa: E731
    cfg = {"task": "T160 architecture study", "decision": "D057", "parents": [t160_id, census_id], "dnu": DNU,
           "full_window": [FULL_MIN, FULL_MAX], "record_bytes_binary": RECORD_BYTES_BINARY}
    (d / "config.yaml").write_text(json.dumps(cfg, indent=2) + "\n")
    (d / "metrics.json").write_text(json.dumps({"recommended": recommendation["recommended"], "per_cutoff": est}, indent=2) + "\n")
    man = {"run_id": run_id, "date_utc": datetime.now(timezone.utc).isoformat(), "git_commit": git("rev-parse", "HEAD"),
           "git_dirty": bool(git("status", "--porcelain")), "python_version": sys.version, "solver_mode": "none (design study)",
           "parents": [t160_id, census_id],
           "configuration_hash": "sha256:" + hashlib.sha256((d / "config.yaml").read_bytes()).hexdigest(),
           "output_files": ["architecture_analysis.json", "config.yaml", "metrics.json", "manifest.json", "stdout.log"]}
    (d / "manifest.json").write_text(json.dumps(man, indent=2) + "\n")
    summary = json.dumps({"per_cutoff": est, "io": io_share, "recommended": recommendation["recommended"]}, indent=2)
    (d / "stdout.log").write_text(summary + "\n")
    print(summary)
    print(f"\nRun directory: {d}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1], sys.argv[2]))
