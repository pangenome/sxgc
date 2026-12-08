//! XSS1: the single-owner session phrase protocol. Static branch frames never
//! pass through this codec. A complete Step is checked before its first write.
use std::ffi::c_void;
use std::io::{self, BufWriter, Read, Write};
use std::ptr::NonNull;

extern "C" {
    fn xsa_session_capacity() -> u32;
    fn xsa_session_open(seed: *const u8, len: u32) -> *mut c_void;
    fn xsa_session_close(session: *mut c_void);
    fn xsa_session_append(session: *mut c_void, bytes: *const u8, len: u32);
    fn xsa_session_query(
        session: *const c_void,
        term: *const u8,
        len: u32,
        limit: u32,
        positions: *mut u32,
    ) -> u32;
}

struct Session(NonNull<c_void>);
impl Drop for Session {
    fn drop(&mut self) {
        // Only the owning loop can obtain this handle, and it never clones it.
        unsafe { xsa_session_close(self.0.as_ptr()) }
    }
}

const LIMIT: usize = 12;
const MAGIC: &[u8; 4] = b"XSS1";
const STEP_MAX: usize = 65536;

fn invalid(msg: &str) -> io::Error {
    io::Error::new(io::ErrorKind::InvalidData, msg)
}

fn read_frame(input: &mut impl Read, max: usize) -> io::Result<Option<Vec<u8>>> {
    let mut size = [0; 4];
    if input.read(&mut size[..1])? == 0 {
        return Ok(None);
    }
    input.read_exact(&mut size[1..])?;
    let n = u32::from_le_bytes(size) as usize;
    if n > max {
        return Err(invalid("payload exceeds frame cap"));
    }
    let mut data = vec![0; n];
    input.read_exact(&mut data)?;
    Ok(Some(data))
}

fn reply(out: &mut impl Write, payload: &[u8]) -> io::Result<()> {
    out.write_all(&(payload.len() as u32).to_le_bytes())?;
    out.write_all(payload)?;
    out.flush()
}

enum Operation<'a> {
    Append(&'a [u8]),
    Query { limit: u8, term: &'a [u8] },
}

struct Step<'a> {
    ops: Vec<Operation<'a>>,
    final_len: u32,
    queries: u8,
}

fn parse_step(mut b: &[u8], committed: u32, capacity: u32) -> io::Result<Step<'_>> {
    if b.len() < 5 {
        return Err(invalid("short STEP header"));
    }
    let expected = u32::from_le_bytes(b[..4].try_into().unwrap());
    if expected != committed {
        return Err(invalid("stale expected committed length"));
    }
    let count = b[4];
    if !(1..=16).contains(&count) {
        return Err(invalid("STEP needs 1..16 operations"));
    }
    b = &b[5..];
    let mut step = Step {
        ops: Vec::with_capacity(count as usize),
        final_len: committed,
        queries: 0,
    };
    for _ in 0..count {
        if b.len() < 3 {
            return Err(invalid("short operation header"));
        }
        let kind = b[0];
        let size = u16::from_le_bytes([b[1], b[2]]) as usize;
        let body = b
            .get(3..3 + size)
            .ok_or_else(|| invalid("short operation body"))?;
        b = &b[3 + size..];
        let op = match kind {
            1 => {
                if !(1..=4096).contains(&size) {
                    return Err(invalid("APPEND needs 1..4096 bytes"));
                }
                step.final_len += size as u32;
                if step.final_len > capacity {
                    return Err(invalid("APPEND exceeds session capacity"));
                }
                Operation::Append(body)
            }
            2 => {
                if !(2..=1025).contains(&size) || body[0] as usize > LIMIT {
                    return Err(invalid("QUERY needs 1..1024 term bytes and limit 0..12"));
                }
                step.queries += 1;
                if step.queries > 8 {
                    return Err(invalid("STEP exceeds eight queries"));
                }
                Operation::Query {
                    limit: body[0],
                    term: &body[1..],
                }
            }
            3 => return Err(invalid("session refuses locate")),
            4 => return Err(invalid("session refuses anchors")),
            5 => return Err(invalid("session refuses --docs-sample")),
            _ => return Err(invalid("unknown session operation")),
        };
        step.ops.push(op);
    }
    if !b.is_empty() {
        return Err(invalid("trailing STEP bytes"));
    }
    Ok(step)
}

fn serve(input: &mut impl Read, out: &mut impl Write) -> io::Result<()> {
    let capacity = unsafe { xsa_session_capacity() };
    let open = read_frame(input, capacity as usize + 9)?.ok_or_else(|| invalid("missing OPEN"))?;
    if open.len() < 9 || &open[..4] != MAGIC {
        return Err(invalid("expected XSS1 OPEN"));
    }
    let tokens = open[4];
    let bytes = u32::from_le_bytes(open[5..9].try_into().unwrap());
    if tokens > 8 || bytes > capacity {
        return Err(invalid("invalid OPEN publication bound"));
    }
    let mut committed = (open.len() - 9) as u32;
    // Seed is borrowed only for this call; length already fits the native cap.
    let session = Session(
        NonNull::new(unsafe { xsa_session_open(open[9..].as_ptr(), committed) })
            .ok_or_else(|| invalid("failed to seed session"))?,
    );
    let mut ack = open[..9].to_vec();
    drop(open);
    ack.extend(committed.to_le_bytes());
    eprintln!("SESSION_OPEN protocol=XSS1 max_lag_tokens={tokens} max_lag_bytes={bytes} seed_bytes={committed}");
    reply(out, &ack)?;
    while let Some(data) = read_frame(input, STEP_MAX)? {
        let step = parse_step(&data, committed, capacity)?;
        let mut answer = Vec::with_capacity(5 + (9 + 4 * LIMIT) * step.queries as usize);
        answer.extend(step.final_len.to_le_bytes());
        answer.push(step.queries);
        for op in step.ops {
            match op {
                Operation::Append(b) => {
                    // Capacity for every append in this step was checked in parse_step.
                    unsafe { xsa_session_append(session.0.as_ptr(), b.as_ptr(), b.len() as u32) };
                    committed += b.len() as u32;
                }
                Operation::Query { term, limit } => {
                    let mut positions = [0u32; LIMIT];
                    // limit <= positions.len(); the query never retains either pointer.
                    let count = unsafe {
                        xsa_session_query(
                            session.0.as_ptr(),
                            term.as_ptr(),
                            term.len() as u32,
                            limit.into(),
                            positions.as_mut_ptr(),
                        )
                    };
                    let returned = count.min(limit.into()) as u8;
                    answer.extend(committed.to_le_bytes()); // eagerly published prefix
                    answer.extend(count.to_le_bytes());
                    answer.push(returned);
                    for p in &positions[..returned as usize] {
                        answer.extend(p.to_le_bytes());
                    }
                }
            }
        }
        reply(out, &answer)?;
    }
    Ok(())
}

pub(crate) fn command(flags: &[String]) {
    for f in flags {
        if f != "--serve" && f != "--cross-doc" {
            crate::die(&format!("branches --session refuses {f}"));
        }
    }
    if !flags.iter().any(|f| f == "--cross-doc") {
        crate::die("branches --session refuses boundary-aware counting: pass --cross-doc");
    }
    if !flags.iter().any(|f| f == "--serve") {
        crate::die("branches --session requires --serve");
    }
    serve(
        &mut io::stdin().lock(),
        &mut BufWriter::new(io::stdout().lock()),
    )
    .unwrap_or_else(|e| crate::die(&format!("branches --session frame: {e}")));
}
