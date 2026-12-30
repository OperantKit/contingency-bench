# 基板でセッションを走らせる

:gb: [English](../en/hil-sessions.md)

## ホスト側の実行

`contingency-bench-hil-crf` は、基板に対して OperantKit のセッションを回します。既定では、どの反応を強化するかをホストが判定します。DSL の式を contingency-py のスケジュールに渡し、session-runner の `SessionRunner` が OKL のログを書き、experiment-io の `drive` がホストの単調増加の時計でシリアルポートから反応を読み、強化子の命令を送ります。`--decision device` を付けると、Teensy が判定します ([下記](#機器での判定))。どちらにも `hil` の追加依存 (pyserial と OperantKit のパッケージ) が要ります。

追加依存を付けて contingency-bench を GitHub から入れます。pyserial と OperantKit のパッケージは pip が PyPI から入れます。

```bash
pip install "contingency-bench[hil] @ git+https://github.com/OperantKit/contingency-bench"
pip check
```

`pip check` は `No broken requirements found.` と出します。続けてセッションを実行します。

```bash
contingency-bench-hil-crf --port /dev/cu.usbmodemXXXX --dsl CRF --reinforcers 200 \
    --duration 0.05 --okl run.okl --summary host.json
```

| オプション | 意味 |
|---|---|
| `--port` | 基板のシリアルポート (必須) |
| `--baud` | ボーレート (既定 115200) |
| `--dsl` | contingency-dsl の式 (既定 `CRF`) |
| `--decision` | 随伴性を判定する場所。`host` (既定) か `device` ([下記](#機器での判定)) |
| `--reinforcers` | この回数の強化子でセッションを終える (既定 200) |
| `--duration` | 強化子の長さ (秒、既定 0.05)。強化子の命令ごとに送る。`--decision device` では `load` で 1 回送る |
| `--okl` / `--summary` | OKL のログ／要約の JSON を書く |
| `--max-duration` | この秒数で打ち切る (既定 600) |
| `--report-timeout` | セッションの後、機器の `report` をこの秒数まで待つ (既定 5) |
| `--realtime` | ホストのループを macOS の時間制約スレッドで回す (experiment-io の `time_constraint`、周期 = 1 ms の poll 間隔)。適用できたかは要約の `realtime` に残る。`--decision device` とは併用できない |
| `--sync-pulses` | `off` (既定)・`random`・`fixed`。セッションの間、[同期パルス](#同期パルス)を出す |
| `--sync-interval` | 同期パルスから次のパルスまでの秒数。`random` では平均 (既定 5) |
| `--sync-width` | 同期パルスが ON の秒数 (既定 0.05) |
| `--sync-seed` | 乱数の間隔のシード (既定では実行ごとに新しく引き、OKL のヘッダに残す) |

`--decision host` では、セッションの前に機器を止め、JSON の行に戻し (Rust で回すと `proto rs` のまま残ります)、受信の溜まりを捨ててから、`sync` で模擬の被験体を動かし始めます。セッションの時刻はホストの時計です。反応ごとに、`drive` がセッションに渡す瞬間の時刻を付け、機器の時刻は記録として残します。セッションの後、機器をもう一度止めて `report` を受け取ります。`drive` はポートを閉じるので、そのためにもう一度開きます。要約の JSON には `finished`・`n_reinforcers`・`n_responses`・`elapsed_s`・`host_minus_device_ms` (反応ごとの、受け取った時刻 − 機器の `ts`。2 つの時計は `sync` でしかつながっていないので、伝送の遅れに一定のずれが足された値) と、`"device"` の下に機器の report が入り、`contingency-bench-hil-latency --device-report` がそれを読みます。強化子の回数に届かなかったとき、機器が report を返さなかったとき、または OKL のログの一部を書けなかったとき、終了コードは 1 です。ポートを開けないなどの誤りでは 2 です。同じ実行は `contingency_bench.hil_crf` の `run_crf` でも使えます。

どちらの判定でも、OKL のログは別のスレッドが書くので、ディスクが混んでいても、その待ち時間は測る遅れに入りません。ログを書けなくなると、すぐ標準エラーに知らせてセッションは続け、行をメモリに残して、書けるようになりしだい書きます。終わりにはさらに 5 秒試し、それでも書けない行が残れば、要約の `log_error` にその行数が入ります (全部書けたときは `null`)。測った値はそのまま残ります。プロセスが強制終了されたときは、まだ書いていない行が失われます。

同じ CRF のセッションは、contingency-rs の `contingency-hil-serial` バイナリで Rust からも回せます (`cargo run --release --features serial --bin contingency-hil-serial -- --port /dev/cu.usbmodemXXXX --reinforcers 200 --duration 0.05 --summary host.json`)。`proto rs` で基板を切り替え、contingency-rs の CRF をシリアル接続で回し、同じキーの要約を書きます。こちらの `host_minus_device_ms` は空です。

### 機器での判定

`--decision device` では、スケジュールを `load` の命令で基板に送り、contingency-rs を組み込んだファームウェアが反応ごとに判定して給餌器を ON にします。ホストは機器が伝えたことを記録するだけです。2 つの間を勝手に切り替えることはありません。

| | `--decision host` | `--decision device` |
|---|---|---|
| 判定する側 | ホストの contingency-py。強化子の命令を USB で基板に送る | Teensy の contingency-rs |
| OKL のログの時刻 | ホストの単調増加の時計 (ヘッダの `clock_type = "monotonic"`。その刻みが 1 ミリ秒より粗い環境では `"perf_counter"`) | 機器の時計 (`clock_type = "device"`)。`session_start` は機器の `started` の時刻 |
| OKL のヘッダの `decision` | `"host"` | `"device"`。ファームウェアの名前が `device_firmware` に入る |
| スケジュール | DSL の式から contingency-py が組み立てられる物 | CRF・EXT・FR・VR・RR・FI・VI・RI・FT・VT・RT |
| 機器の report の `lat_us` | 反応から強化子の命令が届くまで | 反応から給餌器が ON になるまで (Teensy の中)。FT・VT・RT の強化子は反応によらないので、遅れの値にならない |

VR・RR・VI・RI・VT・RT は乱数を使い、機器には乱数の元が無いので、式にシードが要ります。[ホスト判定と機器判定の比較](#ホスト判定と機器判定の比較)の例のように、スケジュールの前の行に `@algorithm("fleshler-hoffman", seed=7)` と書きます。一覧に無いスケジュール、シードの無い乱数のスケジュール、`--realtime` と `--decision device` の併用は、ポートを開く前に終了コード 2 で止まります。ファームウェアがスケジュールを断ったとき、機器が `load` や `start` に答えないときも終了コードは 2 です。どの場合も OKL のログは作られません。

要約の JSON は、ホスト判定の要約から `realtime` を除いた同じキーを持ち、`decision` (`"device"`)・`firmware`・`session_start` (機器の時計)・`seq_gaps` (届かなかった機器の行の数)・`n_errors` (セッション中に機器が送った `error` の行の数)・`first_error` (最初の 1 件の `code` と `msg`。無ければ `null`) が加わります。`seq_gaps` と `n_errors` が 0 でないときは標準エラーにも警告が出ますが、終了コードは変わりません。`start` への返事が `error` なら、標準エラーにその `code` と `msg` を出し、終了コード 2 で終わります。`host_minus_device_ms` は原点が違い、反応ごとの、ホストが `start` を送ってからの時間 − 機器の `started` からの時間です。ほかの終了コードは同じです。同じ実行は `contingency_bench.hil_device` の `run_device` でも使えます。

## 同期パルス

自分の時計で記録する装置 (電気生理・フォトメトリ・カメラなど) とセッションの時刻を合わせるために、基板は、その全部へ配る 1 本のパルスの列を 5 番の端子に出せます。既定では切です。`--sync-pulses random` で入り、どちらの `--decision` でも使えます。

```bash
contingency-bench-hil-crf --port /dev/cu.usbmodemXXXX --dsl CRF --reinforcers 200 \
    --okl run.okl --sync-pulses random
```

間隔が乱数なので、装置が一部を取り逃しても、途中から記録を始めても、どのパルスかが分かります。`fixed` は、規則的な信号が要る装置のための物です。パルスを出す時点は基板が決めます。OKL のログは `sync_pulse` の種類を宣言し、パルスごとに 1 行、`id` と、基板の時計での立ち上がりの時刻 (`device_time`) を持ちます。設定はヘッダに入ります (`sync_pulse_mode`・`sync_pulse_interval_s`・`sync_pulse_width_s`・`sync_pulse_seed`)。ほかの装置が記録したパルスの時刻は `device_time` と対応づけてください。`--decision host` では、行の `timestamp` はホストに届いた時刻です。

出力は 3.3 V です。つなぐ装置の入力がそれを受けられるかを、装置ごとに確かめてください。ログの時刻から端子の立ち上がりまでの遅れと、間隔の揺らぎは、基板ではまだ測っていません。基板のファームウェアがこの命令を知らなければ、実行は終了コード 2 で止まります。

## ホスト判定と機器判定の比較

`contingency-bench-hil-diff` は、同じ式を `contingency-bench-hil-crf --decision host` と `--decision device` で 1 回ずつ回した OKL のログ 2 本を比べます。模擬の被験体は一定の周期で反応しますが、給餌器が出ている間は反応しません。反応の予定の時刻に給餌器の動作が重ならない限り、2 本は同じ反応列になります。このコマンドは、ホスト (contingency-py) と機器 (contingency-rs) が同じ反応を強化したかを反応ごとに確かめます。

```bash
contingency-bench-hil-crf --port /dev/cu.usbmodemXXXX --decision host \
    --dsl '@algorithm("fleshler-hoffman", seed=7)
VI 30s' --reinforcers 10 --okl host.okl --summary host.json
contingency-bench-hil-crf --port /dev/cu.usbmodemXXXX --decision device \
    --dsl '@algorithm("fleshler-hoffman", seed=7)
VI 30s' --reinforcers 10 --okl device.okl --summary device.json
contingency-bench-hil-diff host.okl device.okl --host-summary host.json
```

| 行 | 意味 |
|---|---|
| A 反応数／反応の時刻の差 | 反応の数と、反応の `id` ごとの、セッションの原点からの時刻の差 (ミリ秒)。差が `--threshold-ms` (既定 1) を越えた最初の反応、または片方のログにしか無い最初の反応を、食い違いの位置として出す |
| B 判定の一致 | 食い違いの位置より前の反応のうち、2 本の判定 (強化／非強化) が一致した数と、一致しなかった反応の id |
| C 強化子数 | `reinforcer_start` の行の数 |
| D 強化の時刻の差 | 2 本とも強化した反応について、原点からの強化の時刻の差 (ホスト − 機器、ミリ秒)。件数・最小・中央値・p95・最大 |
| E 反応から強化までの遅れ | 機器は OKL から出す。ホストは `--host-summary` の機器の `lat_us` を使う。ホストのログは反応と強化子に同じ時刻を付けるので、ログからは出ない |
| F 強化子の長さ | `reinforcer_end − reinforcer_start` (ミリ秒) |

2 本のログは時計も原点も違います。ホストのログの原点は `state_change IDLE RUNNING` の行 (`sync` で送った時刻) で、反応の時刻は `device_time` を使います。機器のログの原点はヘッダの `session_start` です。反応の後、次の反応の前に `reinforcer_start` の行があれば、その反応は強化されたと数えます。反応列が食い違った後の判定は、もう同じ入力に対する判定ではないので、B と D は食い違いの位置より前の反応だけで出します。FT・VT・RT では給餌器がいつでも動きうるので、ホストの数ミリ秒の遅れで次の反応の時刻が動くことがあり、その場合は、そこまでの判定が一致していても終了コードは 1 になります。強化子は直前の反応に付けるので、間に反応の無い 2 回の強化子は B では 1 回と数えます。D にはホストへの伝送と 2 つの時計の差が含まれ、給餌器のピンで測った値ではありません。p95 は補間せず、記録された値のどれかを返します。

`--device-summary` を付けると、機器の E をその `lat_us` に置き換えます。`--json` で結果を JSON で出します。A・B・C のどれかが食い違うと終了コードは 1、1 本目が `decision = "host"` でない・2 本目が `decision = "device"` でない・2 本の `dsl` が違うときは 2 です。同じ比較は `contingency_bench.hil_diff` の `load_okl` と `compare` でも使えます。

## 制限

- **オペランダム 1 つ・給餌器 1 つです。** 偽の実験箱がそうだからです。並立スケジュールはつないでいません。
- **`--realtime` は macOS だけで、効く保証はありません。** 時間制約スレッドは管理者権限なしで取れますが、計算時間を超えて動き続けたスレッドはカーネルが標準のポリシーへ戻します。macOS 以外では何もせず、実行はそのまま続きます。
