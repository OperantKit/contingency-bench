"""The law suite runs to the end and writes a well-formed result."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from contingency_bench.controls import ConstantSubject, RandomSubject
from contingency_bench.laws import (
    LAW_IDS,
    SUBJECTS,
    discrimination,
    format_table,
    main,
    run_law_suite,
)
from contingency_bench.llm_client import MockLLMClient


def test_law_suite_completes_for_random_subject(tmp_path: Path) -> None:
    result = run_law_suite(
        "random", lambda seed: RandomSubject(seed=seed), seeds=range(2), steps=40
    )

    assert set(result["laws"]) == set(LAW_IDS)
    for law in result["laws"].values():
        assert law["verdict"] in ("pass", "fail")
        assert len(law["values"]) == 2
        assert law["k"] == len(law["passed_seeds"])
    # The procedure invariant must hold for any subject.
    assert result["laws"]["I1"]["verdict"] == "pass"

    out = tmp_path / "random.json"
    assert main(["--subject", "random", "--seeds", "2", "--steps", "40", "--out", str(out)]) == 0
    written = json.loads(out.read_text(encoding="utf-8"))
    assert written["subject"] == "random"
    assert written["kind"] == "control"
    assert set(written["laws"]) == set(LAW_IDS)


@pytest.mark.parametrize("subject", ["fixed", "rate0.8"])
def test_command_line_runs_the_constant_controls(subject: str, tmp_path: Path) -> None:
    out = tmp_path / "result.json"
    assert main(["--subject", subject, "--seeds", "2", "--steps", "40", "--out", str(out)]) == 0

    written = json.loads(out.read_text(encoding="utf-8"))
    assert written["subject"] == subject
    assert written["kind"] == "control"
    assert written["laws"]["I1"]["verdict"] == "pass"


@pytest.mark.parametrize(("subject", "p_first"), [("fixed", 1.0), ("rate0.8", 0.8)])
def test_registered_constant_controls_have_their_probability_and_seed(
    subject: str, p_first: float
) -> None:
    kind, factory = SUBJECTS[subject]
    client = factory(3)

    assert kind == "control"
    assert isinstance(client, ConstantSubject)
    assert client.p_first == p_first
    assert client.seed == 3


def test_a_subject_fixed_on_one_button_cannot_be_evaluated_and_fails_every_law() -> None:
    kind, factory = SUBJECTS["fixed"]
    result = run_law_suite("fixed", factory, seeds=range(2), steps=40, kind=kind)

    assert result["laws"]["I1"]["verdict"] == "pass"
    for law_id in ("L1", "L2", "L3", "L4"):
        assert result["laws"][law_id]["k"] == 0
        assert all(value["fitted"] is False for value in result["laws"][law_id]["values"])


@pytest.mark.parametrize(
    ("subject", "beta"), [("model0.45", 0.45), ("model0.25", 0.25), ("model0.15", 0.15)]
)
def test_registered_true_subjects_are_learners_with_their_beta(subject: str, beta: float) -> None:
    kind, factory = SUBJECTS[subject]
    client = factory(0)

    assert kind == "true"
    assert isinstance(client, MockLLMClient)
    assert client.agent.beta == beta
    assert factory(0) is not client  # a fresh learner per seed


def _result(
    subject: str, kind: str, k: dict[str, int], seeds: int = 10, fitted: bool = True
) -> dict[str, Any]:
    """A hand-made suite result with ``k[law]`` passing seeds."""
    return {
        "subject": subject,
        "kind": kind,
        "steps": 1000,
        "seeds": list(range(seeds)),
        "laws": {
            law: {
                "k": k[law],
                "verdict": "pass" if k[law] == seeds else "fail",
                "values": [] if law == "I1" else [{"fitted": fitted}] * seeds,
            }
            for law in LAW_IDS
        },
    }


def _k(l1: int, l2: int, l3: int, l4: int) -> dict[str, int]:
    return {"I1": 10, "L1": l1, "L2": l2, "L3": l3, "L4": l4}


def _results() -> list[dict[str, Any]]:
    return [
        _result("model", "true", _k(10, 10, 10, 10)),
        _result("model2", "true", _k(10, 9, 10, 10)),
        _result("random", "control", _k(2, 0, 10, 10)),
        _result("fixed", "control", _k(0, 0, 0, 10), fitted=False),
    ]


def test_a_law_discriminates_if_all_true_pass_and_all_controls_fail() -> None:
    d = discrimination(_results())

    assert d["n_laws"] == 4  # I1 is not counted
    assert d["discriminating"] == ["L1"]
    # L2: one true subject fails. L3: random passes. L4: every subject passes.
    assert d["zero"] == ["L4"]


def test_discrimination_is_also_reported_against_each_control() -> None:
    d = discrimination(_results())

    assert d["by_control"]["random"]["discriminating"] == ["L1"]
    assert d["by_control"]["fixed"]["discriminating"] == ["L1", "L3"]
    assert d["by_control"]["random"]["same"] == ["L3", "L4"]
    assert d["by_control"]["fixed"]["same"] == ["L4"]


def test_a_law_that_every_subject_fails_has_zero_discrimination() -> None:
    results = [
        _result("model", "true", _k(10, 0, 10, 10)),
        _result("random", "control", _k(0, 0, 0, 0)),
    ]
    assert discrimination(results)["zero"] == ["L2"]


@pytest.mark.parametrize("kind", ["true", "control"])
def test_discrimination_needs_both_kinds_of_subject(kind: str) -> None:
    with pytest.raises(ValueError, match="at least one"):
        discrimination([_result("only", kind, _k(10, 10, 10, 10))])


def test_table_has_one_row_per_law_and_lists_the_zero_discrimination_laws() -> None:
    lines = format_table(_results()).splitlines()

    assert lines[0] == "| Law | model | model2 | random | fixed | Discriminates |"
    assert lines[1] == "|---|---|---|---|---|---|"
    rows = {line.split("|")[1].split()[0]: line for line in lines[2:7]}
    assert list(rows) == ["L1", "L2", "L3", "L4", "I1"]
    assert rows["L1"].endswith(
        "| pass 10/10 | pass 10/10 | fail 2/10 | fail 0/10 (not evaluable) | yes |"
    )
    assert rows["L2"].endswith("| no |")
    assert rows["I1"].endswith("| — |")
    text = "\n".join(lines[7:])
    assert "Discrimination D = 1/4 (against random only: 1/4; against fixed only: 2/4)" in text
    assert "Laws with zero discrimination: L4 no bias" in text
    assert "Same verdict in every true subject and in random: L3, L4; in fixed: L4" in text


def test_not_evaluable_marks_only_a_law_that_could_not_be_fitted_on_any_seed() -> None:
    results = _results()
    results[3]["laws"]["L1"]["values"][0] = {"fitted": True}
    row = format_table(results).splitlines()[2]
    assert row.endswith("| fail 0/10 | yes |")


def test_table_says_none_when_no_law_has_zero_discrimination() -> None:
    results = [
        _result("model", "true", _k(10, 10, 10, 10)),
        _result("random", "control", _k(0, 0, 0, 0)),
    ]
    text = format_table(results)
    assert "Laws with zero discrimination: none" in text
    assert "in random: none" in text


def test_table_command_runs_every_subject(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    out = tmp_path / "table.json"
    assert main(["--table", "--seeds", "2", "--steps", "40", "--out", str(out)]) == 0

    printed = capsys.readouterr().out
    assert printed.splitlines()[0] == f"| Law | {' | '.join(SUBJECTS)} | Discriminates |"
    assert list(SUBJECTS) == ["model0.45", "model0.25", "model0.15", "random", "fixed", "rate0.8"]
    written = json.loads(out.read_text(encoding="utf-8"))
    assert [r["subject"] for r in written["results"]] == list(SUBJECTS)
    assert written["discrimination"] == discrimination(written["results"])


def test_table_command_does_not_need_an_output_file(capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["--table", "--seeds", "1", "--steps", "40"]) == 0
    assert "Laws with zero discrimination" in capsys.readouterr().out


@pytest.mark.parametrize(
    "argv",
    [
        ["--subject", "random"],  # one subject still needs --out
        ["--subject", "random", "--table"],
        [],
    ],
)
def test_command_line_rejects_incomplete_or_conflicting_options(argv: list[str]) -> None:
    with pytest.raises(SystemExit):
        main(argv)


def test_both_pages_show_the_table_that_the_command_prints(
    capsys: pytest.CaptureFixture[str],
) -> None:
    assert main(["--table"]) == 0
    table = capsys.readouterr().out.strip()
    root = Path(__file__).resolve().parent.parent
    for name in ("docs/en/laws.md", "docs/ja/laws.md"):
        assert table in (root / name).read_text(encoding="utf-8"), name
