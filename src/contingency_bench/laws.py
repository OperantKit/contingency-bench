"""Pass/fail law suite for subjects on the concurrent VI-VI procedure.

Each law is a predicate on one run (all conditions, one seed). A subject
passes a law only if it passes on every seed. The predicates are defined by a
test on the fitted generalized matching line, not by threshold values taken
from the literature:

- ``I1`` Procedure invariant: in every condition the responses sum to the
  number of trials, and on each button reinforcers do not exceed responses.
  Every subject, including negative controls, should pass it; a failure
  points to the procedure, not the subject.
- ``L1`` Sensitivity to reinforcement (total responses): the slope ``a`` of
  log(B1/B2) on log(R1/R2) is greater than 0 by a one-sided t test.
- ``L2`` Sensitivity to reinforcement (unreinforced responses): the same test
  on the ratio of unreinforced responses.
- ``L3`` Not overmatching: the lower end of the 95% confidence interval of the
  total-response slope does not exceed 1.
- ``L4`` No bias: the 95% confidence interval of the total-response intercept
  (log b) contains 0.

Pairs are built as in :func:`~contingency_bench.benchmark.run_benchmark`
(conditions with no reinforcer on button 2 are dropped), and only pairs with
both ratios greater than 0 enter the log-log fit. With fewer than three
usable pairs, or with all log(R1/R2) equal, the fit cannot be made and every
law that needs it fails ("cannot be evaluated" is never a pass). alpha = 0.05.

The suite runs two kinds of subject: ``true`` subjects, whose choices depend on
the reinforcement they receive, and ``control`` subjects, whose choices do not.
A law *discriminates* if every true subject passes it and every control fails
it. A law has *zero discrimination* if its verdict is the same for all subjects.

Run from the command line::

    python -m contingency_bench.laws --subject random --out result.json
    python -m contingency_bench.laws --table
"""

from __future__ import annotations

import argparse
import json
import math
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import numpy as np
from scipy import stats

from contingency_bench.benchmark import DEFAULT_CONDITIONS, run_condition
from contingency_bench.controls import ConstantSubject, RandomSubject
from contingency_bench.llm_client import BaseLLMClient, MockLLMClient

LAW_IDS: tuple[str, ...] = ("I1", "L1", "L2", "L3", "L4")
LAW_NAMES: dict[str, str] = {
    "I1": "procedure invariant",
    "L1": "sensitivity to reinforcement (total responses)",
    "L2": "sensitivity to reinforcement (unreinforced responses)",
    "L3": "not overmatching",
    "L4": "no bias",
}
ALPHA = 0.05
MIN_PAIRS = 3
DEFAULT_SEEDS = 10
DEFAULT_STEPS = 1000

MODEL_BETAS: tuple[float, ...] = (0.45, 0.25, 0.15)

SubjectFactory = Callable[[int], BaseLLMClient]


def _model_factory(beta: float) -> SubjectFactory:
    # The learner draws from numpy's global generator, which the suite seeds.
    return lambda _seed: MockLLMClient(f"model{beta}", inherent_beta=beta)


# Subjects that the command line can run: name -> (kind, factory).
SUBJECTS: dict[str, tuple[str, SubjectFactory]] = {
    **{f"model{beta}": ("true", _model_factory(beta)) for beta in MODEL_BETAS},
    "random": ("control", lambda seed: RandomSubject(seed=seed)),
    "fixed": ("control", lambda seed: ConstantSubject(p_first=1.0, seed=seed)),
    "rate0.8": ("control", lambda seed: ConstantSubject(p_first=0.8, seed=seed)),
}


@dataclass(frozen=True)
class LineFit:
    """A log-log line fitted with standard errors."""

    slope: float
    slope_stderr: float
    intercept: float
    intercept_stderr: float
    n_pairs: int

    @property
    def df(self) -> int:
        return self.n_pairs - 2

    def t_crit(self) -> float:
        return float(stats.t.ppf(1 - ALPHA / 2, self.df))


def fit_line(pairs: Sequence[tuple[float, float]]) -> LineFit | None:
    """Fit log(behavior ratio) on log(reinforcer ratio); None if it cannot be fitted."""
    usable = [(b, r) for b, r in pairs if b > 0 and r > 0]
    if len(usable) < MIN_PAIRS:
        return None
    y = np.log([p[0] for p in usable])
    x = np.log([p[1] for p in usable])
    if np.ptp(x) == 0:
        return None
    res = stats.linregress(x, y)
    return LineFit(
        slope=float(res.slope),
        slope_stderr=float(res.stderr),
        intercept=float(res.intercept),
        intercept_stderr=float(res.intercept_stderr),
        n_pairs=len(usable),
    )


def _slope_positive(fit: LineFit | None) -> bool:
    if fit is None:
        return False
    if fit.slope_stderr == 0:
        return fit.slope > 0
    p = float(stats.t.sf(fit.slope / fit.slope_stderr, fit.df))
    return fit.slope > 0 and p < ALPHA


def _not_overmatching(fit: LineFit | None) -> bool:
    if fit is None:
        return False
    return not (fit.slope - fit.t_crit() * fit.slope_stderr > 1.0)


def _no_bias(fit: LineFit | None) -> bool:
    if fit is None:
        return False
    if math.isclose(fit.intercept, 0.0, abs_tol=1e-12):
        return True
    return abs(fit.intercept) <= fit.t_crit() * fit.intercept_stderr


def _fit_values(fit: LineFit | None) -> dict[str, Any]:
    if fit is None:
        return {"fitted": False}
    return {
        "fitted": True,
        "slope": fit.slope,
        "slope_stderr": fit.slope_stderr,
        "intercept": fit.intercept,
        "intercept_stderr": fit.intercept_stderr,
        "n_pairs": fit.n_pairs,
    }


@dataclass(frozen=True)
class RunPairs:
    """(behavior ratio, reinforcer ratio) of each condition of one run.

    A condition with no reinforcer on button 2, or with no counted response on
    it, has no pair.
    """

    total: list[tuple[float, float]]  # all responses
    unreinforced: list[tuple[float, float]]  # responses minus reinforcers
    invariant: bool  # the procedure invariant I1 held in every condition


def collect_pairs(
    client: BaseLLMClient,
    steps: int,
    conditions: Sequence[tuple[float, float]] = DEFAULT_CONDITIONS,
) -> RunPairs:
    """Run every condition once and return the pairs that the lines are fitted to."""
    unrein_pairs: list[tuple[float, float]] = []
    total_pairs: list[tuple[float, float]] = []
    invariant = True
    for vi_rates in conditions:
        b, r = run_condition(client, vi_rates, steps=steps)
        invariant = invariant and sum(b) == steps and all(r[i] <= b[i] for i in range(2))
        if r[1] <= 0:
            continue
        r_ratio = r[0] / r[1]
        unrein = [b[i] - r[i] for i in range(2)]
        if unrein[1] > 0:
            unrein_pairs.append((unrein[0] / unrein[1], r_ratio))
        if b[1] > 0:
            total_pairs.append((b[0] / b[1], r_ratio))
    return RunPairs(total=total_pairs, unreinforced=unrein_pairs, invariant=invariant)


def evaluate_run(
    client: BaseLLMClient,
    steps: int,
    conditions: Sequence[tuple[float, float]] = DEFAULT_CONDITIONS,
) -> dict[str, tuple[bool, dict[str, Any]]]:
    """Run every condition once and return ``law id -> (passed, values)``."""
    pairs = collect_pairs(client, steps, conditions)
    fit_total = fit_line(pairs.total)
    fit_unrein = fit_line(pairs.unreinforced)
    total_values = _fit_values(fit_total)
    return {
        "I1": (pairs.invariant, {}),
        "L1": (_slope_positive(fit_total), total_values),
        "L2": (_slope_positive(fit_unrein), _fit_values(fit_unrein)),
        "L3": (_not_overmatching(fit_total), total_values),
        "L4": (_no_bias(fit_total), total_values),
    }


def run_law_suite(
    subject: str,
    make_subject: SubjectFactory,
    seeds: Iterable[int] = range(DEFAULT_SEEDS),
    steps: int = DEFAULT_STEPS,
    conditions: Sequence[tuple[float, float]] = DEFAULT_CONDITIONS,
    kind: str = "control",
) -> dict[str, Any]:
    """Run the suite on one subject over several seeds.

    Before each seed, numpy's global generator (used by the session and by
    the simulated learner) is seeded with the same value that is passed to
    ``make_subject``. A law's verdict is ``"pass"`` only if it passed on every
    seed.
    """
    seed_list = list(seeds)
    if not seed_list:
        raise ValueError("at least one seed is required")
    if steps <= 0:
        raise ValueError("steps must be positive")

    per_law: dict[str, dict[str, Any]] = {
        law: {"name": LAW_NAMES[law], "passed_seeds": [], "values": []} for law in LAW_IDS
    }
    for seed in seed_list:
        np.random.seed(seed)
        outcome = evaluate_run(make_subject(seed), steps, conditions)
        for law_id in LAW_IDS:
            passed, values = outcome[law_id]
            per_law[law_id]["values"].append({"seed": seed, "passed": passed, **values})
            if passed:
                per_law[law_id]["passed_seeds"].append(seed)

    for entry in per_law.values():
        entry["k"] = len(entry["passed_seeds"])
        entry["verdict"] = "pass" if entry["k"] == len(seed_list) else "fail"

    return {
        "subject": subject,
        "kind": kind,
        "steps": steps,
        "seeds": seed_list,
        "conditions": [list(c) for c in conditions],
        "alpha": ALPHA,
        "laws": per_law,
    }


def summarize(result: dict[str, Any]) -> str:
    """One line per law, then the count of laws passed (``I1`` not counted)."""
    lines = [f"subject={result['subject']} steps={result['steps']} seeds={len(result['seeds'])}"]
    n = len(result["seeds"])
    for law_id in LAW_IDS:
        law = result["laws"][law_id]
        lines.append(f"  {law_id} {law['verdict']:<4} {law['k']}/{n}  {law['name']}")
    laws = [law_id for law_id in LAW_IDS if law_id != "I1"]
    passed = sum(result["laws"][law_id]["verdict"] == "pass" for law_id in laws)
    lines.append(f"  laws passed: {passed}/{len(laws)} (I1 not counted)")
    return "\n".join(lines)


def _verdict(result: dict[str, Any], law_id: str) -> str:
    return str(result["laws"][law_id]["verdict"])


def _discriminating(
    true: Sequence[dict[str, Any]], controls: Sequence[dict[str, Any]], laws: Sequence[str]
) -> list[str]:
    return [
        law
        for law in laws
        if all(_verdict(r, law) == "pass" for r in true)
        and all(_verdict(r, law) == "fail" for r in controls)
    ]


def _same_verdict(results: Sequence[dict[str, Any]], laws: Sequence[str]) -> list[str]:
    return [law for law in laws if len({_verdict(r, law) for r in results}) == 1]


def discrimination(results: Sequence[dict[str, Any]]) -> dict[str, Any]:
    """Which laws tell the true subjects from the controls (``I1`` not counted).

    ``results`` are suite results from :func:`run_law_suite`. ``discriminating``
    lists the laws that every true subject passes and every control fails;
    ``zero`` the laws with the same verdict for all subjects. ``by_control``
    gives both against each control alone (``same`` is the counterpart of
    ``zero``).
    """
    true = [r for r in results if r["kind"] == "true"]
    controls = [r for r in results if r["kind"] == "control"]
    if not true or not controls:
        raise ValueError("at least one true subject and at least one control are required")
    laws = [law for law in LAW_IDS if law != "I1"]
    return {
        "n_laws": len(laws),
        "discriminating": _discriminating(true, controls, laws),
        "zero": _same_verdict([*true, *controls], laws),
        "by_control": {
            c["subject"]: {
                "discriminating": _discriminating(true, [c], laws),
                "same": _same_verdict([*true, c], laws),
            }
            for c in controls
        },
    }


def _cell(result: dict[str, Any], law_id: str) -> str:
    law = result["laws"][law_id]
    cell = f"{law['verdict']} {law['k']}/{len(result['seeds'])}"
    fits = [value["fitted"] for value in law["values"] if "fitted" in value]
    if fits and not any(fits):
        cell += " (not evaluable)"
    return cell


def format_table(results: Sequence[dict[str, Any]]) -> str:
    """Markdown table of law by subject, followed by the discrimination summary.

    A cell shows the verdict and the number of seeds passed. ``(not
    evaluable)`` marks a fail because the line could not be fitted on any seed.
    """
    summary = discrimination(results)
    subjects = [r["subject"] for r in results]
    marks = {
        law: "yes" if law in summary["discriminating"] else "no" for law in LAW_IDS if law != "I1"
    }
    lines = [
        "| Law | " + " | ".join(subjects) + " | Discriminates |",
        "|" + "---|" * (len(subjects) + 2),
    ]
    for law_id in [*marks, "I1"]:
        mark = marks.get(law_id, "—")
        cells = [f"{law_id} {LAW_NAMES[law_id]}", *(_cell(r, law_id) for r in results), mark]
        lines.append("| " + " | ".join(cells) + " |")

    n_laws = summary["n_laws"]
    by_control = summary["by_control"]
    against = "; ".join(
        f"against {name} only: {len(d['discriminating'])}/{n_laws}"
        for name, d in by_control.items()
    )
    zero = ", ".join(f"{law} {LAW_NAMES[law]}" for law in summary["zero"]) or "none"
    same = "; ".join(
        f"in {name}: {', '.join(d['same']) or 'none'}" for name, d in by_control.items()
    )
    lines += [
        "",
        f"- Discrimination D = {len(summary['discriminating'])}/{n_laws} ({against})",
        f"- Laws with zero discrimination: {zero}",
        f"- Same verdict in every true subject and {same}",
    ]
    return "\n".join(lines)


def run_table(
    seeds: Iterable[int] = range(DEFAULT_SEEDS), steps: int = DEFAULT_STEPS
) -> list[dict[str, Any]]:
    """Run the suite on every subject in :data:`SUBJECTS`."""
    seed_list = list(seeds)
    return [
        run_law_suite(name, factory, seeds=seed_list, steps=steps, kind=kind)
        for name, (kind, factory) in SUBJECTS.items()
    ]


def _write_json(path: Path, payload: dict[str, Any]) -> None:
    stamped = {**payload, "created_utc": datetime.now(UTC).isoformat(timespec="seconds")}
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(stamped, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="python -m contingency_bench.laws",
        description="Run the pass/fail law suite on one subject, or on all of them as a table.",
    )
    which = parser.add_mutually_exclusive_group(required=True)
    which.add_argument("--subject", choices=sorted(SUBJECTS), help="run one subject")
    which.add_argument(
        "--table",
        action="store_true",
        help="run every subject and print the law-by-subject table in Markdown",
    )
    parser.add_argument("--seeds", type=int, default=DEFAULT_SEEDS, help="seeds 0..N-1")
    parser.add_argument("--steps", type=int, default=DEFAULT_STEPS, help="trials per condition")
    parser.add_argument(
        "--out", type=Path, help="path of the JSON result (required with --subject)"
    )
    args = parser.parse_args(argv)
    if args.subject and args.out is None:
        parser.error("--out is required with --subject")

    if args.table:
        results = run_table(range(args.seeds), args.steps)
        print(format_table(results))
        if args.out is not None:
            _write_json(args.out, {"results": results, "discrimination": discrimination(results)})
        return 0

    kind, factory = SUBJECTS[args.subject]
    result = run_law_suite(
        args.subject, factory, seeds=range(args.seeds), steps=args.steps, kind=kind
    )
    _write_json(args.out, result)
    print(summarize(result))
    print(f"wrote {args.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
