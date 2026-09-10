"""T030E (V2 pre-benchmark): exact-mathematics validation of the
element-layer optical-depth grid
(`venus_rt.rt.korkin_single_layer.optical_depth_grid`).

None of these tests touch the Korkin benchmark reference table -- every
check here is trivial arithmetic exactness or a floating-point-derived
closure/spacing bound (TASK_QUEUE.md T030E, "Independent validation:
Trivial arithmetic exactness (not the Korkin benchmark)").

-------------------------------------------------------------------------
Tolerance derivation (CLAUDE.md §20/§29 -- no invented/borrowed tolerance,
this task's own instruction 7: "based on floating-point accumulation/
spacing error, not fitted to benchmark radiances")
-------------------------------------------------------------------------

``tau_boundaries`` is built via ``numpy.linspace(0.0, tau0, nlr+1)``.
NumPy's own documentation guarantees the first and last elements equal
``start``/``stop`` exactly -- so the TOA (`0.0`) and BOA (`tau0`)
boundary identities below are tested for *exact* equality, no tolerance
needed.

The *interior* boundaries/spacings carry ordinary floating-point rounding
from ``start + i*step`` (one multiplication, one addition per element,
each with relative error ``O(eps)``), so:

* **spacing tolerance** (``layer_thickness[i]`` vs. the nominal ``dtau``):
  a single subtraction of two such values, each already carrying
  ``O(eps)`` absolute error of order ``eps*tau0`` -- so
  ``tol_spacing = C * eps * max(|tau0|, 1.0)`` (the ``max(...,1.0)``
  guards the degenerate case of very small ``tau0`` where absolute
  rounding is dominated by unit roundoff rather than ``tau0`` itself).
* **closure tolerance** (``sum(layer_thickness)`` vs. ``tau0``): summing
  ``nlr`` terms, each with the per-element rounding above, accumulates a
  further ``O(nlr*eps)`` bound (Higham's standard recursive-summation
  bound, same reasoning as T030C/T030D) -- so
  ``tol_closure = C * nlr * eps * max(|tau0|, 1.0)``.

``C = 20`` (same safety constant T030C/T030D used, not fitted to any
single observed run here either). The actual observed errors (recorded
in the T030E validation artifact,
`experiments/scripts/run_t030e_optical_depth_grid_validation.py`) are
used only as a sanity check that real headroom exists.
"""

from __future__ import annotations

import numpy as np
import pytest

from venus_rt.rt.korkin_single_layer.optical_depth_grid import (
    ElementLayerGrid,
    element_layer_grid,
)
from venus_rt.validation import assert_deterministic

EPS = float(np.finfo(float).eps)
SAFETY_CONSTANT = 20.0


def _tol_spacing(tau0: float) -> float:
    return SAFETY_CONSTANT * EPS * max(abs(tau0), 1.0)


def _tol_closure(tau0: float, nlr: int) -> float:
    return SAFETY_CONSTANT * nlr * EPS * max(abs(tau0), 1.0)


# Frozen benchmark values (experiments/configs/t030_korkin_single_layer_benchmark.yaml,
# common_parameters: n_element_layers=100, dtau=0.01, total_optical_depth_tau0=1.0).
TAU0_BENCHMARK = 1.0
NLR_BENCHMARK = 100
DTAU_BENCHMARK = 0.01

# Non-benchmark cases (this task's instruction 6): one layer, non-unit
# tau0, small and moderately large layer counts.
NON_BENCHMARK_CASES = [
    (1.0, 1),      # one layer
    (2.5, 10),     # non-unit tau0
    (0.37, 2),     # small nlr, non-unit fractional tau0
    (5.0, 3),      # small nlr
    (10.0, 1000),  # moderately large nlr
    (1.0, 7),      # odd nlr, unit tau0
]

ALL_CASES = [(TAU0_BENCHMARK, NLR_BENCHMARK)] + NON_BENCHMARK_CASES


# ---------------------------------------------------------------------------
# Invalid-input rejection (explicit, never silent clipping)
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "bad_tau0", [0.0, -1.0, -0.001, float("nan"), float("inf"), float("-inf"), "1.0", None, True, False]
)
def test_element_layer_grid_rejects_invalid_tau0(bad_tau0):
    with pytest.raises(ValueError):
        element_layer_grid(bad_tau0, 10)


@pytest.mark.parametrize("bad_nlr", [0, -1, -100, 2.5, 10.0, "10", None, True, False])
def test_element_layer_grid_rejects_invalid_nlr(bad_nlr):
    with pytest.raises(ValueError):
        element_layer_grid(1.0, bad_nlr)


def test_element_layer_grid_accepts_valid_inputs():
    result = element_layer_grid(1.0, 5)
    assert isinstance(result, ElementLayerGrid)
    assert result.nlr == 5
    assert result.tau0 == 1.0


# ---------------------------------------------------------------------------
# TOA/BOA boundary exactness (numpy.linspace guarantees these, no tolerance)
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("tau0,nlr", ALL_CASES)
def test_toa_boundary_exactly_zero(tau0, nlr):
    g = element_layer_grid(tau0, nlr)
    assert g.tau_boundaries[0] == 0.0


@pytest.mark.parametrize("tau0,nlr", ALL_CASES)
def test_boa_boundary_exactly_tau0(tau0, nlr):
    g = element_layer_grid(tau0, nlr)
    assert g.tau_boundaries[-1] == tau0


# ---------------------------------------------------------------------------
# Shape identities: nlr+1 boundaries, nlr thicknesses
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("tau0,nlr", ALL_CASES)
def test_boundary_and_thickness_array_lengths(tau0, nlr):
    g = element_layer_grid(tau0, nlr)
    assert g.tau_boundaries.shape == (nlr + 1,)
    assert g.layer_thickness.shape == (nlr,)


# ---------------------------------------------------------------------------
# Positivity and strict monotonicity
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("tau0,nlr", ALL_CASES)
def test_all_layer_thicknesses_positive(tau0, nlr):
    g = element_layer_grid(tau0, nlr)
    assert np.all(g.layer_thickness > 0.0)
    assert g.layer_thickness.size == nlr


@pytest.mark.parametrize("tau0,nlr", ALL_CASES)
def test_boundaries_strictly_increasing(tau0, nlr):
    g = element_layer_grid(tau0, nlr)
    assert np.all(np.diff(g.tau_boundaries) > 0.0)


# ---------------------------------------------------------------------------
# Equal spacing and closure (floating-point-derived tolerance)
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("tau0,nlr", ALL_CASES)
def test_equal_spacing_to_machine_precision(tau0, nlr):
    g = element_layer_grid(tau0, nlr)
    tol = _tol_spacing(tau0)
    max_dev = np.max(np.abs(g.layer_thickness - g.dtau))
    assert max_dev <= tol, (tau0, nlr, max_dev, tol)


@pytest.mark.parametrize("tau0,nlr", ALL_CASES)
def test_sum_of_thicknesses_equals_tau0(tau0, nlr):
    g = element_layer_grid(tau0, nlr)
    tol = _tol_closure(tau0, nlr)
    closure_err = abs(float(np.sum(g.layer_thickness)) - tau0)
    assert closure_err <= tol, (tau0, nlr, closure_err, tol)


# ---------------------------------------------------------------------------
# Benchmark-specific verification
# ---------------------------------------------------------------------------


def test_benchmark_tau0_1_nlr_100_gives_dtau_0p01():
    g = element_layer_grid(TAU0_BENCHMARK, NLR_BENCHMARK)
    # 1.0/100 and the float literal 0.01 round to the identical IEEE-754
    # double (verified this session) -- exact equality, not merely approx.
    assert g.dtau == DTAU_BENCHMARK
    assert g.nlr == NLR_BENCHMARK
    assert g.tau0 == TAU0_BENCHMARK
    assert g.tau_boundaries.shape == (NLR_BENCHMARK + 1,)
    assert g.layer_thickness.shape == (NLR_BENCHMARK,)
    assert np.all(g.layer_thickness == pytest.approx(DTAU_BENCHMARK, abs=_tol_spacing(TAU0_BENCHMARK)))


def test_benchmark_grid_matches_frozen_config():
    """Cross-check against the frozen benchmark config values directly
    (experiments/configs/t030_korkin_single_layer_benchmark.yaml), not
    just hard-coded module-level constants here."""
    import json
    from pathlib import Path

    config_path = (
        Path(__file__).resolve().parents[2]
        / "experiments"
        / "configs"
        / "t030_korkin_single_layer_benchmark.yaml"
    )
    config = json.loads(config_path.read_text())
    common = config["common_parameters"]
    tau0 = common["total_optical_depth_tau0"]
    nlr = common["n_element_layers"]
    dtau_expected = common["dtau"]

    g = element_layer_grid(tau0, nlr)
    assert g.tau0 == tau0
    assert g.nlr == nlr
    assert g.dtau == pytest.approx(dtau_expected, abs=_tol_spacing(tau0))


# ---------------------------------------------------------------------------
# Deterministic repeatability
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("tau0,nlr", ALL_CASES)
def test_deterministic_repeatability(tau0, nlr):
    assert_deterministic(lambda: element_layer_grid(tau0, nlr).tau_boundaries)
    assert_deterministic(lambda: element_layer_grid(tau0, nlr).layer_thickness)


# ---------------------------------------------------------------------------
# Explicit single-layer (nlr=1) sanity check
# ---------------------------------------------------------------------------


def test_single_layer_grid():
    g = element_layer_grid(3.7, 1)
    assert g.tau_boundaries.shape == (2,)
    assert g.tau_boundaries[0] == 0.0
    assert g.tau_boundaries[1] == 3.7
    assert g.layer_thickness.shape == (1,)
    assert g.layer_thickness[0] == pytest.approx(3.7, abs=_tol_spacing(3.7))
    assert g.dtau == pytest.approx(3.7, abs=_tol_spacing(3.7))


# ---------------------------------------------------------------------------
# No T020 (absorbing_slab) coupling: purely a structural/API check that
# this module contains no *import statement* referencing
# venus_rt.rt.absorbing_slab (T030E instruction 8) -- parsed via `ast` so
# the module's own docstring is free to *mention* T020/absorbing_slab
# (as it does, to document the deliberate convention divergence) without
# tripping this check; only actual `import`/`from ... import` statements
# are inspected.
# ---------------------------------------------------------------------------


def test_module_does_not_import_absorbing_slab():
    import ast
    import inspect

    import venus_rt.rt.korkin_single_layer.optical_depth_grid as mod

    tree = ast.parse(inspect.getsource(mod))
    imported_names = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            imported_names.extend(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module:
            imported_names.append(node.module)

    assert not any("absorbing_slab" in name for name in imported_names), imported_names
