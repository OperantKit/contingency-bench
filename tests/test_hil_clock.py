"""The clock of a host-side run where ``time.monotonic`` is coarse."""

from __future__ import annotations

import time
from types import SimpleNamespace

import pytest

pytest.importorskip("experiment_io")

from contingency_bench import hil_crf


@pytest.mark.parametrize(
    ("resolution", "expected", "name"),
    [
        (1e-9, time.monotonic, "monotonic"),
        (0.015625, time.perf_counter, "perf_counter"),
    ],
)
def test_the_default_clock_is_never_coarser_than_1_ms(
    monkeypatch: pytest.MonkeyPatch, resolution: float, expected: object, name: str
) -> None:
    monkeypatch.setattr(
        time, "get_clock_info", lambda _: SimpleNamespace(resolution=resolution)
    )
    clock = hil_crf._default_clock()
    assert clock is expected
    assert hil_crf._clock_type(clock) == name
