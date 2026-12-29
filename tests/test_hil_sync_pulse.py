"""Sync pulses in a run with ``contingency-bench-hil-crf``: from the options to the OKL log.

The runs go against the firmware built for the host, in real time.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

pytest.importorskip("experiment_io")
pytest.importorskip("serial")

from experiment_io import SyncPulses  # noqa: E402
from session_recorder import SessionLog, read_log  # noqa: E402

from contingency_bench import hil_crf  # noqa: E402


def _main(port: str, tmp_path: Path, *options: str) -> tuple[int, Path]:
    okl = tmp_path / "run.txt"
    args = ["--port", port, "--reinforcers", "8", "--max-duration", "30", "--okl", str(okl)]
    return hil_crf.main([*args, *options]), okl


def _pulses(log: SessionLog) -> list[Any]:
    return [r for r in log.raw_records if r.type == "sync_pulse"]


@pytest.mark.parametrize("decision", ["host", "device"])
@pytest.mark.parametrize("mode", ["random", "fixed"])
def test_the_pulses_are_in_the_log(
    host_firmware_port: str, tmp_path: Path, decision: str, mode: Any
) -> None:
    options = ["--decision", decision, "--sync-pulses", mode, "--sync-interval", "0.4"]
    options += ["--sync-width", "0.01"]
    if mode == "random":
        options += ["--sync-seed", "11"]
    code, okl = _main(host_firmware_port, tmp_path, *options)

    assert code == 0
    log = read_log(okl, on_unknown="error")
    meta = log.meta.metadata
    assert meta["sync_pulse_mode"] == mode
    assert (meta["sync_pulse_interval_s"], meta["sync_pulse_width_s"]) == (0.4, 0.01)
    assert meta.get("sync_pulse_seed") == (11 if mode == "random" else None)
    pulses = _pulses(log)
    assert len(pulses) >= 4
    assert [p.args["id"] for p in pulses] == list(range(1, len(pulses) + 1))
    times = [p.args["device_time"] for p in pulses]
    # The intervals are those of the settings, up to the delay of one loop().
    expected = SyncPulses(mode=mode, interval=0.4, width=0.01, seed=11).intervals_us()
    next(expected)
    for a, b, interval in zip(times, times[1:], expected, strict=False):
        assert b - a == pytest.approx(interval / 1e6, abs=0.03)
    if decision == "device":
        assert [p.timestamp for p in pulses] == times
    stamps = [r.timestamp for r in log.raw_records]
    assert stamps == sorted(stamps)


@pytest.mark.parametrize("decision", ["host", "device"])
def test_by_default_the_log_says_nothing_of_pulses(
    host_firmware_port: str, tmp_path: Path, decision: str
) -> None:
    code, okl = _main(host_firmware_port, tmp_path, "--decision", decision)
    assert code == 0
    assert "sync_pulse" not in okl.read_text(encoding="utf-8")


def test_settings_that_cannot_be_followed_stop_the_run(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr(hil_crf, "_open_serial", lambda *_: pytest.fail("the port was opened"))
    options = ("--sync-pulses", "fixed", "--sync-interval", "0.01")
    code, okl = _main("unused", tmp_path, *options)
    assert code == 2
    assert "two widths" in capsys.readouterr().err
    assert not okl.exists()


@pytest.mark.parametrize("option", ["--sync-interval", "--sync-width", "--sync-seed"])
def test_a_setting_without_pulses_is_an_error(option: str, tmp_path: Path) -> None:
    with pytest.raises(SystemExit) as exit_:
        _main("unused", tmp_path, option, "1")
    assert exit_.value.code == 2
