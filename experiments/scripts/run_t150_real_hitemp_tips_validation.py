#!/usr/bin/env python
"""T150 validation run: REAL HITEMP2024 CO2 + REAL TIPS CO2-626 ingestion
and first real CO2-626 cross sections (TASK_QUEUE.md T150, DECISIONS.md
D054, SPECTROSCOPY_SPEC.md §17).

LOCAL-ONLY DATA. HITEMP/TIPS redistribution is NOT cleared. This script
reads the vendor files from their external local paths and writes only
derived arrays/aggregates into the untracked `results/runs/` tree. It
never copies a transition record into the repository, and its logs hold
record INDICES and agreement statistics, not record content.

Pre-registered acceptance criteria (fixed before the first real run):
* every SHA-256, the record count (1,961,360), width (160) and first /
  last line centre (9700.0 / 9900.0) match the frozen values, else BLOCKED;
* no vendor file tracked or staged by git;
* raw-substring parser oracle: exact equality of every numeric field;
* TIPS 626: 5000 nodes, T = 1..5000 K, spacing exactly 1 K, finite,
  positive, strictly increasing; Q(1), Q(296), Q(735), Q(5000) equal to
  the frozen values exactly; Q(735.5) vs manual interpolation rel <= 1e-15;
* S(296 K) = S_ref: rel <= 1e-15 on every sampled real line;
* real-line oracles (T140 tolerances): S(T) rel <= 1e-14·(1+|a|+|ln r|);
  sigma_G, gamma_L, n rel <= 1e-14; Voigt vs convolution rel <= 1e-9;
  Doppler-only vs Gaussian rel <= 1e-13; cross section rel <= 1e-9;
* streamed selection for W = 2 identical to the in-memory subset;
* chunk-size invariance and fresh-state rerun: bitwise equal;
* superposition (streaming path vs per-line T140 sum): rel <= 1e-14 of max;
* alpha cm-route vs m-route and tau cm vs m: rel <= 1e-15;
* T100 bridge: shapes, finite, tau >= 0; isothermal black-boundary
  invariance rel <= 1e-14; one-layer exact recurrence rel <= 1e-15.
Correction after the first run (T150_real_hitemp_tips_ingestion_20260924T145457Z, FAIL,
kept): the Voigt/Gaussian oracles are evaluated at the offset the kernel
actually sees, fl(nu0 + x) - nu0, instead of the nominal x. Tolerances unchanged
(DECISIONS.md D054, IMPLEMENTATION_ERROR in the script's comparison).
Wing-cutoff and grid sensitivities are REPORTED, not gated: there is no
physical Venus cutoff (label: computational Voigt cutoff sensitivity).

Usage::

    $HOME/miniforge3/envs/venus-rt/bin/python experiments/scripts/run_t150_real_hitemp_tips_validation.py
"""

from __future__ import annotations

import hashlib
import heapq
import json
import math
import platform
import resource
import subprocess
import sys
import time
from datetime import datetime, timezone
from decimal import Decimal
from pathlib import Path

import numpy as np
import scipy
from scipy.interpolate import CubicSpline

REPO_ROOT = Path(__file__).resolve().parents[2]

import venus_rt  # noqa: E402
from venus_rt.rt.thermal.absorption_only import thermal_absorption_upward  # noqa: E402
from venus_rt.rt.thermal.planck import planck_wavenumber_cm_inv  # noqa: E402
from venus_rt.spectroscopy.absorption import (  # noqa: E402
    PRESSURE_SHIFT_POLICY,
    absorption_coefficient_cm_inv,
    line_cross_section,
    line_state,
    optical_depth_from_alpha_cm_inv,
    optical_depth_from_alpha_m_inv,
    spectral_line_from_par_record,
)
from venus_rt.spectroscopy.co2_isotopologues import CO2_ISOTOPOLOGUES, isotopologue_by_afgl  # noqa: E402
from venus_rt.spectroscopy.hitemp_ingest import (  # noqa: E402
    audit_par_file,
    cross_section_from_lines,
    iter_raw_records,
    stream_spectral_lines,
)
from venus_rt.spectroscopy.hitran_par import parse_par_record  # noqa: E402
from venus_rt.spectroscopy.line_intensity import line_intensity_ratio  # noqa: E402
from venus_rt.spectroscopy.tips_loader import (  # noqa: E402
    TIPS_ALLOWED_PICKLE_GLOBALS,
    load_tips_molecule_metadata,
    restricted_tips_unpickle,
    tips_partition_table_from_mapping,
)
from venus_rt.spectroscopy.units import (  # noqa: E402
    HITRAN_REFERENCE_TEMPERATURE_K,
    absorption_coefficient_cm_inv_to_m_inv,
    cross_section_cm2_to_m2,
    ideal_gas_number_density_per_cm3,
    wavelength_um_to_wavenumber_cm_inv,
)
from venus_rt.validation.spectroscopy_oracle import (  # noqa: E402
    oracle_doppler_sigma_cm_inv,
    oracle_gaussian,
    oracle_linear_interpolation,
    oracle_line_intensity_ratio,
    oracle_lorentz_hwhm_cm_inv,
    oracle_number_density_per_cm3,
    oracle_voigt_convolution,
)
from venus_rt.physics.constants import BOLTZMANN_CONSTANT_J_PER_K  # noqa: E402

# ---------------------------------------------------------------- frozen inputs
# Raw vendor archives: protected `data/raw` store (symlink -> /mnt/d/venus-rt/raw-data),
# covered by data/RAW_MANIFEST.sha256. Path-only correction after the human-reviewed
# relocation (DECISIONS.md D055); the original run read the same bytes (same SHA-256)
# from the obsolete, now-deleted /mnt/d/venus-rt/data/raw/... copies.
# Processed extracts: canonical `data/processed` store (symlink -> /mnt/d/venus-rt/processed-data;
# path-only migration, DECISIONS.md D056; the retired /mnt/d/venus-rt/data/processed/... tree held
# byte-identical files and was deleted). No fallback to the retired path.
RAW = REPO_ROOT / "data" / "raw"
PROC = REPO_ROOT / "data" / "processed"
HITEMP_BZ2 = RAW / "spectroscopy/hitemp2024_co2/02_HITEMP2024.par.bz2"
MINISET = PROC / "spectroscopy/hitemp2024_co2/02_HITEMP2024_9700.0-9900.0.par"
EXTRACTOR = PROC / "spectroscopy/hitemp2024_co2/hitemp_bz2_extract.py"
TIPS_ZIP = RAW / "spectroscopy/tips2025/TIPS_2026_v1p0_py.zip"
TIPS_QTPY = PROC / "spectroscopy/tips2025/2.QTpy"
TIPS_QTMOL = PROC / "spectroscopy/tips2025/molecular_data.QTmol"
EXPECTED_SHA256 = {
    HITEMP_BZ2: "10dc7564782d9fdd59ec44e442bd009b314751bb5915923edcb12a5712ed6473",
    MINISET: "905666f68e630039270aa65875a180594c729f8c333242ab622fd07d8cf510c6",
    TIPS_ZIP: "44e8d955e4cdb3006783fb0718fb14cba70cee2c19114e8fa4543c27e54b4962",
    TIPS_QTPY: "5c40c1cafad8117a66e597d3e4aac2feec6916ae7b816157e9465210d179b19f",
    TIPS_QTMOL: "27a7248563263ae4d6660cea80d1b59995de486966780cb4634dbd43b52fc41c",
}
EXPECTED_RECORDS = 1_961_360
EXPECTED_Q = {1.0: 1.17230257, 296.0: 286.093949, 735.0: 1342.14426, 5000.0: 887490.742}

ATM = 101325.0
GRID_MIN, GRID_MAX = 9803.5, 9804.5
NU_102 = float(wavelength_um_to_wavenumber_cm_inv(1.02))  # 9803.921568... cm^-1, metadata point
CUTOFFS = (0.5, 1.0, 2.0, 5.0, 10.0)
W_MAX = max(CUTOFFS)
W_DIAG = 2.0
PRIMARY_DNU_MILLI = 2  # 0.002 cm^-1
CONDITIONS = {
    "A_296K_1atm_pureCO2": dict(temperature_k=296.0, p_total_pa=ATM, p_co2_pa=ATM),
    "B_735K_1atm_pureCO2": dict(temperature_k=735.0, p_total_pa=ATM, p_co2_pa=ATM),
    "C_735K_doppler_only": dict(temperature_k=735.0, p_total_pa=0.0, p_co2_pa=0.0),
}
ISO626 = "1"


def grid_milli(dnu_milli: int) -> np.ndarray:
    """Inclusive grid 9803.5..9804.5 built from exact integers (thousandths
    of cm^-1), so nested grids share bit-identical common nodes."""
    n = (GRID_MAX - GRID_MIN) * 1000 / dnu_milli
    assert n == int(n)
    return (9803500 + dnu_milli * np.arange(int(n) + 1)) / 1000.0


def git(*args):
    try:
        return subprocess.check_output(["git", *args], cwd=REPO_ROOT, text=True).strip()
    except Exception:
        return None


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for block in iter(lambda: fh.read(1 << 24), b""):
            h.update(block)
    return h.hexdigest()


def arr_hash(a: np.ndarray) -> str:
    return hashlib.sha256(np.ascontiguousarray(a, dtype=np.float64).tobytes()).hexdigest()


def rel(a, b) -> float:
    a, b = float(a), float(b)
    return abs(a - b) / abs(b) if b != 0.0 else abs(a - b)


def independent_substring_parse(r: str) -> dict:
    """Ingestion oracle: HITRAN 160-character columns typed here directly
    (0-based Python slices), independent of `hitran_par.HITRAN_160_FIELDS`."""
    return {
        "molecule_id": int(r[0:2]), "iso_char": r[2], "nu": float(r[3:15]), "S_ref": float(r[15:25]),
        "A": float(r[25:35]), "gamma_air": float(r[35:40]), "gamma_self": float(r[40:45]),
        "E_lower": float(r[45:55]), "n_air": float(r[55:59]), "delta_air": float(r[59:67]),
        "g_upper": float(r[146:153]), "g_lower": float(r[153:160]),
    }


def main() -> int:
    run_id = "T150_real_hitemp_tips_ingestion_" + datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    run_dir = REPO_ROOT / "results" / "runs" / run_id
    run_dir.mkdir(parents=True, exist_ok=False)
    out_lines: list[str] = []

    def log(msg=""):
        print(msg, flush=True)
        out_lines.append(str(msg))

    m: dict = {}
    ok: dict = {}
    timing: dict = {}
    log(f"T150 validation run {run_id}")

    # ------------------------------------------------------ 1. data verification
    t0 = time.perf_counter()
    hashes = {str(p): sha256_file(p) for p in EXPECTED_SHA256}
    timing["hash_verification_s"] = time.perf_counter() - t0
    hash_ok = {str(p): hashes[str(p)] == h for p, h in EXPECTED_SHA256.items()}
    m["sha256"] = {"observed": hashes, "match": hash_ok, "extractor_hitemp_bz2_extract_py": sha256_file(EXTRACTOR)}
    size = MINISET.stat().st_size
    first = last = None
    n_rec = 0
    for i, r in iter_raw_records(MINISET):
        if i == 0:
            first = r
        last = r
        n_rec += 1
    struct = {
        "records": n_rec, "file_size_bytes": size, "size_equals_records_x_161": size == n_rec * 161,
        "first_width": len(first), "last_width": len(last),
        "first_nu": float(first[3:15]), "last_nu": float(last[3:15]),
    }
    m["miniset_structure"] = struct
    ok["data_verification"] = (all(hash_ok.values()) and n_rec == EXPECTED_RECORDS and struct["first_width"] == 160
                               and struct["last_width"] == 160 and struct["first_nu"] == 9700.0 and struct["last_nu"] == 9900.0
                               and struct["size_equals_records_x_161"])
    log(f"[1] hashes {hash_ok}; structure {struct}")
    if not ok["data_verification"]:
        log("BLOCKED: local dataset verification failed; no science performed.")
        (run_dir / "stdout.log").write_text("\n".join(out_lines) + "\n")
        (run_dir / "metrics.json").write_text(json.dumps(m, indent=2, default=str) + "\n")
        return 2

    # ------------------------------------------------------ 2. data governance
    tracked = git("ls-files") or ""
    bad_ext = (".par", ".bz2", ".QTpy", ".QTmol", ".zip")
    tracked_vendor = [f for f in tracked.splitlines() if f.endswith(bad_ext) and "fixtures/synthetic_co2_hitran160.par" not in f]
    staged = (git("diff", "--cached", "--name-only") or "").splitlines()
    staged_vendor = [f for f in staged if f.endswith(bad_ext)]
    outside_repo = all(not str(p.resolve()).startswith(str(REPO_ROOT.resolve())) for p in EXPECTED_SHA256)
    m["governance"] = {"tracked_vendor_files": tracked_vendor, "staged_vendor_files": staged_vendor,
                       "vendor_files_outside_repository_tree": outside_repo,
                       "status": "LOCAL_DATA_AVAILABLE / REDISTRIBUTION_NOT_CLEARED"}
    ok["governance"] = not tracked_vendor and not staged_vendor and outside_repo
    log(f"[2] governance {m['governance']}")

    # ------------------------------------------------------ 3. full structural audit
    t0 = time.perf_counter()
    audit = audit_par_file(MINISET)
    timing["full_audit_scan_s"] = time.perf_counter() - t0
    m["hitemp_audit"] = audit
    ok["audit_no_anomalies"] = (audit["total_records"] == EXPECTED_RECORDS and all(v == 0 for v in audit["anomaly_counts"].values())
                                and audit["nu_nondecreasing"])
    log(f"[3] audit: records {audit['total_records']}, molecules {audit['molecule_ids']}, isos {audit['isotopologue_chars']}, "
        f"anomalies {audit['anomaly_counts']}, nondecreasing {audit['nu_nondecreasing']}, {timing['full_audit_scan_s']:.1f} s")

    # ------------------------------------------------------ 4. isotopologue inventory
    tips_meta = load_tips_molecule_metadata(TIPS_QTMOL, "CO2")
    t130_chars = {iso.par_char: iso for iso in CO2_ISOTOPOLOGUES}
    observed = audit["isotopologue_chars"]
    inv = {
        "hitemp_codes_observed": sorted(observed),
        "hitemp_code_count": len(observed),
        "codes_not_in_T130_table": sorted(set(observed) - set(t130_chars)),
        "T130_codes_absent_from_miniset": sorted(set(t130_chars) - set(observed)),
        "tips_isotopologue_entries": len(tips_meta.isotopologues),
        "tips_key_to_tag": {k: v.tag for k, v in tips_meta.isotopologues.items()},
        "tips_tags_without_hitemp_code": sorted({v.tag for v in tips_meta.isotopologues.values()} - {i.afgl_code for i in CO2_ISOTOPOLOGUES}),
        "tips_key_equals_T130_local_id_for_same_tag": all(
            tips_meta.isotopologues[str(i.local_id)].tag == i.afgl_code for i in CO2_ISOTOPOLOGUES),
    }
    # diagnostic only: strongest-line intensity per code divided by the
    # T130-mapped terrestrial abundance -- consistency, NOT an authoritative mapping
    inv["diagnostic_max_S_ref_over_I_a"] = {
        c: {"mapped_afgl": t130_chars[c].afgl_code, "max_S_ref": audit["per_isotopologue"][c]["max"]["S_ref"],
            "I_a": t130_chars[c].terrestrial_abundance,
            "ratio": audit["per_isotopologue"][c]["max"]["S_ref"] / t130_chars[c].terrestrial_abundance}
        for c in sorted(observed) if c in t130_chars}
    inv["0_A_B_mapping_status"] = ("codes 0/A/B OBSERVED; mapping 0->10(838), A->11(837), B->12(737) remains the T130 "
                                   "secondary-source (RFM) mapping, consistent with the abundance-ordering diagnostic but "
                                   "NOT authoritatively confirmed by local metadata (EVIDENCE REQUIRED). Not used by T150.")
    m["isotopologue_inventory"] = inv
    ok["isotopologue_inventory"] = (inv["hitemp_code_count"] == 12 and not inv["codes_not_in_T130_table"]
                                    and inv["tips_isotopologue_entries"] == 13 and inv["tips_tags_without_hitemp_code"] == ["646"]
                                    and inv["tips_key_equals_T130_local_id_for_same_tag"])
    log(f"[4] inventory: {json.dumps({k: v for k, v in inv.items() if k != 'diagnostic_max_S_ref_over_I_a'})}")
    m["iso626_audit"] = audit["per_isotopologue"][ISO626]
    log(f"[4] 626 audit: {json.dumps(m['iso626_audit'])}")

    # ------------------------------------------------------ 5. TIPS audit + safe loader
    tips_root = restricted_tips_unpickle(TIPS_QTPY.read_bytes())
    key626 = tips_meta.key_for_tag("626")
    pf = tips_partition_table_from_mapping(tips_root, key626)
    T, Q = pf.temperature_grid_k, pf.q_values
    tips = {
        "allowed_pickle_globals": sorted(".".join(g) for g in TIPS_ALLOWED_PICKLE_GLOBALS),
        "co2_mol_id": tips_meta.mol_id, "key_626": key626, "tag": tips_meta.isotopologues[key626].tag,
        "Tmax_meta": tips_meta.isotopologues[key626].t_max_k,
        "n_points": int(T.size), "T_min": float(T[0]), "T_max": float(T[-1]),
        "spacing_exactly_1K": bool(np.all(np.diff(T) == 1.0)),
        "all_finite": bool(np.all(np.isfinite(Q))), "all_positive": bool(np.all(Q > 0)),
        "Q_strictly_increasing": bool(np.all(np.diff(Q) > 0)),
        "Q_nodes": {str(k): float(pf.q(k)) for k in EXPECTED_Q},
        "all_13_tables_load": {k: [float(v.temperature_grid_k[0]), float(v.temperature_grid_k[-1]), int(v.temperature_grid_k.size)]
                               for k, v in ((k, tips_partition_table_from_mapping(tips_root, k)) for k in tips_meta.isotopologues)},
    }
    tips["Tmax_meta_matches_all_tables"] = all(tips["all_13_tables_load"][k][1] == tips_meta.isotopologues[k].t_max_k
                                               for k in tips_meta.isotopologues)
    q7355 = float(pf.q(735.5))
    manual = oracle_linear_interpolation([735.0, 736.0], [float(Q[734]), float(Q[735])], 735.5)
    tips["Q_735p5"] = q7355
    tips["Q_735p5_rel_err_vs_manual"] = float(abs((Decimal(q7355) - manual) / manual))
    try:
        pf.q(5000.5)
        tips["extrapolation_rejected"] = False
    except ValueError:
        tips["extrapolation_rejected"] = True
    # interpolation sensitivity on the real 1 K grid: linear vs natural cubic spline at midpoints (diagnostic)
    cs = CubicSpline(T, Q)
    mids = np.arange(100.5, 3000.5, 1.0)
    lin_err = np.abs(pf.q(mids) / cs(mids) - 1.0)
    tips["linear_vs_cubic_midpoint_max_rel_100_3000K"] = float(lin_err.max())
    tips["linear_vs_cubic_midpoint_at_735p5"] = float(abs(q7355 / cs(735.5) - 1.0))
    m["tips_626"] = tips
    ok["tips_audit"] = (tips["co2_mol_id"] == 2 and key626 == "1" and tips["Tmax_meta"] == 5000.0 and tips["n_points"] == 5000
                        and tips["T_min"] == 1.0 and tips["T_max"] == 5000.0 and tips["spacing_exactly_1K"] and tips["all_finite"]
                        and tips["all_positive"] and tips["Q_strictly_increasing"]
                        and all(tips["Q_nodes"][str(k)] == v for k, v in EXPECTED_Q.items())
                        and tips["Q_735p5_rel_err_vs_manual"] <= 1e-15 and tips["extrapolation_rejected"])
    log(f"[5] TIPS 626: {json.dumps({k: v for k, v in tips.items() if k != 'all_13_tables_load'})}")

    # ------------------------------------------------------ 6. 626 streaming selection (widest window) + strongest lines
    t0 = time.perf_counter()
    sel_idx, sel_lines = [], []
    strongest: list = []  # heap of (S_ref, idx) over ALL 626 lines in the miniset
    for i, ln in stream_spectral_lines(MINISET, iso_chars=[ISO626], nu_min_cm_inv=0.0, nu_max_cm_inv=1e9):
        item = (ln.s_ref, i)
        if len(strongest) < 5:
            heapq.heappush(strongest, item)
        elif item > strongest[0]:
            heapq.heapreplace(strongest, item)
        if GRID_MIN - W_MAX <= ln.nu0_cm_inv <= GRID_MAX + W_MAX:
            sel_idx.append(i)
            sel_lines.append(ln)
    timing["stream_626_full_scan_s"] = time.perf_counter() - t0
    strongest_idx = [i for _, i in sorted(strongest, reverse=True)]
    log(f"[6] 626 lines within [{GRID_MIN - W_MAX}, {GRID_MAX + W_MAX}]: {len(sel_lines)} ({timing['stream_626_full_scan_s']:.1f} s)")
    # direct streaming selection for W_DIAG must equal the in-memory subset
    t0 = time.perf_counter()
    direct = [i for i, _ in stream_spectral_lines(MINISET, iso_chars=[ISO626], nu_min_cm_inv=GRID_MIN - W_DIAG,
                                                  nu_max_cm_inv=GRID_MAX + W_DIAG)]
    timing["stream_626_window_scan_s"] = time.perf_counter() - t0
    subset = [i for i, ln in zip(sel_idx, sel_lines) if GRID_MIN - W_DIAG <= ln.nu0_cm_inv <= GRID_MAX + W_DIAG]
    ok["selection_nesting"] = direct == subset
    m["selection"] = {"widest_W": W_MAX, "n_lines_widest": len(sel_lines), "direct_W2_equals_subset": direct == subset,
                      "n_direct_W2": len(direct), "strongest_626_record_indices": strongest_idx}

    # ------------------------------------------------------ 7. raw-substring parser oracle
    win_mid = sel_idx[len(sel_idx) // 2]
    oracle_idx = sorted({0, 1, 1000, 123_456, 980_680, 1_500_000, EXPECTED_RECORDS - 2, EXPECTED_RECORDS - 1,
                         sel_idx[0], win_mid, sel_idx[-1], *strongest_idx})
    raw = {}
    want = set(oracle_idx)
    for i, r in iter_raw_records(MINISET):
        if i in want:
            raw[i] = r
            if len(raw) == len(want):
                break
    n_fields = 0
    mismatches = 0
    for i in oracle_idx:
        ind = independent_substring_parse(raw[i])
        prod = parse_par_record(raw[i])
        for k, v in ind.items():
            n_fields += 1
            mismatches += getattr(prod, k) != v
    m["parser_oracle"] = {"n_records": len(oracle_idx), "record_indices": oracle_idx, "n_fields_compared": n_fields,
                          "mismatches": mismatches}
    ok["parser_oracle"] = mismatches == 0
    log(f"[7] raw-substring parser oracle: {len(oracle_idx)} records, {n_fields} fields, {mismatches} mismatches")

    # ------------------------------------------------------ 8. S(296) = S_ref on real lines
    sample = sel_lines[:: max(1, len(sel_lines) // 200)] + [spectral_line_from_par_record(parse_par_record(raw[i])) for i in strongest_idx]
    q_ref = float(pf.q(HITRAN_REFERENCE_TEMPERATURE_K))
    worst = 0.0
    for ln in sample:
        st = line_state(ln, temperature_k=296.0, p_total_pa=ATM, p_co2_pa=ATM, partition_function=pf, abundance_mode="database_native")
        worst = max(worst, rel(st.s_t, ln.s_ref))
    m["S_at_Tref"] = {"n_lines": len(sample), "max_rel_S296_minus_Sref": worst}
    ok["S_at_Tref"] = worst <= 1e-15
    log(f"[8] S(296 K) = S_ref: {len(sample)} real lines, max rel {worst:.3g}")

    # ------------------------------------------------------ 9. real-line independent oracles
    c2_lines = [spectral_line_from_par_record(parse_par_record(raw[i])) for i in strongest_idx]
    c2_lines += [sel_lines[0], sel_lines[len(sel_lines) // 2], sel_lines[-1], max(sel_lines, key=lambda x: x.e_lower_cm_inv)]
    from venus_rt.spectroscopy.units import SECOND_RADIATION_CONSTANT_CM_K as C2
    orc = {"S_rel_over_cond": 0.0, "S_rel": 0.0, "sigma_G_rel": 0.0, "gamma_L_rel": 0.0, "voigt_rel": 0.0,
           "cross_section_rel": 0.0, "doppler_only_gaussian_rel": 0.0, "n_voigt_points": 0,
           "voigt_rel_nominal_offset_diagnostic": 0.0, "doppler_only_gaussian_rel_nominal_offset_diagnostic": 0.0}
    for T_ in (296.0, 735.0):
        q_t = float(pf.q(T_))
        for ln in c2_lines:
            st = line_state(ln, temperature_k=T_, p_total_pa=ATM, p_co2_pa=ATM, partition_function=pf, abundance_mode="database_native")
            r_or = oracle_line_intensity_ratio(ln.nu0_cm_inv, ln.e_lower_cm_inv, T_, q_ref, q_t)
            r_pr = float(line_intensity_ratio(ln.nu0_cm_inv, ln.e_lower_cm_inv, T_, q_ref, q_t))
            e = float(abs((Decimal(r_pr) - r_or) / r_or))
            a = C2 * ln.e_lower_cm_inv * abs(1.0 / T_ - 1.0 / 296.0)
            orc["S_rel"] = max(orc["S_rel"], e)
            orc["S_rel_over_cond"] = max(orc["S_rel_over_cond"], e / (1.0 + a + abs(math.log(float(r_or)))))
            s_or = Decimal(ln.s_ref) * r_or
            orc["sigma_G_rel"] = max(orc["sigma_G_rel"], rel(st.sigma_g_cm_inv, oracle_doppler_sigma_cm_inv(ln.nu0_cm_inv, T_, ln.molar_mass_g_per_mol)))
            orc["gamma_L_rel"] = max(orc["gamma_L_rel"], rel(st.gamma_l_cm_inv, oracle_lorentz_hwhm_cm_inv(
                ln.gamma_air, ln.gamma_self, ln.n_air, T_, ATM, ATM)))
            hw = st.gamma_l_cm_inv + st.sigma_g_cm_inv
            for off in (0.0, 0.5 * hw, 2.0 * hw, 10.0 * hw, 0.1, 1.0):
                nu = ln.nu0_cm_inv + off
                # The production kernel sees the float nu = fl(nu0 + off); the offset it actually
                # evaluates is x_eff = nu - nu0 (an exact float subtraction). The oracle is gated at
                # x_eff; the nominal-offset difference (absolute-wavenumber float64 floor, T140
                # §15.2 precision note) is reported separately, not gated.
                x_eff = nu - ln.nu0_cm_inv
                v_or = oracle_voigt_convolution(x_eff, st.sigma_g_cm_inv, st.gamma_l_cm_inv)
                v_pr = float(st.cross_section_untruncated(np.array([nu]))[0]) / st.s_effective
                orc["voigt_rel"] = max(orc["voigt_rel"], rel(v_pr, v_or))
                orc["voigt_rel_nominal_offset_diagnostic"] = max(
                    orc["voigt_rel_nominal_offset_diagnostic"], rel(v_pr, oracle_voigt_convolution(off, st.sigma_g_cm_inv, st.gamma_l_cm_inv)))
                cs_pr = float(line_cross_section(np.array([nu]), st, wing_cutoff_cm_inv=W_MAX)[0])
                orc["cross_section_rel"] = max(orc["cross_section_rel"], rel(cs_pr, float(s_or) * v_or))
                orc["n_voigt_points"] += 1
            std = line_state(ln, temperature_k=T_, p_total_pa=0.0, p_co2_pa=0.0, partition_function=pf, abundance_mode="database_native")
            for k in (0.0, 0.5, 1.0, 3.0, 10.0):
                x = k * std.sigma_g_cm_inv
                nu = ln.nu0_cm_inv + x
                x_eff = nu - ln.nu0_cm_inv
                v = float(std.cross_section_untruncated(np.array([nu]))[0]) / std.s_effective
                orc["doppler_only_gaussian_rel"] = max(orc["doppler_only_gaussian_rel"], rel(v, oracle_gaussian(x_eff, std.sigma_g_cm_inv)))
                orc["doppler_only_gaussian_rel_nominal_offset_diagnostic"] = max(
                    orc["doppler_only_gaussian_rel_nominal_offset_diagnostic"], rel(v, oracle_gaussian(x, std.sigma_g_cm_inv)))
    orc["n_lines"] = len(c2_lines)
    m["real_line_oracles"] = orc
    ok["real_line_oracles"] = (orc["S_rel_over_cond"] <= 1e-14 and orc["sigma_G_rel"] <= 1e-14 and orc["gamma_L_rel"] <= 1e-14
                               and orc["voigt_rel"] <= 1e-9 and orc["cross_section_rel"] <= 1e-9
                               and orc["doppler_only_gaussian_rel"] <= 1e-13)
    log(f"[9] real-line oracles (T = 296, 735 K; 1 atm pure CO2): {json.dumps(orc)}")

    # ------------------------------------------------------ 10. window spectra + cutoff sensitivity
    grid = grid_milli(PRIMARY_DNU_MILLI)
    point = np.array([NU_102])
    spectra = {}
    cutoff = {}
    t_eval = {}
    for cname, cond in CONDITIONS.items():
        spectra[cname] = {}
        rows = []
        prev = None
        for W in CUTOFFS:
            lines_W = [ln for ln in sel_lines if GRID_MIN - W <= ln.nu0_cm_inv <= GRID_MAX + W]
            t0 = time.perf_counter()
            sig, n = cross_section_from_lines(grid, lines_W, partition_function=pf, abundance_mode="database_native",
                                              wing_cutoff_cm_inv=W, **cond)
            t_eval[f"{cname}_W{W}"] = time.perf_counter() - t0
            sp, _ = cross_section_from_lines(point, lines_W, partition_function=pf, abundance_mode="database_native",
                                             wing_cutoff_cm_inv=W, **cond)
            row = {"W_cm_inv": W, "n_lines": n, "sigma_max": float(sig.max()), "nu_at_max": float(grid[int(sig.argmax())]),
                   "sigma_at_1p02um_direct": float(sp[0]), "sigma_at_1p02um_linear_interp": float(np.interp(NU_102, grid, sig)),
                   "band_integral_trapezoid_cm_per_molecule": float(np.trapezoid(sig, grid)),
                   "sigma_min": float(sig.min()), "all_finite_nonneg": bool(np.all(np.isfinite(sig)) and np.all(sig >= 0)),
                   "array_sha256": arr_hash(sig)}
            if prev is not None:
                for k in ("sigma_max", "sigma_at_1p02um_direct", "band_integral_trapezoid_cm_per_molecule"):
                    row[f"rel_change_{k}_vs_prev_W"] = (row[k] - prev[k]) / prev[k]
            rows.append(row)
            prev = row
            spectra[cname][W] = sig
            log(f"[10] {cname} W={W}: n={n} max={row['sigma_max']:.6e} @ {row['nu_at_max']:.3f} "
                f"sigma(1.02um)={row['sigma_at_1p02um_direct']:.6e} int={row['band_integral_trapezoid_cm_per_molecule']:.6e} "
                f"({t_eval[f'{cname}_W{W}']:.1f} s)")
        cutoff[cname] = rows
        np.savez_compressed(run_dir / f"sigma_{cname}.npz", nu_cm_inv=grid, wing_cutoffs_cm_inv=np.array(CUTOFFS),
                            sigma_cm2_per_molecule=np.array([spectra[cname][W] for W in CUTOFFS]))
    m["cutoff_sensitivity"] = {"label": "computational Voigt cutoff sensitivity (NOT a physical Venus far-wing model)", **cutoff}
    ok["spectra_finite_nonneg"] = all(r["all_finite_nonneg"] for rows in cutoff.values() for r in rows)
    with open(run_dir / "cutoff_sensitivity.csv", "w") as fh:
        keys = ["W_cm_inv", "n_lines", "sigma_max", "nu_at_max", "sigma_at_1p02um_direct", "sigma_at_1p02um_linear_interp",
                "band_integral_trapezoid_cm_per_molecule"]
        fh.write("condition," + ",".join(keys) + "\n")
        for cname, rows in cutoff.items():
            for r in rows:
                fh.write(cname + "," + ",".join(repr(r[k]) for k in keys) + "\n")
    timing["cross_section_eval_s"] = t_eval

    # ------------------------------------------------------ 11. grid convergence (735 K, 1 atm, W = 2, diagnostic)
    condB = CONDITIONS["B_735K_1atm_pureCO2"]
    lines_d = [ln for ln in sel_lines if GRID_MIN - W_DIAG <= ln.nu0_cm_inv <= GRID_MAX + W_DIAG]
    gc = {}
    common = grid_milli(10)
    sig_by = {}
    for dm in (10, 5, 2, 1):
        g = grid_milli(dm)
        s, _ = cross_section_from_lines(g, lines_d, partition_function=pf, abundance_mode="database_native", wing_cutoff_cm_inv=W_DIAG, **condB)
        sig_by[dm] = (g, s)
        idx = np.searchsorted(g, common)
        assert np.array_equal(g[idx], common)
        gc[f"dnu_{dm / 1000}"] = {"n_points": int(g.size), "band_integral": float(np.trapezoid(s, g)), "sigma_max": float(s.max()),
                                  "nu_at_max": float(g[int(s.argmax())]), "common_nodes": s[idx]}
    fin = gc["dnu_0.001"]
    for k, v in gc.items():
        v["band_integral_rel_diff_vs_0.001"] = (v["band_integral"] - fin["band_integral"]) / fin["band_integral"]
        v["sigma_max_rel_diff_vs_0.001"] = (v["sigma_max"] - fin["sigma_max"]) / fin["sigma_max"]
        v["common_node_max_abs_diff_vs_0.001"] = float(np.max(np.abs(v["common_nodes"] - fin["common_nodes"])))
    i1, i2, i3 = gc["dnu_0.01"]["band_integral"], gc["dnu_0.005"]["band_integral"], gc["dnu_0.001"]["band_integral"]
    gc_summary = {k: {kk: vv for kk, vv in v.items() if kk != "common_nodes"} for k, v in gc.items()}
    gc_summary["observed_order_0.01_0.005_vs_0.001"] = (math.log(abs(i1 - i3) / abs(i2 - i3), 2) if i2 != i3 else None)
    gc_summary["common_nodes_bitwise_identical_across_grids"] = all(v["common_node_max_abs_diff_vs_0.001"] == 0.0 for v in gc.values())
    gc_summary["config"] = {"condition": "B_735K_1atm_pureCO2", "W_cm_inv": W_DIAG, "n_lines": len(lines_d)}
    m["grid_convergence"] = gc_summary
    ok["grid_common_nodes_identical"] = gc_summary["common_nodes_bitwise_identical_across_grids"]
    log(f"[11] grid convergence: {json.dumps(gc_summary)}")

    # ------------------------------------------------------ 12. chunking + fresh-state rerun
    ref = spectra["B_735K_1atm_pureCO2"][W_DIAG]
    chunk_res = {}
    for ch in (7, 1000, 1_000_000):
        s, _ = cross_section_from_lines(grid, lines_d, partition_function=pf, abundance_mode="database_native",
                                        wing_cutoff_cm_inv=W_DIAG, chunk_size=ch, **condB)
        chunk_res[ch] = bool(np.array_equal(s, ref))
    # fresh state: re-read TIPS, re-stream the file, recompute
    pf2 = tips_partition_table_from_mapping(restricted_tips_unpickle(TIPS_QTPY.read_bytes()), "1")
    t0 = time.perf_counter()
    fresh_lines = (ln for _, ln in stream_spectral_lines(MINISET, iso_chars=[ISO626], nu_min_cm_inv=GRID_MIN - W_DIAG,
                                                          nu_max_cm_inv=GRID_MAX + W_DIAG))
    s_fresh, n_fresh = cross_section_from_lines(grid, fresh_lines, partition_function=pf2, abundance_mode="database_native",
                                                wing_cutoff_cm_inv=W_DIAG, chunk_size=512, **condB)
    timing["fresh_streamed_rerun_s"] = time.perf_counter() - t0
    rerun = {"chunk_sizes_bitwise_equal": chunk_res, "fresh_rerun_bitwise_equal": bool(np.array_equal(s_fresh, ref)),
             "fresh_rerun_n_lines": n_fresh, "fresh_rerun_max_abs_diff": float(np.max(np.abs(s_fresh - ref))),
             "q_bitwise_equal": bool(np.array_equal(pf2.q_values, pf.q_values)), "array_sha256": arr_hash(ref)}
    m["chunking_and_rerun"] = rerun
    ok["chunking_and_rerun"] = all(chunk_res.values()) and rerun["fresh_rerun_bitwise_equal"] and n_fresh == len(lines_d) and rerun["q_bitwise_equal"]
    log(f"[12] chunking/rerun: {json.dumps(rerun)}")

    # ------------------------------------------------------ 13. small-set superposition + oracle
    sub = sorted(lines_d, key=lambda x: -x.s_ref)[:50]
    sa, _ = cross_section_from_lines(grid, sub, partition_function=pf, abundance_mode="database_native", wing_cutoff_cm_inv=W_DIAG, **condB)
    states = [line_state(ln, partition_function=pf, abundance_mode="database_native", **condB) for ln in sub]
    sb = np.zeros_like(grid)
    for s_ in states:
        sb = sb + line_cross_section(grid, s_, wing_cutoff_cm_inv=W_DIAG)
    sup_rel = float(np.max(np.abs(sa - sb)) / np.max(sb))
    tiny = sub[:5]
    q_t = float(pf.q(735.0))
    pts = [GRID_MIN, NU_102, 9804.0, GRID_MAX] + [ln.nu0_cm_inv for ln in tiny[:2]]
    worst_or = 0.0
    for nu in pts:
        prod, _ = cross_section_from_lines(np.array([nu]), tiny, partition_function=pf, abundance_mode="database_native",
                                           wing_cutoff_cm_inv=W_DIAG, **condB)
        tot = 0.0
        for ln in tiny:
            x = nu - ln.nu0_cm_inv
            if abs(x) <= W_DIAG:
                s_or = float(Decimal(ln.s_ref) * oracle_line_intensity_ratio(ln.nu0_cm_inv, ln.e_lower_cm_inv, 735.0, q_ref, q_t))
                sg = float(oracle_doppler_sigma_cm_inv(ln.nu0_cm_inv, 735.0, ln.molar_mass_g_per_mol))
                gl = float(oracle_lorentz_hwhm_cm_inv(ln.gamma_air, ln.gamma_self, ln.n_air, 735.0, ATM, ATM))
                tot += s_or * oracle_voigt_convolution(x, sg, gl)
        worst_or = max(worst_or, rel(prod[0], tot))
    m["superposition"] = {"n_lines": len(sub), "stream_vs_per_line_sum_max_rel_of_max": sup_rel,
                          "oracle_subset_n_lines": len(tiny), "oracle_points": len(pts), "oracle_max_rel": worst_or}
    ok["superposition"] = sup_rel <= 1e-14 and worst_or <= 1e-9
    log(f"[13] superposition: {json.dumps(m['superposition'])}")

    # ------------------------------------------------------ 14. absorption coefficient + 1 m optical depth
    ab = {}
    for cname in ("A_296K_1atm_pureCO2", "B_735K_1atm_pureCO2"):
        T_ = CONDITIONS[cname]["temperature_k"]
        sig = spectra[cname][W_MAX]
        n_cm3 = float(ideal_gas_number_density_per_cm3(ATM, T_))
        n_or = oracle_number_density_per_cm3(ATM, T_)
        a_cm = absorption_coefficient_cm_inv(n_cm3, sig)
        a_m = absorption_coefficient_cm_inv_to_m_inv(a_cm)
        n_m3 = ATM / (BOLTZMANN_CONSTANT_J_PER_K * T_)
        a_m_si = n_m3 * cross_section_cm2_to_m2(sig)  # independent SI route: m^-3 x m^2
        tau_m = optical_depth_from_alpha_m_inv(a_m, 1.0)
        tau_cm = optical_depth_from_alpha_cm_inv(a_cm, 100.0)
        nz = a_cm > 0
        wrong = absorption_coefficient_cm_inv(n_cm3 * isotopologue_by_afgl("626").terrestrial_abundance, sig)
        ab[cname] = {
            "W_cm_inv": W_MAX, "n_CO2_per_cm3": n_cm3, "n_rel_err_vs_oracle": rel(n_cm3, n_or),
            "alpha_cm_inv_max": float(a_cm.max()), "alpha_m_inv_max": float(a_m.max()),
            "alpha_m_route_vs_SI_route_max_rel": float(np.max(np.abs(a_m[nz] / a_m_si[nz] - 1.0))),
            "tau_1m_max": float(tau_m.max()), "tau_1m_min": float(tau_m.min()),
            "tau_1m_at_1p02um_linear_interp": float(np.interp(NU_102, grid, tau_m)),
            "tau_cm_vs_m_max_rel": float(np.max(np.abs(tau_cm[nz] / tau_m[nz] - 1.0))),
            "double_count_ratio": float(np.max(np.abs(wrong[nz] / a_cm[nz] - isotopologue_by_afgl("626").terrestrial_abundance))),
            "path_length_note": "L = 1 m is a SYNTHETIC unit/integration bridge, not a Venus layer thickness",
        }
        np.savez_compressed(run_dir / f"alpha_tau_{cname}_W{W_MAX}.npz", nu_cm_inv=grid, alpha_cm_inv=a_cm, alpha_m_inv=a_m, tau_1m=tau_m)
    m["absorption_and_tau"] = ab
    ok["absorption_and_tau"] = all(v["n_rel_err_vs_oracle"] <= 1e-14 and v["alpha_m_route_vs_SI_route_max_rel"] <= 1e-15
                                   and v["tau_cm_vs_m_max_rel"] <= 1e-15 and v["double_count_ratio"] <= 1e-15 for v in ab.values())
    log(f"[14] absorption/tau: {json.dumps(ab)}")

    # ------------------------------------------------------ 15. T100 bridge (synthetic 1-layer / 2-layer atmosphere)
    T_layer = 735.0
    tau = np.load(run_dir / f"alpha_tau_B_735K_1atm_pureCO2_W{W_MAX}.npz")["tau_1m"]
    B = planck_wavenumber_cm_inv(T_layer, grid)  # W m^-2 sr^-1 (cm^-1)^-1
    Bsurf = planck_wavenumber_cm_inv(750.0, grid)
    br = {"shapes_ok": True}
    worst_iso = worst_rec = worst_split = 0.0
    for mu in (-1.0, -0.5):
        one = thermal_absorption_upward(mu, tau[None, :], B[None, :], B)
        worst_iso = max(worst_iso, float(np.max(np.abs(one.emergent_radiance / B - 1.0))))
        r1 = thermal_absorption_upward(mu, tau[None, :], B[None, :], Bsurf)
        x = tau / abs(mu)
        exact = Bsurf * np.exp(-x) + B * (-np.expm1(-x))
        worst_rec = max(worst_rec, float(np.max(np.abs(r1.emergent_radiance / exact - 1.0))))
        r2 = thermal_absorption_upward(mu, np.vstack([tau / 2, tau / 2]), np.vstack([B, B]), Bsurf)
        worst_split = max(worst_split, float(np.max(np.abs(r2.emergent_radiance / r1.emergent_radiance - 1.0))))
        br["shapes_ok"] &= r1.intensity_at_boundaries.shape == (2, grid.size) and r2.intensity_at_boundaries.shape == (3, grid.size)
        br["finite"] = bool(np.all(np.isfinite(r1.emergent_radiance)) and np.all(np.isfinite(r2.emergent_radiance)))
    br.update({"delta_tau_shape": [1, int(grid.size)], "tau_nonneg": bool(np.all(tau >= 0)),
               "source_unit": "W m^-2 sr^-1 (cm^-1)^-1 (T120 planck_wavenumber_cm_inv)",
               "isothermal_black_boundary_max_rel": worst_iso, "one_layer_vs_exact_recurrence_max_rel": worst_rec,
               "two_half_layers_vs_one_layer_max_rel": worst_split, "T_layer_K": T_layer, "T_surface_K": 750.0,
               "mu": [-1.0, -0.5], "note": "synthetic isothermal slab; tau from real 735 K / 1 atm / 1 m / W=10 spectrum; not a Venus profile"})
    m["t100_bridge"] = br
    ok["t100_bridge"] = (br["shapes_ok"] and br["finite"] and br["tau_nonneg"] and worst_iso <= 1e-14 and worst_rec <= 1e-15
                         and worst_split <= 1e-14)
    log(f"[15] T100 bridge: {json.dumps(br)}")

    # ------------------------------------------------------ finish
    ru = resource.getrusage(resource.RUSAGE_SELF)
    timing["peak_rss_MiB"] = ru.ru_maxrss / 1024.0
    timing["memory_strategy"] = ("records streamed one at a time; only the ~selected 626 SpectralLines for the widest window "
                                 "held in memory; LineStates materialized per chunk; no (n_lines, n_grid) array")
    m["timing"] = timing
    m["plot"] = "not produced: matplotlib is not in the locked environment (no dependency installed for T150)"
    all_ok = all(ok.values())
    m["checks"] = ok
    m["overall"] = "PASS" if all_ok else "FAIL"
    log(f"Checks: {ok}")
    log(f"Overall: {m['overall']}")

    config = {
        "task": "T150", "source": "TASK_QUEUE.md T150; SPECTROSCOPY_SPEC.md §17; DECISIONS.md D054",
        "hitemp_miniset": str(MINISET), "tips_qtpy": str(TIPS_QTPY), "tips_qtmol": str(TIPS_QTMOL),
        "isotopologue": "626 (HITEMP code '1', TIPS key '1')", "abundance_mode": "database_native",
        "pressure_shift": PRESSURE_SHIFT_POLICY, "line_mixing": "none", "continuum_cia": "none",
        "grid_cm_inv": [GRID_MIN, GRID_MAX, PRIMARY_DNU_MILLI / 1000], "wing_cutoffs_cm_inv": list(CUTOFFS),
        "conditions": CONDITIONS, "grid_convergence": {"W": W_DIAG, "dnu": [0.01, 0.005, 0.002, 0.001]},
        "intensity_threshold": None, "reference_point_1p02um_cm_inv": NU_102,
    }
    cp = run_dir / "config.yaml"
    cp.write_text(json.dumps(config, indent=2) + "\n")
    (run_dir / "metrics.json").write_text(json.dumps(m, indent=2, default=str) + "\n")
    lock = REPO_ROOT / "conda-linux-64.lock"
    outputs = sorted(p.name for p in run_dir.iterdir()) + ["manifest.json", "stdout.log", "report.md"]
    manifest = {
        "run_id": run_id, "date_utc": datetime.now(timezone.utc).isoformat(),
        "git_commit": git("rev-parse", "HEAD"), "git_dirty": bool(git("status", "--porcelain")),
        "git_dirty_note": "T150 source/test files present, uncommitted, at run time; committed immediately after, referencing this run_id.",
        "code_version": f"venus_rt {venus_rt.__version__}", "python_version": sys.version,
        "numpy_version": np.__version__, "scipy_version": scipy.__version__,
        "environment_lock_hash": "sha256:" + sha256_file(lock) if lock.exists() else None,
        "dataset_product_ids": ["HITEMP2024 CO2 02_HITEMP2024.par.bz2 (extract 9700-9900 cm^-1)", "TIPS_2026_v1p0_py.zip (2.QTpy, molecular_data.QTmol)"],
        "raw_data_checksums": hashes, "data_redistribution_status": "LOCAL_DATA_AVAILABLE / REDISTRIBUTION_NOT_CLEARED",
        "configuration_hash": "sha256:" + sha256_file(cp), "atmospheric_profile": None,
        "atmospheric_profile_note": "homogeneous 1 atm pure-CO2 diagnostic cases; synthetic 1-/2-layer T100 bridge only",
        "spectroscopy_version": "HITEMP2024 CO2 (626 only) + TIPS 2026 v1p0 Python package (626)",
        "cloud_model": None, "wavelength_grid": "9803.5-9804.5 cm^-1, dnu 0.002 (plus 0.01/0.005/0.001 convergence)",
        "vertical_layers": "1 and 2 (bridge)", "angular_streams": "single directions mu=-1, -0.5 (bridge)",
        "convergence_tolerance": None, "random_seed": None, "machine_platform": platform.platform(),
        "solver_mode": "independent_line_voigt_reference", "output_files": outputs,
    }
    (run_dir / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n")
    (run_dir / "stdout.log").write_text("\n".join(out_lines) + "\n")
    write_report(run_dir / "report.md", run_id, m)
    print(f"\nRun directory: {run_dir}")
    return 0 if all_ok else 1


def write_report(path: Path, run_id: str, m: dict) -> None:
    a = m["hitemp_audit"]
    t = m["tips_626"]
    L = [f"# T150 real HITEMP2024/TIPS CO2-626 data-quality report ({run_id})", "",
         "LOCAL_DATA_AVAILABLE / REDISTRIBUTION_NOT_CLEARED. Aggregates only; no transition records.", "",
         "## HITEMP structural audit", f"- records {a['total_records']}; molecules {a['molecule_ids']}; nu {a['nu_min_cm_inv']}–{a['nu_max_cm_inv']}; "
         f"nondecreasing {a['nu_nondecreasing']}", f"- anomalies {a['anomaly_counts']}", f"- isotopologue codes {a['isotopologue_chars']}",
         "", "## 626", f"- {json.dumps(m['iso626_audit'])}", "", "## TIPS 626",
         f"- mol_id {t['co2_mol_id']}, key {t['key_626']} tag {t['tag']}, {t['n_points']} nodes {t['T_min']}–{t['T_max']} K, "
         f"Q nodes {t['Q_nodes']}, Q(735.5) {t['Q_735p5']}", "", "## Real-line validation",
         f"- parser oracle {m['parser_oracle']['n_fields_compared']} fields, {m['parser_oracle']['mismatches']} mismatches",
         f"- S(296)=S_ref max rel {m['S_at_Tref']['max_rel_S296_minus_Sref']}", f"- oracles {json.dumps(m['real_line_oracles'])}",
         "", "## Computational Voigt cutoff sensitivity"]
    for c, rows in m["cutoff_sensitivity"].items():
        if c == "label":
            continue
        L.append(f"### {c}")
        L.append("| W | n | max sigma | sigma(1.02 um) | band integral |")
        L.append("|---|---|---|---|---|")
        for r in rows:
            L.append(f"| {r['W_cm_inv']} | {r['n_lines']} | {r['sigma_max']:.6e} | {r['sigma_at_1p02um_direct']:.6e} | "
                     f"{r['band_integral_trapezoid_cm_per_molecule']:.6e} |")
    L += ["", "## Grid sensitivity", f"- {json.dumps({k: v for k, v in m['grid_convergence'].items()})}", "",
          "## Absorption / tau / T100", f"- {json.dumps(m['absorption_and_tau'])}", f"- {json.dumps(m['t100_bridge'])}", "",
          "## Timing", f"- {json.dumps(m['timing'])}", "", f"Overall: {m['overall']} — checks {m['checks']}"]
    path.write_text("\n".join(L) + "\n")


if __name__ == "__main__":
    raise SystemExit(main())
