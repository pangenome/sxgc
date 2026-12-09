//! `xsa build` dispatch: the ONE core (`--pfp`) and the one construction chain
//! (`--input` / `--tape` / `--bin`). Both run natively; this binary spawns no
//! interpreter and no shell.
//!
//! THE DATASET LANE lives in the same core: `--input FILE` (one document),
//! `--input DIR` (one document per regular file, ascending file-name byte
//! order) and `--dataset DIR` (a validated canonical dataset) all materialize
//! or validate the four-piece dataset and then run the UNCHANGED `--pfp` path.
//! `--input` still reaches the tape/bin chain when it names that route's
//! arguments (`--tape`, `--bin`, `--selftest` or `--scratch`, which the chain
//! requires and the dataset lane does not), so no existing spelling moves.
use std::ffi::OsString;

/// The genomic source formats this build does NOT read. Their adapters are
/// being ported to Rust; until they land the refusal names the working route.
const ADAPTER_REFUSAL: &str = "\
The --fasta and --fastq source adapters are not yet ported to Rust.\n\
NOTHING WAS WRITTEN: no output file, no scratch tree, no log. Use:\n   \
   xsa build --input <raw-file> --scratch <dir> [--docs-map <dir>]\n   \
   xsa build --pfp <raw-file> --docs-map <dir> -T <scratch> -o <index>";

pub fn command(raw: &[OsString]) {
    let mut allow_stale = false;
    let mut options = true;
    let args: Vec<_> = raw.iter().filter(|arg| {
        if *arg == "--" { options = false; }
        if options && *arg == "--allow-stale-source" { allow_stale = true; false } else { true }
    }).cloned().collect();
    let raw = args.as_slice();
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
    if flags.clone().any(|a| a == "--pfp") {
        if let Some(other) = flags.find(|a| matches!(*a, "--tape" | "--bin" | "--agc" | "--fasta" | "--fastq" | "--selftest")) {
            super::die(&format!("build: --pfp and {other} are mutually exclusive"));
        }
        super::build_pfp::command(raw, allow_stale);
    }
    if flags.clone().any(|a| a == "--agc" || a.starts_with("--agc=")) {
        if let Some(other) = flags.find(|a| matches!(a.split('=').next(), Some("--input" | "--tape" | "--bin" | "--selftest" | "--fasta" | "--fastq"))) {
            super::die(&format!("build: --agc and {other} are mutually exclusive"));
        }
        super::build_pfp::command(raw, allow_stale);
    }
    let args: Vec<_> = raw.iter().map(|a| a.to_str().unwrap_or_else(|| super::die("arguments must be UTF-8")).to_owned()).collect();
    if args.iter().any(|a| a == "--text") {
        super::die("build: LEGACY_TEXT_REFUSED: --text is retired; use xsa build --tape --input <file> --scratch <dir> (virtual END)");
    }
    // THE DATASET LANE: --dataset always, and --input when it names the
    // document-bearing route (-o present, and none of the chain's own
    // selectors). A bare `--input FILE` without -o keeps going to the chain,
    // which requires --scratch - the spelling every existing script uses.
    let out_given = spelled("--output", Some("-o"));
    let chain_route = args.iter().any(|a| matches!(a.as_str(), "--tape" | "--bin" | "--selftest"));
    if has("--dataset") || (has("--input") && out_given && !chain_route) {
        super::build_pfp::command(raw, allow_stale);
    }
    if args.iter().any(|a| matches!(a.as_str(), "--input" | "--selftest")) {
        super::chain::command(&args, allow_stale); // the consolidated construction chain route
        return;
    }
    if args.len() == 1 && matches!(args[0].as_str(), "--help" | "-h") {
        println!("usage: {}\n       See `xsa build --pfp --help` for PFP options.\n\n{}", super::build_pfp::USAGE, super::chain::USAGE);
        return;
    }
    if args.iter().any(|a| matches!(a.as_str(), "--fasta" | "--fastq")) {
        super::die(&format!("build: INPUT_ADAPTER_REFUSED\n{ADAPTER_REFUSAL}"));
    }
    super::die(&format!("build: unknown option {} (try --help)", args.first().map(String::as_str).unwrap_or("")));
}
