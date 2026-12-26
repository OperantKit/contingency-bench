//! Inputs that go wrong and are not fixed yet.
//!
//! Each group is a test that is ignored until its inputs pass, so a defect
//! is never recorded as the expected result. When one passes
//! (`cargo test known -- --ignored`), move its `load` line to
//! `seeds.jsonl` and delete it here: the seed lines run in every
//! `cargo test`.
//!
//! [`super::fuzz_campaign`] runs these inputs first and fails only on what
//! none of them explains.

use super::*;

/// `U64_MAX` and `I64_MAX` stand for those numbers.
fn decode(text: &str) -> Input {
    let text = text
        .replace("U64_MAX", &u64::MAX.to_string())
        .replace("I64_MAX", &i64::MAX.to_string());
    Input::decode(&text).expect("an input as the report prints it")
}

/// A CRF inside `depth` one-component Tandems.
fn nested_tandem(depth: usize) -> String {
    let spec = (0..depth).fold(json!({"type": "CRF"}), |s, _| json!({"type": "Tandem", "params": {"components": [s]}}));
    json!({ "schedule": spec }).to_string()
}

macro_rules! known {
    ($($name:ident: $reason:literal => [$($text:expr),+ $(,)?];)+) => {
        /// The name of every group with its inputs.
        pub fn known() -> Vec<(&'static str, Vec<Input>)> {
            vec![$((stringify!($name), vec![$(decode(&$text.to_string())),+])),+]
        }

        $(
            #[test]
            #[ignore = $reason]
            fn $name() {
                for input in [$(decode(&$text.to_string())),+] {
                    assert_eq!(confirm(&input), Ok(()), "{}", input.encode());
                }
            }
        )+
    };
}

known! {
    gonogo_after_a_jump_in_time: "does not return: GoNoGo steps through the elapsed time one trial at a time" => [
        r#"{"cmd":"load","schedule":{"type":"GoNoGo","params":{"go_probability":0.5,"response_window":2,"iti":2,"seed":1}}};step -inf true;step 2.0 true"#,
        r#"{"cmd":"load","schedule":{"type":"GoNoGo","params":{"go_probability":0.5,"response_window":2,"iti":2,"seed":1}}};step 0.0 true;step 1e300 true;step 1.0 true;step NaN true;step inf true;step -inf true;step 2.0 true;reset;step 0.0 true;unload;step 1.0 true"#,
        r#"{"cmd":"load","schedule":{"type":"GoNoGo","params":{"go_probability":0.5,"response_window":2,"iti":2,"seed":1}}};step 0.0 false;step 1e300 false;step 1.0 false;step NaN false;step inf false;step -inf false;step 2.0 false;reset;step 0.0 true;unload;step 1.0 true"#,
    ];
    gonogo_with_tiny_trials: "does not return: GoNoGo steps through the elapsed time one trial at a time" => [
        r#"{"cmd":"load","schedule":{"type":"GoNoGo","params":{"go_probability":0.5,"iti":1e-9,"response_window":1e-9,"seed":0}}};step 0.0 true;step 1.0 true"#,
    ];
    deltap_with_tiny_cycles: "does not return: DeltaP decides the elapsed cycles one at a time" => [
        r#"{"cmd":"load","schedule":{"type":"DeltaP","params":{"interval":1e-9,"p_r":0.5,"p_nor":0.1,"seed":1}}};step 0.0 true;step 1000.0 true"#,
    ];
    vr_with_a_huge_mean: "panics in a debug build: the ratios of VR add up past the integer range" => [
        r#"{"cmd":"load","schedule":{"type":"VR","params":{"mean":1e300,"n_intervals":12,"seed":0}}}"#,
    ];
    n_intervals_past_any_memory: "panics: capacity overflow, n_intervals has no upper limit" => [
        r#"{"cmd":"load","schedule":{"type":"VR","params":{"mean":0.01,"n_intervals":I64_MAX,"seed":0}}}"#,
    ];
    n_intervals_past_the_heap: "asks for more heap than the board has: n_intervals has no upper limit" => [
        r#"{"cmd":"load","schedule":{"type":"VR","params":{"mean":5,"n_intervals":1000000000,"seed":1}}}"#,
        r#"{"cmd":"load","schedule":{"type":"VI","params":{"mean_interval":5,"n_intervals":1000000000,"seed":1}}}"#,
        r#"{"cmd":"load","schedule":{"type":"VT","params":{"mean_interval":5,"n_intervals":1000000000,"seed":1}}}"#,
    ];
    vt_with_a_huge_mean: "asks for more heap than the board has: the sum of the intervals of VT" => [
        r#"{"cmd":"load","schedule":{"type":"VT","params":{"mean_interval":1.7976931348623157e308,"n_intervals":100000,"seed":1}}}"#,
    ];
    percentile_window_past_any_memory: "panics: capacity overflow, the window of Percentile has no upper limit" => [
        r#"{"cmd":"load","schedule":{"type":"Percentile","params":{"target":"irt","rank":50,"window":U64_MAX}}}"#,
    ];
    percentile_window_past_the_heap: "asks for more heap than the board has: the window of Percentile has no upper limit" => [
        r#"{"cmd":"load","schedule":{"type":"Percentile","params":{"target":"irt","rank":50,"window":4294967295}}}"#,
    ];
    deeply_nested_tandem: "overflows the 2 MiB stack of a test thread in a debug build: nesting has no limit" => [
        nested_tandem(22),
    ];
}
