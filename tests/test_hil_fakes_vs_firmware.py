"""The hil tests of the fakes, unchanged, against the firmware built for the host.

The test functions are imported from ``test_hil_crf`` and ``test_hil_device``
and run here as they are; only the names they look up are replaced: the fake
ports by a pyserial port onto the firmware (``host_firmware_port``), and the
manual clock by the host's monotonic one. A session therefore takes its real
time. Tests that never make a port are not repeated here.

Two tests that make a port are left out: ``test_device_runs_vi_30_with_a_seed``
(a session of more than two minutes) and
``test_a_load_error_from_the_device_also_stops_before_start`` (the test writes
the device's reply itself, so the firmware never sees the command). The tests
in ``_ASSERT_THE_FAKE`` assert what the fake is rather than what the host does
with it, and are expected to fail here.
"""

from __future__ import annotations

import json
import time
from collections.abc import Callable, Iterator
from typing import Any

import pytest

pytest.importorskip("experiment_io")
pytest.importorskip("serial")

from contingency_bench import hil_crf, hil_device  # noqa: E402

from . import test_hil_crf, test_hil_device  # noqa: E402
from .test_hil_crf import (  # noqa: E402, F401
    test_a_device_left_in_the_rs_protocol_is_switched_back_before_the_session,
    test_a_ratio_schedule_from_the_dsl_counts_responses,
    test_a_silent_device_ends_at_max_duration_without_finishing,
    test_crf_run_reaches_the_reinforcer_count_and_fetches_the_device_report,
    test_realtime_is_off_by_default,
    test_realtime_wraps_drive_with_a_time_constraint_of_the_poll_interval,
    test_the_cli_exits_1_when_the_session_does_not_finish,
    test_the_cli_realtime_flag_records_whether_it_was_applied,
    test_the_cli_writes_the_summary_json_that_the_latency_analysis_reads,
    test_the_device_is_stopped_before_the_report_and_the_port_is_reopened,
)
from .test_hil_device import (  # noqa: E402, F401
    test_cli_reports_a_missing_spec_module_before_the_session,
    test_device_decision_refused_stops_before_the_session,
    test_device_decision_with_crf_writes_device_header_and_device_times,
    test_device_run_counts_fr_and_checks_seq,
    test_probe_matches_the_conformance_fixture,
    test_without_decision_the_host_decides_and_no_load_is_sent,
)

# The tests replace hil_crf._open_serial; this is the real one.
_open_serial = hil_crf._open_serial

# Longer than any session here (the longest is about 6 s).
_MAX_DURATION_S = 30.0

# Test -> why it does not hold against the firmware, and whether that is certain.
_ASSERT_THE_FAKE = {
    "test_crf_run_reaches_the_reinforcer_count_and_fetches_the_device_report": (
        "receipt minus device time is bounded by the delays the fake adds to its lines",
        False,
    ),
    "test_device_decision_with_crf_writes_device_header_and_device_times": (
        "expects the fake's firmware name and a device clock that starts at 500 s",
        True,
    ),
}


class _MonotonicClock:
    """The host's clock. It has no ``advance``, so the code under test sleeps."""

    def __call__(self) -> float:
        return time.monotonic()


class _FirmwarePort:
    """A pyserial port onto the firmware that records the commands, like the fakes do.

    The fakes can be used again after ``close``; this port opens the path again.
    """

    def __init__(self, path: str) -> None:
        self._path = path
        self._serial: Any = None
        self.commands: list[dict[str, object]] = []
        self.closed = 0

    def _open(self) -> Any:
        if self._serial is None:
            self._serial = _open_serial(self._path, 115200)
        return self._serial

    def readline(self) -> bytes:
        return self._open().readline()

    def write(self, data: bytes) -> int:
        self.commands.append(json.loads(data))
        return self._open().write(data)

    def flush(self) -> None:
        self._open().flush()

    def reset_input_buffer(self) -> None:
        self._open().reset_input_buffer()

    def close(self) -> None:
        self.closed += 1
        if self._serial is not None:
            self._serial.close()
            self._serial = None

    @property
    def proto_rs(self) -> bool:
        raise AttributeError("the firmware does not report its protocol")

    @proto_rs.setter
    def proto_rs(self, on: bool) -> None:
        """Left in this protocol before the test starts, as an earlier run would leave it."""
        self._open().write(b'{"cmd":"proto","p":"rs"}\n' if on else b'{"cmd":"proto","p":"json"}\n')


@pytest.fixture(autouse=True)
def _firmware_for_the_fakes(
    request: pytest.FixtureRequest, monkeypatch: pytest.MonkeyPatch, host_firmware_port: str
) -> Iterator[None]:
    expected = _ASSERT_THE_FAKE.get(request.node.originalname)
    if expected is not None:
        reason, strict = expected
        marker = pytest.mark.xfail(raises=AssertionError, reason=reason, strict=strict)
        request.node.add_marker(marker)

    ports: list[_FirmwarePort] = []

    def firmware_port(clock: Callable[[], float], *_: object) -> _FirmwarePort:
        ports.append(_FirmwarePort(host_firmware_port))
        return ports[-1]

    # A firmware that does not answer must not hold a test for the default ten minutes.
    for run in (hil_crf.run_crf, hil_device.run_device):
        monkeypatch.setitem(run.__kwdefaults__, "max_duration", _MAX_DURATION_S)
    monkeypatch.setattr(hil_crf, "DEFAULT_MAX_DURATION_S", _MAX_DURATION_S)
    for module in (test_hil_crf, test_hil_device):
        monkeypatch.setattr(module, "ManualClock", _MonotonicClock)
        monkeypatch.setattr(module, "_FakeChamberPort", firmware_port)
    monkeypatch.setattr(test_hil_device, "_FakeDevicePort", firmware_port)
    yield
    for port in ports:
        port.close()
