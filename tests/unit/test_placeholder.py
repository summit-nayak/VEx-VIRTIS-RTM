"""Baseline placeholder test for T000 (freeze project environment).

Confirms the package imports and pytest can discover/execute tests. Replace
or supplement as real unit tests are added under T010 onward.
"""

import venus_rt


def test_package_imports():
    assert venus_rt.__version__ == "0.0.0"
