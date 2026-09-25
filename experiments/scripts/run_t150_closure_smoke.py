#!/usr/bin/env python
"""T150 post-validation closure: path/provenance real-data smoke test
(DECISIONS.md D055; parent run T150_real_hitemp_tips_ingestion_20260924T150707Z,
DECISIONS.md D054).

NOT a new science run and NOT a retune. It re-reads the locally held
HITEMP2024/TIPS data from the post-relocation paths (raw vendor archives now
under the protected `data/raw` store) and checks that the frozen T150 result
is reproduced. Every input constant (paths, hashes, grid, conditions, the
Q values) is imported from the frozen T150 script, so the configuration
cannot drift from D054.

Pre-registered acceptance criteria:
* all five SHA-256 values match; the processed HITEMP `.par.bz2` staging
  symlink resolves to the protected raw archive; both raw archives verify
  through `data/RAW_MANIFEST.sha256`;
* (added D056, path canonicalization) every input resolves through the
  repo-relative `data/raw` / `data/processed` stores, the retired tree
  /mnt/d/venus-rt/data/processed/spectroscopy does not exist, and the
  extractor SHA-256 matches;
* the miniset has 1,961,360 records x 161 bytes, first/last nu 9700.0/9900.0;
* a full-file stream of code '1' (626) yields exactly 542,434 lines;
* TIPS 626 Q(296) == 286.093949 and Q(735) == 1342.14426 exactly;
* representative real cross sections (W = 2 cm^-1, conditions A 296 K and
  B 735 K, 1 atm pure CO2, dnu 0.002) are BITWISE equal to the frozen T150
  arrays (npz row and metrics `array_sha256`), with n_lines = 13,551.

LOCAL-ONLY DATA (REDISTRIBUTION_NOT_CLEARED): outputs are aggregates and
hashes only, written under the external `results/runs/` tree.

Usage::

    $HOME/miniforge3/envs/venus-rt/bin/python experiments/scripts/run_t150_closure_smoke.py
"""

from __future__ import annotations

import importlib.util
import json
import os
import platform
import subprocess
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

import numpy as np

REPO_ROOT = Path(__file__).resolve().parents[2]
PARENT_RUN = "T150_real_hitemp_tips_ingestion_20260924T150707Z"
SMOKE_W = 2.0
SMOKE_CONDITIONS = ("A_296K_1atm_pureCO2", "B_735K_1atm_pureCO2")
EXPECTED_626_LINES = 542_434
EXPECTED_N_LINES_W2 = 13_551
# Canonical repo-relative processed store (D056); the retired /mnt/d/venus-rt/data/processed tree is not used.
PROCESSED_BZ2_LINK = REPO_ROOT / "data/processed/spectroscopy/hitemp2024_co2/02_HITEMP2024.par.bz2"
RETIRED_PROCESSED_TREE = Path("/mnt/d/venus-rt/data/processed/spectroscopy")

_spec = importlib.util.spec_from_file_location(
    "t150", REPO_ROOT / "experiments/scripts/run_t150_real_hitemp_tips_validation.py")
t150 = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(t150)

from venus_rt.spectroscopy.hitemp_ingest import (  # noqa: E402
    cross_section_from_lines,
    iter_raw_records,
    stream_spectral_lines,
)
from venus_rt.spectroscopy.tips_loader import load_tips_partition_table  # noqa: E402


def main() -> int:
    run_id = "T150_closure_smoke_" + datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    run_dir = REPO_ROOT / "results" / "runs" / run_id
    run_dir.mkdir(parents=True, exist_ok=False)
    out: list[str] = []

    def log(msg=""):
        print(msg, flush=True)
        out.append(str(msg))

    m: dict = {"parent_run": PARENT_RUN}
    ok: dict = {}
    log(f"T150 closure smoke {run_id} (parent {PARENT_RUN})")

    # 1. hashes, symlink, manifest
    t0 = time.perf_counter()
    hashes = {str(p): t150.sha256_file(p) for p in t150.EXPECTED_SHA256}
    m["sha256"] = {str(p): {"observed": hashes[str(p)], "expected": h, "match": hashes[str(p)] == h}
                   for p, h in t150.EXPECTED_SHA256.items()}
    ok["five_hashes"] = all(v["match"] for v in m["sha256"].values())
    link_target = os.path.realpath(PROCESSED_BZ2_LINK)
    m["processed_bz2_symlink"] = {"is_symlink": PROCESSED_BZ2_LINK.is_symlink(), "resolves_to": link_target}
    ok["processed_symlink_to_protected_raw"] = (PROCESSED_BZ2_LINK.is_symlink()
                                                 and link_target == os.path.realpath(t150.HITEMP_BZ2)
                                                 and link_target.startswith("/mnt/d/venus-rt/raw-data/"))
    man = subprocess.run(["sha256sum", "--strict", "-c", "data/RAW_MANIFEST.sha256"], cwd=REPO_ROOT,
                         capture_output=True, text=True)
    m["raw_manifest_check"] = {"returncode": man.returncode, "stdout": man.stdout.strip().splitlines()}
    ok["raw_manifest"] = (man.returncode == 0
                          and all(f"{p.relative_to(REPO_ROOT)}: OK" in man.stdout for p in (t150.HITEMP_BZ2, t150.TIPS_ZIP)))
    m["hash_manifest_s"] = time.perf_counter() - t0
    paths = [str(p) for p in (*t150.EXPECTED_SHA256, t150.EXTRACTOR, PROCESSED_BZ2_LINK)]
    m["path_independence"] = {"retired_tree_exists": RETIRED_PROCESSED_TREE.exists(),
                               "any_input_under_retired_tree": any(p.startswith("/mnt/d/venus-rt/data/") for p in paths),
                               "inputs": paths}
    ok["path_independence"] = not m["path_independence"]["retired_tree_exists"] and not m["path_independence"]["any_input_under_retired_tree"]
    ext = t150.sha256_file(t150.EXTRACTOR)
    m["extractor_sha256"] = ext
    ok["extractor_hash"] = ext == "c783f13288648ffe99d03feffeef584106dc805b9e38e2f01de80c0fd3879660"
    log(f"[1] hashes {ok['five_hashes']}; symlink -> {link_target} {ok['processed_symlink_to_protected_raw']}; "
        f"manifest {ok['raw_manifest']}")

    # 2. miniset structure
    n_rec, first, last = 0, None, None
    for i, r in iter_raw_records(t150.MINISET):
        if i == 0:
            first = r
        last = r
        n_rec += 1
    size = t150.MINISET.stat().st_size
    m["miniset"] = {"records": n_rec, "size_bytes": size, "first_nu": float(first[3:15]), "last_nu": float(last[3:15]),
                    "widths": [len(first), len(last)]}
    ok["miniset"] = (n_rec == t150.EXPECTED_RECORDS and size == n_rec * 161 and m["miniset"]["widths"] == [160, 160]
                     and m["miniset"]["first_nu"] == 9700.0 and m["miniset"]["last_nu"] == 9900.0)
    log(f"[2] miniset {m['miniset']}")

    # 3. real 626 stream (full file)
    t0 = time.perf_counter()
    n626 = sum(1 for _ in stream_spectral_lines(t150.MINISET, iso_chars=[t150.ISO626], nu_min_cm_inv=0.0, nu_max_cm_inv=1e9))
    m["stream_626"] = {"lines": n626, "seconds": time.perf_counter() - t0}
    ok["stream_626"] = n626 == EXPECTED_626_LINES
    log(f"[3] 626 lines streamed: {n626}")

    # 4. TIPS 626
    pf = load_tips_partition_table(t150.TIPS_QTPY, "1")
    q = {"296": float(pf.q(296.0)), "735": float(pf.q(735.0))}
    m["tips_626"] = q
    ok["tips_626"] = q["296"] == t150.EXPECTED_Q[296.0] == 286.093949 and q["735"] == t150.EXPECTED_Q[735.0] == 1342.14426
    log(f"[4] TIPS 626 Q {q}")

    # 5. representative cross sections vs frozen T150
    parent = REPO_ROOT / "results" / "runs" / PARENT_RUN
    pm = json.loads((parent / "metrics.json").read_text())
    grid = t150.grid_milli(t150.PRIMARY_DNU_MILLI)
    iw = t150.CUTOFFS.index(SMOKE_W)
    lines = [ln for _, ln in stream_spectral_lines(t150.MINISET, iso_chars=[t150.ISO626],
                                                  nu_min_cm_inv=t150.GRID_MIN - SMOKE_W,
                                                  nu_max_cm_inv=t150.GRID_MAX + SMOKE_W)]
    m["cross_sections"] = {}
    for cname in SMOKE_CONDITIONS:
        sig, n = cross_section_from_lines(grid, lines, partition_function=pf, abundance_mode="database_native",
                                          wing_cutoff_cm_inv=SMOKE_W, **t150.CONDITIONS[cname])
        z = np.load(parent / f"sigma_{cname}.npz")
        frozen = z["sigma_cm2_per_molecule"][iw]
        prow = pm["cutoff_sensitivity"][cname][iw]
        r = {"n_lines": n, "grid_identical": bool(np.array_equal(z["nu_cm_inv"], grid)),
             "bitwise_equal_npz": bool(np.array_equal(sig, frozen)),
             "max_abs_rel_diff": float(np.max(np.abs(sig - frozen) / frozen)),
             "array_sha256": t150.arr_hash(sig), "frozen_array_sha256": prow["array_sha256"],
             "sigma_max": float(sig.max()), "frozen_sigma_max": prow["sigma_max"]}
        r["sha_match"] = r["array_sha256"] == r["frozen_array_sha256"]
        m["cross_sections"][cname] = r
        ok[f"xsec_{cname}"] = (n == EXPECTED_N_LINES_W2 == prow["n_lines"] and r["grid_identical"]
                               and r["bitwise_equal_npz"] and r["sha_match"])
        log(f"[5] {cname} W={SMOKE_W}: {json.dumps(r)}")

    m["checks"] = ok
    m["overall"] = "PASS" if all(ok.values()) else "FAIL"
    log(f"Checks: {ok}")
    log(f"Overall: {m['overall']}")

    config = {"task": "T150 post-validation closure (path/provenance smoke)", "decision": "D055", "parent_run": PARENT_RUN,
              "inputs": {k: str(getattr(t150, k)) for k in ("HITEMP_BZ2", "MINISET", "EXTRACTOR", "TIPS_ZIP", "TIPS_QTPY", "TIPS_QTMOL")},
              "processed_bz2_symlink": str(PROCESSED_BZ2_LINK), "isotopologue": "626 (HITEMP code '1')",
              "wing_cutoff_cm_inv": SMOKE_W, "conditions": {c: t150.CONDITIONS[c] for c in SMOKE_CONDITIONS},
              "grid_cm_inv": [t150.GRID_MIN, t150.GRID_MAX, t150.PRIMARY_DNU_MILLI / 1000],
              "abundance_mode": "database_native"}
    cp = run_dir / "config.yaml"
    cp.write_text(json.dumps(config, indent=2) + "\n")
    (run_dir / "metrics.json").write_text(json.dumps(m, indent=2, default=str) + "\n")
    lock = REPO_ROOT / "conda-linux-64.lock"
    manifest = {
        "run_id": run_id, "date_utc": datetime.now(timezone.utc).isoformat(),
        "git_commit": t150.git("rev-parse", "HEAD"), "git_dirty": bool(t150.git("status", "--porcelain")),
        "git_dirty_note": "T150 closure edits (docs, manifest, path constants, this script) uncommitted at run time; committed after.",
        "code_version": f"venus_rt {t150.venus_rt.__version__}", "python_version": sys.version, "numpy_version": np.__version__,
        "environment_lock_hash": "sha256:" + t150.sha256_file(lock) if lock.exists() else None,
        "dataset_product_ids": ["HITEMP2024 CO2 02_HITEMP2024.par.bz2 (extract 9700-9900 cm^-1)",
                                "TIPS_2026_v1p0_py.zip (2.QTpy, molecular_data.QTmol)"],
        "raw_data_checksums": hashes, "data_redistribution_status": "LOCAL_DATA_AVAILABLE / REDISTRIBUTION_NOT_CLEARED",
        "configuration_hash": "sha256:" + t150.sha256_file(cp), "atmospheric_profile": None,
        "spectroscopy_version": "HITEMP2024 CO2 (626 only) + TIPS 2026 v1p0 Python package (626)", "cloud_model": None,
        "wavelength_grid": "9803.5-9804.5 cm^-1, dnu 0.002", "vertical_layers": None, "angular_streams": None,
        "convergence_tolerance": "bitwise equality with parent run", "random_seed": None,
        "machine_platform": platform.platform(), "solver_mode": "independent_line_voigt_reference",
        "output_files": ["config.yaml", "metrics.json", "manifest.json", "stdout.log"],
    }
    (run_dir / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n")
    (run_dir / "stdout.log").write_text("\n".join(out) + "\n")
    print(f"\nRun directory: {run_dir}")
    return 0 if m["overall"] == "PASS" else 1


if __name__ == "__main__":
    raise SystemExit(main())
