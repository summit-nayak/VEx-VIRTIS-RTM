"""Tests for venus_rt.validation.assert_finite (CLAUDE.md §8)."""

import numpy as np
import pytest

from venus_rt.validation import assert_finite


def test_finite_values_pass():
    assert_finite(np.array([0.0, 1.0, -1.0, 1e300]))


def test_nan_fails():
    with pytest.raises(AssertionError):
        assert_finite(np.array([1.0, np.nan]))


def test_inf_fails():
    with pytest.raises(AssertionError):
        assert_finite(np.array([1.0, np.inf]))
