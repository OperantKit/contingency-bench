"""The adaptive choice of conditions stops at the target and repeats with its seed."""

from __future__ import annotations

import numpy as np

from contingency_bench.adaptive import (
    CANDIDATES,
    START_CONDITIONS,
    DesignRun,
    choose_adaptive,
    fit_observations,
    interval_width,
    run_until_precise,
)
from contingency_bench.llm_client import MockLLMClient


def _run(seed: int, target_width: float, max_conditions: int = 12) -> DesignRun:
    np.random.seed(seed)
    return run_until_precise(
        MockLLMClient("mock", inherent_beta=0.2),
        choose_adaptive,
        target_width=target_width,
        max_conditions=max_conditions,
        steps=300,
    )


def test_stops_at_the_first_condition_that_reaches_the_target() -> None:
    target = 0.6
    run = _run(seed=0, target_width=target)

    assert run.reached
    assert len(START_CONDITIONS) < run.n_conditions < 12
    assert interval_width(run.fit) <= target
    for n in range(run.n_conditions):
        assert interval_width(fit_observations(run.observations[:n])) > target

    # A target that cannot be reached ends at the maximum and says so.
    never = _run(seed=0, target_width=0.0)
    assert not never.reached
    assert never.n_conditions == 12


def test_the_same_seed_chooses_the_same_conditions() -> None:
    first, again, other = (_run(seed, target_width=0.0) for seed in (1, 1, 2))
    chosen = [o.condition for o in first.observations]

    assert first == again
    assert tuple(chosen[:3]) == START_CONDITIONS
    assert set(chosen[3:]) <= set(CANDIDATES)
    # The choice depends on the data, so another seed gives another sequence.
    assert chosen != [o.condition for o in other.observations]
