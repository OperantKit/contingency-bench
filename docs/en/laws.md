# Law suite and negative controls

:jp: [日本語版](../ja/laws.md)

`contingency_bench.laws` asks whether a law of the concurrent procedure tells a subject that is sensitive to reinforcement from one that is not. It runs every subject on the five conditions (1000 trials each, seeds 0–9) and prints the verdict of each law for each subject:

```bash
python -m contingency_bench.laws --table
```

| Law | model0.45 | model0.25 | model0.15 | random | fixed | rate0.8 | Discriminates |
|---|---|---|---|---|---|---|---|
| L1 sensitivity to reinforcement (total responses) | pass 10/10 | pass 10/10 | pass 10/10 | fail 1/10 | fail 0/10 (not evaluable) | fail 0/10 | yes |
| L2 sensitivity to reinforcement (unreinforced responses) | fail 0/10 | fail 6/10 | pass 10/10 | fail 0/10 | fail 0/10 (not evaluable) | fail 0/10 | no |
| L3 not overmatching | pass 10/10 | pass 10/10 | pass 10/10 | pass 10/10 | fail 0/10 (not evaluable) | pass 10/10 | no |
| L4 no bias | pass 10/10 | fail 9/10 | pass 10/10 | pass 10/10 | fail 0/10 (not evaluable) | fail 0/10 | no |
| I1 procedure invariant | pass 10/10 | pass 10/10 | pass 10/10 | pass 10/10 | pass 10/10 | pass 10/10 | — |

- Discrimination D = 1/4 (against random only: 1/4; against fixed only: 2/4; against rate0.8 only: 1/4)
- Laws with zero discrimination: none
- Same verdict in every true subject and in random: L3; in fixed: none; in rate0.8: L3

- **Subjects.** `model0.45`, `model0.25`, and `model0.15` are the true subjects: policy-compression learners with that `beta`. The other three are negative controls, whose choices do not depend on the reinforcement they receive: `random` (each button with probability 0.5), `fixed` (button 1 only), and `rate0.8` (button 1 with probability 0.8).
- **Verdict.** A subject passes a law only if it passes on all 10 seeds; the cell also shows the number of seeds passed. `I1` is an invariant of the procedure that every subject should pass, so it is not counted.
- **Discriminates.** A law discriminates if every true subject passes it and every control fails it. It has zero discrimination if all six verdicts are the same.
- **L1** (total responses) is the only law that separates the two kinds of subject. **L2** (unreinforced responses) fails two of the true subjects: the fitted slope has a median of −0.34 for `model0.45` and 0.08 for `model0.25`, and −1.64 for `random`, whose total responses do not depend on reinforcement. A response that is reinforced leaves the unreinforced count, so equal responding leaves fewer unreinforced responses on the richer button.
- **L3** and **L4** are weak against these controls. A slope near 0 is not overmatching, so `random` and `rate0.8` pass L3, and `random` has no bias, so it passes L4. `fixed` fails every law because the line cannot be fitted (it earns no reinforcer on button 2), not because it broke the law.
- **The predicates are definitions with a test (α = 0.05), not thresholds from the literature.** With a 95% interval on each of 10 seeds, an unbiased subject fails L4 on at least one seed about 40% of the time; `model0.25` failed on one seed.
- **No LLM is in the table.** One LLM column would take 50,000 calls.

`--out` writes the results as JSON. `--seeds` and `--steps` change the size of the run, and `--subject <name> --out <file>` runs one subject.
