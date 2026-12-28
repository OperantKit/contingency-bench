"""Write the OKL log of a hardware run without the disk in the measurement.

The thread that reads the port also stamps the responses and sends the
reinforcer commands, so a disk that is slow to take a line would show up in
the latencies the run is there to measure. The lines are written by another
thread (``session_recorder.BackgroundOklSink``). A disk that takes no more
lines does not end the run either: the lines are kept until it does, and what
is still missing at the end is reported beside the measurement.
"""

from __future__ import annotations

import contextlib
import gc
import sys
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path

from session_recorder import BackgroundOklSink

RETRY_INTERVAL_S = 1.0
GIVE_UP_AFTER_S = 5.0  # after the end of the run


@dataclass
class HilLog:
    """The sink of one run, if it has a log; ``error`` says at the end what is missing."""

    sink: BackgroundOklSink | None = None
    error: str | None = None


@contextlib.contextmanager
def hil_log(path: Path | None) -> Iterator[HilLog]:
    """Give the log for ``path``; when the block ends, its lines are written.

    The file is created by ``sink.write_header``, not here. An error of the
    block is raised as it is, with stderr saying what the log lacks.
    """
    if path is None:
        yield HilLog()
        return
    # What an earlier run of this process left behind may hold a schedule,
    # which only the thread that made it can free: not the one started here.
    gc.collect()
    sink = BackgroundOklSink(
        path,
        on_failure=lambda exc: _say(
            f"warning: the log cannot be written: {exc}; "
            "the run goes on, and its lines are kept in memory"
        ),
        on_recovery=lambda: _say(
            "warning: the log is written again, with the lines that were kept"
        ),
        retry_interval=RETRY_INTERVAL_S,
        give_up_after=GIVE_UP_AFTER_S,
    )
    log = HilLog(sink)
    try:
        yield log
    finally:
        try:
            sink.close()
        except OSError as exc:
            log.error = str(exc)
            _say(f"warning: the log is not complete: {exc}")


def _say(line: str) -> None:
    print(line, file=sys.stderr, flush=True)
