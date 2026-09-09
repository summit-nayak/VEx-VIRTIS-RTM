"""Tests for the generic (non-RT-specific) convergence-detection utilities
that will support V0.3/V0.4's eventual solver-specific convergence tests
(CLAUDE.md §8), exercised here only against purely mathematical, synthetic
sequences -- no RT solver exists yet."""

import numpy as np
import pytest

from venus_rt.validation import (
    assert_convergent_sequence,
    relative_difference,
    richardson_observed_order,
)


def test_relative_difference_basic():
    assert relative_difference(1.0, 1.0) == 0.0
    assert relative_difference(0.0, 0.0) == 0.0
    assert relative_difference(2.0, 1.0) == pytest.approx(0.5)


def test_richardson_order_detects_second_order_convergence():
    # Trapezoidal-rule quadrature error for a smooth function is a
    # textbook O(h^2) convergent sequence -- integrate f(x) = x^2 on
    # [0, 1] (exact value 1/3) at h, h/2, h/4 and check the *observed
    # order*, not any RT physics (there is none here).
    def trapezoid(f, a, b, n):
        x = np.linspace(a, b, n + 1)
        y = f(x)
        h = (b - a) / n
        return h * (0.5 * y[0] + 0.5 * y[-1] + np.sum(y[1:-1]))

    f = lambda x: x**2
    f_h = trapezoid(f, 0.0, 1.0, 4)
    f_h2 = trapezoid(f, 0.0, 1.0, 8)
    f_h4 = trapezoid(f, 0.0, 1.0, 16)

    order = richardson_observed_order(f_h, f_h2, f_h4)
    # Provisional tolerance: the trapezoidal rule is asymptotically O(h^2);
    # for this smooth, well-resolved integrand the observed order should
    # land close to 2. +/-0.2 is a provisional slack chosen empirically
    # for this specific synthetic test at this specific refinement, not a
    # literature-derived RT tolerance.
    assert order == pytest.approx(2.0, abs=0.2)


def test_richardson_order_raises_once_converged_to_machine_precision():
    with pytest.raises(ValueError):
        richardson_observed_order(1.0, 1.0, 1.0)


def test_assert_convergent_sequence_accepts_a_converging_geometric_series():
    # Partial sums of sum_{k=0}^{n-1} (1/2)^k converge to 2.0; the partial
    # sum at n terms is exactly 2 - 2**(1-n), so the final (n=16 -> n=32)
    # relative difference here is exactly computable as
    # (2**-15 - 2**-31) / 2 ~= 1.53e-5. rtol=1e-4 gives headroom above that
    # known value rather than being an arbitrary guess.
    partial_sums = [sum(0.5**k for k in range(n)) for n in (2, 4, 8, 16, 32)]
    assert_convergent_sequence(partial_sums, rtol=1e-4)


def test_assert_convergent_sequence_rejects_a_non_convergent_sequence():
    with pytest.raises(AssertionError):
        assert_convergent_sequence([1.0, 2.0, 1.0, 2.0, 1.0], rtol=1e-9)


def test_assert_convergent_sequence_needs_at_least_two_values():
    with pytest.raises(ValueError):
        assert_convergent_sequence([1.0], rtol=1e-9)
