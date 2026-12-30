# Latency analysis

:jp: [日本語版](../ja/latency.md)

`contingency-bench-hil-latency` reads a logic-analyzer recording written by `sigrok-cli -O vcd` and prints, for each response marker (CH2), the time to the next feeder rising edge (CH1): count, median, p95, p99, minimum and maximum, in microseconds. The time unit is taken from the VCD's `$timescale`, so recordings at 1 MHz (`1 us`) and 4 MHz (`10 ns`) give the same unit. p95 and p99 are recorded values, not interpolated.

```bash
contingency-bench-hil-latency run.vcd --device-report report.json --expected-width 0.05
```

| Option | Meaning |
|---|---|
| `--device-report` | JSON holding the device's `report` (`{"kind":"report","lat_us":[...]}`, bare or under `"device"`). Adds the per-response difference "analyzer − device" |
| `--expected-width` | The `duration` sent in the reinforcer command, in seconds. Feeder pulses that differ from it by more than `--width-tolerance` (default 0.0001 s) are counted and shown in a warning |
| `--response-signal` / `--feeder-signal` | sigrok signal names (default `D1` / `D0`, which are analyzer CH2 / CH1) |
| `--json` | Print the summary and the per-response values as JSON |

p95 and p99 are printed with a 95% confidence interval (`p95 95% CI`; `p95_ci` / `p99_ci` in the JSON). Both ends are recorded values: the j-th and the k-th smallest of the n values, with ranks that satisfy B(k − 1) − B(j − 1) ≥ 0.95, where B is the CDF of the binomial distribution with n trials and probability 0.95 or 0.99 (Le Boudec, 2010, Theorem 2.1). No shape is assumed for the distribution. The ranks leave at most 2.5% on each side; when n is too small for that on the upper side, the upper end is the maximum and the lower end takes the rest of the 5%. Because ranks are whole numbers, the level the ranks give (`coverage` in the JSON) is usually above 0.95.

An interval exists only from 59 values for p95 and from 299 values for p99. With fewer, the interval is `-` (`null` in the JSON), and a warning on standard error and in `interval_warnings` gives the number needed. This warning does not change the exit code. A run of 200 reinforcers therefore has an interval for p95 and none for p99.

How to read it: if the latencies are independent draws from one distribution, at least 95% of the intervals computed this way contain that distribution's p95 (or p99). The interval does not cover latencies that depend on the ones before them (the command does not test for this), and it describes one run: differences between runs, computers or boards are not in it.

The command exits with 1 when there is a warning about the run: a response marker with no feeder edge before the next response, a feeder width that differs from the command, or a device report whose length differs from the number of response markers. A wrong feeder width is more often the firmware's timing of the pulse end than the wiring; check the firmware output first. The same analysis is available as `parse_vcd` and `analyze` in `contingency_bench.hil_latency`.

The analyzer can be on another computer (sigrok-cli also runs on Windows). Start recording CH1 and CH2 a few seconds before the session and record a little longer than it lasts (a CRF session of 200 reinforcers of 0.05 s takes about 60 s):

```bash
sigrok-cli -d fx2lafw --config samplerate=1m --channels D0,D1 --time 100000 -O vcd -o run.vcd
```

`--time` is in milliseconds. Copy the VCD to the computer that runs the analysis. Without `-o`, sigrok-cli writes the VCD to standard output, so it can also be run over SSH from the host and redirected to a local file there; nothing is then written on the analyzer's computer.

## References

- Le Boudec, J.-Y. (2010). *Performance evaluation of computer and communication systems*. EPFL Press. https://infoscience.epfl.ch/record/146812
