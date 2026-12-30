"""Tests for the CLI defaults and the summary it prints."""

from __future__ import annotations

import math
import re
from pathlib import Path

import numpy as np
import pytest

from contingency_bench import benchmark, cli
from contingency_bench.matching import estimate_matching_intervals

# APILLMClient sends the name unchanged to the Anthropic Messages API, so the
# defaults must be Anthropic model IDs (dated snapshot or current alias).
_ANTHROPIC_ID = re.compile(r"^claude-(haiku|sonnet|opus|fable)-\d+(-\d+)?(-\d{8})?$")


def test_default_models_are_anthropic_ids() -> None:
    assert cli.DEFAULT_MODELS
    for model in cli.DEFAULT_MODELS:
        assert _ANTHROPIC_ID.match(model), model


def test_mock_betas_cover_exactly_the_default_models() -> None:
    assert set(cli.DEFAULT_MOCK_BETAS) == set(cli.DEFAULT_MODELS)


def test_help_lists_the_default_models(capsys, monkeypatch) -> None:  # type: ignore[no-untyped-def]
    monkeypatch.setenv("COLUMNS", "400")  # argparse wraps at hyphens otherwise
    try:
        cli.main(["--help"])
    except SystemExit:
        pass
    out = " ".join(capsys.readouterr().out.split())
    assert ", ".join(cli.DEFAULT_MODELS) in out


def test_docstring_example_model_is_an_anthropic_id() -> None:
    doc = benchmark.run_benchmark.__doc__ or ""
    examples = re.findall(r'``"([^"]+)"``', doc)
    assert examples
    for model in examples:
        assert _ANTHROPIC_ID.match(model), model


def test_documented_cli_examples_use_anthropic_ids() -> None:
    root = Path(__file__).resolve().parent.parent
    for name in ("README.md", "README.ja.md", "docs/en/benchmark.md", "docs/ja/benchmark.md"):
        text = (root / name).read_text(encoding="utf-8")
        for model in re.findall(r"--model\s+(\S+)", text):
            assert _ANTHROPIC_ID.match(model), f"{name}: {model}"


# --- intervals and equivalence tests -----------------------------------------

_REINFORCEMENT_RATIOS = [1 / 9, 3 / 7, 1.0, 7 / 3, 9.0]
# Scatter on the log axis that is orthogonal to the five log ratios.
_SCATTER = [0.01, -0.02, 0.02, -0.02, 0.01]


def _result(a: float, **changes: object) -> benchmark.BenchmarkResult:
    """A result whose two fits have sensitivity ``a``, with little scatter."""
    responses = [
        math.exp(a * math.log(r) + e) for r, e in zip(_REINFORCEMENT_RATIOS, _SCATTER, strict=True)
    ]
    intervals = estimate_matching_intervals(responses, _REINFORCEMENT_RATIOS)
    assert intervals is not None
    equivalence = intervals.sensitivity_equivalence((0.90, 1.11))
    fields: dict[str, object] = {
        "model": "subject",
        "sensitivity_unreinforced": a,
        "sensitivity_total": a,
        "bias": 0.0,
        "r_squared": 1.0,
        "estimated_beta": 0.2,
        "intervals_unreinforced": intervals,
        "intervals_total": intervals,
        "equivalence_unreinforced": equivalence,
        "equivalence_total": equivalence,
    }
    fields.update(changes)
    return benchmark.BenchmarkResult(**fields)  # type: ignore[arg-type]


def _interval_rows(out: str) -> list[list[str]]:
    table = out.split("INTERVALS AND EQUIVALENCE")[1]
    rows = [[cell.strip() for cell in line.split("|")] for line in table.splitlines()]
    return [row for row in rows if len(row) == 8 and row[0] != "Model"]


def test_the_published_range_is_a_reference_not_a_default() -> None:
    assert benchmark.REFERENCE_SENSITIVITY_BOUNDS == (0.90, 1.11)
    assert not hasattr(benchmark, "DEFAULT_SENSITIVITY_BOUNDS")


def test_run_benchmark_tests_nothing_without_bounds() -> None:
    np.random.seed(0)
    (result,) = benchmark.run_benchmark(["m"], use_mock=True, steps_per_condition=500)
    assert result.intervals_unreinforced is not None
    assert result.intervals_total is not None
    assert result.equivalence_unreinforced is None
    assert result.equivalence_total is None


def test_help_cites_the_published_range_only_as_a_reference(
    capsys: pytest.CaptureFixture[str],
) -> None:
    with pytest.raises(SystemExit):
        cli.main(["--help"])
    help_text = " ".join(capsys.readouterr().out.split())
    assert "Baum" in help_text
    assert "no test" in help_text


def test_result_without_intervals_keeps_its_old_constructor() -> None:
    result = benchmark.BenchmarkResult("m", 0.8, 0.9, 0.0, 0.99, 0.2)
    assert result.intervals_unreinforced is None
    assert result.intervals_total is None
    assert result.equivalence_unreinforced is None
    assert result.equivalence_total is None


def test_run_benchmark_reports_intervals_of_both_fits() -> None:
    np.random.seed(0)
    (result,) = benchmark.run_benchmark(
        ["m"], use_mock=True, steps_per_condition=500, sensitivity_bounds=(0.1, 2.0)
    )
    for intervals, equivalence, point in (
        (
            result.intervals_unreinforced,
            result.equivalence_unreinforced,
            result.sensitivity_unreinforced,
        ),
        (result.intervals_total, result.equivalence_total, result.sensitivity_total),
    ):
        assert intervals is not None
        assert equivalence is not None
        assert intervals.sensitivity == pytest.approx(point, abs=1e-6)
        low, high = intervals.sensitivity_ci
        assert low < point < high
        assert equivalence.bounds == (0.1, 2.0)
        assert equivalence == intervals.sensitivity_equivalence((0.1, 2.0))
    assert result.intervals_unreinforced is not None
    assert result.intervals_unreinforced.bias == pytest.approx(result.bias, abs=1e-6)


def test_run_benchmark_has_no_intervals_from_two_conditions() -> None:
    np.random.seed(0)
    (result,) = benchmark.run_benchmark(
        ["m"], use_mock=True, steps_per_condition=200, conditions=((0.3, 0.7), (0.7, 0.3))
    )
    assert result.intervals_unreinforced is None
    assert result.equivalence_unreinforced is None


@pytest.mark.parametrize("bounds", [(1.1, 0.9), (1.0, 1.0), (math.nan, 1.1), (0.9, math.inf)])
def test_bad_bounds_are_rejected_before_any_trial(
    bounds: tuple[float, float], monkeypatch: pytest.MonkeyPatch
) -> None:
    def no_trials(*_args: object, **_kwargs: object) -> None:
        raise AssertionError("a condition was run")

    monkeypatch.setattr(benchmark, "run_condition", no_trials)
    with pytest.raises(ValueError, match="bounds"):
        benchmark.run_benchmark(["m"], use_mock=True, sensitivity_bounds=bounds)
    with pytest.raises(SystemExit) as exit_info:
        cli.main(["--mock", "--equivalence-margin", str(bounds[0]), str(bounds[1])])
    assert exit_info.value.code == 2


@pytest.mark.parametrize(
    ("argv", "expected"),
    [([], None), (["--equivalence-margin", "0.8", "1.25"], (0.8, 1.25))],
)
def test_cli_passes_the_bounds_on(
    argv: list[str],
    expected: tuple[float, float] | None,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    seen: list[object] = []

    def fake_run(**kwargs: object) -> list[benchmark.BenchmarkResult]:
        seen.append(kwargs["sensitivity_bounds"])
        return []

    monkeypatch.setattr(cli, "run_benchmark", fake_run)
    assert cli.main(["--mock", *argv]) == 0
    assert seen == [expected]
    out = capsys.readouterr().out
    if expected is None:
        assert "No equivalence test" in out
    else:
        assert f"[{expected[0]:g}, {expected[1]:g}]" in out


def test_summary_prints_intervals_and_the_decision(capsys: pytest.CaptureFixture[str]) -> None:
    cli._print_summary([_result(1.0), _result(0.8)], (0.90, 1.11))
    rows = _interval_rows(capsys.readouterr().out)
    assert [row[1] for row in rows] == ["unrein", "total"] * 2
    assert [row[2] for row in rows] == ["5"] * 4
    assert [row[7] for row in rows] == ["equivalent"] * 2 + ["not shown"] * 2

    intervals = _result(1.0).intervals_total
    equivalence = _result(1.0).equivalence_total
    assert intervals is not None
    assert equivalence is not None
    assert rows[0][3] == "[{:.4f}, {:.4f}]".format(*intervals.sensitivity_ci)
    assert rows[0][4] == "[{:.4f}, {:.4f}]".format(*intervals.bias_ci)
    assert rows[0][5] == "[{:.4f}, {:.4f}]".format(*equivalence.ci)
    assert rows[0][6] == f"{equivalence.p_value:.4f}"


def test_summary_without_bounds_prints_only_the_intervals(
    capsys: pytest.CaptureFixture[str],
) -> None:
    result = _result(1.0, equivalence_unreinforced=None, equivalence_total=None)
    cli._print_summary([result], None)
    out = capsys.readouterr().out
    rows = _interval_rows(out)
    intervals = result.intervals_total
    assert intervals is not None
    for row in rows:
        assert row[3] == "[{:.4f}, {:.4f}]".format(*intervals.sensitivity_ci)
        assert row[5:] == ["-"] * 3
    assert "No equivalence test" in out
    assert "Baum" not in out


def test_summary_warns_about_few_conditions(capsys: pytest.CaptureFixture[str]) -> None:
    four = estimate_matching_intervals([1 / 8, 1 / 2, 2.0, 8.0], [1 / 9, 3 / 7, 7 / 3, 9.0])
    assert four is not None
    cli._print_summary([_result(1.0, intervals_unreinforced=four)], None)
    out = capsys.readouterr().out
    assert [row[2] for row in _interval_rows(out)] == ["4", "5"]
    assert "fewer than 5 usable conditions" in out
    cli._print_summary([_result(1.0)], None)
    assert "fewer than 5 usable conditions" not in capsys.readouterr().out


@pytest.mark.parametrize("a", [0.85, 1.2])  # the lower / the upper test decides
def test_summary_prints_the_larger_p_value(a: float, capsys: pytest.CaptureFixture[str]) -> None:
    equivalence = _result(a).equivalence_total
    assert equivalence is not None
    cli._print_summary([_result(a)], (0.90, 1.11))
    expected = max(equivalence.p_lower, equivalence.p_upper)
    assert expected > 0.5
    assert [row[6] for row in _interval_rows(capsys.readouterr().out)] == [f"{expected:.4f}"] * 2


def test_summary_says_when_there_is_no_interval(capsys: pytest.CaptureFixture[str]) -> None:
    result = _result(1.0, intervals_total=None, equivalence_total=None)
    cli._print_summary([result], (0.90, 1.11))
    unrein, total = _interval_rows(capsys.readouterr().out)
    assert unrein[7] == "equivalent"
    assert total[2:] == ["n/a"] * 6


def test_cli_prints_the_table_of_a_mock_run(capsys: pytest.CaptureFixture[str]) -> None:
    np.random.seed(0)
    argv = ["--mock", "--steps", "200", "--model", "claude-opus-5-5"]
    assert cli.main([*argv, "--equivalence-margin", "0.9", "1.11"]) == 0
    rows = _interval_rows(capsys.readouterr().out)
    assert [row[:2] for row in rows] == [
        ["claude-opus-5-5", "unrein"],
        ["claude-opus-5-5", "total"],
    ]
    for row in rows:
        assert row[7] in {"equivalent", "not shown"}
