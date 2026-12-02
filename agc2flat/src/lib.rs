//! Forward AGC records, in the same sample/contig order as the flat-file CLI.
use anyhow::{Context, Result};
use ragc_core::{Decompressor, DecompressorConfig, CNV_NUM};

pub fn ascii_of(numeric: &[u8], upper: bool, sep: u8) -> Result<Vec<u8>> {
    let mut v = Vec::with_capacity(numeric.len());
    for &b in numeric {
        anyhow::ensure!(
            b != 0x1e,
            "corpus contract: reserved separator 0x1E must never appear in sequence content"
        );
        let c = if b < 16 { CNV_NUM[b as usize] } else { b'N' };
        if c == 0 || c == 1 || c == 2 {
            anyhow::bail!("forbidden byte {c} after conversion");
        }
        let c = if upper && c.is_ascii_lowercase() {
            c - 32
        } else {
            c
        };
        anyhow::ensure!(
            c != 0x1e && c != sep,
            "corpus contract: reserved separator 0x{sep:02X} must never appear in sequence content"
        );
        v.push(c);
    }
    Ok(v)
}

pub fn visit_sample(
    dec: &mut Decompressor,
    sample: &str,
    upper: bool,
    sep: u8,
    mut visit: impl FnMut(&str, &[u8]) -> Result<()>,
) -> Result<()> {
    for name in dec.list_contigs(sample)? {
        let numeric = dec
            .get_contig(sample, &name)
            .with_context(|| format!("decode {sample}/{name}"))?;
        visit(&name, &ascii_of(&numeric, upper, sep)?)?;
    }
    Ok(())
}

/// Expose the actual decoded bytes, without the framing added by agc2flat.
/// Callers must not infer lengths from archive metadata.
pub fn visit_archive(
    archive: &str,
    mut visit: impl FnMut(&str, &str, &[u8]) -> Result<()>,
) -> Result<()> {
    let mut dec = Decompressor::open(archive, DecompressorConfig { verbosity: 0 })?;
    for sample in dec.list_samples() {
        visit_sample(&mut dec, &sample, false, 0x1e, |name, seq| {
            visit(&sample, name, seq)
        })?;
    }
    Ok(())
}
