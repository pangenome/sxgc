//! `xsa build` dispatch: the ONE core (PFP) and the legacy construction chain
//! (`--input` / `--tape` / `--bin`). Both run natively; this binary spawns no
//! interpreter and no shell.
//!
//! THE DEFAULT ROUTE is PFP: `xsa build RAW --docs-map MAP -T SCRATCH -o INDEX`
//! and `xsa build --input FILE|DIR -o INDEX` enter `build_pfp` without any
//! route selector.  `--pfp` remains accepted for compatibility.  The legacy
//! construction chain runs only when explicitly selected (`--tape`, `--bin`,
//! `--selftest`, or the older `--input PATH --scratch DIR` spelling with no
//! `-o`).
//!
//! THE DATASET LANE lives in the same core: `--input FILE` (one document),
//! `--input DIR` (one document per regular file, ascending file-name byte
//! order) and `--dataset DIR` (a validated canonical dataset) all materialize
//! or validate the four-piece dataset and then run the UNCHANGED PFP path.
//! `--input` still reaches the tape/bin chain when it names that route's
//! arguments (`--tape`, `--bin`, `--selftest` or `--scratch` without `-o`, which
//! the chain requires and the dataset lane does not), so no existing spelling
//! moves.
use std::ffi::OsString;

/// The genomic source formats this build does NOT read. Their adapters are
/// being ported to Rust; until they land the refusal names the working route.
const ADAPTER_REFUSAL: &str = "\
The --fasta and --fastq source adapters are not yet ported to Rust.\n\
NOTHING WAS WRITTEN: no output file, no scratch tree, no log. Use:\n   \
   xsa build <raw-file> --docs-map <dir> -T <scratch> -o <index>\n   \
   xsa build --input <raw-file> --scratch <dir> [--docs-map <dir>]";

pub fn command(raw: &[OsString]) {
    // The selector is an option (in any position before `--`), not a new verb.
    // Forward the original argv so the PFP parser keeps normal option/value semantics.
    let mut flags = raw.iter().take_while(|a| *a != "--").filter_map(|a| a.to_str());
    // `--flag` in any spelling: bare or `--flag=VALUE`.
    let has = |name: &str| {
        flags
            .clone()
            .any(|a| a == name || a.starts_with(&format!("{name}=")))
    };
    let spelled = |long: &str, short: Option<&str>| {
        flags.clone().any(|a| {
            a == long
                || a.starts_with(&format!("{long}="))
                || short.is_some_and(|s| a == s || (a.starts_with(s) && !a.starts_with("--") && a.len() > s.len()))
        })
    };
    let out_given = spelled("--output", Some("-o"));
    let chain_flag = flags.clone().any(|a| matches!(a, "--tape" | "--bin" | "--selftest"));
    if flags.clone().any(|a| a == "--pfp") {
        if let Some(other) = flags.find(|a| matches!(*a, "--tape" | "--bin" | "--agc" | "--fasta" | "--fastq" | "--selftest")) {
            super::die(&format!("build: --pfp and {other} are mutually exclusive"));
        }
        super::build_pfp::command(raw);
    }
    if flags.clone().any(|a| a == "--agc" || a.starts_with("--agc=")) {
        if let Some(other) = flags.find(|a| matches!(a.split('=').next(), Some("--input" | "--tape" | "--bin" | "--selftest" | "--fasta" | "--fastq"))) {
            super::die(&format!("build: --agc and {other} are mutually exclusive"));
        }
        super::build_pfp::command(raw);
    }
    if has("--dataset") && chain_flag {
        let other = flags.find(|a| matches!(*a, "--tape" | "--bin" | "--selftest")).unwrap_or("--tape");
        super::die(&format!("build: --dataset and {other} are mutually exclusive"));
    }
    let args: Vec<_> = raw.iter().map(|a| a.to_str().unwrap_or_else(|| super::die("arguments must be UTF-8")).to_owned()).collect();
    if args.iter().any(|a| a == "--text") {
        super::die("build: LEGACY_TEXT_REFUSED: --text is retired; use xsa build --tape --input <file> --scratch <dir> (virtual END)");
    }
    if args.len() == 1 && matches!(args[0].as_str(), "--help" | "-h") {
        println!("usage: {}\n       See `xsa build --pfp --help` for PFP options (PFP is the default; --pfp is accepted for compatibility).\n\n{}", super::build_pfp::USAGE, super::chain::USAGE);
        return;
    }
    // THE DATASET LANE: --dataset always enters PFP (and refuses conflicting
    // sources there).
    if has("--dataset") {
        super::build_pfp::command(raw);
    }
    // THE LEGACY CHAIN is reachable only by explicit selection: its own
    // selectors, or the old `--input PATH --scratch DIR` spelling without -o.
    if chain_flag || (has("--input") && !out_given) {
        super::chain::command(&args);
        return;
    }
    // The document-bearing `--input FILE|DIR -o INDEX` lane enters PFP.
    if has("--input") {
        super::build_pfp::command(raw);
    }
    if args.iter().any(|a| matches!(a.as_str(), "--fasta" | "--fastq")) {
        super::die(&format!("build: INPUT_ADAPTER_REFUSED\n{ADAPTER_REFUSAL}"));
    }
    // EVERYTHING ELSE is an ordinary product build: PFP is the default route.
    // The PFP parser supplies the precise missing-argument or unknown-option
    // refusal for malformed invocations.
    super::build_pfp::command(raw);
}
