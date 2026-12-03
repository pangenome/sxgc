//! Optional SXI2 m16, adjacent to document starts m15. No flag or version bump:
//! the sorted directory declares the member. LE u64 count, count+1 LE u64 byte
//! offsets (first zero, last payload length), concatenated name bytes, 0..7 zero
//! pad bytes for the trailing directory. Offsets are relative to the payload.
use crate::{docstarts::M15, qlite::Reader, sxi};
use sha2::{Digest, Sha256};
use std::fs::File;
use std::io::{BufRead, BufReader, BufWriter, Seek, SeekFrom, Write};
use std::path::Path;

pub const M16: u32 = 16;

#[derive(PartialEq, Eq)]
pub struct NamesTsv {
    pub count: u64,
    payload_bytes: u64,
    pub sha256: String,
}

impl NamesTsv {
    pub fn member_bytes(&self) -> u64 {
        member_size(self.count, self.payload_bytes)
    }

    pub fn read(path: &Path) -> Result<Self, String> {
        scan(path, |_| Ok(()))
    }
}

/// Strip ONLY the record framing and ordinal; in particular CR and non-UTF8
/// bytes in the name are not trimmed or replaced. Hold at most one TSV record.
fn scan(
    path: &Path,
    mut visit: impl FnMut(&[u8]) -> std::io::Result<()>,
) -> Result<NamesTsv, String> {
    let mut f = BufReader::new(File::open(path).map_err(|e| format!("{}: {e}", path.display()))?);
    let mut hash = Sha256::new();
    let mut line = Vec::new();
    let (mut count, mut bytes) = (0, 0);
    loop {
        line.clear();
        if f.read_until(b'\n', &mut line)
            .map_err(|e| format!("read names.tsv: {e}"))?
            == 0
        {
            break;
        }
        hash.update(&line);
        let row = line.strip_suffix(b"\n").unwrap_or(&line);
        let ordinal = format!("{count}\t");
        let name = row
            .strip_prefix(ordinal.as_bytes())
            .ok_or_else(|| format!("names.tsv: expected document {count} followed by TAB"))?;
        visit(name).map_err(|e| format!("encode names.tsv: {e}"))?;
        count += 1;
        bytes += name.len() as u64;
    }
    Ok(NamesTsv {
        count,
        payload_bytes: bytes,
        sha256: format!("{:x}", hash.finalize()),
    })
}

fn member_size(count: u64, payload: u64) -> u64 {
    (16 + count * 8 + payload).next_multiple_of(8)
}

fn word(b: &[u8], at: usize) -> u64 {
    u64::from_le_bytes(b[at..at + 8].try_into().unwrap())
}

pub fn validate(
    m: &sxi::Member,
    bytes: &[u8],
    starts: &sxi::Member,
    starts_bytes: &[u8],
) -> Result<(), String> {
    if m.codec != M16 || bytes.len() < 16 || starts_bytes.len() < 24 {
        return Err("m16 names: invalid codec or short m16/m15 header".into());
    }
    let count = word(bytes, 0);
    let docs = word(starts_bytes, 16);
    if count != docs || m.count != docs || starts.count != docs {
        return Err(format!("m16 names count {count} (directory {}) disagrees with m15 document count {docs} (directory {})", m.count, starts.count));
    }
    if count > (bytes.len() as u64 - 16) / 8 || word(bytes, 8) != 0 {
        return Err("m16 names: invalid offsets table".into());
    }
    let payload = 16 + count as usize * 8;
    let end = word(bytes, payload - 8);
    if end > (bytes.len() - payload) as u64
        || member_size(count, end) != m.bytes
        || bytes[payload + end as usize..].iter().any(|&x| x != 0)
    {
        return Err("m16 names: invalid final offset or padding".into());
    }
    Ok(())
}

pub fn lookup(bytes: &[u8], doc: u64) -> Option<&[u8]> {
    let count = word(bytes, 0);
    if doc >= count {
        return None;
    }
    let at = 8 + doc as usize * 8;
    let payload = 16 + count as usize * 8;
    let data = &bytes[payload..payload + word(bytes, payload - 8) as usize];
    Some(
        data.get(word(bytes, at) as usize..word(bytes, at + 8) as usize)
            .unwrap_or_else(|| {
                crate::die(&format!(
                    "m16 names: invalid offset pair for document {doc}"
                ))
            }),
    )
}

/// Extend only the unpublished emit inode. Existing payloads and directory
/// entries stay byte-for-byte unchanged. Assemble the two columns in sequential
/// passes over the TSV, without buffering the offsets or the concatenated names in memory. Each
/// pass hashes its own source bytes, so it cannot join new names to old offsets.
pub fn append(index: &Path, names: &Path, tsv: &NamesTsv) -> Result<(), String> {
    let count = tsv.count;
    let path = index.to_str().ok_or("m16 names: non-UTF8 index path")?;
    let reader = Reader::open(path)?;
    let docs = reader.member(M15).count;
    if count != docs {
        return Err(format!(
            "m16 names count {count} disagrees with m15 document count {docs}"
        ));
    }
    if reader.member_bytes(M16).is_some() {
        return Err("m16 names already present".into());
    }
    let total = reader.members.len() + 1;
    let at = reader.map().len() - 40 * (total - 1);
    let mut directory = reader.map()[at..].to_vec();
    let mut header = reader.map()[..64].to_vec();
    drop(reader);
    let member_bytes = tsv.member_bytes();
    let mut file = File::options()
        .write(true)
        .open(index)
        .map_err(|e| format!("append m16 names: {e}"))?;
    let mut out = BufWriter::new(&mut file);
    out.seek(SeekFrom::Start(at as u64))
        .map_err(|e| e.to_string())?;
    let mut crc = !0;
    let mut emit = |bytes: &[u8]| {
        crc = sxi::crc(crc, bytes);
        out.write_all(bytes)
    };
    emit(&count.to_le_bytes()).map_err(|e| e.to_string())?;
    emit(&0u64.to_le_bytes()).map_err(|e| e.to_string())?;
    let mut end = 0u64;
    let offsets_pass = scan(names, |name| {
        end += name.len() as u64;
        emit(&end.to_le_bytes())
    })?;
    if offsets_pass != *tsv || scan(names, |name| emit(name))? != *tsv {
        return Err("names.tsv changed during build".into());
    }
    emit(&[0; 8][..((8 - tsv.payload_bytes % 8) % 8) as usize]).map_err(|e| e.to_string())?;
    let mut entry = Vec::with_capacity(40);
    for v in [M16, M16] {
        entry.extend_from_slice(&v.to_le_bytes());
    }
    for v in [at as u64, member_bytes, count] {
        entry.extend_from_slice(&v.to_le_bytes());
    }
    entry.extend_from_slice(&(!crc).to_le_bytes());
    entry.extend_from_slice(&0u32.to_le_bytes());
    let slot = directory
        .chunks_exact(40)
        .position(|d| u32::from_le_bytes(d[..4].try_into().unwrap()) > M16)
        .unwrap_or(total - 1);
    directory.splice(40 * slot..40 * slot, entry);
    header[32..36].copy_from_slice(&(total as u32).to_le_bytes());
    header[36..40].copy_from_slice(&((64 + directory.len()) as u32).to_le_bytes());
    header[40..48]
        .copy_from_slice(&(at as u64 + member_bytes + directory.len() as u64).to_le_bytes());
    header[56..60].fill(0);
    let crc = !sxi::crc(sxi::crc(!0, &header), &directory);
    header[56..60].copy_from_slice(&crc.to_le_bytes());
    out.write_all(&directory)
        .and_then(|_| out.rewind())
        .and_then(|_| out.write_all(&header))
        .and_then(|_| out.flush())
        .map_err(|e| format!("write m16 names: {e}"))?;
    drop(out);
    file.sync_all()
        .map_err(|e| format!("sync m16 names: {e}"))?;
    Reader::open(path)?;
    Ok(())
}

impl Reader {
    pub fn document_name(&self, doc: u64) -> Option<&[u8]> {
        lookup(self.member_bytes(M16)?, doc)
    }

    /// Display only: leave printable UTF-8 readable, but never let a name
    /// introduce an extra output line. The on-disk name is always verbatim.
    pub fn document_label(&self, doc: u64) -> String {
        match self.document_name(doc) {
            None => format!("doc {doc}"),
            Some(bytes) => match std::str::from_utf8(bytes) {
                Ok(s) if !s.chars().any(char::is_control) => s.to_owned(),
                _ => crate::qlite::escape_bytes(bytes),
            },
        }
    }

    pub fn document_location(&self, doc: u64, offset: u64) -> String {
        if self.member_bytes(M16).is_some() {
            format!("{}:{offset}", self.document_label(doc))
        } else {
            format!("doc {doc}, +{offset}")
        }
    }

    /// JSON strings cannot carry invalid UTF-8. Use the original octets as a
    /// JSON byte array in that case rather than losing information to U+FFFD.
    pub fn json_document_name(&self, doc: u64) -> Option<serde_json::Value> {
        let bytes = self.document_name(doc)?;
        Some(match std::str::from_utf8(bytes) {
            Ok(name) => serde_json::json!(name),
            Err(_) => serde_json::json!(bytes),
        })
    }

    pub fn add_document_name(&self, object: &mut serde_json::Value, doc: u64) {
        if let Some(name) = self.json_document_name(doc) {
            object["name"] = name;
        }
    }
}
