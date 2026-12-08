// Included in qlite to share the immutable index and per-worker navigation cache.
#[derive(Debug)]
struct BranchResult {
    id: u64,
    l: u64,
    r: u64,
    eof: u64,
    other: u64,
    branches: Vec<(u8, u64)>,
    search_us: f64,
    gather_us: f64,
    lf_steps: u64,
    rank_steps: u64,
}

/// The candidate byte set: the container's PRESENT bytes, in DECREASING corpus
/// frequency (ties by ascending byte value).
///
/// "Present" is the m1 C table's own statement: total[sigma[b]] > 0. Rank 0 is
/// the structural END's rank (the writer maps byte 0xff there and the C table
/// folds the virtual END into it), exactly the rank every existing query path
/// already treats as un-queryable, so it is never a candidate. The empty
/// context is answered from the same totals.
///
/// Frequency order is not cosmetic: the per-byte work is a one-sided extension
/// chain with an early exit, and the top-`k` closure (`other`) is only known
/// after every candidate has been counted, but ordering by frequency puts the
/// answers a client actually ranks first in the cheapest part of the loop and
/// keeps the reported branches stable for ties.
struct Candidates {
    bytes: Vec<u8>,
    /// sigma[b] per candidate: the symbol the container's C table and rank
    /// column are indexed by (the m7 permutation is the container's, not ours).
    syms: Vec<u8>,
}

impl Candidates {
    fn of(idx: &Index) -> Self {
        let sigma = &idx.reader.sigma;
        let mut present: Vec<(u64, u8)> = (0..256u32)
            .filter(|&b| {
                let s = sigma[b as usize];
                s != 0 && idx.total[s as usize] > 0
            })
            .map(|b| (idx.total[sigma[b as usize] as usize], b as u8))
            .collect();
        present.sort_unstable_by(|a, b| b.0.cmp(&a.0).then(a.1.cmp(&b.1)));
        Candidates {
            bytes: present.iter().map(|p| p.1).collect(),
            syms: present.iter().map(|p| sigma[p.1 as usize]).collect(),
        }
    }
}

/// One-sided right-extension counts by PURE RANK ARITHMETIC: no locate, no LF
/// walk, no corpus byte.
///
/// `work` is the context's remapped symbols REVERSED (work[0] is the byte just
/// before the right end). Backward search prepends, and the LAST prepended
/// symbol is the LEFTMOST one, so the sequence `c, p[m-1], p[m-2], ... p[0]`
/// yields the interval of `context || c`: for candidate `c` start at `c`'s own
/// interval `[C[c], C[c]+total[c])` - `rank(c,0)` and `rank(c,n)` are answered
/// by the C table, so that step is free - and prepend the context right to
/// left, ABANDONING the moment the interval is empty (for a narrow context most
/// bytes die in the first couple of steps). The width of the surviving interval
/// IS the count: `count(context.c) = |[l,r) of context.c|`, so the answer needs
/// no positions at all.
///
/// Not `rank(c,r)-rank(c,l)` over the context interval: that counts the byte
/// BEFORE the context (the C table below ranks preceding bytes), which is a
/// different distribution.
fn extension_counts(
    cx: &mut Ctx<'_>,
    cand: &Candidates,
    work: &[u8],
    counts: &mut [u64; 256],
) -> u64 {
    let ranks_before = cx.ranks;
    for (i, &sym) in cand.syms.iter().enumerate() {
        let base = cx.idx.c[sym as usize];
        let mut a = base;
        let mut z = base + cx.idx.total[sym as usize];
        for &p in work {
            if a == z {
                break; // empty: this byte is absent after this context
            }
            let pb = cx.idx.c[p as usize];
            a = pb + cx.rank(p, a);
            z = pb + cx.rank(p, z);
        }
        counts[cand.bytes[i] as usize] = z - a;
    }
    cx.ranks - ranks_before
}

/// THE NO-CROSS ORACLE for the serve kernel: when present, `branch_result`
/// answers by EXACT ENUMERATION - every occurrence is located and classified
/// by the law (the continuation at a document start is the END branch; a
/// crossing match is counted nowhere) - and refuses intervals past `cap`
/// (a serve frame has no per-answer marking bit, so a conflated answer can
/// never be returned silently; the refusal names --cross-doc).
pub struct BranchBoundary<'a> {
    pub ds: &'a crate::docstarts::DocStarts,
    pub corpus: &'a std::fs::File,
    pub cap: u64,
}

/// Symbols in backward-search order; `valid` excludes the first absent symbol
/// and everything to its left in the original context.
fn branch_symbols(idx: &Index, pat: &[u8]) -> (Vec<u8>, usize) {
    let work: Vec<_> = pat
        .iter()
        .rev()
        .map(|&b| idx.reader.sigma[b as usize])
        .collect();
    let valid = work
        .iter()
        .position(|&s| s == 0 || idx.total[s as usize] == 0)
        .unwrap_or(work.len());
    (work, valid)
}

fn branch_result(
    cx: &mut Ctx<'_>,
    cand: &Candidates,
    corpus: Option<&[u8]>,
    bnd: Option<&BranchBoundary<'_>>,
    id: u64,
    pat: &[u8],
    k: usize,
) -> BranchResult {
    let start = Instant::now();
    let (work, valid) = branch_symbols(cx.idx, pat);
    let (l, r) = if valid == work.len() {
        cx.search(&work)
    } else {
        (0, 0)
    };
    let search_us = start.elapsed().as_secs_f64() * 1e6;
    let mut result = branches_at_interval(cx, cand, corpus, bnd, id, k, &work, (l, r));
    result.search_us += search_us;
    result
}

fn branches_at_interval(
    cx: &mut Ctx<'_>,
    cand: &Candidates,
    corpus: Option<&[u8]>,
    bnd: Option<&BranchBoundary<'_>>,
    id: u64,
    k: usize,
    work: &[u8],
    (l, r): (u64, u64),
) -> BranchResult {
    let sigma = &cx.idx.reader.sigma;
    let start = Instant::now();
    let mut extension_us = 0.;
    let mut counts = [0u64; 256];
    let mut eof = 0;
    let mut lf_steps = 0;
    let mut rank_steps = 0;
    if let Some(b) = bnd {
        // THE NO-CROSS DEFAULT: exact enumeration under the law. A serve frame
        // has no per-answer marking bit, so a width past the cap is REFUSED
        // (naming --cross-doc and --boundary-cap), never silently conflated.
        if work.is_empty() {
            die(
                "branches: the EMPTY context has no boundary-aware histogram (its occurrences \
                 are every position; the corpus totals are the conflated answer): pass --cross-doc",
            );
        }
        if r > l {
            if r - l > b.cap {
                die(&format!(
                    "branches: the context of {} bytes has an occurrence interval of {} rows, past \
                     --boundary-cap {}: exact boundary-aware counting enumerates the interval (one \
                     locate per occurrence), so the cap is the cost knob. REFUSING the conflated \
                     answer: raise --boundary-cap, or pass --cross-doc to opt in to it",
                    work.len(), r - l, b.cap
                ));
            }
            use std::os::unix::fs::FileExt as _;
            let text_len = cx.idx.reader.n - 1;
            let ctxlen = work.len() as u64;
            let mut buf = [0u8; 1];
            for row in l..r {
                let (pos, st) = cx.locate_steps(row);
                lf_steps += st;
                let at = pos + ctxlen;
                if at == text_len {
                    eof += 1; // the one structural END
                    continue;
                }
                // CROSSING match: a document starts inside (pos, at-1]
                if b.ds.rank_start(at - 1).1 > pos {
                    continue;
                }
                // THE END BRANCH: at is a document start
                if b.ds.rank_start(at).1 == at {
                    eof += 1;
                    continue;
                }
                b.corpus
                    .read_exact_at(&mut buf, at)
                    .unwrap_or_else(|e| die(&format!("branches: corpus read at {at}: {e}")));
                counts[buf[0] as usize] += 1;
            }
            let sum: u64 = counts.iter().sum();
            assert_eq!(sum + eof, r - l, "branches: enumeration lost occurrences");
            let mut branches: Vec<_> = counts
                .iter()
                .enumerate()
                .filter(|(_, c)| **c > 0)
                .map(|(b, c)| (b as u8, *c))
                .collect();
            branches.sort_unstable_by(|a, b| b.1.cmp(&a.1).then(a.0.cmp(&b.0)));
            branches.truncate(k);
            let other = r - l - eof - branches.iter().map(|b| b.1).sum::<u64>();
            return BranchResult {
                id,
                l,
                r,
                eof,
                other,
                branches,
                search_us: 0.,
                gather_us: start.elapsed().as_secs_f64() * 1e6,
                lf_steps,
                rank_steps: 0,
            };
        }
    }
    if work.is_empty() {
        // Empty context occurs at all corpus boundaries, including EOF.
        for b in 0..256 {
            if sigma[b] != 0 {
                counts[b] = cx.idx.total[sigma[b] as usize];
            }
        }
        eof = 1;
    } else if r - l == 0 {
        // Absent context: width 0, no branch to count and no extension to run.
    } else if corpus.is_some() && r - l <= 64 {
        // A/B ONLY (XSA_BRANCH_GATHER=1): the retired anchor+LF gather path,
        // kept so the rank path can be checked against positions it no longer
        // walks. Never reached unless a corpus was handed to the process.
        let corpus = corpus.unwrap();
        for row in l..r {
            let (pos, st) = cx.locate_steps(row);
            lf_steps += st;
            let next = pos
                .checked_add(work.len() as u64)
                .expect("branch offset overflow");
            assert!(
                next <= corpus.len() as u64,
                "branch occurrence crosses corpus EOF"
            );
            if next == corpus.len() as u64 {
                eof += 1;
            } else {
                counts[corpus[next as usize] as usize] += 1;
            }
        }
    } else {
        let extension_start = Instant::now();
        rank_steps = extension_counts(cx, cand, work, &mut counts);
        extension_us = extension_start.elapsed().as_secs_f64() * 1e6;
        // Every occurrence of the context is followed by a corpus byte or by the
        // structural END; there is at most one of the latter.
        let sum: u64 = counts.iter().sum();
        eof = (r - l).checked_sub(sum).unwrap_or_else(|| {
            die("branches: right extensions exceed the context interval")
        });
        assert!(eof <= 1, "multiple corpus EOF occurrences");
    }
    let mut branches: Vec<_> = counts
        .iter()
        .enumerate()
        .filter(|(_, c)| **c > 0)
        .map(|(b, c)| (b as u8, *c))
        .collect();
    branches.sort_unstable_by(|a, b| b.1.cmp(&a.1).then(a.0.cmp(&b.0)));
    assert_eq!(counts.iter().sum::<u64>() + eof, r - l);
    branches.truncate(k);
    let other = r - l - eof - branches.iter().map(|b| b.1).sum::<u64>();
    BranchResult {
        id,
        l,
        r,
        eof,
        other,
        branches,
        search_us: extension_us,
        gather_us: start.elapsed().as_secs_f64() * 1e6 - extension_us,
        lf_steps,
        rank_steps,
    }
}
fn branch_frame(r: &BranchResult) -> Vec<u8> {
    let mut b = Vec::new();
    for v in [r.id, r.l, r.r, r.r - r.l, r.eof, r.other] {
        b.extend(v.to_le_bytes());
    }
    b.extend((r.branches.len() as u16).to_le_bytes());
    for &(ch, n) in &r.branches {
        b.push(ch);
        b.extend(n.to_le_bytes());
    }
    b
}
#[derive(Debug, PartialEq)]
struct LadderSpec {
    depths: Vec<usize>,
    // None: enumerate the deepest requested suffix with nonzero width.
    full_mask: Option<u64>,
}

#[derive(Debug, PartialEq)]
struct BranchRequest {
    context: Vec<u8>,
    ladder: Option<LadderSpec>,
}

fn read_branch_request(r: &mut impl std::io::Read) -> std::io::Result<Option<BranchRequest>> {
    use std::io::{Error, ErrorKind::InvalidData};
    let mut len = [0; 4];
    if r.read(&mut len[..1])? == 0 {
        return Ok(None);
    }
    r.read_exact(&mut len[1..])?;
    let tag = u32::from_le_bytes(len);
    let mut n = (tag & 0x7fff_ffff) as usize;
    if n > 16 * 1024 * 1024 {
        return Err(Error::new(InvalidData, "request exceeds 16 MiB"));
    }
    let ladder = if tag >> 31 == 1 {
        if n < 2 {
            return Err(Error::new(InvalidData, "missing ladder header"));
        }
        let mut header = [0; 2];
        r.read_exact(&mut header)?;
        let [count, masked] = header;
        if !(1..=64).contains(&count) || masked > 1 {
            return Err(Error::new(
                InvalidData,
                "ladder needs 1..64 depths and mask flag 0 or 1",
            ));
        }
        n = n
            .checked_sub(2 + 4 * count as usize + 8 * masked as usize)
            .ok_or_else(|| Error::new(InvalidData, "ladder spec exceeds frame length"))?;
        let mut depths = Vec::with_capacity(count as usize);
        for _ in 0..count {
            r.read_exact(&mut len)?;
            let d = u32::from_le_bytes(len) as usize;
            if d > n || depths.last().is_some_and(|&prev| prev >= d) {
                return Err(Error::new(
                    InvalidData,
                    "ladder depths must increase and fit context",
                ));
            }
            depths.push(d);
        }
        let full_mask = if masked == 1 {
            let mut mask = [0; 8];
            r.read_exact(&mut mask)?;
            let mask = u64::from_le_bytes(mask);
            if count < 64 && mask >> count != 0 {
                return Err(Error::new(
                    InvalidData,
                    "ladder mask has bits beyond requested depths",
                ));
            }
            Some(mask)
        } else {
            None
        };
        Some(LadderSpec { depths, full_mask })
    } else {
        None
    };
    let mut context = vec![0; n];
    r.read_exact(&mut context)?;
    Ok(Some(BranchRequest { context, ladder }))
}

fn ladder_result(
    cx: &mut Ctx<'_>,
    cand: &Candidates,
    corpus: Option<&[u8]>,
    id: u64,
    pat: &[u8],
    k: usize,
    spec: &LadderSpec,
) -> (BranchResult, serde_json::Value) {
    let start = Instant::now();
    let (work, valid) = branch_symbols(cx.idx, pat);
    let mut interval = (0, cx.idx.reader.n);
    let mut prev = 0;
    let mut advance = |cx: &mut Ctx<'_>, d: usize| {
        if d > valid {
            interval = (0, 0); // legacy absent-byte shortcut, scoped to THIS suffix
        } else {
            interval = cx.search_from(interval, &work[prev..d]);
        }
        prev = d;
        interval
    };
    let intervals: Vec<_> = spec.depths.iter().map(|&d| advance(cx, d)).collect();
    let full_interval = advance(cx, pat.len());
    let search_us = start.elapsed().as_secs_f64() * 1e6;
    let mut full = branches_at_interval(cx, cand, corpus, None, id, k, &work, full_interval);
    full.search_us += search_us;
    let mask = spec.full_mask.unwrap_or_else(|| {
        intervals
            .iter()
            .rposition(|&(l, r)| l < r)
            .map_or(0, |i| 1u64 << i)
    });
    let mut rungs = Vec::with_capacity(intervals.len());
    for (i, (&d, (l, r))) in spec.depths.iter().zip(intervals).enumerate() {
        let mut rung = serde_json::json!({"d": d, "l": l, "r": r, "width": r-l});
        if mask & (1 << i) != 0 {
            let answer;
            let histogram = if d == pat.len() {
                &full
            } else {
                answer = branches_at_interval(cx, cand, corpus, None, id, k, &work[..d], (l, r));
                full.search_us += answer.search_us;
                full.gather_us += answer.gather_us;
                full.lf_steps += answer.lf_steps;
                full.rank_steps += answer.rank_steps;
                &answer
            };
            rung["branches"] = histogram
                .branches
                .iter()
                .map(|&(byte, count)| serde_json::json!({"byte":byte,"count":count}))
                .collect();
            rung["other"] = histogram.other.into();
            rung["eof"] = histogram.eof.into();
        }
        rungs.push(rung);
    }
    (full, rungs.into())
}
pub fn branches_command(raw: &[std::ffi::OsString]) {
    let args: Vec<_> = raw
        .iter()
        .map(|s| s.to_string_lossy().into_owned())
        .collect();
    if args.first().is_some_and(|a| a == "--session") {
        return crate::session_serve::command(&args[1..]);
    }
    if args.first().is_some_and(|a| a == "--help" || a == "-h") {
        println!("xsa branches <container> (--contexts FILE [--jsonl] | --serve [-j N] [--docs-sample K]) [-k N] [--corpus FILE | --cross-doc]\n\
            xsa branches --session --serve --cross-doc: mutable XSS1 phrase protocol (SERVING.md).\n\
            --cross-doc --serve accepts suffix ladder frames: widths at up to 64 depths and optional next-byte histograms in one reply (wire format: SERVING.md).\n\
            --docs-sample K (1..=64): append TAB + UTF-8 JSON to each binary serve frame. At byte 50 + 9*n_children, read TAB then JSON through end of frame. Virtual END has no document.\n\
            JSON: docs_sample_mode, docs_sample_lf_steps (sampling only), sampled, occupied_docs_sampled, docs (top 10 by count, then id; each has id/count/share), gini_population (occupied_sampled_bins), gini, entropy_bits.\n\
            With A >= K anchored tails in the interval, take anchor ordinals floor(i*A/K). Otherwise take rows floor(i*M/S), S=min(M,K), out of M document-bearing rows. Offsets are relative, i starts at 0.\n\
            Anchored mode is run-stratified, not occurrence-uniform: one anchored row per stripe-th run undersamples occurrences in long runs relative to short runs. Located mode is occurrence-uniform (systematic row spacing).\n\
            Fallback locate cost is K x walk-cost; walk depth is governed by anchor distance, NOT interval width. A narrow interval can cost more than a wide one.");
        return;
    }
    let container = args
        .first()
        .unwrap_or_else(|| die("branches: need container"));
    let mut file = None;
    let mut docs = None;
    let mut corpus_path = None;
    let mut serve = false;
    let mut docs_sample = None;
    let mut json = false;
    let mut unordered = false;
    let mut jobs = 1usize;
    let mut k = 256usize;
    // THE NO-CROSS LAW: the default answer is boundary-aware (exact enumeration
    // against member m15, REFUSING widths past the cap - a serve frame has no
    // marking bit); --cross-doc is the explicit opt-in to the legacy conflated
    // answer; without a structure the default is REFUSED, never silently
    // conflated.
    let mut cross_doc = false;
    let mut boundary_cap: u64 = 8192;
    let mut i = 1;
    while i < args.len() {
        match args[i].as_str() {
            "--serve" => serve = true,
            "--docs-sample" => {
                i += 1;
                docs_sample = Some(args.get(i).and_then(|v| v.parse::<u64>().ok())
                    .filter(|k| (1..=64).contains(k))
                    .unwrap_or_else(|| die("branches: --docs-sample needs K in 1..=64")));
            }
            "--jsonl" => json = true,
            "--unordered" => unordered = true,
            "--cross-doc" => cross_doc = true,
            "--boundary-cap" => {
                i += 1;
                boundary_cap = args
                    .get(i)
                    .unwrap_or_else(|| die("branches: --boundary-cap needs a count"))
                    .parse()
                    .unwrap_or_else(|_| die("branches: --boundary-cap: integer expected"));
            }
            "--contexts" | "--docs" | "--corpus" | "-j" | "-k" => {
                let flag = &args[i];
                i += 1;
                let v = args
                    .get(i)
                    .unwrap_or_else(|| die("branches: missing option value"));
                match flag.as_str() {
                    "--contexts" => file = Some(v.clone()),
                    "--docs" => docs = Some(v.clone()),
                    "--corpus" => corpus_path = Some(v.clone()),
                    "-j" => jobs = v.parse().unwrap_or_else(|_| die("invalid jobs")),
                    _ => k = v.parse().unwrap_or_else(|_| die("invalid k")),
                }
            }
            _ => die("branches: unknown option"),
        }
        i += 1;
    }
    if docs_sample.is_some() && !serve {
        die("branches: --docs-sample requires --serve");
    }
    if jobs == 0 || k > 256 || serve == file.is_some() {
        die("branches: require --serve OR --contexts FILE; -j > 0; -k <= 256")
    }
    let reader = Reader::open(container).unwrap_or_else(|e| die(&e));
    // ---- THE NO-CROSS LAW, SERVE SIDE -------------------------------------------
    // The default answer is exact and boundary-aware, from the container's own
    // member m15 plus the corpus (content bytes are corpus bytes; the container
    // does not store them). m15 is REQUIRED by the one container shape, so there
    // is no "no structure" arm: without the member the reader refuses the file
    // outright. `--cross-doc` stays a SEMANTIC opt-in (the conflated
    // crossing-inclusive answer) - it is not a format fallback.
    let ds_owned = if cross_doc && docs_sample.is_none() {
        None
    } else {
        Some(crate::docstarts::DocStarts::from_container(&reader))
    };
    let corpus_file_bnd = if !cross_doc {
        let path = corpus_path.clone().unwrap_or_else(|| {
            die(
                "branches: the boundary-aware histogram (the default) reads the corpus for each \
                 occurrence's content byte. Pass --corpus FILE (the container's text), or \
                 --cross-doc for the conflated crossing-inclusive answer",
            );
        });
        let f = File::open(&path).unwrap_or_else(|e| die(&format!("branches: open {path}: {e}")));
        let len = f.metadata().map(|m| m.len()).unwrap_or_else(|e| die(&e.to_string()));
        if len < reader.n - 1 {
            die(&format!(
                "branches: corpus {path} is {len} bytes, shorter than the container's text {}",
                reader.n - 1
            ));
        }
        Some(f)
    } else {
        None
    };
    let bnd_owned = match (&ds_owned, &corpus_file_bnd) {
        (Some(ds), Some(f)) => Some(BranchBoundary { ds, corpus: f, cap: boundary_cap }),
        _ => None,
    };
    let sample_config = docs_sample.zip(ds_owned.as_ref());
    let bnd_ref: Option<&BranchBoundary<'_>> = bnd_owned.as_ref();
    eprintln!(
        "BRANCH_BOUNDARY mode={} law=no_match_may_cross_a_document_boundary docs={} cap={} \
         note=\"default: exact enumeration, continuation-at-a-document-start is the END branch, \
         crossing matches counted nowhere, widths past the cap REFUSED; --cross-doc: the legacy \
         conflated answer\"",
        if cross_doc { "cross-doc" } else { "no-cross-default" },
        ds_owned.as_ref().map(|d| d.docs).unwrap_or(0),
        boundary_cap
    );
    // The query reads NO corpus bytes: branch counts are interval widths of
    // `context || c`, i.e. rank arithmetic on the container's own structures.
    // `--corpus`/`--docs` are still accepted (and only then, with
    // XSA_BRANCH_GATHER=1, used) because the retired anchor+LF gather path is
    // kept as the A/B baseline this path is checked against.
    let gather_ab = std::env::var("XSA_BRANCH_GATHER").ok().as_deref() == Some("1");
    let corpus: Option<Mmap> = if gather_ab {
        let c = if let Some(path) = corpus_path {
            let f = File::open(path).unwrap_or_else(|e| die(&e.to_string()));
            unsafe { Mmap::map(&f) }.unwrap_or_else(|e| die(&e.to_string()))
        } else {
            let documents=discover_documents(container,docs.as_deref(),reader.n).unwrap_or_else(||die("branches: XSA_BRANCH_GATHER=1 needs corpus.bin and matching sidecars (--docs DIR), or --corpus FILE"));
            documents.context_corpus().unwrap_or_else(|e| die(&e))
        };
        if c.len() as u64 + 1 != reader.n {
            die("branches: corpus length does not match index")
        }
        Some(c)
    } else {
        if (corpus_path.is_some() || docs.is_some()) && bnd_ref.is_none() {
            eprintln!(
                "BRANCH_NOTE corpus_argument_ignored=1 (backward-search ranks read no corpus; \
                 pass XSA_BRANCH_GATHER=1 to run the retired anchor+LF baseline, or --cross-doc \
                 for the conflated answer this note names)"
            );
        }
        None
    };
    let corpus_ref: Option<&[u8]> = corpus.as_deref();
    let index = Index::open(reader, jobs).unwrap_or_else(|e| die(&e));
    let cand = Candidates::of(&index);
    eprintln!(
        "BRANCH_READY navigation=backward-search-ranks candidates={} gather_ab={} workers={jobs}",
        cand.bytes.len(),
        u8::from(gather_ab)
    );
    let started = Instant::now();
    let mut count = 0u64;
    let mut search = 0.;
    let mut gather = 0.;
    let mut lf_steps = 0u64;
    let mut rank_steps = 0u64;
    let mut serve_rank_calls = 0;
    let mut ipc = 0.;
    let mut input_ipc = 0.;
    let mut emit = |r: BranchResult, trailer: Option<serde_json::Value>, w: &mut dyn Write| {
        let t = Instant::now();
        if serve {
            let mut b = branch_frame(&r);
            if let Some(value) = trailer {
                // Binary prefix length is 50 + 9*n_children; never scan it
                // for the separator since a packed byte can itself be TAB.
                b.push(b'\t');
                serde_json::to_writer(&mut b, &value).unwrap();
            }
            w.write_all(&(b.len() as u32).to_le_bytes()).unwrap();
            w.write_all(&b).unwrap();
            w.flush().unwrap();
        } else if json {
            writeln!(w,"{}",serde_json::json!({"ctx_id":r.id,"l":r.l,"r":r.r,"width":r.r-r.l,"eof":r.eof,"other":r.other,"branches":r.branches.iter().map(|&(byte,count)|serde_json::json!({"byte":byte,"count":count})).collect::<Vec<_>>()})).unwrap();
        } else {
            writeln!(
                w,
                "{}\t{}\t{}\t{}\t{}\t{}\t{:?}",
                r.id,
                r.l,
                r.r,
                r.r - r.l,
                r.eof,
                r.other,
                r.branches
            )
            .unwrap();
        }
        ipc += t.elapsed().as_secs_f64() * 1e6;
        count += 1;
        search += r.search_us;
        gather += r.gather_us;
        lf_steps += r.lf_steps;
        rank_steps += r.rank_steps;
    };
    let stdout = std::io::stdout();
    let mut out = BufWriter::new(stdout.lock());
    if serve {
        // ONE QUEUE PER WORKER, dispatched round-robin by the reader thread: no
        // worker takes a lock shared with another worker to pick up a request,
        // so the only shared state in the hot path is the read-only index (the
        // rank columns, the C table and the candidate list). Scaling is
        // therefore bounded by memory latency, not by dispatch.
        let mut req_tx = Vec::with_capacity(jobs);
        let mut req_rx = Vec::with_capacity(jobs);
        for _ in 0..jobs {
            let (t, r) = std::sync::mpsc::sync_channel::<(u64, BranchRequest)>(16);
            req_tx.push(t);
            req_rx.push(r);
        }
        // Bound all in-flight requests, including the ordered reorder buffer.
        let (permit_tx, permit_rx) = std::sync::mpsc::sync_channel(jobs * 4);
        for _ in 0..jobs * 4 {
            permit_tx.send(()).unwrap();
        }
        std::thread::scope(|scope| {
            let (results, rr) = std::sync::mpsc::sync_channel(jobs * 2);
            let input = scope.spawn(move || -> std::io::Result<f64> {
                let stdin = std::io::stdin();
                let mut input = stdin.lock();
                let mut id = 0;
                let mut slot = 0usize;
                let mut input_us = 0.;
                loop {
                    let t = Instant::now();
                    let request = read_branch_request(&mut input)?;
                    input_us += t.elapsed().as_secs_f64() * 1e6;
                    let Some(p) = request else { break };
                    permit_rx.recv().unwrap();
                    req_tx[slot].send((id, p)).unwrap();
                    slot += 1;
                    if slot == jobs {
                        slot = 0;
                    }
                    id += 1;
                }
                Ok(input_us)
            });
            for rx in req_rx {
                let tx = results.clone();
                let idx = &index;
                let cand = &cand;
                scope.spawn(move || {
                    let mut cx = idx.ctx();
                    while let Ok((id, p)) = rx.recv() {
                        let before = cx.ranks;
                        let (r, ladder) = if let Some(spec) = &p.ladder {
                            if !cross_doc {
                                die("branches: ladder widths include crossing matches; ladder requests require --cross-doc");
                            }
                            let (r, rows) = ladder_result(&mut cx, cand, corpus_ref, id, &p.context, k, spec);
                            (r, Some(rows))
                        } else {
                            (branch_result(&mut cx, cand, corpus_ref, bnd_ref, id, &p.context, k), None)
                        };
                        let ranks = cx.ranks - before;
                        let mut trailer = sample_config.map(|(k, ds)| cx.sample_serve_docs(ds, r.l, r.r, k));
                        if let Some(rows) = ladder {
                            trailer.get_or_insert_with(|| serde_json::json!({}))["ladder"] = rows;
                        }
                        tx.send((r, trailer, ranks)).unwrap();
                    }
                });
            }
            drop(results);
            let mut next = 0;
            let mut pending = std::collections::BTreeMap::new();
            for (r, trailer, ranks) in rr {
                serve_rank_calls += ranks;
                if unordered {
                    emit(r, trailer, &mut out);
                    let _ = permit_tx.send(());
                } else {
                    pending.insert(r.id, (r, trailer));
                    while let Some((r, trailer)) = pending.remove(&next) {
                        emit(r, trailer, &mut out);
                        next += 1;
                        let _ = permit_tx.send(());
                    }
                }
            }
            input_ipc = input
                .join()
                .unwrap()
                .unwrap_or_else(|e| die(&format!("branches: request frame: {e}")));
        });
    } else {
        let data = std::fs::read(file.unwrap()).unwrap_or_else(|e| die(&e.to_string()));
        let mut cx = index.ctx();
        // Newline-delimited byte contexts; use --serve for embedded newlines.
        for (id, p) in data
            .split(|&b| b == b'\n')
            .take(if data.is_empty() {
                0
            } else {
                data.split(|&b| b == b'\n').count() - usize::from(data.ends_with(b"\n"))
            })
            .enumerate()
        {
            emit(branch_result(&mut cx, &cand, corpus_ref, bnd_ref, id as u64, p, k), None, &mut out);
        }
    }
    out.flush().unwrap();
    eprintln!("BRANCH_STATS contexts={count} contexts_per_s={:.3} search_us_per_context={:.3} gather_us_per_context={:.3} output_ipc_us_per_context={:.3} input_ipc_us_per_context={:.3} lf_steps={lf_steps} rank_steps={rank_steps} rank_steps_per_context={:.1} serve_rank_calls={serve_rank_calls}",count as f64/started.elapsed().as_secs_f64(),search/count.max(1) as f64,gather/count.max(1) as f64,ipc/count.max(1) as f64,input_ipc/count.max(1) as f64,rank_steps as f64/count.max(1) as f64);
}

#[cfg(test)]
mod branch_protocol_tests {
    use super::*;
    #[test]
    fn arbitrary_bytes_and_truncation() {
        for bytes in [b"".as_slice(), b"-\x1e\x00\xff\n".as_slice()] {
            let mut input = (bytes.len() as u32).to_le_bytes().to_vec();
            input.extend(bytes);
            assert_eq!(
                read_branch_request(&mut input.as_slice()).unwrap(),
                Some(BranchRequest {
                    context: bytes.to_vec(),
                    ladder: None
                })
            );
            if !bytes.is_empty() {
                input.pop();
                assert!(read_branch_request(&mut input.as_slice()).is_err());
            }
        }
        assert_eq!(read_branch_request(&mut [].as_slice()).unwrap(), None);
        assert!(read_branch_request(&mut [1, 0].as_slice()).is_err());
        assert!(read_branch_request(&mut u32::MAX.to_le_bytes().as_slice()).is_err());
    }
    #[test]
    fn response_layout_is_little_endian_and_packed() {
        let r = BranchResult {
            id: 42,
            l: 8,
            r: 20,
            eof: 1,
            other: 4,
            branches: vec![(255, 7)],
            search_us: 0.,
            gather_us: 0.,
            lf_steps: 0,
            rank_steps: 0,
        };
        let frame = branch_frame(&r);
        assert_eq!(frame.len(), 59);
        assert_eq!(&frame[..8], &42u64.to_le_bytes());
        assert_eq!(&frame[48..50], &1u16.to_le_bytes());
        assert_eq!(frame[50], 255);
        assert_eq!(&frame[51..], &7u64.to_le_bytes());
    }
}
