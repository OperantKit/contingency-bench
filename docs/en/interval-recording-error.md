# Error of interval recording methods

[日本語版](../ja/interval-recording-error.md)

An observer who scores behavior interval by interval gets an estimate of how much of the session the behavior filled. This page shows how far that estimate is from the true proportion, and how the error changes with the length of the interval. All numbers come from generated behavior, not from recordings of people or animals.

## Results

Error is the estimated minus the true proportion: +0.10 means that behavior filling 0.30 of the session is recorded as 0.40.

- **Partial-interval recording overestimates**, more so with longer intervals. Higher frequency also raises the error, except with long intervals (30 s and 60 s here) when the behavior already fills most of the session: little room is left to overestimate.
- **Whole-interval recording underestimates**, more so with longer intervals. Once the interval is much longer than the events, almost no interval is scored, and the error approaches minus the true proportion.
- **Momentary time sampling has no systematic error** at any interval length. Single sessions still scatter around the true value.

### Partial-interval recording

| Events per minute | Mean duration (s) | True proportion | 5-s intervals | 10-s | 30-s | 60-s |
|---|---|---|---|---|---|---|
| 0.5 | 5 | 0.04 | +0.04 | +0.08 | +0.22 | +0.39 |
| 0.5 | 10 | 0.08 | +0.04 | +0.08 | +0.22 | +0.39 |
| 0.5 | 20 | 0.17 | +0.04 | +0.08 | +0.22 | +0.37 |
| 1 | 5 | 0.08 | +0.08 | +0.15 | +0.39 | +0.61 |
| 1 | 10 | 0.17 | +0.08 | +0.15 | +0.38 | +0.58 |
| 1 | 20 | 0.33 | +0.08 | +0.15 | +0.35 | +0.52 |
| 2 | 5 | 0.17 | +0.15 | +0.27 | +0.58 | +0.75 |
| 2 | 10 | 0.33 | +0.15 | +0.26 | +0.52 | +0.64 |
| 2 | 20 | 0.67 | +0.13 | +0.21 | +0.32 | +0.33 |

### Whole-interval recording

| Events per minute | Mean duration (s) | True proportion | 5-s intervals | 10-s | 30-s | 60-s |
|---|---|---|---|---|---|---|
| 0.5 | 5 | 0.04 | −0.03 | −0.04 | −0.04 | −0.04 |
| 0.5 | 10 | 0.08 | −0.03 | −0.05 | −0.08 | −0.08 |
| 0.5 | 20 | 0.17 | −0.04 | −0.06 | −0.13 | −0.16 |
| 1 | 5 | 0.08 | −0.05 | −0.07 | −0.08 | −0.08 |
| 1 | 10 | 0.17 | −0.07 | −0.11 | −0.16 | −0.16 |
| 1 | 20 | 0.33 | −0.07 | −0.13 | −0.26 | −0.32 |
| 2 | 5 | 0.17 | −0.10 | −0.14 | −0.17 | −0.17 |
| 2 | 10 | 0.33 | −0.13 | −0.21 | −0.32 | −0.33 |
| 2 | 20 | 0.67 | −0.15 | −0.26 | −0.52 | −0.64 |

### Momentary time sampling

| Events per minute | Mean duration (s) | True proportion | 5-s intervals | 10-s | 30-s | 60-s |
|---|---|---|---|---|---|---|
| 0.5 | 5 | 0.04 | 0.00 | 0.00 | 0.00 | 0.00 |
| 0.5 | 10 | 0.08 | 0.00 | 0.00 | 0.00 | 0.00 |
| 0.5 | 20 | 0.17 | 0.00 | 0.00 | 0.00 | 0.00 |
| 1 | 5 | 0.08 | 0.00 | 0.00 | 0.00 | +0.01 |
| 1 | 10 | 0.17 | 0.00 | 0.00 | 0.00 | 0.00 |
| 1 | 20 | 0.33 | 0.00 | 0.00 | 0.00 | 0.00 |
| 2 | 5 | 0.17 | 0.00 | 0.00 | −0.01 | −0.01 |
| 2 | 10 | 0.33 | 0.00 | 0.00 | 0.00 | 0.00 |
| 2 | 20 | 0.67 | 0.00 | 0.00 | 0.00 | 0.00 |

## Conditions

- **Behavior** — event durations and the times between events are exponentially distributed, and the session starts at a random point of the stream. The three mean durations and three frequencies give nine kinds of behavior.
- **Session** — 3600 s, scored in contiguous intervals. Each value is the mean of 100 sessions with a fixed random seed; its standard error is below 0.01.
- **Scoring** — `record_intervals` of [session-analyzer](https://github.com/OperantKit/session-analyzer). An interval is scored when the behavior occurs at any point of it (partial), throughout it (whole), or at the moment it ends (momentary).

Behavior with other distributions of durations and pauses gives other errors for partial-interval and whole-interval recording.

## What the check compares

`tests/test_interval_recording_error.py` fails when the measured errors move away from two references:

- **Published simulation** — 11 mean errors of partial-interval recording in Brereton, Tuke & Fernandez (2022), Tables 1 and 2, on streams generated from the conditions in the article. Their 500-s intervals are left out, because 3600 s is not a whole number of them. So is one cell (30-s events, 50-s intervals): its printed mean, 0.008, lies outside the percentile range printed next to it, 0.047 to 0.103. This generator gives 0.080.
- **Expected values** — every cell of the tables above, against the formulas below, within 4 standard errors plus 0.001.

With mean duration μ, mean time between events λ, true proportion φ = μ / (μ + λ) and interval length c:

| Method | Expected error | Source |
|---|---|---|
| Partial-interval | (1 − φ)(1 − exp(−c / λ)) | Pustejovsky & Swan (2015), Equation 15 |
| Whole-interval | −φ(1 − exp(−c / μ)) | derived from Equation 15, applied to the absence of the behavior |
| Momentary | 0 | Pustejovsky (2015), Equation 3 |

The signs for partial-interval and whole-interval recording follow from the definitions of the methods, so the check rests on the sizes. No published values were compared for whole-interval recording or momentary time sampling.

## Running it

The check needs a session-analyzer that has `analytics.discontinuous_recording`, and is skipped without it:

```bash
.venv/bin/python -m pip install git+https://github.com/OperantKit/session-analyzer
.venv/bin/pytest tests/test_interval_recording_error.py
```

## References

- Brereton, J. E., Tuke, J., & Fernandez, E. J. (2022). A simulated comparison of behavioural observation sampling methods. *Scientific Reports, 12*(1), Article 3096. https://doi.org/10.1038/s41598-022-07169-5
- Pustejovsky, J. E. (2015). Measurement-comparable effect sizes for single-case studies of free-operant behavior. *Psychological Methods, 20*(3), 342–359. https://doi.org/10.1037/met0000019
- Pustejovsky, J. E., & Swan, D. M. (2015). Four methods for analyzing partial interval recording data, with application to single-case research. *Multivariate Behavioral Research, 50*(3), 365–380. https://doi.org/10.1080/00273171.2015.1014879
