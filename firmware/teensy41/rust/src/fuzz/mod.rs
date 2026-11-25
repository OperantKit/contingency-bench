//! Fuzzing of the C API.
//!
//! [`fuzz_campaign`] generates inputs (a `load` line and the calls after
//! it), runs each on `bd_load` / `bd_step` / `bd_probe` in a separate
//! process, and reports every input that panics, does not return in time,
//! asks for more heap than the board has, or breaks an invariant:
//!
//! * P1 no panic (`panic`, `alloc`, `died`) and P2 a return in time (`hang`)
//! * P3 a call fails with a declared code and a message, and a failed load
//!   leaves nothing loaded
//! * P4 a schedule that only reinforces responses reinforces no step
//!   without one
//! * P5 `bd_probe` writes NUL-terminated JSON and nothing past `cap`
//!
//! The inputs in `known.rs` go wrong and are not fixed yet; the campaign
//! fails on what they do not explain. The seed lines run in every
//! `cargo test`.
//!
//! A separate process is needed because a panic cannot unwind out of an
//! `extern "C"` function and a call that does not return cannot be
//! stopped from inside.

mod child;
mod gen;
mod input;
mod known;

use super::*;
use crate::tests::{load_schedule, lock};
use input::{Input, Op};

use proptest::strategy::{Strategy, ValueTree};
use proptest::test_runner::{Config, RngAlgorithm, TestRng, TestRunner};
use std::collections::BTreeSet;
use std::io::{BufRead, BufReader, Write};
use std::process::{Child, ChildStdin, Command, Stdio};
use std::sync::mpsc::{channel, Receiver, RecvTimeoutError};
use std::sync::Mutex;
use std::time::{Duration, Instant};

#[global_allocator]
static HEAP: child::CappedHeap = child::CappedHeap;

const ENV_CHILD: &str = "BD_FUZZ_CHILD";
const ENV_BACKTRACE: &str = "BD_FUZZ_BACKTRACE";

/// Longest line the firmware passes on (`line[1024]` in `src/main.cpp`).
const LINE_MAX: usize = 1023;
/// Time one input may take before it is tried again alone...
const TIME_LIMIT: Duration = Duration::from_millis(500);
/// ...and the time it may take then before it counts as a hang.
const CONFIRM_LIMIT: Duration = Duration::from_secs(5);
/// Time a known input may take, so that a slow one is not kept as a hang.
const KNOWN_LIMIT: Duration = Duration::from_secs(30);

/// Types that deliver a reinforcer only at a response. Left out: the
/// time-based types, DRO, the aversive types and the trial types, whose
/// outcomes can come without one.
const RESPONSE_DEPENDENT: [&str; 28] = [
    "FR", "CRF", "EXT", "VR", "RR", "FI", "VI", "RI", "LimitedHold", "Timeout", "ResponseCost", "DRL", "DRH",
    "Percentile", "Lag", "Concurrent", "Alternative", "Conjunctive", "Multiple", "Mixed", "Chained", "Tandem",
    "Interpolate", "Overlay", "SecondOrder", "ProgressiveRatio", "InterlockingSchedule", "AdjustingSchedule",
];

/// The seed lines; `U64_MAX` stands for that number.
fn seeds() -> Vec<String> {
    include_str!("seeds.jsonl")
        .lines()
        .map(|line| line.replace("U64_MAX", &u64::MAX.to_string()))
        .collect()
}

/// Every string under a `type` key, at any depth.
fn types_in(v: &Value) -> BTreeSet<String> {
    match v {
        Value::Object(map) => map
            .iter()
            .flat_map(|(k, v)| match v {
                Value::String(s) if k == "type" => BTreeSet::from([s.clone()]),
                other => types_in(other),
            })
            .collect(),
        Value::Array(items) => items.iter().flat_map(types_in).collect(),
        _ => BTreeSet::new(),
    }
}

fn types_of(input: &Input) -> BTreeSet<String> {
    let loads = input.ops.iter().filter_map(|op| match op {
        Op::Load(line) => Some(line),
        _ => None,
    });
    core::iter::once(&input.line)
        .chain(loads)
        .filter_map(|line| serde_json::from_slice::<Value>(line).ok())
        .flat_map(|v| types_in(&v))
        .collect()
}

// --- one process that runs inputs ---------------------------------------

#[derive(Clone, Debug, PartialEq)]
struct Bad {
    kind: String,
    loc: String,
    msg: String,
}

struct Worker {
    child: Child,
    stdin: ChildStdin,
    lines: Receiver<String>,
}

impl Worker {
    fn start(backtrace: bool) -> Self {
        let mut cmd = Command::new(std::env::current_exe().expect("the test binary"));
        cmd.args(["--exact", "fuzz::child_process", "--ignored", "--nocapture", "--test-threads=1"])
            .env(ENV_CHILD, "1")
            .stdin(Stdio::piped())
            .stdout(Stdio::piped())
            .stderr(Stdio::null());
        if backtrace {
            cmd.env(ENV_BACKTRACE, "1");
        }
        let mut child = cmd.spawn().expect("start the child process");
        let stdin = child.stdin.take().expect("stdin");
        let stdout = BufReader::new(child.stdout.take().expect("stdout"));
        let (tx, lines) = channel();
        std::thread::spawn(move || {
            for line in stdout.lines().map_while(Result::ok) {
                // libtest writes "test fuzz::child_process ... " first.
                if let Some(at) = line.find('@') {
                    if tx.send(line[at + 1..].to_string()).is_err() {
                        return;
                    }
                }
            }
        });
        let ready = lines.recv_timeout(Duration::from_secs(60)).expect("the child starts");
        assert!(ready.starts_with("ready"), "{ready}");
        Self { child, stdin, lines }
    }

    fn stop(&mut self) -> String {
        let _ = self.child.kill();
        self.child.wait().map_or(String::new(), |s| s.to_string())
    }

    /// Run `input`; after anything but a pass or a broken invariant the
    /// process is replaced.
    fn run(&mut self, input: &Input, limit: Duration) -> Result<(), Bad> {
        let sent = writeln!(self.stdin, "{}", input.encode()).and_then(|()| self.stdin.flush());
        let answer = match sent {
            Ok(()) => self.lines.recv_timeout(limit),
            Err(_) => Err(RecvTimeoutError::Disconnected),
        };
        let bad = match answer {
            Ok(text) => {
                let mut f = text.splitn(3, '|').map(str::to_string);
                let mut next = || f.next().unwrap_or_default();
                let bad = Bad { kind: next(), loc: next(), msg: next() };
                if bad.kind == "ok" {
                    return Ok(());
                }
                if bad.kind.starts_with('P') {
                    return Err(bad);
                }
                bad
            }
            Err(RecvTimeoutError::Timeout) => {
                let msg = format!("no return in {limit:?}");
                Bad { kind: "hang".into(), loc: String::new(), msg }
            }
            Err(RecvTimeoutError::Disconnected) => {
                let msg = self.child.wait().map_or(String::new(), |s| s.to_string());
                Bad { kind: "died".into(), loc: String::new(), msg }
            }
        };
        self.stop();
        *self = Self::start(false);
        Err(bad)
    }
}

impl Drop for Worker {
    fn drop(&mut self) {
        self.stop();
    }
}

/// Run `input` alone in a new process, with time to spare and with the
/// source line of an over-allocation.
fn confirm(input: &Input) -> Result<(), Bad> {
    Worker::start(true).run(input, CONFIRM_LIMIT)
}

// --- findings -----------------------------------------------------------

struct Finding {
    /// Its name in `known.rs`; none when it is new.
    known: Option<&'static str>,
    bad: Bad,
    /// Source line, from running the smallest input alone.
    site: String,
    /// Types of each smallest input that stopped here.
    types: Vec<BTreeSet<String>>,
    smallest: Input,
    count: u64,
}

impl Finding {
    /// Same kind at the same source line. A kind without a source line
    /// (or a panic inside std) counts as the finding whose types the input
    /// holds.
    fn covers(&self, bad: &Bad, types: &BTreeSet<String>) -> bool {
        let same_message = ["panic", "P3", "P5"].contains(&bad.kind.as_str());
        self.bad.kind == bad.kind
            && self.bad.loc == bad.loc
            && (!bad.loc.is_empty()
                || self.types.iter().any(|t| t.is_subset(types)) && (!same_message || self.bad.msg == bad.msg))
    }

    /// Stops at the same source line, whatever schedule holds the one that
    /// stops.
    fn same_site(&self, bad: &Bad, site: &str) -> bool {
        !site.is_empty()
            && self.site == site
            && self.bad.kind == bad.kind
            && (bad.kind == "alloc" || self.bad.msg == bad.msg)
    }
}

impl std::fmt::Display for Finding {
    fn fmt(&self, f: &mut std::fmt::Formatter<'_>) -> std::fmt::Result {
        let name = self.known.map_or(String::new(), |n| format!("known as {n}: "));
        write!(f, "{name}{} at {}: {}\n     {}", self.bad.kind, self.site, self.bad.msg, self.smallest.encode())
    }
}

#[derive(Default)]
struct Report {
    inputs: u64,
    slow: u64,
    findings: Vec<Finding>,
}

impl Report {
    fn count(&mut self, bad: &Bad, types: &BTreeSet<String>) -> bool {
        match self.findings.iter_mut().find(|f| f.covers(bad, types)) {
            Some(f) => {
                f.count += 1;
                true
            }
            None => false,
        }
    }

    fn add(&mut self, bad: Bad, site: String, smallest: Input) {
        if !self.count(&bad, &types_of(&smallest)) {
            self.insert(None, bad, site, smallest);
        }
    }

    fn insert(&mut self, known: Option<&'static str>, bad: Bad, site: String, smallest: Input) {
        let types = types_of(&smallest);
        let same = |f: &&mut Finding| {
            f.same_site(&bad, &site) || known.is_some() && f.known == known && f.bad.kind == bad.kind && f.site == site
        };
        if let Some(f) = self.findings.iter_mut().find(same) {
            f.count += 1;
            f.types.push(types);
            if smallest.encode().len() < f.smallest.encode().len() {
                f.smallest = smallest;
            }
            return;
        }
        let found = Finding { known, bad, site, types: vec![types], smallest, count: 1 };
        if known.is_none() {
            println!("new: {found}");
        }
        self.findings.push(found);
    }
}

/// How many inputs may be tried while simplifying one.
fn tries(bad: &Bad) -> usize {
    if bad.kind == "hang" {
        60
    } else {
        600
    }
}

/// Simplify while the same thing goes wrong.
fn shrink(worker: &mut Worker, tree: &mut impl ValueTree<Value = Input>, bad: &Bad) -> Input {
    let mut smallest = tree.current();
    let mut more = tree.simplify();
    for _ in 0..tries(bad) {
        if !more {
            break;
        }
        let candidate = tree.current();
        more = if goes_wrong_the_same_way(worker, &candidate, bad) {
            smallest = candidate;
            tree.simplify()
        } else {
            tree.complicate()
        };
    }
    drop_calls(worker, smallest, bad)
}

/// Leave out calls, in runs of halving length, while the same thing goes
/// wrong.
fn drop_calls(worker: &mut Worker, input: Input, bad: &Bad) -> Input {
    let mut smallest = input;
    let mut left = tries(bad);
    let mut run = smallest.ops.len();
    while run > 0 && left > 0 {
        let mut at = 0;
        while at < smallest.ops.len() && left > 0 {
            left -= 1;
            let end = (at + run).min(smallest.ops.len());
            let ops = [&smallest.ops[..at], &smallest.ops[end..]].concat();
            let candidate = Input { line: smallest.line.clone(), ops };
            if goes_wrong_the_same_way(worker, &candidate, bad) {
                smallest = candidate;
            } else {
                at = end;
            }
        }
        run /= 2;
    }
    smallest
}

fn goes_wrong_the_same_way(worker: &mut Worker, input: &Input, bad: &Bad) -> bool {
    worker
        .run(input, TIME_LIMIT)
        .is_err_and(|b| b.kind == bad.kind && b.loc == bad.loc)
}

/// Count `bad`, or simplify and keep it when it is new.
fn note(report: &Mutex<Report>, worker: &mut Worker, bad: Bad, input: &Input, simplify: impl FnOnce(&mut Worker, &Bad) -> Input) {
    let types = types_of(input);
    if report.lock().expect("report").count(&bad, &types) {
        return;
    }
    let bad = match (bad.kind.as_str(), confirm(input)) {
        ("hang", Ok(())) => {
            report.lock().expect("report").slow += 1;
            return;
        }
        // Slow enough to be stopped, but it ends in something else.
        ("hang", Err(alone)) if alone.kind != "hang" => Bad { loc: String::new(), ..alone },
        _ => bad,
    };
    if report.lock().expect("report").count(&bad, &types) {
        return;
    }
    let smallest = simplify(worker, &bad);
    let (smallest, alone) = match confirm(&smallest) {
        Err(alone) if alone.kind == bad.kind => (smallest, alone),
        _ => (input.clone(), confirm(input).err().unwrap_or_else(|| bad.clone())),
    };
    let bad = Bad { msg: alone.msg, ..bad };
    report.lock().expect("report").add(bad, alone.loc, smallest);
}

fn setting(name: &str, default: u64) -> u64 {
    std::env::var(name).map_or(default, |v| v.parse().unwrap_or_else(|_| panic!("{name} is not a count: {v}")))
}

fn runner(seed: u64, job: u64) -> TestRunner {
    let mut bytes = [0u8; 32];
    bytes[..8].copy_from_slice(&seed.to_le_bytes());
    bytes[8..16].copy_from_slice(&job.to_le_bytes());
    TestRunner::new_with_rng(Config::default(), TestRng::from_seed(RngAlgorithm::ChaCha, &bytes))
}

/// Every seed line with every sequence of calls of [`gen::seed_ops`],
/// without those in `known.rs`.
fn seed_inputs() -> Vec<Input> {
    let known: BTreeSet<String> = known::known().iter().flat_map(|(_, inputs)| inputs).map(Input::encode).collect();
    seeds()
        .iter()
        .flat_map(|l| gen::seed_ops().into_iter().map(move |ops| Input { line: l.clone().into_bytes(), ops }))
        .filter(|input| !known.contains(&input.encode()))
        .collect()
}

/// Run the inputs of `known.rs`, all at once, and keep what goes wrong as
/// known.
fn note_known(report: &mut Report) {
    let inputs: Vec<(&str, Input)> =
        known::known().into_iter().flat_map(|(name, inputs)| inputs.into_iter().map(move |i| (name, i))).collect();
    let results: Vec<Option<(Bad, String)>> = std::thread::scope(|scope| {
        let runs: Vec<_> = inputs.iter().map(|(_, input)| scope.spawn(|| run_known(input))).collect();
        runs.into_iter().map(|run| run.join().expect("a known input ran")).collect()
    });
    for ((name, input), result) in inputs.into_iter().zip(results) {
        report.inputs += 1;
        match result {
            None => println!("passes now, in known.rs as {name}: {}", input.encode()),
            Some((bad, site)) => report.insert(Some(name), bad, site, input),
        }
    }
}

/// What goes wrong with `input`, and its source line.
fn run_known(input: &Input) -> Option<(Bad, String)> {
    let bad = Worker::start(false).run(input, KNOWN_LIMIT).err()?;
    if bad.kind == "hang" {
        return Some((bad, String::new()));
    }
    let alone = Worker::start(true).run(input, KNOWN_LIMIT).err().unwrap_or_else(|| bad.clone());
    Some((Bad { msg: alone.msg, ..bad }, alone.loc))
}

/// Run the known inputs and the seed lines, then generated inputs until `BD_FUZZ_CASES` inputs
/// or `BD_FUZZ_SECS` seconds, in `BD_FUZZ_JOBS` processes from
/// `BD_FUZZ_SEED`. `BD_FUZZ_REPLAY=<input>` runs that one input instead.
#[test]
#[ignore = "minutes long; see the README"]
fn fuzz_campaign() {
    if let Ok(text) = std::env::var("BD_FUZZ_REPLAY") {
        let input = Input::decode(&text).expect("an input as the report prints it");
        panic!("replay: {:?}", confirm(&input));
    }
    let (cases, secs) = (setting("BD_FUZZ_CASES", 1_000_000), setting("BD_FUZZ_SECS", 600));
    let (jobs, seed) = (setting("BD_FUZZ_JOBS", 4), setting("BD_FUZZ_SEED", 1));
    let mut known = Report::default();
    note_known(&mut known);
    println!("known: {} inputs, {} findings", known.inputs, known.findings.len());

    let report = Mutex::new(known);
    let mut worker = Worker::start(false);
    let seeds = seed_inputs();
    for input in &seeds {
        report.lock().expect("report").inputs += 1;
        if let Err(bad) = worker.run(input, TIME_LIMIT) {
            note(&report, &mut worker, bad, input, |w, bad| drop_calls(w, input.clone(), bad));
        }
    }
    println!("seeds: {} inputs", seeds.len());

    let before = report.lock().expect("report").inputs;
    let started = Instant::now();

    std::thread::scope(|scope| {
        for job in 0..jobs {
            let report = &report;
            scope.spawn(move || {
                let (mut runner, inputs) = (runner(seed, job), gen::input());
                let mut worker = Worker::start(false);
                let share = cases / jobs + u64::from(job < cases % jobs);
                for _ in 0..share {
                    if started.elapsed() > Duration::from_secs(secs) {
                        return;
                    }
                    let mut tree = inputs.new_tree(&mut runner).expect("an input");
                    let input = tree.current();
                    report.lock().expect("report").inputs += 1;
                    if let Err(bad) = worker.run(&input, TIME_LIMIT) {
                        note(report, &mut worker, bad, &input, |w, bad| shrink(w, &mut tree, bad));
                    }
                }
            });
        }
    });

    let report = report.into_inner().expect("report");
    let generated = report.inputs - before;
    let new = report.findings.iter().filter(|f| f.known.is_none()).count();
    println!(
        "{generated} generated inputs in {:.0} s (seed {seed}, {jobs} jobs): {new} new findings, {} known, {} slow inputs that returned when run alone",
        started.elapsed().as_secs_f64(),
        report.findings.len() - new,
        report.slow,
    );
    for f in &report.findings {
        println!("{} x {f}", f.count);
    }
    assert!(generated > 0, "no input was generated");
    assert_eq!(new, 0, "new findings");
}

#[test]
#[ignore = "run by fuzz_campaign"]
fn child_process() {
    if std::env::var_os(ENV_CHILD).is_some() {
        child::serve();
    }
}

// --- checks of the harness and of what it covers ------------------------

#[test]
fn the_harness_notices_a_panic_a_hang_and_an_over_allocation() {
    let fault = |what: &str| Input {
        line: seeds()[0].clone().into_bytes(),
        ops: vec![Op::SelfTest(what.to_string())],
    };
    let mut worker = Worker::start(false);
    for (what, kind) in [("panic", "panic"), ("alloc", "alloc"), ("hang", "hang")] {
        assert_eq!(worker.run(&fault(what), TIME_LIMIT).unwrap_err().kind, kind);
        assert_eq!(worker.run(&fault("none"), CONFIRM_LIMIT), Ok(()));
    }
}

#[test]
fn every_seed_line_passes() {
    let mut worker = Worker::start(false);
    for input in seed_inputs() {
        assert_eq!(worker.run(&input, CONFIRM_LIMIT), Ok(()), "{}", input.encode());
    }
}

#[test]
fn every_schedule_type_has_a_seed_line_that_loads() {
    let _g = lock();
    let seeded: BTreeSet<String> = seeds()
        .iter()
        .take(SPEC_TYPES.len())
        .map(|line| {
            let spec = serde_json::from_str::<Value>(line).unwrap()["schedule"].clone();
            assert_eq!(load_schedule(&spec.to_string()), BD_OK, "{line}");
            spec["type"].as_str().unwrap().to_string()
        })
        .collect();
    assert_eq!(seeded, SPEC_TYPES.iter().map(|t| t.to_string()).collect());
}

/// The device has no entropy source, so a type that takes a seed must be
/// one `bd_load` refuses without it. A seed of the wrong JSON type makes
/// `from_spec` name the parameter only when the type reads it.
#[test]
fn the_types_that_need_a_seed_are_the_types_that_read_one() {
    let readers: BTreeSet<&str> = seeds()
        .iter()
        .take(SPEC_TYPES.len())
        .filter_map(|line| {
            let mut spec = serde_json::from_str::<Value>(line).unwrap()["schedule"].take();
            spec["params"]["seed"] = json!("x");
            let named = from_spec(&spec).err().is_some_and(|e| e.to_string().contains("\"seed\""));
            named.then(|| *SPEC_TYPES.iter().find(|t| spec["type"] == **t).unwrap())
        })
        .collect();
    assert_eq!(readers, SEEDED_TYPES.into_iter().collect());
}
