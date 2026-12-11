//! Budgeted cross-document prefix search. See docs/bridge.md for the wire contract.

use super::{branch_symbols, Ctx, Index, Reader};
use crate::{die, docstarts::DocStarts};
use std::{ffi::OsString, fs::File, os::unix::fs::FileExt};

const DEFAULT_ROW_BUDGET: u64 = 32;
const MAX_PROBE_BYTES: u64 = 4096;
const USAGE: &str = "usage: xsa bridge <container> --from-pos P --exclude-doc D --corpus FILE [--max-len N] [--min-len N] [--row-budget R]";

type Interval = (u64, u64);

/// Path of the previous backward search. Dropping a byte on the right is NOT
/// an FM step. Only the common suffix of the two byte strings can be reused.
struct SuffixPath {
    previous_len: usize,
    intervals: Vec<Interval>, // index k is the interval after k reverse symbols
}

impl SuffixPath {
    fn interval(&mut self, cx: &mut Ctx<'_>, reversed: &[u8], len: usize) -> Interval {
        let work = &reversed[reversed.len() - len..];
        let previous = &reversed[reversed.len() - self.previous_len..];
        let shared = work
            .iter()
            .zip(previous)
            .take_while(|(a, b)| a == b)
            .count();
        self.intervals.truncate(shared + 1);
        let mut span = self.intervals[shared];
        for sym in &work[shared..] {
            span = cx.search_from(span, std::slice::from_ref(sym));
            if span.0 == span.1 {
                die("bridge: source prefix absent from index; --corpus must be the indexed tape");
            }
            self.intervals.push(span);
        }
        self.previous_len = len;
        span
    }
}

struct Witness {
    len: usize,
    interval: Interval,
    pos: u64,
    doc: u64,
    offset: u64,
}

struct Answer {
    best: Option<Witness>,
    exhausted: bool,
    rows: u64,
}

fn longest(cx: &mut Ctx<'_>, ds: &DocStarts, excluded: u64, query: &[u8], budget: u64) -> Answer {
    let mut answer = Answer {
        best: None,
        exhausted: false,
        rows: 0,
    };
    if budget == 0 {
        answer.exhausted = true;
        return answer;
    }
    let (reversed, valid) = branch_symbols(cx.idx, query);
    if valid != query.len() {
        die("bridge: source byte absent from index; --corpus must be the indexed tape");
    }
    let mut path = SuffixPath {
        previous_len: 0,
        intervals: vec![(0, cx.idx.n())],
    };
    let mut len = query.len();
    let mut failed: Option<(usize, Interval)> = None;
    loop {
        let (l, r) = path.interval(cx, &reversed, len);
        // Every row in the failed (longer prefix's) interval is already
        // proven excluded. Skip that whole range, including for budget=last row.
        let (a, b) = failed.map_or((r, r), |(_, span)| span);
        assert!(l <= a && b <= r, "BRIDGE_INTERVAL_NOT_NESTED");
        let mut hit = None;
        for row in (l..a).chain(b..r) {
            if answer.rows == budget {
                answer.exhausted = true;
                return answer; // an unfinished probe establishes no bound
            }
            answer.rows += 1;
            let (pos, _) = cx.locate_steps(row);
            let (doc, start) = ds.rank_start(pos);
            if doc != excluded {
                hit = Some(Witness {
                    len,
                    interval: (l, r),
                    pos,
                    doc,
                    offset: pos - start,
                });
                break;
            }
        }
        if let Some(witness) = hit {
            answer.best = Some(witness);
            if len == query.len() {
                return answer;
            }
        } else {
            failed = Some((len, (l, r)));
        }
        let high = failed.expect("full-length success already returned").0;
        let low = answer.best.as_ref().map_or(0, |w| w.len);
        if high - low <= 1 {
            return answer;
        }
        // Seed a usable partial after the full-length miss, then bisect.
        len = if low == 0 { 1 } else { low + (high - low) / 2 };
    }
}

pub(crate) fn command(raw: &[OsString]) {
    let mut args = raw.iter();
    let container = args
        .next()
        .and_then(|s| s.to_str())
        .unwrap_or_else(|| die(USAGE));
    let (mut from, mut excluded, mut corpus, mut max_len, mut min_len) = (None, None, None, None, None);
    let mut budget = DEFAULT_ROW_BUDGET;
    while let Some(flag) = args.next() {
        let flag = flag.to_str().unwrap_or_else(|| die(USAGE));
        let value = args
            .next()
            .unwrap_or_else(|| die(&format!("bridge: {flag} needs a value")));
        let number = || {
            value
                .to_str()
                .and_then(|v| v.parse::<u64>().ok())
                .unwrap_or_else(|| die(&format!("bridge: {flag} expects a non-negative integer")))
        };
        match flag {
            "--from-pos" => from = Some(number()),
            "--exclude-doc" => excluded = Some(number()),
            "--corpus" => corpus = Some(value),
            "--max-len" => max_len = Some(number()),
            "--min-len" => min_len = Some(number()),
            "--row-budget" => budget = number(),
            _ => die(&format!("bridge: unknown option {flag}\n{USAGE}")),
        }
    }
    let from = from.unwrap_or_else(|| die("bridge: --from-pos is required"));
    let excluded = excluded.unwrap_or_else(|| die("bridge: --exclude-doc is required"));
    let corpus = corpus
        .unwrap_or_else(|| die("bridge: --corpus FILE is required; the index stores no text"));
    if max_len == Some(0) {
        die("bridge: --max-len must be >= 1");
    }
    let min_len = min_len.unwrap_or(1);
    if min_len == 0 {
        die("bridge: --min-len must be >= 1");
    }
    let reader = Reader::open(container).unwrap_or_else(|e| die(&e));
    let text_len = reader.n - 1;
    if from >= text_len {
        die(&format!(
            "bridge: --from-pos {from} outside text length {text_len}"
        ));
    }
    let file = File::open(corpus).unwrap_or_else(|e| die(&format!("bridge: open --corpus: {e}")));
    let size = file
        .metadata()
        .unwrap_or_else(|e| die(&format!("bridge: stat --corpus: {e}")))
        .len();
    if size != text_len {
        die(&format!(
            "bridge: --corpus length {size} != indexed text length {text_len}"
        ));
    }
    let ds = DocStarts::from_container(&reader);
    if excluded >= ds.docs {
        die(&format!(
            "bridge: --exclude-doc {excluded} outside {} documents",
            ds.docs
        ));
    }
    let (source_doc, _) = ds.rank_start(from);
    let end = if source_doc + 1 < ds.docs {
        ds.select(source_doc + 1)
    } else {
        text_len
    };
    let len = max_len.unwrap_or(u64::MAX).min(end - from);
    if len > MAX_PROBE_BYTES {
        die(&format!("bridge: effective length {len} exceeds prototype rank-work limit {MAX_PROBE_BYTES}; retry with --max-len {MAX_PROBE_BYTES} or less"));
    }
    if min_len > len {
        die(&format!(
            "bridge: --min-len {min_len} exceeds effective maximum length {len}; retry with a shorter --min-len"
        ));
    }
    let read = |at, len| {
        let mut buf = vec![0; len];
        file.read_exact_at(&mut buf, at)
            .unwrap_or_else(|e| die(&format!("bridge: read --corpus at {at}: {e}")));
        buf
    };
    let query = read(from, len as usize);
    let index = Index::open(reader, 1).unwrap_or_else(|e| die(&e));
    let mut cx = index.ctx();
    let answer = longest(&mut cx, &ds, excluded, &query, budget);
    let w = answer.best.as_ref().filter(|w| w.len as u64 >= min_len);
    if let Some(w) = w {
        if read(w.pos, w.len) != query[..w.len] {
            die("bridge: witness bytes disagree with source prefix; --corpus must be the indexed tape");
        }
    }
    println!(
        "{}",
        serde_json::json!({
            "L": w.map_or(0, |w| w.len), "found": u8::from(w.is_some()),
            "complete": !answer.exhausted, "budget_exhausted": answer.exhausted,
            "rows_examined": answer.rows, "row_budget": budget, "min_len": min_len,
            "lf_steps": cx.steps, "rank_calls": cx.ranks,
            "from_pos": from, "source_docid": source_doc, "exclude_doc": excluded, "effective_max_len": len,
            "interval": w.map(|w| w.interval), "position": w.map(|w| w.pos),
            "docid": w.map(|w| w.doc), "doc_offset": w.map(|w| w.offset),
        })
    );
}
