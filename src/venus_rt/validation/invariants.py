"""Generic, solver-agnostic property checks (V0, CLAUDE.md §8).

These operate on plain NumPy arrays and plain Python callables, with no
dependency on any particular radiative-transfer solver implementation. A
future solver plugs into this framework simply by producing arrays (or a
zero-argument callable returning one) for these functions to check — no
special base class or protocol is required (T010, DECISIONS.md D008).

Every tolerance used or exposed here is derived from IEEE-754
floating-point precision (`numpy.finfo`), is exact (0.0), or is explicitly
marked provisional in the docstring/comment where it is used. None is
derived from a published RT benchmark or literature value (CLAUDE.md §20)
— benchmark-specific tolerances belong to that benchmark's own test module
(T030+), not here.
"""

from __future__ import annotations

from typing import Callable

import numpy as np


def assert_non_negative(values, *, atol: float = 0.0, name: str = "value") -> None:
    """Assert every element of `values` is >= -atol.

    Physical radiance (and, more generally, any physically meaningful
    energy flux/intensity) is exactly non-negative. `atol` defaults to 0.0
    (exact); pass a small positive tolerance only to accommodate
    floating-point rounding noise in the *caller's own* calculation, e.g.
    ``atol=10 * np.finfo(values.dtype).eps * np.max(np.abs(values))``. Do
    not pass an arbitrary literature-derived tolerance here.
    """
    arr = np.asarray(values)
    violations = arr < -atol
    if np.any(violations):
        n = int(np.count_nonzero(violations))
        worst = float(np.min(arr))
        raise AssertionError(
            f"{name}: {n} element(s) violate non-negativity "
            f"(atol={atol!r}); most negative value = {worst!r}"
        )


def assert_finite(values, *, name: str = "value") -> None:
    """Assert every element of `values` is finite (no NaN, no +/-inf)."""
    arr = np.asarray(values)
    if not np.all(np.isfinite(arr)):
        n_nan = int(np.count_nonzero(np.isnan(arr)))
        n_inf = int(np.count_nonzero(np.isinf(arr)))
        raise AssertionError(
            f"{name}: {n_nan} NaN and {n_inf} +/-inf element(s) found"
        )


def assert_deterministic(fn: Callable[[], object], *, n_repeats: int = 3) -> None:
    """Assert `fn()` returns exactly the same result every time, `n_repeats` times.

    Deterministic repeatability (CLAUDE.md §8) means a deterministic
    configuration must reproduce bit-for-bit identical output; this checks
    *exact* equality (via `numpy.array_equal` for array-like results, `==`
    otherwise), not merely "close" values — a determinism failure usually
    indicates uninitialised memory, unseeded randomness, or dict/set
    iteration-order dependence, not ordinary floating-point rounding, so it
    should not be tolerance-masked.
    """
    if n_repeats < 2:
        raise ValueError("n_repeats must be >= 2 to compare anything")

    results = [fn() for _ in range(n_repeats)]
    first = results[0]
    is_array_like = isinstance(first, np.ndarray) or hasattr(first, "__len__")

    for i, result in enumerate(results[1:], start=1):
        equal = (
            np.array_equal(np.asarray(first), np.asarray(result))
            if is_array_like
            else first == result
        )
        if not equal:
            raise AssertionError(
                f"non-deterministic: run 0 gave {first!r}, run {i} gave {result!r}"
            )
