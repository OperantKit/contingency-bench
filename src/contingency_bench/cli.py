"""Command-line entry point for ``contingency-bench``."""

from __future__ import annotations

import argparse
import logging
import sys
from collections.abc import Sequence

from contingency_bench.benchmark import (
    REFERENCE_SENSITIVITY_BOUNDS,
    BenchmarkResult,
    ReplicationIntervals,
    check_replications,
    check_sensitivity_bounds,
    run_benchmark,
)
from contingency_bench.matching import EquivalenceResult, MatchingIntervals

# Anthropic model IDs: APILLMClient passes the name to the Messages API as is.
DEFAULT_MODELS: tuple[str, ...] = (
    "claude-haiku-4-5-20251001",
    "claude-sonnet-5",
    "claude-opus-5-5",
)

DEFAULT_MOCK_BETAS: dict[str, float] = {
    "claude-haiku-4-5-20251001": 0.45,
    "claude-sonnet-5": 0.25,
    "claude-opus-5-5": 0.15,
}


def _format_interval(interval: tuple[float, float]) -> str:
    return f"[{interval[0]:.4f}, {interval[1]:.4f}]"


# Below this many usable conditions (three residual degrees of freedom) the
# intervals are too wide and unstable to read much into.
_FEW_CONDITIONS = 5


def _print_interval_row(
    model: str,
    responses: str,
    intervals: MatchingIntervals | None,
    equivalence: EquivalenceResult | None,
) -> None:
    if intervals is None:
        cells = ["n/a"] * 6
    else:
        cells = [
            str(intervals.df + 2),
            _format_interval(intervals.sensitivity_ci),
            _format_interval(intervals.bias_ci),
        ]
        if equivalence is None:
            cells += ["-"] * 3
        else:
            cells += [
                _format_interval(equivalence.ci),
                f"{equivalence.p_value:.4f}",
                "equivalent" if equivalence.equivalent else "not shown",
            ]
    print(
        f"{model:<25} | {responses:<6} | {cells[0]:<3} | {cells[1]:<20} | {cells[2]:<20} | "
        f"{cells[3]:<20} | {cells[4]:<7} | {cells[5]}"
    )


def _print_intervals(
    results: Sequence[BenchmarkResult], bounds: tuple[float, float] | None
) -> None:
    print()
    print("=" * 136)
    print("INTERVALS AND EQUIVALENCE")
    print(
        f"{'Model':<25} | {'Resp.':<6} | {'n':<3} | {'a 95% CI':<20} | {'log b 95% CI':<20} | "
        f"{'a 90% CI':<20} | {'TOST p':<7} | a in bounds"
    )
    print("-" * 136)
    for res in results:
        _print_interval_row(
            res.model, "unrein", res.intervals_unreinforced, res.equivalence_unreinforced
        )
        _print_interval_row(res.model, "total", res.intervals_total, res.equivalence_total)
    print("=" * 136)
    print("n: usable conditions (the intervals have n - 2 degrees of freedom).")
    print("The intervals come from the scatter of the condition points around the line; they")
    print("do not include the variation between repeated runs.")
    fits = [
        fit
        for res in results
        for fit in (res.intervals_unreinforced, res.intervals_total)
        if fit is not None
    ]
    if any(fit.df + 2 < _FEW_CONDITIONS for fit in fits):
        print(
            f"Warning: some fits have fewer than {_FEW_CONDITIONS} usable conditions; "
            "their intervals are wide and unstable."
        )
    if bounds is None:
        print("No equivalence test: give bounds of a with --equivalence-margin LOW HIGH.")
    else:
        print(
            f"Equivalence bounds of a: [{bounds[0]:g}, {bounds[1]:g}]. "
            "Two one-sided tests at 0.05 each; the 90% CI lies inside the bounds iff equivalent."
        )
        print(
            '"not shown" means equivalence was not shown; it does not show that a differs from 1.'
        )
    print("n/a: fewer than three usable conditions, or no spread in the reinforcement ratios.")


def _print_replication_row(
    model: str, responses: str, replications: int, intervals: ReplicationIntervals | None
) -> None:
    if intervals is None:
        cells = ["n/a"] * 5
    else:
        cells = [
            f"{intervals.n_runs}/{replications}",
            f"{intervals.sensitivity:.4f}",
            f"{intervals.sensitivity_sd:.4f}",
            _format_interval(intervals.sensitivity_ci),
            _format_interval(intervals.bias_ci),
        ]
    print(
        f"{model:<25} | {responses:<6} | {cells[0]:<7} | {cells[1]:<8} | {cells[2]:<8} | "
        f"{cells[3]:<20} | {cells[4]}"
    )


def _print_replications(results: Sequence[BenchmarkResult]) -> None:
    repeated = [res for res in results if res.replications > 1]
    if not repeated:
        print("For intervals that include it, repeat the runs with --replications R.")
        return
    print()
    print("=" * 112)
    print("INTERVALS FROM REPEATED RUNS")
    print(
        f"{'Model':<25} | {'Resp.':<6} | {'runs':<7} | {'mean a':<8} | {'SD of a':<8} | "
        f"{'a 95% CI':<20} | log b 95% CI"
    )
    print("-" * 112)
    for res in repeated:
        _print_replication_row(res.model, "unrein", res.replications, res.replicated_unreinforced)
        _print_replication_row(res.model, "total", res.replications, res.replicated_total)
    print("=" * 112)
    print("runs: runs with a fit / all runs. The t intervals (runs - 1 degrees of freedom) are for")
    print("the mean of the estimates over runs; they do not correct a bias of the estimate itself.")
    print("The tables above, including any equivalence test, use the first run only.")
    if any(
        fit is None or fit.n_runs < res.replications
        for res in repeated
        for fit in (res.replicated_unreinforced, res.replicated_total)
    ):
        print(
            "Warning: runs without a fit (see n/a above) were left out; "
            "more --steps make them rarer."
        )


def _print_summary(
    results: Sequence[BenchmarkResult],
    bounds: tuple[float, float] | None = None,
) -> None:
    print()
    print("=" * 80)
    print("BENCHMARK SUMMARY")
    print(
        f"{'Model':<20} | {'a (unrein)':<12} | {'a (total)':<12} | "
        f"{'Bias (log b)':<13} | {'Est. Beta':<10}"
    )
    print("-" * 80)
    for res in results:
        print(
            f"{res.model:<20} | {res.sensitivity_unreinforced:<12.4f} | "
            f"{res.sensitivity_total:<12.4f} | {res.bias:<13.4f} | "
            f"{res.estimated_beta:<10.3f}"
        )
    print("=" * 80)
    print("a (unrein): GML sensitivity using unreinforced responses (Davison, 2021).")
    print("a (total) : GML sensitivity using total responses (biased upward; legacy).")
    print("Note: Lower a (unrein) -> higher estimated beta -> stronger behavioral inertia.")
    _print_intervals(results, bounds)
    _print_replications(results)


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="contingency-bench",
        description="LLM behavioral-characteristics benchmark on concurrent VI-VI sessions.",
    )
    parser.add_argument(
        "--mock",
        action="store_true",
        help="Use MockLLMClient (no API calls; CI-safe).",
    )
    parser.add_argument(
        "--steps",
        type=int,
        default=50,
        help="Steps per condition (equated across all conditions).",
    )
    parser.add_argument(
        "--model",
        action="append",
        dest="models",
        default=None,
        help="Repeatable. Defaults to " + ", ".join(DEFAULT_MODELS) + ".",
    )
    parser.add_argument(
        "--equivalence-margin",
        nargs=2,
        type=float,
        metavar=("LOW", "HIGH"),
        default=None,
        help=(
            "Equivalence bounds of the sensitivity a; when given, each fit is tested "
            "with two one-sided tests. Default: no test, intervals only. For reference, "
            f"Baum (1979) calls a in {REFERENCE_SENSITIVITY_BOUNDS[0]:g} to "
            f"{REFERENCE_SENSITIVITY_BOUNDS[1]:g} good approximations to matching, "
            "but that range was not proposed for an equivalence test."
        ),
    )
    parser.add_argument(
        "--replications",
        type=int,
        metavar="R",
        default=1,
        help=(
            "Independent runs of all conditions per model (default: 1). With 2 or more, "
            "also print intervals from the variation between runs; they narrow quickly up "
            "to about 10 runs. Live runs make R times as many API calls."
        ),
    )
    parser.add_argument(
        "--verbose",
        "-v",
        action="store_true",
        help="Emit benchmark progress logs.",
    )
    args = parser.parse_args(argv)
    bounds: tuple[float, float] | None = None
    if args.equivalence_margin is not None:
        bounds = (args.equivalence_margin[0], args.equivalence_margin[1])
        try:
            check_sensitivity_bounds(bounds)
        except ValueError as error:
            parser.error(str(error))
    try:
        check_replications(args.replications)
    except ValueError as error:
        parser.error(str(error))

    logging.basicConfig(
        level=logging.INFO if args.verbose else logging.WARNING,
        format="%(message)s",
    )

    models = tuple(args.models) if args.models else DEFAULT_MODELS
    results = run_benchmark(
        models=models,
        use_mock=args.mock,
        steps_per_condition=args.steps,
        mock_betas=DEFAULT_MOCK_BETAS,
        sensitivity_bounds=bounds,
        replications=args.replications,
    )
    _print_summary(results, bounds)
    return 0


if __name__ == "__main__":
    sys.exit(main())
