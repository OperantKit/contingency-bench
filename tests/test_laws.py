"""The law suite runs to the end and writes a well-formed result."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from contingency_bench.controls import ConstantSubject, RandomSubject
from contingency_bench.laws import LAW_IDS, SUBJECTS, main, run_law_suite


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
