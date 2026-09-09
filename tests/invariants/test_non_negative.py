"""Tests for venus_rt.validation.assert_non_negative (V0.2, CLAUDE.md §8)."""

import numpy as np
import pytest

from venus_rt.validation import assert_non_negative


def test_all_non_negative_passes():
    assert_non_negative(np.array([0.0, 1.0, 2.5, 1e300]))


def test_exact_zero_passes():
    assert_non_negative(np.zeros(10))


def test_single_negative_element_fails():
    with pytest.raises(AssertionError):
        assert_non_negative(np.array([1.0, -1e-9, 2.0]))


def test_atol_permits_floating_point_noise():
    # A value that is mathematically zero but carries tiny negative
    # floating-point rounding noise must be accepted when atol accounts
    # for it, derived from machine epsilon rather than invented.
    eps = np.finfo(float).eps
    assert_non_negative(np.array([-3 * eps]), atol=10 * eps)


def test_atol_does_not_hide_a_real_violation():
    with pytest.raises(AssertionError):
        assert_non_negative(np.array([-1.0]), atol=1e-12)
