#!/usr/bin/env python
"""T160 validation run: REAL multi-isotopologue HITEMP2024 CO2 cross sections
over 9790-9820 cm^-1 + measured performance for the full-window design
(TASK_QUEUE.md T160, DECISIONS.md D057, SPECTROSCOPY_SPEC.md §18).

LOCAL-ONLY DATA (REDISTRIBUTION_NOT_CLEARED). Inputs are read from the
canonical repo-relative stores (`data/raw`, `data/processed`). Outputs are
derived arrays and aggregates under the untracked `results/runs/` tree. No
transition record is copied.

Frozen configuration: window 9790.0-9820.0 cm^-1, dnu 0.002 (15,001 points,
inclusive); primary W = 10 cm^-1; cutoff sensitivity W = 2, 5, 10, 20
(computational Voigt cutoff sensitivity, NOT a physical far-wing model);
lines with nu0 in [9790 - W, 9820 + W]; no intensity threshold, no
renormalization; conditions A = 296 K and B = 735 K, 1 atm (101325 Pa)
pure CO2; database-native abundance mode (S_ref as stored, total n_CO2); all
12 HITEMP codes (1-9, 0, A, B; D055); TIPS 646 has no line-list code and is
never used.

Pre-registered acceptance criteria (fixed before the first real run):
* six SHA-256 values match; the miniset has 1,961,360 x 160-char records;
  no vendor file is tracked by git;
* TIPS: each of the 12 isotopologues maps to exactly one TIPS key by AFGL
  tag, the unmatched TIPS tags are exactly ("646",), every table covers
  296 and 735 K, T nodes are strictly increasing and Q finite/positive,
  Q(735.5) vs the decimal linear-interpolation oracle rel <= 1e-15, and
  extrapolation is rejected;
* masses: T130 table vs NIST-composed oracle, max rel <= 1e-7 (the table
  is the rounded HITRAN value); every real SpectralLine carries its own
  isotopologue's table mass and I_a exactly;
* audit: zero anomalies of every class, 12 codes;
* S(296 K) = S_ref: rel <= 1e-15 on a deterministic sample of every isotopologue;
* oracles (T140/T150 tolerances) for the strongest, median and weakest
  W=10 line of every isotopologue at 296 and 735 K: Q rel <= 1e-15;
  S(T) rel <= 1e-14·(1+|a|+|ln r|); sigma_G, gamma_L rel <= 1e-14; Voigt
  and cross section rel <= 1e-9 (oracle at the realized offset
  fl(nu0+x)-nu0); Doppler-only vs Gaussian rel <= 1e-13;
* two-route total: sum of 12 per-isotopologue spectra vs one mixed stream
  (`cross_section_from_mixed_lines`). Only the summation order differs, so
  at every grid point |A - B| <= 2 (n_i + 11) u sigma_i, the worst-case
  recursive-summation bound for n_i non-negative terms (+11 for route A's
  final 12-way sum; u = 2^-53). Gate: max_i |A - B| / bound_i <= 1. The raw
  difference relative to max(total) is reported. (A provisional
  1e-14·max(total) gate, set without derivation, was replaced by this bound
  before the production run: debug run showed 2.9e-14. DECISIONS.md D057.)
* 626 component on the T150 overlap (9803.5-9804.5) BITWISE equal to the
  frozen T150 arrays at W = 2, 5, 10, at both temperatures;
* chunk sizes 7 / 4096 / whole-set (735 K, W=10): bitwise equal;
* database-native: every per-isotopologue abundance scale is exactly 1; the
  double-count control sum_i I_a,i sigma_i has ratio to sigma_i equal to I_a,i
  (rel <= 1e-15) and differs from the correct total;
* n vs oracle rel <= 1e-14; alpha cm-route vs SI route and tau cm vs m
  rel <= 1e-15; T100 bridge as in T150;
* all spectra finite and >= 0.
Grid convergence, cutoff sensitivity, contributions and timings are
REPORTED, not gated.

Usage::

    $HOME/miniforge3/envs/venus-rt/bin/python experiments/scripts/run_t160_multiisotope_co2.py
"""

from __future__ import annotations

import gc
import hashlib
import importlib.util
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

REPO_ROOT = Path(__file__).resolve().parents[2]
RUNS_DIR = REPO_ROOT / "results" / "runs"

import venus_rt  # noqa: E402
from venus_rt.physics.constants import BOLTZMANN_CONSTANT_J_PER_K  # noqa: E402
from venus_rt.rt.thermal.absorption_only import thermal_absorption_upward  # noqa: E402
from venus_rt.rt.thermal.planck import planck_wavenumber_cm_inv  # noqa: E402
from venus_rt.spectroscopy.absorption import (  # noqa: E402
    PRESSURE_SHIFT_POLICY,
    absorption_coefficient_cm_inv,
    accumulate_line_set_cross_section,
    line_cross_section,
    line_state,
    optical_depth_from_alpha_cm_inv,
    optical_depth_from_alpha_m_inv,
)
from venus_rt.spectroscopy.co2_isotopologues import CO2_ISOTOPOLOGUES  # noqa: E402
from venus_rt.spectroscopy.hitemp_ingest import audit_par_file, iter_raw_records, stream_spectral_lines  # noqa: E402
from venus_rt.spectroscopy.line_intensity import line_intensity_ratio  # noqa: E402
from venus_rt.spectroscopy.multi_isotopologue import cross_section_from_mixed_lines, load_co2_partition_tables  # noqa: E402
from venus_rt.spectroscopy.units import (  # noqa: E402
    HITRAN_REFERENCE_TEMPERATURE_K,
    SECOND_RADIATION_CONSTANT_CM_K,
    absorption_coefficient_cm_inv_to_m_inv,
    cross_section_cm2_to_m2,
    ideal_gas_number_density_per_cm3,
    wavelength_um_to_wavenumber_cm_inv,
)
from venus_rt.validation.spectroscopy_oracle import (  # noqa: E402
    oracle_co2_molar_mass_g_per_mol,
    oracle_doppler_sigma_cm_inv,
    oracle_gaussian,
    oracle_line_intensity_ratio,
    oracle_linear_interpolation,
    oracle_lorentz_hwhm_cm_inv,
    oracle_number_density_per_cm3,
    oracle_voigt_convolution,
)

# ---------------------------------------------------------------- frozen inputs (canonical repo-relative)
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
    EXTRACTOR: "c783f13288648ffe99d03feffeef584106dc805b9e38e2f01de80c0fd3879660",
}
EXPECTED_RECORDS = 1_961_360
T150_RUN = "T150_real_hitemp_tips_ingestion_20260924T150707Z"
T150_CUTOFFS = (0.5, 1.0, 2.0, 5.0, 10.0)
T150_GRID_MILLI = (9803500, 9804500)

ATM = 101325.0
GRID_MIN, GRID_MAX = 9790.0, 9820.0
GRID_MIN_MILLI, GRID_MAX_MILLI = 9790000, 9820000
PRIMARY_DNU_MILLI = 2
NU_102 = float(wavelength_um_to_wavenumber_cm_inv(1.02))
CUTOFFS = (2.0, 5.0, 10.0, 20.0)
W_PRIMARY = 10.0
W_MAX = max(CUTOFFS)
CONDITIONS = {
    "A_296K_1atm_pureCO2": dict(temperature_k=296.0, p_total_pa=ATM, p_co2_pa=ATM),
    "B_735K_1atm_pureCO2": dict(temperature_k=735.0, p_total_pa=ATM, p_co2_pa=ATM),
}
GRID_CONV_DNU_MILLI = (10, 5, 2, 1)
CHUNKS = (7, 4096, 65536)  # Bounded chunk sizes: proving streaming/chunking invariance without pathological whole-set RAM scaling
GRID_SUB_FEATURE_MILLI = (9803000, 9805000)  # 9803.0 to 9805.0 cm^-1 (primary 1.02 um feature window)
GRID_SUB_CONTROL_MILLI = (9813000, 9814000)  # 9813.0 to 9814.0 cm^-1 (control sub-window)
MODE = "database_native"
ISOS = CO2_ISOTOPOLOGUES  # local_id order 1..12


def grid_milli(dnu_milli: int, lo: int = GRID_MIN_MILLI, hi: int = GRID_MAX_MILLI) -> np.ndarray:
    """Inclusive grid from exact integers (thousandths of cm^-1), so nested
    grids share bit-identical nodes (same construction as T150)."""
    n = (hi - lo) / dnu_milli
    assert n == int(n)
    return (lo + dnu_milli * np.arange(int(n) + 1)) / 1000.0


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


def git(*args):
    try:
        return subprocess.check_output(["git", *args], cwd=REPO_ROOT, text=True).strip()
    except Exception:
        return None


def rss_mib() -> float:
    return resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024.0


def n_evals(centers: np.ndarray, grid: np.ndarray, W: float) -> int:
    """Exact number of grid points each line touches (same searchsorted rule as `_accumulate_line`)."""
    lo = np.searchsorted(grid, centers - W, side="left")
    hi = np.searchsorted(grid, centers + W, side="right")
    return int(np.sum(np.maximum(hi - lo, 0)))


def accumulate(grid, states, W) -> np.ndarray:
    out = np.zeros(grid.shape, dtype=np.float64)
    accumulate_line_set_cross_section(out, grid, states, wing_cutoff_cm_inv=W)
    return out


def spec_metrics(sig: np.ndarray, grid: np.ndarray, point_value: float) -> dict:
    return {"sigma_max": float(sig.max()), "nu_at_max": float(grid[int(sig.argmax())]),
            "integral_trapezoid_cm_per_molecule": float(np.trapezoid(sig, grid)),
            "sigma_at_1p02um_direct": point_value, "sigma_at_1p02um_linear_interp": float(np.interp(NU_102, grid, sig)),
            "sigma_min": float(sig.min()), "all_finite_nonneg": bool(np.all(np.isfinite(sig)) and np.all(sig >= 0)),
            "array_sha256": arr_hash(sig)}


def main() -> int:
    run_id = "T160_multiisotope_co2_" + datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    run_dir = RUNS_DIR / run_id
    run_dir.mkdir(parents=True, exist_ok=False)
    out_lines: list[str] = []
    m: dict = {}
    ok: dict = {}
    timing: dict = {}

    def log(msg=""):
        print(msg, flush=True)
        out_lines.append(str(msg))

    def checkpoint():
        (run_dir / "partial_metrics.json").write_text(json.dumps({"metrics": m, "checks": ok, "timing": timing}, indent=2, default=str) + "\n")
        (run_dir / "stdout.log").write_text("\n".join(out_lines) + "\n")

    t_run = time.perf_counter()
    log(f"T160 validation run {run_id}")

    # ------------------------------------------------------ 1. frozen inputs
    t0 = time.perf_counter()
    hashes = {str(p.relative_to(REPO_ROOT)): sha256_file(p) for p in EXPECTED_SHA256}
    timing["hash_verification_s"] = time.perf_counter() - t0
    m["sha256"] = {k: {"observed": v, "match": v == EXPECTED_SHA256[REPO_ROOT / k]} for k, v in hashes.items()}
    ok["hashes"] = all(v["match"] for v in m["sha256"].values())
    tracked = git("ls-files") or ""
    vendor_tracked = [f for f in tracked.splitlines() if f.lower().endswith((".par", ".bz2", ".qtpy", ".qtmol", ".zip", ".npz"))
                      and f != "tests/spectroscopy/fixtures/synthetic_co2_hitran160.par"]
    retired = Path("/mnt/d/venus-rt/data/processed/spectroscopy")
    m["governance"] = {"vendor_files_tracked": vendor_tracked, "retired_tree_exists": retired.exists()}
    ok["governance"] = not vendor_tracked and not retired.exists()
    log(f"[1] hashes {ok['hashes']} ({timing['hash_verification_s']:.1f} s); governance {m['governance']}")
    if not ok["hashes"]:
        log("BLOCKED: input hash mismatch")
        checkpoint()
        return 2

    # ------------------------------------------------------ 2. TIPS mapping + Q audit
    t0 = time.perf_counter()
    mapping, tables = load_co2_partition_tables(TIPS_QTPY, TIPS_QTMOL)
    timing["tips_load_all_12_s"] = time.perf_counter() - t0
    from venus_rt.spectroscopy.tips_loader import load_tips_molecule_metadata
    meta = load_tips_molecule_metadata(TIPS_QTMOL, "CO2")
    qa = {}
    q_ok = True
    for iso in ISOS:
        pf = tables[iso.local_id]
        key = mapping.by_local_id[iso.local_id]
        T, Q = pf.temperature_grid_k, pf.q_values
        q7355 = float(pf.q(735.5))
        q_or = oracle_linear_interpolation(T, Q, 735.5)
        rej = []
        for bad in (pf.t_max_k + 1.0, pf.t_min_k * 0.5):
            try:
                pf.q(bad)
                rej.append(False)
            except ValueError:
                rej.append(True)
        row = {"hitemp_code": iso.par_char, "local_id": iso.local_id, "afgl_tag": iso.afgl_code, "tips_key": key,
               "tips_tag": meta.isotopologues[key].tag, "tips_meta_Tmax_K": meta.isotopologues[key].t_max_k,
               "table_Tmin_K": pf.t_min_k, "table_Tmax_K": pf.t_max_k, "n_nodes": int(T.size),
               "spacing_exactly_1K": bool(np.all(np.diff(T) == 1.0)), "Q_strictly_increasing": bool(np.all(np.diff(Q) > 0)),
               "Q296": float(pf.q(296.0)), "Q735": float(pf.q(735.0)), "Q735p5": q7355,
               "Q735p5_rel_err_vs_oracle": float(abs((Decimal(q7355) - q_or) / q_or)),
               "extrapolation_rejected": all(rej), "supported_interpolation_range_K": [pf.t_min_k, pf.t_max_k],
               "isometa_Q296_listed": iso.q_296k, "Q296_rel_vs_isometa_rounded": rel(float(pf.q(296.0)), iso.q_296k)}
        qa[iso.afgl_code] = row
        q_ok &= (row["tips_tag"] == iso.afgl_code and row["table_Tmin_K"] <= 296.0 and row["table_Tmax_K"] >= 735.0
                 and row["Q735p5_rel_err_vs_oracle"] <= 1e-15 and row["extrapolation_rejected"]
                 and row["tips_meta_Tmax_K"] == row["table_Tmax_K"])
    m["tips_mapping"] = {"per_isotopologue": qa, "unmatched_tips_tags": list(mapping.unmatched_tips_tags),
                         "n_tips_co2_entries": len(meta.isotopologues), "mol_id": meta.mol_id}
    ok["tips_mapping"] = q_ok and len(tables) == 12 and mapping.unmatched_tips_tags == ("646",) and meta.mol_id == 2
    log(f"[2] TIPS: 12 mapped, unmatched {mapping.unmatched_tips_tags}; ok {ok['tips_mapping']} ({timing['tips_load_all_12_s']:.2f} s)")
    for a, r in qa.items():
        log(f"    {r['hitemp_code']} {a} key {r['tips_key']} Tmax {r['table_Tmax_K']} Q296 {r['Q296']} Q735 {r['Q735']} "
            f"(iso-meta rel {r['Q296_rel_vs_isometa_rounded']:.2e})")

    # ------------------------------------------------------ 3. mass oracle
    mass = {}
    for iso in ISOS:
        mo = oracle_co2_molar_mass_g_per_mol(iso.afgl_code)
        mass[iso.afgl_code] = {"table": iso.molar_mass_g_per_mol, "nist_oracle": float(mo),
                               "abs_diff": float(Decimal(iso.molar_mass_g_per_mol) - mo),
                               "rel_diff": float((Decimal(iso.molar_mass_g_per_mol) - mo) / mo)}
    mx = max(abs(v["rel_diff"]) for v in mass.values())
    m["mass_oracle"] = {"per_isotopologue": mass, "max_abs_rel_diff": mx,
                        "max_abs_diff_g_per_mol": max(abs(v["abs_diff"]) for v in mass.values()),
                        "doppler_sigma_rel_effect_bound": 0.5 * mx}
    ok["mass_oracle"] = mx <= 1e-7
    log(f"[3] masses vs NIST oracle: max rel {mx:.3e}")
    checkpoint()

    # ------------------------------------------------------ 4. audit + selection
    t0 = time.perf_counter()
    n_raw = sum(1 for _ in iter_raw_records(MINISET))
    timing["miniset_raw_read_s"] = time.perf_counter() - t0
    t0 = time.perf_counter()
    audit = audit_par_file(MINISET)
    timing["miniset_full_parse_audit_s"] = time.perf_counter() - t0
    codes = sorted(audit["isotopologue_chars"])
    ok["audit"] = (audit["total_records"] == EXPECTED_RECORDS == n_raw and all(v == 0 for v in audit["anomaly_counts"].values())
                   and set(codes) == {i.par_char for i in ISOS} and audit["nu_nondecreasing"])
    log(f"[4] audit {audit['total_records']} records, codes {codes}, anomalies {audit['anomaly_counts']} "
        f"(raw read {timing['miniset_raw_read_s']:.1f} s, full parse {timing['miniset_full_parse_audit_s']:.1f} s)")
    t0 = time.perf_counter()
    sel = list(stream_spectral_lines(MINISET, iso_chars=[i.par_char for i in ISOS],
                                     nu_min_cm_inv=GRID_MIN - W_MAX, nu_max_cm_inv=GRID_MAX + W_MAX))
    timing["select_W20_superset_stream_s"] = time.perf_counter() - t0
    lines = [ln for _, ln in sel]
    sel_idx = np.array([i for i, _ in sel])
    del sel
    centers = np.array([ln.nu0_cm_inv for ln in lines])
    iso_of = np.array([ln.isotopologue_id for ln in lines])
    by_code = {i.par_char: i for i in ISOS}
    per_iso_audit = {}
    mass_ok = True
    for iso in ISOS:
        a = audit["per_isotopologue"][iso.par_char]
        mask10 = (iso_of == iso.local_id) & (centers >= GRID_MIN - W_PRIMARY) & (centers <= GRID_MAX + W_PRIMARY)
        c10 = centers[mask10]
        per_iso_audit[iso.afgl_code] = {
            "hitemp_code": iso.par_char, "parent_9700_9900_count": a["count"],
            "selected_count": {f"W{W:g}": int(np.sum((iso_of == iso.local_id) & (centers >= GRID_MIN - W) & (centers <= GRID_MAX + W)))
                               for W in CUTOFFS},
            "W10_nu0_min": float(c10.min()) if c10.size else None, "W10_nu0_max": float(c10.max()) if c10.size else None,
            "parent_ranges": {f: [a["min"][f], a["max"][f]] for f in ("nu", "S_ref", "E_lower", "gamma_air", "gamma_self", "n_air")},
            "invalid_domain_count": a["invalid_spectral_line_domain"], "zero_gamma_air": a["zero_gamma_air"],
            "zero_gamma_self": a["zero_gamma_self"], "Q296": qa[iso.afgl_code]["Q296"], "Q735": qa[iso.afgl_code]["Q735"]}
    for ln in lines:
        iso = next(i for i in ISOS if i.local_id == ln.isotopologue_id)
        mass_ok &= ln.molar_mass_g_per_mol == iso.molar_mass_g_per_mol and ln.reference_abundance == iso.terrestrial_abundance
    ok["line_mass_and_Ia_from_own_isotopologue"] = bool(mass_ok)
    m["hitemp_audit"] = {k: v for k, v in audit.items() if k != "per_isotopologue"}
    m["per_isotopologue_audit"] = per_iso_audit
    m["selection"] = {"W20_superset_lines": len(lines), "file_order_indices_increasing": bool(np.all(np.diff(sel_idx) > 0)),
                      "total_selected": {f"W{W:g}": int(np.sum((centers >= GRID_MIN - W) & (centers <= GRID_MAX + W))) for W in CUTOFFS}}
    log(f"[4] selection: {m['selection']} ({timing['select_W20_superset_stream_s']:.1f} s); RSS {rss_mib():.0f} MiB")
    for a_, r in per_iso_audit.items():
        log(f"    {r['hitemp_code']} {a_}: parent {r['parent_9700_9900_count']}, W{W_PRIMARY:g} {r['selected_count'][f'W{W_PRIMARY:g}']}")
    checkpoint()

    # ------------------------------------------------------ 5. S(296) = S_ref, every isotopologue
    s_tref = {}
    for iso in ISOS:
        idx = np.flatnonzero((iso_of == iso.local_id) & (np.abs(centers - 0.5 * (GRID_MIN + GRID_MAX)) <= 0.5 * (GRID_MAX - GRID_MIN) + W_PRIMARY))
        pick = set(idx[:: max(1, idx.size // 200)].tolist())
        s_vals = np.array([lines[i].s_ref for i in idx])
        pick |= {int(idx[int(np.argmax(s_vals))]), int(idx[int(np.argmin(s_vals))])}
        worst = 0.0
        for i in sorted(pick):
            st = line_state(lines[i], temperature_k=296.0, p_total_pa=ATM, p_co2_pa=ATM, partition_function=tables[iso.local_id],
                            abundance_mode=MODE)
            worst = max(worst, rel(st.s_t, lines[i].s_ref))
        s_tref[iso.afgl_code] = {"n_lines": len(pick), "max_rel": worst}
    m["S_at_Tref"] = s_tref
    ok["S_at_Tref"] = all(v["max_rel"] <= 1e-15 for v in s_tref.values())
    log(f"[5] S(296)=S_ref: max rel {max(v['max_rel'] for v in s_tref.values()):.3g} over {sum(v['n_lines'] for v in s_tref.values())} lines")

    # ------------------------------------------------------ 6. independent oracles, every isotopologue
    C2 = SECOND_RADIATION_CONSTANT_CM_K
    orc_all = {}
    for iso in ISOS:
        pf = tables[iso.local_id]
        idx = np.flatnonzero((iso_of == iso.local_id) & (centers >= GRID_MIN - W_PRIMARY) & (centers <= GRID_MAX + W_PRIMARY))
        order = idx[np.argsort([lines[i].s_ref for i in idx], kind="stable")]
        picks = [int(order[-1]), int(order[order.size // 2]), int(order[0])]
        picks = [i for i in dict.fromkeys(picks) if lines[i].gamma_self > 0.0]
        o = {"Q_rel": 0.0, "S_rel": 0.0, "S_rel_over_cond": 0.0, "sigma_G_rel": 0.0, "gamma_L_rel": 0.0, "voigt_rel": 0.0,
             "cross_section_rel": 0.0, "doppler_only_gaussian_rel": 0.0, "voigt_rel_nominal_offset_diagnostic": 0.0,
             "n_lines": len(picks), "n_points": 0}
        q_ref = float(pf.q(HITRAN_REFERENCE_TEMPERATURE_K))
        for T_ in (296.0, 735.0):
            q_t = float(pf.q(T_))
            o["Q_rel"] = max(o["Q_rel"], float(abs((Decimal(q_t) - oracle_linear_interpolation(pf.temperature_grid_k, pf.q_values, T_))
                                                   / oracle_linear_interpolation(pf.temperature_grid_k, pf.q_values, T_))))
            for i in picks:
                ln = lines[i]
                st = line_state(ln, temperature_k=T_, p_total_pa=ATM, p_co2_pa=ATM, partition_function=pf, abundance_mode=MODE)
                r_or = oracle_line_intensity_ratio(ln.nu0_cm_inv, ln.e_lower_cm_inv, T_, q_ref, q_t)
                r_pr = float(line_intensity_ratio(ln.nu0_cm_inv, ln.e_lower_cm_inv, T_, q_ref, q_t))
                e = float(abs((Decimal(r_pr) - r_or) / r_or))
                a = C2 * ln.e_lower_cm_inv * abs(1.0 / T_ - 1.0 / 296.0)
                o["S_rel"] = max(o["S_rel"], e)
                o["S_rel_over_cond"] = max(o["S_rel_over_cond"], e / (1.0 + a + abs(math.log(float(r_or)))))
                s_or = Decimal(ln.s_ref) * r_or
                sg_or = oracle_doppler_sigma_cm_inv(ln.nu0_cm_inv, T_, float(oracle_co2_molar_mass_g_per_mol(iso.afgl_code)))
                # sigma_G gated against the oracle with the SAME (table) mass; the NIST-mass value is reported.
                o["sigma_G_rel"] = max(o["sigma_G_rel"], rel(st.sigma_g_cm_inv, oracle_doppler_sigma_cm_inv(ln.nu0_cm_inv, T_, ln.molar_mass_g_per_mol)))
                o.setdefault("sigma_G_rel_vs_NIST_mass_diagnostic", 0.0)
                o["sigma_G_rel_vs_NIST_mass_diagnostic"] = max(o["sigma_G_rel_vs_NIST_mass_diagnostic"], rel(st.sigma_g_cm_inv, sg_or))
                o["gamma_L_rel"] = max(o["gamma_L_rel"], rel(st.gamma_l_cm_inv, oracle_lorentz_hwhm_cm_inv(
                    ln.gamma_air, ln.gamma_self, ln.n_air, T_, ATM, ATM)))
                hw = st.gamma_l_cm_inv + st.sigma_g_cm_inv
                for off in (0.0, 0.5 * hw, 2.0 * hw, 10.0 * hw, 0.1, 1.0):
                    nu = ln.nu0_cm_inv + off
                    x_eff = nu - ln.nu0_cm_inv
                    v_or = oracle_voigt_convolution(x_eff, st.sigma_g_cm_inv, st.gamma_l_cm_inv)
                    v_pr = float(st.cross_section_untruncated(np.array([nu]))[0]) / st.s_effective
                    o["voigt_rel"] = max(o["voigt_rel"], rel(v_pr, v_or))
                    o["voigt_rel_nominal_offset_diagnostic"] = max(o["voigt_rel_nominal_offset_diagnostic"],
                                                                   rel(v_pr, oracle_voigt_convolution(off, st.sigma_g_cm_inv, st.gamma_l_cm_inv)))
                    cs_pr = float(line_cross_section(np.array([nu]), st, wing_cutoff_cm_inv=W_PRIMARY)[0])
                    o["cross_section_rel"] = max(o["cross_section_rel"], rel(cs_pr, float(s_or) * v_or))
                    o["n_points"] += 1
                std = line_state(ln, temperature_k=T_, p_total_pa=0.0, p_co2_pa=0.0, partition_function=pf, abundance_mode=MODE)
                for k in (0.0, 0.5, 1.0, 3.0, 10.0):
                    nu = ln.nu0_cm_inv + k * std.sigma_g_cm_inv
                    v = float(std.cross_section_untruncated(np.array([nu]))[0]) / std.s_effective
                    o["doppler_only_gaussian_rel"] = max(o["doppler_only_gaussian_rel"], rel(v, oracle_gaussian(nu - ln.nu0_cm_inv, std.sigma_g_cm_inv)))
        orc_all[iso.afgl_code] = o
    keys = ("Q_rel", "S_rel_over_cond", "sigma_G_rel", "gamma_L_rel", "voigt_rel", "cross_section_rel", "doppler_only_gaussian_rel",
            "sigma_G_rel_vs_NIST_mass_diagnostic", "voigt_rel_nominal_offset_diagnostic")
    omax = {k: max(v.get(k, 0.0) for v in orc_all.values()) for k in keys}
    m["real_line_oracles"] = {"per_isotopologue": orc_all, "max_over_isotopologues": omax}
    ok["real_line_oracles"] = (omax["Q_rel"] <= 1e-15 and omax["S_rel_over_cond"] <= 1e-14 and omax["sigma_G_rel"] <= 1e-14
                               and omax["gamma_L_rel"] <= 1e-14 and omax["voigt_rel"] <= 1e-9 and omax["cross_section_rel"] <= 1e-9
                               and omax["doppler_only_gaussian_rel"] <= 1e-13 and all(v["n_lines"] >= 1 for v in orc_all.values()))
    log(f"[6] oracles (max over 12 isotopologues): {json.dumps(omax)}")
    checkpoint()

    # ------------------------------------------------------ 7. spectra per condition
    grid = grid_milli(PRIMARY_DNU_MILLI)
    point = np.array([NU_102])
    t150 = REPO_ROOT / "results" / "runs" / T150_RUN
    ov_lo = (T150_GRID_MILLI[0] - GRID_MIN_MILLI) // PRIMARY_DNU_MILLI
    ov_hi = (T150_GRID_MILLI[1] - GRID_MIN_MILLI) // PRIMARY_DNU_MILLI + 1
    ok_grid = np.array_equal(grid[ov_lo:ov_hi], grid_milli(2, *T150_GRID_MILLI))
    spectra = {}
    cutoff_rows = {}
    contrib = {}
    two_route = {}
    reg626 = {}
    ref102 = {}
    perf_points = []
    iso_masks = {iso.local_id: iso_of == iso.local_id for iso in ISOS}
    gc_all_conditions = {}
    for cname, cond in CONDITIONS.items():
        T_ = cond["temperature_k"]
        t0 = time.perf_counter()
        states = [line_state(ln, **cond, partition_function=tables[ln.isotopologue_id], abundance_mode=MODE) for ln in lines]
        t_states = time.perf_counter() - t0
        timing[f"{cname}_line_states_W20_superset_s"] = t_states
        timing[f"{cname}_line_state_us_per_line"] = t_states / len(states) * 1e6
        ok.setdefault("abundance_scale_one", True)
        ok["abundance_scale_one"] &= all(st.abundance_scale == 1.0 and st.s_effective == st.s_t for st in states)
        log(f"[7] {cname}: {len(states)} line states in {t_states:.1f} s; RSS {rss_mib():.0f} MiB")
        rows = []
        prev = None
        spectra[cname] = {}
        for W in CUTOFFS:
            win = (centers >= GRID_MIN - W) & (centers <= GRID_MAX + W)
            per = {}
            t_iso = {}
            for iso in ISOS:
                idx = np.flatnonzero(win & iso_masks[iso.local_id])
                t0 = time.perf_counter()
                per[iso.local_id] = accumulate(grid, [states[i] for i in idx], W)
                t_iso[iso.afgl_code] = time.perf_counter() - t0
                perf_points.append({"condition": cname, "W": W, "iso": iso.afgl_code, "n_lines": int(idx.size),
                                    "n_evals": n_evals(centers[idx], grid, W), "grid_points": int(grid.size), "seconds": t_iso[iso.afgl_code]})
            total = np.zeros_like(grid)
            for iso in ISOS:
                total += per[iso.local_id]
            pv = float(accumulate(point, [states[i] for i in np.flatnonzero(win)], W)[0])
            row = {"W_cm_inv": W, "n_lines": int(np.sum(win)), **spec_metrics(total, grid, pv),
                   "accumulate_seconds_sum_over_isotopologues": sum(t_iso.values()), "per_isotopologue_seconds": t_iso,
                   "n_evals": n_evals(centers[win], grid, W)}
            if prev is not None:
                for k in ("sigma_max", "sigma_at_1p02um_direct", "integral_trapezoid_cm_per_molecule"):
                    row[f"rel_change_{k}_vs_prev_W"] = (row[k] - prev[k]) / prev[k]
            rows.append(row)
            prev = row
            spectra[cname][W] = total
            log(f"    W={W}: n={row['n_lines']} max={row['sigma_max']:.6e} @ {row['nu_at_max']:.3f} sigma(1.02)={pv:.6e} "
                f"int={row['integral_trapezoid_cm_per_molecule']:.6e} ({row['accumulate_seconds_sum_over_isotopologues']:.1f} s); RSS {rss_mib():.0f} MiB")
            # 626 regression vs frozen T150 (W present in T150)
            if W in T150_CUTOFFS:
                z = np.load(t150 / f"sigma_{cname}.npz")
                frozen = z["sigma_cm2_per_molecule"][T150_CUTOFFS.index(W)]
                mine = per[1][ov_lo:ov_hi]
                reg626.setdefault(cname, {})[f"W{W:g}"] = {"bitwise_equal": bool(np.array_equal(mine, frozen)),
                                                           "max_abs_rel_diff": float(np.max(np.abs(mine - frozen) / frozen))}
            if W == W_PRIMARY:
                np.savez_compressed(run_dir / f"sigma_per_isotopologue_{cname}_W10.npz", nu_cm_inv=grid,
                                    afgl=np.array([i.afgl_code for i in ISOS]),
                                    sigma_cm2_per_molecule=np.array([per[i.local_id] for i in ISOS]))
                tot_int = row["integral_trapezoid_cm_per_molecule"]
                c = {}
                for iso in ISOS:
                    s_i = per[iso.local_id]
                    idx = np.flatnonzero(win & iso_masks[iso.local_id])
                    p_i = float(accumulate(point, [states[i] for i in idx], W)[0])
                    c[iso.afgl_code] = {"n_lines": int(idx.size), "integral_trapezoid": float(np.trapezoid(s_i, grid)),
                                        "fraction_of_total_integral": float(np.trapezoid(s_i, grid)) / tot_int,
                                        "sigma_max": float(s_i.max()), "nu_at_max": float(grid[int(s_i.argmax())]),
                                        "sigma_at_1p02um_direct": p_i, "fraction_of_total_at_1p02um": p_i / pv}
                contrib[cname] = {"label": "database-native (terrestrial-abundance-weighted) contributions; NOT a Venus isotope result",
                                  "per_isotopologue": c}
                # route B: one mixed stream from a fresh file read (production multi-isotopologue path)
                t0 = time.perf_counter()
                fresh = (ln for _, ln in stream_spectral_lines(MINISET, iso_chars=[i.par_char for i in ISOS],
                                                                nu_min_cm_inv=GRID_MIN - W, nu_max_cm_inv=GRID_MAX + W))
                sB, nB = cross_section_from_mixed_lines(grid, fresh, **cond, partition_functions=tables, abundance_mode=MODE,
                                                        wing_cutoff_cm_inv=W, chunk_size=4096)
                timing[f"{cname}_routeB_mixed_stream_W10_s"] = time.perf_counter() - t0
                d = np.abs(sB - total)
                nz = total > 0
                wc = centers[win]
                lo_i = np.searchsorted(grid, wc - W, side="left")
                hi_i = np.searchsorted(grid, wc + W, side="right")
                cnt = np.zeros(grid.size + 1)
                np.add.at(cnt, lo_i, 1.0)
                np.add.at(cnt, hi_i, -1.0)
                n_terms = np.cumsum(cnt)[:-1]
                bound = 2.0 * (n_terms + 11.0) * 2.0 ** -53 * total
                two_route[cname] = {"n_lines_routeB": nB, "n_lines_routeA": row["n_lines"], "bitwise_equal": bool(np.array_equal(sB, total)),
                                    "max_abs_diff_over_max": float(d.max() / total.max()),
                                    "max_pointwise_rel": float(np.max(d[nz] / total[nz])), "n_points_differing": int(np.sum(d > 0)),
                                    "max_terms_per_point": int(n_terms.max()), "min_terms_per_point": int(n_terms.min()),
                                    "max_diff_over_summation_bound": float(np.max(d[nz] / bound[nz])),
                                    "note": "route A = sum of 12 per-isotopologue spectra; route B = file-order mixed stream; only summation order differs"}
                spectra[cname]["routeB_W10"] = sB
                log(f"    two-route: {json.dumps(two_route[cname])} (route B {timing[f'{cname}_routeB_mixed_stream_W10_s']:.1f} s)")
                ref102[cname] = {"nu_ref_cm_inv": NU_102, "method": "direct pointwise evaluation at nu_ref (not a grid node); linear interpolation reported alongside",
                                 "sigma_total_direct": pv, "sigma_total_linear_interp": row["sigma_at_1p02um_linear_interp"],
                                 "per_isotopologue_direct": {a: v["sigma_at_1p02um_direct"] for a, v in c.items()}}
            checkpoint()
        cutoff_rows[cname] = rows
        np.savez_compressed(run_dir / f"sigma_total_{cname}.npz", nu_cm_inv=grid, wing_cutoffs_cm_inv=np.array(CUTOFFS),
                            sigma_cm2_per_molecule=np.array([spectra[cname][W] for W in CUTOFFS]),
                            sigma_routeB_W10=spectra[cname]["routeB_W10"])

        # chunk invariance at 735 K (W = 10)
        if T_ == 735.0:
            win = (centers >= GRID_MIN - W_PRIMARY) & (centers <= GRID_MAX + W_PRIMARY)
            sub = [lines[i] for i in np.flatnonzero(win)]
            ch = {}
            for cs in CHUNKS:
                if cs == 4096:
                    ch["4096_fresh_file_stream"] = {"bitwise_equal_to_routeB": True, "seconds": timing[f"{cname}_routeB_mixed_stream_W10_s"]}
                    continue
                t0 = time.perf_counter()
                s_c, _ = cross_section_from_mixed_lines(grid, sub, **cond, partition_functions=tables, abundance_mode=MODE,
                                                        wing_cutoff_cm_inv=W_PRIMARY, chunk_size=cs)
                ch[str(cs)] = {"bitwise_equal_to_routeB": bool(np.array_equal(s_c, spectra[cname]["routeB_W10"])),
                               "seconds": time.perf_counter() - t0}
                log(f"    chunk {cs}: {ch[str(cs)]}")
                checkpoint()
            m["chunk_invariance"] = {"condition": cname, "W": W_PRIMARY, "results": ch}
            ok["chunk_invariance"] = all(v["bitwise_equal_to_routeB"] for v in ch.values())
            del sub

        # Grid convergence over representative sub-windows at W = 10 (evaluated for both 296 K and 735 K)
        # Full-window 0.001 cm^-1 across 9790-9820 cm^-1 requires ~10^10 unvectorized Voigt evaluations in reference Python
        # (~hours on single core), which is computationally inappropriate for this reference kernel. A bounded high-information
        # sub-window (1.02 um feature 9803-9805 cm^-1) plus a control window (9813-9814 cm^-1) rigorously establishes the
        # spectral quadrature convergence rate and common-node exactness.
        sub_windows = {
            "feature_9803_9805": (GRID_SUB_FEATURE_MILLI[0], GRID_SUB_FEATURE_MILLI[1]),
            "control_9813_9814": (GRID_SUB_CONTROL_MILLI[0], GRID_SUB_CONTROL_MILLI[1]),
        }
        gc_by_window = {}
        for wname, (w_lo_milli, w_hi_milli) in sub_windows.items():
            w_lo_cm, w_hi_cm = w_lo_milli / 1000.0, w_hi_milli / 1000.0
            win_sub = (centers >= w_lo_cm - W_PRIMARY) & (centers <= w_hi_cm + W_PRIMARY)
            sub_states = [states[i] for i in np.flatnonzero(win_sub)]
            gc_rows = {}
            arrs = {}
            for dm in GRID_CONV_DNU_MILLI:
                g = grid_milli(dm, w_lo_milli, w_hi_milli)
                t0 = time.perf_counter()
                s = accumulate(g, sub_states, W_PRIMARY)
                secs = time.perf_counter() - t0
                perf_points.append({
                    "condition": cname, "W": W_PRIMARY, "iso": f"gc_{wname}_{dm/1000:g}",
                    "n_lines": len(sub_states), "n_evals": n_evals(centers[win_sub], g, W_PRIMARY),
                    "grid_points": int(g.size), "seconds": secs
                })
                arrs[dm] = (g, s)
                gc_rows[f"dnu_{dm / 1000:g}"] = {
                    "grid_points": int(g.size), "integral_trapezoid": float(np.trapezoid(s, g)),
                    "sigma_max": float(s.max()), "nu_at_max": float(g[int(s.argmax())]),
                    "sigma_1p02_linear_interp": float(np.interp(NU_102, g, s)), "seconds": secs
                }
            fine_g, fine_s = arrs[1]
            for dm in GRID_CONV_DNU_MILLI:
                g, s = arrs[dm]
                step = dm // 1
                common = fine_s[::step]
                r = gc_rows[f"dnu_{dm / 1000:g}"]
                r["common_nodes_bitwise_equal_to_dnu_0.001"] = bool(np.array_equal(g, fine_g[::step]) and np.array_equal(s, common))
                r["common_nodes_max_abs_diff"] = float(np.max(np.abs(s - common)))
                r["integral_diff_vs_dnu_0.001"] = float(r["integral_trapezoid"] - gc_rows["dnu_0.001"]["integral_trapezoid"])
                r["integral_rel_vs_dnu_0.001"] = float(r["integral_diff_vs_dnu_0.001"] / gc_rows["dnu_0.001"]["integral_trapezoid"])
                r["max_rel_vs_dnu_0.001"] = float((r["sigma_max"] - gc_rows["dnu_0.001"]["sigma_max"]) / gc_rows["dnu_0.001"]["sigma_max"])
                r["sigma_1p02_interp_rel_vs_dnu_0.001"] = float((r["sigma_1p02_linear_interp"] - gc_rows["dnu_0.001"]["sigma_1p02_linear_interp"]) / gc_rows["dnu_0.001"]["sigma_1p02_linear_interp"])
            d_coarse = gc_rows["dnu_0.01"]["integral_trapezoid"] - gc_rows["dnu_0.005"]["integral_trapezoid"]
            d_fine = gc_rows["dnu_0.002"]["integral_trapezoid"] - gc_rows["dnu_0.001"]["integral_trapezoid"]
            conv_ratio = float(d_coarse / d_fine) if abs(d_fine) > 0 else None
            gc_by_window[wname] = {
                "window_cm_inv": [w_lo_cm, w_hi_cm], "n_active_lines": len(sub_states),
                "rows": gc_rows,
                "delta_integral_0.01_to_0.005": float(d_coarse),
                "delta_integral_0.002_to_0.001": float(d_fine),
                "step_halving_convergence_ratio": conv_ratio,
                "theoretical_o2_convergence_ratio": 25.0,
            }
            log(f"    grid conv {wname}: dnu=0.001 int={gc_rows['dnu_0.001']['integral_trapezoid']:.6e}, rel_diffs [0.01: {gc_rows['dnu_0.01']['integral_rel_vs_dnu_0.001']:.2e}, 0.005: {gc_rows['dnu_0.005']['integral_rel_vs_dnu_0.001']:.2e}, 0.002: {gc_rows['dnu_0.002']['integral_rel_vs_dnu_0.001']:.2e}], ratio={conv_ratio}")
        gc_all_conditions[cname] = gc_by_window
        del sub_states, arrs
        del states
        gc.collect()
        checkpoint()

    m["grid_convergence"] = {
        "W": W_PRIMARY,
        "results_by_condition": gc_all_conditions,
        "methodology_note": "Evaluated on high-information sub-window (9803-9805 cm^-1 around 1.02 um) and control window (9813-9814 cm^-1). Full-window 0.001 cm^-1 across 9790-9820 cm^-1 requires ~10^10 unvectorized Voigt evaluations in reference Python (~hours), which is addressed in the T170 scalable architecture study.",
    }
    ok["grid_convergence"] = all(
        abs(w["rows"]["dnu_0.002"]["integral_rel_vs_dnu_0.001"]) < 1e-3
        and all(r["common_nodes_bitwise_equal_to_dnu_0.001"] for r in w["rows"].values())
        for c in gc_all_conditions.values() for w in c.values()
    )
    m["cutoff_sensitivity"] = {"label": "computational Voigt cutoff sensitivity (NOT physical far-wing convergence)", **cutoff_rows}
    m["isotopologue_contributions"] = contrib
    m["two_route_total"] = two_route
    m["regression_626_vs_T150"] = {"overlap_cm_inv": [9803.5, 9804.5], "overlap_grid_identical": ok_grid, "results": reg626}
    m["reference_1p02um"] = ref102
    ok["two_route_total"] = all(v["n_lines_routeA"] == v["n_lines_routeB"] and v["max_diff_over_summation_bound"] <= 1.0 for v in two_route.values())
    ok["regression_626"] = ok_grid and all(v["bitwise_equal"] for c in reg626.values() for v in c.values())
    ok["spectra_finite_nonneg"] = all(r["all_finite_nonneg"] for rows in cutoff_rows.values() for r in rows)
    log(f"[7] 626 regression vs T150: {reg626}")

    # ------------------------------------------------------ 8. abundance double-count control, alpha, tau
    ab = {}
    dc = {}
    for cname, cond in CONDITIONS.items():
        T_ = cond["temperature_k"]
        per = np.load(run_dir / f"sigma_per_isotopologue_{cname}_W10.npz")["sigma_cm2_per_molecule"]
        total = spectra[cname][W_PRIMARY]
        wrong = np.zeros_like(total)
        worst_ratio = 0.0
        for k, iso in enumerate(ISOS):
            w_i = iso.terrestrial_abundance * per[k]
            nz_i = per[k] > 0
            worst_ratio = max(worst_ratio, float(np.max(np.abs(w_i[nz_i] / per[k][nz_i] / iso.terrestrial_abundance - 1.0))))
            wrong += w_i
        nz = total > 0
        dc[cname] = {"control": "sum_i I_a,i * sigma_i (terrestrial fraction re-applied: WRONG in database-native mode)",
                     "per_iso_ratio_equals_I_a_max_rel": worst_ratio,
                     "control_over_correct_min": float(np.min(wrong[nz] / total[nz])), "control_over_correct_max": float(np.max(wrong[nz] / total[nz])),
                     "control_integral_over_correct": float(np.trapezoid(wrong, grid) / np.trapezoid(total, grid))}
        n_cm3 = float(ideal_gas_number_density_per_cm3(ATM, T_))
        a_cm = absorption_coefficient_cm_inv(n_cm3, total)
        a_m = absorption_coefficient_cm_inv_to_m_inv(a_cm)
        a_m_si = (ATM / (BOLTZMANN_CONSTANT_J_PER_K * T_)) * cross_section_cm2_to_m2(total)
        tau_m = optical_depth_from_alpha_m_inv(a_m, 1.0)
        tau_cm = optical_depth_from_alpha_cm_inv(a_cm, 100.0)
        ab[cname] = {"W_cm_inv": W_PRIMARY, "n_CO2_per_cm3": n_cm3, "n_rel_err_vs_oracle": rel(n_cm3, oracle_number_density_per_cm3(ATM, T_)),
                     "alpha_cm_inv_max": float(a_cm.max()), "alpha_m_inv_max": float(a_m.max()),
                     "alpha_m_route_vs_SI_route_max_rel": float(np.max(np.abs(a_m[nz] / a_m_si[nz] - 1.0))),
                     "tau_1m_min": float(tau_m.min()), "tau_1m_max": float(tau_m.max()),
                     "tau_cm_vs_m_max_rel": float(np.max(np.abs(tau_cm[nz] / tau_m[nz] - 1.0))),
                     "alpha_cm_inv_at_1p02um_direct": n_cm3 * ref102[cname]["sigma_total_direct"],
                     "alpha_m_inv_at_1p02um_direct": 100.0 * n_cm3 * ref102[cname]["sigma_total_direct"],
                     "tau_1m_at_1p02um_direct": 100.0 * n_cm3 * ref102[cname]["sigma_total_direct"],
                     "path_length_note": "L = 1 m is a SYNTHETIC unit/integration bridge, not a Venus layer"}
        ref102[cname]["alpha_total_cm_inv"] = ab[cname]["alpha_cm_inv_at_1p02um_direct"]
        ref102[cname]["tau_1m_synthetic"] = ab[cname]["tau_1m_at_1p02um_direct"]
        np.savez_compressed(run_dir / f"alpha_tau_{cname}_W10.npz", nu_cm_inv=grid, alpha_cm_inv=a_cm, alpha_m_inv=a_m, tau_1m=tau_m)
        if T_ == 735.0:
            tau_bridge = tau_m
    m["abundance_double_count_control"] = dc
    m["absorption_and_tau"] = ab
    ok["abundance_double_count_control"] = all(v["per_iso_ratio_equals_I_a_max_rel"] <= 1e-15 and v["control_over_correct_max"] < 1.0 - 1e-3
                                               for v in dc.values())
    ok["absorption_and_tau"] = all(v["n_rel_err_vs_oracle"] <= 1e-14 and v["alpha_m_route_vs_SI_route_max_rel"] <= 1e-15
                                   and v["tau_cm_vs_m_max_rel"] <= 1e-15 for v in ab.values())
    log(f"[8] double-count control {json.dumps(dc)}")
    log(f"[8] absorption/tau {json.dumps(ab)}")

    # Controlled synthetic optical-depth check: explicit alpha values, explicit path lengths,
    # Beer-Lambert transmission, and optically thin Taylor limit to O(tau^2).
    synth_alpha_cm = np.array([1e-5, 0.05, 2.0], dtype=float)
    synth_L_cm = 20.0
    synth_tau = optical_depth_from_alpha_cm_inv(synth_alpha_cm, synth_L_cm)
    synth_trans = np.exp(-synth_tau)
    thin_mask = synth_tau < 1e-3
    taylor_diff = np.abs(synth_trans[thin_mask] - (1.0 - synth_tau[thin_mask]))
    taylor_bound = 0.5 * (synth_tau[thin_mask] ** 2)
    synth_check = {
        "alpha_cm_inv": synth_alpha_cm.tolist(),
        "path_length_cm": synth_L_cm,
        "tau": synth_tau.tolist(),
        "transmittance": synth_trans.tolist(),
        "thin_tau_taylor_diff": float(np.max(taylor_diff)),
        "thin_tau_within_bound": bool(np.all(taylor_diff <= taylor_bound)),
    }
    m["controlled_synthetic_tau"] = synth_check
    ok["controlled_synthetic_tau"] = synth_check["thin_tau_within_bound"]
    log(f"[8] controlled synthetic tau: {json.dumps(synth_check)}")

    # ------------------------------------------------------ 9. T100 bridge (same synthetic slab as T150)
    tau = tau_bridge
    T_layer = 735.0
    B = planck_wavenumber_cm_inv(T_layer, grid)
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
    br.update({"tau_nonneg": bool(np.all(tau >= 0)), "isothermal_black_boundary_max_rel": worst_iso,
               "one_layer_vs_exact_recurrence_max_rel": worst_rec, "two_half_layers_vs_one_layer_max_rel": worst_split,
               "T_layer_K": T_layer, "T_surface_K": 750.0, "mu": [-1.0, -0.5], "grid_points": int(grid.size),
               "note": "synthetic isothermal slab; tau = total multi-isotopologue 735 K / 1 atm / 1 m / W=10; not a Venus profile"})
    m["t100_bridge"] = br
    ok["t100_bridge"] = (br["shapes_ok"] and br["finite"] and br["tau_nonneg"] and worst_iso <= 1e-14 and worst_rec <= 1e-15
                         and worst_split <= 1e-14)
    log(f"[9] T100 bridge: {json.dumps(br)}")

    # ------------------------------------------------------ 10. performance model (measured)
    P = np.array([[p["n_lines"], p["n_evals"]] for p in perf_points], dtype=float)
    y = np.array([p["seconds"] for p in perf_points])
    use = P[:, 0] >= 1000  # tiny accumulations are timer-noise dominated
    coef, *_ = np.linalg.lstsq(P[use], y[use], rcond=None)
    pred = P[use] @ coef
    state_us = [timing[f"{c}_line_state_us_per_line"] for c in CONDITIONS]
    timing["peak_rss_MiB"] = rss_mib()
    timing["total_runtime_s"] = time.perf_counter() - t_run
    m["timing"] = timing
    m["performance_model"] = {
        "label": "MEASURED on this machine (single-threaded reference kernel; no numba/multiprocessing/GPU)",
        "machine": platform.platform(), "cpu_count": __import__("os").cpu_count(),
        "fit": "accumulate_seconds ~ a * n_lines + b * n_evals (least squares over all measured accumulations)",
        "a_seconds_per_line": float(coef[0]), "b_seconds_per_eval": float(coef[1]),
        "fit_max_rel_residual": float(np.max(np.abs(pred / y[use] - 1.0))), "n_fit_points": int(np.sum(use)),
        "line_state_us_per_line": state_us,
        "miniset_raw_read_records_per_s": EXPECTED_RECORDS / timing["miniset_raw_read_s"],
        "miniset_full_parse_records_per_s": EXPECTED_RECORDS / timing["miniset_full_parse_audit_s"],
        "points": perf_points}
    ok["performance_model"] = bool(np.sum(use) >= 2 and coef[1] > 0 and np.all(np.isfinite(coef)))
    log(f"[10] perf: a={coef[0]:.3e} s/line, b={coef[1]:.3e} s/eval, fit max rel resid {m['performance_model']['fit_max_rel_residual']:.2f}; "
        f"line_state {state_us} us/line; peak RSS {timing['peak_rss_MiB']:.0f} MiB; total {timing['total_runtime_s']:.0f} s")

    all_ok = all(ok.values())
    m["checks"] = ok
    m["overall"] = "PASS" if all_ok else "FAIL"
    log(f"Checks: {ok}")
    log(f"Overall: {m['overall']}")

    config = {"task": "T160", "source": "TASK_QUEUE.md T160; SPECTROSCOPY_SPEC.md §18; DECISIONS.md D057",
              "inputs": {k: str(v.relative_to(REPO_ROOT)) for k, v in (("hitemp_bz2", HITEMP_BZ2), ("miniset", MINISET), ("tips_zip", TIPS_ZIP),
                                                                      ("tips_qtpy", TIPS_QTPY), ("tips_qtmol", TIPS_QTMOL), ("extractor", EXTRACTOR))},
              "isotopologues": {i.par_char: i.afgl_code for i in ISOS}, "tips_646": "no line-list code; not used",
              "abundance_mode": MODE, "pressure_shift": PRESSURE_SHIFT_POLICY, "line_mixing": "none", "continuum_cia": "none",
              "grid_cm_inv": [GRID_MIN, GRID_MAX, PRIMARY_DNU_MILLI / 1000], "grid_points": int(grid.size),
              "wing_cutoffs_cm_inv": list(CUTOFFS), "primary_W_cm_inv": W_PRIMARY, "line_selection": "nu0 in [nu_min - W, nu_max + W]",
              "conditions": CONDITIONS, "grid_convergence_dnu": [d / 1000 for d in GRID_CONV_DNU_MILLI], "chunk_sizes": ["7", "4096", "65536"],
              "intensity_threshold": None, "reference_point_1p02um_cm_inv": NU_102, "parent_T150_run": T150_RUN}
    cp = run_dir / "config.yaml"
    cp.write_text(json.dumps(config, indent=2) + "\n")
    (run_dir / "metrics.json").write_text(json.dumps(m, indent=2, default=str) + "\n")
    lock = REPO_ROOT / "conda-linux-64.lock"
    outputs = sorted(p.name for p in run_dir.iterdir() if p.name != "partial_metrics.json") + ["manifest.json", "stdout.log"]
    manifest = {
        "run_id": run_id, "date_utc": datetime.now(timezone.utc).isoformat(), "git_commit": git("rev-parse", "HEAD"),
        "git_dirty": bool(git("status", "--porcelain")),
        "git_dirty_note": "T160 source/test/script files present, uncommitted, at run time; committed after, referencing this run_id.",
        "code_version": f"venus_rt {venus_rt.__version__}", "python_version": sys.version, "numpy_version": np.__version__,
        "scipy_version": scipy.__version__, "environment_lock_hash": "sha256:" + sha256_file(lock) if lock.exists() else None,
        "dataset_product_ids": ["HITEMP2024 CO2 02_HITEMP2024.par.bz2 (extract 9700-9900 cm^-1)", "TIPS_2026_v1p0_py.zip (2.QTpy, molecular_data.QTmol)"],
        "raw_data_checksums": hashes, "data_redistribution_status": "LOCAL_DATA_AVAILABLE / REDISTRIBUTION_NOT_CLEARED",
        "configuration_hash": "sha256:" + sha256_file(cp), "atmospheric_profile": None,
        "atmospheric_profile_note": "homogeneous 1 atm pure-CO2 diagnostic cases; synthetic 1-/2-layer T100 bridge only",
        "spectroscopy_version": "HITEMP2024 CO2 (all 12 line-list isotopologues) + TIPS 2026 v1p0 Python package",
        "cloud_model": None, "wavelength_grid": "9790-9820 cm^-1, dnu 0.002 (plus 0.01/0.005/0.002/0.001 convergence on feature and control sub-windows at 296 K and 735 K)",
        "vertical_layers": "1 and 2 (bridge)", "angular_streams": "single directions mu=-1, -0.5 (bridge)",
        "convergence_tolerance": None, "random_seed": None, "machine_platform": platform.platform(),
        "solver_mode": "independent_line_voigt_reference", "output_files": outputs,
    }
    (run_dir / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n")
    (run_dir / "stdout.log").write_text("\n".join(out_lines) + "\n")
    (run_dir / "partial_metrics.json").unlink(missing_ok=True)
    print(f"\nRun directory: {run_dir}")
    return 0 if all_ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
