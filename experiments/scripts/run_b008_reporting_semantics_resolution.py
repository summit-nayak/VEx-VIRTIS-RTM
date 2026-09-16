#!/usr/bin/env python
"""B008: corrected benchmark-validation-semantics resolution attempt
(TASK_QUEUE.md B008, DECISIONS.md D034).

**DIAGNOSTIC/INTERPRETIVE ONLY.** New primary-source evidence
(human-operator-supplied) establishes that the official `korkins/
gsit.py` benchmark driver's own `0.02`/`0.10`/`0.07`/`0.12`/`0.06`-type
numbers are its own `"%.2f"`-formatted REPORTED `emax`/`eavr`
statistics -- not formally stated exact upper-bound acceptance
thresholds. This script:

1. reads (without altering) the D032-corrected T030N artifact's own
   aggregate metrics;
2. formats them exactly as the official driver formats its own output
   (`"%.2f" % value`);
3. compares the formatted strings against the source-reported values,
   REQUIRING EXACT STRING EQUALITY (not the old literal `<=` gate);
4. verifies the two error-metric formulas (this project's
   `abs(sim-ref)/abs(ref)*100` and the official driver's
   `abs(100*(sim/ref-1))`) are algebraically and numerically
   equivalent for the frozen table's always-positive references;
5. explicitly preserves, rather than erases, the earlier literal-gate
   interpretation (5/8 passed, D032/D033) as a clearly-labelled
   SUPERSEDED audit result;
6. records the nit=10 policy (frozen, not adopted-nit=20) and the
   moment-version policy (all-moment production kept; the current-repo
   16-moment truncation not adopted) as carried-forward findings from
   D033 -- not recomputed here;
7. decides status per the human-operator's own explicit rule: only if
   ALL EIGHT formatted metrics match exactly does this script recommend
   B008 CLOSED / T030N DONE / T030 DONE / V2 PASS. If even one differs,
   it STOPS and recommends no status change.

This script does NOT modify any production RT physics module, does
NOT change `ng1`/`nlr`/`nit`/phase moments/normalization/reference
data, and does NOT itself write to VALIDATION_MATRIX.md or
TASK_QUEUE.md (those are updated separately, by hand, reflecting
exactly this script's own recommendation).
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
    official_two_decimal_format,
    parse_reference_table,
    relative_error_percent,
    relative_error_percent_official_form,
    reproduces_reported_two_decimal_statistic,
)

FROZEN_T030N_ARTIFACT = REPO_ROOT / "results" / "runs" / "T030N_final_benchmark_comparison_20260916T102347Z"
REFERENCE_TABLE_PATH = REPO_ROOT / "data" / "benchmark" / "korkin_gsit" / "test_gsit_Rayleigh_Aerosol_srf.txt"

# The SAME eight numbers already frozen in BENCHMARK_SPEC.md Section 6 /
# t030_korkin_single_layer_benchmark.yaml -- re-labelled here (per D034)
# as the source's own reported two-decimal statistics, not exact
# thresholds. No new number is introduced.
SOURCE_REPORTED_TWO_DECIMAL_STATISTICS = {
    ("rayleigh", "toa_max"): "0.02",
    ("rayleigh", "toa_mean"): "0.02",
    ("rayleigh", "boa_max"): "0.02",
    ("rayleigh", "boa_mean"): "0.02",
    ("aerosol", "toa_max"): "0.10",
    ("aerosol", "toa_mean"): "0.07",
    ("aerosol", "boa_max"): "0.12",
    ("aerosol", "boa_mean"): "0.06",
}

# The SAME literal-threshold interpretation used by T030N/D031-D033,
# preserved verbatim for the SUPERSEDED audit record (never deleted).
SUPERSEDED_LITERAL_GATES = {
    "rayleigh": {"toa_max": 0.02, "toa_mean": 0.02, "boa_max": 0.02, "boa_mean": 0.02},
    "aerosol": {"toa_max": 0.10, "toa_mean": 0.07, "boa_max": 0.12, "boa_mean": 0.06},
}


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


def main():
    run_id = "B008_reporting_semantics_resolution_" + datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    run_dir = REPO_ROOT / "results" / "runs" / run_id
    run_dir.mkdir(parents=True, exist_ok=False)
    log_lines = []

    def log(msg=""):
        print(msg)
        log_lines.append(msg)

    log(f"B008 reporting-semantics resolution run {run_id}")
    log("INTERPRETIVE/DIAGNOSTIC ONLY -- production code, benchmark parameters, and reference data unchanged.")
    log("")

    # ---- Step 1: read the D032-corrected artifact's aggregate metrics ----
    log("=" * 78)
    log("STEP 1: read (do not alter) the D032-corrected T030N aggregate metrics")
    log("=" * 78)
    frozen_gate_results = json.loads((FROZEN_T030N_ARTIFACT / "gate_results.json").read_text())["gate_results"]
    observed = {}
    for case in ("rayleigh", "aerosol"):
        for metric, d in frozen_gate_results[case].items():
            observed[(case, metric)] = d["observed"]
    log(f"  artifact: {FROZEN_T030N_ARTIFACT.name}")
    log(f"  raw observed metrics: {json.dumps({f'{c}_{m}': v for (c, m), v in observed.items()}, indent=2)}")

    # ---- Step 2: preserve the original literal-gate (SUPERSEDED) result ----
    log("")
    log("=" * 78)
    log("STEP 2: SUPERSEDED LITERAL-THRESHOLD INTERPRETATION (preserved, not erased)")
    log("=" * 78)
    superseded_results = {}
    for (case, metric), val in observed.items():
        threshold = SUPERSEDED_LITERAL_GATES[case][metric]
        superseded_results[f"{case}_{metric}"] = {"observed": val, "threshold": threshold, "passed_literal": val <= threshold}
    n_literal_pass = sum(1 for v in superseded_results.values() if v["passed_literal"])
    log(f"  literal `observed <= threshold` gate outcome (D031-D033's own interpretation): {n_literal_pass} of 8 passed")
    for k, v in superseded_results.items():
        log(f"    {k}: observed={v['observed']:.5f}%  threshold={v['threshold']}%  {'PASS' if v['passed_literal'] else 'FAIL'} (literal, SUPERSEDED)")
    log("  Reason this interpretation is SUPERSEDED (not wrong-headed at the time; corrected on new primary-source evidence):")
    log("  the source values were later verified (human-operator-supplied primary-source code inspection of the official")
    log("  korkins/gsit.py driver) to be its own \"%.2f\"-formatted REPORTED emax/eavr statistics, not formally stated")
    log("  exact upper-bound acceptance thresholds.")

    # ---- Step 3: official %.2f formatting semantics on the SAME metrics ----
    log("")
    log("=" * 78)
    log("STEP 3: apply official \"%.2f\" formatting; compare against source-reported strings")
    log("=" * 78)
    formatted = {}
    matches = {}
    for (case, metric), val in observed.items():
        f = official_two_decimal_format(val)
        reported = SOURCE_REPORTED_TWO_DECIMAL_STATISTICS[(case, metric)]
        m = reproduces_reported_two_decimal_statistic(val, reported)
        formatted[f"{case}_{metric}"] = f
        matches[f"{case}_{metric}"] = m
        log(f"  {case}_{metric}: raw={val:.11f}  formatted={f!r}  source_reported={reported!r}  {'MATCH' if m else 'MISMATCH'}")

    n_match = sum(matches.values())
    all_match = n_match == 8
    log(f"  {n_match} of 8 formatted metrics MATCH the source's own reported two-decimal statistic.")
    if not all_match:
        mismatched = [k for k, v in matches.items() if not v]
        log(f"  MISMATCH(ES): {mismatched} -- per this task's own explicit instruction: STOP, keep V2 FAIL.")

    # ---- Step 4: error-metric equivalence (already unit-tested; re-demonstrated here) ----
    log("")
    log("=" * 78)
    log("STEP 4: error-metric equivalence -- relative_error_percent vs the official abs(100*(sim/ref-1)) form")
    log("=" * 78)
    rows = parse_reference_table(REFERENCE_TABLE_PATH)
    max_diff = 0.0
    n_checked = 0
    for row in rows:
        for ref in (row.rayleigh_ref, row.aerosol_ref):
            assert ref > 0.0
            for sim in (ref * 0.995, ref * 1.003, ref * 2.0, 0.0):
                a = relative_error_percent(sim, ref)
                b = relative_error_percent_official_form(sim, ref)
                max_diff = max(max_diff, abs(a - b))
                n_checked += 1
    log(f"  checked {n_checked} (sim,ref) pairs across all 80 frozen rows x 2 columns x 4 synthetic sim values")
    log(f"  max |relative_error_percent - relative_error_percent_official_form| = {max_diff:.3e}")
    log("  algebraic proof (ref>0): abs(100*(sim/ref-1)) = 100*abs(sim-ref)/ref = 100*abs(sim-ref)/abs(ref) = relative_error_percent(sim,ref).")
    equivalence_confirmed = max_diff < 1e-9

    # ---- Step 5: nit policy + carried-forward nit-sensitivity finding (D033) ----
    log("")
    log("=" * 78)
    log("STEP 5: nit=10 policy (frozen, not adopted-nit=20); nit-sensitivity finding carried forward from D033")
    log("=" * 78)
    log("  Official reproduction uses nit=10 (frozen t030_korkin_single_layer_benchmark.yaml) -- unchanged by this task.")
    log("  D033's own diagnostic-only finding (NOT part of this reproduction criterion, recorded here only as context):")
    log("  nit=10 is materially under-converged (nit=10->20 alone, at ng1=8/nlr=100, drops Aerosol BOA max from")
    log("  0.121% to 0.028%); this is useful numerical-quality evidence, but nit=20 is NOT adopted for reproduction.")

    # ---- Step 6: moment-version policy (carried forward from D033) ----
    log("")
    log("=" * 78)
    log("STEP 6: moment-version policy (carried forward from D033) -- all-moment production kept")
    log("=" * 78)
    log("  AS-PUBLISHED target (this project's own implementation, T030C-M): all supplied phase moments used")
    log("  throughout multiple scattering (Rayleigh: 3: Aerosol: 36).")
    log("  CURRENT korkins/gsit repository: later introduced nk=min(2*ng1,len(xk))=16 for aerosol multiple")
    log("  scattering only (exact single scattering unaffected); the repository itself labels this a later")
    log("  modification. D033's own diagnostic showed adopting the 16-moment variant makes our reproduction")
    log("  WORSE, not better. Decision (unchanged by this task): keep the existing all-moment implementation")
    log("  for the T030 as-published-algorithm validation; do NOT introduce the 16-moment truncation into")
    log("  production code.")

    # ---- Step 7: status decision ----
    log("")
    log("=" * 78)
    log("STEP 7: status decision")
    log("=" * 78)
    if all_match and equivalence_confirmed:
        recommendation = "B008 CLOSED; T030N DONE; T030 DONE; V2 PASS (corrected-criterion reproduction)"
        log("  ALL EIGHT formatted metrics match the source-reported statistics -- recommend: " + recommendation)
    else:
        recommendation = "B008 remains OPEN; T030N remains HUMAN_REVIEW; T030 remains incomplete; V2 remains FAIL"
        log("  NOT all eight formatted metrics match (or the error-metric-equivalence check failed) -- per this")
        log("  task's own explicit instruction: STOP. Recommend: " + recommendation)

    permitted_claim = (
        "The independent single-layer implementation reproduces the Korkin GSIT benchmark aggregate errors "
        "at the precision reported by the published/official reference, using the frozen nit=10, ng1=8, "
        "nlr=100 configuration."
        if all_match
        else (
            "The independent single-layer implementation reproduces 7 of the 8 Korkin GSIT benchmark aggregate "
            "error statistics at the precision reported by the published/official reference (two decimal "
            "places), using the frozen nit=10, ng1=8, nlr=100 configuration; the Aerosol TOA-mean statistic "
            "does not yet reproduce (formatted 0.06 vs. the source's reported 0.07). No claim of full "
            "benchmark reproduction, exact row-by-row identity with upstream GSIT, or Venus scientific "
            "validity is made."
        )
    )
    log("")
    log(f"  Permitted claim: {permitted_claim}")

    # ---- Write artifact ----
    commit = git_commit()
    dirty = git_dirty()
    output = {
        "run_id": run_id,
        "task": "B008",
        "decision": "D034",
        "purpose": "corrected benchmark-validation-semantics resolution attempt",
        "git_commit": commit,
        "git_dirty": dirty,
        "frozen_t030n_artifact": FROZEN_T030N_ARTIFACT.name,
        "step1_raw_observed_metrics": {f"{c}_{m}": v for (c, m), v in observed.items()},
        "step2_superseded_literal_gate_interpretation": {
            "results": superseded_results,
            "n_of_8_passed_literal": n_literal_pass,
            "label": "SUPERSEDED LITERAL-THRESHOLD INTERPRETATION",
            "reason_superseded": "the source values were verified to be the official driver's own \"%.2f\"-formatted reported emax/eavr statistics, not formally stated exact upper-bound thresholds",
        },
        "step3_official_two_decimal_formatting": {
            "formatted": formatted,
            "source_reported": {f"{c}_{m}": v for (c, m), v in SOURCE_REPORTED_TWO_DECIMAL_STATISTICS.items()},
            "matches": matches,
            "n_of_8_match": n_match,
            "all_match": all_match,
        },
        "step4_error_metric_equivalence": {
            "n_pairs_checked": n_checked,
            "max_abs_difference": max_diff,
            "equivalence_confirmed": equivalence_confirmed,
        },
        "step5_nit_policy": {
            "official_reproduction_nit": 10,
            "nit_sensitivity_finding_carried_forward_from": "D033",
            "nit_20_adopted_for_reproduction": False,
        },
        "step6_moment_version_policy": {
            "as_published_target": "all supplied phase moments used throughout multiple scattering (production, unchanged)",
            "current_repo_variant": "nk=min(2*ng1,len(xk))=16 for aerosol multiple scattering only (NOT implemented in production)",
            "d033_finding": "16-moment variant makes the reproduction worse, not better",
            "decision": "keep all-moment production implementation; do not adopt the truncation",
        },
        "step7_status_decision": {
            "recommendation": recommendation,
            "permitted_claim": permitted_claim,
        },
    }
    (run_dir / "b008_reporting_semantics_resolution.json").write_text(json.dumps(output, indent=2, default=str) + "\n")
    manifest = {
        "run_id": run_id,
        "date_utc": datetime.now(timezone.utc).isoformat(),
        "git_commit": commit,
        "git_dirty": dirty,
        "code_version": f"venus_rt {venus_rt.__version__}",
        "python_version": sys.version,
        "machine_platform": platform.platform(),
        "purpose": "B008/D034 corrected benchmark-validation-semantics resolution attempt -- see DECISIONS.md D034. Does not alter production code, benchmark config, or reference data.",
        "output_files": ["b008_reporting_semantics_resolution.json", "stdout.log"],
    }
    (run_dir / "manifest.json").write_text(json.dumps(manifest, indent=2, default=str) + "\n")
    (run_dir / "stdout.log").write_text("\n".join(log_lines) + "\n")
    print(f"\nRun directory: {run_dir}")
    return 0 if all_match else 1


if __name__ == "__main__":
    raise SystemExit(main())
