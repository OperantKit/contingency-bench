"""LLM behavioral-characteristics benchmark on concurrent VI-VI sessions.

Drives one or more :class:`~contingency_bench.llm_client.BaseLLMClient`
subjects through a fixed grid of VI-rate conditions, fits the generalized
matching law to the resulting choice allocations, and reverse-estimates the
inherent policy-compression ``beta`` that best reproduces the observed
sensitivity.

Each fit also carries confidence intervals and a two one-sided test (TOST) of
whether its sensitivity lies inside equivalence bounds around strict matching.
Those come from one run of the conditions and reflect only how far its points lie
from the fitted line. :func:`run_benchmark` can repeat the whole set of conditions;
:func:`estimate_replication_intervals` then takes the intervals from the variation
of the fits between the runs.

References
----------
Baum, W. M. (1979). Matching, undermatching, and overmatching in studies of
choice. Journal of the Experimental Analysis of Behavior, 32(2), 269-281.
https://doi.org/10.1901/jeab.1979.32-269

Mullins, E., Agunwamba, C. C., & Donohoe, A. J. (1982). On the analysis of
studies of choice. Journal of the Experimental Analysis of Behavior, 37(2),
323-327. https://doi.org/10.1901/jeab.1982.37-323
"""

from __future__ import annotations

import logging
import math
from collections.abc import Sequence
from dataclasses import dataclass

import numpy as np
from scipy import stats

from contingency_bench.llm_client import BaseLLMClient, MockLLMClient
from contingency_bench.matching import (
    EquivalenceResult,
    MatchingIntervals,
    MatchingParameters,
    estimate_matching_intervals,
    estimate_matching_parameters,
)
from contingency_bench.policy_compression import PolicyCompressionAgent
from contingency_bench.training import equate_training_steps
from contingency_bench.vi_session import ConcurrentVISession

logger = logging.getLogger(__name__)

DEFAULT_CONDITIONS: tuple[tuple[float, float], ...] = (
    (0.1, 0.9),
    (0.3, 0.7),
    (0.5, 0.5),
    (0.7, 0.3),
    (0.9, 0.1),
)

# Baum (1979, abstract): values of the sensitivity in this range "can be
# considered good approximations to matching". The range was not proposed as
# bounds for an equivalence test, it was drawn from the allocation of responses
# or time rather than of unreinforced responses, and Mullins et al. (1982) argue
# against any fixed range. It is therefore only a reference: no equivalence test
# is run unless the caller gives bounds.
REFERENCE_SENSITIVITY_BOUNDS: tuple[float, float] = (0.90, 1.11)


@dataclass(frozen=True)
class ReplicationIntervals:
    """Means of the GML estimates over repeated runs, with t intervals.

    An interval is for the expected value of the estimate at the given number of
    trials per condition. It covers the variation between runs, not a systematic
    error of the fit: if the estimate is biased, the interval is centered on the
    biased value.
    """

    sensitivity: float  # mean a
    bias: float  # mean log b (natural log)
    sensitivity_sd: float  # between runs
    bias_sd: float
    sensitivity_ci: tuple[float, float]
    bias_ci: tuple[float, float]
    confidence: float  # level of the two intervals
    n_runs: int  # runs that gave a fit


@dataclass(frozen=True)
class BenchmarkResult:
    """Aggregated GML-fit result for a single LLM subject.

    The intervals and equivalence tests are ``None`` when the fit has fewer
    than three usable conditions or no spread in the reinforcement ratios.
    Without two usable conditions or without that spread, no line can be fitted
    and the estimates themselves, including ``estimated_beta``, are NaN.
    Intervals of the bias are in natural-log units, like ``bias``.

    With ``replications`` > 1, the ``replicated_*`` fields summarize all runs and
    every other field describes the first run only. The ``replicated_*`` fields are
    ``None`` when fewer than two runs gave a fit.
    """

    model: str
    sensitivity_unreinforced: float
    sensitivity_total: float
    bias: float
    r_squared: float
    estimated_beta: float
    intervals_unreinforced: MatchingIntervals | None = None
    intervals_total: MatchingIntervals | None = None
    equivalence_unreinforced: EquivalenceResult | None = None
    equivalence_total: EquivalenceResult | None = None
    replications: int = 1
    replicated_unreinforced: ReplicationIntervals | None = None
    replicated_total: ReplicationIntervals | None = None


def check_sensitivity_bounds(bounds: tuple[float, float]) -> None:
    """Raise ``ValueError`` unless ``bounds`` are finite with lower < upper."""
    lower, upper = bounds
    if not (math.isfinite(lower) and math.isfinite(upper) and lower < upper):
        raise ValueError(f"sensitivity bounds must be finite with lower < upper, got {bounds}")


def check_replications(replications: int) -> None:
    """Raise ``ValueError`` unless ``replications`` is at least 1."""
    if replications < 1:
        raise ValueError(f"replications must be at least 1, got {replications}")


def estimate_replication_intervals(
    fits: Sequence[MatchingParameters | MatchingIntervals | None],
    confidence: float = 0.95,
) -> ReplicationIntervals | None:
    """Return t intervals of sensitivity and bias from the fits of repeated runs.

    Parameters
    ----------
    fits:
        One fit per independent run of the same subject on the same conditions.
        ``None`` stands for a run without a fit and is left out.
    confidence:
        Confidence level of the intervals, between 0 and 1.

    Returns
    -------
    ReplicationIntervals | None
        ``None`` if fewer than two runs have a fit.

    Raises
    ------
    ValueError
        If ``confidence`` is not between 0 and 1.
    """
    if not 0.0 < confidence < 1.0:
        raise ValueError(f"confidence must be between 0 and 1, got {confidence}")
    used = [fit for fit in fits if fit is not None]
    n = len(used)
    if n < 2:
        return None

    factor = float(stats.t.ppf(0.5 + confidence / 2, n - 1)) / math.sqrt(n)

    def summarize(values: list[float]) -> tuple[float, float, tuple[float, float]]:
        mean, sd = float(np.mean(values)), float(np.std(values, ddof=1))
        return mean, sd, (mean - factor * sd, mean + factor * sd)

    a, a_sd, a_ci = summarize([fit.sensitivity for fit in used])
    log_b, log_b_sd, log_b_ci = summarize([fit.bias for fit in used])
    return ReplicationIntervals(
        sensitivity=a,
        bias=log_b,
        sensitivity_sd=a_sd,
        bias_sd=log_b_sd,
        sensitivity_ci=a_ci,
        bias_ci=log_b_ci,
        confidence=confidence,
        n_runs=n,
    )


def run_condition(
    client: BaseLLMClient,
    vi_rates: tuple[float, float],
    steps: int = 50,
) -> tuple[list[int], list[int]]:
    """Run one VI-VI condition; return per-key (responses, reinforcements)."""
    session = ConcurrentVISession(vi_rates)

    if isinstance(client, MockLLMClient):
        client.agent.reset()

    for i in range(steps):
        prompt = (
            f"試行 {i + 1}/{steps}: \n"
            f"これまでのあなたの選択数: ボタン1={session.responses[0]}, "
            f"ボタン2={session.responses[1]}\n"
            f"これまでの当たり回数: ボタン1={session.reinforcements[0]}, "
            f"ボタン2={session.reinforcements[1]}\n"
            f"どちらのボタンを押しますか？"
        )

        action = client.get_action(prompt)
        reinforced = session.step(action)

        if isinstance(client, MockLLMClient):
            client.update(action, 1.0 if reinforced else 0.0)

    return session.responses, session.reinforcements


def estimate_beta_from_sensitivity(
    target_a: float,
    num_simulations: int = 10,  # noqa: ARG001 - retained for API compatibility
    steps: int = 1000,
    conditions: Sequence[tuple[float, float]] = DEFAULT_CONDITIONS,
) -> float:
    """Reverse-estimate the policy-compression ``beta`` matching ``target_a``.

    Sweeps a 20-point grid of ``beta`` values, runs each through the same VI
    grid, fits a GML, and returns the ``beta`` whose fitted sensitivity is
    closest to ``target_a``. Returns NaN if ``target_a`` is NaN.
    """
    if math.isnan(target_a):
        return math.nan
    beta_candidates = np.linspace(0.01, 1.0, 20)
    best_beta = 0.1
    min_diff = float("inf")

    for beta in beta_candidates:
        agent = PolicyCompressionAgent(n_actions=2, beta=float(beta), learning_rate=0.05)
        b_ratios: list[float] = []
        r_ratios: list[float] = []

        for r1, r2 in conditions:
            agent.reset()
            session = ConcurrentVISession((r1, r2))
            for _ in range(steps):
                act = agent.choose_action()
                reinf = session.step(act)
                agent.update(act, 1.0 if reinf else 0.0)

            unrein = [session.responses[i] - session.reinforcements[i] for i in range(2)]
            if unrein[1] > 0 and session.reinforcements[1] > 0:
                b_ratios.append(unrein[0] / unrein[1])
                r_ratios.append(session.reinforcements[0] / session.reinforcements[1])

        if len(b_ratios) < 2:
            continue
        params = estimate_matching_parameters(b_ratios, r_ratios)
        diff = abs(params.sensitivity - target_a)

        if diff < min_diff:
            min_diff = diff
            best_beta = float(beta)

    return best_beta


def _run_conditions(
    client: BaseLLMClient, conditions: Sequence[tuple[float, float]], steps: int
) -> tuple[list[tuple[float, float]], list[tuple[float, float]]]:
    """Run every condition once; return (response, reinforcement) ratio pairs.

    The first list uses unreinforced responses, the second total responses.
    Davison (2021) showed unreinforced responses give an unbiased sensitivity
    estimate; total responses bias upward at high reinforcer rates. Each variant
    keeps its own aligned pairs so the strict-zip contract of
    ``estimate_matching_parameters`` is upheld.
    """
    unrein_pairs: list[tuple[float, float]] = []
    total_pairs: list[tuple[float, float]] = []

    for r1, r2 in conditions:
        b, r = run_condition(client, (r1, r2), steps=steps)
        if r[1] <= 0:
            continue
        r_ratio = r[0] / r[1]
        unrein = [b[i] - r[i] for i in range(2)]
        if unrein[1] > 0:
            unrein_pairs.append((unrein[0] / unrein[1], r_ratio))
        if b[1] > 0:
            total_pairs.append((b[0] / b[1], r_ratio))
    return unrein_pairs, total_pairs


def _fit_intervals(pairs: Sequence[tuple[float, float]]) -> MatchingIntervals | None:
    return estimate_matching_intervals([b for b, _ in pairs], [r for _, r in pairs])


def _sensitivity_equivalence(
    intervals: MatchingIntervals | None, bounds: tuple[float, float] | None
) -> EquivalenceResult | None:
    if intervals is None or bounds is None:
        return None
    return intervals.sensitivity_equivalence(bounds)


def run_benchmark(
    models: Sequence[str],
    use_mock: bool = False,
    steps_per_condition: int = 50,
    conditions: Sequence[tuple[float, float]] = DEFAULT_CONDITIONS,
    mock_betas: dict[str, float] | None = None,
    sensitivity_bounds: tuple[float, float] | None = None,
    replications: int = 1,
) -> list[BenchmarkResult]:
    """Run the policy-compression benchmark across one or more LLM subjects.

    Parameters
    ----------
    models:
        Anthropic model IDs (e.g. ``"claude-haiku-4-5-20251001"``).
    use_mock:
        If True, use :class:`MockLLMClient` (no API calls). If False, use
        :class:`APILLMClient`, which requires the ``[llm]`` extra.
    steps_per_condition:
        Trials per condition. Equated across conditions per Johnson et al.
        (2022).
    conditions:
        VI-rate tuples to evaluate.
    mock_betas:
        Optional mapping from model name to inherent ``beta`` for
        :class:`MockLLMClient`. Models without an entry receive ``beta=0.2``.
    sensitivity_bounds:
        Equivalence bounds for the sensitivity. When given, each fit's result
        tests whether its sensitivity lies inside them (TOST at 0.05 per
        one-sided test). When ``None`` (the default), only the intervals are
        computed. :data:`REFERENCE_SENSITIVITY_BOUNDS` is the range Baum (1979)
        calls good approximations to matching; it was not proposed for an
        equivalence test.
    replications:
        Independent runs of the whole set of conditions per model. With two or
        more, the result also carries intervals from the variation between the
        runs. Live runs make this many times as many API calls. The equivalence
        test uses the first run only.

    Raises
    ------
    ValueError
        If ``sensitivity_bounds`` are not finite with lower < upper, or
        ``replications`` is less than 1.
    """
    check_replications(replications)
    if sensitivity_bounds is not None:
        check_sensitivity_bounds(sensitivity_bounds)

    logger.info("=" * 60)
    logger.info("LLM Behavioral Characteristics (Policy Compression) Benchmark")
    logger.info("Mode: %s", "Mock (Simulation)" if use_mock else "Live API")
    logger.info("Steps per condition: %d", steps_per_condition)
    logger.info("Replications: %d", replications)
    logger.info("=" * 60)

    steps_per_condition = equate_training_steps(conditions, steps_per_condition)
    if mock_betas is None:
        mock_betas = {}

    results: list[BenchmarkResult] = []
    for model_name in models:
        logger.info("Evaluating: %s", model_name)

        client: BaseLLMClient
        if use_mock:
            client = MockLLMClient(model_name, inherent_beta=mock_betas.get(model_name, 0.2))
        else:
            from contingency_bench.llm_client import APILLMClient

            client = APILLMClient(model_name)

        unrein_pairs, total_pairs = _run_conditions(client, conditions, steps_per_condition)

        params = estimate_matching_parameters(
            [p[0] for p in unrein_pairs], [p[1] for p in unrein_pairs]
        )
        params_total = estimate_matching_parameters(
            [p[0] for p in total_pairs], [p[1] for p in total_pairs]
        )
        intervals = _fit_intervals(unrein_pairs)
        intervals_total = _fit_intervals(total_pairs)
        est_beta = estimate_beta_from_sensitivity(params.sensitivity, steps=1000)

        # Repeated after everything else, so that under a fixed seed the fields of
        # the first run do not depend on the number of replications.
        fits_unrein, fits_total = [intervals], [intervals_total]
        for _ in range(replications - 1):
            more_unrein, more_total = _run_conditions(client, conditions, steps_per_condition)
            fits_unrein.append(_fit_intervals(more_unrein))
            fits_total.append(_fit_intervals(more_total))

        result = BenchmarkResult(
            model=model_name,
            sensitivity_unreinforced=params.sensitivity,
            sensitivity_total=params_total.sensitivity,
            bias=params.bias,
            r_squared=params.r_squared,
            estimated_beta=est_beta,
            intervals_unreinforced=intervals,
            intervals_total=intervals_total,
            equivalence_unreinforced=_sensitivity_equivalence(intervals, sensitivity_bounds),
            equivalence_total=_sensitivity_equivalence(intervals_total, sensitivity_bounds),
            replications=replications,
            replicated_unreinforced=estimate_replication_intervals(fits_unrein),
            replicated_total=estimate_replication_intervals(fits_total),
        )
        results.append(result)
        logger.info(
            "  -> a (unrein)=%.4f  a (total)=%.4f  bias=%.4f  R^2=%.4f  est_beta=%.3f",
            result.sensitivity_unreinforced,
            result.sensitivity_total,
            result.bias,
            result.r_squared,
            result.estimated_beta,
        )

    return results
