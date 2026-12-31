"""Choose the next condition from the data so far, for one parameter.

The parameter is the sensitivity ``a`` of the generalized matching law, fitted
to unreinforced responses on the concurrent procedure. Conditions are run one
at a time until the 95% confidence interval of ``a`` is no wider than a target
(0.1 by default) or a maximum number of conditions is reached. Three rules for
the next condition are compared:

- ``fixed``: go through :data:`~contingency_bench.benchmark.DEFAULT_CONDITIONS`
  in order, again and again.
- ``adaptive``: after three starting conditions, take the candidate that is
  expected to add the most information about the slope.
- ``ends``: after the same three starting conditions, alternate the two extreme
  candidates. It ignores the data, so it shows what the adaptive rule gains by
  using them.

For the adaptive rule, let ``x`` be log(R1/R2) and ``v`` the variance of the
log ratio of unreinforced responses, approximated by ``1/U1 + 1/U2``. With
weights ``1/v``, one more condition ``d`` adds about ``(x_d - mean(x))**2 / v_d``
to the weighted sum of squares of ``x``, and the candidate with the largest
gain is run. ``x_d`` is predicted as ``k * logit(p_d)``, with ``k`` fitted to the
conditions run so far, and ``v_d`` from the current line and the mean number of
unreinforced responses per condition. The approximation of ``v`` treats trials
as independent, which they are not for a learning subject.

For a line with normal errors of known variance, the largest gain is also the
largest mutual information between the slope and the next outcome, the utility
used in adaptive design optimization (Myung et al., 2013). Unlike that method,
there is no prior or posterior here: the run stops on the unweighted regression
interval that :mod:`contingency_bench.laws` uses.

Stopping as soon as the interval is narrow favors runs whose points happen to
lie close to a line, so the interval at the stop can cover less than 95%.
:func:`compare` therefore also reports how often it contains the value from a
long run of the same rule.

Run from the command line::

    python -m contingency_bench.adaptive --seeds 20 --out result.json

References
----------
Myung, J. I., Cavagnaro, D. R., & Pitt, M. A. (2013). A tutorial on adaptive
design optimization. Journal of Mathematical Psychology, 57(3-4), 53-67.
https://doi.org/10.1016/j.jmp.2013.05.005
"""

from __future__ import annotations

import argparse
import json
import math
from collections.abc import Callable, Iterable, Sequence
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

import numpy as np

from contingency_bench.benchmark import DEFAULT_CONDITIONS, run_condition
from contingency_bench.laws import MIN_PAIRS, LineFit, fit_line
from contingency_bench.llm_client import BaseLLMClient, MockLLMClient

Condition = tuple[float, float]

CANDIDATES: tuple[Condition, ...] = tuple((i / 10, (10 - i) / 10) for i in range(1, 10))
START_CONDITIONS: tuple[Condition, ...] = ((0.2, 0.8), (0.5, 0.5), (0.8, 0.2))
TARGET_WIDTH = 0.1
MAX_CONDITIONS = 20
DEFAULT_STEPS = 1000
DEFAULT_SEEDS = 20
DEFAULT_BETA = 0.2
REFERENCE_CONDITIONS = 200


@dataclass(frozen=True)
class Observation:
    """One condition that was run."""

    condition: Condition
    unreinforced: tuple[int, int]
    reinforcers: tuple[int, int]

    @property
    def usable(self) -> bool:
        """Whether both log ratios exist, so that the condition enters the fit."""
        return min(*self.unreinforced, *self.reinforcers) > 0


@dataclass(frozen=True)
class DesignRun:
    """Conditions run until the target width, or until the maximum."""

    observations: tuple[Observation, ...]
    fit: LineFit | None
    reached: bool

    @property
    def n_conditions(self) -> int:
        """Conditions run, including those that could not enter the fit."""
        return len(self.observations)


ChooseCondition = Callable[[Sequence[Observation]], Condition]


def fit_observations(observations: Sequence[Observation]) -> LineFit | None:
    """Fit the line to unreinforced responses; ``None`` if it cannot be fitted."""
    return fit_line(
        [
            (o.unreinforced[0] / o.unreinforced[1], o.reinforcers[0] / o.reinforcers[1])
            for o in observations
            if o.usable
        ]
    )


def interval_width(fit: LineFit | None) -> float:
    """Width of the 95% confidence interval of the slope; infinite without a fit."""
    return math.inf if fit is None else 2 * fit.t_crit() * fit.slope_stderr


def choose_fixed(observations: Sequence[Observation]) -> Condition:
    """Return the next condition of the fixed grid, starting over at its end."""
    return DEFAULT_CONDITIONS[len(observations) % len(DEFAULT_CONDITIONS)]


def choose_adaptive(observations: Sequence[Observation]) -> Condition:
    """Return the candidate expected to add the most information about the slope.

    The starting conditions come first, and again while no line can be fitted.
    Candidates with equal gain are taken in the order of :data:`CANDIDATES`.
    """
    n = len(observations)
    fit = fit_observations(observations)
    if n < len(START_CONDITIONS) or fit is None:
        return START_CONDITIONS[n % len(START_CONDITIONS)]

    used = [o for o in observations if o.usable]
    x = np.array([math.log(o.reinforcers[0] / o.reinforcers[1]) for o in used])
    weights = np.array([1 / (1 / o.unreinforced[0] + 1 / o.unreinforced[1]) for o in used])
    x_mean = float(np.average(x, weights=weights))
    logit = np.array([math.log(o.condition[0] / o.condition[1]) for o in used])
    k = float(logit @ x / (logit @ logit))
    n_unreinforced = float(np.mean([sum(o.unreinforced) for o in used]))

    def gain(candidate: Condition) -> float:
        x_d = k * math.log(candidate[0] / candidate[1])
        log_ratio = fit.slope * x_d + fit.intercept
        # With U1 + U2 = N and U1/U2 = exp(z), 1/U1 + 1/U2 = (2 + 2 cosh z) / N.
        variance = (2 + 2 * math.cosh(log_ratio)) / n_unreinforced
        return (x_d - x_mean) ** 2 / variance

    return max(CANDIDATES, key=gain)


def choose_ends(observations: Sequence[Observation]) -> Condition:
    """Return the starting conditions, then the two extreme candidates in turn."""
    n = len(observations) - len(START_CONDITIONS)
    return START_CONDITIONS[n] if n < 0 else (CANDIDATES[0], CANDIDATES[-1])[n % 2]


RULES: dict[str, ChooseCondition] = {
    "fixed": choose_fixed,
    "adaptive": choose_adaptive,
    "ends": choose_ends,
}


def run_until_precise(
    client: BaseLLMClient,
    choose: ChooseCondition,
    *,
    target_width: float = TARGET_WIDTH,
    max_conditions: int = MAX_CONDITIONS,
    steps: int = DEFAULT_STEPS,
) -> DesignRun:
    """Run conditions until the interval of the slope is at most ``target_width``.

    The width is checked after every condition once the line can be fitted. The
    sessions draw from numpy's global generator, so seed it with
    ``np.random.seed`` to repeat a run.
    """
    if not target_width >= 0:
        raise ValueError(f"target_width must be 0 or more, got {target_width}")
    if max_conditions < MIN_PAIRS:
        raise ValueError(f"max_conditions must be at least {MIN_PAIRS}, got {max_conditions}")
    if steps <= 0:
        raise ValueError("steps must be positive")
    observations: list[Observation] = []
    while True:
        condition = choose(observations)
        b, r = run_condition(client, condition, steps=steps)
        observations.append(Observation(condition, (b[0] - r[0], b[1] - r[1]), (r[0], r[1])))
        fit = fit_observations(observations)
        reached = interval_width(fit) <= target_width
        if reached or len(observations) >= max_conditions:
            return DesignRun(tuple(observations), fit, reached)


def _contains(fit: LineFit | None, value: float) -> bool:
    return fit is not None and abs(fit.slope - value) <= fit.t_crit() * fit.slope_stderr


def compare(
    beta: float = DEFAULT_BETA,
    seeds: Iterable[int] = range(DEFAULT_SEEDS),
    *,
    target_width: float = TARGET_WIDTH,
    max_conditions: int = MAX_CONDITIONS,
    steps: int = DEFAULT_STEPS,
    reference_conditions: int = REFERENCE_CONDITIONS,
) -> dict[str, Any]:
    """Run every rule on the simulated subject, once per seed.

    ``reference_slope`` is the slope of one run of ``reference_conditions``
    conditions under the same rule, on a seed that is not in ``seeds``.
    ``covered`` counts the seeds that reached the target with an interval
    that contains it. Runs that did not reach the target count as
    ``max_conditions`` in the median and the mean.
    """
    seed_list = list(seeds)
    if not seed_list:
        raise ValueError("at least one seed is required")
    result: dict[str, Any] = {
        "subject": "MockLLMClient",
        "beta": beta,
        "steps": steps,
        "target_width": target_width,
        "max_conditions": max_conditions,
        "seeds": seed_list,
        "rules": {},
    }
    for name, choose in RULES.items():
        np.random.seed(max(seed_list) + 1)
        reference = run_until_precise(
            MockLLMClient("mock", inherent_beta=beta),
            choose,
            target_width=0.0,
            max_conditions=reference_conditions,
            steps=steps,
        ).fit
        reference_slope = math.nan if reference is None else reference.slope
        runs = []
        for seed in seed_list:
            np.random.seed(seed)
            runs.append(
                run_until_precise(
                    MockLLMClient("mock", inherent_beta=beta),
                    choose,
                    target_width=target_width,
                    max_conditions=max_conditions,
                    steps=steps,
                )
            )
        counts = [run.n_conditions for run in runs]
        result["rules"][name] = {
            "reached": sum(run.reached for run in runs),
            "median_conditions": float(np.median(counts)),
            "mean_conditions": float(np.mean(counts)),
            "reference_slope": reference_slope,
            "covered": sum(run.reached and _contains(run.fit, reference_slope) for run in runs),
            "runs": [
                {
                    "seed": seed,
                    "reached": run.reached,
                    "n_conditions": run.n_conditions,
                    "width": interval_width(run.fit),
                    "fit": None if run.fit is None else asdict(run.fit),
                    "p_first": [o.condition[0] for o in run.observations],
                }
                for seed, run in zip(seed_list, runs, strict=True)
            ],
        }
    return result


def format_comparison(result: dict[str, Any]) -> str:
    """Markdown table with one row per rule."""
    n = len(result["seeds"])
    lines = [
        f"{result['subject']} beta={result['beta']}, {result['steps']} trials per condition, "
        f"target width {result['target_width']}, at most {result['max_conditions']} conditions",
        "",
        "| Rule | Reached | Median conditions | Mean conditions | Slope of the long run "
        "| Interval contains it |",
        "|---|---|---|---|---|---|",
    ]
    lines += [
        f"| {name} | {rule['reached']}/{n} | {rule['median_conditions']:g} "
        f"| {rule['mean_conditions']:.1f} | {rule['reference_slope']:.3f} "
        f"| {rule['covered']}/{rule['reached']} |"
        for name, rule in result["rules"].items()
    ]
    return "\n".join(lines)


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="python -m contingency_bench.adaptive",
        description="Count the conditions that a fixed grid and an adaptive rule need.",
    )
    parser.add_argument("--beta", type=float, default=DEFAULT_BETA, help="beta of the subject")
    parser.add_argument("--seeds", type=int, default=DEFAULT_SEEDS, help="seeds 0..N-1")
    parser.add_argument("--steps", type=int, default=DEFAULT_STEPS, help="trials per condition")
    parser.add_argument("--target-width", type=float, default=TARGET_WIDTH)
    parser.add_argument("--max-conditions", type=int, default=MAX_CONDITIONS)
    parser.add_argument("--out", type=Path, help="path of the JSON result")
    args = parser.parse_args(argv)
    result = compare(
        args.beta,
        range(args.seeds),
        target_width=args.target_width,
        max_conditions=args.max_conditions,
        steps=args.steps,
    )
    print(format_comparison(result))
    if args.out is not None:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(json.dumps(result, indent=1) + "\n", encoding="utf-8")
        print(f"wrote {args.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
