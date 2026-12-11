//! One byte-parse durability unit: the parked vocab is authenticated with the
//! other three columns, even if rank is interrupted before its vocab receipt.
use super::*;
use std::os::unix::fs::MetadataExt;

const LEAF: u64 = 16 << 20;

fn journal_note(path: &Path, note: &str) -> Result<(), Fail> {
    let mut journal = fs::OpenOptions::new()
        .append(true)
        .open(path)
        .map_err(|e| e.to_string())?;
    writeln!(journal, "{note}")
        .and_then(|_| journal.sync_data())
        .map_err(|e| e.to_string())?;
    resume_note(note);
    Ok(())
}

struct Admission<'a> {
    dir: &'a Path,
    journal: &'a Path,
    grant: u64,
    source: &'static str,
    memory: u64,
    vm_need: u64,
}

impl Admission<'_> {
    /// `existing` is already on this filesystem (the scan on the second check).
    /// Charge full file blocks for every possible partial segment, not merely
    /// serialized lengths. statvfs is a preflight, not a reservation against
    /// another writer on the mount.
    fn check(
        &self,
        phase: &str,
        bytes: u64,
        files: u64,
        existing: u64,
        terms: &str,
    ) -> Result<(), Fail> {
        let c =
            std::ffi::CString::new(self.dir.as_os_str().as_bytes()).map_err(|e| e.to_string())?;
        let mut stat: libc::statvfs = unsafe { std::mem::zeroed() };
        if unsafe { libc::statvfs(c.as_ptr(), &mut stat) } != 0 {
            return Err(format!(
                "typed scratch {}: {}",
                self.dir.display(),
                io::Error::last_os_error()
            )
            .into());
        }
        let block = stat.f_frsize.max(stat.f_bsize);
        // A partial data block and a directory/metadata allowance per file.
        let need = bytes.saturating_add(files.saturating_mul(2 * block));
        let free = stat.f_bavail.saturating_mul(stat.f_frsize);
        let additional = need.saturating_sub(existing);
        let note = format!("PFP_TYPED_PLAN phase={phase} {terms} logical={bytes} files={files} block={block} need={need} grant={} source={} additional={additional} free={free} free_inodes={} memory_need={} memory_grant={} leaf={LEAF}",
                           self.grant, self.source, stat.f_favail, self.vm_need, self.memory);
        journal_note(self.journal, &note)?;
        if need > self.grant
            || additional > free
            || files > stat.f_favail
            || self.vm_need > self.memory
        {
            return Err(format!(
                "typed naming does not fit scratch filesystem {}: {note}",
                self.dir.display()
            )
            .into());
        }
        Ok(())
    }
}

#[allow(clippy::too_many_arguments)]
pub(super) fn project(
    phases: &mut Phases,
    binary: &Path,
    raw: &Path,
    work: &Path,
    n: u64,
    journal: &Path,
    budget: u64,
    granted: Option<u64>,
    memory: u64,
) -> Result<String, Fail> {
    // Upper bound on the two resident growing words plus a reallocation in
    // flight (design: 5L), leaf/ordinal tile, fixed fanout and VM headroom.
    let mut inherited = libc::rlimit {
        rlim_cur: 0,
        rlim_max: 0,
    };
    if unsafe { libc::getrlimit(libc::RLIMIT_AS, &mut inherited) } != 0 {
        return Err(format!("typed VM grant: {}", io::Error::last_os_error()).into());
    }
    let admission = Admission {
        dir: work,
        journal,
        grant: granted.unwrap_or(budget),
        source: if granted.is_some() {
            "--typed-scratch"
        } else {
            "pfp-default"
        },
        vm_need: (32 << 20) + LEAF + 5 * n.min(u32::MAX as u64),
        memory: memory.min(32 << 30).min(inherited.rlim_cur),
    };
    let scan = work.join("scan.tt");
    let named = work.join("named.tt");
    let types = work.join("types.tt");
    let hist = work.join("histogram");
    let refs = work.join("phrases.ref");
    let tape = work.join("parse.u64");
    let vocab = work.join("vocab");
    let stage = |phases: &mut Phases,
                 mode: &str,
                 src: &Path,
                 dst: &Path,
                 side: Option<&Path>|
     -> Result<(Option<String>, u64), Fail> {
        let private = tempfile::tempdir_in(work).map_err(|e| e.to_string())?;
        let mut cmd = vec![
            path_arg(binary),
            "--vm-bytes".into(),
            admission.memory.to_string().into(),
            mode.into(),
            path_arg(src),
            path_arg(dst),
            path_arg(private.path()),
            LEAF.to_string().into(),
        ];
        if let Some(side) = side {
            cmd.push(path_arg(side));
        }
        let result = phases.run(&format!("typed {mode}"), &[cmd]);
        // Written on success and immediately before refusing a path over cap.
        let stats = fs::read(private.path().join("segments.stats"));
        let mut limit = 0;
        if let Ok(stats) = stats {
            let fields: [u8; 24] = stats
                .try_into()
                .map_err(|_| "bad typed segment stats".to_string())?;
            let word = |i: usize| u64::from_le_bytes(fields[i * 8..i * 8 + 8].try_into().unwrap());
            limit = word(0);
            let note = format!(
                "PFP_TYPED_SEGMENTS stage={mode} limit={limit} peak={} refused_count={}",
                word(1),
                word(2)
            );
            journal_note(journal, &note)?;
        }
        result?;
        if limit == 0 {
            return Err("missing typed segment stats".to_string().into());
        }
        let digest = if mode == "scan" {
            let sha =
                fs::read_to_string(private.path().join("raw.sha256")).map_err(|e| e.to_string())?;
            if sha.len() != 64 || !sha.bytes().all(|c| c.is_ascii_hexdigit()) {
                return Err("invalid typed scan digest".to_string().into());
            }
            Some(sha)
        } else {
            None
        };
        private
            .close()
            .map_err(|e| format!("retire typed {mode} workspace: {e}"))?;
        Ok((digest, limit))
    };
    // M <= N. S = 37 + 15M + N + 8(M-1). No pre-scan of RAW.
    let scan_max = 29 + 24 * n;
    admission.check(
        "scan",
        scan_max + 2048 + 64,
        12,
        0,
        &format!("n={n} scan_max={scan_max}"),
    )?;
    let before = fs::metadata(raw).map_err(|e| e.to_string())?;
    let (sha, segment_limit) = stage(phases, "scan", raw, &scan, Some(&hist))?;
    let after = fs::metadata(raw).map_err(|e| e.to_string())?;
    let stamp = |s: &fs::Metadata| {
        (
            s.dev(),
            s.ino(),
            s.len(),
            s.ctime(),
            s.ctime_nsec(),
            s.mtime(),
            s.mtime_nsec(),
        )
    };
    if before.len() != n || stamp(&before) != stamp(&after) {
        return Err("RAW changed during typed scan".to_string().into());
    }
    let s = file_len(&scan)?;
    if s <= 29 + n || s > scan_max || (s - 29 - n) % 23 != 0 {
        return Err("bad typed scan geometry".to_string().into());
    }
    let m = (s - 29 - n) / 23;
    let payload = n + 8 * (m - 1);
    // Before K is known use K <= M and representative payload <= payload.
    let bins = s + 8 * m; // LocatedRecord includes original start
    let manifests = 2 * 40 * m;
    let name = 2 * s + 2 * bins + manifests + 24 * m;
    // At most eight u64 ordinal radix digits. Include all generations.
    let ordinal = s + 24 * m + 8 * m + 8 * 16 * m;
    let parked = 8 * (m + 1) + payload;
    let spools = 4 * m + payload;
    let vocab_peak = s + 24 * m + 8 * m + spools + parked;
    // Types production can retain two typed streams beside refs/tape.
    let types_peak = 2 * s + 32 * m;
    // Do not enlarge any downstream schedule: the parked vocab is extra to
    // the complete ordinary rank/rows logical budget, never borrowed from it.
    let downstream = budget + parked;
    let peak = 2048
        + name
            .max(ordinal)
            .max(vocab_peak)
            .max(types_peak)
            .max(downstream);
    // At most one nonempty segment per occurrence per live generation;
    // ordinal recursion retires consumed parents except one per ancestor.
    admission.check("project", peak, (2*m).min(segment_limit)+32, s, &format!("n={n} m={m} stream={s} bins={bins} manifests={manifests} name={name} ordinal={ordinal} types={types_peak} parked={parked} spools={spools} vocab={vocab_peak} downstream={downstream}"))?;
    stage(phases, "name", &scan, &named, Some(&refs))?;
    fs::remove_file(scan).map_err(|e| e.to_string())?;
    stage(phases, "tape", &named, &tape, None)?;
    stage(phases, "types", &named, &types, None)?;
    fs::remove_file(named).map_err(|e| e.to_string())?;
    stage(phases, "vocab", &types, &vocab, None)?;
    fs::remove_file(types).map_err(|e| e.to_string())?;
    let k = file_len(&refs)? / 24;
    if k == 0
        || k > m
        || file_len(&refs)? != 24 * k
        || file_len(&tape)? != 8 * m
        || file_len(&hist)? != 2048
        || file_len(&vocab)? > parked
    {
        return Err("inconsistent typed column geometry".to_string().into());
    }
    Ok(sha.unwrap())
}

/// A resume may have a smaller scratch grant than the one that produced the
/// parse. Charge the parked column again before starting downstream work; the
/// ordinary rank and rows grants and their scheduling decisions stay unchanged.
pub(super) fn downstream(
    dir: &Path,
    journal: &Path,
    budget: u64,
    granted: Option<u64>,
    parked: u64,
) -> Result<(), Fail> {
    let grant = granted.unwrap_or(budget);
    let need = budget + parked;
    let free = free_bytes(dir).ok_or_else(|| {
        format!(
            "typed scratch: cannot measure free bytes at {}",
            dir.display()
        )
    })?;
    let note = format!("PFP_TYPED_DOWNSTREAM budget={budget} parked={parked} need={need} grant={grant} source={} free={free}",
                       if granted.is_some() { "--typed-scratch" } else { "pfp-default" });
    journal_note(journal, &note)?;
    if need > grant || budget > free {
        return Err(format!(
            "typed naming downstream does not fit scratch filesystem {}: {note}",
            dir.display()
        )
        .into());
    }
    Ok(())
}
