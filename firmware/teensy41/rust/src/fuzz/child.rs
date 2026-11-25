//! The process that runs one input at a time on the C API.
//!
//! The parent writes one encoded [`Input`] per line to this process and
//! reads one `@...` line back. The process ends itself at the first panic
//! or over-allocation (the device would be in its fault handler by then),
//! and the parent kills it when an input does not return in time.

use super::input::{Input, Op};
use super::*;
use crate::tests::{error_text, read};

use std::alloc::{GlobalAlloc, Layout, System};
use std::backtrace::Backtrace;
use std::io::{BufRead, Write};
use std::sync::atomic::{AtomicBool, AtomicUsize, Ordering};

/// Heap an input may hold at once. The board has 511,872 bytes of heap;
/// host pointers and lengths are twice as wide, so a request past twice
/// that size cannot be met on the board either.
const HEAP_LIMIT: usize = 1 << 20;

pub struct CappedHeap;

static TRACKING: AtomicBool = AtomicBool::new(false);
static LIVE: AtomicUsize = AtomicUsize::new(0);

impl CappedHeap {
    fn grow(size: usize) {
        if !TRACKING.load(Ordering::Relaxed) {
            return;
        }
        let live = LIVE.fetch_add(size, Ordering::Relaxed).saturating_add(size);
        // Freeing memory from before the tracking started can wrap LIVE.
        if live > HEAP_LIMIT && live < usize::MAX / 2 {
            TRACKING.store(false, Ordering::Relaxed);
            finish("alloc", &call_site(), &format!("{size} more bytes asked for"), 103);
        }
    }
}

// SAFETY: every call is passed to the system allocator unchanged.
unsafe impl GlobalAlloc for CappedHeap {
    unsafe fn alloc(&self, layout: Layout) -> *mut u8 {
        Self::grow(layout.size());
        unsafe { System.alloc(layout) }
    }

    unsafe fn alloc_zeroed(&self, layout: Layout) -> *mut u8 {
        Self::grow(layout.size());
        unsafe { System.alloc_zeroed(layout) }
    }

    unsafe fn dealloc(&self, ptr: *mut u8, layout: Layout) {
        if TRACKING.load(Ordering::Relaxed) {
            LIVE.fetch_sub(layout.size(), Ordering::Relaxed);
        }
        unsafe { System.dealloc(ptr, layout) }
    }

    unsafe fn realloc(&self, ptr: *mut u8, layout: Layout, new_size: usize) -> *mut u8 {
        Self::grow(new_size);
        if TRACKING.load(Ordering::Relaxed) {
            LIVE.fetch_sub(layout.size(), Ordering::Relaxed);
        }
        unsafe { System.realloc(ptr, layout, new_size) }
    }
}

/// First frame outside std and this harness, as `file:line`; empty unless
/// the parent asked for it, because looking it up is slow.
fn call_site() -> String {
    if std::env::var_os(ENV_BACKTRACE).is_none() {
        return String::new();
    }
    Backtrace::force_capture()
        .to_string()
        .lines()
        .filter_map(|l| l.trim().strip_prefix("at "))
        .find(|at| in_this_code(at) && !at.contains("/fuzz/"))
        .map(short_location)
        .unwrap_or_default()
}

fn in_this_code(path: &str) -> bool {
    path.contains("contingency-rs") || path.starts_with("src/") || path.starts_with("./src/")
}

/// `.../contingency-rs-<hash>/<rev>/src/x.rs:1:2` → `src/x.rs:1`.
fn short_location(at: &str) -> String {
    let from = at.rfind("src/").unwrap_or(0);
    at[from..].split(':').take(2).collect::<Vec<_>>().join(":")
}

fn say(kind: &str, loc: &str, msg: &str) {
    let mut out = std::io::stdout().lock();
    let _ = writeln!(out, "@{kind}|{loc}|{}", msg.replace(['\n', '|'], " "));
    let _ = out.flush();
}

fn finish(kind: &str, loc: &str, msg: &str, code: i32) -> ! {
    say(kind, loc, msg);
    std::process::exit(code)
}

/// End this process when its parent is gone, also in the middle of a call
/// that does not return.
fn end_with_parent() {
    let parent = std::os::unix::process::parent_id();
    std::thread::spawn(move || {
        while std::os::unix::process::parent_id() == parent {
            std::thread::sleep(std::time::Duration::from_millis(500));
        }
        std::process::exit(104);
    });
}

/// Read inputs from stdin until it closes.
pub fn serve() {
    end_with_parent();
    std::panic::set_hook(Box::new(|info| {
        TRACKING.store(false, Ordering::Relaxed);
        let loc = match info.location() {
            Some(l) if in_this_code(l.file()) => short_location(&format!("{}:{}", l.file(), l.line())),
            _ => call_site(),
        };
        let text = info.to_string();
        finish("panic", &loc, text.lines().last().unwrap_or(""), 102);
    }));
    say("ready", "", "");
    for line in std::io::stdin().lock().lines() {
        let input = Input::decode(&line.expect("stdin")).expect("an encoded input");
        LIVE.store(0, Ordering::Relaxed);
        TRACKING.store(true, Ordering::Relaxed);
        let result = run(&input);
        bd_unload();
        TRACKING.store(false, Ordering::Relaxed);
        match result {
            Ok(()) => say("ok", "", ""),
            Err((rule, msg)) => say(rule, "", &msg),
        }
    }
}

type Check = Result<(), (&'static str, String)>;

fn require(ok: bool, rule: &'static str, msg: &str) -> Check {
    if ok {
        Ok(())
    } else {
        Err((rule, msg.to_string()))
    }
}

/// Run every call of `input` and check the invariants after each.
fn run(input: &Input) -> Check {
    // Calls before anything is loaded fail and say so.
    let mut out = outcome();
    // SAFETY: `out` is writable.
    let code = unsafe { bd_step(0.0, true, &mut out) };
    require(code == BD_BAD_REQUEST, "P3", "a step with nothing loaded did not fail")?;
    require(bd_reset() == BD_BAD_REQUEST, "P3", "a reset with nothing loaded did not fail")?;

    let mut needs_response = load(&input.line)?;
    for op in &input.ops {
        match op {
            Op::Load(line) => needs_response = load(line)?,
            Op::Step(now, event) => step(*now, *event, needs_response)?,
            Op::Probe(line, cap) => probe(line, *cap, needs_response)?,
            Op::Reset => {
                let loaded = !bd_schedule_json().is_null();
                let want = if loaded { BD_OK } else { BD_BAD_REQUEST };
                require(bd_reset() == want, "P3", "reset's code does not match what is loaded")?;
            }
            Op::Unload => {
                bd_unload();
                require(bd_schedule_json().is_null(), "P3", "a spec is left after unload")?;
            }
            Op::SelfTest(what) => self_test(what),
        }
    }
    Ok(())
}

fn outcome() -> BdOutcome {
    BdOutcome {
        reinforced: false,
        time: 0.0,
        magnitude: 0.0,
        label: core::ptr::null(),
    }
}

/// Load `line`; returns whether the loaded schedule only reinforces
/// responses.
fn load(line: &[u8]) -> Result<bool, (&'static str, String)> {
    // SAFETY: `line` is a live buffer of `line.len()` bytes.
    let code = unsafe { bd_load(line.as_ptr().cast::<c_char>(), line.len()) };
    if code == BD_OK {
        require(bd_error().is_null(), "P3", "an error is left after a good load")?;
        let spec = read(bd_schedule_json())
            .and_then(|s| serde_json::from_str::<Value>(&s).ok())
            .ok_or(("P3", "the loaded spec is not readable JSON".to_string()))?;
        return Ok(types_in(&spec).iter().all(|t| RESPONSE_DEPENDENT.contains(&t.as_str())));
    }
    require((1..=4).contains(&code), "P3", "bd_load returned an undeclared code")?;
    require(error_text().is_some_and(|e| !e.is_empty()), "P3", "a failed load has no message")?;
    require(bd_schedule_json().is_null(), "P3", "a failed load left a spec")?;
    let mut out = outcome();
    // SAFETY: `out` is writable.
    let after = unsafe { bd_step(0.0, true, &mut out) };
    require(after == BD_BAD_REQUEST, "P3", "a step after a failed load did not fail")?;
    Ok(true)
}

fn step(now: f64, event: bool, needs_response: bool) -> Check {
    let mut out = outcome();
    // SAFETY: `out` is writable.
    let code = unsafe { bd_step(now, event, &mut out) };
    if code != BD_OK {
        require(code == BD_BAD_REQUEST, "P3", "bd_step returned an undeclared code")?;
        require(!out.reinforced, "P3", "a failed step reports a reinforcer")?;
        return require(error_text().is_some_and(|e| !e.is_empty()), "P3", "a failed step has no message");
    }
    if out.reinforced {
        require(read(out.label).is_some(), "P3", "a reinforcer without a label")?;
        require(event || !needs_response, "P4", "a step without a response was reinforced")?;
    }
    Ok(())
}

fn probe(line: &[u8], cap: usize, needs_response: bool) -> Check {
    const CANARY: u8 = 0xA5;
    let mut buf = vec![CANARY; cap + 16];
    // SAFETY: `line` is a live buffer and `buf` has `cap` writable bytes.
    let code = unsafe { bd_probe(line.as_ptr().cast::<c_char>(), line.len(), buf.as_mut_ptr().cast::<c_char>(), cap) };
    require(buf[cap..].iter().all(|b| *b == CANARY), "P5", "bd_probe wrote past cap")?;
    if code != BD_OK {
        require([BD_BAD_REQUEST, BD_NO_ROOM].contains(&code), "P3", "bd_probe returned an undeclared code")?;
        return require(error_text().is_some_and(|e| !e.is_empty()), "P3", "a failed probe has no message");
    }
    let end = buf[..cap].iter().position(|b| *b == 0);
    let reply = end.and_then(|n| serde_json::from_slice::<Value>(&buf[..n]).ok());
    let Some(reply) = reply else {
        return Err(("P5", "the outcome line is not NUL-terminated JSON".to_string()));
    };
    let event = serde_json::from_slice::<Value>(line)
        .ok()
        .is_some_and(|v| v.get("event").is_some_and(|e| !e.is_null()));
    require(
        event || !needs_response || reply["reinforced"] == json!(false),
        "P4",
        "a probe without a response was reinforced",
    )
}

/// Faults the harness must notice.
fn self_test(what: &str) {
    match what {
        "panic" => panic!("self test"),
        "alloc" => drop(std::hint::black_box(vec![1u8; HEAP_LIMIT + 1])),
        "hang" => std::thread::sleep(std::time::Duration::from_secs(600)),
        _ => {}
    }
}
