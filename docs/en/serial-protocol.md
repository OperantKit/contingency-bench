# Serial protocol

:jp: [日本語版](../ja/serial-protocol.md)

One JSON object per line, in both directions, over USB serial.

| Direction | Line | Meaning |
|---|---|---|
| device → host | `{"op":0,"ts":<s>,"kind":"response","seq":<n>}` | A response on operandum 0. `ts` is in seconds on the host clock given by the last `sync`; `seq` counts from 0 |
| host → device | `{"cmd": "reinforcer", "op": 0, "duration": <s>}` | Turn the feeder (pin 2) on for `duration` seconds (0.5 if missing) |
| host → device | `{"cmd":"sync","t":<s>}` | Start responding. `t` is the host's clock now; later `ts` values are `t` plus the Teensy's elapsed time. Clears the latency log |
| host → device | `{"cmd":"stop"}` | Stop responding |
| host → device | `{"cmd":"report"}` | Reply `{"kind":"report","n":<n>,"lat_us":[...]}`: for each reinforcer command, the microseconds from the response it followed to its arrival (up to 2000) |
| host → device | `{"cmd":"proto","p":"rs","duration":<s>}` | Switch the session lines to the format of the [contingency-rs](https://github.com/OperantKit/contingency-rs) serial backend (below); `D` lines turn the feeder on for `duration` seconds (0.05 until set). `{"cmd":"proto","p":"json"}` switches back |
| host → device | `{"cmd":"sync_pulse",...}` | Send sync pulses in the next session ([Lines of the sync pulses](#lines-of-the-sync-pulses)). Not related to `sync` |

After `proto rs`, a response is the line `R 0` and the device takes `D <channel> <magnitude>` as a reinforcer command (`sync`, `stop`, `report` and `proto` stay JSON). The report is measured the same way in both formats, so a Python host and a Rust host can be compared on the same board. The `R` line carries no device time.

The simulated subject does not respond while the feeder is on. The next response comes 300 ms after the previous one.

## Lines of a device decision

A session decided on the Teensy ([Decisions on the device](hil-sessions.md#decisions-on-the-device)) uses these commands in place of `sync` and `reinforcer`:

| Command | Arguments | Reply | Error codes |
|---|---|---|---|
| `{"cmd":"load",...}` | `"schedule":{"type":...,"params":{...}}` (required), e.g. `{"type":"VI","params":{"mean_interval":30,"seed":7}}`. `"reinforcer":{"op":0,"duration":<s>}`: how long the feeder is on (0.05 if missing); `op` is not read. `"stop_after":{"reinforcers":<n>,"seconds":<s>}`: end the session when the feeder goes off after the n-th reinforcer, or once `s` seconds have passed and the feeder is off; without a value there is no such limit | `{"kind":"loaded","schedule":{...},"firmware":<name>}`. `schedule` is the one received; `firmware` is `contingency-bench-teensy41-contingency-rs` | `unsupported_schedule`, `missing_seed`, `bad_params`, `bad_request`. After an error no schedule is loaded |
| `{"cmd":"probe","now":<s>,"event":...}` | `now` (required): the time of the step. `event`: `null` for no response, or `{"operandum":"main","time":<s>}` | `{"kind":"outcome","reinforced":false}`, or `{"kind":"outcome","reinforced":true,"reinforcer":{"label":...,"magnitude":...,"time":<s>}}`. Either also has `"meta":{...}` when the schedule reports something about the step, e.g. `"meta":{"timeout_started":true}`: its booleans, numbers and strings, as in the contingency-py conformance fixtures (lists are left out). One step of the loaded schedule without waiting and without the feeder, between `load` and `start` | `bad_state`, `bad_request`, `no_room` |
| `{"cmd":"start"}` | None | `{"kind":"started","ts":<s>,"seq":0}`. The schedule returns to its state right after `load`, the latency log is cleared, the session lines are JSON even after `proto rs`, and responding starts | `bad_state` |
| `{"cmd":"stop"}` | None | `{"kind":"stopped",...}` (below) while a device session runs; otherwise it only stops responding and there is no reply. After `stopped`, the next session needs `load` again | None |

While a device session runs, the `reinforcer` command and `D` lines are refused with `bad_state`. `report` works as above, except that `lat_us` is then measured to the feeder turning on.

| Line from the device | Meaning |
|---|---|
| `{"kind":"response","op":0,"ts":<s>,"seq":<n>,"reinforced":<bool>}` | A response, and whether the device reinforced it |
| `{"kind":"reinforcer_start","op":0,"ts":<s>,"seq":<n>}` | The feeder turned on. It follows the reinforced response; on FT, VT and RT it can come without one |
| `{"kind":"reinforcer_end","op":0,"ts":<s>,"seq":<n>}` | The feeder turned off |
| `{"kind":"stopped","ts":<s>,"seq":<n>,"n_responses":<n>,"n_reinforcers":<n>}` | The session ended, by `stop_after` or by `stop` |
| `{"kind":"error","code":<code>,"msg":<text>,"seq":<n>}` | A command, or a step of the running schedule, failed |

`ts` is the device's clock in seconds, which `start` does not reset. `seq` is 0 at `started` and goes up by 1 with each line of the kinds `started`, `response`, `reinforcer_start`, `reinforcer_end`, `stopped` and `error`; `loaded`, `outcome` and `report` carry none.

| Error code | Cause |
|---|---|
| `unsupported_schedule` | A `type` in the schedule is not a contingency-rs schedule type |
| `missing_seed` | A schedule that draws random numbers has no `params.seed` |
| `bad_params` | The schedule has no `type`, lacks a parameter, or has a value its constructor rejects |
| `bad_request` | The line is not JSON (a line is cut off after 1023 bytes), `load` has no `schedule`, `probe` has no number in `now`, or a step of the schedule failed (e.g. `now` is before the previous step) |
| `no_room` | The `outcome` line does not fit in the device's buffer (512 bytes) |
| `bad_state` | `probe` without a loaded schedule or during a session, `start` without a loaded schedule, or a reinforcer command during a device session |

## Lines of the sync pulses

`sync_pulse` is sent before the session, whoever decides: before `sync`, or before `start` (before or after `load`). The settings are dropped when the session ends, and by `stop`, so each session with pulses needs the command again; without it the board sends no pulse and none of the lines below.

| Argument | Meaning |
|---|---|
| `mode` | `"random"`: intervals drawn from a uniform distribution from 0.1 to 1.9 times `interval`. `"fixed"`: always `interval` |
| `interval` | Seconds from onset to onset, 0.001 to 1000. The shortest interval (0.1 times `interval` with `"random"`) must be at least two widths |
| `width` | Seconds each pulse is HIGH, at least 0.001 |
| `seed` | Whole number from 0 to 4294967295; with `"random"` only. The same seed gives the same intervals, those of `SyncPulses.intervals_us()` in experiment-io |

All of them are required. The answer repeats them with the pin, `{"kind":"sync_pulse_set","mode":"random","interval":5.000000,"width":0.050000,"seed":7,"pin":5}`, or is an `error` with `bad_params`, `missing_seed`, or `bad_state` (during a session, or after `proto rs`, whose format has no line for a pulse).

The first pulse comes one interval after the start. At each onset the board sends `{"kind":"sync_pulse","id":<n>,"ts":<s>,"seq":<n>}`: `id` counts from 1, `ts` is on the same clock as the session's other lines, and `seq` goes on with them. An onset is timed from when the previous one was due, so delays do not add up; after a stall that leaves no room for the next pulse, the interval is counted from the late pulse. A pulse that is HIGH when the session ends keeps its width.
