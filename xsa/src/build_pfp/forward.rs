//! Position-only navigation for the finisher's nine-byte forward slice. One
//! ephemeral file, shared by all finish workers (including separate shards).
use super::{check_signal, Fail};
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

pub(super) fn nav_bytes(n: u64, tape_bytes: u64) -> u64 {
    tape_bytes + 8 + 8 * (n.div_ceil(PAGE as u64) + 1)
}

// Each ordinal's text start, then the owner of each page base. Both have an
// exclusive sentinel. The 43-bit input bound makes all byte extents fit u64.
// Rebuilt once per emit attempt, never once per range, shard or finish window.
pub(super) fn prepare(cols: &Path, n: usize) -> Result<tempfile::NamedTempFile, Fail> {
    let open_err = |e: io::Error| format!("prepare forward context in {}: {e}", cols.display());
    let tape = map(&cols.join("parse.u64")).map_err(open_err)?;
    let vocab = map(&cols.join("vocab")).map_err(open_err)?;
    let m = tape.len() / 8;
    if m == 0 || tape.len() % 8 != 0 || vocab.len() < 16 {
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
    let terminal = word(&tape, m - 1);
    let file = tempfile::NamedTempFile::new_in(cols).map_err(open_err)?;
    file.as_file()
        .set_len(nav_bytes(n as u64, tape.len() as u64))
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
        let id = word(&tape, j);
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
        let tape = map(&cols.join("parse.u64"))?;
        let nav = map(path)?;
        if nav.len() as u64 != nav_bytes(n, tape.len() as u64)
            || word(&nav, tape.len() / 8) != n as usize
        {
            return Err(io::Error::other(
                "forward context: navigation extent differs from corpus",
            ));
        }
        Ok(Self::Types {
            vocab: map(&cols.join("vocab"))?,
            tape,
            nav,
            n: n as usize,
        })
    }
    pub(super) fn len(&self) -> usize {
        match self {
            Self::Raw(raw) => raw.len(),
            Self::Types { n, .. } => *n,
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
                vocab, tape, nav, ..
            } => {
                let page = tape.len() / 8 + 1 + p / PAGE;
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
                let id = word(tape, lo);
                let base = word(vocab, id) + (p - word(nav, lo));
                // At least one owned byte remains; the next eight are already
                // the overlap. In the terminal entry `take` stops at corpus END.
                &vocab[base..base + take]
            }
        }
    }
}
