# contingency-bench

:jp: [日本語版 README](README.ja.md)

**How closely does that language model follow reinforcement? How many milliseconds does that apparatus add?** Two benches that answer with numbers where impressions tend to do the talking.

<p align="center"><img src="docs/assets/matching.png" width="820" alt="Scatter plots of three simulated subjects, with the log ratio of reinforcers across and the log ratio of choices up. The line with sensitivity 0.80 is near the diagonal, 0.54 is shallower, and 0.19 is almost flat"></p>

<p align="center"><i>From a subject sensitive to reinforcement to one that hardly is. Each point is a condition, the slope of the blue line is the sensitivity, and the dotted line is choice in proportion to reinforcers. All three are simulated subjects. (<a href="docs/assets/make_matching_figure.py">script for the figure</a>)</i></p>

- **The yardstick of animal research.** The answer is the sensitivity and bias of the generalized matching law, so you can set models beside each other and beside reports on animals.
- **Try the procedure before you pay.** A simulated subject goes through the same procedure.
- **The yardstick has been checked, too.** Which laws can tell a sensitive subject from an insensitive one? [Law suite →](docs/en/laws.md)
- **Apparatus delay over real USB.** A Teensy 4.1 board stands in for the chamber, and the delay of every reinforcer is measured.
- **Compare where the decision is made.** The same schedule can run on the computer or on the board.

```bash
pip install git+https://github.com/OperantKit/contingency-bench
pip install "contingency-bench[hil] @ git+https://github.com/OperantKit/contingency-bench"    # to measure an apparatus as well
```

Python 3.11 or newer.

## Measure the choice of a language model

Two buttons set up reinforcers with different probabilities. Which does the model choose, and how much? Start with a simulated subject.

```python
import numpy as np
from contingency_bench import run_benchmark

np.random.seed(0)  # the simulated sessions draw from numpy's global generator
results = run_benchmark(["mock-subject"], use_mock=True, steps_per_condition=200,
                        mock_betas={"mock-subject": 0.2})
r = results[0]
print("sensitivity", round(r.sensitivity_total, 2))
print("bias", round(r.bias, 2))
# sensitivity 0.82
# bias -0.18
```

A sensitivity of 1 means that choices follow the ratio of reinforcers. The smaller it is, the less they follow. A bias of 0 means no preference for either button.

Once the procedure is clear, bring a real model. Install `anthropic` and set `ANTHROPIC_API_KEY`.

```bash
contingency-bench --model claude-haiku-4-5-20251001 --steps 50
```

[Conditions, prompt, and fits →](docs/en/benchmark.md)

## Measure the delay of an apparatus

The time from a response to its reinforcer depends on the device, the connection, and the program. You can measure it before an experiment relies on it.

```bash
contingency-bench-hil-crf --port /dev/cu.usbmodemXXXX --dsl CRF --reinforcers 200 \
    --okl run.okl --summary host.json
```

1. Wire and write the board. [Fake chamber →](docs/en/teensy-firmware.md)
2. Run the session, decided by the computer or by the board. [Sessions →](docs/en/hil-sessions.md)
3. Read the delay until the feeder turned on from a logic analyzer recording. [Latency analysis →](docs/en/latency.md)

## After the measurement

| What you want | Package |
|---|---|
| Put the same model in a chamber that runs in seconds | [ai-operant-box →](https://github.com/OperantKit/ai-operant-box) |
| Connect the real apparatus in the same way | [experiment-io →](https://github.com/OperantKit/experiment-io) |
| Analyze the logs of the real experiment | [session-analyzer →](https://github.com/OperantKit/session-analyzer) |

In the apparatus bench, [contingency-py](https://github.com/OperantKit/contingency-py) decides on the computer and [contingency-rs](https://github.com/OperantKit/contingency-rs) on the board.

## Before you read the results

- The language model bench runs in trials, not in seconds. "VI" here is a fixed probability per trial that a reinforcer is set up, and there is no changeover delay.
- When an API call fails, or the answer is not one of the two buttons, the trial is answered at random. The result does not say how many trials that was.
- When only one button is chosen in most conditions, too few points are left to fit. The sensitivity is then `nan`, which means that it could not be estimated.
- Claude models are built in. For another model, write a subclass of `BaseLLMClient`.
- The apparatus bench has one lever and one feeder.

## More

- [Choosing the next condition from the data](docs/en/adaptive-conditions.md)
- [Respondent law suite: what the Rescorla–Wagner model predicts](docs/en/respondent-laws.md)
- [Error of interval recording methods](docs/en/interval-recording-error.md)
- [Serial protocol of the board](docs/en/serial-protocol.md)
- [Notes for AI coding agents](AGENTS.md)

To work on this package, run `pip install -e ".[dev]"` and `pytest` in a clone.

MIT License. See [LICENSE](LICENSE).
