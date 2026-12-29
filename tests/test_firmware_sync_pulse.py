"""Sync pulses of the firmware (``sync_pulse``), on the host build with its virtual clock."""

from __future__ import annotations

import json
import signal
import subprocess
import time
from pathlib import Path
from typing import Any

import pytest

pytest.importorskip("experiment_io")

from experiment_io import SyncPulses  # noqa: E402

_PIN = 5
_STEP_US = 100
_LOAD = {"cmd": "load", "schedule": {"type": "FR", "params": {"n": 3}}}
_START = {"cmd": "start"}


def _run(
    firmware: Path, *commands: dict[str, Any] | str, seconds: float = 20.0
) -> tuple[list[dict[str, Any]], list[dict[str, int]]]:
    """The lines the firmware sends and its pin changes."""
    text = "".join((c if isinstance(c, str) else json.dumps(c)) + "\n" for c in commands)
    loops = round(seconds * 1e6 / _STEP_US)
    done = subprocess.run(
        [str(firmware), "--virtual-clock", "--loops-after-eof", str(loops), "--pins"],
        input=text,
        capture_output=True,
        text=True,
        timeout=120,
        check=True,
    )
    lines = [json.loads(x) for x in done.stdout.splitlines() if x.startswith("{")]
    return lines, [json.loads(x) for x in done.stderr.splitlines()]


def _onsets_us(pulses: SyncPulses, until_us: int) -> list[int]:
    onsets: list[int] = []
    total = 0
    for interval in pulses.intervals_us():
        total += interval
        if total > until_us:
            return onsets
        onsets.append(total)
    raise AssertionError("intervals_us ended")


def _of_kind(lines: list[dict[str, Any]], kind: str) -> list[dict[str, Any]]:
    return [x for x in lines if x.get("kind") == kind]


@pytest.mark.parametrize(
    "pulses",
    [
        SyncPulses(seed=7, interval=1.0),
        SyncPulses(seed=2**32 - 1, interval=0.5, width=0.02),
        SyncPulses(mode="fixed", interval=0.2503, width=0.001),
        SyncPulses(mode="fixed", interval=0.02003, width=0.01),  # as short as it may be
    ],
)
@pytest.mark.parametrize("decision", ["device", "host"])
def test_pulses_come_at_the_times_the_settings_give(
    host_firmware: Path, pulses: SyncPulses, decision: str
) -> None:
    origin = 0.0 if decision == "device" else 1000.0
    begin = [_LOAD, pulses.command(), _START]
    if decision == "host":
        begin = [pulses.command(), {"cmd": "sync", "t": origin}]
    lines, pins = _run(host_firmware, *begin)

    (answer,) = _of_kind(lines, "sync_pulse_set")
    assert answer["pin"] == _PIN
    assert {k: answer[k] for k in pulses.command() if k != "cmd"} == {
        k: v for k, v in pulses.command().items() if k != "cmd"
    }
    expected = _onsets_us(pulses, 20_000_000 - 10 * _STEP_US)
    sent = _of_kind(lines, "sync_pulse")[: len(expected)]
    assert len(sent) == len(expected) > 10
    assert [x["id"] for x in sent] == list(range(1, len(sent) + 1))
    # Seen at the first loop() after its time, and the delays do not add up.
    for line, onset in zip(sent, expected, strict=True):
        assert 0 <= (line["ts"] - origin) * 1e6 - onset + 0.5 <= _STEP_US + 1

    edges = [p for p in pins if p["pin"] == _PIN][1:]  # the first one is setup()
    assert [e["value"] for e in edges] == [i % 2 ^ 1 for i in range(len(edges))]
    rises, falls = edges[0::2], edges[1::2]
    for line, rise in zip(sent, rises, strict=False):
        assert round((line["ts"] - origin) * 1e6) == rise["us"]
    for rise, fall in zip(rises, falls, strict=False):
        assert 0 <= fall["us"] - rise["us"] - round(pulses.width * 1e6) <= _STEP_US

    numbers = [x["seq"] for x in lines if "seq" in x]
    assert numbers == list(range(len(numbers)))


@pytest.mark.parametrize("begin", [[_LOAD, _START], [{"cmd": "sync", "t": 0.0}]])
def test_pulses_are_off_by_default_and_change_nothing_else(
    host_firmware: Path, begin: list[dict[str, Any]]
) -> None:
    off, off_pins = _run(host_firmware, *begin)
    on, on_pins = _run(host_firmware, *begin[:-1], SyncPulses(seed=1).command(), begin[-1])

    assert not [x for x in off if "sync_pulse" in x.get("kind", "")]
    assert [p["value"] for p in off_pins if p["pin"] == _PIN] == [0]  # LOW from setup()
    assert _of_kind(on, "sync_pulse")

    def rest(lines: list[dict[str, Any]]) -> list[dict[str, Any]]:
        kept = [x for x in lines if "sync_pulse" not in x["kind"]]
        return [{k: v for k, v in x.items() if k != "seq"} for x in kept]

    assert rest(on) == rest(off)
    others = [[p for p in pins if p["pin"] != _PIN] for pins in (on_pins, off_pins)]
    assert others[0] == others[1]


def test_the_settings_hold_for_one_session(host_firmware: Path) -> None:
    pulses = SyncPulses(mode="fixed", interval=0.5)
    for stop_and_go in (
        [_LOAD, pulses.command(), _START, {"cmd": "stop"}, _LOAD, _START],
        [pulses.command(), {"cmd": "sync", "t": 0.0}, {"cmd": "stop"}, {"cmd": "sync", "t": 0.0}],
        [pulses.command(), {"cmd": "stop"}, {"cmd": "sync", "t": 0.0}],
    ):
        lines, pins = _run(host_firmware, *stop_and_go, seconds=3.0)
        assert _of_kind(lines, "response")
        assert not _of_kind(lines, "sync_pulse")
        assert not [p for p in pins if p["pin"] == _PIN and p["value"]]


def test_pulses_end_with_the_session_and_the_last_one_is_whole(host_firmware: Path) -> None:
    # The first reinforcer ends the session at 0.3 s + 0.05 s, inside the pulse at 0.32 s.
    crf = {"type": "CRF", "params": {}}
    load = {"cmd": "load", "schedule": crf, "stop_after": {"reinforcers": 1}}
    pulses = SyncPulses(mode="fixed", interval=0.32, width=0.1)
    lines, pins = _run(host_firmware, load, pulses.command(), _START, seconds=3.0)
    assert [x["kind"] for x in lines][-1] == "stopped"
    assert len(_of_kind(lines, "sync_pulse")) == 1
    _, rise, fall = (p for p in pins if p["pin"] == _PIN)
    assert (rise["value"], fall["value"]) == (1, 0)
    assert fall["us"] - rise["us"] == 100_000


@pytest.mark.parametrize(
    ("change", "code"),
    [
        ({"mode": "sometimes"}, "bad_params"),
        ({"mode": None}, "bad_params"),
        ({"interval": None}, "bad_params"),
        ({"interval": 0.9}, "bad_params"),
        ({"interval": 1000.5}, "bad_params"),
        ({"width": 0.0005}, "bad_params"),
        ({"width": None}, "bad_params"),
        ({"seed": None}, "missing_seed"),
        ({"seed": 2**32}, "bad_params"),
        ({"seed": -1}, "bad_params"),
    ],
)
def test_bad_settings_are_refused_and_send_nothing(
    host_firmware: Path, change: dict[str, Any], code: str
) -> None:
    command = {**SyncPulses(seed=7).command(), **change}
    command = {k: v for k, v in command.items() if v is not None}
    lines, _ = _run(host_firmware, command, {"cmd": "sync", "t": 0.0}, seconds=15.0)
    assert [x["code"] for x in _of_kind(lines, "error")] == [code]
    assert not [x for x in lines if "sync_pulse" in x["kind"]]


def test_the_settings_are_refused_during_a_session_and_in_the_rs_format(
    host_firmware: Path,
) -> None:
    command = SyncPulses(seed=7, interval=1.0).command()
    rs = {"cmd": "proto", "p": "rs"}
    sync = {"cmd": "sync", "t": 0.0}
    for commands in ([_LOAD, _START, command], [sync, command], [rs, command, sync]):
        lines, _ = _run(host_firmware, *commands, seconds=5.0)
        assert [x["code"] for x in _of_kind(lines, "error")] == ["bad_state"]
        assert not _of_kind(lines, "sync_pulse")
    # Set before the switch to the format that has no line for a pulse.
    lines, pins = _run(host_firmware, command, rs, sync, seconds=5.0)
    assert not _of_kind(lines, "sync_pulse")
    assert not [p for p in pins if p["pin"] == _PIN and p["value"]]


def test_after_a_stall_the_pulses_stay_apart(host_firmware: Path) -> None:
    """A stall of many intervals is not made up for by pulses one right after the other."""
    if not hasattr(signal, "SIGSTOP"):
        pytest.skip("needs SIGSTOP")
    pulses = SyncPulses(mode="fixed", interval=0.05, width=0.01)
    firmware = subprocess.Popen([str(host_firmware)], stdin=subprocess.PIPE, stdout=subprocess.PIPE)
    assert firmware.stdin is not None
    for command in (pulses.command(), {"cmd": "sync", "t": 0.0}):
        firmware.stdin.write((json.dumps(command) + "\n").encode())
    firmware.stdin.flush()
    time.sleep(0.3)
    firmware.send_signal(signal.SIGSTOP)
    time.sleep(0.5)
    firmware.send_signal(signal.SIGCONT)
    time.sleep(0.3)
    out, _ = firmware.communicate(timeout=30)
    sent = _of_kind([json.loads(x) for x in out.splitlines()], "sync_pulse")
    gaps = [b["ts"] - a["ts"] for a, b in zip(sent, sent[1:], strict=False)]
    assert max(gaps) > 0.4
    assert min(gaps) >= 0.015 - 1e-5
