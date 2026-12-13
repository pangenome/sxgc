//! Measurement only: exact depth-8/9 context-byte census of an ordered row
//! stream. Reads `finiteemit::Row` files (12 B: p, h, tag), RAW and the docs
//! map, and reports (1) LCP-from-row distributions, (2) bytes missing after
//! the previous row's nine-byte carry, with the document clamp/END cases.
//!
//! No build path calls this. It exists to price an LCP-delta context sideband
//! before one is built: every number is derived from the same row bytes and
//! RAW that `context_position` would consult.
use super::Docs;
use memmap2::Mmap;
use std::{fs::File, io};

const DEPTH: usize = 8;
const W: usize = DEPTH + 1;

#[derive(Clone, Copy, Default)]
struct Need {
    rows: u64,
    direct: u64,
    need8: u64,
    need9: u64,
    need9_doc: u64,
}
impl Need {
    fn add(&mut self, other: &Need) {
        self.rows += other.rows;
        self.direct += other.direct;
        self.need8 += other.need8;
        self.need9 += other.need9;
        self.need9_doc += other.need9_doc;
    }
}

fn map(path: &str) -> io::Result<Mmap> {
    Ok(unsafe { Mmap::map(&File::open(path)?)? })
}

fn decode(r: &[u8]) -> (usize, usize, usize) {
    let pos = u32::from_le_bytes(r[..4].try_into().unwrap());
    let h = u32::from_le_bytes(r[4..8].try_into().unwrap());
    let tag = u32::from_le_bytes(r[8..12].try_into().unwrap());
    let p = pos as usize | (((tag as usize >> 9) & 2047) << 32);
    let h = h as usize | (((tag as usize >> 20) & 2047) << 32);
    (p, h, (tag & 511) as usize)
}

/// True LCP with the previous suffix, capped at nine. Only the first nine
/// bytes can influence a depth-eight feed, so this is an exact oracle for the
/// row's h at the granularity the sideband would use.
fn lcp9(raw: &[u8], p: usize, q: usize) -> usize {
    if p == raw.len() || q == raw.len() {
        return 0;
    }
    let n = (raw.len() - p).min(raw.len() - q).min(W);
    let mut h = 0;
    while h < n && raw[p + h] == raw[q + h] {
        h += 1;
    }
    h
}

fn pct(n: u64, d: u64) -> f64 {
    if d == 0 { 0.0 } else { 100.0 * n as f64 / d as f64 }
}

pub fn run(args: &[String]) -> io::Result<()> {
    let [raw_path, map_path, rows @ ..] = args else {
        return Err(io::Error::other(
            "ctx-census RAW DOCS_MAP ROWS... (one row file per shard)",
        ));
    };
    if rows.is_empty() {
        return Err(io::Error::other("ctx-census needs at least one row file"));
    }
    let raw = map(raw_path)?;
    let n = raw.len();
    let docs = Docs::load(map_path, n);
    let mut total = Need::default();
    let mut pairs_total = 0u64;
    let mut ge_total = [0u64; W + 1]; // true adjacent LCP >= d, d=0..=9
    let mut h_ge_total = [0u64; W + 1]; // decoded row h >= d, d=0..=9
    let mut h_hist = [0u64; W + 1]; // exact h=0..8, h>=9
    let mut by_h: Vec<Need> = vec![Need::default(); W + 2]; // first, h=0..8, h>=9
    let mut end_rows = 0u64;
    let mut doc_cut_rows = 0u64; // rem > 8 and avail <= 8
    let mut doc_elided = 0u64;
    let mut mismatch_h = 0u64;
    let mut bad_b = 0u64;
    let mut rows_total = 0u64;
    for path in rows {
        let file = map(path)?;
        if file.len() % 12 != 0 {
            return Err(io::Error::other(format!("{path}: not a 12-byte row stream")));
        }
        let count = file.len() / 12;
        rows_total += count as u64;
        let mut shard = Need::default();
        let mut ge = [0u64; W + 1];
        let mut h_ge = [0u64; W + 1];
        let mut prev: Option<usize> = None;
        for i in 0..count {
            let (p, h, b) = decode(&file[i * 12..i * 12 + 12]);
            if p > n {
                return Err(io::Error::other(format!("{path}: row {i} position past corpus")));
            }
            if b > 256 || (b == 256) != (p == 0) || (p > 0 && p < n && b != raw[p - 1] as usize) {
                bad_b += 1;
            }
            let rem = n - p;
            if rem == 0 {
                end_rows += 1;
            }
            let m = rem.min(W);
            let m8 = rem.min(DEPTH);
            let (doc, avail) = if rem == 0 { (0, u64::MAX) } else { docs.at(p) };
            let _ = doc;
            let (h_eff, first) = match prev {
                None => (0, true),
                Some(q) => {
                    let exact = lcp9(&raw, q, p);
                    for d in 0..=W {
                        if exact >= d {
                            ge[d] += 1;
                        }
                    }
                    if (exact < W && h != exact) || (exact == W && h < W) {
                        mismatch_h += 1;
                    }
                    (h, false)
                }
            };
            for d in 0..=W {
                if h_eff >= d {
                    h_ge[d] += 1;
                }
            }
            if !first {
                h_hist[h_eff.min(W)] += 1;
            }
            let shared8 = h_eff.min(m8);
            let shared9 = h_eff.min(m);
            let need8 = m8 - shared8;
            let mut need9 = m - shared9;
            let raw_need9 = need9;
            // The byte at index 8 is consumed only as an in-document
            // continuation (feed: `top < m && top < avail`, top = 8). If the
            // document ends at or before depth 8, its value cannot change the
            // trie, and LCP >= 8 makes it irrelevant to stack maintenance.
            let doc_elide = m == W && h_eff < W && avail <= DEPTH as u64;
            if doc_elide {
                need9 -= 1;
                doc_elided += 1;
            }
            if rem > DEPTH && avail <= DEPTH as u64 {
                doc_cut_rows += 1;
            }
            let cell = Need { rows: 1, direct: m as u64, need8: need8 as u64,
                              need9: raw_need9 as u64, need9_doc: need9 as u64 };
            shard.add(&cell);
            let slot = if first { 0 } else { 1 + h_eff.min(W) };
            by_h[slot].add(&cell);
            prev = Some(p);
        }
        pairs_total += count.saturating_sub(1) as u64;
        for d in 0..=W {
            ge_total[d] += ge[d];
            h_ge_total[d] += h_ge[d];
        }
        total.add(&shard);
        eprintln!(
            "CTX_CENSUS shard={path} rows={count} need8={} need9={} need9_doc={} h_ge={h_ge:?}",
            shard.need8, shard.need9, shard.need9_doc
        );
    }
    println!("CTX_CENSUS rows={rows_total} pairs={pairs_total} shards={} raw_bytes={n} docs={}",
              rows.len(), docs.starts.len() - 1);
    println!("CTX_CENSUS END_rows={end_rows} doc_cut_rows(rem>8,avail<=8)={doc_cut_rows} doc_elided_bytes={doc_elided}");
    println!("CTX_CENSUS row_h_ge (d=0..9)={h_ge_total:?}");
    println!("CTX_CENSUS true_lcp_ge_pairs (d=0..9)={ge_total:?}");
    println!("CTX_CENSUS h_hist exact h=0..8,>=9 (excluding shard first rows)={h_hist:?}");
    println!("CTX_CENSUS mismatches h={mismatch_h} bad_b={bad_b} (must both be zero)");
    let names = ["first", "h=0", "h=1", "h=2", "h=3", "h=4", "h=5", "h=6", "h=7", "h=8", "h>=9"];
    for (name, cell) in names.iter().zip(&by_h) {
        println!(
            "CTX_CENSUS need {name:5} rows={} ({:.3}%) need8={} need9={} need9_doc={} need9/row={:.4}",
            cell.rows, pct(cell.rows, rows_total), cell.need8, cell.need9, cell.need9_doc,
            if cell.rows == 0 { 0.0 } else { cell.need9 as f64 / cell.rows as f64 }
        );
    }
    println!(
        "CTX_CENSUS TOTAL direct_prefix_bytes={} ({:.4} B/row) need8={} ({:.4} B/row) need9={} ({:.4} B/row) need9_doc={} ({:.4} B/row)",
        total.direct, total.direct as f64 / rows_total as f64,
        total.need8, total.need8 as f64 / rows_total as f64,
        total.need9, total.need9 as f64 / rows_total as f64,
        total.need9_doc, total.need9_doc as f64 / rows_total as f64,
    );
    println!("CTX_CENSUS SIDEBAND logical_reduction direct/need9={:.3}x direct/need9_doc={:.3}x",
             total.direct as f64 / total.need9 as f64, total.direct as f64 / total.need9_doc as f64);
    // Scale by corpus size, matching the accounting in machine-law/m20-lookups.md.
    for (label, corpus) in [("100MB", 100_000_503u64), ("1GB", 1_000_000_666), ("10GB", 10_000_000_000), ("Pile", 1_307_910_802_541)] {
        let rows = corpus + 1;
        let scale = rows as f64 / rows_total as f64;
        let b8 = total.need8 as f64 * scale;
        let b9 = total.need9_doc as f64 * scale;
        let requests = (total.need9 as f64 / 9.0 * scale).round();
        println!(
            "CTX_CENSUS PROJECT {label} rows={rows} direct_prefix_bytes={:.0} sideband_bytes={b9:.0} sideband_write_plus_read={:.0} carry_bucket_req_bytes={:.0} carry_bucket_total_rw={:.0}",
            total.direct as f64 * scale, 2.0 * b9, 8.0 * requests, 8.0 * requests + 2.0 * b9
        );
        let _ = b8;
    }
    Ok(())
}
