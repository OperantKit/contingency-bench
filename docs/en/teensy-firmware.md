# The fake chamber on a Teensy 4.1

:jp: [日本語版](../ja/teensy-firmware.md)

`firmware/teensy41/` is a fake operant chamber for a [Teensy 4.1](https://www.pjrc.com/store/teensy41.html). A simulated subject responds every 300 ms, and the board speaks the line-delimited JSON of the experiment-io serial backend (`SerialOperandum` / `SerialReinforcer`), so a host session can run against real USB serial. Two pins can be recorded with a logic analyzer to check the latency from a response to the reinforcer.

## Wiring

Three wires from the Teensy to a logic analyzer:

| Teensy 4.1 | Logic analyzer | Signal |
|---|---|---|
| pin 2 | CH1 | Feeder: HIGH while the reinforcer is on |
| pin 3 | CH2 | Response marker: a 1 ms HIGH pulse at each response |
| GND | GND | Common ground |
| pin 5 (optional) | CH4 | [Sync pulses](hil-sessions.md#sync-pulses): LOW unless they are turned on |

![Teensy 4.1 pins 2, 3 and GND wired to logic analyzer CH1, CH2 and GND, and pin 5 to CH4](../assets/teensy41-wiring.svg)

With the USB connector to the left, the bottom row of pins is, from the left, GND, 0, 1, 2, 3, ... 12. The Teensy and the analyzer may be connected to different computers; the GND wire then joins the two computers' grounds.

## Build and upload

With [PlatformIO](https://platformio.org/) installed:

```bash
cd firmware/teensy41
pio run              # build only
pio run -t upload    # build and upload (teensy-cli)
```

The reinforcement decisions on the board come from the Rust crate in `firmware/teensy41/rust/` (bench-decide). Its tests run on the computer, without the board: they call the C API that `src/main.cpp` uses (`bd_load`, `bd_step`, `bd_reset`, `bd_unload`, `bd_schedule_json`, `bd_error`) with FR, FI, CRF, EXT and seeded VI `load` lines, and with broken or refused ones.

```bash
cd firmware/teensy41/rust
cargo test                                                # host tests
cargo build --release --target thumbv7em-none-eabihf      # the library pio links
```

On the computer, `cargo test` builds contingency-rs with `std` instead of the device's `c-runtime` (allocator and panic handler from the C library). The two builds differ in the float functions, the hash and the random source of unseeded schedules, so the tests give every random schedule they load a seed. The device build needs the target in the toolchain cargo runs (`rustup target add thumbv7em-none-eabihf`).

A fuzz campaign runs generated inputs on the same C API: a `load` line (valid schedules with ordinary and edge parameters, damaged lines, other JSON, any bytes, deep nesting) and the `bd_step`, `bd_probe`, `bd_reset` and `bd_unload` calls after it. Each input runs in a separate process, which is stopped when a call does not return in time or asks for more than 1 MiB of heap (the board has 0.5 MB).

```bash
cd firmware/teensy41/rust
cargo test fuzz_campaign -- --ignored --nocapture         # 10 minutes or 1,000,000 inputs
```

It prints every distinct finding with the source line and the smallest input found. The inputs in `src/fuzz/known.rs` go wrong and are not fixed yet: they run first, and the campaign fails only on a finding they do not explain (the same kind of failure at the same source line, or, without a source line, of the same schedule types). `cargo test known -- --ignored` runs them alone; the seed lines, which must pass, run in every `cargo test`. CI runs 30 seconds of the campaign with a fixed seed. `BD_FUZZ_SECS`, `BD_FUZZ_CASES`, `BD_FUZZ_JOBS` and `BD_FUZZ_SEED` change the length, the number of processes and the random seed; `BD_FUZZ_REPLAY='<input>'` runs one printed input again. With `--release`, integer overflow wraps as it does on the board instead of panicking (set `CARGO_PROFILE_RELEASE_DEBUG=line-tables-only` to keep the source lines). A campaign without findings says nothing about inputs it did not generate, the host stack differs from the board's, and the 1 MiB limit is not the board's allocator.

## Host build (without the board)

`firmware/teensy41/host/` builds the same `src/main.cpp`, with bench-decide, into an executable for the computer. It needs cargo and a C++17 compiler (`CXX`, default `c++`). `build.sh` prints the path of the executable; standard input takes the lines the board receives, and standard output gives the lines it sends:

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

The answer is one `loaded` line and three `outcome` lines; only the third has `"reinforced":true`.

`micros()` is the computer's monotonic clock, and the program ends when standard input ends. Three options change this:

| Option | Meaning |
|---|---|
| `--virtual-clock` | `micros()` advances by a fixed step after each `loop()`. All of standard input is read before the clock first advances, so the same input gives the same output; a line cannot arrive in the middle of a session. The step is 100 µs, or `--step-us N` (1 to 1000) |
| `--loops-after-eof N` | With `--virtual-clock`: the number of `loop()` calls after the end of standard input (default 0). 40000 calls of 100 µs are 4 s of a session |
| `--pins` | Write each pin change to standard error as `{"pin":<n>,"value":<0 or 1>,"us":<micros()>}` |

The host build runs the firmware's protocol, state and decisions. It does not show the board's latency, its USB serial or its electrical output, and it differs from the device build: contingency-rs is built with `std` (which also keeps the keys of a JSON object in their order), Rust is built with the dev profile, where an integer overflow stops the program, and `long` and `size_t` can have another width.

## Known constraints

- **macOS asks to allow each new accessory connection.** Each time the Teensy is plugged in again (including the re-enumeration during an upload), macOS may show "Allow accessory to connect?". Until it is allowed, uploading fails with `Operation not permitted` or `Unable to open device`. To avoid the prompt, set System Settings → Privacy & Security → Accessories → "Allow accessories to connect" to "Automatically allow when unlocked" ([Apple Support](https://support.apple.com/en-us/102282)).
- **A timed-out upload can leave `teensy_loader_cli` holding the board.** Stop the leftover process (`pgrep -fl teensy_loader`) before the next upload.
- **The Teensy's clock and the host's are not aligned.** `sync` sets the device's origin to the host's time, the two clocks are not kept together after that, and the latency from the host writing a command to the device receiving it cannot be read from one side. The analyzer and the device report measure only what happens at the device.
