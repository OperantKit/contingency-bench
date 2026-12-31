# Choosing the next condition from the data

:jp: [日本語版](../ja/adaptive-conditions.md)

`contingency_bench.adaptive` asks how many conditions it takes to estimate the sensitivity precisely, and whether choosing each condition from the data so far takes fewer than a fixed grid. It runs conditions one at a time until the 95% confidence interval of the sensitivity (unreinforced responses) is at most 0.1 wide, up to 20 conditions:

```bash
python -m contingency_bench.adaptive --beta 0.2 --seeds 200
```

- `fixed` repeats the five default conditions in order.
- `adaptive` runs three starting conditions (0.2/0.8, 0.5/0.5, 0.8/0.2). Then it takes, from 0.1/0.9 to 0.9/0.1 in steps of 0.1, the one expected to add the most information about the slope.
- `ends` runs the same three, then alternates 0.1/0.9 and 0.9/0.1 without looking at the data.

## Results

The subject is `MockLLMClient`, a simulated learner, with 1000 trials per condition and seeds 0–199. A run that did not reach the target counts as 20 conditions in the mean.

| `beta` | Rule | Reached the target | Median conditions | Mean conditions | Interval contains the long-run slope |
|---|---|---|---|---|---|
| 0.45 | fixed | 187/200 | 13.5 | 12.8 | 169/187 |
| 0.45 | adaptive | 200/200 | 9 | 8.8 | 158/200 |
| 0.45 | ends | 200/200 | 9 | 9.0 | 163/200 |
| 0.2 | fixed | 197/200 | 11 | 10.7 | 172/197 |
| 0.2 | adaptive | 199/200 | 8 | 8.5 | 160/199 |
| 0.2 | ends | 199/200 | 8 | 8.6 | 164/199 |
| 0.15 | fixed | 131/200 | 15 | 13.8 | 66/131 |
| 0.15 | adaptive | 76/200 | 20 | 15.6 | 32/76 |
| 0.15 | ends | 82/200 | 20 | 15.9 | 44/82 |

- **Fewer conditions than the fixed grid for two subjects, more for the third.** The mean difference per seed is 4.0 conditions for `beta` 0.45 (95% interval 3.1 to 4.8), 2.1 for 0.2 (1.4 to 2.9), and −1.8 for 0.15 (−3.1 to −0.5).
- **Using the data added nothing here.** `adaptive` and `ends` do not differ for any of the three subjects. Where `adaptive` needs fewer conditions than `fixed`, going to the extreme conditions is enough to explain it.
- **Do not read the interval at the stop as a 95% interval.** It contains the long-run slope less often than that, under every rule. Stopping at the first narrow interval favors runs whose points happen to lie close to a line, and some runs stop after three or four conditions. The long-run slope is itself an estimate, from one run of 200 conditions under the same rule.

No language model was run. The other procedures and subjects are untested.
