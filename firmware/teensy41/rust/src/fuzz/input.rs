//! One input: a `load` line and the calls made after it, with a
//! one-line text form so the input can be sent to another process, kept
//! in a file and replayed.

use std::fmt::Write;

#[derive(Clone, Debug, PartialEq)]
pub enum Op {
    Load(Vec<u8>),
    Step(f64, bool),
    Probe(Vec<u8>, usize),
    Reset,
    Unload,
    SelfTest(String),
}

#[derive(Clone, Debug, PartialEq)]
pub struct Input {
    pub line: Vec<u8>,
    pub ops: Vec<Op>,
}

impl Input {
    /// `<line>;<op>;...`, with `;`, `%` and bytes outside printable ASCII
    /// written as `%XX`.
    pub fn encode(&self) -> String {
        let mut s = escape(&self.line);
        for op in &self.ops {
            s.push(';');
            match op {
                Op::Load(line) => write!(s, "load {}", escape(line)),
                Op::Step(now, event) => write!(s, "step {now:?} {event}"),
                Op::Probe(line, cap) => write!(s, "probe {cap} {}", escape(line)),
                Op::Reset => write!(s, "reset"),
                Op::Unload => write!(s, "unload"),
                Op::SelfTest(what) => write!(s, "selftest {what}"),
            }
            .expect("write to a String");
        }
        s
    }

    pub fn decode(text: &str) -> Option<Self> {
        let mut parts = text.trim_end_matches(['\r', '\n']).split(';');
        let line = unescape(parts.next()?)?;
        let ops = parts.map(decode_op).collect::<Option<Vec<_>>>()?;
        Some(Self { line, ops })
    }
}

fn decode_op(text: &str) -> Option<Op> {
    let (name, rest) = text.split_once(' ').unwrap_or((text, ""));
    Some(match name {
        "load" => Op::Load(unescape(rest)?),
        "step" => {
            let (now, event) = rest.split_once(' ')?;
            Op::Step(now.parse().ok()?, event.parse().ok()?)
        }
        "probe" => {
            let (cap, line) = rest.split_once(' ')?;
            Op::Probe(unescape(line)?, cap.parse().ok()?)
        }
        "reset" => Op::Reset,
        "unload" => Op::Unload,
        "selftest" => Op::SelfTest(rest.to_string()),
        _ => return None,
    })
}

fn escape(bytes: &[u8]) -> String {
    bytes.iter().fold(String::new(), |mut s, &b| {
        if (b' '..=b'~').contains(&b) && !b";%".contains(&b) {
            s.push(char::from(b));
        } else {
            let _ = write!(s, "%{b:02X}");
        }
        s
    })
}

fn unescape(text: &str) -> Option<Vec<u8>> {
    let bytes = text.as_bytes();
    let mut out = Vec::with_capacity(bytes.len());
    let mut i = 0;
    while i < bytes.len() {
        if bytes[i] == b'%' {
            out.push(u8::from_str_radix(text.get(i + 1..i + 3)?, 16).ok()?);
            i += 3;
        } else {
            out.push(bytes[i]);
            i += 1;
        }
    }
    Some(out)
}

#[test]
fn an_input_survives_the_text_form() {
    let input = Input {
        line: b"{\"a\": [1, 2]; 100%, %41}\n\xff".to_vec(),
        ops: vec![
            Op::Step(f64::INFINITY, true),
            Op::Step(5e-324, false),
            Op::Probe(b"{}".to_vec(), 3),
            Op::Load(vec![0]),
            Op::Reset,
            Op::Unload,
        ],
    };
    assert_eq!(Input::decode(&input.encode()), Some(input.clone()));
    assert!(!input.encode().contains('\n'));
}
