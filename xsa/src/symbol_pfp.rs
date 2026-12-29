//! Shared recursive PFP parse / census / leaf / lift orchestration.
//!
//! Both product paths apply `pfp_parse ids` to a packed `XSCIDS01` ID tape,
//! read the 40-byte census, descend while the census requires another parse
//! level, produce the leaf inverse, and lift back up with `pfp_lift`. This
//! module owns that recursion and the census decoding. The declared front-end
//! differences stay in each host:
//!
//! * byte (`build_pfp::rank_tape`): the L1 byte-mode parse (with the unused END
//!   byte) happens before the chain; the leaf is `stream_rank inverse`; the
//!   descend decision is memory/free constrained; stage receipts are journaled.
//! * token (`symbol_expansion::run_pfp_chain`): the L1 `pfp_parse ids` is the
//!   front-end; the leaf seeds the trivial `m = 1` inverse of the child parse
//!   and lifts it; descent continues while the census upper size exceeds one.
//!
//! The driver makes no ordering or format decision: it only sequences the
//! host's parse, descend, leaf and lift operations.

use std::fmt;
use std::fs;
use std::path::{Path, PathBuf};

/// The 40-byte `pfp_parse` census: five little-endian `u64` words.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub struct PfpCensus {
    /// Lower tape length (`n`).
    pub lower: u64,
    /// Upper parse tape length (`m`).
    pub upper: u64,
    /// Upper dictionary size (`k`).
    pub words: u64,
    /// Sum of distinct owned strides (`U`).
    pub owned: u64,
    /// Largest input ID.
    pub max_id: u64,
}

#[derive(Clone, Debug, PartialEq, Eq)]
pub struct PfpChainError {
    message: String,
}

impl PfpChainError {
    pub fn new(message: impl Into<String>) -> Self {
        Self {
            message: message.into(),
        }
    }
}

impl fmt::Display for PfpChainError {
    fn fmt(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
        f.write_str(&self.message)
    }
}

impl std::error::Error for PfpChainError {}

impl PfpCensus {
    /// Decode the exact 40-byte census extent.
    pub fn from_bytes(bytes: &[u8]) -> Result<Self, PfpChainError> {
        if bytes.len() != 40 {
            return Err(PfpChainError::new("bad PFP census extent"));
        }
        let word = |i: usize| u64::from_le_bytes(bytes[8 * i..8 * i + 8].try_into().unwrap());
        Ok(Self {
            lower: word(0),
            upper: word(1),
            words: word(2),
            owned: word(3),
            max_id: word(4),
        })
    }

    /// Common census shape shared by both front-ends: positive lengths/word
    /// count, a contracting upper level within the lower length, and an owned
    /// stride total within the lower length.
    pub fn is_valid(&self) -> bool {
        self.lower > 0
            && self.upper > 0
            && self.words > 0
            && self.words <= self.upper
            && self.upper <= self.lower
            && self.owned <= self.lower
    }
}

/// Read and decode the 40-byte census in `path`. The error texts are the ones
/// the token front-end historically reported.
pub fn read_pfp_census(path: &Path) -> Result<PfpCensus, PfpChainError> {
    let bytes = fs::read(path)
        .map_err(|e| PfpChainError::new(format!("read census {}: {e}", path.display())))?;
    PfpCensus::from_bytes(&bytes)
        .map_err(|_| PfpChainError::new(format!("bad PFP census extent in {}", path.display())))
}

/// One parse workspace produced for a level: the census of the parse and the
/// directory holding `parse.u64`, `typemeta`, `census` and the child inverse.
#[derive(Clone, Debug)]
pub struct ChildParse {
    pub census: PfpCensus,
    pub dir: PathBuf,
}

impl ChildParse {
    pub fn tape(&self) -> PathBuf {
        self.dir.join("parse.u64")
    }

    pub fn inverse(&self) -> PathBuf {
        self.dir.join("inverse")
    }
}

/// Front-end seams used by the shared recursion. Each implementation owns its
/// own stage invocation, journaling and budget accounting.
pub trait PfpChainHost {
    type Error;
    type Outcome;
    type ChildState;

    /// Return `Some(outcome)` when the level's inverse is already durably
    /// adopted and the level can be skipped entirely.
    fn adopt_level(
        &mut self,
        level: u32,
        tape: &Path,
        inverse: &Path,
    ) -> Result<Option<Self::Outcome>, Self::Error>;

    /// Produce (or adopt) the parse of `tape` into the level's child workspace
    /// and return the child census and directory.
    fn parse_child(
        &mut self,
        level: u32,
        tape: &Path,
        inverse: &Path,
    ) -> Result<ChildParse, Self::Error>;

    /// Descend into the child parse (recursion + lift) instead of taking the
    /// level's leaf.
    fn descend(&mut self, level: u32, tape: &Path, child: &ChildParse) -> Result<bool, Self::Error>;

    /// Return `Some(state)` when the child inverse is already adopted and the
    /// recursive call can be skipped; `state` is handed to `lift`.
    fn adopt_child(
        &mut self,
        level: u32,
        tape: &Path,
        child: &ChildParse,
    ) -> Result<Option<Self::ChildState>, Self::Error>;

    /// Finish a freshly recursive child (for example journal its receipt) and
    /// return the state handed to `lift`.
    fn child_done(
        &mut self,
        level: u32,
        tape: &Path,
        child: &ChildParse,
        outcome: Self::Outcome,
    ) -> Result<Self::ChildState, Self::Error>;

    /// Lift the child inverse into `inverse` for `tape`.
    fn lift(
        &mut self,
        level: u32,
        tape: &Path,
        inverse: &Path,
        child: &ChildParse,
        state: Self::ChildState,
    ) -> Result<Self::Outcome, Self::Error>;

    /// Produce the level inverse directly from the leaf strategy.
    fn leaf(
        &mut self,
        level: u32,
        tape: &Path,
        inverse: &Path,
        child: &ChildParse,
    ) -> Result<Self::Outcome, Self::Error>;
}

/// Run one level of the recursive PFP chain. `tape` is the packed lower ID tape
/// whose inverse is written to `inverse`; `level` is the 1-based chain level
/// reported in stage names and receipts.
pub fn run_pfp_chain_level<H: PfpChainHost>(
    host: &mut H,
    level: u32,
    tape: &Path,
    inverse: &Path,
) -> Result<H::Outcome, H::Error> {
    if let Some(outcome) = host.adopt_level(level, tape, inverse)? {
        return Ok(outcome);
    }
    let child = host.parse_child(level, tape, inverse)?;
    if host.descend(level, tape, &child)? {
        let state = match host.adopt_child(level, tape, &child)? {
            Some(state) => state,
            None => {
                let child_outcome = run_pfp_chain_level(host, level + 1, &child.tape(), &child.inverse())?;
                host.child_done(level, tape, &child, child_outcome)?
            }
        };
        host.lift(level, tape, inverse, &child, state)
    } else {
        host.leaf(level, tape, inverse, &child)
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::cell::RefCell;
    use std::rc::Rc;

    fn census(lower: u64, upper: u64) -> PfpCensus {
        PfpCensus {
            lower,
            upper,
            words: upper,
            owned: lower / 2,
            max_id: upper,
        }
    }

    #[test]
    fn census_decodes_five_words_and_refuses_short_extent() {
        let mut bytes = Vec::new();
        for value in [5u64, 3, 2, 4, 9] {
            bytes.extend_from_slice(&value.to_le_bytes());
        }
        let c = PfpCensus::from_bytes(&bytes).unwrap();
        assert_eq!(
            (c.lower, c.upper, c.words, c.owned, c.max_id),
            (5, 3, 2, 4, 9)
        );
        assert!(c.is_valid());
        assert!(PfpCensus::from_bytes(&bytes[..39]).is_err());
        let mut bad = bytes.clone();
        bad[8..16].copy_from_slice(&0u64.to_le_bytes());
        assert!(!PfpCensus::from_bytes(&bad).unwrap().is_valid());
    }

    #[test]
    fn chain_driver_sequences_descend_leaf_lift_and_adoption() {
        #[derive(Default)]
        struct Trace {
            events: Vec<String>,
        }
        struct Mock {
            trace: Rc<RefCell<Trace>>,
            adopted_child: bool,
        }
        impl Mock {
            fn record(&self, event: impl Into<String>) {
                self.trace.borrow_mut().events.push(event.into());
            }
        }
        impl PfpChainHost for Mock {
            type Error = ();
            type Outcome = u64;
            type ChildState = u64;

            fn adopt_level(&mut self, level: u32, _: &Path, _: &Path) -> Result<Option<u64>, ()> {
                self.record(format!("adopt_level {level}"));
                Ok(None)
            }
            fn parse_child(&mut self, level: u32, tape: &Path, _: &Path) -> Result<ChildParse, ()> {
                self.record(format!("parse {level} {}", tape.display()));
                Ok(ChildParse {
                    census: census(100, if level == 1 { 10 } else { 1 }),
                    dir: PathBuf::from(format!("/mock/level-{level}")),
                })
            }
            fn descend(&mut self, level: u32, _: &Path, _: &ChildParse) -> Result<bool, ()> {
                self.record(format!("descend {level}"));
                Ok(level < 2)
            }
            fn adopt_child(&mut self, level: u32, _: &Path, _: &ChildParse) -> Result<Option<u64>, ()> {
                self.record(format!("adopt_child {level}"));
                Ok(if self.adopted_child { Some(7) } else { None })
            }
            fn child_done(&mut self, level: u32, _: &Path, _: &ChildParse, outcome: u64) -> Result<u64, ()> {
                self.record(format!("child_done {level} {outcome}"));
                Ok(outcome + 1)
            }
            fn lift(&mut self, level: u32, _: &Path, _: &Path, _: &ChildParse, state: u64) -> Result<u64, ()> {
                self.record(format!("lift {level} {state}"));
                Ok(state + 1)
            }
            fn leaf(&mut self, level: u32, _: &Path, _: &Path, _: &ChildParse) -> Result<u64, ()> {
                self.record(format!("leaf {level}"));
                Ok(9)
            }
        }
        let trace = Rc::new(RefCell::new(Trace::default()));
        let mut host = Mock { trace: trace.clone(), adopted_child: false };
        let out = run_pfp_chain_level(&mut host, 1, Path::new("/mock/p1"), Path::new("/mock/inv")).unwrap();
        assert_eq!(out, 11);
        assert_eq!(
            trace.borrow().events,
            vec![
                "adopt_level 1",
                "parse 1 /mock/p1",
                "descend 1",
                "adopt_child 1",
                "adopt_level 2",
                "parse 2 /mock/level-1/parse.u64",
                "descend 2",
                "leaf 2",
                "child_done 1 9",
                "lift 1 10",
            ]
        );
        // An adopted child inverse skips the recursive level entirely.
        trace.borrow_mut().events.clear();
        let mut host = Mock { trace: trace.clone(), adopted_child: true };
        let out = run_pfp_chain_level(&mut host, 1, Path::new("/mock/p1"), Path::new("/mock/inv")).unwrap();
        assert_eq!(out, 8);
        assert_eq!(
            trace.borrow().events,
            vec![
                "adopt_level 1",
                "parse 1 /mock/p1",
                "descend 1",
                "adopt_child 1",
                "lift 1 7",
            ]
        );
    }
}
