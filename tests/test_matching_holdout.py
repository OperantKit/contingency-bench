"""Held-out check of the generalized matching law (GML) on the suite's subjects.

The laws of ``contingency_bench.laws`` fit the line to every condition and
judge its coefficients. Here the line is fitted to all conditions but one and
predicts log(B1/B2) of the condition left out, for each condition in turn. A
subject passes if, on every seed, the root mean squared error of those
predictions is smaller than that of a reference that ignores reinforcement:
the mean log(B1/B2) of the fitted conditions. The reference is refitted on the
same splits, so no error threshold has to be chosen.

The predictor is the *obtained* reinforcer ratio of the held-out condition,
which depends on the subject's own choices: the check asks whether one line
relates the two ratios across conditions, not whether behavior can be
predicted from the programmed schedule alone.

Needs session-analyzer (part of the ``respondent`` extra) in a version that has
``holdout_prediction_error``; the module is skipped without it.
"""

from __future__ import annotations

from functools import cache

import numpy as np
import pytest

from contingency_bench.laws import DEFAULT_SEEDS, DEFAULT_STEPS, MIN_PAIRS, SUBJECTS, collect_pairs
from contingency_bench.matching import (
    MatchingParameters,
    estimate_matching_parameters,
    generalized_matching_law,
)

model_comparison = pytest.importorskip("session_analyzer.analytics.model_comparison")
if not hasattr(model_comparison, "holdout_prediction_error"):
    pytest.skip("session-analyzer has no holdout_prediction_error", allow_module_level=True)

TRUE_SUBJECTS = [name for name, (kind, _) in SUBJECTS.items() if kind == "true"]
Pairs = list[tuple[float, float]]


def _fit_line(x: np.ndarray, y: np.ndarray) -> MatchingParameters:
    return estimate_matching_parameters(np.exp(y).tolist(), np.exp(x).tolist())


def _predict_line(p: MatchingParameters, x: np.ndarray) -> np.ndarray:
    return np.asarray(generalized_matching_law(x, p.sensitivity, p.bias))


def held_out(pairs: Pairs):  # type: ignore[no-untyped-def]
    """Leave-one-condition-out result of (GML, reference); None if not evaluable."""
    usable = [(b, r) for b, r in pairs if b > 0 and r > 0]
    # Every training part needs MIN_PAIRS conditions, one more than the line has coefficients.
    if len(usable) < MIN_PAIRS + 1:
        return None
    y = np.log([b for b, _ in usable])
    x = np.log([r for _, r in usable])
    score = model_comparison.holdout_prediction_error
    gml = score(_fit_line, _predict_line, x, y)
    reference = score(lambda _x, t: float(t.mean()), lambda m, x_: np.full(len(x_), m), x, y)
    return gml, reference


@cache
def suite_run(subject: str):  # type: ignore[no-untyped-def]
    """Held-out results of one subject, one per seed, at the suite's default size."""
    _, factory = SUBJECTS[subject]
    results = []
    for seed in range(DEFAULT_SEEDS):
        np.random.seed(seed)
        results.append(held_out(collect_pairs(factory(seed), DEFAULT_STEPS).total))
    return results


def _passes(result) -> bool:  # type: ignore[no-untyped-def]
    return result is not None and result[0].rmse < result[1].rmse


@pytest.mark.parametrize("subject", TRUE_SUBJECTS)
def test_line_predicts_the_condition_it_was_not_fitted_to(subject: str) -> None:
    results = suite_run(subject)

    assert all(r is not None and r[0].fold_sizes == (1,) * 5 for r in results)
    assert [_passes(r) for r in results] == [True] * DEFAULT_SEEDS


@pytest.mark.parametrize("subject", ["random", "rate0.8"])
def test_controls_insensitive_to_reinforcement_fail_the_check(subject: str) -> None:
    results = suite_run(subject)

    assert all(r is not None for r in results)
    assert not all(_passes(r) for r in results)


def test_a_subject_fixed_on_one_button_cannot_be_evaluated() -> None:
    assert suite_run("fixed") == [None] * DEFAULT_SEEDS


def test_the_held_out_condition_does_not_enter_the_fit_that_predicts_it() -> None:
    reinforcer_ratios = [1 / 9, 3 / 7, 1.0, 7 / 3, 9.0]
    on_line = [float(np.exp(0.8 * np.log(r) + 0.05)) for r in reinforcer_ratios]
    off_line = [*on_line[:4], on_line[4] * 10]

    gml, _ = held_out(list(zip(off_line, reinforcer_ratios, strict=True)))

    # The other four lie on the line, so the fifth is still predicted on it.
    assert gml.predictions[4] == pytest.approx(np.log(on_line[4]), abs=1e-6)
    assert gml.rmse > np.log(10) / np.sqrt(5)


def test_conditions_with_a_zero_ratio_are_dropped_before_the_split() -> None:
    ratios = [0.25, 0.5, 1.0, 2.0]
    pairs = [(r, r) for r in ratios]

    gml, _ = held_out([*pairs, (0.0, 3.0)])
    assert gml.n == 4
    assert held_out([*pairs[:3], (0.0, 3.0)]) is None
