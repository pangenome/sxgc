#!/usr/bin/env python3
"""Guard: the W47 fast stack is the unconditional default production build path.

W56 operator ruling: the W47 <4h 100 GB stack is the ONLY production `xsa build`
route and every optimization must be active by default, not opt-in.  This
source guard checks the shipped sources for that policy:

  * build_tools.py compiles the five W47 flags unconditionally and has no
    XSA_BUILD_* opt-in check for them;
  * build.rs does not watch those five gate envs;
  * shipped runtime defaults are on with no env, and stale disable/invalid env
    values are refused rather than silently switching the stack off;
  * parallel Route lookahead defaults to L=128, generations=3, bin_cap=513 with
    bounded explicit tuning controls;
  * the range geometry is the adaptive W47 formula with max lanes 256, groups
    cap 512, 1 GiB/lane grant cap and the 100,000,000 target request ceiling;
  * select_build_route has no XSA_BUILD_RANGE_FRAGMENTS opt-out and no raw
    selector silently falls back to the legacy row pipe (only non-raw adapters
    retain the compatibility route).

This is a source guard, not a replacement for the full exact build gates.
"""
from pathlib import Path
import re

ROOT = Path(__file__).resolve().parents[2]
UNCONDITIONAL_FLAGS = [
    "ONE_EXPANSION_PROTOTYPE",
    "PFP_PARALLEL_ROUTE_REFINE",
    "PFP_COMPRESSED_CHI_CHUNKS",
    "PFP_PAGED_ROUTE_DIRECTORY",
    "PFP_WIDE_LANE_ACCOUNTING",
]
COMPILE_GATE_ENVS = [
    "XSA_BUILD_ONE_EXPANSION_PROTOTYPE",
    "XSA_BUILD_PARALLEL_ROUTE_REFINE",
    "XSA_BUILD_COMPRESSED_CHI_CHUNKS",
    "XSA_BUILD_PAGED_ROUTE_DIRECTORY",
    "XSA_BUILD_WIDE_LANE_ACCOUNTING",
]


def fail(msg):
    raise SystemExit(f"DEFAULT_FAST_STACK_GUARD_FAIL: {msg}")


def read(rel):
    return (ROOT / rel).read_text()


def main():
    bt = read("xsa/build_tools.py")
    br = read("xsa/build.rs")
    bpfp = read("xsa/src/build_pfp.rs")
    wide_h = read("xsa/runtime/rolling/wide_lane_accounting.hpp")
    paged_h = read("xsa/runtime/rolling/paged_route_directory.hpp")
    route_h = read("xsa/runtime/rolling/finite_route64.hpp")
    chi_h = read("xsa/runtime/bit6/chi_witness_chunks.hpp")
    finish_h = read("xsa/runtime/bit6/stream_finish.hpp")
    ledger_h = read("xsa/runtime/bit6/repair_ledger.hpp")
    frag_cpp = read("xsa/runtime/pfp/range_fragment.cpp")
    native_cpp = read("xsa/runtime/pfp/range_native.cpp")
    bits_h = read("xsa/runtime/rolling/finite_route_bits.hpp")
    overlap_h = read("xsa/runtime/rolling/wires_run_overlap.hpp")
    cols_h = read("xsa/runtime/pfp/columns.hpp")
    cols_rs = read("xsa/src/build_pfp/columns.rs")
    view_h = read("xsa/runtime/rolling/raw_rank_view64.hpp")
    parse_cpp = read("xsa/runtime/pfp/parse.cpp")

    for macro in UNCONDITIONAL_FLAGS:
        if not re.search(rf"^\s*\w+\s*=\s*\[['\"]-D{macro}['\"]\]\s*$", bt, re.M):
            fail(f"fast macro is not an unconditional build flag: -D{macro}")
    for env in COMPILE_GATE_ENVS:
        if env in bt:
            fail(f"build_tools.py still has a compile opt-in gate: {env}")
        if env in br:
            fail(f"build.rs still watches a retired compile opt-in gate: {env}")
    if "cargo:rustc-env" in br and "XSA_BUILD_" in br:
        fail("build.rs exposes a private gate env as rustc-env")

    # Runtime defaults are on with no env; stale disable values refuse.
    if 'if(!s||!*s||!std::strcmp(s,"0"))return false;' in wide_h:
        fail("wide-lane accounting is still an opt-in env gate")
    if "PFP_WIDE_LANE_ACCOUNTING value=%s expected=1" not in wide_h:
        fail("wide-lane accounting no longer refuses a stale invalid/disable env")
    if 'if (!s || !*s || !std::strcmp(s, "0")) return false;' in paged_h:
        fail("paged Route directory is still an opt-in env gate")
    if "gate=PFP_PAGED_ROUTE_DIRECTORY value=%s expected=1" not in paged_h:
        fail("paged Route directory no longer refuses a stale invalid/disable env")
    if "static bool parallel_route_refine_enabled(){" in route_h:
        body = route_h.split("static bool parallel_route_refine_enabled(){", 1)[1].split("\n }", 1)[0]
        if "return true;" not in body or "PFP_ROUTE_REFINE_REFUSED kind=gate" not in body:
            fail("parallel Route refine is not default-on with stale disable refusal")
    else:
        fail("parallel_route_refine_enabled missing")
    if "PARALLEL_LOOKAHEAD_DEFAULT=128" not in route_h:
        fail("parallel Route lookahead default L=128 missing")
    if "static bool lookahead_env(U& L,U& G,U& bins){" not in route_h:
        fail("lookahead_env missing")
    lbody = route_h.split("static bool lookahead_env(U& L,U& G,U& bins){", 1)[1].split("\n }", 1)[0]
    if "L=PARALLEL_LOOKAHEAD_DEFAULT" not in lbody or "G=3;bins=PARALLEL_LOOKAHEAD_BINS" not in lbody:
        fail("lookahead defaults are not L=128/G=3/bins=513")
    if "if(!s||!*s)return false;" in lbody:
        fail("lookahead is still an opt-in gate")
    if 'return e && std::strcmp(e, "1") == 0;' in chi_h:
        fail("compressed chi chunks are still an opt-in env gate")
    if "compressed chi chunks are the unconditional production format" not in chi_h:
        fail("compressed chi chunks no longer refuse a stale disable env")

    # W72: the compact repair ledger is unconditional with no compile opt-in;
    # an explicit stale PFP_REPAIR_LEDGER value refuses by name.
    if "XSA_BUILD_REPAIR_LEDGER" in bt or "XSA_BUILD_REPAIR_LEDGER" in br:
        fail("repair ledger still has a compile opt-in gate")
    if "is retired: the compact repair ledger" not in ledger_h:
        fail("stale PFP_REPAIR_LEDGER values are not refused by name")
    if "return RepairLedgerMode::Compact;" not in ledger_h:
        fail("compact repair ledger is not the unconditional default mode")

    # One-expansion grid/chi path is unconditional and has no prototype env gate.
    if 'env_enabled("ONE_EXPANSION_PROTOTYPE")' in frag_cpp or 'env_enabled("ONE_EXPANSION_PROTOTYPE")' in finish_h:
        fail("one-expansion is still gated by ONE_EXPANSION_PROTOTYPE env")
    if "const bool oe_proto = true;" not in frag_cpp or "const bool oe_enabled = true;" not in frag_cpp:
        fail("one-expansion grid/chi writer path is not unconditional in range_fragment.cpp")
    if "ONE_EXPANSION_PROTOTYPE" in native_cpp and "ONE_EXPANSION_REFUSED kind=gate" not in native_cpp:
        fail("stale ONE_EXPANSION_PROTOTYPE env is not refused by name")
    if "default_activation=ACTIVE" not in native_cpp or "default_activation=NO-GO" in native_cpp:
        fail("wide-lane policy still reports default activation NO-GO")

    # W48 encode read staging and W49 Wires|Run overlap are compiled and active
    # under the promoted unconditional parallel/lookahead Route path.
    if "decode_span_batch_mem" not in route_h or "layout_read_ranges" not in bits_h:
        fail("W48 encode read staging missing from the default parallel Route path")
    if "#include \"rolling/wires_run_overlap.hpp\"" not in frag_cpp:
        fail("W49 Wires|Run overlap header not included in range_fragment.cpp")
    if "wires_run_overlap::policy" not in frag_cpp or "RANGE_FRAG_OVERLAP" not in frag_cpp:
        fail("W49 Wires|Run overlap policy/accounting missing")
    if "bounded_queue=1 default_activation=ACTIVE" not in frag_cpp:
        fail("W49 overlap policy is not marked ACTIVE")
    if "getenv" in overlap_h:
        fail("W49 overlap policy must not use an opt-in env gate")

    # W60 compact columns are the only column format on the default path:
    # versioned headers, explicit legacy refusal, dictionary-only root census.
    for magic in ("XSCIDS01", "XSCTYP01", "XSCINV01"):
        if magic not in cols_h:
            fail(f"compact column magic missing: {magic}")
    if 'const PFP_COLUMNS: &[&str] = &["parse.u64", "typemeta", "inverse", "histogram", "vocab"];' not in bpfp:
        fail("PFP_COLUMNS does not name the compact typemeta column")
    if "columns::refuse_legacy_columns(&cols)" not in bpfp:
        fail("build does not refuse legacy headerless columns by name")
    if "PFP_COLUMN_REFUSED name=phrases.ref" not in cols_rs or "XSCIDS01" not in cols_rs:
        fail("legacy phrases.ref or old parse column is not refused by name")
    if "dictionary_available" not in view_h or "dictionary_typemeta" not in route_h:
        fail("dictionary-only root radix census is not wired into Route")

    # Adaptive W47 geometry promoted for the ordinary raw path.
    for const, val in (
        ("RANGE_FRAGMENT_BYTES_PER_GROUP", "6_250_000"),
        ("RANGE_FRAGMENT_MAX_GROUPS", "512"),
        ("RANGE_FRAGMENT_MAX_LANES", "256"),
        ("RANGE_FRAGMENT_GRANT_CAP", "1 << 30"),
        ("RANGE_FRAGMENT_MAX_TARGET", "100_000_000"),
    ):
        if not re.search(rf"const {const}: u64 = {re.escape(val)};", bpfp):
            fail(f"geometry constant changed: {const} != {val}")
    if "let groups = (n / RANGE_FRAGMENT_BYTES_PER_GROUP).clamp(1, RANGE_FRAGMENT_MAX_GROUPS);" not in bpfp:
        fail("adaptive groups formula changed from clamp(n / 6.25MB, 1, 512)")
    if "range_fragment_default_workers(groups, cpus)" not in bpfp:
        fail("adaptive default worker formula missing")
    if "fn prep_default_workers(n: u64, cpus: usize) -> usize" not in bpfp or "PREP_WORKERS_MAX: u64 = 32" not in bpfp:
        fail("bounded adaptive prep worker formula missing")
    if "workers = prep_default_workers(n, affinity()).to_string();" not in bpfp:
        fail("prep stages do not use the bounded adaptive team on the raw route")
    if 'PFP_VOCAB_GATHER k=' not in parse_cpp or "workers=%" not in parse_cpp:
        fail("vocab gather worker accounting missing")

    # Raw builds have no legacy opt-out or silent legacy selector fallback.
    if "XSA_BUILD_RANGE_FRAGMENTS" in bpfp:
        fail("XSA_BUILD_RANGE_FRAGMENTS opt-out still present")
    if "fn select_build_route" not in bpfp:
        fail("select_build_route missing")
    body = bpfp.split("fn select_build_route", 1)[1].split("\n}", 1)[0]
    if body.count("BuildRoute::Legacy") != 1 or "source_not_raw" not in body:
        fail("raw selector can still silently switch to the legacy row pipe")
    if "raw builds run the unconditional range-native fast stack" not in body:
        fail("raw legacy selectors are not refused by name")

    print("DEFAULT_FAST_STACK_GUARD_PASS "
          f"gates={len(UNCONDITIONAL_FLAGS)} default_unconditional=1 opt_in=0 "
          "compact_repair_ledger=1 "
          "raw_legacy_fallback=0 lookahead_default=128 "
          f"max_lanes=256 groups_cap=512 grant_cap=1073741824 target_max=100000000 "
          "w48_read_staging=1 w49_wires_run_overlap=1")


if __name__ == "__main__":
    main()
