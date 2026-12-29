//! Generated inputs.

use super::input::{Input, Op};
use super::{seeds, LINE_MAX};

use proptest::collection::vec;
use proptest::prelude::*;
use proptest::sample::select;
use proptest::strategy::Union;
use serde_json::{json, Map, Value};

/// A real-valued parameter: ordinary, at the edges, or any finite value.
fn real() -> BoxedStrategy<Value> {
    prop_oneof![
        6 => (0.01f64..100.0).prop_map(|x| json!(x)),
        3 => select(vec![
            0.0, -0.0, -1.0, 5e-324, 1e-300, 1e-9, 1e-3, 0.5, 1.0, 1e9, 1e15, 1e19, 1e300, f64::MAX,
        ])
        .prop_map(|x| json!(x)),
        2 => (-12f64..12.0).prop_map(|e| json!(10f64.powf(e))),
        1 => any::<f64>().prop_filter("finite", |x| x.is_finite()).prop_map(|x| json!(x)),
        1 => odd(),
    ]
    .boxed()
}

/// A count parameter.
fn count() -> BoxedStrategy<Value> {
    prop_oneof![
        12 => (0u64..20).prop_map(|x| json!(x)),
        1 => select(vec![
            255, 256, 100_000, u64::from(u32::MAX) - 1, u64::from(u32::MAX), 1 << 32, 1 << 53,
            (1 << 63) - 1, 1 << 63, u64::MAX,
        ])
        .prop_map(|x| json!(x)),
        1 => any::<u64>().prop_map(|x| json!(x)),
        1 => odd(),
    ]
    .boxed()
}

/// A value of the wrong JSON type.
fn odd() -> BoxedStrategy<Value> {
    select(vec![json!(null), json!("x"), json!(true), json!(-1), json!([]), json!({}), json!(1.5)]).boxed()
}

fn object(fields: Vec<(&'static str, BoxedStrategy<Value>)>) -> BoxedStrategy<Value> {
    let (keys, values): (Vec<_>, Vec<_>) = fields.into_iter().unzip();
    // One in sixteen fields is left out.
    (values, vec(0u8..16, keys.len()))
        .prop_map(move |(values, keep)| {
            let kept = keys.iter().zip(values).zip(keep).filter(|(_, k)| *k != 15);
            Value::Object(kept.map(|((k, v), _)| ((*k).to_string(), v)).collect::<Map<_, _>>())
        })
        .boxed()
}

fn spec(ty: &'static str, fields: Vec<(&'static str, BoxedStrategy<Value>)>) -> BoxedStrategy<Value> {
    object(fields).prop_map(move |p| json!({"type": ty, "params": p})).boxed()
}

fn text(options: &[&'static str]) -> BoxedStrategy<Value> {
    select(options.to_vec()).prop_map(|s| json!(s)).boxed()
}

fn seed() -> BoxedStrategy<Value> {
    any::<u64>().prop_map(|x| json!(x)).boxed()
}

fn atomic() -> BoxedStrategy<Value> {
    Union::new(vec![
        spec("FR", vec![("n", count())]),
        spec("CRF", vec![]),
        spec("EXT", vec![]),
        spec("VR", vec![("mean", real()), ("n_intervals", count()), ("seed", seed())]),
        spec("RR", vec![("probability", real()), ("seed", seed())]),
        spec("FI", vec![("interval", real())]),
        spec("VI", vec![("mean_interval", real()), ("n_intervals", count()), ("seed", seed())]),
        spec("RI", vec![("mean_interval", real()), ("seed", seed())]),
        spec("FT", vec![("interval", real())]),
        spec("VT", vec![("mean_interval", real()), ("n_intervals", count()), ("seed", seed())]),
        spec("RT", vec![("mean_interval", real()), ("seed", seed())]),
        spec("DeltaP", vec![("interval", real()), ("p_r", real()), ("p_nor", real()), ("seed", seed())]),
        spec(
            "ProbabilisticReversal",
            vec![
                ("high_probability", real()),
                ("low_probability", real()),
                ("criterion", count()),
                ("max_reversals", count()),
                ("iti", real()),
                ("choice_timeout", real()),
                ("nonreinforcement_timeout", real()),
                ("omission_timeout", real()),
                ("seed", seed()),
            ],
        ),
        spec("DRO", vec![("interval", real()), ("dro_type", text(&["resetting", "momentary"]))]),
        spec("DRL", vec![("interval", real())]),
        spec("DRH", vec![("response_count", count()), ("time_window", real())]),
        spec(
            "Percentile",
            vec![
                ("target", text(&["irt"])),
                ("rank", count()),
                ("window", count()),
                ("direction", text(&["above", "below"])),
            ],
        ),
        spec("Lag", vec![("n", count()), ("length", count())]),
        spec(
            "ProgressiveRatio",
            vec![
                ("step", text(&["arithmetic", "geometric", "richardson_roberts"])),
                ("start", count()),
                ("step_size", count()),
                ("ratio", real()),
            ],
        ),
        spec("InterlockingSchedule", vec![("initial_ratio", count()), ("decay_time", real())]),
        spec(
            "AdjustingSchedule",
            vec![
                ("target", text(&["ratio", "interval"])),
                ("start", real()),
                ("step", real()),
                ("minimum", real()),
                ("maximum", real()),
            ],
        ),
        spec(
            "Sidman",
            vec![
                ("shock_shock_interval", real()),
                ("response_shock_interval", real()),
                ("shock_magnitude", real()),
            ],
        ),
        spec(
            "DiscriminatedAvoidance",
            vec![("warning_duration", real()), ("iti", real()), ("shock_magnitude", real())],
        ),
        spec("Escape", vec![("trial_duration", real()), ("iti", real()), ("shock_magnitude", real())]),
        spec(
            "MatchingToSample",
            vec![
                ("n_comparisons", count()),
                ("sample_duration", real()),
                ("choice_timeout", real()),
                ("iti", real()),
                ("correction", correction()),
                ("seed", seed()),
            ],
        ),
        spec(
            "GoNoGo",
            vec![("go_probability", real()), ("response_window", real()), ("iti", real()), ("seed", seed())],
        ),
    ])
    .boxed()
}

fn correction() -> BoxedStrategy<Value> {
    prop_oneof![
        Just(json!(null)),
        Just(json!({"mode": "unlimited"})),
        count().prop_map(|n| json!({"mode": "bounded", "limit": n})),
    ]
    .boxed()
}

fn trial_types() -> BoxedStrategy<Value> {
    let name = || text(&["main", "a", "b", ""]);
    let one = (name(), name(), vec(name(), 0..3))
        .prop_map(|(s, c, cs)| json!({"sample": s, "correct": c, "comparisons": cs}));
    prop_oneof![Just(json!(null)), vec(one, 0..3).prop_map(Value::Array)].boxed()
}

/// Schedules that hold other schedules.
fn compound(inner: BoxedStrategy<Value>) -> BoxedStrategy<Value> {
    let s = || inner.clone();
    let list = || vec(inner.clone(), 0..4).prop_map(Value::Array).boxed();
    let keyed = || {
        vec((select(vec!["main", "b", "c"]), inner.clone()), 0..4)
            .prop_map(|kv| Value::Object(kv.into_iter().map(|(k, v)| (k.to_string(), v)).collect()))
            .boxed()
    };
    let maybe = || prop_oneof![Just(json!(null)), inner.clone()].boxed();
    let stimuli = || prop_oneof![Just(json!(null)), Just(json!(["a", "b"]))].boxed();
    let side = || select(vec!["main", "b", "c"]);
    let cods = || {
        let one = (side(), side(), real()).prop_map(|(f, t, c)| json!({"from": f, "to": t, "cod": c}));
        prop_oneof![Just(json!(null)), vec(one, 0..3).prop_map(Value::Array)].boxed()
    };
    let punished = || {
        let one = (side(), side(), inner.clone()).prop_map(|(f, t, s)| json!({"from": f, "to": t, "schedule": s}));
        prop_oneof![3 => Just(json!(null)), 1 => vec(one, 0..3).prop_map(Value::Array)].boxed()
    };
    Union::new(vec![
        spec("LimitedHold", vec![("inner", s()), ("hold", real())]),
        spec("LimitedHold", vec![("inner", spec("FI", vec![("interval", real())])), ("hold", real())]),
        spec("Timeout", vec![("inner", s()), ("duration", real()), ("reset_on_response", any::<bool>().prop_map(|b| json!(b)).boxed())]),
        spec("ResponseCost", vec![("inner", s()), ("amount", real()), ("initial_balance", real())]),
        spec(
            "Concurrent",
            vec![
                ("components", keyed()),
                ("cod", real()),
                ("frco", count()),
                ("cod_directional", cods()),
                ("punish", prop_oneof![Just(json!(null)), keyed()].boxed()),
                ("punish_changeover", prop_oneof![3 => Just(json!(null)), 1 => s()].boxed()),
                ("punish_directional", punished()),
            ],
        ),
        spec("Alternative", vec![("first", s()), ("second", s())]),
        spec("Conjunctive", vec![("first", s()), ("second", s())]),
        spec("Multiple", vec![("components", list()), ("stimuli", stimuli())]),
        spec("Mixed", vec![("components", list())]),
        spec("Chained", vec![("components", list()), ("stimuli", stimuli())]),
        spec("Tandem", vec![("components", list())]),
        spec(
            "Interpolate",
            vec![
                ("base", s()),
                ("probe", s()),
                ("interval", real()),
                ("probe_duration", real()),
                ("first_probe_at", real()),
            ],
        ),
        spec("Overlay", vec![("base", s()), ("punisher", s())]),
        spec("SecondOrder", vec![("overall", s()), ("unit", s())]),
        spec(
            "MatchingToSample",
            vec![
                ("n_comparisons", count()),
                ("sample_duration", real()),
                ("choice_timeout", real()),
                ("iti", real()),
                ("seed", seed()),
                ("trial_types", trial_types()),
                ("probe_trial_types", trial_types()),
                ("correction", correction()),
                ("consequence", maybe()),
                ("incorrect", maybe()),
            ],
        ),
        spec(
            "GoNoGo",
            vec![
                ("go_probability", real()),
                ("response_window", real()),
                ("iti", real()),
                ("seed", seed()),
                ("correct_go_schedule", maybe()),
                ("correct_nogo_schedule", maybe()),
                ("false_alarm", maybe()),
            ],
        ),
    ])
    .boxed()
}

fn schedule() -> BoxedStrategy<Value> {
    atomic().prop_recursive(3, 10, 3, |inner| compound(inner.boxed())).boxed()
}

fn load_line(schedule: &Value) -> Vec<u8> {
    json!({"cmd": "load", "schedule": schedule}).to_string().into_bytes()
}

/// Any JSON value.
fn any_json() -> BoxedStrategy<Value> {
    prop_oneof![real(), count(), odd(), text(&["FR", "type", "params", "schedule", "VI"])]
        .prop_recursive(4, 24, 4, |inner| {
            prop_oneof![
                vec(inner.clone(), 0..4).prop_map(Value::Array),
                vec((select(vec!["type", "params", "schedule", "seed", "n", "main"]), inner), 0..4)
                    .prop_map(|kv| Value::Object(kv.into_iter().map(|(k, v)| (k.to_string(), v)).collect())),
            ]
        })
        .boxed()
}

/// A seed line with a few bytes changed, added or cut.
fn mutated() -> BoxedStrategy<Vec<u8>> {
    (select(seeds()), vec((any::<prop::sample::Index>(), 0u8..4, any::<u8>()), 1..6))
        .prop_map(|(line, edits)| {
            edits.into_iter().fold(line.into_bytes(), |mut bytes, (at, how, b)| {
                if bytes.is_empty() {
                    return bytes;
                }
                let i = at.index(bytes.len());
                match how {
                    0 => bytes[i] = b,
                    1 => bytes.insert(i, b"0123456789eE.-+[]{}\",:"[usize::from(b) % 22]),
                    2 => drop(bytes.remove(i)),
                    _ => bytes.truncate(i),
                }
                bytes
            })
        })
        .boxed()
}

/// One schedule nested in itself many times over.
fn deep() -> BoxedStrategy<Vec<u8>> {
    (1usize..140, select(vec!["Tandem", "Timeout", "Alternative"]), any::<bool>())
        .prop_map(|(depth, ty, array)| {
            if array {
                return [b"[".repeat(depth), b"]".repeat(depth)].concat();
            }
            let wrap = |s: Value| match ty {
                "Tandem" => json!({"type": ty, "params": {"components": [s]}}),
                "Timeout" => json!({"type": ty, "params": {"inner": s, "duration": 1}}),
                _ => json!({"type": ty, "params": {"first": s, "second": {"type": "EXT"}}}),
            };
            load_line(&(0..depth).fold(json!({"type": "CRF"}), |s, _| wrap(s)))
        })
        .boxed()
}

fn line() -> BoxedStrategy<Vec<u8>> {
    prop_oneof![
        14 => schedule().prop_map(|s| load_line(&s)),
        2 => mutated(),
        1 => any_json().prop_map(|s| load_line(&s)),
        1 => any_json().prop_map(|v| v.to_string().into_bytes()),
        1 => vec(any::<u8>(), 0..200),
        1 => deep(),
    ]
    .prop_filter("the firmware's line buffer", |l| l.len() <= LINE_MAX)
    .boxed()
}

fn edge_time() -> BoxedStrategy<f64> {
    prop_oneof![
        select(vec![
            0.0, -0.0, -1.0, 1e-9, 1.0, 1e9, 1e15, 1e300, f64::MAX, f64::NAN, f64::INFINITY, f64::NEG_INFINITY,
        ]),
        any::<f64>(),
        0.0f64..1000.0,
    ]
    .boxed()
}

fn probe() -> BoxedStrategy<Op> {
    let time = || prop_oneof![4 => (0.0f64..100.0).prop_map(|x| json!(x)), 1 => real()];
    let operandum = select(vec![json!("main"), json!("b"), json!(""), json!(null), json!(3)]);
    let event = prop_oneof![
        Just(json!(null)),
        Just(json!({})),
        odd(),
        (time(), operandum).prop_map(|(t, o)| json!({"time": t, "operandum": o})),
    ];
    let good = (time(), event.clone()).prop_map(|(n, e)| json!({"cmd": "probe", "now": n, "event": e}));
    // `now` and the event at the same time, as a conformance fixture has it.
    let same = (0.0f64..100.0, select(vec!["main", "b"]))
        .prop_map(|(t, o)| json!({"cmd": "probe", "now": t, "event": {"time": t, "operandum": o}}));
    let bytes = prop_oneof![
        3 => good.prop_map(|v| v.to_string().into_bytes()),
        3 => same.prop_map(|v| v.to_string().into_bytes()),
        1 => any_json().prop_map(|v| v.to_string().into_bytes()),
        1 => vec(any::<u8>(), 0..60),
    ];
    // An unreinforced outcome is 37 bytes and a NUL.
    let cap = prop_oneof![3 => Just(256usize), 1 => 0usize..120, 1 => 36usize..40];
    (bytes, cap).prop_map(|(b, c)| Op::Probe(b, c)).boxed()
}

fn ops() -> BoxedStrategy<Vec<Op>> {
    // A clock that only moves forward, with one of three step sizes.
    let forward = (select(vec![0.001, 1.0, 1e6]), vec((0.0f64..2.0, any::<bool>()), 0..40)).prop_map(|(unit, steps)| {
        let mut now = 0.0;
        steps
            .into_iter()
            .map(|(d, event)| {
                now += d * unit;
                Op::Step(now, event)
            })
            .collect::<Vec<_>>()
    });
    let any_op = prop_oneof![
        8 => (edge_time(), any::<bool>()).prop_map(|(t, e)| Op::Step(t, e)),
        4 => probe(),
        1 => Just(Op::Reset),
        1 => Just(Op::Unload),
        1 => schedule().prop_map(|s| Op::Load(load_line(&s))),
    ];
    let mixed = (forward.clone(), vec((any::<prop::sample::Index>(), any_op.clone()), 0..6)).prop_map(|(mut ops, extra)| {
        for (at, op) in extra {
            let i = at.index(ops.len() + 1);
            ops.insert(i, op);
        }
        ops
    });
    prop_oneof![3 => forward, 2 => mixed, 1 => vec(any_op, 0..12)].boxed()
}

pub fn input() -> BoxedStrategy<Input> {
    (line(), ops()).prop_map(|(line, ops)| Input { line, ops }).boxed()
}

/// The call sequences every seed line is run with.
pub fn seed_ops() -> Vec<Vec<Op>> {
    let steps = |times: &[f64], event: bool| times.iter().map(|t| Op::Step(*t, event)).collect::<Vec<_>>();
    let clock: Vec<f64> = (0..40).map(f64::from).collect();
    let odd = [0.0, 1e300, 1.0, f64::NAN, f64::INFINITY, f64::NEG_INFINITY, 2.0];
    let probes = (0..6)
        .map(|i| json!({"cmd": "probe", "now": i, "event": {"time": i, "operandum": "main"}}).to_string())
        .zip([256, 37, 38, 256, 37, 38])
        .map(|(s, cap)| Op::Probe(s.into_bytes(), cap));
    [steps(&clock, true), steps(&clock, false), steps(&odd, true), steps(&odd, false), probes.collect()]
        .into_iter()
        .map(|mut ops| {
            ops.extend([Op::Reset, Op::Step(0.0, true), Op::Unload, Op::Step(1.0, true)]);
            ops
        })
        .collect()
}
