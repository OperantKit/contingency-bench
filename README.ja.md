# contingency-bench

:gb: [English README](README.md)

**その言語モデルは、強化にどれだけ従うか。その装置は、強化子を何ミリ秒遅らせるか。** 印象で語られがちな 2 つを、数で答える測定台です。

<p align="center"><img src="docs/assets/matching.png" width="820" alt="3 つの模擬の被験体の散布図。横軸が強化子の比、縦軸が選択の比の対数。感度 0.80 の線は対角線に近く、0.54 は緩く、0.19 はほぼ水平"></p>

<p align="center"><i>強化に敏感な被験体から鈍い被験体まで。点が 1 つの条件、青い線の傾きが感度、点線が強化の比どおりの選択です。3 つとも模擬の被験体です。(<a href="docs/assets/make_matching_figure.py">図のスクリプト</a>)</i></p>

- **動物の研究と同じ物差しで。** 答えは、一般化対応法則の感度と偏好。モデルどうしも、動物の報告とも並べられます。
- **料金を払う前に、手順を試せます。** 模擬の被験体が同じ手順を走ります。
- **物差しそのものも確かめてあります。** 強化に敏感な被験体と鈍い被験体を、どの法則なら見分けられるか。[法則スイート →](docs/ja/laws.md)
- **装置の遅れは、本物の USB 越しに。** Teensy 4.1 の基板が実験箱の代わりになり、1 回ごとの遅れを測ります。
- **判定する場所も比べられます。** 同じスケジュールを、パソコンでも基板でも。

```bash
pip install git+https://github.com/OperantKit/contingency-bench
pip install "contingency-bench[hil] @ git+https://github.com/OperantKit/contingency-bench"    # 装置も測るとき
```

Python 3.11 以上で使えます。

## 言語モデルの選択を測る

2 つのボタンに、違う確率で強化子が用意されます。モデルはどちらを、どれだけ選ぶか。まずは模擬の被験体で。

```python
import numpy as np
from contingency_bench import run_benchmark

np.random.seed(0)  # 模擬セッションは numpy の大域の乱数生成器から引く
results = run_benchmark(["mock-subject"], use_mock=True, steps_per_condition=200,
                        mock_betas={"mock-subject": 0.2})
r = results[0]
print("sensitivity", round(r.sensitivity_total, 2))
print("bias", round(r.bias, 2))
# sensitivity 0.82
# bias -0.18
```

感度 (sensitivity) が 1 なら、選択は強化の比のとおり。小さいほど、強化に従っていません。偏好 (bias) が 0 なら、どちらのボタンにも偏っていません。

手順が分かったら、本物のモデルを。`anthropic` を入れ、`ANTHROPIC_API_KEY` を設定します。

```bash
contingency-bench --model claude-haiku-4-5-20251001 --steps 50
```

[条件・プロンプト・当てはめ →](docs/ja/benchmark.md)

## 装置の遅れを測る

反応してから強化子が出るまでの時間は、装置・通信・プログラムで決まります。実験で頼る前に、測っておけます。

```bash
contingency-bench-hil-crf --port /dev/cu.usbmodemXXXX --dsl CRF --reinforcers 200 \
    --okl run.okl --summary host.json
```

1. 配線して書き込む。[偽の実験箱 →](docs/ja/teensy-firmware.md)
2. セッションを走らせる。判定はパソコンでも基板でもできます。[セッション →](docs/ja/hil-sessions.md)
3. ロジックアナライザの記録から、給餌器が動くまでの遅れを読む。[遅れの解析 →](docs/ja/latency.md)

## 測ったあとの行き先

| したいこと | パッケージ |
|---|---|
| 秒で進む実験箱に、同じモデルを入れる | [ai-operant-box →](https://github.com/OperantKit/ai-operant-box) |
| 本番の装置を同じ書き方でつなぐ | [experiment-io →](https://github.com/OperantKit/experiment-io) |
| 本番のログを分析する | [session-analyzer →](https://github.com/OperantKit/session-analyzer) |

装置の測定台の判定は、パソコンでは [contingency-py](https://github.com/OperantKit/contingency-py)、基板では [contingency-rs](https://github.com/OperantKit/contingency-rs) が行います。

## 結果を読む前に

- 言語モデルの測定は、秒ではなく試行で進みます。ここでの「VI」は、試行ごとに一定の確率で強化子が用意されることです。切り替え遅延はありません。
- API の呼び出しが失敗したときと、答えが 2 つのボタンのどちらでもないときは、その試行を無作為に答えます。それが何回あったかは結果に出ません。
- 片方のボタンしか選ばない条件が多いと、当てはめに使える点が足りません。そのとき感度は `nan` になります。感度を求められなかった、という意味です。
- 組み込みは Claude のモデルです。ほかのモデルには `BaseLLMClient` のサブクラスを書きます。
- 装置の測定台は、レバー 1 本・給餌器 1 台です。

## さらに詳しく

- [データを見て次の条件を選ぶ](docs/ja/adaptive-conditions.md)
- [レスポンデントの法則スイート: Rescorla–Wagner モデルが予測するもの](docs/ja/respondent-laws.md)
- [インターバル記録法の誤差](docs/ja/interval-recording-error.md)
- [基板とのシリアルの取り決め](docs/ja/serial-protocol.md)
- [AI のコーディングエージェント向けの案内](AGENTS.md)

開発するときは、clone した中で `pip install -e ".[dev]"` と `pytest` を実行します。

MIT ライセンスです。[LICENSE](LICENSE) を参照してください。
