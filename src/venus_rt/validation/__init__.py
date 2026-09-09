"""Physical-invariant checks and validation-ladder harness (V0-V10, see
../../../VALIDATION_MATRIX.md): non-negative radiance, optical-depth limits,
energy conservation, convergence tests, and comparison utilities against
analytic solutions, Korkin benchmarks and ARTS (CLAUDE.md §8, §18).

T010 (DECISIONS.md D008) implements the generic, solver-agnostic V0
invariant/convergence utilities below — non-negative/finite/deterministic
checks (`invariants`), the elementary Beer-Lambert zero-optical-depth
kernel (`optical_depth`), and generic convergence-order/sequence utilities
(`convergence`). No RT solver exists yet. Later stages (T020+) plug their
own output into these same functions — which operate on plain NumPy arrays
and plain callables — without needing to rewrite this module or its tests.

Deliberately NOT implemented here (CLAUDE.md §3/§4 — no RT physics ahead of
a validated reference solver): black-surface limiting behaviour,
conservative-scattering energy conservation, and layer/angular/spectral
convergence *as applied to a real solver's refinement*. See
tests/invariants/test_solver_dependent_invariants_deferred.py for the
explicit, visible (skipped, never silently passing) placeholders.
"""

from .convergence import (
    assert_convergent_sequence,
    relative_difference,
    richardson_observed_order,
)
from .invariants import (
    assert_deterministic,
    assert_finite,
    assert_non_negative,
)
from .optical_depth import beer_lambert_transmittance

__all__ = [
    "assert_convergent_sequence",
    "assert_deterministic",
    "assert_finite",
    "assert_non_negative",
    "beer_lambert_transmittance",
    "relative_difference",
    "richardson_observed_order",
]
