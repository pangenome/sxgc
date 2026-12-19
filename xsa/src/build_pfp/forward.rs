//! Position-only navigation for the finisher's nine-byte forward slice. One
//! ephemeral file, shared by all finish workers (including separate shards).
use super::{check_signal, columns, Fail};
use memmap2::Mmap;
use std::{
    fs::{self, File},
    io,
    path::Path,
};

const PAGE: usize = 256; // At most PAGE occurrence starts in the local bisect.

fn map(path: &Path) -> io::Result<Mmap> {
    // Driver holds the scratch lock. Sealed inputs outlive the finish workers.
    unsafe { Mmap::map(&File::open(path)?) }
}

fn word(bytes: &[u8], i: usize) -> usize {
    u64::from_le_bytes(bytes[i * 8..i * 8 + 8].try_into().unwrap()) as usize
}

fn put(bytes: &mut [u8], i: usize, value: usize) {
    bytes[i * 8..i * 8 + 8].copy_from_slice(&(value as u64).to_le_bytes());
}

pub(super) fn nav_bytes(n: u64, m: u64) -> u64 {
    (m + 1) * 8 + 8 * (n.div_ceil(PAGE as u64) + 1)
}

// Each ordinal's text start, then the owner of each page base. Both have an
// exclusive sentinel. The 43-bit input bound makes all byte extents fit u64.
// Rebuilt once per emit attempt, never once per range, shard or finish window.
pub(super) fn prepare(cols: &Path, n: usize) -> Result<tempfile::NamedTempFile, Fail> {
    let open_err = |e: io::Error| format!("prepare forward context in {}: {e}", cols.display());
    let tape_path = cols.join("parse.u64");
    let ids = columns::read_ids(&tape_path).map_err(|e| format!("forward context: {e}"))?;
    let tape = map(&tape_path).map_err(open_err)?;
    let vocab = map(&cols.join("vocab")).map_err(open_err)?;
    let m = ids.m as usize;
    if m == 0 || tape.len() as u64 != columns::ids_size(&ids) || vocab.len() < 16 {
        return Err(Fail::Run(
            "forward context: invalid parse or vocab extent".into(),
        ));
    }
    let first = word(&vocab, 0);
    if !(16..=vocab.len()).contains(&first)
        || first % 8 != 0
        || word(&vocab, first / 8 - 1) != vocab.len()
    {
        return Err(Fail::Run("forward context: invalid vocab offsets".into()));
    }
    let k = first / 8 - 1;
    let meta = columns::read_type(&cols.join("typemeta")).map_err(|e| format!("forward context: {e}"))?;
    if meta.k as usize != k || meta.m as usize != m || meta.n != n as u64 {
        return Err(Fail::Run("forward context: typemeta geometry differs from vocab/parse".into()));
    }
    let terminal = meta.terminal as usize;
    let file = tempfile::NamedTempFile::new_in(cols).map_err(open_err)?;
    file.as_file()
        .set_len(nav_bytes(n as u64, m as u64))
        .map_err(open_err)?;
    // No readers until prepare returns. Write entire 8-byte slots, not an
    // untyped flush count (and the vocab payload need not be word-aligned).
    let mut nav = unsafe { memmap2::MmapMut::map_mut(file.as_file()) }.map_err(open_err)?;
    let (starts, pages) = nav.split_at_mut((m + 1) * 8);
    let (mut pos, mut page) = (0, 0);
    for j in 0..m {
        if j % 65536 == 0 {
            check_signal()?;
        }
        let id = columns::load_packed(&tape, j as u64, ids.width) as usize;
        if id >= k {
            return Err(Fail::Run("forward context: invalid parse ID".into()));
        }
        let start = word(&vocab, id);
        let end = word(&vocab, id + 1);
        let overlap = if id == terminal { 0 } else { 8 };
        let width = end
            .checked_sub(start)
            .and_then(|w| w.checked_sub(overlap))
            .filter(|&w| w > 0 && w <= n - pos && start >= first && end <= vocab.len())
            .ok_or_else(|| Fail::Run("forward context: invalid vocab entry extent".into()))?;
        put(starts, j, pos);
        pos += width;
        while page * PAGE < pos {
            put(pages, page, j);
            page += 1;
        }
    }
    if pos != n {
        return Err(Fail::Run(
            "forward context: parse does not cover corpus".into(),
        ));
    }
    put(starts, m, n);
    put(pages, page, m);
    Ok(file)
}

pub(super) enum Prefix {
    // Private standalone row consumers may be called with a fabricated row
    // stream and no PFP columns. The product driver always supplies navigation.
    Raw(Mmap),
    Types {
        vocab: Mmap,
        tape: Mmap,
        nav: Mmap,
        n: usize,
        width: u8,
        m: usize,
    },
}
impl Prefix {
    pub(super) fn open(raw: &str, nav_path: Option<&String>) -> io::Result<Self> {
        let Some(path) = nav_path.map(Path::new) else {
            return Ok(Self::Raw(map(Path::new(raw))?));
        };
        let cols = path
            .parent()
            .ok_or_else(|| io::Error::other("missing context columns"))?;
        let n = fs::metadata(raw)?.len(); // extent only, no RAW mapping
        let tape_path = cols.join("parse.u64");
        let ids = columns::read_ids(&tape_path)?;
        let tape = map(&tape_path)?;
        if tape.len() as u64 != columns::ids_size(&ids) {
            return Err(io::Error::other("forward context: invalid parse extent"));
        }
        let nav = map(path)?;
        if nav.len() as u64 != nav_bytes(n, ids.m) || word(&nav, ids.m as usize) != n as usize {
            return Err(io::Error::other(
                "forward context: navigation extent differs from corpus",
            ));
        }
        Ok(Self::Types {
            vocab: map(&cols.join("vocab"))?,
            tape,
            nav,
            n: n as usize,
            width: ids.width,
            m: ids.m as usize,
        })
    }
    pub(super) fn len(&self) -> usize {
        match self {
            Self::Raw(raw) => raw.len(),
            Self::Types { n, .. } => *n,
        }
    }
    // One directory probe per nonempty bucket; then one tape ID and one
    // vocab offset per occurrence fragment, not per position. The borrowed
    // type includes eight bytes of overlap even at the bucket edge.
    pub(super) fn visit_range(&self, first: usize, end: usize, mut visit: impl FnMut(usize, &[u8])) {
        if first == end { return; }
        match self {
            Self::Raw(raw) => {
                for p in first..end { visit(p, &raw[p..(p + 9).min(raw.len())]); }
            }
            Self::Types { tape, nav, vocab, n, width, m } => {
                let mut ord = word(nav, *m + 1 + first / PAGE);
                while word(nav, ord + 1) <= first { ord += 1; }
                let mut p = first;
                while p < end {
                    let start = word(nav, ord);
                    let stop = end.min(word(nav, ord + 1));
                    let base = word(vocab, columns::load_packed(tape, ord as u64, *width) as usize);
                    for pos in p..stop {
                        let off = base + (pos - start);
                        visit(pos, &vocab[off..off + 9.min(n - pos)]);
                    }
                    ord += 1;
                    p = stop;
                }
            }
        }
    }
    pub(super) fn at(&self, p: usize) -> &[u8] {
        let take = (self.len() - p).min(9);
        if take == 0 {
            return &[];
        } // END owns no phrase
        match self {
            Self::Raw(raw) => &raw[p..p + take],
            Self::Types {
                vocab, tape, nav, width, m, ..
            } => {
                let page = *m + 1 + p / PAGE;
                let mut lo = word(nav, page);
                let mut hi = word(nav, page + 1) + 1;
                while lo + 1 < hi {
                    let mid = (lo + hi) / 2;
                    if word(nav, mid) <= p {
                        lo = mid;
                    } else {
                        hi = mid;
                    }
                }
                let id = columns::load_packed(tape, lo as u64, *width) as usize;
                let base = word(vocab, id) + (p - word(nav, lo));
                // At least one owned byte remains; the next eight are already
                // the overlap. In the terminal entry `take` stops at corpus END.
                &vocab[base..base + take]
            }
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    // Give the actual finish reader a sparse all-zero RAW of the right length;
    // the oracle, and only the oracle, has the original text.
    fn check_all_positions(text: &[u8], cols: &Path) {
        let nav = prepare(cols, text.len()).unwrap_or_else(|_| panic!("prepare failed"));
        let zero = tempfile::NamedTempFile::new().unwrap();
        zero.as_file().set_len(text.len() as u64).unwrap();
        let name = nav.path().to_str().unwrap().to_string();
        let prefix = Prefix::open(zero.path().to_str().unwrap(), Some(&name)).unwrap();
        for start in (0..text.len()).step_by(1117) {
            prefix.visit_range(start, (start + 1117).min(text.len()), |p, bytes| {
                assert_eq!(bytes, &text[p..(p + 9).min(text.len())], "range position {p}");
            });
        }
        let mut bytes = 0u64;
        for p in 0..=text.len() {
            let got = prefix.at(p);
            assert_eq!(got, &text[p..(p + 9).min(text.len())], "position {p}");
            bytes += got.len() as u64;
        }
        eprintln!(
            "forward positions={} logical_bytes={bytes} raw_zeroed=true",
            text.len() + 1
        );
    }

    #[test]
    fn forward_dense_starts_giant_and_end() {
        // Synthetic valid type spans. Cross multiple one-byte strides, a 16 KiB
        // stride with no interior starts, and a terminal entry without overlap.
        let mut text = vec![b'a'; 8193];
        text.extend((0..16397).map(|i| (i % 251) as u8));
        let mut starts: Vec<_> = (0..=8193).collect();
        starts.extend([8193 + 16384, text.len()]);
        let spans: Vec<_> = starts
            .windows(2)
            .map(|s| &text[s[0]..(s[1] + 8).min(text.len())])
            .collect();
        let mut words = spans.clone();
        words.sort_unstable();
        words.dedup();
        let cols = tempfile::tempdir().unwrap();
        let m = spans.len() as u64;
        let k = words.len() as u64;
        let w = columns::width_for(k - 1);
        let mut ids = vec![0u8; columns::HEADER as usize + m as usize * w as usize];
        ids[..8].copy_from_slice(columns::IDS_MAGIC);
        ids[8..16].copy_from_slice(&m.to_le_bytes());
        ids[16..24].copy_from_slice(&k.to_le_bytes());
        ids[24..32].copy_from_slice(&(w as u64).to_le_bytes());
        for (i, word) in spans.iter().enumerate() {
            let id = words.binary_search(word).unwrap() as u64;
            let at = columns::HEADER as usize + i * w as usize;
            for j in 0..w as usize { ids[at + j] = (id >> (8 * j)) as u8; }
        }
        fs::write(cols.path().join("parse.u64"), ids).unwrap();
        let mut at = 8 * (words.len() + 1);
        let mut file = Vec::new();
        for w in &words {
            file.extend_from_slice(&(at as u64).to_le_bytes());
            at += w.len();
        }
        file.extend_from_slice(&(at as u64).to_le_bytes());
        for w in words {
            file.extend_from_slice(w);
        }
        assert_ne!(file.len() % 8, 0, "exercise a non-aligned vocab payload");
        fs::write(cols.path().join("vocab"), file).unwrap();
        check_all_positions(&text, cols.path());
    }

    #[test]
    #[ignore = "qualification: set PFP_ORACLE_RAW and PFP_ORACLE_COLUMNS"]
    fn forward_real_columns_raw_zeroed() {
        let raw = std::env::var_os("PFP_ORACLE_RAW").unwrap();
        let cols = std::env::var_os("PFP_ORACLE_COLUMNS").unwrap();
        check_all_positions(&map(Path::new(&raw)).unwrap(), Path::new(&cols));
    }
}
