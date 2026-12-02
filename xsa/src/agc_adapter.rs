//! AGC forward records -> pure corpus bytes, XSEP v1 starts and stored contig names.
use anyhow::{ensure, Context, Result};
use std::fs::{self, File};
use std::io::{BufReader, BufWriter, Read, Seek, SeekFrom, Write};
use std::path::Path;

pub const FILES: [&str; 3] = ["corpus.bin", "seps.bin", "names.tsv"];

struct Records {
    corpus: BufWriter<File>,
    names: BufWriter<File>,
    seps: BufWriter<File>,
    docs: u64,
    bytes: u64,
    previous: u64,
}

impl Records {
    fn create(dir: &Path) -> Result<Self> {
        let mut seps = BufWriter::new(File::create(dir.join("seps.bin"))?);
        seps.write_all(&[0; 48])?;
        Ok(Self {
            corpus: BufWriter::new(File::create(dir.join("corpus.bin"))?),
            names: BufWriter::new(File::create(dir.join("names.tsv"))?),
            seps,
            docs: 0,
            bytes: 0,
            previous: 0,
        })
    }

    fn push(&mut self, name: &str, seq: &[u8]) -> Result<()> {
        ensure!(
            !seq.is_empty(),
            "empty contig {name}: XSEP needs distinct document starts"
        );
        ensure!(
            !name.contains(['\t', '\r', '\n']),
            "contig name not representable in names.tsv: {name:?}"
        );
        ensure!(
            self.docs < u32::MAX as u64,
            "XSEP document count exceeds u32::MAX"
        );
        let delta = u32::try_from(self.bytes - self.previous)
            .context("XSEP start delta exceeds u32::MAX")?;
        self.seps.write_all(&delta.to_le_bytes())?;
        writeln!(self.names, "{}\t{name}", self.docs)?;
        self.corpus.write_all(seq)?;
        self.previous = self.bytes;
        self.bytes = self
            .bytes
            .checked_add(seq.len() as u64)
            .context("corpus size overflow")?;
        self.docs += 1;
        Ok(())
    }

    fn finish(mut self, dir: &Path) -> Result<(u64, u64)> {
        ensure!(self.docs != 0, "no contigs in AGC archive");
        self.corpus.flush()?;
        self.names.flush()?;
        self.seps.flush()?;
        // Stride one: append one absolute anchor per delta. Only the small delta
        // column is reread; neither contig bytes nor a table of all starts is spooled.
        let mut deltas = BufReader::new(File::open(dir.join("seps.bin"))?);
        deltas.seek(SeekFrom::Start(48))?;
        let mut start = 0u64;
        for _ in 0..self.docs {
            let mut delta = [0; 4];
            deltas.read_exact(&mut delta)?;
            start += u32::from_le_bytes(delta) as u64;
            self.seps.write_all(&start.to_le_bytes())?;
        }
        self.seps.rewind()?;
        self.seps.write_all(b"XSEP")?;
        for n in [1u32, 0, 1] {
            self.seps.write_all(&n.to_le_bytes())?;
        }
        for n in [self.docs, self.bytes, self.docs, 0] {
            self.seps.write_all(&n.to_le_bytes())?;
        }
        self.seps.flush()?;
        Ok((self.docs, self.bytes))
    }
}

pub fn decode(archive: &Path, scratch: &Path, cancelled: impl Fn() -> bool) -> Result<(u64, u64)> {
    let partial = tempfile::tempdir_in(scratch)?;
    let mut out = Records::create(partial.path())?;
    agc2flat::visit_archive(
        archive
            .to_str()
            .context("AGC decoder needs a UTF-8 archive path")?,
        |sample, name, seq| {
            ensure!(!cancelled(), "interrupted");
            out.push(name, seq)
                .with_context(|| format!("{sample}/{name}"))
        },
    )?;
    let counts = out.finish(partial.path())?;
    for file in FILES {
        fs::rename(partial.path().join(file), scratch.join(file))?;
    }
    Ok(counts)
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn forward_contigs_have_no_framing_and_stride_one_starts() {
        let dir = tempfile::tempdir().unwrap();
        // AGC 3.2.1: agc create -t 1 -d -o two-contigs.agc sample.fa.
        let archive =
            Path::new(env!("CARGO_MANIFEST_DIR")).join("../agc2flat/tests/data/two-contigs.agc");
        assert_eq!(decode(&archive, dir.path(), || false).unwrap(), (2, 45));
        assert_eq!(
            fs::read(dir.path().join("corpus.bin")).unwrap(),
            b"ACGTACGTACGTACGTACGTACGTACGTACGTNNACGTNNNNNNN"
        );
        assert_eq!(
            fs::read(dir.path().join("names.tsv")).unwrap(),
            b"0\tchrOne\n1\tchrTwo\n"
        );
        let mut expected = b"XSEP".to_vec();
        for n in [1u32, 0, 1] {
            expected.extend(n.to_le_bytes());
        }
        for n in [2u64, 45, 2, 0] {
            expected.extend(n.to_le_bytes());
        }
        for n in [0u32, 32] {
            expected.extend(n.to_le_bytes());
        }
        for n in [0u64, 32] {
            expected.extend(n.to_le_bytes());
        }
        assert_eq!(fs::read(dir.path().join("seps.bin")).unwrap(), expected);
    }
}
