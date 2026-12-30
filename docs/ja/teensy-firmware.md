# Teensy 4.1 の偽の実験箱

:gb: [English](../en/teensy-firmware.md)

`firmware/teensy41/` は [Teensy 4.1](https://www.pjrc.com/store/teensy41.html) で動く偽のオペラント箱です。模擬の被験体が 300 ms ごとに反応し、基板は experiment-io の serial backend (`SerialOperandum` / `SerialReinforcer`) と同じ 1 行 1 JSON の取り決めで話すので、ホストのセッションを本物の USB シリアルで回せます。2 本の端子をロジックアナライザで記録すると、反応から強化子までの遅れを確かめられます。

## 配線

Teensy からロジックアナライザへの線は 3 本です。

| Teensy 4.1 | ロジックアナライザ | 信号 |
|---|---|---|
| 2 番 | CH1 | 給餌器: 強化子の提示中は HIGH |
| 3 番 | CH2 | 反応の目印: 反応ごとに 1 ms の HIGH パルス |
| GND | GND | 共通のグラウンド |
| 5 番 (任意) | CH4 | [同期パルス](hil-sessions.md#同期パルス): 入れない限り LOW |

![Teensy 4.1 の 2 番・3 番・GND をロジックアナライザの CH1・CH2・GND に、5 番を CH4 につなぐ配線図](../assets/teensy41-wiring.svg)

USB 端子を左に向けると、下の辺の端子は左から GND、0、1、2、3、…、12 です。Teensy とアナライザは別々のパソコンにつないでもかまいません。その場合、GND の線で 2 台のパソコンのグラウンドがつながります。

## 書き込み

[PlatformIO](https://platformio.org/) を入れた環境で:

```bash
cd firmware/teensy41
pio run              # ビルドのみ
pio run -t upload    # ビルドして書き込む（teensy-cli）
```

ボード上の強化の判定は `firmware/teensy41/rust/` の Rust の crate（bench-decide）が行います。この crate の試験はボード無しでパソコンの上で走ります。試験は `src/main.cpp` が使う C API（`bd_load`・`bd_step`・`bd_reset`・`bd_unload`・`bd_schedule_json`・`bd_error`）を、FR・FI・CRF・EXT・seed つきの VI の `load` 行と、壊れた行・断られる行で呼びます。

```bash
cd firmware/teensy41/rust
cargo test                                                # パソコン上の試験
cargo build --release --target thumbv7em-none-eabihf      # pio がリンクするライブラリ
```

パソコンの上の `cargo test` は、contingency-rs を機器用の `c-runtime`（C ライブラリのメモリ確保と panic の処理）でなく `std` で組みます。2 つのビルドは浮動小数の関数・ハッシュ・seed の無い乱数スケジュールの乱数源が違うので、試験で読み込む乱数のスケジュールには必ず seed を付けます。機器用のビルドには、cargo が使う toolchain にこの target が入っている必要があります（`rustup target add thumbv7em-none-eabihf`）。

同じ C API に、生成した入力を流す fuzz の試験もあります。入力は `load` 行（普通の値と端の値を持つ妥当なスケジュール・壊した行・それ以外の JSON・任意のバイト列・深い入れ子）と、その後の `bd_step`・`bd_probe`・`bd_reset`・`bd_unload` の呼び出しです。入力は 1 つずつ別のプロセスで走り、呼び出しが決めた時間の中で戻らないときと、ヒープを 1 MiB より多く求めたとき（ボードは 0.5 MB）は、そのプロセスを止めます。

```bash
cd firmware/teensy41/rust
cargo test fuzz_campaign -- --ignored --nocapture         # 10 分、または 1,000,000 入力
```

見つかった物を 1 種類ずつ、ソースの行と、見つかった中で最も小さい入力を付けて表示します。`src/fuzz/known.rs` の入力は、今は失敗し、まだ直っていない物です。最初に走り、試験は、それで説明できない物（同じ種類の失敗が同じソースの行で起きた物、行が分からなければ同じスケジュールの型の物、は説明できると数えます）が見つかったときだけ失敗します。`cargo test known -- --ignored` はそれだけを走らせます。通るはずの種の行は、毎回の `cargo test` で走ります。CI は、固定した seed で 30 秒だけ走らせます。`BD_FUZZ_SECS`・`BD_FUZZ_CASES`・`BD_FUZZ_JOBS`・`BD_FUZZ_SEED` で、長さ・プロセスの数・乱数の seed を変えます。`BD_FUZZ_REPLAY='<入力>'` は、表示された入力 1 つをもう一度走らせます。`--release` を付けると、整数のあふれは panic でなく、ボードと同じように回り込みます（ソースの行を出すには `CARGO_PROFILE_RELEASE_DEBUG=line-tables-only` を付けます）。何も見つからなくても、生成しなかった入力については何も言えません。パソコンのスタックの大きさはボードと違い、1 MiB の上限はボードのメモリ確保そのものではありません。

## パソコン向けのビルド（ボード無し）

`firmware/teensy41/host/` は、同じ `src/main.cpp` を bench-decide と一緒に、パソコンで動く実行ファイルに組みます。cargo と C++17 のコンパイラ（`CXX`、既定は `c++`）が要ります。`build.sh` は実行ファイルのパスを出力します。標準入力がボードの受け取る行、標準出力がボードの送る行です。

```bash
cd firmware/teensy41
fw="$(host/build.sh)"
"$fw" <<'EOF'
{"cmd":"load","schedule":{"type":"FR","params":{"n":3}},"reinforcer":{"op":0,"duration":0.05}}
{"cmd":"probe","now":0.1,"event":{"operandum":"main"}}
{"cmd":"probe","now":0.2,"event":{"operandum":"main"}}
{"cmd":"probe","now":0.3,"event":{"operandum":"main"}}
EOF
```

`loaded` の行が 1 つと `outcome` の行が 3 つ返り、3 つ目だけが `"reinforced":true` です。

`micros()` はパソコンの単調な時計で、標準入力が終わるとプログラムも終わります。次の 3 つのオプションで変えられます。

| オプション | 意味 |
|---|---|
| `--virtual-clock` | `micros()` が `loop()` 1 回ごとに決まった刻みだけ進みます。時計が進み始める前に標準入力を最後まで読むので、同じ入力からは同じ出力が出ます。セッションの途中で行を届けることはできません。刻みは 100 µs で、`--step-us N`（1〜1000）で変えられます |
| `--loops-after-eof N` | `--virtual-clock` のとき、標準入力が終わった後に `loop()` を呼ぶ回数（既定 0）。100 µs を 40000 回でセッション 4 秒分です |
| `--pins` | 端子の変化を 1 つずつ標準エラーに `{"pin":<n>,"value":<0 か 1>,"us":<micros()>}` の形で書きます |

パソコン向けのビルドで動かせるのは、ファームウェアの取り決め・状態・判定です。ボードの遅れ、USB シリアル、電気的な出力は分かりません。機器用のビルドとは次の点も違います。contingency-rs を `std` で組みます（JSON のキーの並びもそのまま残ります）。Rust は dev プロファイルで組むので、整数があふれるとプログラムが止まります。`long` と `size_t` の幅が違うことがあります。

## 既知の制約

- **macOS は、新しくつながったアクセサリごとに接続の許可を求めます。** Teensy をつなぎ直すたび (書き込み中の再接続を含む) に「アクセサリの接続を許可しますか」が出ることがあり、許可されるまで書き込みは `Operation not permitted` や `Unable to open device` で失敗します。出ないようにするには、システム設定 → プライバシーとセキュリティ → アクセサリ → 「アクセサリの接続を許可」を「ロック解除時に自動的に許可」にします ([Apple のサポート記事](https://support.apple.com/en-us/102282))。
- **時間切れになった書き込みは、`teensy_loader_cli` が基板をつかんだまま残ることがあります。** 次の書き込みの前に、残ったプロセス (`pgrep -fl teensy_loader`) を止めます。
- **Teensy の時計とホストの時計は合っていません。** `sync` で機器の原点をホストの時刻にそろえますが、その後は 2 つの時計を合わせ続けないので、ホストが命令を書いてから機器が受け取るまでの遅れは片側だけでは読めません。アナライザと機器の report が測るのは、機器の側で起きることだけです。
