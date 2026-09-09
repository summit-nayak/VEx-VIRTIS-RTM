"""Explicit, visible placeholders for invariants that require an actual RT
solver to test meaningfully: black-surface limiting behaviour,
conservative-scattering energy conservation, and layer/angular/spectral
convergence *as applied to a real solver's refinement* (as opposed to the
generic convergence-detection machinery, already implemented and tested in
test_convergence_utilities.py).

These are intentionally left un-implemented by T010 (CLAUDE.md §3/§4
development hierarchy: no scattering, no thermal RT, no discrete ordinates
before a validated reference solver exists) and marked `skip` rather than
omitted, so the validation ladder's gaps stay honestly visible in the test
suite itself -- CLAUDE.md §9 requires never claiming a validation level has
passed without an actual physical calculation behind it. Un-skip and
implement each as the corresponding solver capability is built (see
VALIDATION_MATRIX.md V0.3/V0.4 and CLAUDE.md §3 stages 5-11).
"""

import pytest

_REASON = (
    "requires a validated RT solver implementation; deferred beyond T010 "
    "per CLAUDE.md §3/§4 (DECISIONS.md D008)"
)


@pytest.mark.skip(reason=_REASON)
def test_black_surface_limit():
    ...


@pytest.mark.skip(reason=_REASON)
def test_conservative_scattering_energy_conservation():
    ...


@pytest.mark.skip(reason=_REASON)
def test_vertical_layer_convergence_of_a_real_solver():
    ...


@pytest.mark.skip(reason=_REASON)
def test_angular_quadrature_convergence_of_a_real_solver():
    ...


@pytest.mark.skip(reason=_REASON)
def test_spectral_grid_convergence_of_a_real_solver():
    ...
