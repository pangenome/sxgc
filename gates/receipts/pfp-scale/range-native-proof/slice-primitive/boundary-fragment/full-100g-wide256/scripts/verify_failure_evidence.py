#!/usr/bin/env python3
"""Verify the W44 wide256 failure lane receipt evidence (preflights + refusals).

This lane did not complete a 100 GB wide gate: both 256-wide and the optional
128-wide fallback refused deterministically inside paged Route construction
(`PFP_ROUTE_CONSTRUCTION_REFUSED kind=frontier_credit required=1025 budget=1024 live=1024`).
This checker asserts that the recorded evidence (identity, preflight exact
pins/contexts/chunks, exact refusal text, timings, no artifacts/leftovers)
matches the receipt.
"""
import argparse, json, re, struct
from pathlib import Path

PIN100 = "ee8d83b1d41a9cca4609f02c36e4af02cfefac0f7d1449610270011be8570a9c"
SIZE100 = 91598584
PIN1G = "5aa10baceb00b657af078683d5f151b386b7fb4c469c92c7871913117192ee8b"
SIZE1G = 846903896
REFUSAL = "PFP_ROUTE_CONSTRUCTION_REFUSED kind=frontier_credit required=1025 budget=1024 live=1024"
HELPER_REFUSAL = "raw_rank_view64 refused: paged route construction refused"
GIT = "da7df02ad4381fc6dab8469910819e8c62f32d21"
BUNDLE = "0b2ec298d8557911e1bc043e2e696f999184155193adf476cfe6ca38e9519f6d"
XSASHA = "5f6ce47b1f466bff1ea983d02b33cc4ab31b68fa8ad9377c9f34a859813d2903"


def fields(line):
    return dict(t.split("=", 1) for t in line.split()[1:] if "=" in t)


def one(lines, prefix):
    out = [fields(l) for l in lines if l.startswith(prefix + " ")]
    assert len(out) == 1, (prefix, len(out))
    return out[0]


def check_preflight(receipt, name, pin, size, jobs, slots_prelim, slots_final, target, plan_sha, ctx_n, chunk_raw, chunk_n, chunk_bytes):
    d = receipt / "logs" / f"preflight-{name}"
    sha = (d / "index.sha256").read_text().split()[0]
    assert sha == pin, (name, sha)
    assert (d / "time.txt").read_text().find("Exit status: 0") >= 0
    lines = (d / "stages.stderr").read_text(errors="replace").splitlines()
    plan = one(lines, "RANGE_FRAG_PLAN")
    assert plan["n"] in ("100000504", "1000000666")
    assert plan["jobs"] == str(jobs) and plan["ranges"] == str(jobs)
    pcap = one(lines, "RANGE_NATIVE_PLAN_CAPACITY")
    assert pcap["workers"] == "256" and pcap["slots"] == str(slots_prelim) and pcap["target"] == str(target)
    pool = one(lines, "RANGE_NATIVE_POOL")
    assert pool["lanes"] == "256" and pool["workers"] == "256" and pool["slot_cap"] == str(slots_final)
    assert (d / "plan-trailer.sha256").read_text().split()[0] == plan_sha
    ctx = (d / "contexts.txt").read_text().splitlines()
    assert len(ctx) == ctx_n and all("text_at_calls=0" in l and "ok=1" in l for l in ctx)
    ch = (d / "chunks.txt").read_text().splitlines()
    assert len(ch) == ctx_n
    raw = sum(int(fields(l)["raw"]) for l in ch)
    uniq = sum(int(fields(l)["unique"]) for l in ch)
    chunks = sum(int(fields(l)["chunks"]) for l in ch)
    bts = sum(int(fields(l)["bytes"]) for l in ch)
    assert raw == uniq == chunk_raw, (name, raw, uniq, chunk_raw)
    assert chunks == chunk_n and bts == chunk_bytes, (name, chunks, bts)
    j = json.loads((d / "journal.json").read_text())
    assert j["format"] == "xsa-range-fragment-v4" and j["state"] == "complete"
    assert j["ranges"] == ctx_n and j["writer_mode"] == "chi-only"
    assert j["tail_contract"] == "xsa-range-tail-v2" and j["groups"]["count"] == ctx_n
    return True


def check_failure(receipt, tag, workers, slots, target, floors, wall, elapsed):
    d = receipt / "logs" / tag
    assert (d / "arm-rc.txt").read_text().strip() == "1", tag
    tv = (d / "arm-time.txt").read_text(errors="replace")
    assert "Exit status: 1" in tv
    assert elapsed in tv, (tag, elapsed, [l for l in tv.splitlines() if "Elapsed" in l])
    stages = (d / "stages.stderr").read_text(errors="replace")
    assert REFUSAL in stages, tag
    assert HELPER_REFUSAL in stages, tag
    assert "PFP_ROUTE_REFINE_REFUSED" not in stages
    arm_err = (d / "arm-stderr.log").read_text(errors="replace")
    assert REFUSAL in arm_err and "exit status: 75" in arm_err, tag
    assert "oom" not in (stages + arm_err).lower(), tag
    lines = stages.splitlines()
    pcap = one(lines, "RANGE_NATIVE_PLAN_CAPACITY")
    assert pcap["workers"] == str(workers) and pcap["slots"] == str(slots)
    assert pcap["target"] == str(target) and pcap["action"] == "clamp"
    fl = [l for l in lines if l.startswith("PFP_ROWS_FLOOR phase=route ")]
    assert len(fl) == floors, (tag, len(fl))
    fs = (d / "failure-summary.txt").read_text()
    assert f"output_index_exists=False" in fs and "journal_exists=False" in fs
    assert (d / "samples.tsv").is_file() and (d / "pss-samples.tsv").is_file()
    assert (d / "waiter.log").read_text().find("arm_rc 1") >= 0
    return True


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--receipt", type=Path, required=True)
    a = ap.parse_args()
    R = a.receipt

    ident = R / "identity"
    v = json.loads((ident / "version.json").read_text())
    assert v["git"]["sha"] == GIT and v["git"]["dirty"] is False, v["git"]
    assert v["bundle"] == BUNDLE, v["bundle"]
    assert (ident / "xsa.sha256").read_text().split()[0] == XSASHA
    assert (ident / "MANIFEST-build.sha256").read_text().count('"xsa"') >= 1
    bv = (ident / "bundle-verify-gated.txt").read_text()
    assert f"manifest_sha256 {BUNDLE}" in bv
    assert "files_checked 49" in bv and "mismatches []" in bv and "manifest_matches_expected True" in bv
    assert "CHI_CHUNKS_SELFTEST_PASS" in (ident / "chi-unit-selftest.stdout.log").read_text()

    pre = json.loads((R / "metrics" / "preflights.json").read_text())["preflights"]
    assert len(pre) == 2
    by = {p["arm"]: p for p in pre}
    assert by["preflight-100m"]["pin_exact"] and by["preflight-100m"]["rc"] == 0
    assert by["preflight-1g"]["pin_exact"] and by["preflight-1g"]["rc"] == 0
    assert by["preflight-100m"]["workers"] == 256 and by["preflight-100m"]["lanes"] == 256
    assert by["preflight-1g"]["workers"] == 256 and by["preflight-1g"]["lanes"] == 256
    assert by["preflight-100m"]["plan_slots_differ_vs_w43"] and by["preflight-1g"]["plan_slots_differ_vs_w43"]

    check_preflight(R, "100m", PIN100, SIZE100, 426, 16792295, 13889911, 400000,
                    "d61977ca152c389a30a807ef5a6fee432b1facff0b3333f951665e9d3b996095",
                    426, 29716347, 721, 43552205)
    check_preflight(R, "1g", PIN1G, SIZE1G, 394, 11294720, 11177067, 4000000,
                    "d049b88a34e48a46e198ab530474937333fbf5f4d64c4cda1294b2e4cfc55a0d",
                    394, 283296927, 4551, 415620908)

    check_failure(R, "wide256-failure", 256, 11294720, 8471040, 48, 1994.43, "33:14.43")
    check_failure(R, "wide128-failure", 128, 15341838, 11506378, 72, 2229.46, "37:09.46")

    m256 = json.loads((R / "metrics" / "wide256-failure" / "metrics.json").read_text())
    m128 = json.loads((R / "metrics" / "wide128-failure" / "metrics.json").read_text())
    assert m256["rc"] == 1 and m128["rc"] == 1
    assert m256["refusal_or_fallback_lines"] == [REFUSAL]
    assert m128["refusal_or_fallback_lines"] == [REFUSAL]
    assert (R / "metrics" / "compare-w37.tsv").is_file()

    print("W44_WIDE256_FAILURE_RECEIPT_PASS "
          "preflight_pins=ee8d83b1+5aa10bac exact workers=lanes=256 "
          f"wide256_refusal=frontier_credit required=1025 budget=1024 rc=1 wall={m256['wall_s']}s "
          f"wide128_fallback_refusal=frontier_credit required=1025 budget=1024 rc=1 wall={m128['wall_s']}s "
          "no_output_index=1 no_journal=1 no_oom=1")


if __name__ == "__main__":
    main()
