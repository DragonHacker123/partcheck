"""Turning a series of results into a verdict."""

import math

import pytest

from partcheck import Verdict
from partcheck.runner import _Quantity, judge, overall

PASS, FAIL, INCONCLUSIVE = Verdict.PASS, Verdict.FAIL, Verdict.INCONCLUSIVE


@pytest.mark.parametrize(
    ("values", "limit", "expected"),
    [
        ([90, 99, 100, 101], 150, PASS),
        ([90, 99, 100, 101], 80, FAIL),
        ([90, 99, 100, 101], 102, INCONCLUSIVE),  # closer to the limit than the spread
        ([90, 99, 100, 101], 100, INCONCLUSIVE),
        ([100, 120, 144], 1000, INCONCLUSIVE),  # still growing, however far off the limit
        ([100, 120, 144], 10, INCONCLUSIVE),
        ([100, 104, 108], 1000, INCONCLUSIVE),  # each step is under 5%, but not both
        ([100, 100], 1000, INCONCLUSIVE),  # too few meshes to know
    ],
)
def test_judge_an_upper_limit(values, limit, expected):
    assert judge("stress", _Quantity(0.05, values), limit, "MPa").verdict is expected


def test_judge_a_lower_limit():
    settled = _Quantity(0.01, [100.4, 100.2, 100.0])
    assert judge("frequency", settled, 90, "Hz", at_least=True).verdict is PASS
    assert judge("frequency", settled, 110, "Hz", at_least=True).verdict is FAIL


def test_uncertainty_is_the_spread_of_the_last_three():
    assert _Quantity(0.05, [50, 99, 101, 100]).uncertainty == 2
    assert _Quantity(0.05, [100, 100]).uncertainty == math.inf


def test_overall():
    assert overall([PASS, PASS]) is PASS
    assert overall([PASS, INCONCLUSIVE]) is INCONCLUSIVE
    assert overall([FAIL, INCONCLUSIVE, PASS]) is FAIL
