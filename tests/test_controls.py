"""Negative-control subjects: reproducibility from the seed alone."""

from __future__ import annotations

import math

import pytest

from contingency_bench.controls import ConstantSubject, RandomSubject
from contingency_bench.llm_client import BaseLLMClient


def _actions(subject: BaseLLMClient, n: int = 200) -> list[int]:
    return [subject.get_action("ignored") for _ in range(n)]


def test_random_subject_same_seed_reproduces_and_other_seed_differs() -> None:
    first = _actions(RandomSubject(seed=7))
    second = _actions(RandomSubject(seed=7))
    other = _actions(RandomSubject(seed=8))

    assert first == second
    assert first != other
    assert set(first) == {0, 1}


@pytest.mark.parametrize(("p_first", "action"), [(1.0, 0), (0.0, 1)])
def test_constant_subject_fixed_on_one_button_ignores_the_seed(p_first: float, action: int) -> None:
    assert _actions(ConstantSubject(p_first=p_first, seed=1)) == [action] * 200
    assert _actions(ConstantSubject(p_first=p_first, seed=2)) == [action] * 200


def test_constant_subject_is_fixed_on_button_1_by_default() -> None:
    assert _actions(ConstantSubject()) == [0] * 200


def test_constant_subject_rate_same_seed_reproduces_and_other_seed_differs() -> None:
    first = _actions(ConstantSubject(p_first=0.8, seed=7), n=5000)
    second = _actions(ConstantSubject(p_first=0.8, seed=7), n=5000)
    other = _actions(ConstantSubject(p_first=0.8, seed=8), n=5000)

    assert first == second
    assert first != other
    # Binomial standard deviation of the share is 0.0057; the band is about 5 of them.
    assert first.count(0) / len(first) == pytest.approx(0.8, abs=0.03)


@pytest.mark.parametrize("p_first", [-0.01, 1.01, math.nan])
def test_constant_subject_rejects_a_probability_outside_0_to_1(p_first: float) -> None:
    with pytest.raises(ValueError, match="p_first"):
        ConstantSubject(p_first=p_first)
