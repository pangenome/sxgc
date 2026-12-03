//! xsa corpus — one streaming pass over a Wikipedia XML dump into an
//! in-band-framed corpus plus document sidecars.
//!
//!     xsa corpus --wikipedia <dump.xml.bz2|-> --out <dir> \
//!                [--separator 0x1e|none]
//!
//! There is no size limit: the pass always consumes the whole stream. Slicing a
//! source to N bytes is a job for `head` (or the bz2 tool of choice), not for the
//! indexer - a corpus that stops somewhere in the middle of a dump is a truncated
//! input, and this tool refuses truncated input elsewhere (rule 5). `corpus_bytes`
//! in the MANIFEST is a reported outcome, never a bound.
//!
//! The dump is never materialised: the compressed file is hashed in one pass,
//! then `bzip2 -dc` (or `pbzip2 -dc`) is spawned and its stdout is parsed as a
//! byte stream with a fixed 1 MiB window. Every document is written to
//! `corpus.bin` as
//!
//!     "<title>\n<body bytes>\x1E"      (default: --separator 0x1e)
//!     "<title>\n<body bytes>"          (--separator none)
//!
//! so a title is searchable in-band and `doc_id = rank_1E(pos)`. Body bytes are
//! copied verbatim out of `<text>` — no wikitext conversion, no XML entity
//! decoding: what is indexed is what the dump carries between the tags.
//!
//! Rule 1 (enforced, fatal): 0x1E cannot occur inside a body, because then the
//! separator would stop framing documents. At the end of the pass the emitted
//! 0x1E count must equal the document count; otherwise we exit non-zero and say
//! how many bytes of content collide with the separator.
//!
//! Sidecar layouts (also echoed verbatim into MANIFEST.json, all little-endian):
//!
//!   seps.bin   64B header, then doc_count u32 deltas, then anchors
//!              [0..4)   b"XSEP"
//!              [4..8)   u32 version = 1
//!              [8..12)  u32 flags: bit0 set = 0x1E is emitted between docs
//!              [12..16) u32 anchor_stride = 64
//!              [16..24) u64 doc_count
//!              [24..32) u64 corpus_bytes
//!              [32..40) u64 anchor_count = ceil(doc_count / 64)
//!              [40..48) u64 base = start offset of document 0 (0 today)
//!              then doc_count * u32: d[i] = start[i] - start[i-1], d[0] = start[0] - base
//!              then anchor_count * u64: absolute start offset of doc k*64
//!              rank_1E(pos): doc_id of the document whose start <= pos < start+1
//!              (in --separator 0x1e mode the 0x1E of doc i is at start[i+1]-1).
//!   titles.bin 20B header, then payload, then offsets, then lengths
//!              [0..4)    b"XTIT"
//!              [4..8)    u32 version = 1
//!              [8..12)   u32 doc_count
//!              [12..20)  u64 payload_bytes
//!              then payload_bytes of concatenated titles
//!              then doc_count * u32 offsets (relative to payload start)
//!              then doc_count * u16 lengths
//!
//! Determinism: corpus.bin / seps.bin / titles.bin carry no timestamps and the
//! pass is single-threaded and order-preserving, so the same dump produces
//! byte-identical sidecars. Only MANIFEST.json carries `finished_at`.
//!
//! Failure hygiene: the sidecars are written as `*.partial` and renamed into
//! place only after rule 1 has passed and every file is fsynced. MANIFEST.json
//! is written last, so its presence means the pass completed.

use std::fs::File;
use std::io::{self, BufWriter, ErrorKind, Read, Seek, SeekFrom, Write};
use std::path::{Path, PathBuf};
use std::process::{Child, Command, Stdio};
use std::time::Instant;

use sha2::{Digest, Sha256};

use crate::die;

/// The framing byte. 0x1E can never be part of a UTF-8 character (all
/// multi-byte sequences use bytes >= 0x80), so any occurrence inside content is
/// either a collision (fatal, see rule 1) or an explicitly requested no-op
/// (`--separator none`).
pub const SEP: u8 = 0x1E;
const ANCHOR_STRIDE: u64 = 64;
const SEP_MAGIC: &[u8] = b"XSEP";
const TITLE_MAGIC: &[u8] = b"XTIT";
const SEP_HEADER: u64 = 48;
const TITLE_HEADER: u64 = 20;
/// A single document larger than this aborts the pass instead of silently
/// reserving a terabyte of RAM for one page.
const MAX_DOC_BYTES: usize = 512 << 20;
const READ_BUF: usize = 1 << 20;
const WRITE_BUF: usize = 1 << 20;

macro_rules! ck {
    ($e:expr, $what:expr) => {
        $e.unwrap_or_else(|e| die(&format!("{}: {}", $what, e)))
    };
}

// ---------------------------------------------------------------------------
// CLI
// ---------------------------------------------------------------------------

pub fn command(args: &[String]) {
    // The Pile path is its own pass with its own sidecars; it shares only the
    // subcommand and the `--out` contract, so it is dispatched before the
    // Wikipedia argument grammar is applied.
    if args.iter().any(|a| a == "--pile-map") {
        return pile_command(args);
    }
    if args.iter().any(|a| a == "--pile-verify") {
        return pile_verify_command(args);
    }
    // CORPUS V2 (CORPUS_V2.md): the separator-free format for future datasets;
    // its own mode flags, dispatched before the Wikipedia grammar.
    if args.iter().any(|a| {
        a == "--v2-meta" || a == "--v2-materialize" || a == "--v2-reorder" || a == "--v2-verify" || a == "--v2-locate"
    }) {
        return crate::corpusv2::command(args);
    }
    let mut dump: Option<String> = None;
    let mut out: Option<String> = None;
    let mut sep_mode = true;
    let mut i = 0;
    while i < args.len() {
        match args[i].as_str() {
            "--wikipedia" if i + 1 < args.len() => {
                dump = Some(args[i + 1].clone());
                i += 2;
            }
            "--out" if i + 1 < args.len() => {
                out = Some(args[i + 1].clone());
                i += 2;
            }
            "--separator" if i + 1 < args.len() => {
                let v = args[i + 1].to_ascii_lowercase();
                sep_mode = match v.as_str() {
                    "0x1e" | "1e" | "30" => true,
                    "none" => false,
                    other => die(&format!(
                        "corpus: --separator {} not understood (want 0x1e or none)",
                        other
                    )),
                };
                i += 2;
            }
            "-h" | "--help" => usage(),
            other => die(&format!("corpus: unknown arg {}", other)),
        }
    }
    let dump = dump.unwrap_or_else(|| die("corpus: --wikipedia <dump.xml.bz2|-> is required"));
    let out = out.unwrap_or_else(|| die("corpus: --out <dir> is required"));

    let t0 = Instant::now();
    run(&dump, &out, sep_mode, t0);
}

const PILE_DEFAULT: &str = "/mnt/nvme2n1/erikg/pile.txt";
const SHARDS_DEFAULT: &str = "/mnt/nvme2n1/erikg/pile/EleutherAI_ThePile_v1/pile/train";

fn pile_command(args: &[String]) -> ! {
    let mut pile: Option<String> = None;
    let mut shards: Option<String> = None;
    let mut out: Option<String> = None;
    let mut limit: Option<u64> = None;
    let mut jobs = std::thread::available_parallelism().map(|n| n.get()).unwrap_or(1).min(32);
    let mut pile_sha256 = false;
    let mut i = 0;
    while i < args.len() {
        match args[i].as_str() {
            "--pile-map" => i += 1,
            "--pile" if i + 1 < args.len() => {
                pile = Some(args[i + 1].clone());
                i += 2;
            }
            "--shards" if i + 1 < args.len() => {
                shards = Some(args[i + 1].clone());
                i += 2;
            }
            "--out" if i + 1 < args.len() => {
                out = Some(args[i + 1].clone());
                i += 2;
            }
            "--limit-bytes" if i + 1 < args.len() => {
                limit = Some(args[i + 1].parse::<u64>().unwrap_or_else(|_| die("corpus: --limit-bytes expects a byte count")));
                i += 2;
            }
            "--jobs" | "-j" if i + 1 < args.len() => {
                jobs = args[i + 1].parse::<usize>().unwrap_or_else(|_| die("corpus: --jobs expects an integer")).max(1);
                i += 2;
            }
            "--pile-sha256" => {
                pile_sha256 = true;
                i += 1;
            }
            "-h" | "--help" => pile_usage(),
            other => die(&format!("corpus --pile-map: unknown arg {}", other)),
        }
    }
    let out = out.unwrap_or_else(|| die("corpus --pile-map: --out <dir> is required"));
    let a = crate::pilemap::BuildArgs {
        pile: pile.unwrap_or_else(|| PILE_DEFAULT.to_string()),
        shards: shards.unwrap_or_else(|| SHARDS_DEFAULT.to_string()),
        out,
        limit,
        jobs,
        pile_sha256,
    };
    crate::pilemap::build(&a);
    std::process::exit(0);
}

fn pile_verify_command(args: &[String]) -> ! {
    let mut map: Option<String> = None;
    let mut pile: Option<String> = None;
    let mut shards: Option<String> = None;
    let mut samples = 100usize;
    let mut jobs = std::thread::available_parallelism().map(|n| n.get()).unwrap_or(1).min(32);
    let mut i = 0;
    while i < args.len() {
        match args[i].as_str() {
            "--pile-verify" => i += 1,
            "--map" if i + 1 < args.len() => {
                map = Some(args[i + 1].clone());
                i += 2;
            }
            "--pile" if i + 1 < args.len() => {
                pile = Some(args[i + 1].clone());
                i += 2;
            }
            "--shards" if i + 1 < args.len() => {
                shards = Some(args[i + 1].clone());
                i += 2;
            }
            "--samples" if i + 1 < args.len() => {
                samples = args[i + 1].parse::<usize>().unwrap_or_else(|_| die("corpus --pile-verify: --samples expects an integer")).max(1);
                i += 2;
            }
            "--jobs" | "-j" if i + 1 < args.len() => {
                jobs = args[i + 1].parse::<usize>().unwrap_or_else(|_| die("corpus --pile-verify: --jobs expects an integer")).max(1);
                i += 2;
            }
            "-h" | "--help" => pile_usage(),
            other => die(&format!("corpus --pile-verify: unknown arg {}", other)),
        }
    }
    let a = crate::pilemap::VerifyArgs {
        map: map.unwrap_or_else(|| die("corpus --pile-verify: --map <dir> is required")),
        pile: pile.unwrap_or_else(|| PILE_DEFAULT.to_string()),
        shards,
        samples,
        jobs,
    };
    crate::pilemap::verify(&a);
    std::process::exit(0);
}

fn pile_usage() -> ! {
    eprintln!(
        "xsa corpus --pile-map --out <dir> [--pile FILE] [--shards DIR] [--limit-bytes N]\n\
         \x20                            [--jobs J] [--pile-sha256]\n\
         \x20   Document map for the concatenated Pile stream (pile.txt). Offsets come from the\n\
         \x20   shard record boundaries (shards 00..29 in filename order, records in file order,\n\
         \x20   each record's text followed by one 0x1E); pile.txt is then read once and every\n\
         \x20   document is checked byte for byte. Writes seps.bin (XSEP v1), titles.bin\n\
         \x20   (XTIT v1, the pile_set_name column) and meta.bin (XPM1 v1: offset, length,\n\
         \x20   shard, record, pile_set_name, internal 0x1E) plus MANIFEST.json.\n\
         \x20   `xsa query <container> --docs <dir>` reads them unchanged.\n\n\
         \x20   --limit-bytes   map only the first N bytes (a head slice); the cutting document\n\
         \x20                   keeps its identity and is flagged partial_tail\n\
         \x20   --jobs          shards decoded / verification windows in parallel (default: cores)\n\
         \x20   --pile-sha256   also record sha256(pile[0,corpus_bytes)) in MANIFEST.json\n\n\
         xsa corpus --pile-verify --map <dir> [--pile FILE] [--shards DIR] [--samples N]\n\
         \x20   Re-extract N (default 100) sampled documents from their shard records and\n\
         \x20   compare the bytes with pile.txt at the map's offsets. Documents whose text\n\
         \x20   contains a literal 0x1E are always included: those are the ones a 0x1E scan\n\
         \x20   would split."
    );
    std::process::exit(2);
}

fn usage() -> ! {
    eprintln!(
        "xsa corpus --wikipedia <dump.xml.bz2|-> --out <dir> [--separator 0x1e|none]

  One streaming pass over a Wikipedia XML dump (pages-articles style) into
  <dir>/corpus.bin (\"<title>\\n<body>\\x1E\" per document), seps.bin (authoritative
  document starts: u32 deltas + every-64th u64 anchor) and titles.bin
  (concatenated titles + u32 offsets + u16 lengths), plus MANIFEST.json.

  The compressed stream is decompressed by an external bzip2/pbzip2 -dc;
  '-' reads the compressed stream from stdin. Body bytes are copied verbatim
  between <text> tags (no wikitext conversion, no entity decoding), namespace
  filtering is not attempted: every <page> is indexed.

  --separator     default 0x1e frames documents in-band; none omits the byte
                  and leaves seps.bin as the only boundary record

  The whole dump is always consumed: there is no byte budget. To index only a
  prefix of a dump, slice the dump first (e.g. `head -c N`) - not this tool.

  Pile stream (pile.txt): `xsa corpus --pile-map --out DIR [--pile FILE]
  [--shards DIR] [--limit-bytes N]` builds the document map for the concatenated
  Pile (seps.bin, titles.bin = pile_set_name, meta.bin = offset/length/shard/
  record/set name/internal 0x1E), and `xsa corpus --pile-verify --map DIR
  [--samples N]` re-extracts sampled documents from their shards and compares
  bytes. Add --help to either for the details."
    );
    std::process::exit(2);
}

// ---------------------------------------------------------------------------
// Sinks
// ---------------------------------------------------------------------------

/// Sequential writer that hashes what it writes (corpus.bin is far too large to
/// read back for a checksum).
struct Sink {
    w: Option<BufWriter<File>>,
    h: Sha256,
    n: u64,
    what: String,
}

impl Sink {
    fn new(path: &Path) -> Sink {
        let f = File::create(path).unwrap_or_else(|e| die(&format!("create {}: {}", path.display(), e)));
        Sink {
            w: Some(BufWriter::with_capacity(WRITE_BUF, f)),
            h: Sha256::new(),
            n: 0,
            what: path.display().to_string(),
        }
    }
    fn put(&mut self, b: &[u8]) {
        let w = self.w.as_mut().unwrap();
        ck!(w.write_all(b), format!("write {}", self.what));
        self.h.update(b);
        self.n += b.len() as u64;
    }
    fn finish(mut self) -> (u64, String) {
        let mut w = self.w.take().unwrap();
        ck!(w.flush(), format!("flush {}", self.what));
        let f = ck!(w.into_inner(), format!("close {}", self.what));
        ck!(f.sync_all(), format!("fsync {}", self.what));
        let digest = format!("{:x}", self.h.finalize_reset());
        (self.n, digest)
    }
}

/// Sidecar writer whose header (doc counts, payload sizes) is only known at the
/// end: write zeroed placeholders, then patch the header and hash the finished
/// file. These files are small next to corpus.bin.
struct PatchFile {
    w: Option<BufWriter<File>>,
    path: PathBuf,
    n: u64,
}

impl PatchFile {
    fn new(path: &Path, placeholder: u64) -> PatchFile {
        let f = File::create(path).unwrap_or_else(|e| die(&format!("create {}: {}", path.display(), e)));
        let mut p = PatchFile {
            w: Some(BufWriter::with_capacity(WRITE_BUF, f)),
            path: path.to_path_buf(),
            n: 0,
        };
        p.put(&vec![0u8; placeholder as usize]);
        p
    }
    fn put(&mut self, b: &[u8]) {
        let w = self.w.as_mut().unwrap();
        ck!(w.write_all(b), format!("write {}", self.path.display()));
        self.n += b.len() as u64;
    }
    fn put_u32(&mut self, v: u32) {
        self.put(&v.to_le_bytes());
    }
    fn put_u64(&mut self, v: u64) {
        self.put(&v.to_le_bytes());
    }
    fn patch(&mut self, off: u64, b: &[u8]) {
        let w = self.w.as_mut().unwrap();
        let end = self.n;
        ck!(
            w.seek(SeekFrom::Start(off)),
            format!("seek {} to {}", self.path.display(), off)
        );
        ck!(w.write_all(b), format!("patch {}", self.path.display()));
        ck!(
            w.seek(SeekFrom::Start(end)),
            format!("seek {} back to {}", self.path.display(), end)
        );
    }
    fn finish(mut self) -> (u64, String, String) {
        let mut w = self.w.take().unwrap();
        ck!(w.flush(), format!("flush {}", self.path.display()));
        let f = ck!(w.into_inner(), format!("close {}", self.path.display()));
        ck!(f.sync_all(), format!("fsync {}", self.path.display()));
        let nl = ck!(f.metadata(), format!("stat {}", self.path.display())).len();
        if nl != self.n {
            die(&format!(
                "{}: wrote {} bytes but the file is {}",
                self.path.display(),
                self.n,
                nl
            ));
        }
        let digest = hash_file(&self.path);
        (self.n, digest, self.path.display().to_string())
    }
}

fn hash_file(path: &Path) -> String {
    let mut f = File::open(path).unwrap_or_else(|e| die(&format!("open {}: {}", path.display(), e)));
    let mut h = Sha256::new();
    let mut buf = vec![0u8; READ_BUF];
    loop {
        match f.read(&mut buf) {
            Ok(0) => break,
            Ok(n) => h.update(&buf[..n]),
            Err(e) if e.kind() == ErrorKind::Interrupted => continue,
            Err(e) => die(&format!("read {}: {}", path.display(), e)),
        }
    }
    format!("{:x}", h.finalize())
}

// ---------------------------------------------------------------------------
// Document emitter
// ---------------------------------------------------------------------------

struct Emitter {
    out: PathBuf,
    corpus: Option<Sink>,
    seps: Option<PatchFile>,
    titles: Option<PatchFile>,
    sep_mode: bool,
    doc_count: u64,
    corpus_bytes: u64,
    prev_start: u64,
    anchors: Vec<u64>,
    title_offsets: Vec<u32>,
    title_lens: Vec<u16>,
    title_payload: u64,
    /// 0x1E bytes found inside document content (collision or, with
    /// --separator none, simply part of the corpus).
    content_seps: u64,
    /// Documents that contain at least one 0x1E in their content.
    docs_with_content_sep: u64,
}

impl Emitter {
    /// `out` has already been claimed by `run` (created, and verified free of an
    /// existing pass). A refused pass must never leave something that looks like a
    /// corpus: the sidecars are written under `.partial` names and only renamed
    /// into place once rule 1 has passed and every file is fsynced.
    fn new(out: &Path, sep_mode: bool) -> Emitter {
        let corpus_path = out.join("corpus.bin.partial");
        let seps_path = out.join("seps.bin.partial");
        let titles_path = out.join("titles.bin.partial");
        Emitter {
            out: out.to_path_buf(),
            corpus: Some(Sink::new(&corpus_path)),
            seps: Some(PatchFile::new(&seps_path, SEP_HEADER)),
            titles: Some(PatchFile::new(&titles_path, TITLE_HEADER)),
            sep_mode,
            doc_count: 0,
            corpus_bytes: 0,
            prev_start: 0,
            anchors: Vec::new(),
            title_offsets: Vec::new(),
            title_lens: Vec::new(),
            title_payload: 0,
            content_seps: 0,
            docs_with_content_sep: 0,
        }
    }

    /// Append one document.
    fn doc(&mut self, title: &[u8], body: &[u8]) {
        if self.doc_count >= u32::MAX as u64 {
            die("corpus: more than 2^32-1 documents: the u32 delta/offset sidecars cannot address them");
        }
        if title.len() > u16::MAX as usize {
            die(&format!(
                "corpus: title of {} bytes does not fit the u16 titles.bin length column",
                title.len()
            ));
        }
        if title.iter().any(|&b| b == b'\n' || b == SEP) {
            die(&format!(
                "corpus: title contains a newline or 0x1E (first 64 bytes: {:?}); in-band framing is impossible",
                String::from_utf8_lossy(&title[..title.len().min(64)])
            ));
        }

        // seps.bin: delta of document starts, every 64th absolute anchor.
        let start = self.corpus_bytes;
        let delta = start - self.prev_start;
        if delta > u32::MAX as u64 {
            die(&format!(
                "corpus: document {} is {} bytes, more than a u32 delta can express",
                self.doc_count, delta
            ));
        }
        if self.doc_count % ANCHOR_STRIDE == 0 {
            self.anchors.push(start);
        }
        {
            let seps = self.seps.as_mut().unwrap();
            seps.put_u32(delta as u32);
        }
        self.prev_start = start;

        // titles.bin
        if self.title_payload + title.len() as u64 > u32::MAX as u64 {
            die("corpus: titles payload exceeds 2^32-1 bytes: titles.bin offsets are u32");
        }
        {
            let titles = self.titles.as_mut().unwrap();
            titles.put(title);
        }
        self.title_offsets.push(self.title_payload as u32);
        self.title_lens.push(title.len() as u16);
        self.title_payload += title.len() as u64;

        // corpus.bin
        let hits = count_byte(body, SEP);
        if hits > 0 {
            self.content_seps += hits;
            self.docs_with_content_sep += 1;
        }
        {
            let corpus = self.corpus.as_mut().unwrap();
            corpus.put(title);
            corpus.put(b"\n");
            corpus.put(body);
            if self.sep_mode {
                corpus.put(&[SEP]);
            }
        }
        self.corpus_bytes = start + title.len() as u64 + 1 + body.len() as u64 + u64::from(self.sep_mode);
        self.doc_count += 1;
    }

    /// Total number of 0x1E bytes the finished corpus.bin will carry.
    fn separator_count(&self) -> u64 {
        self.content_seps + if self.sep_mode { self.doc_count } else { 0 }
    }

    fn finish(mut self) -> Finished {
        // seps.bin trailer + header
        let anchor_count = self.anchors.len() as u64;
        {
            let seps = self.seps.as_mut().unwrap();
            for a in &self.anchors {
                seps.put_u64(*a);
            }
            let mut h = Vec::with_capacity(SEP_HEADER as usize);
            h.extend_from_slice(SEP_MAGIC);
            h.extend_from_slice(&1u32.to_le_bytes());
            h.extend_from_slice(&(u32::from(self.sep_mode)).to_le_bytes());
            h.extend_from_slice(&(ANCHOR_STRIDE as u32).to_le_bytes());
            h.extend_from_slice(&self.doc_count.to_le_bytes());
            h.extend_from_slice(&self.corpus_bytes.to_le_bytes());
            h.extend_from_slice(&anchor_count.to_le_bytes());
            h.extend_from_slice(&0u64.to_le_bytes()); // base
            assert_eq!(h.len() as u64, SEP_HEADER);
            seps.patch(0, &h);
        }
        // titles.bin offsets/lengths + header
        {
            let titles = self.titles.as_mut().unwrap();
            for o in &self.title_offsets {
                titles.put_u32(*o);
            }
            for l in &self.title_lens {
                titles.put(&l.to_le_bytes());
            }
            let mut h = Vec::with_capacity(TITLE_HEADER as usize);
            h.extend_from_slice(TITLE_MAGIC);
            h.extend_from_slice(&1u32.to_le_bytes());
            h.extend_from_slice(&(self.doc_count as u32).to_le_bytes());
            h.extend_from_slice(&self.title_payload.to_le_bytes());
            assert_eq!(h.len() as u64, TITLE_HEADER);
            titles.patch(0, &h);
        }
        let (corpus_bytes, corpus_sha) = self.corpus.take().unwrap().finish();
        if corpus_bytes != self.corpus_bytes {
            die(&format!(
                "corpus: corpus.bin is {} bytes but the document accounting says {}",
                corpus_bytes, self.corpus_bytes
            ));
        }
        let (seps_bytes, seps_sha, _) = self.seps.take().unwrap().finish();
        let (titles_bytes, titles_sha, _) = self.titles.take().unwrap().finish();
        let expected_seps = SEP_HEADER + 4 * self.doc_count + 8 * self.anchors.len() as u64;
        if seps_bytes != expected_seps {
            die(&format!(
                "corpus: seps.bin is {} bytes, layout says {}",
                seps_bytes, expected_seps
            ));
        }
        let expected_titles = TITLE_HEADER + self.title_payload + 6 * self.doc_count;
        if titles_bytes != expected_titles {
            die(&format!(
                "corpus: titles.bin is {} bytes, layout says {}",
                titles_bytes, expected_titles
            ));
        }
        // Every file is fsynced and consistent: publish the sidecars under
        // their final names. Until this point the pass is visibly incomplete.
        for name in ["corpus.bin", "seps.bin", "titles.bin"] {
            let part = self.out.join(format!("{}.partial", name));
            let done = self.out.join(name);
            ck!(
                std::fs::rename(&part, &done),
                format!("rename {} -> {}", part.display(), done.display())
            );
        }
        if let Ok(d) = File::open(&self.out) {
            ck!(d.sync_all(), format!("fsync {}", self.out.display()));
        }
        Finished {
            doc_count: self.doc_count,
            corpus_bytes,
            corpus_sha,
            seps_bytes,
            seps_sha,
            titles_bytes,
            titles_sha,
            anchor_count,
            content_seps: self.content_seps,
            docs_with_content_sep: self.docs_with_content_sep,
            separator_count: self.separator_count(),
        }
    }
}

/// Count occurrences of `b` exactly. The naive word trick
/// `(x - 0x01..) & !x & 0x80..` is only a *presence* test: borrow propagation
/// from a matching byte into a following 0x01 byte sets that byte's high bit
/// too, so `count_ones` over-counts. Measured on 80 GB of the Pile: 12892533
/// instead of 12892529, i.e. four invented separators, which is exactly the
/// kind of error that would corrupt a document count. This form is exact per
/// byte: `(v & 0x7f) + 0x7f` never carries out of its byte, and its high bit
/// (or v's own) is set for every non-zero v.
fn count_byte(hay: &[u8], b: u8) -> u64 {
    const LO: u64 = 0x7f7f_7f7f_7f7f_7f7f;
    let pat = u64::from_le_bytes([b; 8]);
    let mut n = 0u64;
    let mut i = 0;
    while i + 8 <= hay.len() {
        let x = u64::from_le_bytes(hay[i..i + 8].try_into().unwrap()) ^ pat;
        let m = !((((x & LO).wrapping_add(LO)) | x) | LO);
        n += m.count_ones() as u64;
        i += 8;
    }
    while i < hay.len() {
        n += u64::from(hay[i] == b);
        i += 1;
    }
    n
}

struct Finished {
    doc_count: u64,
    corpus_bytes: u64,
    corpus_sha: String,
    seps_bytes: u64,
    seps_sha: String,
    titles_bytes: u64,
    titles_sha: String,
    anchor_count: u64,
    content_seps: u64,
    docs_with_content_sep: u64,
    separator_count: u64,
}

// ---------------------------------------------------------------------------
// Streaming byte window over the decompressed XML
// ---------------------------------------------------------------------------

struct Stream<R: Read> {
    r: R,
    /// The decompressor is reaped the moment its stdout ends: a truncated or
    /// corrupt bzip2 stream must be named as the cause, not as "truncated XML".
    child: Option<Child>,
    buf: Vec<u8>,
    pos: usize,
    end: usize,
    base_abs: u64,
    eof: bool,
}

impl<R: Read> Stream<R> {
    fn new(r: R, child: Child) -> Stream<R> {
        Stream { r, child: Some(child), buf: vec![0u8; READ_BUF], pos: 0, end: 0, base_abs: 0, eof: false }
    }

    /// At EOF: a non-zero decompressor exit means the dump itself never decoded,
    /// so nothing after this point (including any XML error) is worth reporting.
    fn reap_at_eof(&mut self) {
        let mut child = match self.child.take() {
            Some(c) => c,
            None => return,
        };
        match child.wait() {
            Ok(st) if st.success() => {}
            Ok(st) => die(&format!(
                "corpus: decompressor failed ({}): truncated or invalid bzip2 stream; refusing to emit a short corpus",
                st
            )),
            Err(e) => die(&format!("corpus: waiting for the decompressor: {}", e)),
        }
    }

    fn abs_pos(&self) -> u64 {
        self.base_abs + self.pos as u64
    }

    fn avail(&self) -> usize {
        self.end - self.pos
    }

    /// Make at least `n` contiguous bytes visible (fewer only at EOF).
    fn ensure(&mut self, n: usize) -> io::Result<usize> {
        assert!(n <= self.buf.len(), "ensure({}) exceeds the {} byte window", n, self.buf.len());
        while self.avail() < n && !self.eof {
            if self.pos > 0 {
                self.buf.copy_within(self.pos..self.end, 0);
                self.base_abs += self.pos as u64;
                self.end -= self.pos;
                self.pos = 0;
            }
            match self.r.read(&mut self.buf[self.end..]) {
                Ok(0) => {
                    self.eof = true;
                    self.reap_at_eof();
                }
                Ok(k) => self.end += k,
                Err(e) if e.kind() == ErrorKind::Interrupted => {}
                Err(e) => return Err(e),
            }
        }
        Ok(self.avail())
    }

    fn fill(&mut self) -> io::Result<bool> {
        Ok(self.ensure(1)? > 0)
    }

    fn peek(&mut self) -> io::Result<Option<u8>> {
        if !self.fill()? {
            return Ok(None);
        }
        Ok(Some(self.buf[self.pos]))
    }

    fn bump(&mut self) {
        debug_assert!(self.pos < self.end);
        self.pos += 1;
    }

    /// Advance to the next occurrence of `byte` without consuming it.
    fn skip_to(&mut self, byte: u8) -> io::Result<bool> {
        loop {
            if !self.fill()? {
                return Ok(false);
            }
            let at = self.buf[self.pos..self.end].iter().position(|&b| b == byte);
            match at {
                Some(i) => {
                    self.pos += i;
                    return Ok(true);
                }
                None => self.pos = self.end,
            }
        }
    }

    /// Copy bytes into `sink` up to and including the first occurrence of
    /// `pat`. false = the stream ended first (sink holds everything remaining).
    fn scan_to(&mut self, pat: &[u8], sink: &mut Vec<u8>) -> io::Result<bool> {
        let first = pat[0];
        loop {
            if !self.fill()? {
                return Ok(false);
            }
            let at = {
                let hay = &self.buf[self.pos..self.end];
                match hay.iter().position(|&b| b == first) {
                    None => {
                        sink.extend_from_slice(hay);
                        None
                    }
                    Some(i) => {
                        sink.extend_from_slice(&hay[..i]);
                        Some(i)
                    }
                }
            };
            match at {
                None => self.pos = self.end,
                Some(i) => {
                    self.pos += i;
                    if self.ensure(pat.len())? < pat.len() {
                        sink.extend_from_slice(&self.buf[self.pos..self.end]);
                        self.pos = self.end;
                        return Ok(false);
                    }
                    if &self.buf[self.pos..self.pos + pat.len()] == pat {
                        self.pos += pat.len();
                        return Ok(true);
                    }
                    sink.push(self.buf[self.pos]);
                    self.pos += 1;
                }
            }
        }
    }

    fn starts_with(&mut self, s: &[u8]) -> io::Result<bool> {
        if self.ensure(s.len())? < s.len() {
            return Ok(false);
        }
        Ok(&self.buf[self.pos..self.pos + s.len()] == s)
    }
}

// ---------------------------------------------------------------------------
// XML structure pass
// ---------------------------------------------------------------------------

struct Parser<R: Read> {
    s: Stream<R>,
    stack: Vec<Vec<u8>>,
    scratch: Vec<u8>,
    title: Vec<u8>,
    has_title: bool,
    body: Vec<u8>,
    has_body: bool,
    revisions: u32,
    multi_revision_pages: u64,
    pages: u64,
    saw_root: bool,
    e: Emitter,
}

impl<R: Read> Parser<R> {
    fn new(s: Stream<R>, e: Emitter) -> Parser<R> {
        Parser {
            s,
            stack: Vec::new(),
            scratch: Vec::new(),
            title: Vec::new(),
            has_title: false,
            body: Vec::new(),
            has_body: false,
            revisions: 0,
            multi_revision_pages: 0,
            pages: 0,
            saw_root: false,
            e,
        }
    }

    fn at(&self) -> u64 {
        self.s.abs_pos()
    }

    /// Consume the whole stream. There is no early exit: every byte of the
    /// dump is read and validated, so a truncated input is always named.
    fn run(&mut self) {
        loop {
            match ck!(self.s.peek(), "read dump stream") {
                None => break,
                Some(b'<') => self.element(),
                Some(_) => {
                    // Character data outside any element of interest (whitespace
                    // between pages, <sitename> text, <comment> text...). Only
                    // <text> content is indexed, so this is skipped, but the
                    // stream is still fully consumed and validated.
                    ck!(self.s.skip_to(b'<'), "read dump stream");
                }
            }
        }
        if !self.stack.is_empty() {
            let open = self.stack.last().unwrap().clone();
            die(&format!(
                "corpus: truncated or malformed XML: stream ended at offset {} with <{}> still open",
                self.at(),
                String::from_utf8_lossy(&open)
            ));
        }
        if !self.saw_root {
            die("corpus: truncated or malformed XML: no <mediawiki> root element in the stream");
        }
    }

    /// Consume one markup item; called with the stream positioned on '<'.
    fn element(&mut self) {
        let start = self.at();
        self.s.bump(); // '<'
        match ck!(self.s.peek(), "read dump stream") {
            None => die(&format!("corpus: truncated XML: stream ended inside a tag opened at offset {}", start)),
            Some(b'!') => {
                self.s.bump();
                if ck!(self.s.starts_with(b"--"), "read dump stream") {
                    self.scratch.clear();
                    if !ck!(self.s.scan_to(b"-->", &mut self.scratch), "read dump stream") {
                        die(&format!("corpus: truncated XML: unterminated comment opened at offset {}", start));
                    }
                } else if ck!(self.s.starts_with(b"[CDATA["), "read dump stream") {
                    die(&format!(
                        "corpus: CDATA section at offset {} is not supported; refusing to guess at its content",
                        start
                    ));
                } else {
                    // <!DOCTYPE ...> and friends: no internal subset support is
                    // needed for MediaWiki dumps, and anything weird shows up
                    // later as a mismatched tag.
                    self.scratch.clear();
                    if !ck!(self.s.scan_to(b">", &mut self.scratch), "read dump stream") {
                        die(&format!("corpus: truncated XML: unterminated declaration at offset {}", start));
                    }
                }
            }
            Some(b'?') => {
                self.s.bump();
                self.scratch.clear();
                if !ck!(self.s.scan_to(b"?>", &mut self.scratch), "read dump stream") {
                    die(&format!("corpus: truncated XML: unterminated processing instruction at offset {}", start));
                }
            }
            Some(b'/') => {
                self.s.bump();
                let name = self.tag_name();
                self.close_tag(&name, start);
            }
            Some(_) => {
                let name = self.tag_name();
                self.open_tag(&name, start);
            }
        }
    }

    fn tag_name(&mut self) -> Vec<u8> {
        let mut name = Vec::new();
        loop {
            match ck!(self.s.peek(), "read dump stream") {
                None => die(&format!(
                    "corpus: truncated XML: stream ended inside a tag name at offset {}",
                    self.at()
                )),
                Some(c) if c == b'>' || c == b'/' || c.is_ascii_whitespace() => break,
                Some(c) => {
                    name.push(c);
                    self.s.bump();
                }
            }
        }
        if name.is_empty() {
            die(&format!("corpus: malformed XML: empty tag name at offset {}", self.at()));
        }
        name
    }

    /// Consume the rest of an open tag. Returns self_closing.
    fn tag_tail(&mut self, start: u64) -> bool {
        let mut quote: Option<u8> = None;
        let mut last = 0u8;
        loop {
            let c = match ck!(self.s.peek(), "read dump stream") {
                None => die(&format!("corpus: truncated XML: unterminated tag opened at offset {}", start)),
                Some(c) => c,
            };
            if let Some(q) = quote {
                if c == q {
                    quote = None;
                }
                last = c;
                self.s.bump();
                continue;
            }
            match c {
                b'"' | b'\'' => {
                    quote = Some(c);
                    last = c;
                }
                b'>' => {
                    self.s.bump();
                    return last == b'/';
                }
                _ => {
                    if !c.is_ascii_whitespace() {
                        last = c;
                    }
                }
            }
            self.s.bump();
        }
    }

    fn open_tag(&mut self, name: &[u8], start: u64) {
        let self_closing = self.tag_tail(start);
        let top = self.stack.last().map(|v| v.as_slice());

        if self_closing {
            // An empty element. Only <text/> carries meaning for us.
            if name == b"text" {
                self.require_in_revision(name, start);
                self.has_body = true;
                self.body.clear();
            }
            return;
        }

        match name {
            b"mediawiki" => {
                if !self.stack.is_empty() {
                    die(&format!("corpus: malformed XML: <mediawiki> at offset {} is not the root", start));
                }
                self.saw_root = true;
                self.stack.push(name.to_vec());
            }
            b"page" => {
                if top != Some(b"mediawiki".as_slice()) {
                    die(&format!(
                        "corpus: malformed XML: <page> at offset {} is not a child of <mediawiki>",
                        start
                    ));
                }
                self.title.clear();
                self.has_title = false;
                self.body.clear();
                self.has_body = false;
                self.revisions = 0;
                self.stack.push(name.to_vec());
            }
            b"revision" => {
                if !self.stack.iter().any(|n| n == b"page") {
                    die(&format!("corpus: malformed XML: <revision> at offset {} outside <page>", start));
                }
                self.revisions += 1;
                // Only the last revision of a page is indexed (dump dumps are
                // single-revision; history dumps are newest-last).
                self.body.clear();
                self.has_body = false;
                self.stack.push(name.to_vec());
            }
            b"title" => {
                if top == Some(b"page".as_slice()) {
                    if self.has_title {
                        die(&format!(
                            "corpus: malformed XML: page has two <title> elements (second at offset {})",
                            start
                        ));
                    }
                    self.title.clear();
                    if !ck!(self.s.scan_to(b"</title>", &mut self.title), "read dump stream") {
                        die(&format!("corpus: truncated XML: <title> opened at offset {} is unterminated", start));
                    }
                    if self.title.iter().any(|&b| b == b'\n' || b == SEP) {
                        die(&format!(
                            "corpus: title at offset {} contains a newline or 0x1E; in-band framing is impossible",
                            start
                        ));
                    }
                    self.has_title = true;
                } else {
                    // <title> outside a page (not present in MediaWiki dumps):
                    // consume it as an ordinary element.
                    self.stack.push(name.to_vec());
                }
            }
            b"text" => {
                self.require_in_revision(name, start);
                self.has_body = true;
                self.body.clear();
                if !ck!(self.s.scan_to(b"</text>", &mut self.body), "read dump stream") {
                    die(&format!("corpus: truncated XML: <text> opened at offset {} is unterminated", start));
                }
                if self.body.len() > MAX_DOC_BYTES {
                    die(&format!(
                        "corpus: one document body exceeds {} bytes; refusing to buffer it",
                        MAX_DOC_BYTES
                    ));
                }
            }
            _ => self.stack.push(name.to_vec()),
        }
    }

    fn require_in_revision(&self, name: &[u8], start: u64) {
        if self.stack.last().map(|v| v.as_slice()) != Some(b"revision".as_slice()) {
            die(&format!(
                "corpus: malformed XML: <{}> at offset {} is not a direct child of <revision>",
                String::from_utf8_lossy(name),
                start
            ));
        }
    }

    fn close_tag(&mut self, name: &[u8], start: u64) {
        // Optional whitespace before '>'.
        loop {
            match ck!(self.s.peek(), "read dump stream") {
                None => die(&format!("corpus: truncated XML: unterminated close tag at offset {}", start)),
                Some(b'>') => {
                    self.s.bump();
                    break;
                }
                Some(c) if c.is_ascii_whitespace() => self.s.bump(),
                Some(_) => die(&format!(
                    "corpus: malformed XML: junk in close tag </{}> at offset {}",
                    String::from_utf8_lossy(name),
                    start
                )),
            }
        }
        let open = match self.stack.pop() {
            None => die(&format!(
                "corpus: malformed XML: </{}> at offset {} closes nothing",
                String::from_utf8_lossy(name),
                start
            )),
            Some(v) => v,
        };
        if open != name {
            die(&format!(
                "corpus: malformed XML: </{}> at offset {} closes <{}>",
                String::from_utf8_lossy(name),
                start,
                String::from_utf8_lossy(&open)
            ));
        }

        if name == b"page" {
            if !self.has_title {
                die(&format!(
                    "corpus: malformed XML: page closed at offset {} has no <title>",
                    start
                ));
            }
            if self.revisions == 0 {
                die(&format!(
                    "corpus: malformed XML: page '{}' has no <revision>",
                    String::from_utf8_lossy(&self.title)
                ));
            }
            if !self.has_body {
                die(&format!(
                    "corpus: malformed XML: page '{}' has no <text> element",
                    String::from_utf8_lossy(&self.title)
                ));
            }
            if self.revisions > 1 {
                self.multi_revision_pages += 1;
            }
            self.pages += 1;
            // Copies are unavoidable here (the emitter outlives the page state)
            // and amount to one document of scratch memory.
            let title = std::mem::take(&mut self.title);
            let body = std::mem::take(&mut self.body);
            self.e.doc(&title, &body);
            self.title = title;
            self.body = body;
            self.title.clear();
            self.body.clear();
            self.has_title = false;
            self.has_body = false;
            self.revisions = 0;
        }
    }
}

// ---------------------------------------------------------------------------
// Driver
// ---------------------------------------------------------------------------

fn spawn_decompressor(dump: &str) -> (Child, String) {
    let mut last_err = String::new();
    for prog in ["pbzip2", "bzip2"] {
        let mut cmd = Command::new(prog);
        cmd.arg("-dc");
        if dump != "-" {
            cmd.arg(dump);
            cmd.stdin(Stdio::null());
        } else {
            cmd.stdin(Stdio::inherit());
        }
        cmd.stdout(Stdio::piped()).stderr(Stdio::inherit());
        match cmd.spawn() {
            Ok(c) => return (c, format!("{} -dc {}", prog, if dump == "-" { "<stdin>" } else { dump })),
            Err(e) if e.kind() == ErrorKind::NotFound => {
                last_err = format!("{}: {}", prog, e);
                continue;
            }
            Err(e) => die(&format!("corpus: cannot run {}: {}", prog, e)),
        }
    }
    die(&format!(
        "corpus: no bzip2 decompressor on PATH (tried pbzip2, bzip2; last error: {})",
        last_err
    ))
}

fn run(dump: &str, out: &str, sep_mode: bool, t0: Instant) {
    // 0. Claim the output directory first: a mis-typed --out must fail in
    //    milliseconds, not after hashing a 90 GB dump.
    let dst = Path::new(out);
    ck!(std::fs::create_dir_all(dst), format!("mkdir {}", dst.display()));
    for name in ["corpus.bin", "seps.bin", "titles.bin", "MANIFEST.json"] {
        for p in [dst.join(name), dst.join(format!("{}.partial", name))] {
            if p.exists() {
                die(&format!(
                    "corpus: {} already exists; refusing to mix a new pass into an old directory",
                    p.display()
                ));
            }
        }
    }

    // 1. Hash and size the compressed dump: MANIFEST identifies the input, and an
    //    unreadable path fails before a single page is parsed.
    let (dump_sha, dump_bytes) = if dump == "-" {
        (None, None)
    } else {
        let p = Path::new(dump);
        let md = std::fs::metadata(p).unwrap_or_else(|e| die(&format!("stat {}: {}", dump, e)));
        if !md.is_file() {
            die(&format!("corpus: {} is not a regular file", dump));
        }
        let mut magic = [0u8; 3];
        let mut f = File::open(p).unwrap_or_else(|e| die(&format!("open {}: {}", dump, e)));
        match f.read_exact(&mut magic) {
            Ok(()) => {
                if &magic != b"BZh" {
                    die(&format!(
                        "corpus: {} does not start with 'BZh': not a bzip2 stream (pass the compressed dump)",
                        dump
                    ));
                }
            }
            Err(e) => die(&format!("read {}: {}", dump, e)),
        }
        drop(f);
        let sha = hash_file(p);
        (Some(sha), Some(md.len()))
    };
    crate::trace_since("corpus_hash_input", t0);

    // 2. Decompress + parse + emit, all in one streaming pass.
    let t1 = Instant::now();
    let (mut child, decompressor) = spawn_decompressor(dump);
    let stdout = match child.stdout.take() {
        Some(s) => s,
        None => die("corpus: decompressor produced no stdout pipe"),
    };
    let emitter = Emitter::new(dst, sep_mode);
    let mut parser = Parser::new(Stream::new(stdout, child), emitter);
    parser.run();
    crate::trace_since("corpus_parse", t1);

    let pages = parser.pages;
    let multi_rev = parser.multi_revision_pages;

    // 3. The decompressor is reaped at EOF inside the stream (a non-zero exit
    //    there is a truncated or corrupt bzip2 stream, never a short corpus).

    // 4. Rule 1: the framing byte must equal the document count in separator mode.
    let doc_count = parser.e.doc_count;
    let sep_count = parser.e.separator_count();
    let content_seps = parser.e.content_seps;
    let docs_hit = parser.e.docs_with_content_sep;
    if sep_mode && sep_count != doc_count {
        die(&format!(
            "0x1E occurs inside document content (count={} docs={}); rerun with --separator none\n\
             xsa: note: {} of those {} 0x1E bytes came from document content ({} document(s) affected)\n\
             xsa: note: nothing was published; the incomplete sidecars keep their .partial names",
            sep_count, doc_count, content_seps, sep_count, docs_hit
        ));
    }

    if doc_count == 0 {
        die("corpus: the dump yielded 0 documents; refusing to emit an empty corpus");
    }

    // 5. Close the sidecars and write the manifest last (its presence means the
    //    pass completed and every sidecar is consistent).
    let t2 = Instant::now();
    let fin = parser.e.finish();
    crate::trace_since("corpus_finish", t2);

    let finished_at = iso8601_utc(now_unix());
    let manifest = serde_json::json!({
        "tool": "xsa corpus --wikipedia",
        "manifest_version": 1,
        "dump_path": dump,
        "dump_sha256": dump_sha,
        "dump_bytes_compressed": dump_bytes,
        "decompressor": decompressor,
        "separator": if sep_mode { "0x1e" } else { "none" },
        "separator_byte": if sep_mode { serde_json::json!(SEP) } else { serde_json::Value::Null },
        "doc_count": fin.doc_count,
        "corpus_bytes": fin.corpus_bytes,
        "separator_count": fin.separator_count,
        "separator_count_meaning": "number of 0x1E bytes in corpus.bin (emitted separators + any 0x1E inside content); rule 1 requires it to equal doc_count when --separator is 0x1e",
        "content_separator_bytes": fin.content_seps,
        "documents_with_content_separator": fin.docs_with_content_sep,
        "pages_parsed": pages,
        "pages_with_multiple_revisions": multi_rev,
        "namespace_filter": "none: every <page> is indexed regardless of namespace prefix",
        "entity_unescape": "none",
        "xml_entities": "not decoded: title and <text> bytes are copied verbatim from the XML",
        "sidecars": {
            "corpus.bin": { "bytes": fin.corpus_bytes, "sha256": fin.corpus_sha },
            "seps.bin": { "bytes": fin.seps_bytes, "sha256": fin.seps_sha, "anchor_count": fin.anchor_count, "anchor_stride": ANCHOR_STRIDE },
            "titles.bin": { "bytes": fin.titles_bytes, "sha256": fin.titles_sha }
        },
        "layout": {
            "corpus.bin": "<title>\\n<body bytes>\\x1E per document; the 0x1E is omitted with --separator none",
            "seps.bin": "48B header: b\"XSEP\", u32 version=1, u32 flags(bit0=0x1E emitted), u32 anchor_stride=64, u64 doc_count, u64 corpus_bytes, u64 anchor_count, u64 base; then doc_count*u32 LE deltas (d[0]=start[0]-base, d[i]=start[i]-start[i-1]); then anchor_count*u64 LE absolute start offsets of every 64th document. rank_1E(pos): document i with start[i] <= pos; with 0x1e framing the separator of doc i is at start[i+1]-1",
            "titles.bin": "20B header: b\"XTIT\", u32 version=1, u32 doc_count, u64 payload_bytes; then the concatenated titles; then doc_count*u32 LE offsets relative to payload start; then doc_count*u16 LE lengths"
        },
        "finished_at": finished_at
    });
    let mpath = Path::new(out).join("MANIFEST.json");
    let mut body = serde_json::to_string_pretty(&manifest)
        .unwrap_or_else(|e| die(&format!("serialise manifest: {}", e)));
    body.push('\n');
    let mut f = File::create(&mpath).unwrap_or_else(|e| die(&format!("create {}: {}", mpath.display(), e)));
    ck!(f.write_all(body.as_bytes()), format!("write {}", mpath.display()));
    ck!(f.sync_all(), format!("fsync {}", mpath.display()));

    println!(
        "xsa corpus: docs={} corpus_bytes={} separators={} separator={} seps.bin={} titles.bin={} sha256(corpus.bin)={}",
        fin.doc_count,
        fin.corpus_bytes,
        fin.separator_count,
        if sep_mode { "0x1e" } else { "none" },
        fin.seps_bytes,
        fin.titles_bytes,
        fin.corpus_sha
    );
    println!("xsa corpus: manifest {}", mpath.display());
    crate::trace_since("corpus_wall", t0);
}

// ---------------------------------------------------------------------------
// THE CANONICAL DATASET (`xsa build --input FILE|DIR`, `xsa build --dataset DIR`)
//
// Every input the builder accepts becomes a DATASET DIR with exactly four
// pieces; nothing else is looked for and nothing else is required:
//
//   corpus.bin    the pure byte stream. NO in-band framing is added and none is
//                 required: XSEP owns the documents, never suffix order, so
//                 separator bytes never participate in the sort.
//   seps.bin      XSEP v1 (the layout at the top of this file), flags = 0
//                 (no separator is emitted), anchor_stride 64, base 0.
//   names.tsv     doc_index TAB name, one line per document, in order.
//   MANIFEST.json kind, the source paths, per-source sha256+bytes, the corpus
//                 sha256+bytes, doc_count and names_count. Deterministic: no
//                 timestamps, so the same sources yield the same manifest.
//
// `--input FILE` is ONE document: the file's bytes verbatim, name = basename,
// starts = [0]. `--input DIR` is one document per regular file, concatenated
// in ascending file-name BYTE order, depth 1 only (subdirectories, symlinks
// and zero-byte files are refused by name). `--dataset DIR` builds from an
// existing dataset after validating every piece against its manifest. All
// three lanes then run the UNCHANGED --pfp path; plain bytes are the default
// interpretation everywhere and no bytes are ever sniffed.
// ---------------------------------------------------------------------------

/// The four pieces of a dataset dir, by name: a missing one is refused BY NAME.
pub const DATASET_FILES: [&str; 4] = ["corpus.bin", "seps.bin", "names.tsv", "MANIFEST.json"];

/// What a materialized or validated dataset proves about itself.
pub struct DatasetInfo {
    pub kind: String,
    pub corpus_bytes: u64,
    pub corpus_sha256: String,
    pub doc_count: u64,
    pub names_count: u64,
    /// (path, sha256, bytes) of every source, in document order.
    pub sources: Vec<(String, String, u64)>,
}

/// Copy `src` into `out` while hashing: the corpus is written once and the
/// MANIFEST's source and corpus digests come from the same bytes.
fn copy_hashing(src: &Path, out: &mut impl Write) -> std::io::Result<(u64, String)> {
    let mut f = File::open(src)?;
    let mut h = Sha256::new();
    let mut buf = vec![0u8; 1 << 20];
    let mut n = 0u64;
    loop {
        let got = f.read(&mut buf)?;
        if got == 0 {
            break;
        }
        h.update(&buf[..got]);
        out.write_all(&buf[..got])?;
        n += got as u64;
    }
    Ok((n, format!("{:x}", h.finalize())))
}

fn hash_bytes(b: &[u8]) -> String {
    format!("{:x}", Sha256::digest(b))
}

/// XSEP v1 writer: 48-byte header, u32 deltas, then every-`stride`-th absolute
/// start. The same layout every existing map carries, so the build path reads
/// degenerate datasets with the one decoder it already has.
fn write_xsep(path: &Path, starts: &[u64], corpus_bytes: u64, stride: u64) -> std::io::Result<u64> {
    let anchors = starts.iter().enumerate().filter(|(i, _)| *i as u64 % stride == 0).count() as u64;
    let mut b = Vec::with_capacity(48 + 4 * starts.len() + 8 * anchors as usize);
    b.extend_from_slice(b"XSEP");
    b.extend_from_slice(&1u32.to_le_bytes()); // version
    b.extend_from_slice(&0u32.to_le_bytes()); // flags: no separator emitted
    b.extend_from_slice(&(stride as u32).to_le_bytes());
    b.extend_from_slice(&(starts.len() as u64).to_le_bytes());
    b.extend_from_slice(&corpus_bytes.to_le_bytes());
    b.extend_from_slice(&anchors.to_le_bytes());
    b.extend_from_slice(&0u64.to_le_bytes()); // base: document 0 starts at 0
    for (i, &s) in starts.iter().enumerate() {
        let d = if i == 0 { s } else { s - starts[i - 1] };
        b.extend_from_slice(&u32::try_from(d).map_err(|_| {
            std::io::Error::new(std::io::ErrorKind::InvalidInput, "document gap exceeds u32")
        })?.to_le_bytes());
    }
    for (i, &s) in starts.iter().enumerate() {
        if i as u64 % stride == 0 {
            b.extend_from_slice(&s.to_le_bytes());
        }
    }
    std::fs::write(path, &b)?;
    Ok(b.len() as u64)
}

fn name_ok(name: &str) -> Result<(), String> {
    if name.contains(['\t', '\r', '\n']) {
        return Err(format!(
            "document name {name:?} contains a tab, CR or LF and cannot be a names.tsv line"
        ));
    }
    Ok(())
}

/// Write the four pieces of a finished dataset (called with every document's
/// start already known). The MANIFEST is fully deterministic.
fn write_dataset(
    dir: &Path,
    kind: &str,
    order: Option<&str>,
    sources: &[(String, String, u64)],
    starts: &[u64],
    names: &[String],
    corpus_bytes: u64,
    corpus_sha256: &str,
) -> Result<(u64, String, u64, String), String> {
    let wr = |name: &str| {
        std::fs::OpenOptions::new()
            .create(true)
            .truncate(true)
            .write(true)
            .open(dir.join(name))
            .map_err(|e| format!("create {}: {}", dir.join(name).display(), e))
    };
    let mut names_f = std::io::BufWriter::new(wr("names.tsv")?);
    for (i, n) in names.iter().enumerate() {
        writeln!(names_f, "{i}\t{n}").map_err(|e| format!("write names.tsv: {e}"))?;
    }
    names_f.flush().map_err(|e| format!("write names.tsv: {e}"))?;
    let seps_bytes = write_xsep(&dir.join("seps.bin"), starts, corpus_bytes, ANCHOR_STRIDE)
        .map_err(|e| format!("write seps.bin: {e}"))?;
    let seps_sha = hash_bytes(&std::fs::read(dir.join("seps.bin")).map_err(|e| format!("read seps.bin: {e}"))?);
    let names_bytes = std::fs::metadata(dir.join("names.tsv")).map_err(|e| format!("stat names.tsv: {e}"))?.len();
    let names_sha = hash_bytes(&std::fs::read(dir.join("names.tsv")).map_err(|e| format!("read names.tsv: {e}"))?);
    let mut manifest = serde_json::json!({
        "tool": "xsa build",
        "manifest_version": 1,
        "kind": kind,
        "sources": sources.iter().map(|(p, s, z)| serde_json::json!({
            "path": p, "sha256": s, "bytes": z,
        })).collect::<Vec<_>>(),
        "doc_count": starts.len(),
        "names_count": names.len(),
        "corpus_bin": { "bytes": corpus_bytes, "sha256": corpus_sha256 },
        "seps_bin": { "bytes": seps_bytes, "sha256": seps_sha,
                      "doc_count": starts.len(), "anchor_stride": ANCHOR_STRIDE,
                      "corpus_bytes": corpus_bytes },
        "names_tsv": { "bytes": names_bytes, "sha256": names_sha, "lines": names.len() },
        "layout": {
            "corpus.bin": "the pure byte stream: no in-band framing; XSEP owns the documents",
            "seps.bin": "XSEP v1: 48B header (b\"XSEP\", u32 version=1, u32 flags=0, u32 anchor_stride, u64 doc_count, u64 corpus_bytes, u64 anchor_count, u64 base=0), then doc_count*u32 LE deltas, then anchor_count*u64 LE absolute starts",
            "names.tsv": "doc_index TAB name, one line per document, in order",
        },
    });
    if let Some(rule) = order {
        manifest["order"] = serde_json::json!(rule);
    }
    let body = serde_json::to_string_pretty(&manifest).map_err(|e| format!("serialise manifest: {e}"))? + "\n";
    std::fs::write(dir.join("MANIFEST.json"), body.as_bytes())
        .map_err(|e| format!("write MANIFEST.json: {e}"))?;
    Ok((seps_bytes, seps_sha, names_bytes, names_sha))
}

/// `--input FILE`: one document, the file's bytes verbatim, name = basename,
/// starts = [0]. No other ceremony.
pub fn materialize_file_dataset(src: &Path, dir: &Path) -> Result<DatasetInfo, String> {
    let md = std::fs::metadata(src).map_err(|e| format!("--input {}: {e}", src.display()))?;
    if !md.is_file() {
        return Err(format!("--input {}: not a regular file", src.display()));
    }
    if md.len() == 0 {
        return Err(format!(
            "--input {}: the file is empty: the corpus must be nonempty",
            src.display()
        ));
    }
    let name = src
        .file_name()
        .map(|n| n.to_string_lossy().into_owned())
        .unwrap_or_else(|| src.display().to_string());
    name_ok(&name)?;
    let mut corpus = std::io::BufWriter::new(
        std::fs::File::create(dir.join("corpus.bin"))
            .map_err(|e| format!("create {}: {e}", dir.join("corpus.bin").display()))?,
    );
    let (corpus_bytes, corpus_sha) = copy_hashing(src, &mut corpus)
        .map_err(|e| format!("--input {}: {e}", src.display()))?;
    corpus.flush().map_err(|e| format!("write corpus.bin: {e}"))?;
    let sources = vec![(src.display().to_string(), corpus_sha.clone(), corpus_bytes)];
    write_dataset(dir, "single-file", None, &sources, &[0], &[name], corpus_bytes, &corpus_sha)?;
    Ok(DatasetInfo {
        kind: "single-file".to_string(),
        corpus_bytes,
        corpus_sha256: corpus_sha,
        doc_count: 1,
        names_count: 1,
        sources,
    })
}

/// The directory lane's order rule, stated once: file-name bytes, ascending.
pub const DIR_ORDER_RULE: &str = "documents are the directory's direct regular files concatenated \
    in ascending file-name byte order (depth 1: subdirectories, symlinks and empty \
    files are refused by name)";

/// `--input DIR`: one document per regular file, concatenated in ascending
/// file-name byte order, starts recorded, names = file names.
pub fn materialize_dir_dataset(src: &Path, dir: &Path) -> Result<DatasetInfo, String> {
    let what = format!("--input {}:", src.display());
    let mut files: Vec<(std::ffi::OsString, PathBuf)> = Vec::new();
    for entry in std::fs::read_dir(src).map_err(|e| format!("{what} {e}"))? {
        let entry = entry.map_err(|e| format!("{what} {e}"))?;
        let path = entry.path();
        let md = match std::fs::metadata(&path) {
            Ok(md) => md,
            Err(e) => return Err(format!("{what} cannot read {}: {e}", path.display())),
        };
        if md.is_dir() {
            return Err(format!(
                "{what} {} is a subdirectory: the directory lane reads exactly its direct \
                 regular files (depth 1); recursion is not implemented",
                path.display()
            ));
        }
        if !md.is_file() {
            return Err(format!(
                "{what} {} is not a regular file (symlinks are refused: pass the file itself)",
                path.display()
            ));
        }
        if md.len() == 0 {
            return Err(format!(
                "{what} {} is empty: every file is one document and two documents cannot \
                 start at the same byte",
                path.display()
            ));
        }
        files.push((entry.file_name(), path));
    }
    if files.is_empty() {
        return Err(format!("{what} the directory holds no regular files: refusing an empty document set"));
    }
    // THE ORDER RULE: file-name BYTES, ascending - '10' < '2' < 'a', no locale,
    // no numeric cleverness, stated in --help.
    files.sort_by(|a, b| a.0.as_encoded_bytes().cmp(b.0.as_encoded_bytes()));
    let mut corpus = std::io::BufWriter::new(
        std::fs::File::create(dir.join("corpus.bin"))
            .map_err(|e| format!("create {}: {e}", dir.join("corpus.bin").display()))?,
    );
    let mut starts: Vec<u64> = Vec::with_capacity(files.len());
    let mut names: Vec<String> = Vec::with_capacity(files.len());
    let mut sources: Vec<(String, String, u64)> = Vec::with_capacity(files.len());
    let mut cum = 0u64;
    for (fname, path) in &files {
        let name = fname.to_string_lossy().into_owned();
        name_ok(&name).map_err(|e| format!("{what} {}: {e}", path.display()))?;
        starts.push(cum);
        let (bytes, sha) = copy_hashing(path, &mut corpus)
            .map_err(|e| format!("{what} {}: {e}", path.display()))?;
        cum += bytes;
        names.push(name);
        sources.push((path.display().to_string(), sha, bytes));
    }
    let corpus_bytes = cum;
    corpus.flush().map_err(|e| format!("write corpus.bin: {e}"))?;
    let corpus_sha = hash_file(&dir.join("corpus.bin"));
    write_dataset(dir, "directory", Some(DIR_ORDER_RULE), &sources, &starts, &names, corpus_bytes, &corpus_sha)?;
    Ok(DatasetInfo {
        kind: "directory".to_string(),
        corpus_bytes,
        corpus_sha256: corpus_sha,
        doc_count: starts.len() as u64,
        names_count: names.len() as u64,
        sources,
    })
}

/// `--dataset DIR`: validate the four pieces against MANIFEST.json and return
/// what the manifest and the files agree on. Every disagreement is REFUSED
/// with both values, and every missing piece is refused BY NAME.
pub fn validate_dataset(dir: &Path) -> Result<DatasetInfo, String> {
    let what = format!("dataset {}:", dir.display());
    for f in DATASET_FILES {
        let p = dir.join(f);
        if !p.is_file() {
            return Err(format!(
                "{what} {f} is missing (the four pieces are corpus.bin, seps.bin, names.tsv, MANIFEST.json)"
            ));
        }
    }
    let manifest: serde_json::Value = serde_json::from_str(
        &std::fs::read_to_string(dir.join("MANIFEST.json"))
            .map_err(|e| format!("{what} read MANIFEST.json: {e}"))?,
    )
    .map_err(|e| format!("{what} MANIFEST.json is not valid JSON: {e}"))?;
    let u64_field = |v: &serde_json::Value, k: &str| -> Result<u64, String> {
        v.get(k).and_then(|x| x.as_u64()).ok_or_else(|| format!("{what} MANIFEST.json has no integer '{k}'"))
    };
    let doc_count = u64_field(&manifest, "doc_count")?;
    let names_count = u64_field(&manifest, "names_count")?;
    if doc_count == 0 {
        return Err(format!("{what} MANIFEST.json records doc_count 0"));
    }
    if doc_count != names_count {
        return Err(format!(
            "{what} MANIFEST.json disagrees with itself: doc_count {doc_count} but names_count {names_count}"
        ));
    }
    let corpus_entry = manifest
        .get("corpus_bin")
        .ok_or_else(|| format!("{what} MANIFEST.json has no 'corpus_bin' entry"))?;
    let rec_sha = corpus_entry
        .get("sha256")
        .and_then(|v| v.as_str())
        .ok_or_else(|| format!("{what} MANIFEST.json has no 'corpus_bin.sha256'"))?;
    let rec_bytes = u64_field(corpus_entry, "bytes")?;
    let act_bytes = std::fs::metadata(dir.join("corpus.bin"))
        .map_err(|e| format!("{what} stat corpus.bin: {e}"))?
        .len();
    if act_bytes != rec_bytes {
        return Err(format!(
            "{what} corpus.bin disagrees with MANIFEST.json: the manifest records bytes {rec_bytes}, the file is {act_bytes}"
        ));
    }
    let act_sha = hash_file(&dir.join("corpus.bin"));
    if act_sha != rec_sha {
        return Err(format!(
            "{what} corpus.bin disagrees with MANIFEST.json: the manifest records sha256 {rec_sha}, the file hashes to {act_sha}"
        ));
    }
    // Optional sidecar entries, verified when the manifest carries them.
    for (key, file) in [("seps_bin", "seps.bin"), ("names_tsv", "names.tsv")] {
        if let Some(entry) = manifest.get(key) {
            let rec = u64_field(entry, "bytes")?;
            let act = std::fs::metadata(dir.join(file))
                .map_err(|e| format!("{what} stat {file}: {e}"))?
                .len();
            if act != rec {
                return Err(format!(
                    "{what} {file} disagrees with MANIFEST.json: the manifest records bytes {rec}, the file is {act}"
                ));
            }
            if let Some(rec_sha) = entry.get("sha256").and_then(|v| v.as_str()) {
                let act = hash_bytes(&std::fs::read(dir.join(file))
                    .map_err(|e| format!("{what} read {file}: {e}"))?);
                if act != rec_sha {
                    return Err(format!(
                        "{what} {file} disagrees with MANIFEST.json: the manifest records sha256 {rec_sha}, the file hashes to {act}"
                    ));
                }
            }
        }
    }
    // The XSEP header's corpus_bytes must be the corpus on disk, byte for byte:
    // a map that claims a longer stream would silently drop documents past the
    // end at embed time.
    let seps = std::fs::read(dir.join("seps.bin")).map_err(|e| format!("{what} read seps.bin: {e}"))?;
    if seps.len() < 48 || &seps[..4] != b"XSEP" {
        return Err(format!("{what} seps.bin is not an XSEP file"));
    }
    let header_docs = u64::from_le_bytes(seps[16..24].try_into().unwrap());
    let header_bytes = u64::from_le_bytes(seps[24..32].try_into().unwrap());
    if header_docs != doc_count {
        return Err(format!(
            "{what} seps.bin disagrees with MANIFEST.json: the manifest records doc_count {doc_count}, seps.bin declares {header_docs}"
        ));
    }
    if header_bytes != act_bytes {
        return Err(format!(
            "{what} seps.bin declares corpus_bytes {header_bytes}, corpus.bin is {act_bytes}"
        ));
    }
    // Full XSEP validation with the build's own decoder (fail-loud on any bad
    // delta, anchor or out-of-range start), plus the manifest's doc count.
    let mut docs = 0u64;
    let mut last_start = 0u64;
    {
        let source = crate::docstarts::Source::DocsMap(dir.display().to_string());
        let mut it = crate::docstarts::StartsIter::open(&source, None);
        while let Some(s) = it.next() {
            last_start = s;
            docs += 1;
        }
    }
    if docs != doc_count {
        return Err(format!(
            "{what} seps.bin disagrees with MANIFEST.json: the manifest records doc_count {doc_count}, the delta stream yields {docs}"
        ));
    }
    if last_start >= act_bytes {
        return Err(format!(
            "{what} seps.bin's last document starts at {last_start}, at or past corpus.bin's {act_bytes} bytes"
        ));
    }
    // names.tsv: one line per document, in order, indexed from 0.
    let names_text = std::fs::read_to_string(dir.join("names.tsv"))
        .map_err(|e| format!("{what} read names.tsv: {e}"))?;
    let lines: Vec<&str> = names_text.lines().filter(|l| !l.is_empty()).collect();
    if lines.len() as u64 != names_count {
        return Err(format!(
            "{what} names.tsv disagrees with MANIFEST.json: the manifest records names_count {names_count}, the file has {} lines",
            lines.len()
        ));
    }
    for (i, line) in lines.iter().enumerate() {
        let want = format!("{i}\t");
        if !line.starts_with(&want) {
            return Err(format!(
                "{what} names.tsv line {} does not start with '{want}': {line:?}",
                i + 1
            ));
        }
    }
    let kind = manifest
        .get("kind")
        .and_then(|v| v.as_str())
        .unwrap_or("dataset")
        .to_string();
    let sources = manifest
        .get("sources")
        .and_then(|v| v.as_array())
        .map(|a| {
            a.iter()
                .filter_map(|s| {
                    Some((
                        s.get("path")?.as_str()?.to_string(),
                        s.get("sha256")?.as_str()?.to_string(),
                        s.get("bytes")?.as_u64()?,
                    ))
                })
                .collect()
        })
        .unwrap_or_default();
    Ok(DatasetInfo {
        kind,
        corpus_bytes: act_bytes,
        corpus_sha256: act_sha,
        doc_count,
        names_count,
        sources,
    })
}

fn now_unix() -> i64 {
    match std::time::SystemTime::now().duration_since(std::time::UNIX_EPOCH) {
        Ok(d) => d.as_secs() as i64,
        Err(e) => -(e.duration().as_secs() as i64),
    }
}

/// ISO-8601 UTC (days-to-civil, Howard Hinnant's algorithm) without a chrono
/// dependency. Only MANIFEST.json carries a timestamp; the sidecars never do.
fn iso8601_utc(secs: i64) -> String {
    let days = secs.div_euclid(86_400);
    let rem = secs.rem_euclid(86_400);
    let (hh, mm, ss) = (rem / 3600, (rem % 3600) / 60, rem % 60);
    let z = days + 719_468;
    let era = if z >= 0 { z } else { z - 146_096 } / 146_097;
    let doe = z - era * 146_097;
    let yoe = (doe - doe / 1_460 + doe / 36_524 - doe / 146_096) / 365;
    let y = yoe + era * 400;
    let doy = doe - (365 * yoe + yoe / 4 - yoe / 100);
    let mp = (5 * doy + 2) / 153;
    let d = doy - (153 * mp + 2) / 5 + 1;
    let m = if mp < 10 { mp + 3 } else { mp - 9 };
    let y = if m <= 2 { y + 1 } else { y };
    format!("{:04}-{:02}-{:02}T{:02}:{:02}:{:02}Z", y, m, d, hh, mm, ss)
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn positions_between_utc_times() {
        assert_eq!(iso8601_utc(0), "1970-01-01T00:00:00Z");
        assert_eq!(iso8601_utc(1_700_000_000), "2023-11-14T22:13:20Z");
    }

    #[test]
    fn byte_counting_is_exact_not_a_presence_test() {
        // The classic (x - 0x01..) & !x & 0x80.. trick counts a 0x01 byte that
        // follows a match as a match too (borrow propagation), which invents
        // separators. Every adjacent pair is checked against a naive count.
        for a in 0u16..=255 {
            for b in 0u16..=255 {
                let v = [a as u8, b as u8];
                assert_eq!(count_byte(&v, SEP), v.iter().filter(|&&x| x == SEP).count() as u64, "pair {:?}", v);
            }
        }
        let mut v = vec![SEP, SEP + 1, 0x00, SEP, 0xff, SEP + 1, SEP];
        v.extend(std::iter::repeat(0x01).take(16));
        v.push(SEP);
        assert_eq!(count_byte(&v, SEP), 4);
    }

    #[test]
    fn byte_counting() {
        assert_eq!(count_byte(b"", SEP), 0);
        assert_eq!(count_byte(b"a\x1eb\x1e\x1e", SEP), 3);
        let long = vec![b'x'; 1000];
        assert_eq!(count_byte(&long, SEP), 0);
        let mut v = long.clone();
        v[999] = SEP;
        v[7] = SEP;
        assert_eq!(count_byte(&v, SEP), 2);
    }
}
