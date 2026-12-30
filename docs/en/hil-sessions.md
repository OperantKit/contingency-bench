# Running a session against the board

:jp: [日本語版](../ja/hil-sessions.md)

## Host-side run

`contingency-bench-hil-crf` runs an OperantKit session against the board. By default the host decides which responses are reinforced: the DSL expression is bridged to a contingency-py schedule, a session-runner `SessionRunner` writes the OKL log, and experiment-io `drive` reads responses and sends reinforcer commands over the serial port with the host's monotonic clock. With `--decision device` the Teensy decides instead ([below](#decisions-on-the-device)). Both need the `hil` extra (pyserial and the OperantKit packages).

Install contingency-bench from GitHub with the extra; pip takes pyserial and the OperantKit packages from PyPI:

```bash
pip install "contingency-bench[hil] @ git+https://github.com/OperantKit/contingency-bench"
pip check
```

`pip check` prints `No broken requirements found.` Then run a session:

```bash
contingency-bench-hil-crf --port /dev/cu.usbmodemXXXX --dsl CRF --reinforcers 200 \
    --duration 0.05 --okl run.okl --summary host.json
```

| Option | Meaning |
|---|---|
| `--port` | Serial port of the board (required) |
| `--baud` | Baud rate (default 115200) |
| `--dsl` | contingency-dsl expression (default `CRF`) |
| `--decision` | Where the contingency is decided: `host` (default) or `device` ([below](#decisions-on-the-device)) |
| `--reinforcers` | End the session after this many reinforcers (default 200) |
| `--duration` | Reinforcer duration in seconds (default 0.05), sent in each reinforcer command, or once in `load` with `--decision device` |
| `--okl` / `--summary` | Write the OKL log / the summary JSON |
| `--max-duration` | Give up after this many seconds (default 600) |
| `--report-timeout` | Wait this many seconds for the device's `report` after the session (default 5) |
| `--realtime` | Run the host loop on a macOS time-constraint thread (experiment-io `time_constraint`, period = the 1 ms poll interval); the summary's `realtime` says whether it was applied. Not with `--decision device` |
| `--sync-pulses` | `off` (default), `random` or `fixed`: send [sync pulses](#sync-pulses) during the session |
| `--sync-interval` | Seconds from one sync pulse to the next, on average with `random` (default 5) |
| `--sync-width` | Seconds each sync pulse is on (default 0.05) |
| `--sync-seed` | Seed of the random intervals (default: a new one for each run, kept in the OKL header) |

With `--decision host`, the device is stopped before the session, switched back to the JSON lines (a Rust run leaves it in `proto rs`) and the input buffer cleared; `sync` then starts the simulated subject. Session time is the host clock: each response is stamped when `drive` hands it to the session, and the device's own time is kept as a record. After the session the device is stopped again and its `report` fetched; `drive` closes the port, so it is opened once more for that. The summary JSON holds `finished`, `n_reinforcers`, `n_responses`, `elapsed_s`, `host_minus_device_ms` (receipt time minus the device's `ts` for each response; the two clocks are only joined by `sync`, so this is the transmission delay plus a fixed offset) and the device report under `"device"`, which `contingency-bench-hil-latency --device-report` reads. The command exits with 1 if the session did not reach the reinforcer count, the device did not report, or part of the OKL log could not be written, and with 2 on an error such as a port that cannot be opened. The same run is available as `run_crf` in `contingency_bench.hil_crf`.

With either decision, another thread writes the OKL log, so the time a busy disk takes is not part of the measured latencies. If the log cannot be written, standard error says so at once, the session goes on, and the lines are kept in memory and written as soon as that is possible. At the end the command tries for 5 more seconds; if lines are still missing, `log_error` in the summary says how many (`null` when the log is complete), and the measurement itself is kept. If the process is killed, the lines that were not written yet are lost.

The same CRF session can be run from Rust with the `contingency-hil-serial` binary of contingency-rs (`cargo run --release --features serial --bin contingency-hil-serial -- --port /dev/cu.usbmodemXXXX --reinforcers 200 --duration 0.05 --summary host.json`). It switches the board with `proto rs`, runs a contingency-rs CRF through its serial backend, and writes a summary with the same keys; `host_minus_device_ms` is empty there.

### Decisions on the device

With `--decision device` the schedule is sent to the board in a `load` command, and the firmware, which links contingency-rs, decides each response itself and turns the feeder on. The host only records what the device reports. Nothing switches between the two on its own.

| | `--decision host` | `--decision device` |
|---|---|---|
| Who decides | contingency-py on the host; a reinforcer command goes to the board over USB | contingency-rs on the Teensy |
| Times in the OKL log | The host's monotonic clock (header `clock_type = "monotonic"`, or `"perf_counter"` where the former is coarser than 1 ms) | The device's clock (`clock_type = "device"`); `session_start` is the time of the device's `started` |
| `decision` in the OKL header | `"host"` | `"device"`, with the firmware's name in `device_firmware` |
| Schedules | What contingency-py builds from the DSL expression | CRF, EXT, FR, VR, RR, FI, VI, RI, FT, VT, RT |
| `lat_us` in the device report | From a response to the arrival of the reinforcer command | From a response to the feeder turning on, inside the Teensy. On FT, VT and RT a reinforcer does not depend on a response, so this is not a latency there |

VR, RR, VI, RI, VT and RT draw random numbers and need a seed in the expression, because the device has no entropy source; write it as `@algorithm("fleshler-hoffman", seed=7)` on the line before the schedule, as in [Host vs device decisions](#host-vs-device-decisions). A schedule outside the list, a random one without a seed, and `--realtime` together with `--decision device` stop the command with exit code 2 before the port is opened. A schedule that the firmware itself refuses, or a device that does not answer `load` or `start`, also ends with exit code 2. In none of these cases is an OKL log created.

The summary JSON has the same keys as a host run except `realtime`, and adds `decision` (`"device"`), `firmware`, `session_start` (device clock), `seq_gaps`, the number of device lines that did not arrive, `n_errors`, the number of `error` lines the device sent during the session, and `first_error`, the `code` and `msg` of the first one (`null` when there was none); a warning on standard error repeats `seq_gaps` and the errors when there are any, without changing the exit code. An `error` in answer to `start` ends the run with exit code 2 and its `code` and `msg` on standard error. `host_minus_device_ms` has another origin here: for each response, the host time since it sent `start`, minus the device time since `started`. The other exit codes are the same. The same run is available as `run_device` in `contingency_bench.hil_device`.

## Sync pulses

To align a session with devices that record on their own clocks (electrophysiology, photometry, cameras), the board can put one line of pulses on pin 5 that goes to all of them. They are off by default; `--sync-pulses random` turns them on, with either `--decision`:

```bash
contingency-bench-hil-crf --port /dev/cu.usbmodemXXXX --dsl CRF --reinforcers 200 \
    --okl run.okl --sync-pulses random
```

Random intervals tell which pulse is which even when a device missed some or started late; `fixed` is for a device that needs a regular signal. The board decides when to send each pulse. The OKL log then declares the type `sync_pulse` and has one line per pulse with its `id` and its onset on the board's clock (`device_time`); the settings are in the header (`sync_pulse_mode`, `sync_pulse_interval_s`, `sync_pulse_width_s`, `sync_pulse_seed`). Match the pulse times of the other device with `device_time`. With `--decision host` the line's own `timestamp` is when it reached the host.

The output is 3.3 V. Check that the input of each device accepts that. The delay from the time in the log to the edge on the pin, and the jitter of the intervals, have not been measured on the board. If the firmware on the board does not know the command, the run stops with exit code 2.

## Host vs device decisions

`contingency-bench-hil-diff` compares two OKL logs of the same expression, one run with `contingency-bench-hil-crf --decision host` and one with `--decision device`. The simulated subject responds on a fixed period but not while the feeder is on, so both runs see the same response sequence as long as no feeder operation overlaps a scheduled response. The command checks response by response whether the host (contingency-py) and the device (contingency-rs) reinforced the same responses.

```bash
contingency-bench-hil-crf --port /dev/cu.usbmodemXXXX --decision host \
    --dsl '@algorithm("fleshler-hoffman", seed=7)
VI 30s' --reinforcers 10 --okl host.okl --summary host.json
contingency-bench-hil-crf --port /dev/cu.usbmodemXXXX --decision device \
    --dsl '@algorithm("fleshler-hoffman", seed=7)
VI 30s' --reinforcers 10 --okl device.okl --summary device.json
contingency-bench-hil-diff host.okl device.okl --host-summary host.json
```

| Row | Meaning |
|---|---|
| A responses / response time diff | Response counts, and for each response `id` the difference of its time from the session origin (ms). The first response whose difference exceeds `--threshold-ms` (default 1) or that exists in only one log is shown as the divergence |
| B decision agreement | Responses before the divergence on which both logs agree (reinforced or not), and the response ids where they differ |
| C reinforcers | Number of `reinforcer_start` rows |
| D reinforcer time diff | For responses both logs reinforced, host − device reinforcer time from the origin (ms): count, minimum, median, p95, maximum |
| E response to reinforcer | Device: from the OKL. Host: the device's `lat_us` from `--host-summary`; the host log stamps the response and the reinforcer with the same time, so it cannot be read from the log |
| F reinforcer duration | `reinforcer_end − reinforcer_start` (ms) |

The two logs have different clocks and origins. The host log's origin is its `state_change IDLE RUNNING` row (the time sent with `sync`), and a response's time is its `device_time`; the device log's origin is the header's `session_start`. A response is counted as reinforced when a `reinforcer_start` row follows it before the next response. Once the response sequences diverge, later decisions are no longer decisions on the same input, so B and D use only the responses before the divergence. On FT, VT and RT the feeder can operate at any moment, so the host's delay of a few milliseconds can move the response that follows, and the command then exits with 1 although the decisions before that point agree. Reinforcers are attached to the preceding response, so two reinforcers with no response between them count once in B. D includes the transmission to the host and the difference of the two clocks; it is not a measurement at the feeder pin. p95 is a recorded value, not interpolated.

`--device-summary` replaces the device's E with its `lat_us`; `--json` prints the result as JSON. The command exits with 1 when A, B or C differ, and with 2 when the first log is not `decision = "host"`, the second is not `decision = "device"`, or their `dsl` differs. The same comparison is available as `load_okl` and `compare` in `contingency_bench.hil_diff`.

## Limitations

- **One operandum and one feeder,** as the fake chamber has. Concurrent schedules are not wired to it.
- **`--realtime` is macOS only and is not guaranteed.** The time-constraint thread needs no administrator rights, but the kernel puts a thread that runs past its computation time back on the standard policy. Elsewhere it does nothing and the run goes on.
