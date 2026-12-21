//! Single-pipe m20 experiment. Request order *within* a position bucket is
//! rank order. Keep just its one-byte selector in rank order, not a u64 rank
//! in every request and every answer. Nothing here is a durable checkpoint.
use super::{ctx, forward::Prefix, Docs};
use std::{
    fs::File,
    io::{self, BufReader, BufWriter, Read, Seek, Write},
    os::unix::io::FromRawFd,
    path::Path,
    time::Instant,
};

#[derive(Clone, Copy, PartialEq, Eq)]
pub(super) enum Mode {
    Direct,
    Profile,
    Bucket,
    Carry,
    Sideband,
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
Some(Some("carry")) => Ok(Self::Carry),
            Some(Some("sideband")) => Ok(Self::Sideband),
            _ => Err(io::Error::other(
                "XSA_M20_LOOKUPS expects direct, profile, bucket, carry or sideband",
            )),
        }
    }
    pub(super) fn name(self) -> &'static str {
        match self {
            Self::Direct => "direct",
            Self::Profile => "profile",
            Self::Bucket => "bucket",
            Self::Carry => "carry",
            Self::Sideband => "sideband",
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

// ---------------------------------------------------------------------------
// Exact LCP-carry reconstruction (prototype).
//
// Rank order is suffix order, so adjacent rows normally already share most of
// the nine bytes depth eight can read. Keep the previous row's nine-byte prefix
// as a carry, take `min(h,9)` bytes from it, and resolve only the missing
// suffix bytes. Those bytes are requested into position-range buckets and
// answered by one storage-order walk per bucket (`Prefix::visit_range`), so the
// context phase has no per-row random text access at all. Requests and answers
// are unnamed scratch files; only the exact answer bytes cross the rank-order
// replay. No public row, member or container byte changes.
pub(super) struct CarryStats {
    pub read_s: f64,
    pub write_s: f64,
    pub bucket_s: f64,
    pub replay_s: f64,
    pub requests: u64,
    pub answer_bytes: u64,
    pub buckets: usize,
}

const LEN_SHIFT: u32 = 56;

fn put_request(out: &mut BufWriter<File>, start: usize, len: usize) -> io::Result<()> {
    debug_assert!(len <= 9 && start < (1usize << 56));
    out.write_all(&(((start as u64) | ((len as u64) << LEN_SHIFT)).to_le_bytes()))
}
fn request_parts(r: u64) -> (usize, usize) {
    ((r & ((1u64 << LEN_SHIFT) - 1)) as usize, (r >> LEN_SHIFT) as usize)
}

/// `input` is the row stream (stdin). When it is a regular file (the shard
/// route) the same bytes are re-opened through `/proc/self/fd/0` for the replay
/// pass; a pipe is spooled once so the prototype also works on the single-pipe
/// route. `row_file`, when supplied by the caller, is authoritative.
pub(super) fn carry(
    input: &mut impl Read,
    output: &mut impl Write,
    text: &Prefix,
    docs: &Docs,
    trie: &mut ctx::Builder,
    rows: usize,
    dir: &Path,
    row_file: Option<&Path>,
) -> io::Result<CarryStats> {
    let n = text.len();
    let width = width(n + 1);
    let buckets = (n + 1).div_ceil(width);
    let stdin_is_file = std::fs::metadata("/proc/self/fd/0")
        .map(|m| m.file_type().is_file())
        .unwrap_or(false);
    let row_path = row_file.map(|p| p.to_path_buf()).or_else(|| {
        stdin_is_file.then(|| std::path::PathBuf::from("/proc/self/fd/0"))
    });
    let mut row_spool = if row_path.is_none() { Some(spool(dir)?) } else { None };
    let mut requests: Vec<_> = (0..buckets).map(|_| spool(dir)).collect::<io::Result<_>>()?;
    let mut counts = vec![0u64; buckets];
    let mut packet = vec![0u8; 32768 * 12];
    let mut left = rows;
    let mut index = 0usize;
    let (mut read_s, mut write_s, mut request_bytes) = (0.0f64, 0.0f64, 0u64);
    let bucket_clock = Instant::now();
    let mut bucket_s = 0.0f64;
    while left > 0 {
        let take = left.min(packet.len() / 12);
        let bytes = &mut packet[..take * 12];
        let t = Instant::now();
        if let Some(path) = &row_path {
            // The shard route hands this child its row file on stdin. Re-open
            // the same regular file so the rank pass and replay each see all
            // rows from offset zero.
            let _ = path;
            input.read_exact(bytes)?;
        } else {
            input.read_exact(bytes)?;
        }
        read_s += t.elapsed().as_secs_f64();
        let t = Instant::now();
        output.write_all(bytes)?;
        write_s += t.elapsed().as_secs_f64();
        if let Some(s) = &mut row_spool {
            s.write_all(bytes)?;
        }
        for r in bytes.chunks_exact(12) {
            let tag = u32::from_le_bytes(r[8..12].try_into().unwrap());
            let p = u32::from_le_bytes(r[..4].try_into().unwrap()) as usize
                | (((tag as usize >> 9) & 2047) << 32);
            let h = u32::from_le_bytes(r[4..8].try_into().unwrap()) as usize
                | (((tag as usize >> 20) & 2047) << 32);
            if p > n {
                return Err(io::Error::other("carry: row position exceeds corpus"));
            }
            let m = (n - p).min(9);
            let shared = if index == 0 { 0 } else { h.min(m) };
            if shared < m {
                let start = p + shared;
                let len = m - shared;
                let b = start / width;
                put_request(&mut requests[b], start, len)?;
                counts[b] += 1;
                request_bytes += len as u64;
            }
            index += 1;
        }
        left -= take;
    }
    if index != rows {
        return Err(io::Error::other("carry: row count does not match XSA_CTX_ROWS"));
    }
    if row_path.is_none() {
        let mut extra = [0u8; 1];
        if input.read(&mut extra)? != 0 {
            return Err(io::Error::other("carry: extra ordered rows"));
        }
    }
    for r in &mut requests {
        r.flush()?;
    }

    // Storage-order answer pass. A bucket's requests arrive in rank order; a
    // position chain makes the text walk answer each exactly once, preserving
    // that order in the packed answer stream.
    let mut answers = Vec::with_capacity(buckets);
    for (b, request) in requests.into_iter().enumerate() {
        let first = b * width;
        let end = (first + width).min(n);
        let count = counts[b] as usize;
        if count == 0 {
            answers.push(reader(request)?);
            continue;
        }
        let mut req = reader(request)?;
        let mut raw_bytes = vec![0u8; count * 8];
        req.read_exact(&mut raw_bytes)?;
        let raw: Vec<u64> = raw_bytes.chunks_exact(8)
            .map(|b| u64::from_le_bytes(b.try_into().unwrap())).collect();
        let mut head = vec![u32::MAX; end - first];
        let mut next = vec![0u32; count];
        let mut offsets = vec![0u64; count];
        let mut total = 0u64;
        for (j, &r) in raw.iter().enumerate() {
            let (start, len) = request_parts(r);
            let at = start - first;
            if at >= head.len() || len == 0 || len > 9 {
                return Err(io::Error::other("carry: invalid bucket request"));
            }
            next[j] = head[at];
            head[at] = j as u32;
            offsets[j] = total;
            total += len as u64;
        }
        let mut packed = vec![0u8; total as usize];
        text.visit_range(first, end, |p, bytes| {
            let mut j = head[p - first];
            while j != u32::MAX {
                let (_, len) = request_parts(raw[j as usize]);
                let at = offsets[j as usize] as usize;
                packed[at..at + len].copy_from_slice(&bytes[..len]);
                j = next[j as usize];
            }
        });
        let mut out = spool(dir)?;
        out.write_all(&packed)?;
        answers.push(reader(out)?);
    }
    bucket_s += bucket_clock.elapsed().as_secs_f64();

    // Rank-order replay: carry + exact missing bytes, then the same feed call
    // the direct path makes. The row bytes themselves were already echoed.
    let replay_clock = Instant::now();
    let mut rows_in: Box<dyn Read> = match &row_path {
        Some(path) => Box::new(io::BufReader::with_capacity(1 << 20, File::open(path)?)),
        None => Box::new(io::BufReader::with_capacity(
            1 << 20,
            row_spool.take().unwrap().into_inner().map_err(|e| io::Error::other(format!("carry spool: {e}")))?,
        )),
    };
    let mut carry = [0u8; 9];
    let mut carry_len = 0usize;
    let mut packet = vec![0u8; 32768 * 12];
    let mut left = rows;
    let mut index = 0usize;
    while left > 0 {
        let take = left.min(packet.len() / 12);
        let bytes = &mut packet[..take * 12];
        rows_in.read_exact(bytes)?;
        for r in bytes.chunks_exact(12) {
            let tag = u32::from_le_bytes(r[8..12].try_into().unwrap());
            let p = u32::from_le_bytes(r[..4].try_into().unwrap()) as usize
                | (((tag as usize >> 9) & 2047) << 32);
            let h = u32::from_le_bytes(r[4..8].try_into().unwrap()) as usize
                | (((tag as usize >> 20) & 2047) << 32);
            let rem = n - p;
            let m = rem.min(9);
            let shared = if index == 0 { 0 } else { h.min(m) };
            if shared > carry_len {
                return Err(io::Error::other("carry: row LCP exceeds carried prefix"));
            }
            let mut prefix = [0u8; 9];
            prefix[..shared].copy_from_slice(&carry[..shared]);
            if shared < m {
                let b = (p + shared) / width;
                answers[b].read_exact(&mut prefix[shared..m])?;
            }
            let (doc, avail) = if rem == 0 { (0, u64::MAX) } else { docs.at(p) };
            trie.feed(&prefix[..m], rem as u64, avail, doc);
            carry = prefix;
            carry_len = m;
            index += 1;
        }
        left -= take;
    }
    for mut a in answers {
        let mut extra = [0u8; 1];
        if a.read(&mut extra)? != 0 {
            return Err(io::Error::other("carry: unconsumed bucket answers"));
        }
    }
    let mut extra = [0u8; 1];
    if rows_in.read(&mut extra)? != 0 {
        return Err(io::Error::other("carry: extra ordered rows"));
    }
    let replay_s = replay_clock.elapsed().as_secs_f64();
    Ok(CarryStats {
        read_s,
        write_s,
        bucket_s,
        replay_s,
        requests: counts.iter().sum(),
        answer_bytes: request_bytes,
        buckets,
    })
}

// ---------------------------------------------------------------------------
// Exact pfp_rows-emitted LCP sideband (prototype).
//
// The row producer resolves the missing suffix bytes while the sort key is
// already live. The context worker reads rows and this file sequentially and
// performs no `Prefix::at` call at all. A 32-byte header carries the previous
// global row's nine-byte prefix for a shard-local first row.
pub(super) struct SidebandStats {
    pub read_s: f64,
    pub feed_s: f64,
    pub write_s: f64,
    pub rows: u64,
    pub bytes: u64,
}

const SIDEBAND_MAGIC: &[u8; 8] = b"XSBAND01";
const SIDEBAND_HEADER: usize = 32;

pub(super) fn sideband(
    input: &mut impl Read,
    output: &mut impl Write,
    docs: &Docs,
    trie: &mut ctx::Builder,
    n: usize,
    rows: usize,
    path: &Path,
    echo: bool,
) -> io::Result<SidebandStats> {
    let side_file = match std::env::var_os("XSA_CTX_SIDEBAND_FD") {
        Some(v) => {
            let fd: i32 = v.to_string_lossy().parse().map_err(|_| {
                io::Error::other("sideband: bad XSA_CTX_SIDEBAND_FD")
            })?;
            if fd < 0 {
                return Err(io::Error::other("sideband: negative XSA_CTX_SIDEBAND_FD"));
            }
            unsafe { File::from_raw_fd(fd) }
        }
        None => File::open(path)?,
    };
    // W110: one bounded 1 MiB read buffer and an in-place carry prefix; the
    // per-row loop copies only the missing payload bytes it actually needs
    // instead of a zeroed 9-byte prefix plus a BufReader read_exact call.
    let mut side_file = side_file;
    let mut side_buf = vec![0u8; 1 << 20];
    let mut side_at = 0usize;
    let mut side_end = 0usize;
    let mut fill_side = |need: usize, dst: &mut [u8], what: &str, done: u64| -> io::Result<()> {
        let mut got = 0usize;
        while got < need {
            if side_at == side_end {
                side_end = side_file.read(&mut side_buf)?;
                side_at = 0;
                if side_end == 0 {
                    return Err(io::Error::new(
                        io::ErrorKind::UnexpectedEof,
                        format!("{what} at row {done}: failed to fill whole buffer"),
                    ));
                }
            }
            let take = (side_end - side_at).min(need - got);
            dst[got..got + take].copy_from_slice(&side_buf[side_at..side_at + take]);
            side_at += take;
            got += take;
        }
        Ok(())
    };
    let mut header = [0u8; SIDEBAND_HEADER];
    fill_side(SIDEBAND_HEADER, &mut header, "sideband: truncated header", 0)?;
    if &header[..8] != SIDEBAND_MAGIC {
        return Err(io::Error::other("sideband: bad magic"));
    }
    // DOCUMENT ELISION IS DEFERRED. pfp_rows has no authoritative document
    // oracle, so every producer header is flags=0 (need9): the exact raw nine
    // bytes, including across a document boundary. Flag 1 is reserved for an
    // emitter that can prove the clamp.
    let doc_elide = match header[18] {
        0 => false,
        1 => true,
        _ => return Err(io::Error::other("sideband: unsupported flags")),
    };
    let mut carry = [0u8; 9];
    let mut carry_len = header[8] as usize;
    if carry_len > 9 {
        return Err(io::Error::other("sideband: impossible carry length"));
    }
    carry.copy_from_slice(&header[9..18]);
    let mut packet = vec![0u8; 32768 * 12];
    let (mut read_s, mut feed_s, mut write_s) = (0.0f64, 0.0f64, 0.0f64);
    let mut left = rows;
    let mut done = 0u64;
    let mut answer_bytes = 0u64;
    while left > 0 {
        let take = left.min(packet.len() / 12);
        let bytes = &mut packet[..take * 12];
        let t = Instant::now();
        input.read_exact(bytes)?;
        read_s += t.elapsed().as_secs_f64();
        let t = Instant::now();
        for r in bytes.chunks_exact(12) {
            let tag = u32::from_le_bytes(r[8..12].try_into().unwrap());
            let p = u32::from_le_bytes(r[..4].try_into().unwrap()) as usize
                | (((tag as usize >> 9) & 2047) << 32);
            let h = u32::from_le_bytes(r[4..8].try_into().unwrap()) as usize
                | (((tag as usize >> 20) & 2047) << 32);
            if p > n {
                return Err(io::Error::other("sideband: row position exceeds corpus"));
            }
            let rem = n - p;
            let m = rem.min(9);
            let shared = h.min(m);
            if shared > carry_len {
                return Err(io::Error::other("sideband: LCP exceeds carried prefix"));
            }
            let (doc, avail) = if rem == 0 { (0, u64::MAX) } else { docs.at(p) };
            // The pfp_rows emitter can only elide when it has an authoritative
            // document oracle. Such a sideband says so in header flag 1.
            let elide = doc_elide && m == 9 && h < 9 && avail <= 8;
            let missing = m - shared - usize::from(elide);
            if missing > 0 {
                fill_side(missing, &mut carry[shared..m], "sideband: truncated payload", done)?;
                answer_bytes += missing as u64;
            }
            if elide {
                carry[shared + missing] = 0;
            }
            if doc_elide {
                trie.feed(&carry[..m], rem as u64, avail, doc);
            } else {
                // W110: the row frame's h is the exact LCP with the previous row.
                trie.feed_with_lcp(&carry[..m], rem as u64, avail, doc, h as u64);
            }
            carry_len = m;
            done += 1;
        }
        feed_s += t.elapsed().as_secs_f64();
        if echo {
            let t = Instant::now();
            output.write_all(bytes)?;
            write_s += t.elapsed().as_secs_f64();
        }
        left -= take;
    }
    drop(fill_side);
    if side_at != side_end {
        return Err(io::Error::other("sideband: unconsumed payload bytes"));
    }
    let mut extra = [0u8; 1];
    if side_file.read(&mut extra)? != 0 {
        return Err(io::Error::other("sideband: unconsumed payload bytes"));
    }
    if done != rows as u64 {
        return Err(io::Error::other("sideband: row count mismatch"));
    }
    Ok(SidebandStats { read_s, feed_s, write_s, rows: done, bytes: answer_bytes })
}
