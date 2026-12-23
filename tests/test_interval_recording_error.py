"""Error of partial-interval, whole-interval and momentary recording on generated behavior.

Streams of behavior with known onsets and offsets are scored by
session-analyzer's ``record_intervals``; the error is the estimated minus the
true proportion of the observation occupied by the behavior.

That partial-interval recording never underestimates and whole-interval
recording never overestimates follows from their definitions, so the sign alone
says nothing about published results. Two checks on the size of the error do:

- ``test_mean_error_equals_the_published_table``: the mean errors of one-zero
  (partial-interval) sampling in Brereton, Tuke & Fernandez (2022), Tables 1
  and 2, on streams generated from the conditions the article describes.
- ``test_mean_error_equals_the_expected_value``: the expected values of the
  three methods for an alternating renewal process with exponential event
  durations and interim times, over a grid of frequency, duration and interval.
  Partial-interval: Pustejovsky & Swan (2015), Equation 15. Momentary:
  Pustejovsky (2015), Equation 3. Whole-interval: derived here from Equation 15,
  as partial-interval recording of the absence of the behavior.

The tables in ``docs/{en,ja}/interval-recording-error.md`` are the output of the
same grid; ``test_docs_show_the_measured_errors`` keeps them equal.

Needs session-analyzer with ``analytics.discontinuous_recording``; the module is
skipped without it.

References
----------
Brereton, J. E., Tuke, J., & Fernandez, E. J. (2022). A simulated comparison of
    behavioural observation sampling methods. *Scientific Reports, 12*(1),
    Article 3096. https://doi.org/10.1038/s41598-022-07169-5
Pustejovsky, J. E. (2015). Measurement-comparable effect sizes for single-case
    studies of free-operant behavior. *Psychological Methods, 20*(3), 342-359.
    https://doi.org/10.1037/met0000019
Pustejovsky, J. E., & Swan, D. M. (2015). Four methods for analyzing partial
    interval recording data, with application to single-case research.
    *Multivariate Behavioral Research, 50*(3), 365-380.
    https://doi.org/10.1080/00273171.2015.1014879
"""

from __future__ import annotations

import math
import random
import re
import statistics
from functools import cache
from pathlib import Path

import pytest

pytest.importorskip("session_analyzer.analytics.discontinuous_recording")

from session_analyzer.analytics.discontinuous_recording import (  # noqa: E402
    RecordingMethod,
    record_intervals,
)

ROOT = Path(__file__).resolve().parent.parent
OBSERVATION_S = 3600

Event = tuple[float, float]


# --- Published mean errors ---------------------------------------------------


def _one_event_per_block(rng: random.Random, block: int, duration: int) -> list[Event]:
    """One event of ``duration`` whole seconds at a random second of every block, inside it."""
    onsets = (
        start + rng.randrange(block - duration + 1) for start in range(0, OBSERVATION_S, block)
    )
    return [(onset, onset + duration) for onset in onsets]


# The tolerance is the rounding of the table. The 50-s duration rows add the
# sampling error of the article's 100 sessions (standard error about 0.0006);
# it is about 0.0001 in the 5-s ones, and the frequency rows have none.
#
# Left out: the 500-s intervals (3600 s is not a whole number of them, and the
# article scores the remainder as an interval), and the 30-s events with 50-s
# intervals, printed as 0.008. That mean lies outside the 95% percentile range
# printed next to it (0.047 to 0.103); this generator gives 0.080.
@pytest.mark.parametrize(
    ("block", "duration", "interval", "published", "tolerance"),
    [
        (3, 1, 5, 0.667, 0.001),
        (3, 1, 50, 0.667, 0.001),
        (30, 1, 5, 0.133, 0.001),
        (30, 1, 50, 0.967, 0.001),
        (300, 1, 5, 0.013, 0.001),
        (300, 1, 50, 0.163, 0.001),
        (600, 3, 5, 0.006, 0.001),
        (600, 3, 50, 0.082, 0.003),
        (600, 30, 5, 0.007, 0.001),
        (600, 300, 5, 0.007, 0.001),
        (600, 300, 50, 0.082, 0.003),
    ],
)
def test_mean_error_equals_the_published_table(
    block: int, duration: int, interval: int, published: float, tolerance: float
) -> None:
    rng = random.Random(0)
    errors = [
        record_intervals(_one_event_per_block(rng, block, duration), OBSERVATION_S, interval).error(
            "partial"
        )
        for _ in range(500)
    ]
    assert statistics.fmean(errors) == pytest.approx(published, abs=tolerance)


# --- Expected values over a grid ---------------------------------------------

METHODS: tuple[RecordingMethod, ...] = ("partial", "whole", "momentary")
EVENTS_PER_MINUTE = (0.5, 1.0, 2.0)
MEAN_DURATIONS_S = (5, 10, 20)
INTERVALS_S = (5, 10, 30, 60)
SESSIONS = 100


def _alternating_stream(
    rng: random.Random, mean_duration: float, mean_interim: float
) -> list[Event]:
    """Exponential event durations and interim times, in equilibrium at time 0."""
    events: list[Event] = []
    t = 0.0
    # Exponential times have no memory, so the event under way at time 0 has a
    # full exponential duration left.
    occurring = rng.random() < mean_duration / (mean_duration + mean_interim)
    while t < OBSERVATION_S:
        end = t + rng.expovariate(1 / (mean_duration if occurring else mean_interim))
        if occurring:
            events.append((t, end))
        occurring = not occurring
        t = end
    return events


@cache
def _sweep() -> dict[tuple[float, int, int, RecordingMethod], tuple[float, float]]:
    """Mean error and its standard error for every cell of the grid."""
    cells: dict[tuple[float, int, int, RecordingMethod], tuple[float, float]] = {}
    rng = random.Random(0)
    for rate in EVENTS_PER_MINUTE:
        for duration in MEAN_DURATIONS_S:
            streams = [
                _alternating_stream(rng, duration, 60 / rate - duration) for _ in range(SESSIONS)
            ]
            for interval in INTERVALS_S:
                records = [record_intervals(s, OBSERVATION_S, interval) for s in streams]
                for method in METHODS:
                    errors = [r.error(method) for r in records]
                    cells[rate, duration, interval, method] = (
                        statistics.fmean(errors),
                        statistics.stdev(errors) / math.sqrt(SESSIONS),
                    )
    return cells


def _expected_error(
    method: RecordingMethod, duration: float, interim: float, interval: float
) -> float:
    prevalence = duration / (duration + interim)
    if method == "partial":
        return (1 - prevalence) * (1 - math.exp(-interval / interim))
    if method == "whole":
        return -prevalence * (1 - math.exp(-interval / duration))
    return 0.0


@pytest.mark.parametrize("method", METHODS)
@pytest.mark.parametrize("interval", INTERVALS_S)
@pytest.mark.parametrize("duration", MEAN_DURATIONS_S)
@pytest.mark.parametrize("rate", EVENTS_PER_MINUTE)
def test_mean_error_equals_the_expected_value(
    rate: float, duration: int, interval: int, method: RecordingMethod
) -> None:
    mean, standard_error = _sweep()[rate, duration, interval, method]
    expected = _expected_error(method, duration, 60 / rate - duration, interval)

    assert standard_error < 0.01  # else the comparison below could not fail
    # 4 standard errors, because the grid makes 108 comparisons; 0.001 for the
    # cells where nearly every session has the same error.
    assert mean == pytest.approx(expected, abs=4 * standard_error + 0.001)


# --- Documentation -----------------------------------------------------------


def _table_rows(method: RecordingMethod) -> list[str]:
    rows = []
    for rate in EVENTS_PER_MINUTE:
        for duration in MEAN_DURATIONS_S:
            errors = (_sweep()[rate, duration, c, method][0] for c in INTERVALS_S)
            cells = (f"{error:+.2f}".replace("-", "−") for error in errors)
            cells = (cell[1:] if cell[1:] == "0.00" else cell for cell in cells)
            prevalence = rate * duration / 60
            rows.append(f"| {rate:g} | {duration} | {prevalence:.2f} | {' | '.join(cells)} |")
    return rows


@pytest.mark.parametrize("language", ["en", "ja"])
def test_docs_show_the_measured_errors(language: str) -> None:
    page = ROOT / "docs" / language / "interval-recording-error.md"
    lines = page.read_text(encoding="utf-8").splitlines()
    shown = [line for line in lines if re.match(r"\| \d", line)]
    assert shown == [row for method in METHODS for row in _table_rows(method)]
