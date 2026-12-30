# 法則スイートと陰性対照

:gb: [English](../en/laws.md)

`contingency_bench.laws` は、並立の手続きの法則が、強化に感度のある被験体と、感度のない被験体を見分けるかを調べます。全被験体を 5 条件 (1 条件 1000 試行、seed 0〜9) で走らせ、法則と被験体の組ごとに判定を出します。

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

- **被験体。** `model0.45`・`model0.25`・`model0.15` が真の被験体で、その `beta` の方策圧縮の学習者です。残り 3 つは陰性対照で、選択が受け取った強化によりません。`random` (どちらのボタンも確率 0.5)、`fixed` (ボタン 1 だけ)、`rate0.8` (確率 0.8 でボタン 1) です。
- **判定。** 10 個の seed 全部で通ったときだけ、その法則を通過 (pass) とします。セルには通った seed の数も出します。`I1` は手続きの不変条件で、どの被験体も通るはずのものなので、法則の数に入れません。
- **判別 (Discriminates)。** 真の被験体が全部通り、陰性対照が全部落ちる (fail) 法則を「判別する」と言います。6 つの判定が全部同じ法則は、判別力 0 (zero discrimination) です。
- **L1** (総反応) だけが 2 種類の被験体を分けます。**L2** (強化されなかった反応) は、真の被験体のうち 2 つで落ちます。当てはめた傾きの中央値は `model0.45` で −0.34、`model0.25` で 0.08 で、総反応が強化によらない `random` では −1.64 です。強化された反応は「強化されなかった反応」から抜けるので、両方のボタンに同じだけ反応すると、強化の多い側に残る数が少なくなります。
- **L3** と **L4** は、これらの対照に弱い法則です。傾きが 0 に近ければ過大マッチングではないので、`random` と `rate0.8` は L3 を通り、`random` は偏好が無いので L4 を通ります。`fixed` が全法則で落ちるのは、ボタン 2 の強化が無くて直線を当てはめられない (not evaluable) からで、法則に反したからではありません。
- **判定は、定義と検定 (α = 0.05) で決めたもので、文献の閾値ではありません。** 10 個の seed のそれぞれに 95% の信頼区間を使うので、偏好の無い被験体でも約 40% の確率で、L4 をどれか 1 つ以上の seed で落とします。`model0.25` は 1 つの seed で落ちました。
- **表に LLM はありません。** LLM の列 1 つに 50,000 回の呼び出しが要ります。

`--out` で結果を JSON に書きます。`--seeds` と `--steps` で大きさを変え、`--subject <名前> --out <ファイル>` で 1 つの被験体だけを走らせます。
