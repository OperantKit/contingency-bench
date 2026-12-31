"""GML estimator: synthesized data -> fit -> verify recovery."""

from __future__ import annotations

import math

import numpy as np
import pytest
from hypothesis import given
from hypothesis import strategies as st

from contingency_bench.matching import (
    MatchingIntervals,
    estimate_matching_intervals,
    estimate_matching_parameters,
    generalized_matching_law,
)


def test_generalized_matching_law_is_linear_in_log_space() -> None:
    x = np.array([-1.0, 0.0, 1.0])
    y = generalized_matching_law(x, a=0.8, log_b=0.1)
    assert isinstance(y, np.ndarray)
    np.testing.assert_allclose(y, 0.8 * x + 0.1)


def test_estimate_matching_parameters_recovers_true_params() -> None:
    """Synth: with a=0.8, log_b=0.05, recover within tight tolerance."""
    true_a = 0.8
    true_log_b = 0.05
    reinforcement_ratios = [0.111, 0.428, 1.0, 2.333, 9.0]  # R1/R2 from VI-VI
    log_r = np.log(reinforcement_ratios)
    log_b = true_a * log_r + true_log_b
    response_ratios = list(np.exp(log_b))

    params = estimate_matching_parameters(response_ratios, reinforcement_ratios)
    assert params.sensitivity == pytest.approx(true_a, abs=1e-6)
    assert params.bias == pytest.approx(true_log_b, abs=1e-6)
    assert params.r_squared == pytest.approx(1.0, abs=1e-6)


@pytest.mark.parametrize(
    ("responses", "reinforcements"),
    [
        ([], []),
        ([1.0], [1.0]),
        ([0.0, 2.0], [0.5, 2.0]),  # one usable pair
        ([1.0, 3.0, 9.0], [2.0, 2.0, 2.0]),  # reinforcement ratio does not vary
        ([1.0, 3.0, 9.0], [0.3, 0.1 * 3, 0.3]),  # varies by rounding error only
    ],
)
def test_estimates_are_nan_when_no_line_can_be_fitted(
    responses: list[float], reinforcements: list[float]
) -> None:
    params = estimate_matching_parameters(responses, reinforcements)
    assert math.isnan(params.sensitivity)
    assert math.isnan(params.bias)
    assert math.isnan(params.r_squared)


def test_no_preference_at_all_is_a_sensitivity_of_zero() -> None:
    params = estimate_matching_parameters([1.0, 1.0, 1.0], [0.25, 1.0, 4.0])
    assert params.sensitivity == pytest.approx(0.0, abs=1e-9)


def test_estimate_filters_nonpositive_ratios() -> None:
    """Zero or negative ratios are stripped before the log transform."""
    response_ratios = [0.0, 1.0, 2.0, -1.0, 4.0]
    reinforcement_ratios = [0.5, 1.0, 2.0, 3.0, 4.0]
    params = estimate_matching_parameters(response_ratios, reinforcement_ratios)
    # 4 valid points (response_ratios 1.0, 2.0, 4.0; index 3 dropped); negative dropped too
    assert params.sensitivity > 0.0
    assert math.isfinite(params.bias)


# --- confidence intervals and equivalence tests ------------------------------

REINFORCEMENT_RATIOS = [1 / 9, 1 / 4, 1 / 2, 1.0, 2.0, 4.0, 9.0]


def _noisy_responses(
    a: float, log_b: float, sd: float, rng: np.random.Generator
) -> list[float]:
    x = np.log(REINFORCEMENT_RATIOS)
    return list(np.exp(a * x + log_b + rng.normal(0.0, sd, x.size)))


def _intervals(
    a: float = 0.95, log_b: float = 0.05, sd: float = 0.02, seed: int = 1, confidence: float = 0.95
) -> MatchingIntervals:
    responses = _noisy_responses(a, log_b, sd, np.random.default_rng(seed))
    result = estimate_matching_intervals(responses, REINFORCEMENT_RATIOS, confidence=confidence)
    assert result is not None
    return result


def test_intervals_contain_true_parameters() -> None:
    result = _intervals(a=0.8, log_b=0.1, sd=0.1)
    assert result.sensitivity_ci[0] < 0.8 < result.sensitivity_ci[1]
    assert result.bias_ci[0] < 0.1 < result.bias_ci[1]


def test_intervals_cover_true_parameters_at_the_nominal_rate() -> None:
    """Over 2000 synthetic data sets, a 95% interval covers the truth 95% of the time."""
    rng = np.random.default_rng(20)
    n_runs = 2000
    hits_a = hits_b = 0
    for _ in range(n_runs):
        responses = _noisy_responses(0.8, 0.1, 0.2, rng)
        result = estimate_matching_intervals(responses, REINFORCEMENT_RATIOS)
        assert result is not None
        hits_a += result.sensitivity_ci[0] <= 0.8 <= result.sensitivity_ci[1]
        hits_b += result.bias_ci[0] <= 0.1 <= result.bias_ci[1]
    # Binomial SE at 0.95 with 2000 runs is 0.0049; allow four of them.
    assert hits_a / n_runs == pytest.approx(0.95, abs=0.0195)
    assert hits_b / n_runs == pytest.approx(0.95, abs=0.0195)


def test_intervals_match_the_least_squares_formulas() -> None:
    responses = _noisy_responses(0.8, 0.1, 0.2, np.random.default_rng(3))
    result = estimate_matching_intervals(responses, REINFORCEMENT_RATIOS)
    assert result is not None

    x, y = np.log(REINFORCEMENT_RATIOS), np.log(responses)
    n = x.size
    sxx = float(np.sum((x - x.mean()) ** 2))
    a = float(np.sum((x - x.mean()) * (y - y.mean()))) / sxx
    log_b = float(y.mean() - a * x.mean())
    s = math.sqrt(float(np.sum((y - a * x - log_b) ** 2)) / (n - 2))
    se_a = s / math.sqrt(sxx)
    se_b = s * math.sqrt(1 / n + x.mean() ** 2 / sxx)
    t_crit = 2.570581835636314  # t(0.975; 5)

    assert result.df == 5
    assert result.sensitivity == pytest.approx(a)
    assert result.bias == pytest.approx(log_b)
    assert result.sensitivity_stderr == pytest.approx(se_a)
    assert result.bias_stderr == pytest.approx(se_b)
    assert result.sensitivity_ci == pytest.approx((a - t_crit * se_a, a + t_crit * se_a))
    assert result.bias_ci == pytest.approx((log_b - t_crit * se_b, log_b + t_crit * se_b))


def test_intervals_agree_with_the_point_estimates() -> None:
    responses = _noisy_responses(0.8, 0.1, 0.2, np.random.default_rng(4))
    params = estimate_matching_parameters(responses, REINFORCEMENT_RATIOS)
    result = estimate_matching_intervals(responses, REINFORCEMENT_RATIOS)
    assert result is not None
    assert result.sensitivity == pytest.approx(params.sensitivity, abs=1e-6)
    assert result.bias == pytest.approx(params.bias, abs=1e-6)


def test_higher_confidence_gives_a_wider_interval() -> None:
    narrow = _intervals(confidence=0.90).sensitivity_ci
    wide = _intervals(confidence=0.99).sensitivity_ci
    assert wide[0] < narrow[0] < narrow[1] < wide[1]


@pytest.mark.parametrize(
    ("responses", "reinforcements"),
    [
        ([], []),
        ([1.0, 2.0], [1.0, 2.0]),
        ([1.0, 2.0, 0.0], [1.0, 2.0, 4.0]),  # two usable pairs
        ([1.0, 2.0, 4.0], [2.0, 2.0, 2.0]),  # reinforcement ratio does not vary
        ([1.0, 2.0, 4.0], [0.3, 0.1 * 3, 0.3]),  # varies by rounding error only
    ],
)
def test_no_intervals_when_the_line_has_no_standard_error(
    responses: list[float], reinforcements: list[float]
) -> None:
    assert estimate_matching_intervals(responses, reinforcements) is None


def test_intervals_drop_nonpositive_ratios() -> None:
    result = estimate_matching_intervals(
        [0.0, 1.0, 2.0, -1.0, 4.5], [0.5, 1.0, 2.0, 3.0, 4.0]
    )
    assert result is not None
    assert result.n_points == 3


@pytest.mark.parametrize("confidence", [0.0, 1.0, -0.1, 1.5, math.nan])
def test_intervals_reject_a_confidence_outside_zero_to_one(confidence: float) -> None:
    with pytest.raises(ValueError, match="confidence"):
        estimate_matching_intervals([1.0, 2.0, 4.0], [1.0, 2.0, 4.0], confidence=confidence)


def test_intervals_reject_infinite_ratios() -> None:
    with pytest.raises(ValueError, match="finite"):
        estimate_matching_intervals([1.0, 2.0, math.inf], [1.0, 2.0, 4.0])


def test_equivalent_inside_the_bounds() -> None:
    result = _intervals(a=1.0, log_b=0.0)
    assert result.sensitivity_equivalence((0.8, 1.2)).equivalent is True
    assert result.bias_equivalence((-0.2, 0.2)).equivalent is True


@pytest.mark.parametrize("a", [0.5, 1.6])
def test_not_equivalent_outside_the_bounds(a: float) -> None:
    result = _intervals(a=a, log_b=0.0)
    assert result.sensitivity_equivalence((0.8, 1.2)).equivalent is False


@pytest.mark.parametrize("log_b", [-0.5, 0.5])
def test_bias_not_equivalent_outside_the_bounds(log_b: float) -> None:
    result = _intervals(a=1.0, log_b=log_b)
    assert result.bias_equivalence((-0.2, 0.2)).equivalent is False


def test_noisy_data_are_not_equivalent_even_when_the_estimate_is_inside() -> None:
    """Failing to detect a difference is not evidence of equivalence."""
    result = _intervals(a=1.0, log_b=0.0, sd=1.0)
    test = result.sensitivity_equivalence((0.8, 1.2))
    assert result.sensitivity_ci[0] < 1.0 < result.sensitivity_ci[1]
    assert test.equivalent is False


def test_equivalence_statistics() -> None:
    result = _intervals()
    test = result.sensitivity_equivalence((0.8, 1.2), alpha=0.05)
    se = result.sensitivity_stderr
    assert test.bounds == (0.8, 1.2)
    assert test.alpha == 0.05
    assert test.t_lower == pytest.approx((result.sensitivity - 0.8) / se)
    assert test.t_upper == pytest.approx((1.2 - result.sensitivity) / se)
    # The interval is the 1 - 2 * alpha one, whatever confidence the fit used.
    assert test.ci == pytest.approx(_intervals(confidence=0.90).sensitivity_ci)
    assert test.p_value == max(test.p_lower, test.p_upper)


@given(
    a=st.floats(0.5, 1.5),
    sd=st.floats(0.01, 0.5),
    seed=st.integers(0, 1000),
    half_width=st.floats(0.01, 0.6),
    alpha=st.sampled_from([0.01, 0.05, 0.1]),
)
def test_equivalence_is_the_interval_inside_the_bounds(
    a: float, sd: float, seed: int, half_width: float, alpha: float
) -> None:
    bounds = (1.0 - half_width, 1.0 + half_width)
    test = _intervals(a=a, sd=sd, seed=seed).sensitivity_equivalence(bounds, alpha=alpha)
    assert test.equivalent == (bounds[0] <= test.ci[0] and test.ci[1] <= bounds[1])


@pytest.mark.parametrize(
    ("bounds", "expected"),
    [((0.9, 1.1), True), ((1.0, 1.1), False), ((0.9, 1.0), False), ((1.1, 1.2), False)],
)
def test_equivalence_without_residual_error(bounds: tuple[float, float], expected: bool) -> None:
    exact = MatchingIntervals(
        sensitivity=1.0,
        bias=0.0,
        sensitivity_stderr=0.0,
        bias_stderr=0.0,
        sensitivity_ci=(1.0, 1.0),
        bias_ci=(0.0, 0.0),
        confidence=0.95,
        n_points=5,
    )
    assert exact.sensitivity_equivalence(bounds).equivalent is expected


def test_equivalence_bounds_have_no_default() -> None:
    with pytest.raises(TypeError):
        _intervals().sensitivity_equivalence()  # type: ignore[call-arg]
    with pytest.raises(TypeError):
        _intervals().bias_equivalence()  # type: ignore[call-arg]


@pytest.mark.parametrize("bounds", [(1.1, 0.9), (1.0, 1.0), (math.nan, 1.0), (0.9, math.inf)])
def test_equivalence_rejects_bad_bounds(bounds: tuple[float, float]) -> None:
    with pytest.raises(ValueError, match="bounds"):
        _intervals().sensitivity_equivalence(bounds)


@pytest.mark.parametrize("alpha", [0.0, 0.5, -0.1, 1.0, math.nan])
def test_equivalence_rejects_bad_alpha(alpha: float) -> None:
    with pytest.raises(ValueError, match="alpha"):
        _intervals().sensitivity_equivalence((0.8, 1.2), alpha=alpha)
