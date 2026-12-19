#!/usr/bin/env python3
"""Verify the W56 unconditional-default promotion receipt evidence."""
from pathlib import Path
import json
import sys

ROOT = Path(__file__).resolve().parents[1]
FAIL = []


def check(ok, msg):
    if not ok:
        FAIL.append(msg)


def fields(line):
    return dict(tok.split("=", 1) for tok in line.split()[1:] if "=" in tok)


def get_lines(text, prefix):
    return [fields(s) for s in text.splitlines() if s.startswith(prefix + " ")]


def check_arm(name, pin, size, expect_parallel, expect_grant=1073741824):
    d = ROOT / "logs" / name
    check((d / "index.sha256").read_text().strip() == pin, f"{name}: pin mismatch")
    check((d / "index.size").read_text().strip() == str(size), f"{name}: size mismatch")
    check((d / "rc.txt").read_text().strip() == "0", f"{name}: nonzero rc")
    stages = (d / "stages.stderr").read_text(errors="replace")
    assemble = (d / "assemble.stderr").read_text(errors="replace")
    jc = (d / "journal-checks.txt").read_text()
    for token in (
        "journal.format=xsa-range-fragment-v4",
        "journal.state=complete",
        "journal.writer_mode=chi-only",
        "journal.tail_contract=xsa-range-tail-v2",
        "groups.ndjson.group_key_any=False",
        "group_artifacts=0",
        "spool_bad=[]",
        "state_empty=True",
    ):
        check(token in jc, f"{name}: missing journal check {token}")
    pol = get_lines(stages, "PFP_WIDE_LANE_POLICY")
    check(len(pol) == 1, f"{name}: wide policy count")
    if pol:
        check(pol[0].get("default_activation") == "ACTIVE", f"{name}: wide policy not ACTIVE")
        check(pol[0].get("pool_lanes", "0") != "0", f"{name}: wide pool_lanes zero")
    cons = get_lines(stages, "PFP_ROUTE_CONSTRUCTION_POLICY")
    check(len(cons) == 1, f"{name}: construction policy count")
    if cons:
        check(cons[0].get("wide_lane") == "1", f"{name}: construction not wide_lane")
        check(cons[0].get("frontier_source") == "adaptive", f"{name}: frontier not adaptive")
        check(cons[0].get("page_source") == "adaptive", f"{name}: page not adaptive")
    check(len(get_lines(stages, "PFP_ROUTE_DIRECTORY phase=publish")) == 1, f"{name}: directory publish")
    fin = get_lines(stages, "PFP_ROUTE_DIRECTORY phase=final")
    check(len(fin) == 1 and fin[0].get("plan_builds") == "1", f"{name}: directory final/plan_builds")
    cap = get_lines(stages, "RANGE_NATIVE_PLAN_CAPACITY")
    check(len(cap) == 1, f"{name}: plan capacity")
    if cap:
        check(cap[0].get("grant") == str(expect_grant), f"{name}: plan grant mismatch")
    grid = get_lines(stages, "ONE_EXPANSION_GRID")
    check(len(grid) == 1, f"{name}: one-expansion grid count")
    ranges = int(grid[0]["ranges"]) if grid else -1
    if grid:
        check(grid[0].get("enabled") == "1", f"{name}: grid not enabled")
        check(grid[0].get("fallback") == "0", f"{name}: grid fallback")
        check(grid[0].get("primary_wires") == str(ranges), f"{name}: grid primary_wires")
    rj = json.loads((d / "journal.json").read_text())
    check(rj.get("ranges") == ranges, f"{name}: journal ranges != grid ranges")
    check(len(get_lines(stages, "ONE_EXPANSION_WRITER")) == ranges, f"{name}: writer count")
    check(len(get_lines(stages, "ONE_EXPANSION_CHUNK_MERGE")) == ranges, f"{name}: merge count")
    check("XSA_CHI_CHUNKS_LAYOUT" in assemble and "XSA_CHI_CHUNK_MERGE" in assemble,
          f"{name}: chunk assembly lines")
    check(f"contexts_text_at_calls_zero={ranges}/{ranges}" in jc, f"{name}: contexts")
    if expect_parallel:
        la = get_lines(stages, "PFP_ROUTE_LOOKAHEAD")
        par = get_lines(stages, "PFP_ROUTE_PARALLEL")
        occ = get_lines(stages, "PFP_ROUTE_OCCUPANCY")
        check(len(la) == 1, f"{name}: lookahead line count")
        if la:
            check(la[0].get("L") == "128" and la[0].get("generations") == "3"
                  and la[0].get("bin_cap") == "513", f"{name}: lookahead defaults")
        check(len(par) == 1, f"{name}: parallel line count")
        if par:
            check(par[0].get("mode") == "lookahead", f"{name}: parallel mode")
            check(par[0].get("pool") == par[0].get("team"), f"{name}: pool != team")
            check(par[0].get("fallback") == "0", f"{name}: parallel fallback")
        check(len(occ) == 1, f"{name}: occupancy line count")
        if occ:
            check(int(occ[0].get("refine_encode_batches", "0")) > 0, f"{name}: W48 staging batches")
            check(occ[0].get("refine_encode_direct") == "0", f"{name}: W48 direct fallback")
    else:
        # Small default geometry stays small; resident postings fall back or
        # parallel path may be active depending on grant.
        pool = get_lines(stages, "RANGE_NATIVE_POOL")
        check(len(pool) == 1, f"{name}: pool line")
        check(len(get_lines(stages, "PFP_ROUTE_DIRECTORY phase=final")) == 1, f"{name}: paged dir")
    print(f"ARM_PASS {name} pin={pin[:16]} size={size} ranges={ranges}")


def main():
    ident = json.loads((ROOT / "identity/version.json").read_text())
    check(ident.get("git", {}).get("dirty") is False, "identity dirty != false")
    check(ident.get("version") == "0.1.0", "version != 0.1.0")
    check((ROOT / "logs/default-fast-stack-guard.log").read_text().startswith(
        "DEFAULT_FAST_STACK_GUARD_PASS"), "guard failed")
    check("ALL_REFUSALS_PASS" in (ROOT / "logs/refusals.log").read_text(), "refusals failed")
    check("ROUTE_STAGING_TEST_PASS" in (ROOT / "logs/unit-w48-route-staging.log").read_text(),
          "W48 staging unit test failed")
    check("WIRES_RUN_TEST_PASS" in (ROOT / "logs/unit-w49-wires-run-overlap.log").read_text(),
          "W49 overlap unit test failed")
    check("WIDE_LANE_TEST_PASS" in (ROOT / "logs/unit-wide-lane.log").read_text(),
          "wide lane unit test failed")
    check("PAGED_ROUTE_DIRECTORY_TEST_PASS" in (ROOT / "logs/unit-paged-route-directory.log").read_text(),
          "paged route directory unit test failed")
    check("PAGED_CONSTRUCTION_TEST_PASS" in (ROOT / "logs/unit-paged-construction-route.log").read_text(),
          "paged construction unit test failed")
    check("PAGED_PARALLEL_TEST_PASS" in (ROOT / "logs/unit-paged-parallel-construction.log").read_text(),
          "paged parallel unit test failed")
    check("CHI_CHUNKS_SELFTEST_PASS" in (ROOT / "logs/unit-chi-chunks-selftest.log").read_text(),
          "chi chunks selftest failed")
    check_arm("100m-default",
              "ee8d83b1d41a9cca4609f02c36e4af02cfefac0f7d1449610270011be8570a9c",
              91598584, False)
    check_arm("1g-default",
              "5aa10baceb00b657af078683d5f151b386b7fb4c469c92c7871913117192ee8b",
              846903896, True)
    check_arm("100m-overlap-64m",
              "ee8d83b1d41a9cca4609f02c36e4af02cfefac0f7d1449610270011be8570a9c",
              91598584, True, 67108864)
    ov = (ROOT / "logs/100m-overlap-64m/stages.stderr").read_text()
    wp = get_lines(ov, "PFP_WIRES_RUN_POLICY")
    check(len(wp) == 1 and wp[0].get("stream") == "1"
          and wp[0].get("default_activation") == "ACTIVE", "W49 overlap not active")
    check("PFP_WIRES_RUN_REFUSED" not in ov, "W49 overlap refusal on completed run")
    check("RANGE_FRAG_OVERLAP " in ov and "RANGE_FRAG_OVERLAP_PHASES " in ov,
          "W49 overlap accounting missing")
    if (ROOT / "logs/10g-default/stages.stderr").is_file():
        check_arm("10g-default",
                  "5f133df37dd24cea64d410a66320b8c60831b1d565edf1df78e779e9eedaf9c7",
                  7780454408, True)
    if FAIL:
        for f in FAIL:
            print("FAIL " + f)
        sys.exit(1)
    print("W56_PROMOTION_GATE_PASS identity_clean=1 default_unconditional=1 "
          "pins=100m+1g exact=1 lookahead=128 wide=ACTIVE paged=1 "
          "one_expansion=grid+chunks w48_staging=1 w49_overlap=1 refusals=all")


if __name__ == "__main__":
    main()
