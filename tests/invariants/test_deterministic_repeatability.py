"""Tests for assert_deterministic (deterministic repeatability, CLAUDE.md §8)."""

import random

import numpy as np
import pytest

from venus_rt.validation import assert_deterministic


def test_deterministic_scalar_function_passes():
    assert_deterministic(lambda: 2 + 2)


def test_deterministic_array_function_passes():
    assert_deterministic(lambda: np.array([1.0, 2.0, 3.0]) * 2.0)


def test_nondeterministic_function_is_detected():
    with pytest.raises(AssertionError):
        assert_deterministic(lambda: random.random())


def test_n_repeats_must_be_at_least_two():
    with pytest.raises(ValueError):
        assert_deterministic(lambda: 1, n_repeats=1)
