#!/usr/bin/env python3
"""T250.2b Isolated memory sanity test for MultilayerGSITSolver.

Configures a trivial 2-layer atmosphere:
  Layer 1: tau=0.5, omega0=0.9, isotropic phase function
  Layer 2: tau=0.5, omega0=0.5, isotropic phase function

Runs with minimal parameters: ng1=2 (4 total angles), nit=2, nm=1.
Measures and prints peak RSS memory (in MiB) and execution time.
Also checks for NaN or shape-mismatch errors in the output.

Usage:
    python experiments/scripts/test_multilayer_memory.py
"""
import sys
import time

import numpy as np

# ---- memory tracker ----
try:
    import resource

    def _peak_rss_mib() -> float:
        """Return peak RSS in MiB (Linux: getrusage returns kB)."""
        usage = resource.getrusage(resource.RUSAGE_SELF)
        return usage.ru_maxrss / 1024.0  # kB -> MiB

except ImportError:
    def _peak_rss_mib() -> float:
        return float("nan")


def _rss_before_and_after(func):
    """Call func(), return (result, peak_rss_mib, elapsed_s)."""
    rss_before = _peak_rss_mib()
    t0 = time.perf_counter()
    result = func()
    t1 = time.perf_counter()
    rss_after = _peak_rss_mib()
    peak_rss = max(rss_before, rss_after)
    return result, peak_rss, t1 - t0


def main():
    print("=" * 60)
    print("T250.2b: MultilayerGSIT 2-layer memory sanity test")
    print("=" * 60)

    # Isotropic phase function: x_0 = 1.0 only
    isotropic_moments = np.array([1.0])

    # Layer 1: tau=0.5, omega0=0.9
    # Layer 2: tau=0.5, omega0=0.5
    delta_tau = np.array([0.5, 0.5])
    omega0 = np.array([0.9, 0.5])
    phase_moments = [isotropic_moments, isotropic_moments]

    # Minimal viewing geometry
    mu_toa = np.array([-0.5, -0.8])
    mu_boa = np.array([0.5, 0.8])
    azimuth_deg = np.array([0.0, 90.0])

    print(f"\nConfiguration:")
    print(f"  n_layers   = 2")
    print(f"  delta_tau  = {delta_tau.tolist()}")
    print(f"  omega0     = {omega0.tolist()}")
    print(f"  SZA        = 60.0 deg")
    print(f"  ng1        = 2  (4 total quadrature angles)")
    print(f"  nit        = 2")
    print(f"  nm         = 1")
    print(f"  dtau_max   = 0.01  (default)")

    print("\nImporting solver ...", end=" ", flush=True)
    t_import_0 = time.perf_counter()
    from venus_rt.rt.korkin_multilayer.solver import solve_multilayer_gsit  # noqa: F401
    t_import_1 = time.perf_counter()
    print(f"done ({t_import_1 - t_import_0:.3f} s)")

    def _run():
        return solve_multilayer_gsit(
            delta_tau=delta_tau,
            omega0=omega0,
            phase_moments=phase_moments,
            sza_deg=60.0,
            mu_toa=mu_toa,
            mu_boa=mu_boa,
            azimuth_deg=azimuth_deg,
            surface_albedo=0.0,
            ng1=2,
            nit=2,
            nm=1,
            dtau_max=0.01,
            normalize_unit_flux=True,
        )

    print("\nRunning solver (first call) ...", end=" ", flush=True)
    result, peak_rss, elapsed = _rss_before_and_after(_run)
    print(f"done")

    print(f"\n--- RESULTS ---")
    print(f"  Execution time : {elapsed:.4f} s")
    print(f"  Peak RSS       : {peak_rss:.2f} MiB")
    print(f"  n_elements     : {result.n_elements}")

    # Shape checks
    print(f"\n--- SHAPE CHECKS ---")
    expected_toa = (len(mu_toa), len(azimuth_deg))
    expected_boa = (len(mu_boa), len(azimuth_deg))
    shapes_ok = True
    for name, arr, expected in [
        ("toa_intensity", result.toa_intensity, expected_toa),
        ("boa_intensity", result.boa_intensity, expected_boa),
        ("i_single_toa", result.i_single_toa, expected_toa),
        ("i_2plus_toa", result.i_2plus_toa, expected_toa),
        ("i_single_boa", result.i_single_boa, expected_boa),
        ("i_2plus_boa", result.i_2plus_boa, expected_boa),
    ]:
        ok = arr.shape == expected
        status = "OK" if ok else f"SHAPE MISMATCH: got {arr.shape}, expected {expected}"
        print(f"  {name:20s}: {arr.shape}  {status}")
        if not ok:
            shapes_ok = False

    # NaN / inf checks
    print(f"\n--- NaN / Inf CHECKS ---")
    nan_errors = []
    for name, arr in [
        ("toa_intensity", result.toa_intensity),
        ("boa_intensity", result.boa_intensity),
        ("i_single_toa", result.i_single_toa),
        ("i_2plus_toa", result.i_2plus_toa),
        ("i_single_boa", result.i_single_boa),
        ("i_2plus_boa", result.i_2plus_boa),
    ]:
        has_nan = np.any(~np.isfinite(arr))
        status = "NaN/Inf DETECTED!" if has_nan else "OK (all finite)"
        print(f"  {name:20s}: {status}")
        if has_nan:
            nan_errors.append(name)

    # Value spot-checks (sanity: non-negative intensities for simple geometry)
    print(f"\n--- VALUE SPOT-CHECKS ---")
    print(f"  toa_intensity (mu=-0.5, phi=0°) = {result.toa_intensity[0, 0]:.6e}")
    print(f"  toa_intensity (mu=-0.8, phi=0°) = {result.toa_intensity[1, 0]:.6e}")
    print(f"  boa_intensity (mu=+0.5, phi=0°) = {result.boa_intensity[0, 0]:.6e}")
    print(f"  boa_intensity (mu=+0.8, phi=0°) = {result.boa_intensity[1, 0]:.6e}")
    print(f"  direct_transmission             = {result.direct_transmission:.6e}")

    # Summary
    print(f"\n{'=' * 60}")
    if not shapes_ok:
        print("FAIL: shape mismatch(es) detected -- see SHAPE CHECKS above")
        sys.exit(1)
    elif nan_errors:
        print(f"FAIL: NaN/Inf detected in: {nan_errors}")
        sys.exit(1)
    else:
        print("PASS: 2-layer sanity test completed without NaN or shape errors")
        print(f"  Peak RSS: {peak_rss:.2f} MiB  |  Time: {elapsed:.4f} s")
    print("=" * 60)


if __name__ == "__main__":
    main()
