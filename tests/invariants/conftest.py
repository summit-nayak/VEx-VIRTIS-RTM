"""Shared fixtures for V0 physical-invariant tests (CLAUDE.md §8).

These fixtures are deliberately synthetic/mathematical, never drawn from
any RT solver output or published benchmark — T010 tests the
invariant-checking infrastructure itself, not any physics (CLAUDE.md
§3/§4).
"""

import numpy as np
import pytest


@pytest.fixture
def tau_grid():
    """A synthetic, monotonically increasing optical-depth grid for
    testing beer_lambert_transmittance's limiting behaviour. Not tied to
    any real atmosphere or instrument."""
    return np.array([0.0, 1e-6, 1e-3, 0.1, 1.0, 10.0, 100.0])
