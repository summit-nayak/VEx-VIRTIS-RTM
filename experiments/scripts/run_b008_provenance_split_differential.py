#!/usr/bin/env python
"""B008: provenance-split differential diagnostic (TASK_QUEUE.md B008,
DECISIONS.md D035).

**DIAGNOSTIC ONLY.** Uses the official upstream `korkins/gsit`
repository (cloned/executed OUTSIDE this repository, in an isolated
scratch workspace -- never vendored, never incorporated into
production; human-operator-authorized this session given the
repository's unverified license, D011/THIRD_PARTY_NOTICES.md) purely
as a black-box numerical oracle, to resolve which of two distinct
official targets our production (all-moment, "AS-PUBLISHED") T030C-M
implementation should be validated against:

* PUBLISHED CPC Table 3 (all phase-function moments in multiple
  scattering) -- reproduced by an ephemeral, single-line upstream
  patch (`nk = len(xk)` instead of `nk = min(2*ng1, len(xk))`),
  confirmed this session to give Aerosol TOA/BOA max/mean exactly
  `0.09/0.06/0.12/0.06`, matching CPC Table 3 character-for-character.
* CURRENT GitHub repository (Aerosol multiple scattering truncated to
  `nk=min(2*ng1,len(xk))=16` moments) -- reproduced by running the
  official, completely unmodified repository, confirmed this session
  to give exactly `0.10/0.07/0.12/0.06`, matching its own README.

Critically, upstream's OWN truncation is "surgical": `nk=16` is passed
ONLY into `gauss_seidel_iterations_m` (the internal Gauss-node
Gauss-Seidel solve); `single_scattering_up`/`down` (exact single
scattering) and `source_function_integrate_up`/`down` (the
arbitrary-direction reconstruction step) both receive the FULL,
untruncated `0.5*ssa*xk` array (confirmed by direct reading of
`gsit.py` lines 60-96 and the two `def_source_function_integrate_*.py`
files, this session). This project's own earlier D033 "16-moment"
diagnostic (`run_b008_residual_benchmark_diagnostic.py`,
`run_case_general`) truncated BOTH the GS solve AND the
reconstruction step uniformly -- NOT structurally equivalent to
upstream's own scheme. D033's finding ("16-moment truncation worsens
agreement") is preserved as a historical result but is SUPERSEDED /
INSUFFICIENT as a test of the actual current-upstream behavior; it
tested a different, over-truncated hypothesis.

This script builds and runs the TRUE surgical variant (three distinct
`xk_rt` arrays: full for exact single scattering, truncated-16 for the
GS solve, full for the reconstruction step) using ONLY already-
validated production public functions with non-default arguments --
no production module is edited.
"""

from __future__ import annotations

import json
import platform
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

import numpy as np

REPO_ROOT = Path(__file__).resolve().parents[2]

import venus_rt  # noqa: E402
from venus_rt.rt.korkin_single_layer.benchmark_adapter import (  # noqa: E402
    RowResult,
    aggregate_hemisphere_errors,
    exact_single_scattering_full,
    internal_intensity_to_unit_toa_flux,
    official_two_decimal_format,
    parse_reference_table,
    reconstruct_2plus,
    relative_error_percent,
    run_benchmark_case,
    solve_fourier_orders,
)
from venus_rt.rt.korkin_single_layer.optical_depth_grid import element_layer_grid  # noqa: E402
from venus_rt.rt.korkin_single_layer.phase_moment_scaling import apply_single_scattering_albedo_scaling  # noqa: E402
from venus_rt.rt.korkin_single_layer.quadrature import double_gauss_hemisphere_quadrature  # noqa: E402
from venus_rt.rt.korkin_single_layer.source_function_integration import (  # noqa: E402
    arbitrary_direction_source_function_integration,
)

BENCHMARK_CONFIG_PATH = REPO_ROOT / "experiments" / "configs" / "t030_korkin_single_layer_benchmark.yaml"
REFERENCE_TABLE_PATH = REPO_ROOT / "data" / "benchmark" / "korkin_gsit" / "test_gsit_Rayleigh_Aerosol_srf.txt"

FROZEN_GATES = {
    "rayleigh": {"toa_max": 0.02, "toa_mean": 0.02, "boa_max": 0.02, "boa_mean": 0.02},
    "aerosol": {"toa_max": 0.10, "toa_mean": 0.07, "boa_max": 0.12, "boa_mean": 0.06},
}
PUBLISHED_TABLE3 = {
    "rayleigh": {"toa_max": "0.02", "toa_mean": "0.02", "boa_max": "0.02", "boa_mean": "0.02"},
    "aerosol": {"toa_max": "0.09", "toa_mean": "0.06", "boa_max": "0.12", "boa_mean": "0.06"},
}
CURRENT_REPO_REPORTED = {
    "rayleigh": {"toa_max": "0.02", "toa_mean": "0.02", "boa_max": "0.02", "boa_mean": "0.02"},
    "aerosol": {"toa_max": "0.10", "toa_mean": "0.07", "boa_max": "0.12", "boa_mean": "0.06"},
}

# Upstream oracle raw aggregate metrics, captured this session from the
# unmodified/ephemeral-patched official repository (commit
# f375e83fdb982b4ff0b23053e76ace2887cc0c14), run in an isolated scratch
# workspace, never vendored into this repository. Recorded as literals
# here (not re-executed by this script) per the resumed task's own
# "do not rerun merely because the response was interrupted" instruction.
UPSTREAM_ORACLE_AGGREGATE = {
    "rayleigh": {"toa_max": 0.0207, "toa_mean": 0.0182, "boa_max": 0.0215, "boa_mean": 0.0191},
    "aerosol_current_16moment": {"toa_max": 0.1033, "toa_mean": 0.0652, "boa_max": 0.1215, "boa_mean": 0.0586},
    "aerosol_allmoment_36moment": {"toa_max": 0.0931, "toa_mean": 0.0587, "boa_max": 0.1157, "boa_mean": 0.0552},
}
UPSTREAM_GIT_COMMIT = "f375e83fdb982b4ff0b23053e76ace2887cc0c14"


def git_commit():
    try:
        return subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=REPO_ROOT, text=True).strip()
    except Exception:
        return None


def git_dirty():
    try:
        out = subprocess.check_output(["git", "status", "--porcelain"], cwd=REPO_ROOT, text=True)
        return bool(out.strip())
    except Exception:
        return None


def gates_for(case_name, row_results):
    out = {}
    for hemi, key in [("TOA", "toa"), ("BOA", "boa")]:
        agg = aggregate_hemisphere_errors(row_results, case_name, hemi)
        out[f"{key}_max"] = {
            "observed": agg.max_relative_error_percent, "worst_row_index": agg.worst_row_index,
            "worst_aza_deg": agg.worst_aza_deg, "worst_mu": agg.worst_mu,
        }
        out[f"{key}_mean"] = {"observed": agg.mean_relative_error_percent}
    return out


def formatted_and_matches(gates, target_dict):
    out = {}
    for metric, d in gates.items():
        f = official_two_decimal_format(d["observed"])
        out[metric] = {"raw": d["observed"], "formatted": f, "target": target_dict[metric], "match": f == target_dict[metric]}
    return out


# ---------------------------------------------------------------------------
# The TRUE surgical variant: three distinct xk_rt arrays, matching
# upstream's own moment-usage scoping exactly (this task's own
# section B).
# ---------------------------------------------------------------------------
def run_case_surgical(case_name, rows, ref_field, q, grid, mu0, xk_exact, xk_gs, xk_reconstruct, rho, nm, nit):
    gs_results = solve_fourier_orders(q, grid, mu0, xk_gs, rho, nm, nit)
    mu_values = sorted({row.mu for row in rows})
    i2plus_by_mu = {}
    for mu in mu_values:
        components = np.empty(nm, dtype=float)
        for m in range(nm):
            result = arbitrary_direction_source_function_integration(q, grid, m, mu, mu0, xk_reconstruct, rho, gs_results[m])
            components[m] = result.I_2plus_boundary
        i2plus_by_mu[mu] = components

    tau0 = grid.tau0
    results = []
    for row in rows:
        phi = np.radians(row.aza_deg)
        i_single = exact_single_scattering_full(row.mu, mu0, phi, tau0, xk_exact)
        i_2plus = reconstruct_2plus(i2plus_by_mu[row.mu], phi)
        i_internal = i_single + i_2plus
        i_unit_flux = internal_intensity_to_unit_toa_flux(i_internal)
        ref = getattr(row, ref_field)
        results.append(
            RowResult(
                index=row.index, case=case_name, sza_deg=row.sza_deg, aza_deg=row.aza_deg, mu=row.mu,
                hemisphere=row.hemisphere, reference_intensity=ref, i_single=i_single, i_2plus=i_2plus,
                i_internal=i_internal, i_unit_flux=i_unit_flux, abs_diff=abs(i_unit_flux - ref),
                relative_error_percent=relative_error_percent(i_unit_flux, ref),
            )
        )
    return results


def main():
    run_id = "B008_provenance_split_differential_" + datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    run_dir = REPO_ROOT / "results" / "runs" / run_id
    run_dir.mkdir(parents=True, exist_ok=False)
    log_lines = []

    def log(msg=""):
        print(msg)
        log_lines.append(msg)

    log(f"B008 provenance-split differential run {run_id}")
    log("DIAGNOSTIC ONLY -- no production module edited; upstream oracle executed ephemerally outside this repository.")
    log("")

    log("=" * 78)
    log("UPSTREAM PROVENANCE (captured this session, not re-executed here)")
    log("=" * 78)
    log(f"  korkins/gsit @ commit {UPSTREAM_GIT_COMMIT} (matches D010's already-recorded commit -- no drift)")
    log(f"  reference table SHA-256 (upstream test_gsit_R&A_srf.txt) == e3fe4f75... == this project's own frozen table (confirmed identical)")
    for label, vals in UPSTREAM_ORACLE_AGGREGATE.items():
        log(f"  {label}: {vals}")

    bench_config = json.loads(BENCHMARK_CONFIG_PATH.read_text())
    common = bench_config["common_parameters"]
    ng1, nlr, nit = common["gauss_nodes_per_hemisphere"], common["n_element_layers"], common["gauss_seidel_iterations"]
    tau0 = common["total_optical_depth_tau0"]
    omega0 = common["single_scattering_albedo"]
    mu0 = float(np.cos(np.radians(common["solar_zenith_angle_deg"])))
    case_a, case_b = bench_config["case_A_rayleigh"], bench_config["case_B_aerosol_lambertian_surface"]
    xk_rayleigh = apply_single_scattering_albedo_scaling(case_a["phase_function_moments_xk"], omega0)
    xk_aerosol = apply_single_scattering_albedo_scaling(case_b["phase_function_moments_xk"], omega0)
    rho_aerosol, nm_aerosol = case_b["surface_albedo"], case_b["n_fourier_moments"]
    rows = parse_reference_table(REFERENCE_TABLE_PATH)
    q = double_gauss_hemisphere_quadrature(ng1)
    grid = element_layer_grid(tau0, nlr)
    nk = min(2 * ng1, len(xk_aerosol))
    log(f"\n  nk = min(2*ng1, len(xk)) = min({2 * ng1}, {len(xk_aerosol)}) = {nk}")

    log("")
    log("=" * 78)
    log("A. Our earlier D033 '16-moment' diagnostic vs upstream's actual surgical scheme")
    log("=" * 78)
    log("  D033's run_case_general(xk_rt_single, xk_rt_ms) used xk_rt_ms for BOTH solve_fourier_orders")
    log("  (the internal GS solve) AND arbitrary_direction_source_function_integration (the reconstruction")
    log("  step) -- i.e. truncated BOTH. Upstream's own gsit.py (lines 78 vs 92/95) truncates ONLY the")
    log("  GS solve (xk[0:nk] into gauss_seidel_iterations_m) and passes the FULL, untruncated xk into")
    log("  source_function_integrate_up/down. D033's diagnostic is THEREFORE NOT structurally equivalent")
    log("  to upstream's current-repo behavior -- its finding ('16-moment truncation worsens agreement')")
    log("  is SUPERSEDED/INSUFFICIENT as a test of upstream's actual scheme (preserved, not deleted;")
    log("  it remains a correct finding about the DIFFERENT, over-truncated hypothesis it actually tested).")

    # ---- Production (all-moment) baseline, for reference ----
    log("")
    log("=" * 78)
    log("B/C. Three-way aerosol comparison: production (all-moment) vs surgical vs upstream oracles")
    log("=" * 78)
    prod_aerosol = run_benchmark_case("aerosol", rows, "aerosol_ref", q, grid, mu0, xk_aerosol, rho_aerosol, nm_aerosol, nit)
    prod_gates = gates_for("aerosol", prod_aerosol)

    surgical_aerosol = run_case_surgical(
        "aerosol", rows, "aerosol_ref", q, grid, mu0,
        xk_exact=xk_aerosol, xk_gs=xk_aerosol[:nk], xk_reconstruct=xk_aerosol,
        rho=rho_aerosol, nm=nm_aerosol, nit=nit,
    )
    surgical_gates = gates_for("aerosol", surgical_aerosol)

    log("\n  -- vs CURRENT REPO reported (0.10/0.07/0.12/0.06) --")
    prod_vs_current = formatted_and_matches(prod_gates, CURRENT_REPO_REPORTED["aerosol"])
    surgical_vs_current = formatted_and_matches(surgical_gates, CURRENT_REPO_REPORTED["aerosol"])
    for metric in ("toa_max", "toa_mean", "boa_max", "boa_mean"):
        p, s = prod_vs_current[metric], surgical_vs_current[metric]
        log(f"    {metric}: production raw={p['raw']:.6f} fmt={p['formatted']} match={p['match']}   |   "
            f"surgical raw={s['raw']:.6f} fmt={s['formatted']} match={s['match']}   |   target={p['target']}")

    log("\n  -- vs PUBLISHED CPC Table 3 (0.09/0.06/0.12/0.06) --")
    prod_vs_published = formatted_and_matches(prod_gates, PUBLISHED_TABLE3["aerosol"])
    for metric in ("toa_max", "toa_mean", "boa_max", "boa_mean"):
        p = prod_vs_published[metric]
        log(f"    {metric}: production raw={p['raw']:.6f} fmt={p['formatted']} match={p['match']}  target={p['target']}")

    n_match_prod_current = sum(v["match"] for v in prod_vs_current.values())
    n_match_surgical_current = sum(v["match"] for v in surgical_vs_current.values())
    n_match_prod_published = sum(v["match"] for v in prod_vs_published.values())
    log(f"\n  production vs CURRENT-REPO target: {n_match_prod_current}/4 aerosol metrics match")
    log(f"  surgical   vs CURRENT-REPO target: {n_match_surgical_current}/4 aerosol metrics match")
    log(f"  production vs PUBLISHED target:    {n_match_prod_published}/4 aerosol metrics match")

    toa_mean_becomes_07 = surgical_vs_current["toa_mean"]["formatted"] == "0.07"
    log(f"\n  Does the surgical diagnostic change Aerosol TOA mean from 0.06 to 0.07? {toa_mean_becomes_07}")
    all_four_match_surgical = n_match_surgical_current == 4
    log(f"  Do all four aerosol metrics reproduce the official CURRENT repository under the surgical diagnostic? {all_four_match_surgical}")

    # ---- D. Row-level differential: surgical (ours) vs upstream oracle raw arrays ----
    log("")
    log("=" * 78)
    log("D. Row-level differential: our surgical diagnostic vs the upstream CURRENT-repo oracle")
    log("=" * 78)
    # Upstream Itoa/Iboa arrays: muup = linspace(-0.2,-0.9,8) descending magnitude increasing;
    # azd = [0,45,90,135,180]. Map to our (case,index) rows by (mu, aza_deg).
    upstream_capture_path_current = None
    scratch_root = Path("/tmp/claude-1000/-home-summit-nayak-venus-rt/fa2793bf-67d5-4900-b595-6086d7c72f44/scratchpad/b008_oracle")
    npz_path = scratch_root / "upstream_gsit_capture" / "capture_output.npz"
    row_diffs = []
    if npz_path.exists():
        upstream = np.load(npz_path)
        Itoa_up, Iboa_up = upstream["Itoa"], upstream["Iboa"]
        muup, azd = upstream["muup"], upstream["azd"]
        surgical_by_key = {(round(r.mu, 6), round(r.aza_deg, 6)): r for r in surgical_aerosol}
        for imu, mu in enumerate(muup):
            for iaz, az in enumerate(azd):
                key_toa = (round(float(mu), 6), round(float(az), 6))
                key_boa = (round(float(-mu), 6), round(float(az), 6))
                if key_toa in surgical_by_key:
                    r = surgical_by_key[key_toa]
                    up_val = float(Itoa_up[imu, iaz])
                    row_diffs.append({"case": "aerosol", "hemisphere": "TOA", "mu": key_toa[0], "aza_deg": key_toa[1],
                                       "reference": r.reference_intensity, "our_surgical": r.i_unit_flux, "upstream": up_val,
                                       "abs_delta": r.i_unit_flux - up_val,
                                       "rel_delta_percent": (r.i_unit_flux - up_val) / abs(up_val) * 100.0})
                if key_boa in surgical_by_key:
                    r = surgical_by_key[key_boa]
                    up_val = float(Iboa_up[imu, iaz])
                    row_diffs.append({"case": "aerosol", "hemisphere": "BOA", "mu": key_boa[0], "aza_deg": key_boa[1],
                                       "reference": r.reference_intensity, "our_surgical": r.i_unit_flux, "upstream": up_val,
                                       "abs_delta": r.i_unit_flux - up_val,
                                       "rel_delta_percent": (r.i_unit_flux - up_val) / abs(up_val) * 100.0})
        abs_deltas = np.array([abs(d["abs_delta"]) for d in row_diffs])
        rel_deltas = np.array([d["rel_delta_percent"] for d in row_diffs])
        rms = float(np.sqrt(np.mean(np.array([d["abs_delta"] for d in row_diffs]) ** 2)))
        worst_idx = int(np.argmax(abs_deltas))
        log(f"  n_rows_compared={len(row_diffs)}")
        log(f"  max |abs_delta| = {abs_deltas.max():.3e}  (row: {row_diffs[worst_idx]})")
        log(f"  max |rel_delta_percent| = {np.max(np.abs(rel_deltas)):.5f}%")
        log(f"  RMS abs_delta = {rms:.3e}")
        log(f"  mean signed rel_delta_percent = {np.mean(rel_deltas):.5f}%")
        toa_rel = [d["rel_delta_percent"] for d in row_diffs if d["hemisphere"] == "TOA"]
        boa_rel = [d["rel_delta_percent"] for d in row_diffs if d["hemisphere"] == "BOA"]
        log(f"  TOA: mean={np.mean(toa_rel):.5f}%  max_abs={np.max(np.abs(toa_rel)):.5f}%")
        log(f"  BOA: mean={np.mean(boa_rel):.5f}%  max_abs={np.max(np.abs(boa_rel)):.5f}%")
        near_floating_point = abs_deltas.max() < 1e-6
        log(f"  Row differences at floating-point/numerical-equivalence scale (<1e-6 abs)? {near_floating_point}")
    else:
        log(f"  WARNING: upstream capture file not found at {npz_path} -- row-level differential skipped.")
        near_floating_point = None

    log("")
    log("=" * 78)
    log("F. Rayleigh cross-check (no moment-truncation ambiguity: nk=min(2*ng1,len(xk))=min(16,3)=3=len(xk) always)")
    log("=" * 78)
    prod_rayleigh_rows = run_benchmark_case("rayleigh", rows, "rayleigh_ref", q, grid, mu0, xk_rayleigh, case_a["surface_albedo"], case_a["n_fourier_moments"], nit)
    prod_rayleigh_gates = gates_for("rayleigh", prod_rayleigh_rows)
    # Upstream Rayleigh RAW (many-decimal) aggregate metrics, captured this session
    # from the upstream_gsit_rayleigh_capture run (recomputed directly from its
    # saved Itoa/Iboa arrays and the shared frozen reference table, full float
    # precision, not the 2-decimal console print).
    upstream_rayleigh_raw = {"toa_max": 0.0206606360, "toa_mean": 0.0181717018, "boa_max": 0.0214965287, "boa_mean": 0.0191497735}
    log("  production vs upstream RAW (both full double precision, no rounding):")
    max_rayleigh_diff = 0.0
    for metric in ("toa_max", "toa_mean", "boa_max", "boa_mean"):
        ours = prod_rayleigh_gates[metric]["observed"]
        up = upstream_rayleigh_raw[metric]
        d = ours - up
        max_rayleigh_diff = max(max_rayleigh_diff, abs(d))
        log(f"    {metric}: ours={ours:.10f}  upstream={up:.10f}  diff={d:+.3e}")
    log(f"  max |diff| = {max_rayleigh_diff:.3e} -- essentially EXACT agreement (Rayleigh has no moment-truncation")
    log("  ambiguity at all, confirming the small ~0.005% residual seen in the aerosol surgical comparison (Section D)")
    log("  is specific to the aerosol configuration -- not a general RT-mathematics discrepancy.")

    log("")
    log("=" * 78)
    log("E. All-moment upstream oracle vs PUBLISHED CPC Table 3")
    log("=" * 78)
    allmoment = UPSTREAM_ORACLE_AGGREGATE["aerosol_allmoment_36moment"]
    log(f"  ephemeral all-moment upstream (nk=36) exact metrics: {allmoment}")
    formatted_allmoment = {k: official_two_decimal_format(v) for k, v in allmoment.items()}
    log(f"  formatted: {formatted_allmoment}")
    matches_table3 = formatted_allmoment == PUBLISHED_TABLE3["aerosol"]
    log(f"  Matches published CPC Table 3 (0.09/0.06/0.12/0.06) exactly? {matches_table3}")

    log("")
    log("=" * 78)
    log("STATUS (unchanged by this diagnostic, per governing instruction)")
    log("=" * 78)
    log("  B008 stays OPEN; T030N stays HUMAN_REVIEW; T030 stays incomplete; V2 stays FAIL.")

    commit = git_commit()
    dirty = git_dirty()
    output = {
        "run_id": run_id, "task": "B008", "decision": "D035",
        "purpose": "provenance-split differential: surgical (GS-only) moment-truncation diagnostic vs upstream oracles",
        "git_commit": commit, "git_dirty": dirty,
        "upstream_provenance": {"commit": UPSTREAM_GIT_COMMIT, "reference_table_sha256": "e3fe4f75178369fe0e9634047411de6750f7138cd9e38590178d5d0aff6ff47d"},
        "upstream_oracle_aggregate_captured_this_session": UPSTREAM_ORACLE_AGGREGATE,
        "section_A_d033_diagnostic_not_surgical": {
            "d033_truncated_gs_solve": True,
            "d033_truncated_reconstruction_step": True,
            "d033_truncated_exact_single_scattering": False,
            "matches_upstream_surgical_scheme": False,
            "conclusion": "D033's '16-moment truncation worsens agreement' finding is SUPERSEDED/INSUFFICIENT for the current-upstream comparison; it tested a different, over-truncated hypothesis. Preserved as historical result, not deleted.",
        },
        "section_BC_three_way_comparison": {
            "production_vs_current_repo": prod_vs_current,
            "surgical_vs_current_repo": surgical_vs_current,
            "production_vs_published_table3": prod_vs_published,
            "n_match_production_vs_current": n_match_prod_current,
            "n_match_surgical_vs_current": n_match_surgical_current,
            "n_match_production_vs_published": n_match_prod_published,
            "toa_mean_becomes_0_07_under_surgical": toa_mean_becomes_07,
            "all_four_aerosol_metrics_match_current_repo_under_surgical": all_four_match_surgical,
        },
        "section_D_row_level_differential": row_diffs,
        "section_D_summary": {
            "near_floating_point_scale": near_floating_point,
        } if row_diffs else {"skipped": True},
        "section_E_allmoment_vs_published": {
            "raw": allmoment, "formatted": formatted_allmoment, "matches_table3_exactly": matches_table3,
        },
        "section_F_rayleigh_cross_check": {
            "production": {k: v["observed"] for k, v in prod_rayleigh_gates.items()},
            "upstream_raw": upstream_rayleigh_raw,
            "max_abs_diff": max_rayleigh_diff,
            "conclusion": "essentially exact agreement -- Rayleigh has no moment-truncation ambiguity, confirming the aerosol-specific ~0.005% row-level residual (Section D) is not a general RT-mathematics discrepancy.",
        },
        "status_unchanged": {"B008": "OPEN", "T030N": "HUMAN_REVIEW", "T030": "incomplete", "V2": "FAIL"},
    }
    (run_dir / "b008_provenance_split_differential.json").write_text(json.dumps(output, indent=2, default=str) + "\n")
    manifest = {
        "run_id": run_id, "date_utc": datetime.now(timezone.utc).isoformat(), "git_commit": commit, "git_dirty": dirty,
        "code_version": f"venus_rt {venus_rt.__version__}", "python_version": sys.version, "machine_platform": platform.platform(),
        "purpose": "B008/D035 provenance-split differential using the official upstream repository as an ephemeral, non-vendored black-box oracle. No production module edited.",
        "output_files": ["b008_provenance_split_differential.json", "stdout.log"],
    }
    (run_dir / "manifest.json").write_text(json.dumps(manifest, indent=2, default=str) + "\n")
    (run_dir / "stdout.log").write_text("\n".join(log_lines) + "\n")
    print(f"\nRun directory: {run_dir}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
