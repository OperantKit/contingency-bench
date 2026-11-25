"""Command-line entry point for ``contingency-bench``."""

from __future__ import annotations

import argparse
import logging
import sys
from collections.abc import Sequence

from contingency_bench.benchmark import (
    DEFAULT_SENSITIVITY_BOUNDS,
    BenchmarkResult,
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


def _print_interval_row(
    model: str,
    responses: str,
    intervals: MatchingIntervals | None,
    equivalence: EquivalenceResult | None,
) -> None:
    if intervals is None or equivalence is None:
        cells = ["n/a"] * 5
    else:
        cells = [
            _format_interval(intervals.sensitivity_ci),
            _format_interval(intervals.bias_ci),
            _format_interval(equivalence.ci),
            f"{equivalence.p_value:.4f}",
            "equivalent" if equivalence.equivalent else "not shown",
        ]
    print(
        f"{model:<25} | {responses:<6} | {cells[0]:<20} | {cells[1]:<20} | "
        f"{cells[2]:<20} | {cells[3]:<7} | {cells[4]}"
    )


def _print_intervals(results: Sequence[BenchmarkResult], bounds: tuple[float, float]) -> None:
    print()
    print("=" * 130)
    print("INTERVALS AND EQUIVALENCE")
    print(
        f"{'Model':<25} | {'Resp.':<6} | {'a 95% CI':<20} | {'log b 95% CI':<20} | "
        f"{'a 90% CI':<20} | {'TOST p':<7} | a in bounds"
    )
    print("-" * 130)
    for res in results:
        _print_interval_row(
            res.model, "unrein", res.intervals_unreinforced, res.equivalence_unreinforced
        )
        _print_interval_row(res.model, "total", res.intervals_total, res.equivalence_total)
    print("=" * 130)
    print(
        f"Equivalence bounds of a: [{bounds[0]:g}, {bounds[1]:g}]. "
        "Two one-sided tests at 0.05 each; the 90% CI lies inside the bounds iff equivalent."
    )
    if bounds == DEFAULT_SENSITIVITY_BOUNDS:
        print("The default bounds are the range Baum (1979) calls good approximations to matching;")
        print("it was not proposed for an equivalence test. Set others with --equivalence-margin.")
    print('"not shown" means equivalence was not shown; it does not show that a differs from 1.')
    print("n/a: fewer than three usable conditions, or no spread in the reinforcement ratios.")


def _print_summary(
    results: Sequence[BenchmarkResult],
    bounds: tuple[float, float] = DEFAULT_SENSITIVITY_BOUNDS,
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
        default=DEFAULT_SENSITIVITY_BOUNDS,
        help=(
            "Equivalence bounds of the sensitivity a. "
            f"Default: {DEFAULT_SENSITIVITY_BOUNDS[0]:g} {DEFAULT_SENSITIVITY_BOUNDS[1]:g} "
            "(Baum, 1979)."
        ),
    )
    parser.add_argument(
        "--verbose",
        "-v",
        action="store_true",
        help="Emit benchmark progress logs.",
    )
    args = parser.parse_args(argv)
    bounds: tuple[float, float] = (args.equivalence_margin[0], args.equivalence_margin[1])
    try:
        check_sensitivity_bounds(bounds)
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
    )
    _print_summary(results, bounds)
    return 0


if __name__ == "__main__":
    sys.exit(main())
