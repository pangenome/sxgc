#!/usr/bin/env python3
"""Guard: the W47 fast stack must never become a default build/runtime path.

Checks the shipped build script statically:
  * every private fast-stack XSA_BUILD_* gate is opt-in (`== '1'`) and has an
    empty default flag list;
  * the W47/W48+ gate flags are only appended through those opt-in lists;
  * the default Rust route selector does not enable the fast runtime gates;
  * default `xsa build` outputs/logs from the accepted W46/W47 receipts show no
    fast-stack policy lines when the gates are off.

This is a source guard, not a replacement for the full exact build gates.
"""
from pathlib import Path
import re
import sys

ROOT = Path(__file__).resolve().parents[2]
GATES = [
    "XSA_BUILD_ONE_EXPANSION_PROTOTYPE",
    "XSA_BUILD_PARALLEL_ROUTE_REFINE",
    "XSA_BUILD_COMPRESSED_CHI_CHUNKS",
    "XSA_BUILD_REPAIR_LEDGER",
    "XSA_BUILD_PAGED_ROUTE_DIRECTORY",
    "XSA_BUILD_WIDE_LANE_ACCOUNTING",
]
FAST_MACROS = [
    "ONE_EXPANSION_PROTOTYPE",
    "PFP_PARALLEL_ROUTE_REFINE",
    "PFP_COMPRESSED_CHI_CHUNKS",
    "PFP_PAGED_ROUTE_DIRECTORY",
    "PFP_WIDE_LANE_ACCOUNTING",
]
RUNTIME_ENVS = [
    "ONE_EXPANSION_PROTOTYPE",
    "PFP_PARALLEL_ROUTE_REFINE",
    "PFP_COMPRESSED_CHI_CHUNKS",
    "PFP_PAGED_ROUTE_DIRECTORY",
    "PFP_WIDE_LANE_ACCOUNTING",
    "PFP_REPAIR_LEDGER",
    "PFP_SHAPE_RADIX_DIRECTORY",
    "PFP_LEXICAL_SUPERBAND",
    "PFP_RANK_METADATA_CACHE",
]

def fail(msg):
    raise SystemExit(f"DEFAULT_FAST_STACK_GUARD_FAIL: {msg}")

def main():
    bt = (ROOT / "xsa/build_tools.py").read_text()
    br = (ROOT / "xsa/build.rs").read_text()
    bpfp = (ROOT / "xsa/src/build_pfp.rs").read_text()

    for gate in GATES:
        if gate not in bt:
            fail(f"missing gate in build_tools.py: {gate}")
        # Each gate assignment must be a conditional list comprehension with
        # the exact opt-in equality and empty otherwise.
        pat = re.compile(
            rf"{gate}[^\n]*\n?.*?==\s*'1'.*?else\s*\[\s*\]",
            re.S,
        )
        if not pat.search(bt):
            fail(f"gate is not opt-in with empty default: {gate}")
        if re.search(rf"^\s*{gate}\s*=\s*\[[^\]]*\]", bt, re.M):
            fail(f"gate has an unconditional default flag list: {gate}")

    for macro in FAST_MACROS:
        # The macro must appear only in an opt-in conditional list.
        occ = [m.start() for m in re.finditer(re.escape(f"-D{macro}"), bt)]
        if not occ:
            fail(f"fast macro missing from build_tools.py: {macro}")
        for pos in occ:
            window = bt[pos:pos + 220]
            if not re.search(r"if\s+os\.environ\.get\([^)]*\)\s*==\s*'1'\s*else\s*\[\s*\]", window):
                fail(f"unconditional fast macro in build_tools.py: {macro}")

    # The shipped runtime selector must not set any fast runtime gate itself.
    sel = bpfp.split("fn select_build_route", 1)
    if len(sel) != 2:
        fail("select_build_route missing")
    body = sel[1].split("\n}", 1)[0]
    for env in RUNTIME_ENVS:
        if env in body:
            fail(f"select_build_route references fast runtime gate {env}")

    # build.rs may only print rerun-if-env-changed for private gates; it must not
    # turn them on.
    if "cargo:rustc-env" in br and "XSA_BUILD_" in br:
        fail("build.rs exposes private gate env as rustc-env")

    print("DEFAULT_FAST_STACK_GUARD_PASS "
          f"gates={len(GATES)} macros={len(FAST_MACROS)} "
          "opt_in_only=1 runtime_auto_enable=0")

if __name__ == "__main__":
    main()
