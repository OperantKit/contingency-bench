"""Host side of a hardware-in-the-loop run against the Teensy 4.1 fake chamber.

The session uses the same OperantKit parts as ``operantkit-py run``: a
contingency-dsl expression bridged to a contingency-py schedule, a
session-runner ``SessionRunner`` writing an OKL log through session-recorder,
and experiment-io ``drive`` with the serial backend on a real port and the
host's monotonic clock. The pyserial port is handed to ``SerialOperandum`` and
``SerialReinforcer`` as it is.

Session time is the host clock. The device's own time for each response is
kept beside the host's receipt time (``host_minus_device_ms``); the two clocks
are not aligned beyond the ``sync`` command, so that difference holds the
transmission delay plus a fixed offset of a few milliseconds at most.

After the session the device is stopped and its ``report`` (the latency from
each response to the arrival of its reinforcer command, measured inside the
Teensy) is fetched. ``drive`` closes the port when it returns, so the port is
opened again for that. The summary JSON holds the report under ``"device"``,
which is what ``operantkit-bench-hil-latency --device-report`` reads.

With ``realtime=True`` (``--realtime``), ``drive`` runs inside
``experiment_io.realtime.time_constraint(poll_interval)``: on macOS the host
loop's thread gets the time-constraint scheduling policy for the session and
the standard policy back afterwards. Whether the policy was applied is kept
under ``"realtime"`` in the summary; not getting it does not fail the run.

The OKL log is written by a thread of its own (``contingency_bench.hil_log``),
so a slow disk is not part of the measured latencies. Lines that could not be
written are reported under ``"log_error"``; the measurement is kept.

With ``sync_pulses`` (``--sync-pulses``) the board also sends sync pulses for
other recording devices, and each is a ``sync_pulse`` line of the log.

Requires the ``hil`` extra (pyserial and the OperantKit packages).
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from collections.abc import Callable, Sequence
from contextlib import AbstractContextManager
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from experiment_io import SyncPulse, SyncPulses

DEFAULT_BAUD = 115200
DEFAULT_REINFORCER_S = 0.05
DEFAULT_MAX_DURATION_S = 600.0
DEFAULT_REPORT_TIMEOUT_S = 5.0
_SETTLE_S = 0.2

Port = Any
Clock = Callable[[], float]


@dataclass(frozen=True)
class HilRun:
    """Outcome of one host-side run."""

    dsl: str
    target_reinforcers: int
    reinforcer_duration_s: float
    finished: bool
    n_reinforcers: int
    n_responses: int
    elapsed_s: float
    host_minus_device_ms: list[float] = field(default_factory=list)
    device: dict[str, Any] | None = None
    realtime: dict[str, Any] | None = None
    log_error: str | None = None


def _default_clock() -> Clock:
    from experiment_io import host_clock

    return host_clock()


def _clock_type(clock: Clock) -> str:
    """Name of ``clock`` for the log header."""
    return "perf_counter" if clock is time.perf_counter else "monotonic"


def _time_constraint(period_s: float) -> AbstractContextManager[Any]:
    from experiment_io.realtime import time_constraint

    return time_constraint(period_s)


def _open_serial(path: str, baud: int) -> Port:
    import serial

    return serial.Serial(path, baud, timeout=0)


def _build_schedule(source: str) -> Any:
    from contingency.bridge import from_dsl
    from contingency_dsl import parse
    from contingency_dsl.annotations.apparatus.extension import ApparatusExtension
    from contingency_dsl.annotations.measurement.extension import MeasurementExtension
    from contingency_dsl.annotations.stimulus.extension import StimulusExtension
    from contingency_dsl.annotations.subjects.extension import SubjectsExtension
    from contingency_dsl.annotations.temporal.extension import TemporalExtension
    from contingency_dsl.extensions import ExtensionRegistry

    registry = ExtensionRegistry.build(
        ApparatusExtension(),
        MeasurementExtension(),
        StimulusExtension(),
        SubjectsExtension(),
        TemporalExtension(),
    )
    return from_dsl(parse(source, extensions=registry))


def _send(port: Port, command: dict[str, Any]) -> None:
    port.write((json.dumps(command) + "\n").encode())
    port.flush()


def _wait(clock: Clock, seconds: float) -> None:
    advance = getattr(clock, "advance", None)
    if callable(advance):
        advance(seconds)
    else:
        time.sleep(seconds)


def _read_line(port: Port) -> str:
    raw = port.readline()
    return raw.decode(errors="replace") if isinstance(raw, bytes) else str(raw)


def _fetch_report(port: Port, timeout_s: float) -> dict[str, Any] | None:
    """Stop the device and read lines until its report arrives or time runs out."""
    _send(port, {"cmd": "stop"})
    _send(port, {"cmd": "report"})
    deadline = time.monotonic() + timeout_s
    while time.monotonic() < deadline:
        line = _read_line(port).strip()
        if not line:
            time.sleep(0.001)
            continue
        try:
            data = json.loads(line)
        except json.JSONDecodeError:
            continue
        if isinstance(data, dict) and data.get("kind") == "report":
            return data
    return None


def run_crf(
    open_port: Callable[[], Port],
    *,
    dsl: str = "CRF",
    reinforcers: int = 200,
    reinforcer_duration: float = DEFAULT_REINFORCER_S,
    clock: Clock | None = None,
    okl_path: Path | None = None,
    poll_interval: float = 0.001,
    max_duration: float = DEFAULT_MAX_DURATION_S,
    report_timeout: float = DEFAULT_REPORT_TIMEOUT_S,
    realtime: bool = False,
    sync_pulses: SyncPulses | None = None,
) -> HilRun:
    """Run a session on the device behind ``open_port`` until ``reinforcers``.

    ``open_port`` is called twice: once for the session (``drive`` closes it)
    and once to stop the device and fetch its report. ``realtime`` runs
    ``drive`` on a time-constraint thread with period ``poll_interval``.
    With ``sync_pulses`` the device sends sync pulses during the session.
    ``log_error`` of the result is not ``None`` when ``okl_path`` lacks lines.
    """
    from experiment_core import ReinforcementCountExit
    from experiment_io import drive
    from experiment_io.device import configure_sync_pulses
    from experiment_io.hw.backends.serial import SerialOperandum, SerialReinforcer
    from experiment_io.hw.protocols import ResponseSample
    from session_runner import SessionConfig, SessionRunner, tee

    from contingency_bench.hil_log import hil_log, sync_pulse_codebook, sync_pulse_metadata

    if reinforcers < 1:
        raise ValueError("reinforcers must be >= 1")
    clock = clock or _default_clock()
    schedule = _build_schedule(dsl)
    metadata = {
        "dsl": dsl,
        "backend": "serial",
        "decision": "host",
        "reinforcer_duration_s": reinforcer_duration,
        **sync_pulse_metadata(sync_pulses),
    }

    with hil_log(okl_path) as log:
        sinks = []
        if log.sink is not None:
            from contingency_bench.hil_device import check_decision_clock

            check_decision_clock("host", "monotonic")
            log.sink.write_header(
                session_name="hil-crf",
                clock_type=_clock_type(clock),
                session_start=clock(),
                metadata=metadata,
                codebook=sync_pulse_codebook(sync_pulses),
            )
            sinks.append(log.sink)
        runner = SessionRunner(
            SessionConfig(
                name="hil-crf",
                schedule=schedule,
                exit_condition=ReinforcementCountExit(count=reinforcers),
                metadata=metadata,
            ),
            sink=tee(*sinks),
            clock=clock,
        )

        port = open_port()
        _send(port, {"cmd": "stop"})
        # The firmware keeps the protocol a contingency-hil-serial run switched it to.
        _send(port, {"cmd": "proto", "p": "json"})
        _wait(clock, _SETTLE_S)
        reset = getattr(port, "reset_input_buffer", None)
        if callable(reset):
            reset()
        if sync_pulses is not None:
            configure_sync_pulses(port, sync_pulses, clock=clock)

        lags_ms: list[float] = []

        def record(sample: ResponseSample, session_time: float) -> None:
            lags_ms.append(round((session_time - sample.timestamp) * 1e3, 3))

        def record_sync_pulse(pulse: SyncPulse) -> None:
            log.write_sync_pulse(pulse, clock())

        t0 = clock()
        runner.start(start_time=t0)
        _send(port, {"cmd": "sync", "t": t0})

        def run_drive() -> None:
            drive(
                runner,
                operanda=[SerialOperandum(port, 0, on_sync_pulse=record_sync_pulse)],
                reinforcers=[SerialReinforcer(port, 0)],
                clock=clock,
                reinforcer_duration=reinforcer_duration,
                max_steps=2**62,
                max_duration=max_duration,
                poll_interval=poll_interval,
                on_response=record,
            )

        realtime_result: dict[str, Any] | None = None
        if realtime:
            with _time_constraint(poll_interval) as result:
                realtime_result = asdict(result)
                run_drive()
        else:
            run_drive()
        elapsed = clock() - t0

        report_port = open_port()
        try:
            device = _fetch_report(report_port, report_timeout)
        finally:
            report_port.close()

    return HilRun(
        dsl=dsl,
        target_reinforcers=reinforcers,
        reinforcer_duration_s=reinforcer_duration,
        finished=runner.is_finished,
        n_reinforcers=runner.reinforcement_count,
        n_responses=len(lags_ms),
        elapsed_s=round(elapsed, 3),
        host_minus_device_ms=lags_ms,
        device=device,
        realtime=realtime_result,
        log_error=log.error,
    )


def _decision_help() -> str:
    """Help of ``--decision``, with the schedules read from the device's own table."""
    try:
        from contingency_bench.hil_device import SEEDED_ON_DEVICE, SUPPORTED_ON_DEVICE
    except ImportError:  # --help works without the hil extra
        schedules = "install the hil extra to see the schedules the device decides"
    else:
        schedules = (
            f"{', '.join(SUPPORTED_ON_DEVICE)}; of these, {', '.join(SEEDED_ON_DEVICE)} "
            "need a seed in the DSL"
        )
    return (
        "Where the contingency is decided: on the host (default) or on the device "
        f"({schedules}). With device, any other schedule stops before the session with "
        "exit code 2. device cannot be combined with --realtime."
    )


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="operantkit-bench-hil-crf",
        description="Run an OperantKit session against the Teensy fake chamber over serial.",
    )
    parser.add_argument("--port", required=True, help="Serial port, e.g. /dev/cu.usbmodem…")
    parser.add_argument(
        "--baud", type=int, default=DEFAULT_BAUD, help="Serial baud rate (default: %(default)s)."
    )
    parser.add_argument("--dsl", default="CRF", help="contingency-dsl expression.")
    parser.add_argument("--reinforcers", type=int, default=200, help="Stop after this many.")
    parser.add_argument(
        "--duration",
        type=float,
        default=DEFAULT_REINFORCER_S,
        help="Reinforcer duration in seconds sent to the device (default: %(default)s).",
    )
    parser.add_argument("--okl", type=Path, help="Write the session's OKL log here.")
    parser.add_argument("--summary", type=Path, help="Write the summary JSON here.")
    parser.add_argument(
        "--max-duration",
        type=float,
        default=DEFAULT_MAX_DURATION_S,
        help="Stop the session after this many seconds even if --reinforcers is not reached; "
        "the run then exits with code 1 (default: %(default)s).",
    )
    parser.add_argument(
        "--report-timeout",
        type=float,
        default=DEFAULT_REPORT_TIMEOUT_S,
        help="Wait this many seconds for the device's report after the session; "
        "without a report the run exits with code 1 (default: %(default)s).",
    )
    parser.add_argument(
        "--realtime",
        action="store_true",
        help="Run the host loop on a macOS time-constraint thread (period = 1 ms poll interval).",
    )
    parser.add_argument(
        "--decision",
        choices=("host", "device"),
        default="host",
        help=_decision_help(),
    )
    parser.add_argument(
        "--sync-pulses",
        choices=("off", "random", "fixed"),
        default="off",
        help="Send sync pulses for other recording devices on pin 5 during the session, at "
        "random or fixed intervals, and record them in the OKL log (default: %(default)s).",
    )
    parser.add_argument(
        "--sync-interval",
        type=float,
        help="Seconds from one sync pulse to the next, on average if random (default: 5).",
    )
    parser.add_argument(
        "--sync-width", type=float, help="Seconds each sync pulse is on (default: 0.05)."
    )
    parser.add_argument(
        "--sync-seed",
        type=int,
        help="Seed of the random intervals (default: a new one for each run, kept in the log).",
    )
    return parser


def _sync_pulses(args: argparse.Namespace) -> SyncPulses | None:
    """The pulses the options ask for; raises ``ValueError`` if they cannot be sent."""
    if args.sync_pulses == "off":
        return None
    from experiment_io import SyncPulses

    given = {
        "interval": args.sync_interval,
        "width": args.sync_width,
        "seed": args.sync_seed,
    }
    return SyncPulses(
        mode=args.sync_pulses, **{k: v for k, v in given.items() if v is not None}
    )


def main(argv: Sequence[str] | None = None) -> int:
    """CLI: run the session, write the summary JSON; exit 1 if it did not finish."""
    parser = _build_parser()
    args = parser.parse_args(argv)
    settings = (args.sync_interval, args.sync_width, args.sync_seed)
    if args.sync_pulses == "off" and any(value is not None for value in settings):
        parser.error(
            "--sync-interval, --sync-width and --sync-seed need --sync-pulses random or fixed"
        )

    if args.decision == "device":
        return _main_device(args)

    try:
        run = run_crf(
            lambda: _open_serial(args.port, args.baud),
            dsl=args.dsl,
            reinforcers=args.reinforcers,
            reinforcer_duration=args.duration,
            clock=_default_clock(),
            okl_path=args.okl,
            max_duration=args.max_duration,
            report_timeout=args.report_timeout,
            realtime=args.realtime,
            sync_pulses=_sync_pulses(args),
        )
    except (OSError, ValueError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2

    summary = asdict(run)
    if args.summary is not None:
        args.summary.write_text(json.dumps(summary) + "\n")
    device_n = run.device.get("n") if run.device else None
    print(
        f"finished={run.finished} reinforcers={run.n_reinforcers}/{run.target_reinforcers} "
        f"responses={run.n_responses} elapsed={run.elapsed_s} s device_report_n={device_n}"
    )
    if not run.finished:
        print("warning: the session did not reach the reinforcer count", file=sys.stderr)
    if run.realtime is not None and not run.realtime["applied"]:
        print(f"warning: --realtime not applied: {run.realtime['reason']}", file=sys.stderr)
    if run.device is None:
        print("warning: no report from the device", file=sys.stderr)
    return 0 if run.finished and run.device is not None and run.log_error is None else 1


def _main_device(args: argparse.Namespace) -> int:
    """``--decision device``: the Teensy decides; refuse unsupported schedules up front."""
    from contingency_bench.hil_device import run_device

    if args.realtime:
        print(
            "error: --realtime applies to the host loop; drop it with --decision device",
            file=sys.stderr,
        )
        return 2
    try:
        run = run_device(
            lambda: _open_serial(args.port, args.baud),
            dsl=args.dsl,
            reinforcers=args.reinforcers,
            reinforcer_duration=args.duration,
            clock=_default_clock(),
            okl_path=args.okl,
            max_duration=args.max_duration,
            report_timeout=args.report_timeout,
            sync_pulses=_sync_pulses(args),
        )
    except (OSError, ValueError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2

    summary = asdict(run)
    if args.summary is not None:
        args.summary.write_text(json.dumps(summary) + "\n")
    device_n = run.device.get("n") if run.device else None
    print(
        f"decision=device finished={run.finished} reinforcers={run.n_reinforcers}/"
        f"{run.target_reinforcers} responses={run.n_responses} elapsed={run.elapsed_s} s "
        f"seq_gaps={run.seq_gaps} device_report_n={device_n}"
    )
    if run.seq_gaps:
        print(f"warning: {run.seq_gaps} device events were lost (seq gaps)", file=sys.stderr)
    if run.first_error is not None:
        print(
            f"warning: the device sent {run.n_errors} errors during the session; the first: "
            f"{run.first_error['code']}: {run.first_error['msg']}",
            file=sys.stderr,
        )
    if run.device is None:
        print("warning: no report from the device", file=sys.stderr)
    return 0 if run.finished and run.device is not None and run.log_error is None else 1


if __name__ == "__main__":
    sys.exit(main())
