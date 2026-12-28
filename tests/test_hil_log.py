"""The hardware runs when the disk stalls or takes no more lines of the OKL log.

These runs are on the real clock: what is tested is that the time a write to
the log takes is not part of the latencies the run measures.
"""

from __future__ import annotations

import errno
import json
import time
from pathlib import Path

import pytest

pytest.importorskip("experiment_io")
pytest.importorskip("serial")

from session_recorder import read_log  # noqa: E402

from contingency_bench import hil_crf, hil_log  # noqa: E402
from contingency_bench.hil_device import run_device  # noqa: E402

from .test_hil_crf import _FakeChamberPort  # noqa: E402
from .test_hil_device import _FakeDevicePort  # noqa: E402

STALL_S = 0.5
LATE_MS = 100.0  # far above the simulated transmission, far below the stall


class Disk:
    def __init__(self) -> None:
        self.stall = 0.0
        self.full = False


@pytest.fixture
def disk(monkeypatch: pytest.MonkeyPatch) -> Disk:
    """Opening the log to append to it takes ``stall`` seconds, or fails."""
    disk, real_open = Disk(), Path.open

    def open_(self: Path, mode: str = "r", *args: object, **kwargs: object):
        if self.name == "x.okl" and "a" in mode and self.exists():
            time.sleep(disk.stall)
            if disk.full:
                raise OSError(errno.ENOSPC, "No space left on device")
        return real_open(self, mode, *args, **kwargs)

    monkeypatch.setattr(Path, "open", open_)
    return disk


def _kinds(path: Path) -> list[str]:
    lines = path.read_text().splitlines()
    return [line.split("\t")[1] for line in lines if not line.startswith("#")]


def _main(monkeypatch: pytest.MonkeyPatch, port: object, tmp_path: Path, *extra: str) -> int:
    monkeypatch.setattr(hil_crf, "_open_serial", lambda path, baud: port)
    return hil_crf.main(
        ["--port", "/dev/fake", "--reinforcers", "3", "--okl", str(tmp_path / "x.okl"),
         "--summary", str(tmp_path / "x.json"), "--max-duration", "20", *extra]
    )  # fmt: skip


def test_host_decision_a_slow_disk_is_not_in_the_latencies(tmp_path: Path, disk: Disk):
    disk.stall = STALL_S
    port = _FakeChamberPort(time.monotonic)  # type: ignore[arg-type]

    run = hil_crf.run_crf(lambda: port, reinforcers=3, okl_path=tmp_path / "x.okl", max_duration=20)

    assert run.finished
    assert max(run.host_minus_device_ms) < LATE_MS
    assert run.device is not None
    assert max(run.device["lat_us"]) / 1e3 < LATE_MS
    assert run.log_error is None
    kinds = _kinds(tmp_path / "x.okl")
    assert [kinds.count(k) for k in ("response", "reinforcer_start", "reinforcer_end")] == [3] * 3


def test_device_decision_a_slow_disk_is_not_in_the_receipt_times(tmp_path: Path, disk: Disk):
    disk.stall = STALL_S
    port = _FakeDevicePort(time.monotonic)  # type: ignore[arg-type]

    run = run_device(lambda: port, reinforcers=3, okl_path=tmp_path / "x.okl", max_duration=20)

    assert run.finished
    lags = run.host_minus_device_ms  # the clocks have different origins
    assert max(lags) - min(lags) < LATE_MS
    assert run.log_error is None
    kinds = _kinds(tmp_path / "x.okl")
    assert [kinds.count(k) for k in ("response", "reinforcer_start", "reinforcer_end")] == [3] * 3


@pytest.mark.parametrize("decision", ["host", "device"])
def test_a_full_disk_keeps_the_measurement_and_exits_1(
    tmp_path: Path, disk: Disk, monkeypatch: pytest.MonkeyPatch, capsys, decision: str
):
    monkeypatch.setattr(hil_log, "RETRY_INTERVAL_S", 0.05)
    monkeypatch.setattr(hil_log, "GIVE_UP_AFTER_S", 0.2)
    port = {"host": _FakeChamberPort, "device": _FakeDevicePort}[decision](time.monotonic)

    write_header = hil_log.BackgroundOklSink.write_header

    def then_fill(self: object, **kwargs: object) -> None:
        write_header(self, **kwargs)  # type: ignore[arg-type]
        disk.full = True

    monkeypatch.setattr(hil_log.BackgroundOklSink, "write_header", then_fill)

    code = _main(monkeypatch, port, tmp_path, "--decision", decision)

    assert code == 1
    summary = json.loads((tmp_path / "x.json").read_text())
    assert summary["finished"] is True
    assert summary["n_reinforcers"] == 3
    assert summary["device"] is not None
    assert "not written" in summary["log_error"]
    err = capsys.readouterr().err
    assert "the log cannot be written" in err
    assert "the log is not complete" in err


def test_lines_kept_while_the_disk_was_full_are_written_later(
    tmp_path: Path, disk: Disk, monkeypatch: pytest.MonkeyPatch, capsys
):
    monkeypatch.setattr(hil_log, "RETRY_INTERVAL_S", 0.05)
    port = _FakeChamberPort(time.monotonic)  # type: ignore[arg-type]
    real_write = port.write

    def write(data: bytes) -> int:
        command = json.loads(data)["cmd"]
        if command == "sync":
            disk.full = True
        elif command == "report":  # after the last event
            disk.full = False
        return real_write(data)

    port.write = write  # type: ignore[method-assign]

    code = _main(monkeypatch, port, tmp_path)

    assert code == 0
    assert json.loads((tmp_path / "x.json").read_text())["log_error"] is None
    assert len(read_log(tmp_path / "x.okl", on_unknown="error").events) > 0
    assert _kinds(tmp_path / "x.okl").count("reinforcer_end") == 3
    assert "the log is written again" in capsys.readouterr().err


def test_an_error_during_the_session_leaves_every_line_in_the_log(tmp_path: Path, disk: Disk):
    disk.stall = 0.1
    port = _FakeChamberPort(time.monotonic)  # type: ignore[arg-type]
    real_write = port.write
    sent: list[bytes] = []

    def write(data: bytes) -> int:
        if json.loads(data)["cmd"] == "reinforcer":
            sent.append(data)
            if len(sent) == 2:
                raise KeyboardInterrupt
        return real_write(data)

    port.write = write  # type: ignore[method-assign]

    with pytest.raises(KeyboardInterrupt):
        hil_crf.run_crf(lambda: port, reinforcers=5, okl_path=tmp_path / "x.okl", max_duration=20)

    assert _kinds(tmp_path / "x.okl").count("response") == 2


def test_a_log_that_cannot_be_created_stops_the_run_before_the_session(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys
):
    port = _FakeChamberPort(time.monotonic)  # type: ignore[arg-type]
    monkeypatch.setattr(hil_crf, "_open_serial", lambda path, baud: port)
    (tmp_path / "file").touch()
    okl = tmp_path / "file" / "x.okl"  # its parent is not a directory

    code = hil_crf.main(["--port", "/dev/fake", "--reinforcers", "1", "--okl", str(okl)])

    assert code == 2
    assert port.commands == []
    assert "error:" in capsys.readouterr().err
