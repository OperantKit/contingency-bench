# Respondent law suite

:jp: [日本語版](../ja/respondent-laws.md)

`tests/test_respondent_laws.py` checks which respondent conditioning phenomena the Rescorla–Wagner model (Rescorla & Wagner, 1972) predicts. It runs every Tier B conformance example of contingency-respondent-dsl (`expected_ast`) through the expander of contingency-respondent-py and the compound-CS Rescorla–Wagner model of session-analyzer (α = 0.3 for every stimulus, β = 1, λ = 1 for each US, 20 trials where the AST gives no count), and judges each phenomenon by inequalities on associative strength (V) only.

The suite needs the `respondent` extra (contingency-respondent-py and session-analyzer). contingency-respondent-py is not on PyPI yet, so install it from its checkout before the extra; without them the suite is skipped. Examples are found through `$RESPONDENT_CONFORMANCE_ROOT`, else an ancestor directory holding `contingency-respondent-dsl/conformance/tier-b`; the suite is skipped without them.

```bash
.venv/bin/python -m pip install -e <contingency-respondent-py>
.venv/bin/python -m pip install -e ".[respondent,test]"
.venv/bin/pytest tests/test_respondent_laws.py
```

- **passes** — R–W gives the direction of the phenomenon.
- **passes, mechanism differs** — the direction comes out under a plain extension (context as an element, one system per US), but not the mechanism the procedure is known for.
- **expected mismatch** — R–W does not give the phenomenon; the test states the phenomenon and is `xfail(strict=True)`.
- **unsupported** — needs time within the CS; the expander refuses.

| # | Procedure | R–W | Judgement on V | Result (values from the suite) |
|---|---|---|---|---|
| 1 | HigherOrderConditioning | no | V_light > 0 after X→A | expected mismatch (V_light = 0) |
| 2 | SensoryPreconditioning | no | V_light > 0 at test | expected mismatch (V_light = 0) |
| 3 | Counterconditioning | partial | V^shock_tone falls, V^food_tone > 0 | passes, mechanism differs (0.999 → 0.001; V^food 0.999). No reciprocal inhibition between US systems |
| 4 | Blocking | predicts | V_x < control | passes (0.000 vs 0.500) |
| 5 | Overshadowing | predicts | V_dim < trained alone; V_loud > V_dim (α 0.5 / 0.2) | passes (0.286 vs 1.000; V_loud 0.714) |
| 6 | Overexpectation | predicts | V_a falls in AX+; control unchanged | passes (0.999 → 0.500; control 0.999) |
| 7 | SuperConditioning | predicts | V_x > control whose partner is a neutral stimulus | passes (0.969 vs 0.500; V_i −0.938) |
| 8 | RetrospectiveRevaluation | no | backward blocking (V_x < control) and recovery (V_x > control) | expected mismatch (V_x = control = 0.500 in both) |
| 9 | ConditionedInhibition | predicts | V_i < 0 and V_a + V_i → 0 | passes (V_a 0.997, V_i −0.996) |
| 10 | OccasionSetting | partial | FP: V_feature > 0, V_target ≈ 0 | passes, mechanism differs (0.998 / 0.001). Occasion setting itself is not elemental |
| 11 | InhibitionOfDelay | no | — | unsupported |
| 12 | SummationRetardationTest | predicts | ΣV(E+I) < V_E; V_I after 5 trials < novel CS | passes (0.001 vs 0.997; 0.664 vs 0.832) |
| 13 | LatentInhibition | no | V_tone < control after training | expected mismatch (1.000 = 1.000) |
| 14 | USPreexposure | partial | V_tone < control | passes, mechanism differs (0.000 vs 0.500). Context blocking only |
| 15 | Renewal | partial | ΣV(test in A) > ΣV(end of extinction in B) | passes, mechanism differs (0.750 vs 0.000). Context B ends inhibitory |
| 16 | Reinstatement | partial | ΣV(test) > ΣV(end of extinction); other context unchanged | passes, mechanism differs (0.760 vs 0.000). Context excitation only |
| 17 | SpontaneousRecovery | no | V_tone(test) > end of extinction | expected mismatch (no time variable) |
| 18 | LatentExtinction | partial | ΣV(test) < control | passes, mechanism differs (0.500 vs 1.000). Only the context's share is lost |
| 19 | PavlovianPREE | no | V(partial) > V(continuous) after extinction | expected mismatch (R–W gives the reverse) |
| 20 | ContextualExtinction | partial | ΣV(test in acquisition context) > end of extinction | passes, mechanism differs (0.750 vs 0.000) |
| 21 | ReconsolidationInterference | no | recovery after plain extinction, none after retrieval–extinction | expected mismatch (no recovery in either) |
| 22 | ConditionedTasteAversion | partial | V_taste > 0 after 1 trial | passes, mechanism differs (0.300). CS–US delay is dropped |
| 23 | StimulusGeneralization | no | V(750 Hz) > V(500 Hz) > 0 | expected mismatch (untrained stimuli stay 0) |
| 24 | ContextualFearConditioning | partial | V_ctx > 0 after 1 trial | passes, mechanism differs (0.300). Placement-to-shock interval is dropped |
| 25 | PeakProcedure | no | — | unsupported |
| 26 | MediatedConditioning | no | V^lithium_flavor > 0 | expected mismatch (V = 0) |

Totals: 6 pass, 9 pass with a differing mechanism, 9 expected mismatches, 2 unsupported
(one fixture file per procedure; `RetrospectiveRevaluation` and `SummationRetardationTest` have two
examples each).

## References

- Rescorla, R. A., & Wagner, A. R. (1972). A theory of Pavlovian conditioning: Variations in the effectiveness of reinforcement and nonreinforcement. In A. H. Black & W. F. Prokasy (Eds.), *Classical conditioning II: Current research and theory* (pp. 64–99). Appleton-Century-Crofts.
