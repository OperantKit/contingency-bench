// Teensy 4.1 fake operant chamber for the experiment-io serial backend.
//
// Host mode (the host decides; the default):
//   device -> host: {"op":0,"ts":<s>,"kind":"response","seq":<n>}
//   host -> device: {"cmd": "reinforcer", "op": 0, "duration": <s>}
// Extra commands used only by the bring-up host script:
//   {"cmd":"sync","t":<host monotonic s>}  start pressing; ts are offset to the host clock
//   {"cmd":"stop"}                          stop pressing
//   {"cmd":"report"}                        dump latencies (us); see below
//   {"cmd":"proto","p":"rs","duration":<s>} speak the contingency-rs SerialApparatus protocol
//   {"cmd":"proto","p":"json"}              back to the experiment-io format (the default)
// contingency-rs SerialApparatus format (after proto rs; the control commands above stay JSON):
//   device -> host: R 0
//   host -> device: D <channel> <magnitude>  feeder on for the proto duration
//
// Device mode (the device decides with contingency-rs, linked from rust/):
//   {"cmd":"load","schedule":{"type":"VI","params":{"mean_interval":30,"seed":7}},
//    "reinforcer":{"op":0,"duration":<s>},"stop_after":{"reinforcers":<n>,"seconds":<s>}}
//       -> {"kind":"loaded","schedule":{...},"firmware":...} or {"kind":"error","code":
//          "unsupported_schedule"|"missing_seed"|"bad_params"|"bad_request",...}
//       schedule is the conformance-fixture {type, params}; random schedules need params.seed.
//   {"cmd":"probe","now":<s>,"event":null|{"operandum":"main",...}}  one step, no real time,
//       only before start  -> {"kind":"outcome","reinforced":...,"reinforcer":{...}}
//   {"cmd":"start"}  -> {"kind":"started","ts":<s>}; the schedule is reset, pressing begins
//   {"cmd":"stop"}   -> {"kind":"stopped","ts":<s>,"n_responses":<n>,"n_reinforcers":<n>}
//   events: response {op,ts,seq,reinforced}, reinforcer_start {op,ts,seq},
//           reinforcer_end {op,ts,seq}, stopped (also when stop_after is met)
//   Between presses the schedule is stepped without an event every kTickUs, so time-based
//   schedules (FT, VT, RT, limited hold) deliver on their own; such a reinforcer_start has
//   no response before it.
//   ts is the device clock in seconds (micros() extended to 64 bits, never reset);
//   seq goes up by 1 for every event line. "reinforcer" is refused with an error.
//
// Sync pulses for other recording devices, in either mode; off unless asked for:
//   {"cmd":"sync_pulse","mode":"random","interval":<s>,"width":<s>,"seed":<n>}  before the session
//   {"cmd":"sync_pulse","mode":"fixed","interval":<s>,"width":<s>}
//       -> {"kind":"sync_pulse_set",...,"pin":5} or {"kind":"error","code":
//          "bad_params"|"missing_seed"|"bad_state",...}
//   event: {"kind":"sync_pulse","id":<n>,"ts":<s>,"seq":<n>} at each onset; id counts from 1 and
//   ts is on the clock of the session's other lines.
//   The first onset is one interval after the start ("start" or "sync"). Random intervals are
//   uniform from 0.1 to 1.9 times interval. The settings are dropped when the session ends.
//
// report: {"kind":"report","n":<n>,"lat_us":[...]}. Host mode: press -> reinforcer command
// read. Device mode: press -> feeder on (the decision inside the Teensy).
//
// Pins: 2 = feeder (HIGH while the reinforcer is on), 3 = lever-press marker (1 ms pulse),
// 5 = sync pulses (LOW while there are none).
// The simulated subject presses every kPressPeriodUs, never while the feeder is on.

#include <Arduino.h>

#include "bench_decide.h"

static const uint8_t kFeederPin = 2;
static const uint8_t kPressPin = 3;
static const uint8_t kSyncPulsePin = 5;
static const uint32_t kPressPeriodUs = 300000;
static const uint32_t kPressPulseUs = 1000;
static const size_t kMaxLog = 2000;
static const uint32_t kTickUs = 1000;
static const double kSyncPulseMinWidthS = 0.001;
static const double kSyncPulseMaxIntervalS = 1000.0;  // 1.9 times it fits the signed difference
static const char* kFirmwareId = "contingency-bench-teensy41-contingency-rs";

static bool active = false;
static double sync_host_s = 0.0;
static uint32_t sync_us = 0;
static uint32_t next_press_us = 0;
static uint32_t press_pulse_start = 0;
static bool press_pulse_on = false;
static uint32_t seq = 0;
static uint32_t last_press_us = 0;
static bool awaiting_cmd = false;

static bool proto_rs = false;
static double rs_duration_s = 0.05;

static bool feeder_on = false;
static uint32_t feeder_start_us = 0;
static uint32_t feeder_len_us = 0;

static uint32_t lat_us[kMaxLog];
static size_t n_lat = 0;

static char line[1024];
static char reply[512];
static size_t line_len = 0;

// Device mode state.
static bool loaded = false;
static bool device_mode = false;  // a loaded schedule is running (between start and stopped)
static uint32_t next_tick_us = 0;
static double dev_duration_s = 0.05;
static long stop_reinforcers = -1;
static double stop_seconds = -1.0;
static double start_ts = 0.0;
static uint32_t n_responses = 0;
static uint32_t n_reinforcers = 0;

// Sync pulses.
enum SyncPulseMode { SYNC_PULSE_OFF, SYNC_PULSE_RANDOM, SYNC_PULSE_FIXED };
static SyncPulseMode sync_pulse_mode = SYNC_PULSE_OFF;
static bool sync_pulse_running = false;  // between the start and the end of a session
static uint32_t sync_pulse_interval_us = 0;
static uint32_t sync_pulse_width_us = 0;
static uint64_t sync_pulse_random = 0;
static uint32_t sync_pulse_next_us = 0;
static uint32_t sync_pulse_id = 0;
static bool sync_pulse_on = false;
static uint32_t sync_pulse_on_us = 0;

static uint32_t clock_hi = 0;
static uint32_t clock_last = 0;

static double device_s(uint32_t now_us) {
    if (now_us < clock_last) clock_hi++;
    clock_last = now_us;
    return ((double)clock_hi * 4294967296.0 + (double)now_us) / 1e6;
}

static double host_ts(uint32_t now_us) {
    return sync_host_s + (double)(uint32_t)(now_us - sync_us) / 1e6;
}

// Pointer to the value after "key": (spaces skipped), or nullptr.
static const char* value_of(const char* s, const char* key) {
    const char* p = strstr(s, key);
    if (!p) return nullptr;
    p = strchr(p + strlen(key), ':');
    if (!p) return nullptr;
    p++;
    while (*p == ' ') p++;
    return p;
}

static double field_number(const char* s, const char* key) {
    const char* p = value_of(s, key);
    return p ? atof(p) : -1.0;
}

static bool string_is(const char* s, const char* key, const char* text) {
    const char* p = value_of(s, key);
    if (!p || *p != '"') return false;
    const size_t n = strlen(text);
    return strncmp(p + 1, text, n) == 0 && p[1 + n] == '"';
}

static bool cmd_is(const char* s, const char* name) { return string_is(s, "\"cmd\"", name); }

static void emit_error(const char* code, const char* msg) {
    Serial.printf("{\"kind\":\"error\",\"code\":\"%s\",\"msg\":\"%s\",\"seq\":%lu}\n", code, msg,
                  (unsigned long)seq++);
}

static void emit_stopped(uint32_t now_us) {
    Serial.printf("{\"kind\":\"stopped\",\"ts\":%.6f,\"seq\":%lu,\"n_responses\":%lu,"
                  "\"n_reinforcers\":%lu}\n",
                  device_s(now_us), (unsigned long)seq++, (unsigned long)n_responses,
                  (unsigned long)n_reinforcers);
}

// SplitMix64, its upper 32 bits scaled to the range; SyncPulses.intervals_us() of
// experiment-io draws the same intervals.
static uint32_t sync_pulse_interval() {
    if (sync_pulse_mode == SYNC_PULSE_FIXED) return sync_pulse_interval_us;
    sync_pulse_random += 0x9E3779B97F4A7C15ull;
    uint64_t z = sync_pulse_random;
    z = (z ^ (z >> 30)) * 0xBF58476D1CE4E5B9ull;
    z = (z ^ (z >> 27)) * 0x94D049BB133111EBull;
    z ^= z >> 31;
    const uint32_t shortest = sync_pulse_interval_us / 10;
    const uint64_t span = 2ull * (sync_pulse_interval_us - shortest) + 1;
    return shortest + (uint32_t)(((z >> 32) * span) >> 32);
}

static void begin_sync_pulses(uint32_t now_us) {
    if (sync_pulse_mode == SYNC_PULSE_OFF) return;
    sync_pulse_running = true;
    sync_pulse_id = 0;
    sync_pulse_next_us = now_us + sync_pulse_interval();
}

// A pulse that is on ends at its time, in step_sync_pulses().
static void end_sync_pulses() {
    sync_pulse_running = false;
    sync_pulse_mode = SYNC_PULSE_OFF;
}

static void step_sync_pulses() {
    const uint32_t t = micros();
    if (sync_pulse_on) {
        if ((uint32_t)(t - sync_pulse_on_us) >= sync_pulse_width_us) {
            digitalWriteFast(kSyncPulsePin, LOW);
            sync_pulse_on = false;
        }
        return;
    }
    if (!sync_pulse_running || (int32_t)(t - sync_pulse_next_us) < 0) return;
    digitalWriteFast(kSyncPulsePin, HIGH);
    sync_pulse_on = true;
    sync_pulse_on_us = t;
    // From the time it was due, so that delays do not add up; after a stall that
    // would leave no room between two pulses, from now.
    const uint32_t interval = sync_pulse_interval();
    sync_pulse_next_us += interval;
    if ((int32_t)(sync_pulse_next_us - t) < (int32_t)(sync_pulse_width_us + sync_pulse_width_us / 2)) {
        sync_pulse_next_us = t + interval;
    }
    Serial.printf("{\"kind\":\"sync_pulse\",\"id\":%lu,\"ts\":%.6f,\"seq\":%lu}\n",
                  (unsigned long)++sync_pulse_id, device_mode ? device_s(t) : host_ts(t),
                  (unsigned long)seq++);
}

static void handle_sync_pulse(const char* s) {
    if (active || proto_rs) {
        emit_error("bad_state", "sync_pulse is set before a session, with the JSON lines");
        return;
    }
    const bool is_random = string_is(s, "\"mode\"", "random");
    const double interval = field_number(s, "\"interval\"");
    const double width = field_number(s, "\"width\"");
    if (!(is_random || string_is(s, "\"mode\"", "fixed")) ||
        !(width >= kSyncPulseMinWidthS && width <= kSyncPulseMaxIntervalS) ||
        !(interval >= kSyncPulseMinWidthS && interval <= kSyncPulseMaxIntervalS)) {
        emit_error("bad_params", "mode is random or fixed; width and interval are 0.001 to 1000 s");
        return;
    }
    const uint32_t interval_us = (uint32_t)(interval * 1e6 + 0.5);
    const uint32_t width_us = (uint32_t)(width * 1e6 + 0.5);
    if ((is_random ? interval_us / 10 : interval_us) < 2 * width_us) {
        emit_error("bad_params", "the shortest interval is less than two widths");
        return;
    }
    unsigned long long seed = 0;
    if (is_random) {
        const char* p = value_of(s, "\"seed\"");
        if (!p) {
            emit_error("missing_seed", "random sync pulses need a seed");
            return;
        }
        seed = strtoull(p, nullptr, 10);
        if (*p < '0' || *p > '9' || seed > 0xFFFFFFFFull) {
            emit_error("bad_params", "seed is a whole number from 0 to 4294967295");
            return;
        }
    }
    sync_pulse_mode = is_random ? SYNC_PULSE_RANDOM : SYNC_PULSE_FIXED;
    sync_pulse_interval_us = interval_us;
    sync_pulse_width_us = width_us;
    sync_pulse_random = seed;
    Serial.printf("{\"kind\":\"sync_pulse_set\",\"mode\":\"%s\",\"interval\":%.6f,\"width\":%.6f,",
                  is_random ? "random" : "fixed", interval_us / 1e6, width_us / 1e6);
    if (is_random) Serial.printf("\"seed\":%lu,", (unsigned long)seed);
    Serial.printf("\"pin\":%u}\n", (unsigned)kSyncPulsePin);
}

static void start_feeder(double dur, uint32_t now_us) {
    digitalWriteFast(kFeederPin, HIGH);
    feeder_on = true;
    feeder_start_us = now_us;
    feeder_len_us = (uint32_t)(dur * 1e6);
    if (awaiting_cmd && n_lat < kMaxLog) lat_us[n_lat++] = now_us - last_press_us;
    awaiting_cmd = false;
}

static const char* error_code(int rc) {
    switch (rc) {
        case BD_UNSUPPORTED: return "unsupported_schedule";
        case BD_BAD_PARAMS: return "bad_params";
        case BD_MISSING_SEED: return "missing_seed";
        case BD_NO_ROOM: return "no_room";
        default: return "bad_request";
    }
}

// emit_error() with the message of the last contingency-rs error, quotes and controls escaped.
static void emit_bd_error(int rc) {
    const char* m = bd_error();
    char msg[200];
    size_t k = 0;
    for (; m && *m && k < sizeof(msg) - 2; m++) {
        const char c = *m;
        if (c == '"' || c == '\\') msg[k++] = '\\';
        msg[k++] = (c >= 0 && c < 0x20) ? ' ' : c;
    }
    msg[k] = '\0';
    emit_error(error_code(rc), msg);
}

// Number `key` inside the object that follows `outer`, or -1.
static double nested_number(const char* s, const char* outer, const char* key) {
    const char* p = value_of(s, outer);
    return p && *p == '{' ? field_number(p, key) : -1.0;
}

static void handle_load(const char* s) {
    loaded = false;
    const int rc = bd_load(s, strlen(s));
    if (rc != BD_OK) {
        emit_bd_error(rc);
        return;
    }
    const double dur = nested_number(s, "\"reinforcer\"", "\"duration\"");
    dev_duration_s = dur >= 0 ? dur : 0.05;
    const double r = nested_number(s, "\"stop_after\"", "\"reinforcers\"");
    stop_reinforcers = r >= 1.0 ? (long)r : -1;
    stop_seconds = nested_number(s, "\"stop_after\"", "\"seconds\"");
    loaded = true;
    Serial.printf("{\"kind\":\"loaded\",\"schedule\":%s,\"firmware\":\"%s\"}\n", bd_schedule_json(),
                  kFirmwareId);
}

static void handle_probe(const char* s) {
    if (!loaded || device_mode) {
        emit_error("bad_state", "probe needs a loaded schedule and no running session");
        return;
    }
    const int rc = bd_probe(s, strlen(s), reply, sizeof(reply));
    if (rc != BD_OK) {
        emit_bd_error(rc);
        return;
    }
    Serial.print(reply);
    Serial.print("\n");
}

static void handle_start(uint32_t now_us) {
    if (!loaded) {
        emit_error("bad_state", "start needs a loaded schedule");
        return;
    }
    device_mode = true;
    active = true;
    proto_rs = false;
    n_lat = 0;
    seq = 0;
    n_responses = 0;
    n_reinforcers = 0;
    awaiting_cmd = false;
    bd_reset();  // probes before start must not carry into the session
    start_ts = device_s(now_us);
    Serial.printf("{\"kind\":\"started\",\"ts\":%.6f,\"seq\":%lu}\n", start_ts, (unsigned long)seq++);
    next_press_us = now_us + kPressPeriodUs;
    next_tick_us = now_us + kTickUs;
    begin_sync_pulses(now_us);
}

static void finish_device(uint32_t now_us) {
    active = false;
    device_mode = false;
    loaded = false;
    bd_unload();
    end_sync_pulses();
    emit_stopped(now_us);
}

static void handle_line(const char* s, uint32_t now_us) {
    if (cmd_is(s, "load")) {
        handle_load(s);
    } else if (cmd_is(s, "probe")) {
        handle_probe(s);
    } else if (cmd_is(s, "start")) {
        handle_start(now_us);
    } else if (cmd_is(s, "sync_pulse")) {
        handle_sync_pulse(s);
    } else if (device_mode && cmd_is(s, "stop")) {
        finish_device(now_us);
    } else if (device_mode && (cmd_is(s, "reinforcer") || (s[0] == 'D' && s[1] == ' '))) {
        emit_error("bad_state", "the device decides in device mode; reinforcer refused");
    } else if (s[0] == 'D' && s[1] == ' ') {
        start_feeder(rs_duration_s, now_us);
    } else if (strstr(s, "\"reinforcer\"")) {
        double dur = field_number(s, "\"duration\"");
        if (dur < 0) dur = 0.5;
        start_feeder(dur, now_us);
    } else if (strstr(s, "\"proto\"")) {
        proto_rs = strstr(s, "\"rs\"") != nullptr;
        const double dur = field_number(s, "\"duration\"");
        if (dur >= 0) rs_duration_s = dur;
        if (proto_rs) end_sync_pulses();  // that format has no line for a pulse
    } else if (strstr(s, "\"sync\"")) {
        sync_host_s = field_number(s, "\"t\"");
        sync_us = now_us;
        active = true;
        device_mode = false;
        n_lat = 0;
        seq = 0;
        next_press_us = now_us + kPressPeriodUs;
        begin_sync_pulses(now_us);
    } else if (strstr(s, "\"stop\"")) {
        active = false;
        end_sync_pulses();
    } else if (strstr(s, "\"report\"")) {
        Serial.printf("{\"kind\":\"report\",\"n\":%u,\"lat_us\":[", (unsigned)n_lat);
        for (size_t i = 0; i < n_lat; i++) Serial.printf(i ? ",%lu" : "%lu", (unsigned long)lat_us[i]);
        Serial.print("]}\n");
    }
}

static void device_reinforce() {
    start_feeder(dev_duration_s, micros());
    n_reinforcers++;
}

static void emit_reinforcer_start() {
    Serial.printf("{\"kind\":\"reinforcer_start\",\"op\":0,\"ts\":%.6f,\"seq\":%lu}\n",
                  device_s(feeder_start_us), (unsigned long)seq++);
}

// A press in device mode: decide, turn the feeder on first, then report the events.
static void device_press(uint32_t t) {
    n_responses++;
    BdOutcome out;
    const int rc = bd_step(device_s(t), true, &out);
    const bool reinforced = rc == BD_OK && out.reinforced;
    if (reinforced) device_reinforce();
    Serial.printf("{\"kind\":\"response\",\"op\":0,\"ts\":%.6f,\"seq\":%lu,\"reinforced\":%s}\n",
                  device_s(t), (unsigned long)seq++, reinforced ? "true" : "false");
    if (rc != BD_OK) emit_bd_error(rc);
    if (reinforced) emit_reinforcer_start();
}

// No response: let time-based schedules deliver on their own.
static void device_tick(uint32_t t) {
    BdOutcome out;
    const int rc = bd_step(device_s(t), false, &out);
    if (rc != BD_OK) {
        emit_bd_error(rc);
        return;
    }
    if (out.reinforced) {
        device_reinforce();
        emit_reinforcer_start();
    }
}

void setup() {
    pinMode(kFeederPin, OUTPUT);
    pinMode(kPressPin, OUTPUT);
    pinMode(kSyncPulsePin, OUTPUT);
    digitalWriteFast(kFeederPin, LOW);
    digitalWriteFast(kPressPin, LOW);
    digitalWriteFast(kSyncPulsePin, LOW);
    Serial.begin(115200);
}

void loop() {
    const uint32_t now = micros();
    device_s(now);
    step_sync_pulses();

    while (Serial.available()) {
        char c = (char)Serial.read();
        if (c == '\n') {
            line[line_len] = '\0';
            handle_line(line, micros());
            line_len = 0;
        } else if (line_len < sizeof(line) - 1) {
            line[line_len++] = c;
        }
    }

    // Re-read the clock: handle_line() may have started the feeder after `now` was taken,
    // and `now - feeder_start_us` would wrap to a huge value and end the pulse at once.
    const uint32_t t_off = micros();
    if (feeder_on && (uint32_t)(t_off - feeder_start_us) >= feeder_len_us) {
        digitalWriteFast(kFeederPin, LOW);
        feeder_on = false;
        if (device_mode) {
            Serial.printf("{\"kind\":\"reinforcer_end\",\"op\":0,\"ts\":%.6f,\"seq\":%lu}\n",
                          device_s(t_off), (unsigned long)seq++);
            if (stop_reinforcers > 0 && (long)n_reinforcers >= stop_reinforcers) {
                finish_device(t_off);
            }
        }
    }
    if (press_pulse_on && (uint32_t)(now - press_pulse_start) >= kPressPulseUs) {
        digitalWriteFast(kPressPin, LOW);
        press_pulse_on = false;
    }
    if (device_mode && stop_seconds > 0 && device_s(micros()) - start_ts >= stop_seconds &&
        !feeder_on) {
        finish_device(micros());
    }

    if (device_mode && !feeder_on && (int32_t)(micros() - next_tick_us) >= 0) {
        const uint32_t t = micros();
        device_tick(t);
        next_tick_us = t + kTickUs;
    }

    if (active && !feeder_on && (int32_t)(now - next_press_us) >= 0) {
        const uint32_t t = micros();
        digitalWriteFast(kPressPin, HIGH);
        press_pulse_on = true;
        press_pulse_start = t;
        last_press_us = t;
        awaiting_cmd = true;
        if (device_mode) {
            device_press(t);
        } else if (proto_rs) {
            Serial.print("R 0\n");
            seq++;
        } else {
            Serial.printf("{\"op\":0,\"ts\":%.6f,\"kind\":\"response\",\"seq\":%lu}\n",
                          host_ts(t), (unsigned long)seq++);
        }
        next_press_us = t + kPressPeriodUs;
    }
}
