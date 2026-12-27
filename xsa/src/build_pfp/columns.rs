//! Versioned compact PFP column headers. A legacy headerless column is refused
//! by name; no reader falls back to the u64 formats.
use std::fs::{self, File};
use std::io::{self, Read};
use std::path::Path;

pub const HEADER: u64 = 64;
pub const IDS_MAGIC: &[u8; 8] = b"XSCIDS01";
pub const TYPE_MAGIC: &[u8; 8] = b"XSCTYP01";
pub const INV_MAGIC: &[u8; 8] = b"XSCINV01";

pub fn width_for(max_value: u64) -> u8 {
    if max_value <= 0xff { 1 }
    else if max_value <= 0xffff { 2 }
    else if max_value <= 0xffff_ffff { 4 }
    else if max_value <= (1u64 << 40) - 1 { 5 }
    else { 8 }
}
pub fn legal_width(w: u8) -> bool { matches!(w, 1 | 2 | 4 | 5 | 8) }

fn word(b: &[u8], at: usize) -> u64 {
    u64::from_le_bytes(b[at..at + 8].try_into().unwrap())
}
fn head64(path: &Path, name: &str) -> io::Result<[u8; 64]> {
    let mut f = File::open(path)?;
    let mut h = [0u8; 64];
    f.read_exact(&mut h).map_err(|e| io::Error::new(io::ErrorKind::UnexpectedEof,
        format!("{name} short compact header: {e}")))?;
    Ok(h)
}

#[derive(Clone, Copy, Debug)]
pub struct IdsHeader { pub m: u64, pub k: u64, pub width: u8 }
pub fn read_ids(path: &Path) -> io::Result<IdsHeader> {
    let h = head64(path, "parse.u64")?;
    if &h[..8] != IDS_MAGIC {
        return Err(io::Error::new(io::ErrorKind::InvalidData,
            "PFP_COLUMN_REFUSED name=parse.u64 field=format_magic expected=XSCIDS01 legacy_u64_tape=retired"));
    }
    let (m, k) = (word(&h, 8), word(&h, 16));
    let w = word(&h, 24);
    if !legal_width(w as u8) || w != width_for(k.wrapping_sub(1)) as u64 || m == 0 || k == 0 {
        return Err(io::Error::new(io::ErrorKind::InvalidData,
            format!("PFP_COLUMN_REFUSED name=parse.u64 field=geometry m={m} k={k} width={w}")));
    }
    Ok(IdsHeader { m, k, width: w as u8 })
}
pub fn ids_size(h: &IdsHeader) -> u64 { HEADER + h.m * h.width as u64 }

#[derive(Clone, Copy, Debug)]
pub struct TypeHeader { pub k: u64, pub m: u64, pub n: u64, pub terminal: u64, pub freq_width: u8, pub stride_width: u8 }
pub fn read_type(path: &Path) -> io::Result<TypeHeader> {
    let h = head64(path, "typemeta")?;
    if &h[..8] != TYPE_MAGIC {
        return Err(io::Error::new(io::ErrorKind::InvalidData,
            "PFP_COLUMN_REFUSED name=typemeta field=format_magic expected=XSCTYP01 legacy_phrases_ref=retired"));
    }
    let (k, m, n, terminal) = (word(&h, 8), word(&h, 16), word(&h, 24), word(&h, 32));
    let (fw, sw) = (word(&h, 40), word(&h, 48));
    if k == 0 || m == 0 || n == 0 || terminal >= k || !legal_width(fw as u8) || !legal_width(sw as u8)
        || fw != width_for(m) as u64 || sw != width_for(n) as u64 {
        return Err(io::Error::new(io::ErrorKind::InvalidData,
            format!("PFP_COLUMN_REFUSED name=typemeta field=geometry k={k} m={m} n={n} terminal={terminal} fw={fw} sw={sw}")));
    }
    Ok(TypeHeader { k, m, n, terminal, freq_width: fw as u8, stride_width: sw as u8 })
}
pub fn type_size(h: &TypeHeader) -> u64 {
    HEADER + h.k * (h.freq_width as u64 + h.stride_width as u64)
}

#[derive(Clone, Copy, Debug)]
pub struct InvHeader { pub m: u64, pub width: u8 }
pub fn read_inv(path: &Path) -> io::Result<InvHeader> {
    let h = head64(path, "inverse")?;
    if &h[..8] != INV_MAGIC {
        return Err(io::Error::new(io::ErrorKind::InvalidData,
            "PFP_COLUMN_REFUSED name=inverse field=format_magic expected=XSCINV01 legacy_u64_inverse=retired"));
    }
    let m = word(&h, 8);
    let w = word(&h, 16);
    if !legal_width(w as u8) || w != width_for(m) as u64 || m == 0 {
        return Err(io::Error::new(io::ErrorKind::InvalidData,
            format!("PFP_COLUMN_REFUSED name=inverse field=geometry m={m} width={w}")));
    }
    Ok(InvHeader { m, width: w as u8 })
}
pub fn inv_size(m: u64) -> u64 { HEADER + m * width_for(m) as u64 }
pub fn load_packed(bytes: &[u8], i: u64, w: u8) -> u64 {
    let at = HEADER as usize + i as usize * w as usize;
    let mut v = 0u64;
    for j in 0..w as usize {
        v |= (bytes[at + j] as u64) << (8 * j);
    }
    v
}

/// Refuse legacy column names or old-format files before any stage can adopt them.
pub fn refuse_legacy_columns(cols: &Path) -> Result<(), String> {
    if cols.join("phrases.ref").exists() {
        return Err("PFP_COLUMN_REFUSED name=phrases.ref field=legacy_24b_ref retired expected=typemeta (use fresh scratch)".into());
    }
    for (name, check) in [
        ("parse.u64", (|p: &Path| read_ids(p).map(|_| ())) as fn(&Path) -> io::Result<()>),
        ("typemeta", (|p: &Path| read_type(p).map(|_| ())) as fn(&Path) -> io::Result<()>),
        ("inverse", (|p: &Path| read_inv(p).map(|_| ())) as fn(&Path) -> io::Result<()>),
    ] {
        let p = cols.join(name);
        if p.exists() {
            if let Err(e) = check(&p) {
                let _ = fs::metadata(&p);
                return Err(format!("{e} (existing column {} is not the compact format; use fresh scratch)", p.display()));
            }
        }
    }
    Ok(())
}

#[cfg(test)]
mod tests {
    use super::*;

    fn write_header(path: &Path, magic: &[u8; 8], fields: &[(usize, u64)]) {
        let mut h = [0u8; 64];
        h[..8].copy_from_slice(magic);
        for &(at, v) in fields {
            h[at..at + 8].copy_from_slice(&v.to_le_bytes());
        }
        fs::write(path, h).unwrap();
    }

    #[test]
    fn compact_headers_accept_width_five_u64_geometry() {
        // Synthetic geometry past u32::MAX-1: every PFP column widens to 5 B
        // and the size helpers stay 64-bit without truncation.
        let dir = tempfile::tempdir().unwrap();
        let m = u64::from(u32::MAX) + 10;
        let k = u64::from(u32::MAX) + 20;
        let n = u64::from(u32::MAX) + 30;
        assert_eq!((width_for(m), width_for(k), width_for(n)), (5, 5, 5));
        let ids = dir.path().join("parse.u64");
        write_header(&ids, IDS_MAGIC, &[(8, m), (16, k), (24, 5)]);
        let ih = read_ids(&ids).unwrap();
        assert_eq!((ih.m, ih.k, ih.width), (m, k, 5));
        assert_eq!(ids_size(&ih), HEADER + m * 5);
        let ty = dir.path().join("typemeta");
        write_header(&ty, TYPE_MAGIC, &[(8, k), (16, m), (24, n), (32, 0), (40, 5), (48, 5)]);
        let th = read_type(&ty).unwrap();
        assert_eq!(
            (th.k, th.m, th.n, th.terminal, th.freq_width, th.stride_width),
            (k, m, n, 0, 5, 5)
        );
        assert_eq!(type_size(&th), HEADER + k * 10);
        let inv = dir.path().join("inverse");
        write_header(&inv, INV_MAGIC, &[(8, m), (16, 5)]);
        let vh = read_inv(&inv).unwrap();
        assert_eq!((vh.m, vh.width), (m, 5));
        assert_eq!(inv_size(m), HEADER + m * 5);
        // A stale width-4 header is refused by name once m/k/n cross u32.
        write_header(&ids, IDS_MAGIC, &[(8, m), (16, k), (24, 4)]);
        let e = read_ids(&ids).unwrap_err().to_string();
        assert!(e.contains("PFP_COLUMN_REFUSED"), "{e}");
    }
}
