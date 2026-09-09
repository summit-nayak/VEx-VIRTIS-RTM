"""Tests for the zero-optical-depth / optically-thick limits (V0.1,
CLAUDE.md §8) via the elementary Beer-Lambert kernel exp(-tau). No RT
solver, atmosphere or scattering is involved — this is pure calculus."""

import numpy as np
import pytest

from venus_rt.validation import assert_non_negative, beer_lambert_transmittance


def test_zero_optical_depth_gives_exact_unit_transmittance():
    # exp(-0) == 1.0 exactly in IEEE-754 double precision -- no tolerance needed.
    assert beer_lambert_transmittance(0.0) == 1.0


def test_transmittance_is_monotonically_non_increasing(tau_grid):
    t = beer_lambert_transmittance(tau_grid)
    assert np.all(np.diff(t) <= 0.0)


def test_transmittance_bounded_in_zero_one(tau_grid):
    t = beer_lambert_transmittance(tau_grid)
    assert_non_negative(t)
    assert np.all(t <= 1.0)


def test_optically_thick_limit_underflows_to_exact_zero():
    # exp(-1000) is far past IEEE-754 double underflow (~exp(-744)), so the
    # optically-thick limit is exactly representable as 0.0, not merely
    # "very small" -- no tolerance needed.
    t = beer_lambert_transmittance(np.array([1000.0]))
    assert t[0] == 0.0


def test_negative_optical_depth_is_rejected():
    with pytest.raises(ValueError):
        beer_lambert_transmittance(-1.0)
