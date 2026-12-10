//! Single-pipe m20 experiment. Request order *within* a position bucket is
//! rank order. Keep just its one-byte selector in rank order, not a u64 rank
//! in every request and every answer. Nothing here is a durable checkpoint.
use super::{ctx, forward::Prefix, Docs};
use std::{
    fs::File,
    io::{self, BufReader, BufWriter, Read, Seek, Write},
    path::Path,
    time::Instant,
};

#[derive(Clone, Copy, PartialEq, Eq)]
pub(super) enum Mode {
    Direct,
    Profile,
    Bucket,
}
impl Mode {
    pub(super) fn get() -> io::Result<Self> {
        match std::env::var_os("XSA_M20_LOOKUPS")
            .as_deref()
            .map(|s| s.to_str())
        {
            None | Some(Some("direct")) => Ok(Self::Direct),
            Some(Some("profile")) => Ok(Self::Profile),
            Some(Some("bucket")) => Ok(Self::Bucket),
            _ => Err(io::Error::other(
                "XSA_M20_LOOKUPS expects direct, profile or bucket",
            )),
        }
    }
    pub(super) fn name(self) -> &'static str {
        match self {
            Self::Direct => "direct",
            Self::Profile => "profile",
            Self::Bucket => "bucket",
        }
    }
}

// Depth eight uses at most nine bytes. Both suffix length and document
// availability may be clamped to nine *for feed only*. Never clamp the
// prefix at a document boundary: its full bytes order the trie.
type Answer = [u8; 14];
fn answer(bytes: &[u8], doc: u32, avail: u64) -> Answer {
    let mut a = [0; 14];
    a[..4].copy_from_slice(&doc.to_le_bytes());
    a[4] = ((bytes.len() as u8) << 4) | avail.min(9) as u8;
    a[5..5 + bytes.len()].copy_from_slice(bytes);
    a
}
fn feed(trie: &mut ctx::Builder, a: &Answer) {
    let len = a[4] >> 4;
    trie.feed(
        &a[5..5 + len as usize],
        len.into(),
        (a[4] & 15).into(),
        u32::from_le_bytes(a[..4].try_into().unwrap()),
    );
}

// Measurement only: split the ordinary rank-ordered lookups at packet
// granularity. Pack the same answers as the text-order resolver, with no
// per-row clocks or second probes that could warm the pages being measured.
#[derive(Default)]
pub(super) struct Profile {
    positions: Vec<(usize, u32, u64)>,
    answers: Vec<Answer>,
    doc_s: f64,
    prefix_s: f64,
}
impl Profile {
    pub(super) fn packet(
        &mut self,
        positions: impl Iterator<Item = io::Result<usize>>,
        text: &Prefix,
        docs: &Docs,
        trie: &mut ctx::Builder,
    ) -> io::Result<()> {
        let t = Instant::now();
        self.positions.clear();
        for p in positions {
            let p = p?;
            let (doc, avail) = if p == text.len() { (0, 0) } else { docs.at(p) };
            self.positions.push((p, doc, avail));
        }
        self.doc_s += t.elapsed().as_secs_f64();
        let t = Instant::now();
        self.answers.clear();
        for &(p, doc, avail) in &self.positions {
            self.answers.push(answer(text.at(p), doc, avail));
        }
        self.prefix_s += t.elapsed().as_secs_f64();
        for a in &self.answers {
            feed(trie, a);
        }
        Ok(())
    }
    pub(super) fn report(&self, rows: u64, feed_s: f64) {
        let resolve = self.doc_s + self.prefix_s;
        eprintln!("M20_LOOKUP_TIME mode=profile rows={rows} doc={:.6} prefix={:.6} resolve={resolve:.6} replay={:.6}",
                  self.doc_s, self.prefix_s, feed_s - resolve);
    }
}

const BUFFER: usize = 64 << 10;
fn width(rows: usize) -> usize {
    rows.div_ceil(256).max(64 << 10)
}
pub(super) fn workspace(rows: usize) -> usize {
    let w = width(rows);
    // One u64 rank-within-bucket and one packed answer per position;
    // one buffer per open stream, plus selector and transition buffers.
    22 * w.min(rows) + (rows.div_ceil(w) + 3) * BUFFER
}
fn spool(dir: &Path) -> io::Result<BufWriter<File>> {
    Ok(BufWriter::with_capacity(
        BUFFER,
        tempfile::tempfile_in(dir)?,
    ))
}
fn reader(stream: BufWriter<File>) -> io::Result<BufReader<File>> {
    let mut f = stream.into_inner()?;
    f.rewind()?;
    Ok(BufReader::with_capacity(BUFFER, f))
}

pub(super) struct Buckets {
    requests: Vec<BufWriter<File>>,
    selectors: BufWriter<File>,
    width: usize,
}
impl Buckets {
    pub(super) fn new(dir: &Path, rows: usize) -> io::Result<Self> {
        let width = width(rows);
        let requests = (0..rows.div_ceil(width))
            .map(|_| spool(dir))
            .collect::<io::Result<_>>()?;
        Ok(Self {
            requests,
            selectors: spool(dir)?,
            width,
        })
    }
    pub(super) fn request(&mut self, p: usize) -> io::Result<()> {
        let b = p / self.width;
        self.selectors.write_all(&[b as u8])?;
        self.requests[b].write_all(&(p as u64).to_le_bytes())
    }
    pub(super) fn finish(
        self,
        dir: &Path,
        text: &Prefix,
        docs: &Docs,
        trie: &mut ctx::Builder,
        route_s: f64,
    ) -> io::Result<()> {
        let n = text.len();
        let clock = Instant::now();
        let mut resolve_s = 0.;
        let mut doc = 0;
        let mut results = Vec::with_capacity(self.requests.len());
        for (b, req) in self.requests.into_iter().enumerate() {
            let first = b * self.width;
            let rows = self.width.min(n + 1 - first);
            let mut slot = vec![usize::MAX; rows];
            let mut req = reader(req)?;
            // The whole rank stream must be a permutation: precisely `rows`
            // distinct requests in this range, including the virtual END.
            for j in 0..rows {
                let mut bytes = [0; 8];
                req.read_exact(&mut bytes)?;
                let p = u64::from_le_bytes(bytes) as usize;
                if slot[p - first] != usize::MAX {
                    return Err(io::Error::other("m20: duplicate row position"));
                }
                slot[p - first] = j;
            }
            drop(req); // retire request extent before writing its answer extent
            let mut replies = vec![[0; 14]; rows];
            let t = Instant::now();
            text.visit_range(first, (first + rows).min(n), |p, bytes| {
                while docs.starts[doc + 1] <= p as u64 {
                    doc += 1;
                }
                replies[slot[p - first]] =
                    answer(bytes, doc as u32, docs.starts[doc + 1] - p as u64);
            });
            // END has no owner; its zero-initialized answer is the empty suffix.
            resolve_s += t.elapsed().as_secs_f64();
            let mut result = spool(dir)?;
            result.write_all(replies.as_flattened())?;
            results.push(reader(result)?);
        }
        let join_s = clock.elapsed().as_secs_f64();
        let clock = Instant::now();
        let mut selectors = reader(self.selectors)?;
        let mut keys = [0u8; 32768];
        let mut left = n + 1;
        while left > 0 {
            let take = left.min(keys.len());
            selectors.read_exact(&mut keys[..take])?;
            for &b in &keys[..take] {
                let mut a = [0; 14];
                results[b as usize].read_exact(&mut a)?;
                feed(trie, &a);
            }
            left -= take;
        }
        eprintln!("M20_LOOKUP_TIME mode=bucket rows={} buckets={} route={route_s:.6} resolve={resolve_s:.6} join={join_s:.6} replay={:.6}",
                  n + 1, results.len(), clock.elapsed().as_secs_f64());
        Ok(())
    }
}
