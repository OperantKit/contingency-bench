# シリアルの取り決め

:gb: [English](../en/serial-protocol.md)

USB シリアルの上で、両方向とも 1 行に JSON を 1 つ送ります。

| 向き | 行 | 意味 |
|---|---|---|
| 機器 → ホスト | `{"op":0,"ts":<s>,"kind":"response","seq":<n>}` | 操作体 0 への反応。`ts` は最後の `sync` で渡されたホストの時計での秒、`seq` は 0 から数える |
| ホスト → 機器 | `{"cmd": "reinforcer", "op": 0, "duration": <s>}` | 給餌器 (2 番) を `duration` 秒 ON にする (無ければ 0.5) |
| ホスト → 機器 | `{"cmd":"sync","t":<s>}` | 反応を始める。`t` はいまのホストの時計で、以後の `ts` は `t` に Teensy の経過時間を足した値。遅れの記録を消す |
| ホスト → 機器 | `{"cmd":"stop"}` | 反応を止める |
| ホスト → 機器 | `{"cmd":"report"}` | `{"kind":"report","n":<n>,"lat_us":[...]}` を返す。強化子の命令ごとに、直前の反応から命令が届くまでのマイクロ秒 (最大 2000 件) |
| ホスト → 機器 | `{"cmd":"proto","p":"rs","duration":<s>}` | セッションの行を [contingency-rs](https://github.com/OperantKit/contingency-rs) のシリアル接続の形式 (下記) に切り替える。`D` の行で給餌器を `duration` 秒 ON にする (指定するまでは 0.05)。`{"cmd":"proto","p":"json"}` で戻す |
| ホスト → 機器 | `{"cmd":"sync_pulse",...}` | 次のセッションで同期パルスを出す ([同期パルスの行](#同期パルスの行))。`sync` とは別の命令 |

`proto rs` の後は、反応は `R 0` の行になり、機器は `D <channel> <magnitude>` を強化子の命令として受け取ります (`sync`・`stop`・`report`・`proto` は JSON のまま)。report は両方の形式で同じに測るので、同じ基板で Python のホストと Rust のホストを比べられます。`R` の行は機器の時刻を持ちません。

模擬の被験体は、給餌器が ON の間は反応しません。次の反応は前の反応の 300 ms 後です。

## 機器での判定の行

Teensy が判定するセッション ([機器での判定](hil-sessions.md#機器での判定)) では、`sync` と `reinforcer` の代わりに次の命令を使います。

| 命令 | 引数 | 応答 | 誤りの code |
|---|---|---|---|
| `{"cmd":"load",...}` | `"schedule":{"type":...,"params":{...}}` (必須)。例: `{"type":"VI","params":{"mean_interval":30,"seed":7}}`。`"reinforcer":{"op":0,"duration":<s>}`: 給餌器を ON にする長さ (無ければ 0.05)。`op` は読まない。`"stop_after":{"reinforcers":<n>,"seconds":<s>}`: n 回目の強化子の後に給餌器が OFF になったとき、または `s` 秒が過ぎて給餌器が OFF のときにセッションを終える。値が無ければその上限は無い | `{"kind":"loaded","schedule":{...},"firmware":<名前>}`。`schedule` は受け取った物、`firmware` は `contingency-bench-teensy41-contingency-rs` | `unsupported_schedule`・`missing_seed`・`bad_params`・`bad_request`。誤りの後は、スケジュールが読み込まれていない状態になる |
| `{"cmd":"probe","now":<s>,"event":...}` | `now` (必須): この 1 手の時刻。`event`: 反応が無ければ `null`、あれば `{"operandum":"main","time":<s>}` | `{"kind":"outcome","reinforced":false}`、または `{"kind":"outcome","reinforced":true,"reinforcer":{"label":...,"magnitude":...,"time":<s>}}`。スケジュールがその 1 手について知らせることがあるときは、どちらにも `"meta":{...}` が付く (例: `"meta":{"timeout_started":true}`)。値は contingency-py の conformance の fixture と同じ真偽値・数・文字列で、リストは含めない。読み込んだスケジュールを、待たずに、給餌器も動かさずに 1 手進める。`load` と `start` の間で使う | `bad_state`・`bad_request`・`no_room` |
| `{"cmd":"start"}` | なし | `{"kind":"started","ts":<s>,"seq":0}`。スケジュールを `load` の直後の状態に戻し、遅れの記録を消し、`proto rs` の後でもセッションの行を JSON にして、反応を始める | `bad_state` |
| `{"cmd":"stop"}` | なし | 機器が判定するセッションの間は `{"kind":"stopped",...}` (下記)。それ以外では反応を止めるだけで、応答は無い。`stopped` の後、次のセッションにはもう一度 `load` が要る | なし |

機器が判定するセッションの間、`reinforcer` の命令と `D` の行は `bad_state` で断られます。`report` は上の表と同じですが、`lat_us` は給餌器が ON になるまでの値です。

| 機器からの行 | 意味 |
|---|---|
| `{"kind":"response","op":0,"ts":<s>,"seq":<n>,"reinforced":<bool>}` | 反応と、機器がそれを強化したか |
| `{"kind":"reinforcer_start","op":0,"ts":<s>,"seq":<n>}` | 給餌器が ON になった。強化された反応の次に出る。FT・VT・RT では反応なしに出ることがある |
| `{"kind":"reinforcer_end","op":0,"ts":<s>,"seq":<n>}` | 給餌器が OFF になった |
| `{"kind":"stopped","ts":<s>,"seq":<n>,"n_responses":<n>,"n_reinforcers":<n>}` | `stop_after` か `stop` でセッションが終わった |
| `{"kind":"error","code":<code>,"msg":<文>,"seq":<n>}` | 命令、または動いているスケジュールの 1 手が失敗した |

`ts` は機器の時計の秒で、`start` では 0 に戻りません。`seq` は `started` で 0 になり、`started`・`response`・`reinforcer_start`・`reinforcer_end`・`stopped`・`error` の行ごとに 1 増えます。`loaded`・`outcome`・`report` には `seq` がありません。

| 誤りの code | 原因 |
|---|---|
| `unsupported_schedule` | スケジュールの中の `type` が contingency-rs のスケジュールの型でない |
| `missing_seed` | 乱数を使うスケジュールに `params.seed` が無い |
| `bad_params` | スケジュールに `type` が無い、パラメータが足りない、または構築で断られる値がある |
| `bad_request` | 行が JSON でない (1023 バイトより後ろは切り捨てられる)、`load` に `schedule` が無い、`probe` の `now` に数が無い、またはスケジュールの 1 手が失敗した (前の手より前の `now` など) |
| `no_room` | `outcome` の行が機器の領域 (512 バイト) に入らない |
| `bad_state` | スケジュールが読み込まれていない、またはセッションの間の `probe`、スケジュールが読み込まれていない `start`、機器が判定するセッションの間の強化子の命令 |

## 同期パルスの行

`sync_pulse` は、どちらが判定するときも、セッションの前に送ります。`sync` の前、または `start` の前です (`load` の前でも後でもよい)。設定はセッションが終わると消え、`stop` でも消えるので、パルスを出すセッションごとに命令が要ります。命令が無ければ、基板はパルスを出さず、下の行も送りません。

| 引数 | 意味 |
|---|---|
| `mode` | `"random"`: `interval` の 0.1〜1.9 倍の一様分布から間隔を引く。`"fixed"`: いつも `interval` |
| `interval` | 立ち上がりから次の立ち上がりまでの秒数。0.001〜1000。最も短い間隔 (`"random"` では `interval` の 0.1 倍) は幅の 2 倍以上でなければならない |
| `width` | パルスが HIGH の秒数。0.001 以上 |
| `seed` | 0〜4294967295 の整数。`"random"` のときだけ使う。同じシードなら同じ間隔になり、experiment-io の `SyncPulses.intervals_us()` とも同じ |

どれも必須です。応答は、設定に端子の番号を付けて返す `{"kind":"sync_pulse_set","mode":"random","interval":5.000000,"width":0.050000,"seed":7,"pin":5}` か、`error` です。`error` の code は `bad_params`・`missing_seed`・`bad_state` (セッションの間、またはパルスの行を持たない `proto rs` の後) です。

最初のパルスは、開始から間隔 1 つ分の後に出ます。立ち上がりのたびに、基板は `{"kind":"sync_pulse","id":<n>,"ts":<s>,"seq":<n>}` を送ります。`id` は 1 から数え、`ts` はセッションのほかの行と同じ時計、`seq` もほかの行と続きの番号です。次の立ち上がりは、前のパルスの予定の時刻から数えるので、遅れは積み重なりません。止まっていた時間が長く、次のパルスの余地が無いときは、遅れて出たパルスから数え直します。セッションの終わりに HIGH だったパルスも、幅のとおりに出し終えます。
