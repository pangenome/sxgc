//! Document concentration from a systematic sample of the matching SA rows.
use crate::docstarts::{DocStarts, M15};
use crate::qlite::{Index, Reader};
use anyhow::{bail, ensure, Context, Result};
use serde_json::{json, Value};
use std::cmp::Reverse;
use std::collections::HashMap;
use std::fs::File;
use std::io::{self, BufRead, BufReader, Read, Write};
use std::path::Path;
use std::time::{Duration, Instant};

pub const USAGE: &str = "xsa places --container C --patterns F [--patterns-format lines|records] [--sample K | --stride S] [--docs-map DIR] [--budget-ms M] [--top N] [--jsonl]";
const BUCKET_BYTES: u64 = 1 << 20;
// Inclusive upper bounds, followed in the counts array by an overflow bin.
const WALK_BOUNDS: [u64; 6] = [0, 16, 64, 256, 1024, 4096];

#[derive(Clone, Copy)]
enum Sampling {
    Sample(u64),
    Stride(u64),
}

impl Sampling {
    fn count(self, total: u64) -> u64 {
        match self {
            Self::Sample(k) => k.min(total),
            Self::Stride(s) => total.div_ceil(s),
        }
    }

    // Direct indexing, not a filter over lo..hi. For i < count(total), every
    // offset is distinct and < total, even when the products need 128 bits.
    fn offset(self, i: u64, total: u64) -> u64 {
        match self {
            Self::Sample(k) => {
                (u128::from(i) * u128::from(total) / u128::from(k.min(total))) as u64
            }
            Self::Stride(s) => i * s,
        }
    }

    fn description(self) -> Value {
        let (mode, n) = match self {
            Self::Sample(k) => ("sample", k),
            Self::Stride(s) => ("stride", s),
        };
        json!({"mode": mode, "s_or_k": n})
    }
}

enum Documents {
    Embedded(DocStarts),
    Map(DocStarts),
    ByteBuckets,
}

impl Documents {
    fn resolve(embedded: Option<DocStarts>, map: Option<&Path>, text_len: u64) -> Self {
        match (embedded, map) {
            (Some(starts), _) => Self::Embedded(starts),
            (None, Some(dir)) => Self::Map(DocStarts::from_xsep(dir, text_len)),
            (None, None) => Self::ByteBuckets,
        }
    }

    fn id(&self, pos: u64) -> u64 {
        match self {
            Self::Embedded(starts) | Self::Map(starts) => starts.rank(pos),
            Self::ByteBuckets => pos / BUCKET_BYTES,
        }
    }

    fn source(&self) -> &'static str {
        match self {
            Self::Embedded(_) => "m15",
            Self::Map(_) => "docs-map",
            Self::ByteBuckets => "byte-buckets",
        }
    }
}

// Gini = sum of differences over unordered pairs / (bins * sampled).
// For counts sorted descending, the gap after bin i separates (i+1)*(n-i-1)
// such pairs. This avoids both a quadratic loop and subtracting near-equals.
fn concentration(ranked: &[(u64, u64)], sampled: u64) -> (f64, f64) {
    if ranked.len() < 2 {
        return (0.0, 0.0);
    }
    let bins = ranked.len();
    let differences: f64 = ranked
        .windows(2)
        .enumerate()
        .map(|(i, pair)| (pair[0].1 - pair[1].1) as f64 * (i + 1) as f64 * (bins - i - 1) as f64)
        .sum();
    let entropy = ranked
        .iter()
        .map(|&(_, count)| {
            let share = count as f64 / sampled as f64;
            -share * share.log2()
        })
        .sum();
    (differences / (bins as f64 * sampled as f64), entropy)
}

pub(crate) fn summarize_docs(
    counts: HashMap<u64, u64>,
    sampled: u64,
    top: usize,
) -> (usize, Vec<Value>, f64, f64) {
    let mut ranked: Vec<_> = counts.into_iter().collect();
    ranked.sort_unstable_by_key(|&(id, count)| (Reverse(count), id));
    let (gini, entropy) = concentration(&ranked, sampled);
    let docs: Vec<_> = ranked.iter().take(top).map(|&(id, count)| {
        json!({"id": id, "count": count, "share": count as f64 / sampled as f64})
    }).collect();
    (ranked.len(), docs, gini, entropy)
}

fn placement(
    index: &Index,
    documents: &Documents,
    pattern: &[u8],
    sampling: Sampling,
    budget_ms: Option<u64>,
    top: usize,
) -> Value {
    let start = Instant::now();
    let mut cx = index.ctx();
    // Same remap + backward search as query --count. Symbol 0 is virtual END,
    // not a match for its inverse raw byte, even though total[0] is nonzero.
    let work: Vec<_> = pattern
        .iter()
        .rev()
        .map(|&b| index.reader.sigma[b as usize])
        .collect();
    let (lo, hi) = if work.iter().any(|&s| s == 0 || index.total[s as usize] == 0) {
        (0, 0)
    } else {
        cx.search(&work)
    };
    let total = hi - lo;
    let target = sampling.count(total);
    let mut counts = HashMap::new();
    let mut sampled = 0;
    let mut walk_sum: u128 = 0;
    let mut walk_max = 0;
    let mut walk_bins = [0u64; WALK_BOUNDS.len() + 1];
    let budget = budget_ms.map(Duration::from_millis);
    for i in 0..target {
        // Cooperative: always finish the first walk, never interrupt an LF walk.
        if i != 0 && budget.is_some_and(|limit| start.elapsed() >= limit) {
            break;
        }
        let (pos, steps) = cx.locate_steps(lo + sampling.offset(i, total));
        *counts.entry(documents.id(pos)).or_insert(0u64) += 1;
        walk_sum += u128::from(steps);
        walk_max = walk_max.max(steps);
        walk_bins[WALK_BOUNDS.partition_point(|&b| b < steps)] += 1;
        sampled += 1;
    }
    let (occupied, docs, gini, entropy) = summarize_docs(counts, sampled, top);
    let pattern = match std::str::from_utf8(pattern) {
        Ok(s) => json!(s),
        Err(_) => json!(pattern),
    };
    let mut row = json!({"pattern": pattern, "total_m": total, "sampled": sampled,
        "sampling": sampling.description(), "docs": docs, "occupied_docs": occupied,
        "gini": gini, "entropy_bits": entropy, "truncated": sampled < target,
        "walk_steps_mean": walk_sum as f64 / sampled.max(1) as f64, "walk_steps_max": walk_max,
        "walk_steps_bins": walk_bins, "elapsed_ms": start.elapsed().as_secs_f64() * 1e3});
    if let Some(ms) = budget_ms {
        row["budget_ms"] = json!(ms);
    }
    row
}

pub fn command(args: &[String]) -> Result<()> {
    let mut args = args.iter().map(String::as_str);
    let (mut container, mut patterns, mut map) = (None, None, None);
    let (mut sampling, mut budget_ms, mut top) = (None, None, 10);
    let mut separator = b'\n';
    while let Some(flag) = args.next() {
        let mut value = || args.next().with_context(|| format!("{flag} needs a value"));
        match flag {
            "--help" | "-h" => {
                println!("{USAGE}\nDefault: 256 evenly spaced SA rows; top 10 occupied documents.\nlines: LF-delimited bytes; records: 0x1e-delimited bytes (query format).\n--budget-ms applies per pattern, checked between locates.");
                return Ok(());
            }
            "--container" => container = Some(value()?),
            "--patterns" => patterns = Some(value()?),
            "--docs-map" => map = Some(Path::new(value()?)),
            "--patterns-format" => {
                separator = match value()? {
                    "lines" => b'\n',
                    "records" => 0x1e,
                    _ => bail!("{flag} must be lines or records"),
                }
            }
            "--stride" | "--sample" => {
                ensure!(sampling.is_none(), "give only one of --sample or --stride");
                let n = value()?
                    .parse()
                    .with_context(|| format!("{flag} needs a positive integer"))?;
                ensure!(n > 0, "{flag} must be positive");
                sampling = Some(if flag == "--sample" {
                    Sampling::Sample(n)
                } else {
                    Sampling::Stride(n)
                });
            }
            "--budget-ms" => {
                budget_ms = Some(
                    value()?
                        .parse()
                        .context("--budget-ms needs a nonnegative integer")?,
                )
            }
            "--top" => {
                top = value()?
                    .parse()
                    .context("--top needs a nonnegative integer")?
            }
            "--jsonl" => (), // The only output contract.
            _ => bail!("unknown option {flag}; usage: {USAGE}"),
        }
    }
    let container = container.context("--container is required")?;
    let patterns = patterns.context("--patterns is required")?;
    let sampling = sampling.unwrap_or(Sampling::Sample(256));
    let mut input =
        BufReader::new(File::open(patterns).with_context(|| format!("open {patterns}"))?);
    let reader = Reader::open(container).map_err(anyhow::Error::msg)?;
    // Current Reader requires m15. Do not bypass the format gate for fallbacks.
    let embedded = reader
        .members
        .iter()
        .any(|m| m.id == M15)
        .then(|| DocStarts::from_container(&reader));
    let documents = Documents::resolve(embedded, map, reader.n - 1);
    let index = Index::open(reader, 1).map_err(anyhow::Error::msg)?;
    let mut out = io::stdout().lock();
    let mut header = json!({"type": "header", "sampling": sampling.description(), "top": top,
        "patterns_format": if separator == b'\n' { "lines" } else { "records" },
        "doc_source": documents.source(), "gini_population": "occupied_sampled_bins",
        "walk_steps_bin_upper_inclusive": WALK_BOUNDS, "walk_steps_last_bin": "overflow"});
    if matches!(documents, Documents::ByteBuckets) {
        header["bucket_bytes"] = json!(BUCKET_BYTES);
    }
    writeln!(out, "{header}")?;
    let mut record = Vec::new();
    for i in 0u64.. {
        record.clear();
        // Bound malformed input as well: at most one query-sized record in RAM.
        if (&mut input)
            .take(65537)
            .read_until(separator, &mut record)?
            == 0
        {
            ensure!(i != 0, "{patterns}: empty pattern file");
            break;
        }
        if record.last() == Some(&separator) {
            record.pop();
        }
        ensure!(
            (1..=65536).contains(&record.len()),
            "{patterns}: record {i} length must be 1..=65536"
        );
        writeln!(
            out,
            "{}",
            placement(&index, &documents, &record, sampling, budget_ms, top)
        )?;
    }
    Ok(())
}

fn hex_bytes(bytes: &[u8]) -> String {
    const HEX: &[u8; 16] = b"0123456789abcdef";
    let mut out = String::with_capacity(bytes.len() * 2);
    for &b in bytes {
        out.push(HEX[(b >> 4) as usize] as char);
        out.push(HEX[(b & 15) as usize] as char);
    }
    out
}

/// `xsa sample-rows`: exact systematic samples of arbitrary context intervals.
///
/// This is deliberately a separate command from `places`: it exposes the row
/// schedule rather than document shares and does not change places' output
/// contract. The interval search and offset schedule are the same code path.
pub fn sample_rows(args: &[String]) -> Result<()> {
    use sha2::{Digest, Sha256};
    use std::os::unix::fs::FileExt;

    const USAGE: &str = "xsa sample-rows --container C --contexts FILE [--patterns-format lines|records] --k K [--docs-map DIR] [--corpus FILE [--bytes N]] [--jsonl]";
    let mut container = None;
    let mut contexts = None;
    let mut k = None;
    let mut corpus = None;
    let mut bytes = None;
    let mut docs_map = None;
    let mut separator = b'\n';
    let mut format_name = "lines";
    let mut it = args.iter();
    while let Some(flag) = it.next() {
        let mut value = || it.next().with_context(|| format!("{flag} needs a value"));
        match flag.as_str() {
            "--container" => container = Some(value()?.clone()),
            "--contexts" | "--patterns" => contexts = Some(value()?.clone()),
            "--patterns-format" => {
                format_name = match value()?.as_str() {
                    "lines" => { separator = b'\n'; "lines" }
                    "records" => { separator = 0x1e; "records" }
                    _ => bail!("--patterns-format must be lines or records"),
                };
            }
            "--k" => {
                let n = value()?.parse::<u64>().context("--k needs a positive integer")?;
                ensure!(n > 0, "--k must be positive");
                k = Some(n);
            }
            "--corpus" => corpus = Some(value()?.clone()),
            "--bytes" => {
                let n = value()?.parse::<usize>().context("--bytes needs a byte count")?;
                bytes = Some(n);
            }
            "--docs-map" => docs_map = Some(Path::new(value()?).to_path_buf()),
            "--jsonl" => {} // the only output contract
            "--help" | "-h" => {
                println!("{USAGE}");
                return Ok(());
            }
            _ => bail!("unknown option {flag}; {USAGE}"),
        }
    }
    let container = container.context("--container is required")?;
    let contexts = contexts.context("--contexts is required")?;
    let k = k.context("--k is required")?;
    if bytes.is_some() && corpus.is_none() {
        bail!("--bytes requires --corpus");
    }
    let bytes = bytes.unwrap_or(16);

    let reader = Reader::open(&container).map_err(anyhow::Error::msg)?;
    let text_len = reader.n - 1; // virtual END row
    let embedded = reader.members.iter().any(|m| m.id == M15);
    let (doc_starts, doc_source) = if embedded {
        (Some(DocStarts::from_container(&reader)), "m15")
    } else if let Some(dir) = docs_map.as_deref() {
        (Some(DocStarts::from_xsep(dir, text_len)), "docs-map")
    } else {
        (None, "unavailable")
    };
    let corpus_file = corpus.as_ref().map(|path| {
        ensure!(doc_starts.is_some(),
            "--corpus continuation reads require document starts (embedded m15 or --docs-map)");
        let file = File::open(path).with_context(|| format!("open --corpus {path}"))?;
        let actual = file.metadata()?.len();
        ensure!(actual == text_len,
            "--corpus {path} has {actual} bytes, container text has {text_len}");
        Ok::<_, anyhow::Error>(file)
    }).transpose()?;

    let index = Index::open(reader, 1).map_err(anyhow::Error::msg)?;
    let mut input = BufReader::new(
        File::open(&contexts).with_context(|| format!("open {contexts}"))?,
    );
    let mut out = io::stdout().lock();
    writeln!(out, "{}", json!({
        "type": "header",
        "command": "sample-rows",
        "k_requested": k,
        "schedule": "floor(i*N/K_eff)",
        "patterns_format": format_name,
        "doc_source": doc_source,
        "corpus": corpus.is_some(),
    }))?;

    let mut record = Vec::new();
    let mut context_id = 0u64;
    let mut total_samples = 0u64;
    loop {
        record.clear();
        if (&mut input).take(65537).read_until(separator, &mut record)? == 0 {
            ensure!(context_id != 0, "{contexts}: empty context file");
            break;
        }
        if record.last() == Some(&separator) {
            record.pop();
        }
        ensure!((1..=65536).contains(&record.len()),
            "context {context_id} length must be 1..=65536");
        let mut hasher = Sha256::new();
        hasher.update(&record);
        let digest = hasher.finalize();
        let mut sha = String::with_capacity(64);
        for b in digest {
            sha.push_str(&format!("{b:02x}"));
        }

        let work: Vec<_> = record.iter().rev()
            .map(|&b| index.reader.sigma[b as usize]).collect();
        let (lo, hi) = if work.iter().any(|&s| s == 0 || index.total[s as usize] == 0) {
            (0, 0)
        } else {
            let mut cx = index.ctx();
            cx.search(&work)
        };
        let occurrences = hi - lo;
        let k_eff = occurrences.min(k);
        writeln!(out, "{}", json!({
            "type": "context",
            "context_id": context_id,
            "length": record.len(),
            "sha256": sha,
            "lo": lo,
            "hi": hi,
            "occurrences": occurrences,
            "k_eff": k_eff,
            "doc_source": doc_source,
        }))?;

        let mut cx = index.ctx();
        for i in 0..k_eff {
            let offset = (u128::from(i) * u128::from(occurrences)
                / u128::from(k_eff)) as u64;
            let row = lo + offset;
            let (pos, lf_steps) = cx.locate_steps(row);
            let mut line = json!({
                "type": "sample",
                "context_id": context_id,
                "i": i,
                "offset": offset,
                "row": row,
                "pos": pos,
                "lf_steps": lf_steps,
            });
            let resolved = doc_starts.as_ref().and_then(|ds| {
                (pos < text_len).then(|| ds.rank_start(pos))
            });
            if let Some((docid, base)) = resolved {
                line["docid"] = json!(docid);
                line["start_in_doc"] = json!(pos - base);
                let ds = doc_starts.as_ref().expect("resolved document starts");
                line["doc_next"] = json!(if docid + 1 < ds.docs {
                    ds.select(docid + 1)
                } else {
                    text_len
                });
            }
            if let Some(file) = &corpus_file {
                let ds = doc_starts.as_ref().expect("checked above");
                if pos >= text_len {
                    line["end_of_text"] = json!(true);
                    line["continuation_at"] = json!(pos);
                    line["continuation_bytes"] = json!(0);
                    line["continuation_hex"] = json!("");
                } else {
                    let (docid, base) = resolved.unwrap();
                    let doc_next = if docid + 1 < ds.docs {
                        ds.select(docid + 1)
                    } else {
                        text_len
                    };
                    let at = pos.saturating_add(record.len() as u64);
                    line["continuation_at"] = json!(at);
                    if at > doc_next {
                        line["crossing_document_boundary"] = json!(true);
                        line["continuation_bytes"] = json!(0);
                        line["continuation_hex"] = json!("");
                    } else {
                        let end_branch = at == doc_next || at == text_len;
                        let want = if end_branch {
                            0
                        } else {
                            bytes.min((doc_next - at) as usize)
                        };
                        let mut continuation = vec![0u8; want];
                        if want != 0 {
                            file.read_exact_at(&mut continuation, at)
                                .with_context(|| format!("read {want} corpus bytes at {at}"))?;
                        }
                        line["end_branch"] = json!(end_branch);
                        line["continuation_bytes"] = json!(want);
                        line["continuation_hex"] = json!(hex_bytes(&continuation));
                    }
                }
            }
            writeln!(out, "{line}")?;
            total_samples += 1;
        }
        context_id += 1;
    }
    writeln!(out, "{}", json!({
        "type": "trailer",
        "contexts": context_id,
        "samples": total_samples,
    }))?;
    Ok(())
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn occupied_distribution() {
        let (gini, entropy) = concentration(&[(1, 2), (0, 1), (2, 1)], 4);
        assert_eq!(gini, 1.0 / 6.0);
        assert_eq!(entropy, 1.5);
        assert_eq!(concentration(&[], 0), (0.0, 0.0));
        assert_eq!(concentration(&[(1, 4)], 4), (0.0, 0.0));
    }

    #[test]
    fn missing_member_resolvers() {
        let buckets = Documents::resolve(None, None, 3 * BUCKET_BYTES);
        assert_eq!(buckets.source(), "byte-buckets");
        assert_eq!(
            (buckets.id(BUCKET_BYTES - 1), buckets.id(BUCKET_BYTES)),
            (0, 1)
        );
        let dir = tempfile::tempdir().unwrap();
        let mut data = b"XSEP".to_vec();
        for x in [1u32, 0, 64] {
            data.extend(x.to_le_bytes());
        }
        for x in [2u64, 123, 1, 0] {
            data.extend(x.to_le_bytes());
        }
        for x in [0u32, 70] {
            data.extend(x.to_le_bytes());
        }
        data.extend(0u64.to_le_bytes());
        std::fs::write(dir.path().join("seps.bin"), data).unwrap();
        let docs = Documents::resolve(None, Some(dir.path()), 123);
        assert_eq!(docs.source(), "docs-map");
        assert_eq!((docs.id(69), docs.id(70), docs.id(122)), (0, 1, 1));
    }
}
