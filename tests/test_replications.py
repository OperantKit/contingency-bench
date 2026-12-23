"""Intervals from repeated runs of the benchmark."""

from __future__ import annotations

import math

import numpy as np
import pytest
from scipy import stats

from contingency_bench import benchmark, cli
from contingency_bench.matching import MatchingParameters


@pytest.fixture
def no_beta_search(monkeypatch: pytest.MonkeyPatch) -> None:
    """Skip the slow search for beta, which the intervals do not use."""
    monkeypatch.setattr(benchmark, "estimate_beta_from_sensitivity", lambda *_a, **_k: 0.2)


def _fits(*values: tuple[float, float]) -> list[MatchingParameters]:
    return [MatchingParameters(a, log_b, 1.0) for a, log_b in values]


def _covers(interval: tuple[float, float], value: float) -> bool:
    return interval[0] <= value <= interval[1]


def test_interval_is_the_t_interval_of_the_mean() -> None:
    a, log_b = [0.7, 0.8, 0.95, 0.75], [0.1, -0.2, 0.0, 0.05]
    result = benchmark.estimate_replication_intervals(_fits(*zip(a, log_b, strict=True)))
    assert result is not None
    assert result.n_runs == 4
    for values, mean, sd, ci in (
        (a, result.sensitivity, result.sensitivity_sd, result.sensitivity_ci),
        (log_b, result.bias, result.bias_sd, result.bias_ci),
    ):
        assert mean == pytest.approx(np.mean(values))
        assert sd == pytest.approx(np.std(values, ddof=1))
        assert ci == pytest.approx(
            stats.t.interval(0.95, 3, loc=np.mean(values), scale=stats.sem(values))
        )


def test_confidence_sets_the_width() -> None:
    fits = _fits((0.7, 0.0), (0.9, 0.1), (0.8, 0.2))
    narrow = benchmark.estimate_replication_intervals(fits, confidence=0.5)
    wide = benchmark.estimate_replication_intervals(fits, confidence=0.99)
    assert narrow is not None
    assert wide is not None
    assert wide.sensitivity_ci[0] < narrow.sensitivity_ci[0]
    assert wide.sensitivity_ci[1] > narrow.sensitivity_ci[1]
    for bad in (0.0, 1.0, math.nan):
        with pytest.raises(ValueError, match="confidence"):
            benchmark.estimate_replication_intervals(fits, confidence=bad)


def test_runs_without_a_fit_are_left_out() -> None:
    two = _fits((0.7, 0.0), (0.9, 0.1))
    result = benchmark.estimate_replication_intervals([two[0], None, two[1]])
    assert result == benchmark.estimate_replication_intervals(two)
    assert result is not None
    assert result.n_runs == 2
    assert benchmark.estimate_replication_intervals([two[0], None]) is None
    assert benchmark.estimate_replication_intervals([]) is None


@pytest.mark.slow
def test_coverage_of_the_two_kinds_of_interval(no_beta_search: None) -> None:
    """The run-to-run interval covers near 95%; the single-run interval does not.

    With 200 experiments the standard error of a coverage of 0.95 is 0.015, so the
    accepted range is 0.95 plus or minus about 2.6 standard errors.
    """
    np.random.seed(777)
    results = [
        benchmark.run_benchmark(["m"], use_mock=True, steps_per_condition=200, replications=5)[0]
        for _ in range(200)
    ]
    single = [res.intervals_total for res in results]
    repeated = [res.replicated_total for res in results]
    assert all(fit is not None for fit in single + repeated)
    # The expected estimate, from all 1000 runs.
    expected = float(np.mean([fit.sensitivity for fit in repeated if fit is not None]))

    single_coverage = np.mean([_covers(f.sensitivity_ci, expected) for f in single if f])
    coverage = np.mean([_covers(f.sensitivity_ci, expected) for f in repeated if f])
    assert single_coverage < 0.90
    assert 0.91 <= coverage <= 0.99


def test_one_run_by_default(no_beta_search: None) -> None:
    np.random.seed(0)
    (result,) = benchmark.run_benchmark(["m"], use_mock=True, steps_per_condition=200)
    assert result.replications == 1
    assert result.replicated_unreinforced is None
    assert result.replicated_total is None


def test_replications_leave_the_fields_of_the_first_run_unchanged(no_beta_search: None) -> None:
    def run(replications: int) -> benchmark.BenchmarkResult:
        np.random.seed(0)
        (result,) = benchmark.run_benchmark(
            ["m"],
            use_mock=True,
            steps_per_condition=200,
            sensitivity_bounds=(0.5, 1.5),
            replications=replications,
        )
        return result

    one, three = run(1), run(3)
    assert three.replications == 3
    added = {"replications", "replicated_unreinforced", "replicated_total"}
    for name in set(vars(one)) - added:
        assert getattr(three, name) == getattr(one, name), name


def test_each_fit_is_summarized_from_its_own_responses(
    no_beta_search: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    fitted: list[object] = []
    original = benchmark.estimate_matching_intervals

    def recording(b: list[float], r: list[float]) -> object:
        fitted.append(original(b, r))
        return fitted[-1]

    monkeypatch.setattr(benchmark, "estimate_matching_intervals", recording)
    np.random.seed(0)
    (result,) = benchmark.run_benchmark(
        ["m"], use_mock=True, steps_per_condition=200, replications=4
    )
    assert len(fitted) == 8  # unreinforced and total responses of four runs
    assert result.replicated_unreinforced == benchmark.estimate_replication_intervals(
        fitted[0::2]  # type: ignore[arg-type]
    )
    assert result.replicated_total == benchmark.estimate_replication_intervals(
        fitted[1::2]  # type: ignore[arg-type]
    )


def test_fewer_than_one_run_is_rejected_before_any_trial(monkeypatch: pytest.MonkeyPatch) -> None:
    def no_trials(*_args: object, **_kwargs: object) -> None:
        raise AssertionError("a condition was run")

    monkeypatch.setattr(benchmark, "run_condition", no_trials)
    with pytest.raises(ValueError, match="replications"):
        benchmark.run_benchmark(["m"], use_mock=True, replications=0)
    with pytest.raises(SystemExit) as exit_info:
        cli.main(["--mock", "--replications", "0"])
    assert exit_info.value.code == 2


def _replication_rows(out: str) -> list[list[str]]:
    table = out.split("INTERVALS FROM REPEATED RUNS")[1]
    rows = [[cell.strip() for cell in line.split("|")] for line in table.splitlines()]
    return [row for row in rows if len(row) == 7 and row[0] != "Model"]


def _result(
    replications: int, summary: benchmark.ReplicationIntervals | None
) -> benchmark.BenchmarkResult:
    return benchmark.BenchmarkResult(
        "m",
        0.8,
        0.9,
        0.0,
        0.99,
        0.2,
        replications=replications,
        replicated_unreinforced=None,
        replicated_total=summary,
    )


def test_summary_prints_the_repeated_runs(capsys: pytest.CaptureFixture[str]) -> None:
    summary = benchmark.estimate_replication_intervals(_fits((0.7, 0.0), (0.9, 0.1)))
    assert summary is not None
    cli._print_summary([_result(3, summary)])
    out = capsys.readouterr().out
    unrein, total = _replication_rows(out)
    assert unrein == ["m", "unrein", *["n/a"] * 5]
    assert total == [
        "m",
        "total",
        "2/3",
        "0.8000",
        "0.1414",
        "[{:.4f}, {:.4f}]".format(*summary.sensitivity_ci),
        "[{:.4f}, {:.4f}]".format(*summary.bias_ci),
    ]
    assert "were left out" in out


def test_summary_of_one_run_points_to_the_option(capsys: pytest.CaptureFixture[str]) -> None:
    cli._print_summary([_result(1, None)])
    out = capsys.readouterr().out
    assert "INTERVALS FROM REPEATED RUNS" not in out
    assert "--replications R" in out


def test_cli_runs_the_replications(
    no_beta_search: None, capsys: pytest.CaptureFixture[str]
) -> None:
    np.random.seed(0)
    argv = ["--mock", "--steps", "200", "--model", "claude-opus-5-5", "--replications", "3"]
    assert cli.main(argv) == 0
    out = capsys.readouterr().out
    rows = _replication_rows(out)
    assert [row[:3] for row in rows] == [
        ["claude-opus-5-5", "unrein", "3/3"],
        ["claude-opus-5-5", "total", "3/3"],
    ]
    assert "were left out" not in out
